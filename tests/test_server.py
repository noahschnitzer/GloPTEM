"""Runs the real server, because disconnects are part of what is being tested."""

import asyncio
import json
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
async def running(folder, source=None, session=None):
    store = Store(folder, create=True)
    server = uvicorn.Server(uvicorn.Config(create_app(store, source, session), port=0, log_level="warning"))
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
