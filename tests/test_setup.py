"""Exercise the launcher with a real server, a synthetic Velox file and no microscope."""

import asyncio
import json
import urllib.error
import urllib.request
from contextlib import asynccontextmanager
from urllib.parse import urlencode

import h5py
import numpy as np
import pytest
import uvicorn
from fastapi import HTTPException
from tests.test_readers import velox_image
from tests.test_records import EXAMPLE, records  # noqa: F401  (fixture)
from websockets.asyncio.client import connect

from gloptem.capture import past
from gloptem.cli import prepare_live
from gloptem.server.setup import Settings, create_setup_app, validate


@asynccontextmanager
async def launcher(root, windows=False):
    app = create_setup_app(root, prepare_live, past=past, windows=windows)
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="warning"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    address = f"127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"

    def call(route, data=None, origin=f"http://{address}"):
        req = urllib.request.Request(
            f"http://{address}/api/{route}",
            data=json.dumps(data).encode() if data is not None else None,
            headers={"Content-Type": "application/json", "Origin": origin},
        )
        with urllib.request.urlopen(req, timeout=10) as response:
            return json.load(response)

    async def api(*args):
        return await asyncio.to_thread(call, *args)

    try:
        yield address, api
    finally:
        server.should_exit = True
        await task


def test_setup_live_to_saved_map_and_back(tmp_path):
    raw = tmp_path / "Velox files"
    raw.mkdir()

    async def run():
        async with launcher(tmp_path / "sessions") as (address, api):
            listing = await api("setup/folders?" + urlencode({"path": str(tmp_path)}), {})
            assert raw.name in listing["folders"]
            body = dict(name="Trial", watch=[str(raw)], operator="F", gms_clock=2, match=False)
            live = await api("setup/start", body)
            async with connect(f"ws://{address}/api/events") as socket, asyncio.timeout(15):
                assert json.loads(await socket.recv())["record"]["operator"] == "F"
                assert json.loads(await socket.recv())["record"]["offset_s"] == 2
                with h5py.File(raw / "survey.emd", "w") as f:
                    velox_image(f, "test", np.zeros((32, 32, 1), np.uint16))
                calibration = json.loads(await socket.recv())["record"]  # assumed until one is measured
                assert calibration["scan_system"] == "Velox" and not calibration["measured"]
                assert json.loads(await socket.recv())["record"]["id"] == "velox-test"
                assert json.loads(await socket.recv())["record"]["type"] == "solution"
                assert "velox-test" in await api("previews")
                while (status := await api("registration"))["phase"] != "Up to date":
                    await asyncio.sleep(0.05)
                assert status["done"] == status["total"] == 1
                assert not status["compare"] and not status["failed"]
            stop = "setup/stop?session_key=" + live["key"]
            assert not (await api(stop, {}))["active"]
            saved = (await api("setup/sessions"))["sessions"][0]
            assert saved["watch"] == [str(raw)] and not saved["match"]
            assert saved["mode"] == "resume" and saved["gms_clock"] == 2
            with pytest.raises(urllib.error.HTTPError) as collision:
                await api("setup/start", body)
            assert collision.value.code == 409
            viewed = await api("setup/start", {"name": "Trial", "mode": "view"})
            with pytest.raises(urllib.error.HTTPError) as stale:
                await api(stop, {})
            assert stale.value.code == 409
            assert "velox-test" in await api("previews")
            assert await api("registration") is None
            await api("setup/stop?session_key=" + viewed["key"], {})
            resumed = await api("setup/start", saved)
            assert resumed["active"]["name"] == "Trial"
            assert resumed["key"] != live["key"]

    asyncio.run(run())


def test_setup_rejects_nonlocal_commands_and_traversal(tmp_path):
    async def run():
        async with launcher(tmp_path) as (_, api):
            for route in ("setup/folders", "setup/start", "setup/stop?session_key=bad"):
                with pytest.raises(urllib.error.HTTPError) as exc:
                    await api(route, {"name": "test"}, "https://other.example")
                assert exc.value.code == 403
            with pytest.raises(urllib.error.HTTPError) as exc:
                await api("setup/start", {"name": "../elsewhere", "watch": [str(tmp_path)]})
            assert exc.value.code == 422

    asyncio.run(run())


