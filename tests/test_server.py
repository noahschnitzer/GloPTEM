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
