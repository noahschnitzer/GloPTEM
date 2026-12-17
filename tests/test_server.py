"""Runs the real server, because disconnects are part of what is being tested."""

import asyncio
import json
import urllib.error
import urllib.request
from contextlib import asynccontextmanager
from functools import partial

import pytest
import uvicorn
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from gloptem.core.models import Acquisition, Note
from gloptem.core.store import Store
from gloptem.server.app import create_app


def note(text):
    return Note(time="2027-01-20T10:00:00Z", author="test", text=text)


@asynccontextmanager
async def running(folder, source=None, session=None, focus=None, resolve=None, by_hand=None, **more):
    store = Store(folder, create=True)
    app = create_app(store, source, session, focus, resolve, by_hand, **more)
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="warning"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await task
        store.close()


async def receive(ws):
    message = json.loads(await asyncio.wait_for(ws.recv(), 5))
    return message["seq"], message["record"]["text"]


def test_browsers_get_saved_records_then_new_ones(tmp_path):
    async def run():
        go = asyncio.Event()

        async def source(hub):
            hub.publish(note("saved"))
            await go.wait()
            hub.publish(note("live"))

        async with running(tmp_path, source) as address, asyncio.timeout(10):
            url = f"ws://{address}/api/events"
            async with connect(url) as leaving:
                assert await receive(leaving) == (1, "saved")
            async with connect(url) as staying:
                assert await receive(staying) == (1, "saved")
                go.set()  # one browser has already left; the other must still be served
                assert await receive(staying) == (2, "live")

    asyncio.run(run())


@pytest.mark.parametrize(
    "headers", [{"Origin": "https://evil.example"}, {"Host": "evil.example"}], ids=["origin", "host"]
)
def test_other_websites_cannot_connect(tmp_path, headers):
    async def run():
        async with running(tmp_path) as address:
            port = address.split(":")[1]
            url = f"ws://{headers.get('Host', '127.0.0.1')}:{port}/api/events"
            origin = headers.get("Origin")
            with pytest.raises(InvalidStatus):
                async with connect(url, host="127.0.0.1", port=int(port), origin=origin):
                    pass

    asyncio.run(run())


@pytest.mark.parametrize("flag", ["--dev", "-dev", "dev"])
def test_dev_command(monkeypatch, flag):
    import sys

    from gloptem import cli, dev

    ports = []
    monkeypatch.setattr(dev, "run", ports.append)
    monkeypatch.setattr(sys, "argv", ["gloptem", flag])
    cli.main()
    monkeypatch.setattr(sys, "argv", ["gloptem", flag, "--port", "18446"])
    cli.main()
    assert ports == [5173, 18446]


def test_dev_session_has_matched_images_and_previews(tmp_path):
    from contextlib import closing

    from gloptem.core import previews
    from gloptem.dev import populate

    with closing(Store(tmp_path, create=True)) as store:
        populate(tmp_path, store)
        records = [item.record for item in store.all()]
    assert records[0].name == "Simulated"
    images = [r for r in records if r.type == "acquisition"]
    assert len(images) == 10 and all(a.route == "simulated" for a in images)
    ids = {a.id for a in images}
    assert previews.available(tmp_path) == {key: ["Simulated"] for key in ids}
    assert {p.acquisition_id for p in records[-1].placements} == ids
    assert any(p.support == "matched" for p in records[-1].placements)


def test_focus_view(tmp_path):
    def focus(records, leave_out, confirm, specimen, group, at, box):
        return {"notes": len(records), "leave_out": leave_out, "group": group, "at": at, "box": box}

    def get(url):
        with urllib.request.urlopen(url, timeout=5) as response:
            return json.load(response)

    async def run():
        hubs = []

        async def source(hub):
            hub.publish(note("saved"))
            hubs.append(hub)

        async with running(tmp_path, source, focus=focus) as address, asyncio.timeout(10):
            url = f"http://{address}/api/focus"
            found = await asyncio.to_thread(
                get, f"{url}?leave_out=a&leave_out=b&x=1e-6&y=-2e-6&left=0&bottom=0&width=1e-6"
            )
            assert found == {
                "notes": 1, "leave_out": ["a", "b"], "group": None, "at": [1e-6, -2e-6], "box": [0, 0, 1e-6],
            }  # fmt: skip
            hubs[0].publish(note("live"))
            assert (await asyncio.to_thread(get, url))["notes"] == 2
            for bad in ("x=nan&y=0", "width=0&left=0&bottom=0", "specimen=other"):
                with pytest.raises(urllib.error.HTTPError, match="422"):
                    await asyncio.to_thread(get, f"{url}?{bad}")

    asyncio.run(run())


