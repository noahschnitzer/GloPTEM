"""Local session launcher. A running session serves the same map API as the command line."""

import argparse
import asyncio
import os
import re
import shutil
import sqlite3
import tempfile
from collections.abc import Callable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import asdict, dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Protocol
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.types import Receive, Scope, Send

from gloptem.core import bundle
from gloptem.core.store import Store
from gloptem.server.app import (
    LOCAL,
    STATIC,
    ByHand,
    Focus,
    Grid,
    Live,
    Progress,
    Raw,
    Resolve,
    RunGrid,
    Search,
    Source,
    Stitch,
    create_app,
)
from gloptem.server.cube import Opener
from gloptem.server.dialog import Dialog, What
from gloptem.server.dialog import kind as dialog_kind

Prepare = Callable[[argparse.Namespace], tuple[Store, Source]]
Runner = Callable[[str, int], RunGrid]  # `grid_runner` in cli.py: a grid run on the microscope at host, port
SETTINGS = "gloptem.local.json"
PREFIX = "/api/s/"  # /api/s/<key>/previews reaches /api/previews of that open session
MAX_OPEN = 8
MAX_IMPORT = 8 * 1024**3  # bytes
Kind = Literal["live", "watching", "saved"]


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
    registration: str = ""  # an export to start from, so that what it holds is not registered again


class Past(Protocol):
    """What the launcher needs from capture/past.py."""

    @staticmethod
    def readable(path: Path, /) -> bool: ...
    @staticmethod
    def inspect(path: Path, /) -> Any: ...


def existing(value: str) -> Path:
    """A folder, or one file."""
    try:
        path = Path(value).expanduser().resolve(strict=True)
        if path.is_file() and os.access(path, os.R_OK):
            return path
    except (OSError, RuntimeError, ValueError):
        pass
    return directory(value)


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
    if settings.registration:
        if settings.mode == "resume":
            raise HTTPException(400, "A session that is resumed already has its registration.")
        export = existing(settings.registration)
        if not export.name.endswith(bundle.SUFFIX):
            raise HTTPException(400, f"{export.name} is not a file exported from GloPTEM.")
        settings.registration = str(export)
        if folder.exists():
            raise HTTPException(409, "That name is in use. Choose another name.")
    elif settings.mode != "new" and not is_session(folder):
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
        path = existing(value)
        if path.is_relative_to(folder) or folder.is_relative_to(path):
            raise HTTPException(400, "Keep the session output separate from the folders you watch.")
        if any(path.is_relative_to(other) or other.is_relative_to(path) for other in paths):
            raise HTTPException(400, "Watch folders overlap. Subfolders are already included.")
        paths.append(path)
    settings.watch = [str(p) for p in paths]
    return folder


@dataclass
class Opened:
    """One session that is open now. Several can be, each with its own tab in the browser."""

    key: str
    settings: Settings
    folder: Path
    app: FastAPI
    close: AsyncExitStack


def kind(settings: Settings) -> Kind:
    """Live if it logs the microscope through AutoScript, watching if it only follows folders."""
    return "saved" if settings.mode == "view" else "live" if settings.host else "watching"


def folder_name(wanted: str, root: Path) -> str:
    """A name that suits Settings and is not used yet, such as `Lamella_1`, then `Lamella_1-2`."""
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", wanted).strip(" ._")[:100] or "imported"
    name, n = base, 2
    while (root / name).exists():
        name, n = f"{base}-{n}", n + 1
    return name