def test_verify_paths_before_creating_sessions(tmp_path):
    root = tmp_path / "sessions"
    raw = tmp_path / "raw"
    child = raw / "sub"
    child.mkdir(parents=True)
    for watch in ([], [""], ["missing-folder"], [tmp_path], [raw, raw], [raw, child]):
        with pytest.raises(HTTPException):
            validate(root, Settings(name="Test", watch=list(map(str, watch))))
    assert validate(root, Settings(name="Test", host="scope.invalid")) == root / "Test"
    assert not root.exists()


def test_registration_monitor_reports_complete_comparisons(tmp_path, monkeypatch):
    from gloptem.capture.readers import Recording
    from gloptem.core.models import Acquisition
    from gloptem.simulate.lamella import Shot, simulate

    rng = np.random.default_rng(123)
    shots = [Shot("wide", 0, 8e-6, (0, 0), 256), Shot("close", 1, 1e-6, (0, 0), 64)]
    sample = simulate(shots, rng)
    wide = rng.normal(size=(256, 256))
    close = wide[112:144, 112:144].repeat(2, axis=0).repeat(2, axis=1)
    images = {"wide": wide, "close": close}
    scans = [
        Recording(a, {"HAADF": lambda a=a: images[a.id]})
        for a in sample.records
        if isinstance(a, Acquisition)
    ]
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "both.emd").touch()
    monkeypatch.setattr("gloptem.capture.watcher.read", lambda path: scans)

    async def run():
        async with launcher(tmp_path / "sessions") as (_, api), asyncio.timeout(15):
            live = await api("setup/start", dict(name="Monitor", watch=[str(raw)], include_existing=True))
            while not (status := await api("registration"))["compared"]:
                assert status["phase"] != "Stopped" and not status["failed"]
                await asyncio.sleep(0.1)
            assert status["accepted"] == 1
            (result,) = status["recent"]
            assert result["outcome"] == "Accepted"
            assert result["score"] > 0 and result["seconds"] > 0
            await api("setup/stop?session_key=" + live["key"], {})

    asyncio.run(run())


# --- Several sessions open at once, and opening an exported file -------------------------------------------


def post_bytes(address, route, body, origin=None, content_type="application/zip"):
    req = urllib.request.Request(
        f"http://{address}/api/{route}",
        data=body,
        headers={"Content-Type": content_type, "Origin": origin or f"http://{address}"},
    )
    with urllib.request.urlopen(req, timeout=20) as response:
        return json.load(response)


def get_json(address, route):
    with urllib.request.urlopen(f"http://{address}/api/{route}", timeout=10) as response:
        return json.load(response)


def saved_session(root, name, text):
    from gloptem.core.models import Note, Session
    from gloptem.core.store import Store

    store = Store(root / name, create=True)
    store.add(Session(name=name, operator=text, specimen="s"))
    store.add(Note(time="2027-01-20T10:00:00Z", author="a", text=text))
    store.close()


async def first_records(address, prefix, count):
    async with connect(f"ws://{address}/api/{prefix}events") as socket, asyncio.timeout(10):
        return [json.loads(await socket.recv())["record"] for _ in range(count)]


def test_several_sessions_can_be_open_each_served_by_its_own_key(tmp_path):
    root = tmp_path / "sessions"
    saved_session(root, "A", "first")
    saved_session(root, "B", "second")

    async def run():
        async with launcher(root) as (address, api):
            a = await api("setup/start", {"name": "A", "mode": "view"})
            b = await api("setup/start", {"name": "B", "mode": "view"})
            assert [s["settings"]["name"] for s in b["sessions"]] == ["A", "B"]
            assert [s["kind"] for s in b["sessions"]] == ["saved", "saved"]
            assert b["opened"] == b["key"] and a["opened"] != b["opened"]
            keys = {s["settings"]["name"]: s["key"] for s in b["sessions"]}
            # Each key reaches its own session.
            assert [r["text"] for r in (await first_records(address, f"s/{keys['A']}/", 2))[1:]] == ["first"]
            assert [r["text"] for r in (await first_records(address, f"s/{keys['B']}/", 2))[1:]] == ["second"]
            # Without a key it is ambiguous, so nothing is guessed.
            with pytest.raises(urllib.error.HTTPError) as unknown:
                await asyncio.to_thread(get_json, address, "previews")
            assert unknown.value.code == 404
            with pytest.raises(urllib.error.HTTPError) as missing:
                await asyncio.to_thread(get_json, address, "s/nokey/previews")
            assert missing.value.code == 404
            # Opening one again goes to the tab it already has.
            again = await api("setup/start", {"name": "A", "mode": "view"})
            assert again["opened"] == keys["A"] and len(again["sessions"]) == 2
            # Closing one leaves the other running.
            left = await api("setup/stop?session_key=" + keys["A"], {})
            assert [s["key"] for s in left["sessions"]] == [keys["B"]]
            assert (await asyncio.to_thread(get_json, address, "previews")) == {}  # one left: no key needed
            assert (await first_records(address, f"s/{keys['B']}/", 2))[1]["text"] == "second"
            with pytest.raises(urllib.error.HTTPError) as closed:
                await api("setup/stop?session_key=" + keys["A"], {})
            assert closed.value.code == 409

    asyncio.run(run())