def test_decisions_are_saved_solved_and_checked(tmp_path):
    from gloptem.geometry.solve import match_by_hand
    from gloptem.pipeline import resolve

    stage = {"x": 0.0, "y": 0.0, "alpha": 0.0, "beta": 0.0}
    common = dict(
        modality="stem_image", scan_system="Velox", route="simulated", shape=(64, 64),
        stage=stage, optics={}, state_match="embedded",
    )  # fmt: skip
    images = [
        Acquisition(
            id="wide", name="Wide", time_start="2027-01-20T10:00:00Z", pixel_size=(4e-9, 4e-9), **common
        ),
        Acquisition(
            id="near", name="Near", time_start="2027-01-20T10:01:00Z", pixel_size=(1e-9, 1e-9), **common
        ),
    ]

    def post(address, body, origin="http://127.0.0.1", route="decisions"):
        request = urllib.request.Request(
            f"http://{address}/api/{route}",
            json.dumps({"author": "test", **body}).encode(),
            {"Content-Type": "application/json", **({"Origin": origin} if origin else {})},
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status
        except urllib.error.HTTPError as e:
            return e.code

    def remove(*ids, removed=True):
        return {"type": "image_decision", "acquisition_ids": ids, "removed": removed}

    async def run():
        hubs = []

        async def source(hub):
            for record in [*images, resolve(list(images))]:
                hub.publish(record)
            hubs.append(hub)

        async with (
            running(tmp_path, source, resolve=resolve, by_hand=match_by_hand) as address,
            asyncio.timeout(20),
        ):

            async def send(body, **kw):
                return await asyncio.to_thread(post, address, body, **kw)

            assert await send(remove("near"), origin="http://example.com") == 403
            assert await send(remove("near"), origin=None) == 403
            assert await send(remove("other")) == 404
            assert await send(remove("wide")) == 409  # it defines the map
            assert await send({"type": "match_decision", "match_id": "none", "accepted": True}) == 404
            assert await send(remove("near")) == 200
            assert [p.acquisition_id for p in hubs[0].solution().placements] == ["wide"]
            assert await send(remove("near", removed=False)) == 200
            assert hubs[0].solution().version == 3 and len(hubs[0].solution().placements) == 2

            # A new browser gets only the current solution, after everything else that was saved.
            async with connect(f"ws://{address}/api/events") as ws:
                kinds = [json.loads(await ws.recv())["record"]["type"] for _ in range(5)]
            assert kinds == ["acquisition", "acquisition", "image_decision", "image_decision", "solution"]

            hand = {"acquisition_id": "near", "parent_id": "wide", "position": [2e-8, 1e-8], "sigma": 1e-9}
            assert await send(hand, route="placements", origin="http://example.com") == 403
            assert await send(hand | {"parent_id": "near"}, route="placements") == 404
            assert await send(hand | {"acquisition_id": "other"}, route="placements") == 404
            assert await send(hand, route="placements") == 200
            near = next(p for p in hubs[0].solution().placements if p.acquisition_id == "near")
            assert near.support == "manual" and near.position == pytest.approx((2e-8, 1e-8), abs=1e-9)

            # Moved again: the earlier placement is rejected, so the new one stands alone.
            earlier = {r.id for r in hubs[0].records() if r.type == "match"}
            assert await send(hand | {"position": [-2e-8, 0.0]}, route="placements") == 200
            near = next(p for p in hubs[0].solution().placements if p.acquisition_id == "near")
            assert near.position == pytest.approx((-2e-8, 0.0), abs=1e-9) and not near.conflicting_match_ids
            rejected = {
                r.match_id for r in hubs[0].records() if r.type == "match_decision" and not r.accepted
            }
            assert rejected == earlier

            # A box search: the server only passes on what the matcher says, found or not.
            assert (
                await send({"acquisition_id": "near", "box": [[0, 0], [1e-8, 1e-8]]}, route="searches") == 404
            )

            passed_on = []
            hubs[0].on_decision = passed_on.append
            assert await send(remove("near")) == 200
            assert len(passed_on) == 1 and hubs[0].solution().version == 5  # the pipeline solves instead

    asyncio.run(run())


def test_a_box_search_is_saved_as_an_accepted_match_or_says_why_not(tmp_path):
    from gloptem.core.models import Match
    from gloptem.pipeline import resolve

    stage = {"x": 0.0, "y": 0.0, "alpha": 0.0, "beta": 0.0}
    common = dict(
        modality="stem_image", scan_system="Velox", route="simulated", shape=(64, 64),
        stage=stage, optics={}, state_match="embedded", time_start="2027-01-20T10:00:00Z",
    )  # fmt: skip
    images = [
        Acquisition(id="wide", name="Wide", pixel_size=(4e-9, 4e-9), **common),
        Acquisition(id="near", name="Near", pixel_size=(1e-9, 1e-9), **common),
    ]
    asked = []

    def search(records, session, child_id, box):
        asked.append((session, child_id, box))
        if box[0][0] < 0:
            return "Not found in the box: too little in common."
        shift = ((0.25, 0.0, 30.0), (0.0, 0.25, 20.0))
        return Match(
            parent_id="wide",
            child_id=child_id,
            child_to_parent=shift,
            covariance=((1, 0), (0, 1)),
            method="correlation",
        )

    async def run():
        hubs = []

        async def source(hub):
            for record in [*images, resolve(list(images))]:
                hub.publish(record)
            hubs.append(hub)

        async with running(tmp_path, source, session=tmp_path, resolve=resolve, search=search) as address:
            while not hubs:
                await asyncio.sleep(0.01)

            def post(body, origin="http://127.0.0.1"):
                request = urllib.request.Request(
                    f"http://{address}/api/searches",
                    json.dumps({"author": "test", "acquisition_id": "near", **body}).encode(),
                    {"Content-Type": "application/json", "Origin": origin},
                )
                try:
                    with urllib.request.urlopen(request, timeout=5) as response:
                        return response.status, None
                except urllib.error.HTTPError as e:
                    return e.code, json.loads(e.read())["detail"]

            box = {"box": [[1e-8, 1e-8], [5e-8, 4e-8]]}
            assert await asyncio.to_thread(post, box, "http://example.com") == (
                403,
                "Open GloPTEM in a local browser.",
            )
            assert not asked
            assert await asyncio.to_thread(post, {"box": [[-1e-8, 0], [1e-8, 1e-8]]}) == (
                422,
                "Not found in the box: too little in common.",
            )
            with await asyncio.to_thread(urllib.request.urlopen, f"http://{address}/api/log") as response:
                log = json.load(response)
            assert any(e["kind"] == "match" and " not matched by " in e["text"] for e in log["entries"])
            assert await asyncio.to_thread(post, box) == (200, None)
            assert asked[-1] == (tmp_path, "near", ((1e-8, 1e-8), (5e-8, 4e-8)))
            found = [r for r in hubs[0].records() if r.type == "match"]
            accepted = [r for r in hubs[0].records() if r.type == "match_decision" and r.accepted]
            assert len(found) == 1 and [d.match_id for d in accepted] == [found[0].id]
            near = next(p for p in hubs[0].solution().placements if p.acquisition_id == "near")
            assert near.support == "matched"

    asyncio.run(run())


def test_a_grid_is_planned_over_an_image_and_saved(tmp_path):
    from gloptem.geometry.grid import CellState, Progress, plan_grid
    from gloptem.pipeline import Stitched

    stage = {"x": 0.0, "y": 0.0, "alpha": 0.0, "beta": 0.0}
    wide = Acquisition(
        id="wide", name="Wide", modality="stem_image", scan_system="Velox", route="simulated",
        shape=(1000, 1000), pixel_size=(4e-9, 4e-9), stage=stage, optics={}, state_match="embedded",
        time_start="2027-01-20T10:00:00Z",
    )  # fmt: skip
    blind = wide.model_copy(update={"id": "blind", "pixel_size": None})

    async def run():
        hubs = []

        async def source(hub):
            hub.publish(wide)
            hub.publish(blind)
            hubs.append(hub)

        def cells(records):  # stands in for `progress`, which needs a solved session
            plans = [r for r in records if r.type == "grid_plan"]
            here = CellState(
                row=0, column=0, state="waiting", acquisition_id=None, offset=None, stage=(1e-6, 2e-6)
            )
            return Progress(plan_id=plans[-1].id, stage_from="wide", cells=(here,)) if plans else None

        def join(records, session, watched, detector):  # stands in for `stitch_grid`, which needs raw files
            plans = [r for r in records if r.type == "grid_plan"]
            if not plans:
                return "This session has no grid, or nothing placed yet."
            picture = session / f"grid-{plans[-1].id[:8]}.png"
            picture.write_bytes(b"\x89PNG picture")
            corners = ((0.0, -1e-6), (0.0, 0.0), (1e-6, 0.0), (1e-6, -1e-6))
            file = session / "grid.tif"
            return Stitched(plans[-1].id, file, picture, corners, 5, 6, ("Cell",), (640, 640))

        async with running(
            tmp_path, source, session=tmp_path, grid=plan_grid, progress=cells, stitched=join
        ) as address:
            while not hubs:
                await asyncio.sleep(0.01)

            def post(body, origin="http://127.0.0.1", path="/api/grids"):
                grid = {"parent_id": "wide", "rows": 2, "columns": 3, "overlap": 0.15, "pixels": 2048}
                sent = (
                    {"author": "test", **grid, "dwell_time": 2e-6, **body} if path == "/api/grids" else body
                )
                request = urllib.request.Request(
                    f"http://{address}{path}",
                    json.dumps(sent).encode(),
                    {"Content-Type": "application/json", "Origin": origin},
                )
                try:
                    with urllib.request.urlopen(request, timeout=5) as response:
                        return response.status, json.loads(response.read())
                except urllib.error.HTTPError as e:
                    return e.code, json.loads(e.read())["detail"]

            send = partial(asyncio.to_thread, post)

            def get(path):
                try:
                    with urllib.request.urlopen(f"http://{address}{path}", timeout=5) as response:
                        return json.loads(response.read())
                except urllib.error.HTTPError as e:
                    return e.code

            assert await asyncio.to_thread(get, "/api/grids/progress") == 404  # nothing planned yet
            stitch = partial(asyncio.to_thread, post, path="/api/grids/stitch")
            assert await stitch({}) == (422, "This session has no grid, or nothing placed yet.")
            assert await asyncio.to_thread(get, "/api/grids/stitched") == 404
            assert (await send({}, "http://example.com"))[0] == 403
            assert (await send({"parent_id": "other"}))[0] == 404
            assert (await send({"rows": 50}))[0] == 422  # too many to be meant
            assert await send({"parent_id": "blind"}) == (
                422,
                "a grid needs an image with a known pixel size",
            )
            assert await send({"box": [[0, 0], [1e-6, -1e-6]]}) == (
                422,
                "that image has no place on the map yet, so a box cannot be drawn on it",
            )  # nothing is solved in this session
            assert not [r for r in hubs[0].records() if r.type == "grid_plan"]
            status, plan = await send({})
            assert (
                status == 200
                and len(plan["cells"]) == 6
                and plan["field_of_view"]
                == pytest.approx(4e-9 * 1000 / (2 - 0.15))  # two rows decide the size
            )
            assert [r.id for r in hubs[0].records() if r.type == "grid_plan"] == [plan["id"]]
            assert await asyncio.to_thread(get, "/api/grids/progress") == {
                "plan_id": plan["id"],
                "stage_from": "wide",
                "cells": [
                    {"row": 0, "column": 0, "state": "waiting", "acquisition_id": None, "offset": None,
                     "stage": [1e-6, 2e-6]}
                ],
            }  # fmt: skip
            assert (await stitch({}, "http://example.com"))[0] == 403
            status, done = await stitch({"detector": "HAADF"})
            assert status == 200 and done == {
                "plan_id": plan["id"], "file": "grid.tif", "used": 5, "total": 6, "missing": ["Cell"],
                "shape": [640, 640], "corners": [[0.0, -1e-6], [0.0, 0.0], [1e-6, 0.0], [1e-6, -1e-6]],
            }  # fmt: skip

            def picture():
                with urllib.request.urlopen(f"http://{address}/api/grids/stitched", timeout=5) as response:
                    return response.headers["Content-Type"], response.read()

            assert await asyncio.to_thread(picture) == ("image/png", b"\x89PNG picture")

    asyncio.run(run())


def test_a_grid_run_is_started_and_stopped_only_by_a_local_page(tmp_path):
    import threading

    from gloptem.core.models import GridCell, GridPlan

    plan = GridPlan(
        parent_id="wide", rows=1, columns=1, overlap=0.15, pixels=64, dwell_time=1e-6, field_of_view=1e-6,
        cells=(GridCell(row=0, column=0, centre=(1, 1), size=2),), author="test",
    )  # fmt: skip
    started, ended = [], threading.Event()

    def take(records, folder, note, stop, state):  # stands in for `grid_runner` in cli.py
        started.append((folder, [r.type for r in records()]))
        note("microscope", "Grid run started")
        stop.wait(5)
        ended.set()
        return "Stopped."

    async def source(hub):
        hub.publish(plan)

    async def run(runner, watched):
        async with running(
            tmp_path / str(len(watched)), source, session=tmp_path, run=runner, watched=watched
        ) as address:

            def call(path, origin="http://127.0.0.1", body=b"{}"):
                headers = {"Content-Type": "application/json", **({"Origin": origin} if origin else {})}
                request = urllib.request.Request(f"http://{address}{path}", body, headers)
                try:
                    with urllib.request.urlopen(request, timeout=5) as response:
                        return response.status, json.loads(response.read())
                except urllib.error.HTTPError as e:
                    return e.code, json.loads(e.read())["detail"]

            return await asyncio.to_thread(lambda: [
                call("/api/grids/run", body=None),
                call("/api/grids/run", "http://example.com"),
                call("/api/grids/run", None),
                call("/api/grids/run"),
                call("/api/grids/run"),
                call("/api/grids/run/stop", "http://example.com"),
                call("/api/grids/run/stop"),
            ])  # fmt: skip

    off = asyncio.run(run(None, []))
    assert off[0] == (200, {"available": False, "running": False, "text": "", "done": 0, "total": 0})
    assert off[3][0] == 404  # no microscope logging: no run
    watched = tmp_path / "watched"
    watched.mkdir()
    on = asyncio.run(run(take, [watched]))
    assert on[0][1]["available"] is True
    assert on[1][0] == on[2][0] == 403  # another website, or none
    assert on[3][0] == 200 and on[3][1]["running"] is True
    assert on[4] == (409, "A grid run is already going.")
    assert on[5][0] == 403
    assert on[6][0] == 200
    assert ended.wait(5) and started[0][0] == watched / f"gloptem-grid-{plan.id[:8]}"
    assert "grid_plan" in started[0][1]


def test_live_says_where_the_microscope_is_looking_or_nothing(tmp_path):
    here = {"centre": [1e-6, 2e-6], "corners": [], "field_of_view": None}

    async def run(live):
        async with running(tmp_path / str(id(live)), live=live) as address:

            def call():
                try:
                    with urllib.request.urlopen(f"http://{address}/api/live", timeout=5) as response:
                        body = response.read()
                        return response.status, json.loads(body) if body else None
                except urllib.error.HTTPError as e:
                    return e.code, None

            return await asyncio.to_thread(call)

    assert asyncio.run(run(None)) == (204, None)  # not passed in
    assert asyncio.run(run(lambda records: None)) == (204, None)  # no reading, or nothing placed
    assert asyncio.run(run(lambda records: here)) == (200, here)
