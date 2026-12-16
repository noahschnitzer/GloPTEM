"""Local session launcher. A running session serves the same map API as the command line."""

import argparse
import asyncio
import os
import sqlite3
from collections.abc import Callable
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.types import Receive, Scope, Send

from gloptem.core.store import Store
from gloptem.server.app import LOCAL, STATIC, ByHand, Focus, Resolve, Search, Source, create_app

Prepare = Callable[[argparse.Namespace], tuple[Store, Source]]
SETTINGS = "gloptem.local.json"


class Settings(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, allow_inf_nan=False, extra="forbid")
    name: str = Field(min_length=1, max_length=120, pattern=r'^[^<>:"/\\|?*\x00-\x1f]+$')
    mode: Literal["new", "resume", "view"] = "new"
    operator: str = ""
    specimen: str = ""
    watch: list[str] = []
    host: str = ""
    microscope_port: int = Field(default=7521, ge=1, le=65535)
    interval: float = Field(default=1, gt=0)
    velox_clock: float = 0
    gms_clock: float = 0
    include_existing: bool = False
    match: bool = True
    remove_incomplete: bool = False


def directory(value: str) -> Path:
    try:
        path = Path(value).expanduser().resolve(strict=True)
        if path.is_dir() and os.access(path, os.R_OK | os.X_OK):
            return path
    except (OSError, RuntimeError, ValueError):
        pass
    raise HTTPException(400, f"Cannot read folder on this computer: {value}")


def is_session(folder: Path) -> bool:
    database = folder / "session.sqlite"
    return not folder.is_symlink() and not database.is_symlink() and database.is_file()


def sessions(root: Path) -> list[Settings]:
    if not root.is_dir():
        return []
    found = []
    for folder in sorted(root.iterdir(), key=lambda d: d.stat().st_mtime if d.is_dir() else 0, reverse=True):
        if not is_session(folder):
            continue
        path = folder / SETTINGS
        try:
            saved = Settings.model_validate_json(path.read_bytes()) if not path.is_symlink() else None
        except (OSError, ValidationError):
            saved = None
        try:
            saved = saved or Settings(name=folder.name)
        except ValidationError:
            continue
        found.append(saved.model_copy(update={"name": folder.name, "mode": "resume"}))
    return found


def validate(root: Path, settings: Settings) -> Path:
    folder = root / settings.name
    if settings.name.startswith(".") or settings.name.endswith(".") or folder.is_symlink():
        raise HTTPException(400, "Choose a session name without a leading or trailing dot.")
    if settings.mode == "new" and folder.exists():
        raise HTTPException(409, "That name is in use. Choose another name or resume the session.")
    if settings.mode != "new" and not is_session(folder):
        raise HTTPException(404, "This session is no longer available.")
    if settings.mode == "view":
        return folder
    if not settings.host and not settings.watch:
        raise HTTPException(400, "Choose a watch folder or enable microscope logging.")
    if any(c in settings.host for c in "/\\ \t\n"):
        raise HTTPException(400, "Enter just the microscope hostname or IP address.")
    paths: list[Path] = []
    for value in settings.watch:
        if not value:
            raise HTTPException(400, "Choose a folder or remove the empty row.")
        path = directory(value)
        if path.is_relative_to(folder) or folder.is_relative_to(path):
            raise HTTPException(400, "Keep the session output separate from the folders you watch.")
        if any(path.is_relative_to(other) or other.is_relative_to(path) for other in paths):
            raise HTTPException(400, "Watch folders overlap. Subfolders are already included.")
        paths.append(path)
    settings.watch = [str(p) for p in paths]
    return folder


def create_setup_app(
    root: Path,
    prepare: Prepare,
    focus: Focus | None = None,
    resolve: Resolve | None = None,
    by_hand: ByHand | None = None,
    search: Search | None = None,
) -> FastAPI:
    root = root.expanduser().resolve()
    active: FastAPI | None = None
    config: Settings | None = None
    key = ""
    stack = AsyncExitStack()
    lock = asyncio.Lock()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        async with stack:
            yield

    app = FastAPI(title="GloPTEM setup", lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOCAL)

    def local(request: Request):
        origin = urlsplit(request.headers.get("origin", ""))
        if origin.hostname not in LOCAL or origin.scheme not in ("http", "https"):
            raise HTTPException(403, "Open setup in a local browser.")

    @app.get("/api/setup")
    async def status():
        return {"enabled": True, "key": key, "active": config}

    @app.get("/api/setup/sessions")
    def choices():
        return {
            "root": str(root),
            "cwd": str(Path.cwd()),
            "today": str(date.today()),
            "sessions": sessions(root),
        }

    @app.post("/api/setup/folders")
    def browse(request: Request, path: str = ""):
        local(request)
        here = directory(path or ".")
        try:
            children = sorted(
                (p for p in here.iterdir() if not p.name.startswith(".") and p.is_dir()),
                key=lambda p: p.name.casefold(),
            )
        except OSError as e:
            raise HTTPException(400, f"Cannot list {here}") from e
        return {
            "path": str(here),
            "parent": str(here.parent),
            "folders": [p.name for p in children],
            "separator": os.sep,
        }

    @app.post("/api/setup/start")
    async def start(request: Request, settings: Settings):
        nonlocal active, config, key
        local(request)
        async with lock:
            if active:
                raise HTTPException(409, "A session is already open. Refresh to join it.")
            folder = await asyncio.to_thread(validate, root, settings)
            try:
                async with AsyncExitStack() as opening:
                    if settings.mode == "view":
                        store, source = Store(folder), None
                    else:
                        if settings.mode == "new":
                            folder.mkdir(parents=True, exist_ok=False)
                        args = argparse.Namespace(**settings.model_dump(), session=folder)
                        args.watch = list(map(Path, settings.watch))
                        store, source = prepare(args)
                    opening.callback(store.close)
                    inner = create_app(store, source, folder, focus, resolve, by_hand, search)
                    if settings.mode != "view":
                        temporary = folder / f".{uuid4().hex}.tmp"
                        temporary.write_text(settings.model_dump_json(indent=2), encoding="utf-8")
                        temporary.replace(folder / SETTINGS)
                    await opening.enter_async_context(inner.router.lifespan_context(inner))
                    stack.push_async_callback(opening.pop_all().aclose)
            except (OSError, sqlite3.Error, ValueError) as e:
                raise HTTPException(400, f"Could not open the session. {e}") from e
            key, config, active = uuid4().hex, settings, inner
            return await status()

    @app.post("/api/setup/stop")
    async def stop(request: Request, session_key: str):
        nonlocal active, config, key
        local(request)
        async with lock:
            if not active or key != session_key:
                raise HTTPException(409, "The active session changed. Refresh the page.")
            await stack.aclose()
            active, config, key = None, None, ""
            return await status()

    static = StaticFiles(directory=STATIC, html=True, check_dir=False)

    async def dispatch(scope: Scope, receive: Receive, send: Send):
        if active:
            await active(scope, receive, send)
        elif scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1000})
        elif scope["path"].startswith("/api/"):
            raise HTTPException(404, "No session is open.")
        else:
            await static(scope, receive, send)

    app.mount("/", dispatch)
    return app