def test_only_one_session_can_log_the_microscope(tmp_path):
    from gloptem.core.store import Store

    def fake_prepare(args):
        return Store(args.session, create=True), None  # nothing connects to a microscope

    async def run():
        app = create_setup_app(tmp_path / "sessions", fake_prepare)
        server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="warning"))
        task = asyncio.create_task(server.serve())
        while not server.started:
            await asyncio.sleep(0.01)
        address = f"127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
        origin = f"http://{address}"

        def call(route, data):
            req = urllib.request.Request(
                f"http://{address}/api/{route}",
                data=json.dumps(data).encode(),
                headers={"Content-Type": "application/json", "Origin": origin},
            )
            with urllib.request.urlopen(req, timeout=10) as r:
                return json.load(r)

        try:
            first = await asyncio.to_thread(call, "setup/start", dict(name="Scope", host="scope.invalid"))
            assert [s["kind"] for s in first["sessions"]] == ["live"]
            with pytest.raises(urllib.error.HTTPError) as second:
                await asyncio.to_thread(call, "setup/start", dict(name="Other", host="scope.invalid"))
            assert second.value.code == 409
            raw = tmp_path / "raw"
            raw.mkdir()
            both = await asyncio.to_thread(call, "setup/start", dict(name="Folder", watch=[str(raw)]))
            assert [s["kind"] for s in both["sessions"]] == ["live", "watching"]
        finally:
            server.should_exit = True
            await task

    asyncio.run(run())


def test_an_exported_file_can_be_opened_as_another_session(tmp_path, records):  # noqa: F811
    from gloptem.core import bundle
    from gloptem.core.models import Solution

    root = tmp_path / "sessions"
    saved_session(root, "Existing", "here")
    exported = tmp_path / "Example_lamella_2027-01-20.gloptem.zip"
    bundle.write(records, exported, EXAMPLE.parent)
    body = exported.read_bytes()

    async def run():
        async with launcher(root) as (address, api):
            await api("setup/start", {"name": "Existing", "mode": "view"})
            opened = await asyncio.to_thread(post_bytes, address, "setup/import?filename=x.gloptem.zip", body)
            names = [s["settings"]["name"] for s in opened["sessions"]]
            assert names == ["Existing", "Example lamella"] and opened["opened"] == opened["key"]
            assert (root / "Example lamella" / "session.sqlite").is_file()
            # The browser is sent every record except superseded solutions (see `_current` in server/app.py).
            newest = max(r.version for r in records if isinstance(r, Solution))
            sent = [r for r in records if not isinstance(r, Solution) or r.version == newest]
            got = await first_records(address, f"s/{opened['key']}/", len(sent))
            assert [r["id"] for r in got] == [r.id for r in sent]
            shown = await asyncio.to_thread(get_json, address, f"s/{opened['key']}/previews")
            assert shown and set(shown) <= {r.id for r in records}
            # Importing it again never overwrites the first copy.
            second = await asyncio.to_thread(post_bytes, address, "setup/import", body)
            assert (root / "Example lamella-2").is_dir() and len(second["sessions"]) == 3

    asyncio.run(run())


def test_a_file_that_is_not_an_export_is_refused_and_leaves_nothing(tmp_path, records):  # noqa: F811
    from gloptem.core import bundle

    root = tmp_path / "sessions"
    root.mkdir()
    good = tmp_path / "good.zip"
    bundle.write(records, good)

    async def run():
        async with launcher(root) as (address, _):
            for body in (b"not a zip at all", b""):
                with pytest.raises(urllib.error.HTTPError) as bad:
                    await asyncio.to_thread(post_bytes, address, "setup/import", body)
                assert bad.value.code == 400
            with pytest.raises(urllib.error.HTTPError) as other:
                await asyncio.to_thread(
                    post_bytes, address, "setup/import", good.read_bytes(), "https://other.example"
                )
            assert other.value.code == 403
            assert list(root.iterdir()) == []  # no folder and no partial upload left behind

    asyncio.run(run())