def create_setup_app(
    root: Path,
    prepare: Prepare,
    focus: Focus | None = None,
    resolve: Resolve | None = None,
    by_hand: ByHand | None = None,
    past: Past | None = None,
    search: Search | None = None,
    raw: Raw | None = None,
    cube: Opener | None = None,
    windows: bool = False,
    grid: Grid | None = None,
    progress: Progress | None = None,
    stitched: Stitch | None = None,
    runner: Runner | None = None,
    live: Live | None = None,
) -> FastAPI:
    """windows: choose files in the computer's own window. Only right if this runs where the person is.

    runner: gives a session that logs the microscope a grid run on it.
    """
    root = root.expanduser().resolve()
    opened: dict[str, Opened] = {}
    dialog = Dialog()
    lock = asyncio.Lock()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            yield
        finally:
            dialog.close()
            for one in list(opened.values()):
                await one.close.aclose()
            opened.clear()

    app = FastAPI(title="GloPTEM setup", lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOCAL)

    def local(request: Request):
        origin = urlsplit(request.headers.get("origin", ""))
        if origin.hostname not in LOCAL or origin.scheme not in ("http", "https"):
            raise HTTPException(403, "Open setup in a local browser.")

    def status(shown: str = ""):
        """`key` and `active` are the newest session, as before there could be several."""
        last = next(reversed(opened.values()), None)
        return {
            "enabled": True,
            "key": last.key if last else "",
            "active": last.settings if last else None,
            "opened": shown,
            "sessions": [
                {"key": o.key, "kind": kind(o.settings), "settings": o.settings} for o in opened.values()
            ],
        }

    async def open_one(settings: Settings, folder: Path) -> Opened:
        made = False
        try:
            async with AsyncExitStack() as opening:
                if settings.registration:
                    root.mkdir(parents=True, exist_ok=True)
                    folder.mkdir()
                    made = True
                    await asyncio.to_thread(bundle.unpack, Path(settings.registration), folder)
                    settings = settings.model_copy(update={"registration": ""})  # now in the session
                if settings.mode == "view":
                    store, source = Store(folder), None
                else:
                    if settings.mode == "new" and not made:
                        folder.mkdir(parents=True, exist_ok=False)
                    args = argparse.Namespace(**settings.model_dump(), session=folder)
                    args.watch = list(map(Path, settings.watch))
                    store, source = prepare(args)
                opening.callback(store.close)
                inner = create_app(
                    store,
                    source,
                    folder,
                    focus,
                    resolve,
                    by_hand,
                    list(map(Path, settings.watch)),
                    search,
                    raw,
                    grid,
                    progress,
                    stitched,
                    runner(settings.host, settings.microscope_port)
                    if runner and settings.host and settings.mode != "view"
                    else None,
                    live,
                    cube,
                )
                if settings.mode != "view":
                    temporary = folder / f".{uuid4().hex}.tmp"
                    temporary.write_text(settings.model_dump_json(indent=2), encoding="utf-8")
                    temporary.replace(folder / SETTINGS)
                await opening.enter_async_context(inner.router.lifespan_context(inner))
                one = Opened(uuid4().hex, settings, folder, inner, opening.pop_all())
        except BaseException as e:
            if made:  # only what this request just made
                shutil.rmtree(folder, ignore_errors=True)
            if not isinstance(e, (OSError, sqlite3.Error, ValueError)):
                raise
            raise HTTPException(400, f"Could not open the session. {e}") from e
        opened[one.key] = one
        return one

    @app.get("/api/setup")
    async def current():
        return status()

    @app.get("/api/setup/sessions")
    def choices():
        return {
            "root": str(root),
            "cwd": str(Path.cwd()),
            "today": str(date.today()),
            "dialog": dialog_kind() if windows else "",
            "sessions": sessions(root),
        }

    @app.post("/api/setup/choose")
    async def choose(request: Request, what: What = "any", start: str = ""):
        """Show the computer's own window and wait for the person. An empty path means they cancelled."""
        local(request)
        if not windows or not dialog_kind():
            raise HTTPException(404, "No window can be shown here.")
        try:
            path = await asyncio.to_thread(dialog.choose, what, start)
        except OSError as e:
            raise HTTPException(500, f"Could not open a window. {e}") from e
        if path is None:
            raise HTTPException(
                409, "A window for choosing files is already open. It may be behind this one."
            )
        return {"path": path}

    @app.post("/api/setup/folders")
    def browse(request: Request, path: str = "", files: bool = False):
        local(request)
        here = directory(path or ".")
        try:
            shown = sorted(
                (p for p in here.iterdir() if not p.name.startswith(".")), key=lambda p: p.name.casefold()
            )
            children = [p for p in shown if p.is_dir()]
            inside = [p.name for p in shown if files and past and past.readable(p) and p.is_file()]
        except OSError as e:
            raise HTTPException(400, f"Cannot list {here}") from e
        return {
            "path": str(here),
            "parent": str(here.parent),
            "folders": [p.name for p in children],
            "files": inside,
            "separator": os.sep,
        }

    @app.post("/api/setup/inspect")
    def inspect(request: Request, path: str):
        """What an earlier experiment holds, and the exports found with it. Opens nothing."""
        local(request)
        target = existing(path)
        if past is None or (target.is_file() and not past.readable(target)):
            raise HTTPException(400, f"GloPTEM cannot read {target.name}.")
        try:
            found = past.inspect(target)
        except OSError as e:
            raise HTTPException(400, f"Cannot read {target}. ({e.strerror})") from e
        return {**asdict(found), "path": str(target), "name": folder_name(found.name, root)}

    @lru_cache(maxsize=1)
    def synthetic_twin():
        from gloptem.volume.twin import demo_payload

        return demo_payload()

    @app.post("/api/setup/twin-demo")
    def twin_demo(request: Request):
        local(request)
        return synthetic_twin()

    @app.post("/api/setup/volume")
    def open_volume(request: Request, path: str, reference: str, register: bool = True):
        local(request)
        from gloptem.volume.pipeline import review

        target = existing(path)
        if past is None:
            raise HTTPException(400, "File inspection is unavailable.")
        try:
            files = [Path(v.path) for v in past.inspect(target).volumes]
            parent = Path(reference)
            if parent not in files:
                raise HTTPException(400, "Choose a 3D reference from the selected files.")
            children = [p for p in files if p != parent] if register else []
            return review(parent, children, target.name if children else parent.name)
        except (ValueError, OSError, RuntimeError) as e:
            raise HTTPException(400, f"Cannot open these volumes. {e}") from e

    @app.post("/api/setup/start")
    async def start(request: Request, settings: Settings):
        local(request)
        async with lock:
            folder = await asyncio.to_thread(validate, root, settings)
            already = next((o for o in opened.values() if o.folder == folder), None)
            if already:  # opening it again just goes to its tab
                return status(already.key)
            if len(opened) >= MAX_OPEN:
                raise HTTPException(409, f"{MAX_OPEN} sessions are open. Close one first.")
            if kind(settings) == "live" and any(kind(o.settings) == "live" for o in opened.values()):
                raise HTTPException(
                    409, "The microscope is already being logged in another tab. Close that first."
                )
            return status((await open_one(settings, folder)).key)

    @app.post("/api/setup/import")
    async def import_file(request: Request, filename: str = ""):
        """Open an exported bundle sent as the request body, as a saved session in the sessions folder."""
        local(request)
        async with lock:
            if len(opened) >= MAX_OPEN:
                raise HTTPException(409, f"{MAX_OPEN} sessions are open. Close one first.")
            root.mkdir(parents=True, exist_ok=True)
            handle, temporary = tempfile.mkstemp(dir=root, prefix=".import-", suffix=".zip")
            part = Path(temporary)
            folder: Path | None = None
            try:
                size = 0
                with os.fdopen(handle, "wb") as out:
                    async for chunk in request.stream():
                        size += len(chunk)
                        if size > MAX_IMPORT:
                            raise HTTPException(413, "That file is too large to open here.")
                        out.write(chunk)
                manifest = await asyncio.to_thread(lambda: bundle.read(part)[0])
                name = folder_name(
                    manifest.get("name") or filename.removesuffix(".zip").removesuffix(".gloptem"), root
                )
                folder = root / name
                await asyncio.to_thread(bundle.unpack, part, folder)
                one = await open_one(Settings(name=name, mode="view"), folder)
            except bundle.BundleError as e:
                raise HTTPException(400, str(e)) from e
            except BaseException:
                if folder is not None and not any(o.folder == folder for o in opened.values()):
                    shutil.rmtree(folder, ignore_errors=True)  # only what this request just made
                raise
            finally:
                part.unlink(missing_ok=True)
            return status(one.key)

    @app.post("/api/setup/stop")
    async def stop(request: Request, session_key: str):
        local(request)
        async with lock:
            one = opened.pop(session_key, None)
            if one is None:
                raise HTTPException(409, "That session is already closed. Refresh the page.")
            await one.close.aclose()
            return status()

    static = StaticFiles(directory=STATIC, html=True, check_dir=False)

    async def dispatch(scope: Scope, receive: Receive, send: Send):
        """Send /api/s/<key>/x to that session's /api/x. With one session open, /api/x goes to it as well."""
        socket = scope["type"] == "websocket"
        if scope["path"].startswith("/api/"):
            path, target = scope["path"], None
            if path.startswith(PREFIX):
                key, _, rest = path[len(PREFIX) :].partition("/")
                target, path = opened.get(key), "/api/" + rest
            elif len(opened) == 1:
                target = next(iter(opened.values()))
            if target is not None:
                await target.app({**scope, "path": path, "raw_path": path.encode()}, receive, send)
                return
            if not socket:
                raise HTTPException(404, "No session is open.")
        if socket:
            await send({"type": "websocket.close", "code": 1000})
        else:
            await static(scope, receive, send)

    app.mount("/", dispatch)
    return app
