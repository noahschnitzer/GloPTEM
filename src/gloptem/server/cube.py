"""Routes for looking inside a spectrum image or a 4D-STEM scan. Nothing here saves anything.

The numbers go as raw little-endian float32, not JSON or a picture: a pattern is tens of thousands of values,
and the browser draws it with its own contrast.
"""

import asyncio
import time
from collections import OrderedDict
from collections.abc import Callable
from typing import Annotated, Protocol

import numpy as np
from fastapi import FastAPI, HTTPException, Query, Response

from gloptem.core.models import Acquisition


class Inspectable(Protocol):
    """`Cube` in capture/cube.py. The server does not import it."""

    @property
    def kind(self) -> str: ...
    @property
    def energy(self) -> tuple[float, float] | None: ...
    @property
    def fits(self) -> bool: ...
    @property
    def resident_bytes(self) -> int: ...
    @property
    def shape(self) -> tuple[int, int]: ...
    @property
    def signal_shape(self) -> tuple[int, ...]: ...
    def signal(self, box: tuple[int, int, int, int] | None = None) -> tuple[np.ndarray, int]: ...
    def virtual(self, mask: np.ndarray) -> np.ndarray: ...
    def window(self, low: float | None, high: float | None) -> np.ndarray: ...
    def disc(self, centre: tuple[float, float], inner: float, outer: float) -> np.ndarray: ...
    def bright_field(self) -> tuple[tuple[float, float], float]: ...


Opener = Callable[..., Inspectable | None]  # `open_cube` in pipeline.py: None if the raw file is not here
KEPT = 8  # cubes kept open
RESIDENT = 4 * 2**30  # bytes of scans held in memory, all together


def add_routes(
    app: FastAPI,
    acquisition: Callable[[str], Acquisition],
    open_it: Callable[[Acquisition], Inspectable | None],
) -> None:
    opened: OrderedDict[str, Inspectable] = OrderedDict()
    made: OrderedDict[tuple, tuple[bytes, float]] = OrderedDict()  # a virtual image, and the seconds it took
    running: dict[tuple, asyncio.Task[None]] = {}
    waiting: dict[tuple, int] = {}  # how many requests want each one that is running or queued
    one_at_a_time = asyncio.Lock()  # two passes over one file only slow each other down

    def let_go() -> None:
        """Drop the scans held in memory, oldest first, when there are too many."""
        while sum(c.resident_bytes for c in opened.values()) > RESIDENT and len(opened) > 1:
            opened.popitem(last=False)

    async def cube(acquisition_id: str) -> Inspectable:
        if acquisition_id not in opened:
            a = acquisition(acquisition_id)  # on the event loop: the store may be used only there
            found = await asyncio.to_thread(open_it, a)
            if found is None:
                raise HTTPException(404, "The raw file is not here, or holds no spectra or patterns.")
            opened[acquisition_id] = found
            while len(opened) > KEPT:
                opened.popitem(last=False)
        opened.move_to_end(acquisition_id)
        return opened[acquisition_id]

    def floats(values: np.ndarray, **headers: object) -> Response:
        return Response(
            np.ascontiguousarray(values, dtype="<f4").tobytes(),
            media_type="application/octet-stream",
            headers={
                f"X-{k}": ",".join(map(str, v)) if isinstance(v, tuple) else str(v)
                for k, v in headers.items()
            },
        )

    @app.get("/api/acquisitions/{acquisition_id}/cube")
    async def describe(acquisition_id: str) -> dict:
        """What there is to look at: the scan's size, the signal's, and a first choice of window or disc."""
        c = await cube(acquisition_id)
        info: dict = {
            "kind": c.kind,
            "rows": c.shape[0],
            "columns": c.shape[1],
            "signal": list(c.signal_shape),
            "fits": c.fits,  # held in memory after the first look, so that changing a mask is quick
        }
        if c.kind == "eels" and c.energy is not None:
            info["energy"] = {"first": c.energy[0], "step": c.energy[1]}
        if c.kind == "4dstem":
            centre, radius = await asyncio.to_thread(c.bright_field)
            info["bright_field"] = {"column": centre[0], "row": centre[1], "radius": radius}
        return info

    @app.get("/api/acquisitions/{acquisition_id}/cube/signal")
    async def signal(
        acquisition_id: str,
        left: int | None = None,
        top: int | None = None,
        right: int | None = None,
        bottom: int | None = None,
    ) -> Response:
        """The average spectrum or pattern of a box of the scan, or all of it. One pixel is `right=left+1`."""
        c = await cube(acquisition_id)
        box = None if None in (left, top, right, bottom) else (left, top, right, bottom)
        began = time.monotonic()
        values, count = await asyncio.to_thread(c.signal, box)  # pyright: ignore[reportArgumentType]
        let_go()
        return floats(values, Shape=values.shape, Count=count, Seconds=round(time.monotonic() - began, 3))

    @app.get("/api/acquisitions/{acquisition_id}/cube/virtual")
    async def virtual(
        acquisition_id: str,
        low: float | None = None,
        high: float | None = None,
        column: Annotated[float | None, Query()] = None,
        row: float | None = None,
        inner: float = 0.0,
        outer: float | None = None,
    ) -> Response:
        """One value for each scan position. EELS: the sum from `low` to `high` eV. 4D-STEM: the sum over the
        ring
        `inner` to `outer` pixels from (`column`, `row`), the undiffracted disc if none is given.
        Reads the whole file."""
        c = await cube(acquisition_id)
        key = (acquisition_id, low, high, column, row, inner, outer)

        def work() -> bytes:
            if c.kind == "eels":
                mask = c.window(low, high)
            else:
                centre, radius = c.bright_field()
                centre = (column if column is not None else centre[0], row if row is not None else centre[1])
                mask = c.disc(centre, inner, outer if outer is not None else radius)
            return np.asarray(c.virtual(mask), "<f4").tobytes()

        async def make() -> None:
            async with one_at_a_time:
                if not waiting.get(key):  # everyone who asked has moved on, as when a mask is being dragged
                    raise asyncio.CancelledError
                began = time.monotonic()
                data = await asyncio.to_thread(work)
                made[key] = data, round(time.monotonic() - began, 3)
                while len(made) > 16:
                    made.popitem(last=False)
                let_go()

        while key not in made:
            if key not in running:
                task = running[key] = asyncio.ensure_future(make())
                task.add_done_callback(lambda _, k=key: running.pop(k, None))
            waiting[key] = waiting.get(key, 0) + 1
            try:
                await asyncio.shield(running[key])
            except asyncio.CancelledError:
                task = asyncio.current_task()
                if task is not None and task.cancelling():
                    raise  # this request's client has gone
                # the shared work was skipped just as this one arrived: start it again
            finally:
                waiting[key] -= 1
        data, seconds = made[key]
        values = np.frombuffer(data, "<f4")
        return Response(
            data,
            media_type="application/octet-stream",
            headers={
                "X-Shape": f"{c.shape[0]},{c.shape[1]}",
                "X-Range": f"{values.min()},{values.max()}",
                "X-Seconds": str(seconds),
            },
        )
