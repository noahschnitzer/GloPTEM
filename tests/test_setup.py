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
from websockets.asyncio.client import connect

from gloptem.cli import prepare_live
from gloptem.server.setup import Settings, create_setup_app, validate


@asynccontextmanager
async def launcher(root):
    app = create_setup_app(root, prepare_live)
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
                assert json.loads(await socket.recv())["record"]["id"] == "velox-test"
                assert json.loads(await socket.recv())["record"]["type"] == "solution"
                assert "velox-test" in await api("previews")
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
