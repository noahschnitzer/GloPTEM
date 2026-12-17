"""Web server: sends the browser every saved record, then new ones as they arrive."""

import asyncio
import json
import os
import tempfile
import threading
from collections.abc import AsyncIterator, Callable, Coroutine, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit
from uuid import uuid4

import numpy as np
from fastapi import Body, FastAPI, HTTPException, Query, Request, WebSocket
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import Field, StringConstraints
from starlette.background import BackgroundTask

from gloptem.core import bundle, previews
from gloptem.core.activity import ActivityLog, Entry
from gloptem.core.models import (
    Acquisition,
    AnyRecord,
    Correlation,
    GridPlan,
    ImageDecision,
    Match,
    MatchDecision,
    Model,
    Note,
    Solution,
    StoredRecord,
    Vec2,
)
from gloptem.core.spectrum import spectrum
from gloptem.core.store import Store
from gloptem.server import cube as cube_routes

STATIC = Path(__file__).parent / "static"
LOCAL = ["localhost", "127.0.0.1"]


@dataclass(frozen=True)
class Queued:
    name: str
    state: Literal["now", "image", "file"]  # being worked on, waiting to be matched, waiting to be read


@dataclass(frozen=True)
class Registration:
    compare: bool
    phase: str = "Scanning folders"
    detail: str = ""
    done: int = 0
    total: int = 0
    failed: int = 0
    correlation: Correlation | None = None
    recent: tuple[Correlation, ...] = ()
    compared: int = 0
    accepted: int = 0
    queue: tuple[Queued, ...] = ()  # in the order they will be done; only the first of a long one
    queued: int = 0  # all of them


@dataclass(frozen=True)
class LogPart:
    key: str
    total: int
    entries: list[Entry]  # in the order they became known; sort by time


def _current(saved: list[StoredRecord]) -> list[StoredRecord]:
    """Leave out superseded solutions. Each holds every position, so they soon outweigh everything else."""
    latest = max((s.record.version for s in saved if isinstance(s.record, Solution)), default=0)
    return [s for s in saved if not isinstance(s.record, Solution) or s.record.version == latest]


class Hub:
    """Saves records and passes them to connected browsers. Use only from the server's event loop."""

    def __init__(self, store: Store, activity: ActivityLog | None = None):
        self._store = store
        self.activity = activity or ActivityLog()
        self.registration: Registration | None = None
        # Set while a pipeline is running, which then does the solving. Called with each decision.
        self.on_decision: Callable[[AnyRecord], None] | None = None
        self._listeners: set[asyncio.Queue[StoredRecord]] = set()
        self._records: list[AnyRecord] | None = None

    def update_registration(self, snapshot: Registration) -> None:
        self.registration = snapshot

    def publish(self, record: AnyRecord) -> None:
        stored = self._store.add(record)
        if self._records is not None:
            self._records.append(record)
        self.activity.follow(record)
        for queue in self._listeners:
            queue.put_nowait(stored)

    def records(self) -> list[AnyRecord]:
        """A copy, safe to use in another thread. Read from disk only the first time."""
        if self._records is None:
            self._records = [s.record for s in self._store.all()]
        return list(self._records)

    def solution(self) -> Solution | None:
        solutions = (r for r in self.records() if isinstance(r, Solution))
        return max(solutions, key=lambda s: s.version, default=None)

    @asynccontextmanager
    async def listen(self) -> AsyncIterator[tuple[list[StoredRecord], asyncio.Queue[StoredRecord]]]:
        queue: asyncio.Queue[StoredRecord] = asyncio.Queue()
        # No await between these two lines, so no record is missed or sent twice.
        self._listeners.add(queue)
        saved = _current(self._store.all())
        try:
            yield saved, queue
        finally:
            self._listeners.discard(queue)


Source = Callable[[Hub], Coroutine[None, None, None]]
RUN_ENDING = 120.0  # seconds to wait, when the session closes, for a grid run to end and put the stage back


class GridRun:
    """The one grid run a session may have going, in its own thread."""

    def __init__(self) -> None:
        self.thread: threading.Thread | None = None
        self.stop = threading.Event()
        self.state: dict[str, Any] = {"running": False, "text": "", "done": 0, "total": 0}


