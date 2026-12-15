"""Web server: sends the browser every saved record, then new ones as they arrive."""

import asyncio
import re
from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, WebSocket
from fastapi import Path as PathParam
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from gloptem.core.models import AnyRecord, StoredRecord
from gloptem.core.store import Store

STATIC = Path(__file__).parent / "static"
LOCAL = ["localhost", "127.0.0.1"]


class Hub:
    """Saves records and passes them to connected browsers. Use only from the server's event loop."""

    def __init__(self, store: Store):
        self._store = store
        self._listeners: set[asyncio.Queue[StoredRecord]] = set()

    def publish(self, record: AnyRecord) -> None:
        stored = self._store.add(record)
        for queue in self._listeners:
            queue.put_nowait(stored)

    @asynccontextmanager
    async def listen(self) -> AsyncIterator[tuple[list[StoredRecord], asyncio.Queue[StoredRecord]]]:
        queue: asyncio.Queue[StoredRecord] = asyncio.Queue()
        # No await between these two lines, so no record is missed or sent twice.
        self._listeners.add(queue)
        saved = self._store.all()
        try:
            yield saved, queue
        finally:
            self._listeners.discard(queue)


Source = Callable[[Hub], Coroutine[None, None, None]]


def create_app(store: Store, source: Source | None = None, previews: Path | None = None) -> FastAPI:
    """`previews` holds `<acquisition id>/<signal>.png` for each image that can be drawn on the map."""
    hub = Hub(store)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        task = asyncio.create_task(source(hub)) if source else None
        yield
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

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

    # Names must match this pattern, so a request cannot leave the previews folder.
    name = r"^[A-Za-z0-9_-]+$"

    @app.get("/api/previews")
    def list_previews() -> dict[str, list[str]]:
        """Signals with a preview, by acquisition id. Simultaneous detectors are separate signals."""
        if previews is None or not previews.is_dir():
            return {}
        return {
            folder.name: sorted(f.stem for f in folder.glob("*.png") if re.match(name, f.stem))
            for folder in sorted(previews.iterdir())
            if folder.is_dir() and re.match(name, folder.name)
        }

    @app.get("/api/previews/{acquisition_id}/{signal}.png")
    def preview(
        acquisition_id: str = PathParam(pattern=name), signal: str = PathParam(pattern=name)
    ) -> FileResponse:
        path = previews / acquisition_id / f"{signal}.png" if previews else None
        if path is None or not path.is_file():
            raise HTTPException(404, "no preview")
        return FileResponse(path, media_type="image/png")

    if STATIC.is_dir():
        app.mount("/", StaticFiles(directory=STATIC, html=True))
    return app
