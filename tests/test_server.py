"""Runs the real server, because disconnects are part of what is being tested."""

import asyncio
import json
import urllib.error
import urllib.request
from contextlib import asynccontextmanager

import pytest
import uvicorn
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from gloptem.core.models import Note
from gloptem.core.store import Store
from gloptem.server.app import create_app


def note(text):
    return Note(time="2027-01-20T10:00:00Z", author="test", text=text)


@asynccontextmanager
async def running(folder, source=None, previews=None):
    store = Store(folder, create=True)
    server = uvicorn.Server(uvicorn.Config(create_app(store, source, previews), port=0, log_level="warning"))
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


def test_previews_are_listed_and_served_only_from_their_folder(tmp_path):
    previews = tmp_path / "previews"
    (previews / "overview").mkdir(parents=True)
    (previews / "overview" / "0_HAADF.png").write_bytes(b"haadf")
    (previews / "overview" / "3_BF-S.png").write_bytes(b"bf")
    (previews / "overview" / "notes.txt").write_bytes(b"not a preview")
    (tmp_path / "secret.png").write_bytes(b"secret")

    def get(url):
        try:
            with urllib.request.urlopen(url, timeout=5) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as e:
            return e.code, None

    async def run():
        async with running(tmp_path / "session", previews=previews) as address:
            base = f"http://{address}/api/previews"
            paths = [
                "",
                "/overview/3_BF-S.png",
                "/overview/missing.png",
                "/overview/..%2F..%2Fsecret.png",
                "/..%2Fsecret.png",
            ]
            return [await asyncio.to_thread(get, base + path) for path in paths]

    listing, found, missing, *escapes = asyncio.run(run())
    assert listing == (200, b'{"overview":["0_HAADF","3_BF-S"]}')
    assert found == (200, b"bf")
    assert missing[0] == 404
    assert all(status in (404, 422) for status, _ in escapes)