Focus = Callable[..., Any]  # `view` in focus/view.py, passed in because the areas do not import each other
Resolve = Callable[[list[AnyRecord]], Solution | None]  # `resolve` in pipeline.py
ByHand = Callable[..., Match | None]  # `match_by_hand` in geometry/solve.py
Search = Callable[..., Match | str]  # `match_in_box` in pipeline.py: the match, or why there is none
Grid = Callable[..., GridPlan]  # `plan_grid` in geometry/grid.py
Progress = Callable[..., Any]  # `progress` in geometry/grid.py: each cell's state, or None
Stitch = Callable[..., Any]  # `stitch_grid` in pipeline.py: what it made, or why it could not
Raw = Callable[..., np.ndarray | None]  # `raw_image` in pipeline.py: None if the raw file is not here
Live = Callable[..., Any]  # `where_now` in geometry/model.py: where the microscope looks now, or None
# Takes the latest grid with the microscope, from cli.py: (records, folder, note, stop, state) -> how it ended
RunGrid = Callable[..., str]
Decision = Annotated[ImageDecision | MatchDecision, Body(discriminator="type")]


class BoxSearch(Model):
    """A person drew a box on the map where an image should be, to look for it only there."""

    acquisition_id: str
    box: tuple[Vec2, Vec2] | None = Field(
        None, description="Opposite corners on the map, metres. None: near where it is"
    )
    author: str


def replaced(records: list[AnyRecord], child_id: str, author: str) -> list[MatchDecision]:
    """Reject the matches that placed an image so far, when a person places it again."""
    decided = {r.match_id: r.accepted for r in records if isinstance(r, MatchDecision)}
    return [
        MatchDecision(match_id=r.id, accepted=False, author=author)
        for r in records
        if isinstance(r, Match) and r.child_id == child_id and decided.get(r.id, True)
    ]


class Comment(Model):
    """What a person wrote, about one image or about the session."""

    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    acquisition_id: str | None = None
    author: str


class GridRequest(Model):
    """A person divides one image into cells, to image each with more pixels and join them."""

    parent_id: str
    rows: int = Field(ge=1, le=20)
    columns: int = Field(ge=1, le=20)
    overlap: float = Field(ge=0.05, le=0.4)
    pixels: int = Field(ge=256, le=16384)
    dwell_time: float = Field(gt=0, le=1e-3)
    box: tuple[Vec2, Vec2] | None = Field(
        None, description="Opposite corners on the map, metres, of the part to divide. None: all of it"
    )
    author: str


class StitchRequest(Model):
    """A person asks for the cells of the latest grid joined into one image."""

    detector: str | None = Field(None, description="As the previews name it. None: each image's first")


class StitchResult(Model):
    plan_id: str
    file: str = Field(description="The TIFF's name, in the session folder")
    used: int
    total: int
    missing: tuple[str, ...] = Field(description="Cells taken but left out, as their raw file was not found")
    shape: tuple[int, int] = Field(description="Columns and rows")
    corners: tuple[Vec2, Vec2, Vec2, Vec2] = Field(
        description="Of the picture on the map, metres: bottom left, top left, top right, bottom right"
    )


class HandPlacement(Model):
    """A person put the middle of one image at a place on another."""

    acquisition_id: str
    parent_id: str
    position: Vec2 = Field(description="On the map, metres")
    sigma: float = Field(gt=0, allow_inf_nan=False, description="How closely they could point, metres")
    author: str


Finite = Annotated[float | None, Query(allow_inf_nan=False)]


def create_app(
    store: Store,
    source: Source | None = None,
    session: Path | None = None,
    focus: Focus | None = None,
    resolve: Resolve | None = None,
    by_hand: ByHand | None = None,
    watched: Sequence[Path] = (),
    search: Search | None = None,
    raw: Raw | None = None,
    grid: Grid | None = None,
    progress: Progress | None = None,
    stitched: Stitch | None = None,
    run: RunGrid | None = None,
    live: Live | None = None,
    cube: cube_routes.Opener | None = None,
) -> FastAPI:
    """session: the folder to serve previews from. Without it there are none. watched: where raw files are.

    run: only for a session that logs the microscope. Without it, a grid is taken by hand.
    """
    hub = Hub(store, ActivityLog(session))
    log_key = uuid4().hex  # entries are numbered afresh each time a session is opened
    grid_run = GridRun()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        hub.activity.add("program", "Session opened" if source else "Saved session opened")
        task = asyncio.create_task(source(hub)) if source else None
        yield
        if grid_run.thread and grid_run.thread.is_alive():  # it still puts the stage back
            grid_run.stop.set()
            await asyncio.to_thread(grid_run.thread.join, RUN_ENDING)
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        hub.activity.add("program", "Session closed")

    app = FastAPI(title="GloPTEM", lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOCAL)

    @app.websocket("/api/events")
    async def events(ws: WebSocket) -> None:
        # Browsers let any website open a WebSocket to localhost, so check who is asking.
        origin = ws.headers.get("origin")
        if origin is not None and urlsplit(origin).hostname not in LOCAL:
            await ws.close(code=1008)
            return
        await ws.accept()
        async with hub.listen() as (saved, queue):

            async def send() -> None:
                for item in saved:
                    await ws.send_text(item.model_dump_json())
                while True:
                    await ws.send_text((await queue.get()).model_dump_json())

            async def wait_for_close() -> None:
                while (await ws.receive())["type"] != "websocket.disconnect":
                    pass

            tasks = [asyncio.create_task(send()), asyncio.create_task(wait_for_close())]
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    @app.get("/api/setup")
    def setup_status() -> dict[str, bool]:
        return {"enabled": False}

    @app.get("/api/registration")
    async def registration() -> Registration | None:
        """Transient worker status. Never replay an old job when viewing a saved session."""
        return hub.registration

    @app.get("/api/log")
    async def log(key: str = "", after: Annotated[int, Query(ge=0)] = 0) -> LogPart:
        """What happened so far (core/activity.py). Send back `key` and `total` to get only what is new."""
        if hub.activity.ask():  # nothing is saved between asking and copying, as both are on the event loop
            await asyncio.to_thread(hub.activity.prepare, hub.records())
        while not hub.activity.started():  # another page asked first
            await asyncio.sleep(0.05)
        entries = hub.activity.entries()
        return LogPart(log_key, len(entries), entries[after if key == log_key else 0 :])

    deciding = asyncio.Lock()  # so that two solutions never get the same version

    @app.post("/api/decisions")
    async def decide(request: Request, decision: Decision) -> None:
        """Save what a person decided about images or a match, then place everything again."""
        if urlsplit(request.headers.get("origin", "")).hostname not in LOCAL:
            raise HTTPException(403, "Open GloPTEM in a local browser.")
        async with deciding:
            records, latest = hub.records(), hub.solution()
            known = {r.id for r in records}
            wanted = (
                {decision.match_id} if isinstance(decision, MatchDecision) else set(decision.acquisition_ids)
            )
            if not wanted <= known or decision.id in known:
                raise HTTPException(404, "Not in this session.")
            if isinstance(decision, ImageDecision) and decision.removed:
                if latest and latest.reference_id in wanted:
                    raise HTTPException(409, "The reference image defines the map, so it cannot be removed.")
            await act_on(decision)

    async def act_on(*decided: AnyRecord) -> None:
        for record in decided:
            hub.publish(record)
        if hub.on_decision:
            for record in decided:
                hub.on_decision(record)
        elif resolve:
            solution = await asyncio.to_thread(resolve, hub.records())
            if solution:
                hub.publish(solution)

    @app.post("/api/placements")
    async def place(request: Request, hand: HandPlacement) -> None:
        """Save where a person put an image, as a match they accepted. Rejecting that match undoes it."""
        if urlsplit(request.headers.get("origin", "")).hostname not in LOCAL:
            raise HTTPException(403, "Open GloPTEM in a local browser.")
        async with deciding:
            match = (
                by_hand
                and hand.parent_id != hand.acquisition_id
                and by_hand(hub.records(), hand.parent_id, hand.acquisition_id, hand.position, hand.sigma)
            )
            if not match:
                raise HTTPException(404, "That image cannot be placed there.")
            earlier = replaced(hub.records(), hand.acquisition_id, hand.author)
            await act_on(*earlier, match, MatchDecision(match_id=match.id, accepted=True, author=hand.author))

    @app.post("/api/grids")
    async def plan(request: Request, wanted: GridRequest) -> GridPlan:
        """Save a grid of cells over one image. Nothing is imaged: this is only the plan."""
        if urlsplit(request.headers.get("origin", "")).hostname not in LOCAL:
            raise HTTPException(403, "Open GloPTEM in a local browser.")
        parent = next(
            (r for r in hub.records() if isinstance(r, Acquisition) and r.id == wanted.parent_id), None
        )
        if not grid or parent is None:
            raise HTTPException(404, "That image is not in this session.")
        placed = None
        if wanted.box is not None:
            solved = max(
                (r for r in hub.records() if isinstance(r, Solution)), key=lambda s: s.version, default=None
            )
            placed = (
                next((p for p in solved.placements if p.acquisition_id == parent.id), None)
                if solved
                else None
            )
        to_specimen = np.array(placed.pixel_to_specimen) if placed and placed.pixel_to_specimen else None
        try:
            made = grid(parent, **wanted.model_dump(exclude={"parent_id"}), to_specimen=to_specimen)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        async with deciding:
            await act_on(made)
        return made

    @app.get("/api/grids/progress")
    async def grid_progress() -> Any:
        """Each cell of the latest grid: waiting, taken, joined or off, and the stage reading to aim at it."""
        found = await asyncio.to_thread(progress, hub.records()) if progress else None
        if found is None:
            raise HTTPException(404, "No grid is planned, or the image it divides is not placed yet.")
        return found

    @app.post("/api/grids/stitch")
    async def stitch_cells(request: Request, wanted: StitchRequest) -> StitchResult:
        """Join the latest grid's cells from their raw files into a TIFF, with a picture of it for the map."""
        if urlsplit(request.headers.get("origin", "")).hostname not in LOCAL:
            raise HTTPException(403, "Open GloPTEM in a local browser.")
        if not stitched or session is None:
            raise HTTPException(404, "Stitching needs the session's raw files.")
        made = await asyncio.to_thread(stitched, hub.records(), session, watched, wanted.detector)
        if isinstance(made, str):
            raise HTTPException(422, made)
        done = StitchResult(
            plan_id=made.plan_id,
            file=made.file.name,
            used=made.used,
            total=made.total,
            missing=made.missing,
            shape=made.shape,
            corners=made.corners,
        )
        detail = f"{done.shape[0]} x {done.shape[1]} pixels, in {done.file}"
        hub.activity.add("program", f"Joined {done.used} of {done.total} grid cells into one image", detail)
        return done

    @app.get("/api/grids/stitched")
    async def stitched_picture() -> FileResponse:
        """The picture of the latest grid's joined image, made by POST /api/grids/stitch."""
        plan = next((r for r in reversed(hub.records()) if isinstance(r, GridPlan)), None)
        picture = session / f"grid-{plan.id[:8]}.png" if session and plan else None
        if picture is None or not picture.is_file():
            raise HTTPException(404, "The latest grid has not been joined yet.")
        return FileResponse(picture, media_type="image/png", headers={"Cache-Control": "no-store"})

    @app.get("/api/live")
    async def live_view() -> Any:
        """Where the microscope is looking now, on the map, from the latest stage reading. Metres."""
        here = await asyncio.to_thread(live, hub.records()) if live else None
        if here is None:  # the usual answer without a microscope; a 404 each second filled the console
            return Response(status_code=204)
        return here

    @app.get("/api/grids/run")
    async def run_state() -> dict[str, Any]:
        """Whether this session can take a grid with the microscope, and how a run is getting on."""
        return {"available": run is not None, **grid_run.state}

    @app.post("/api/grids/run")
    async def start_run(request: Request) -> dict[str, Any]:
        """A person starts taking the latest grid's cells with the microscope. Nothing else starts a run."""
        if urlsplit(request.headers.get("origin", "")).hostname not in LOCAL:
            raise HTTPException(403, "Open GloPTEM in a local browser.")
        if run is None:
            raise HTTPException(
                404, "Turn on Microscope logging for this session to take a grid automatically."
            )
        folder = next((f for f in watched if f.is_dir()), None)
        if folder is None:
            raise HTTPException(409, "The cells are saved into a watched folder, and this session has none.")
        if grid_run.thread and grid_run.thread.is_alive():
            raise HTTPException(409, "A grid run is already going.")
        plan = next((r for r in reversed(hub.records()) if isinstance(r, GridPlan)), None)
        if plan is None:
            raise HTTPException(404, "Plan a grid first.")
        loop, take = asyncio.get_running_loop(), run

        async def snapshot() -> list[AnyRecord]:
            return hub.records()

        def records() -> list[AnyRecord]:
            return asyncio.run_coroutine_threadsafe(snapshot(), loop).result(60)

        def note(*entry: Any, **more: Any) -> None:
            loop.call_soon_threadsafe(partial(hub.activity.add, *entry, **more))

        def state(now: Any) -> None:  # `RunState` in pipeline.py
            grid_run.state = dict(vars(now))

        def work(stop: threading.Event) -> None:
            try:
                take(records, folder / f"gloptem-grid-{plan.id[:8]}", note, stop, state)
            except Exception as e:  # connecting, mostly; the run reports its own
                text = f"Could not start: {type(e).__name__}: {e}"
                note("problem", "Grid run ended", text)
                grid_run.state = {"running": False, "text": text, "done": 0, "total": 0}

        grid_run.stop = threading.Event()
        grid_run.state = {"running": True, "text": "Connecting to the microscope", "done": 0, "total": 0}
        grid_run.thread = threading.Thread(target=work, args=(grid_run.stop,), daemon=True)
        grid_run.thread.start()
        return {"available": True, **grid_run.state}

    @app.post("/api/grids/run/stop")
    async def stop_run(request: Request) -> dict[str, Any]:
        """Ends the run after what it is doing now. A scan under way finishes; cancel it on the microscope."""
        if urlsplit(request.headers.get("origin", "")).hostname not in LOCAL:
            raise HTTPException(403, "Open GloPTEM in a local browser.")
        grid_run.stop.set()
        if grid_run.thread and grid_run.thread.is_alive():
            grid_run.state = {**grid_run.state, "text": "Stopping after this step"}
        return {"available": run is not None, **grid_run.state}

    @app.post("/api/searches")
    async def search_box(request: Request, wanted: BoxSearch) -> None:
        """Look for an image only inside a box a person drew, in the raw files. Takes as long as matching."""
        if urlsplit(request.headers.get("origin", "")).hostname not in LOCAL:
            raise HTTPException(403, "Open GloPTEM in a local browser.")
        if not search or session is None:
            raise HTTPException(404, "Searching needs the session's raw files.")
        found = await asyncio.to_thread(search, hub.records(), session, wanted.acquisition_id, wanted.box)
        if isinstance(found, str):
            about = wanted.acquisition_id
            name = next(
                (r.name for r in hub.records() if isinstance(r, Acquisition) and r.id == about), about
            )
            hub.activity.add("match", f"{name} not matched by {wanted.author or 'hand'}", found, (about,))
            raise HTTPException(422, found)
        async with deciding:
            earlier = replaced(hub.records(), wanted.acquisition_id, wanted.author)
            await act_on(
                *earlier, found, MatchDecision(match_id=found.id, accepted=True, author=wanted.author)
            )

    @app.post("/api/notes")
    async def comment(request: Request, wanted: Comment) -> None:
        """Save a comment. It comes back to every browser as a Note record."""
        if urlsplit(request.headers.get("origin", "")).hostname not in LOCAL:
            raise HTTPException(403, "Open GloPTEM in a local browser.")
        if wanted.acquisition_id is not None:
            acquisition(wanted.acquisition_id)
        hub.publish(Note(time=datetime.now(UTC), **wanted.model_dump()))

    def acquisition(acquisition_id: str) -> Acquisition:
        for r in hub.records():
            if isinstance(r, Acquisition) and r.id == acquisition_id:
                return r
        raise HTTPException(404, "Not in this session.")

    @app.get("/api/focus")
    async def focus_view(
        leave_out: Annotated[list[str], Query()] = [],  # noqa: B006
        confirm: Annotated[list[str], Query()] = [],  # noqa: B006
        specimen: Literal["lamella", "membrane"] = "lamella",
        group: int | None = None,
        x: Finite = None,
        y: Finite = None,
        left: Finite = None,
        bottom: Finite = None,
        width: Annotated[float | None, Query(gt=0, allow_inf_nan=False)] = None,
    ) -> Any:
        """Focus points, what they cover, and the focus expected at stage x, y in metres. Saves nothing."""
        if focus is None:
            raise HTTPException(404, "focus prediction is not available")
        at = None if x is None or y is None else (x, y)
        box = None if left is None or bottom is None or width is None else (left, bottom, width)
        return await asyncio.to_thread(focus, hub.records(), leave_out, confirm, specimen, group, at, box)

    @app.get("/api/export", response_class=FileResponse)
    async def export(
        solutions: bundle.Which = "all",
        with_previews: Annotated[bool, Query(alias="previews")] = False,
    ) -> FileResponse:
        """The whole session as one bundle to download (see core/bundle.py). Changes nothing."""
        records = hub.records()
        hub.activity.add("program", "Exported for download", "with pictures" if with_previews else "")
        handle, name = tempfile.mkstemp(suffix=".zip")
        os.close(handle)
        path = Path(name)
        try:
            await asyncio.to_thread(bundle.write, records, path, session, solutions, with_previews)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return FileResponse(
            path,
            media_type="application/zip",
            filename=bundle.file_name(records),
            background=BackgroundTask(path.unlink, missing_ok=True),
        )

    @app.post("/api/export/beside")
    async def export_beside(request: Request) -> dict[str, str]:
        """Save the results in the folder of the raw files, where opening that folder finds them."""
        if urlsplit(request.headers.get("origin", "")).hostname not in LOCAL:
            raise HTTPException(403, "Open GloPTEM in a local browser.")
        records = hub.records()
        folder = await asyncio.to_thread(bundle.data_folder, records, watched)
        if folder is None:
            raise HTTPException(
                409, "The raw files are not together in one folder here. Use Download instead."
            )
        try:
            path = await asyncio.to_thread(bundle.save_beside, records, folder, session)
            hub.activity.add("program", "Exported beside the data", str(path))
            return {"path": str(path)}
        except OSError as e:
            raise HTTPException(409, f"Cannot write to {folder}. Use Download instead. ({e.strerror})") from e

    @app.get("/api/previews")
    def all_previews() -> dict[str, list[str]]:
        """Acquisitions that have a picture, with the detectors each was taken with."""
        return previews.available(session) if session else {}

    @app.get("/api/levels")
    def all_levels() -> dict[str, dict]:
        """Intensity range of every picture, so that a shared contrast scale does not need the pictures."""
        return previews.levels(session) if session else {}

    @app.get("/api/acquisitions/{acquisition_id}/preview", response_class=FileResponse)
    def preview(acquisition_id: str, detector: str | None = None, levels: bool = False) -> FileResponse:
        try:
            found = previews.detectors(session, acquisition_id) if session else {}
        except ValueError:
            found = {}
        path = found.get(detector) if detector else next(iter(found.values()), None)
        if path is None:
            raise HTTPException(404, "no preview")
        if levels and path.with_suffix(".levels").is_file() and path.with_suffix(".json").is_file():
            info = path.with_suffix(".json").read_text(encoding="ascii")
            return FileResponse(
                path.with_suffix(".levels"), media_type="image/png", headers={"X-Levels": info}
            )
        return FileResponse(path, media_type="image/png")

    def picture(data: bytes, levels: dict) -> Response:
        return Response(data, media_type="image/png", headers={"X-Levels": json.dumps(levels)})

    @app.get("/api/acquisitions/{acquisition_id}/image")
    async def full_image(acquisition_id: str, detector: str) -> Response:
        """The image at its own resolution, from the raw file. 404 if that is not here; use the preview."""
        a = acquisition(acquisition_id)
        found = session and raw and await asyncio.to_thread(raw, a, session, watched, detector)
        if not isinstance(found, np.ndarray):
            raise HTTPException(404, "The raw file is not here.")
        return picture(*await asyncio.to_thread(previews.full, found))

    @app.get("/api/acquisitions/{acquisition_id}/fft")
    async def fft(acquisition_id: str, detector: str) -> Response:
        """Its Fourier transform (core/spectrum.py), from the raw file, or from the preview without one."""
        a = acquisition(acquisition_id)

        def make() -> tuple[bytes, dict] | None:
            image, pixel = raw(a, session, watched, detector) if session and raw else None, a.pixel_size
            source = "raw"
            if image is None:
                path = previews.detectors(session, a.id).get(detector) if session else None
                if path is None:
                    return None
                image, source = previews.load(path), "preview"
                if a.shape and pixel:  # each pixel of a preview spans more of the specimen
                    pixel = tuple(
                        p * n / m for p, n, m in zip(pixel, a.shape, image.shape[::-1], strict=True)
                    )
            data, levels = spectrum(image, pixel)
            return data, levels | {"source": source, "scaled": pixel is not None}

        made = await asyncio.to_thread(make)
        if made is None:
            raise HTTPException(404, "There is no picture to transform.")
        return picture(*made)

    if cube and session:
        cube_routes.add_routes(app, acquisition, lambda a: cube(a, session, watched))

    if STATIC.is_dir():
        app.mount("/", StaticFiles(directory=STATIC, html=True))
    return app
