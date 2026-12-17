"""Look at files from an earlier experiment before opening them: what is there, and is it registered?"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from gloptem.capture.readers import SUFFIXES, find_files
from gloptem.capture.tomogram import VolumeInfo, volume_info
from gloptem.core import bundle
from gloptem.core.models import Acquisition, AnyRecord, Match


@dataclass(frozen=True)
class Export:
    """A saved registration. File names tell what it covers here; opening it checks the contents."""

    path: str
    name: str = ""
    exported_at: str = ""
    images: int = 0
    matches: int = 0
    covered: int = 0  # files found here that it already holds
    problem: str = ""  # why it cannot be used


@dataclass(frozen=True)
class Found:
    name: str  # to suggest for the session
    watch: (
        str  # what to read: the folder, or one file. Empty if an export has none of its raw files beside it
    )
    files: int
    exports: list[Export] = field(default_factory=list)  # the best one first
    volumes: list[VolumeInfo] = field(default_factory=list)


def readable(path: Path) -> bool:
    return path.suffix.lower() in SUFFIXES or path.name.endswith(bundle.SUFFIX)


def inspect(path: Path) -> Found:
    """Read exports and MRC headers without loading image arrays."""
    chosen = path if path.name.endswith(bundle.SUFFIX) else None
    folder = path if path.is_dir() else path.parent
    # A folder is searched all the way down. Beside one file, only its own folder is: it may be in Downloads.
    files = (
        find_files([folder])
        if path.is_dir()
        else find_files(sorted(p for p in folder.iterdir() if p.is_file()))
    )
    names = {p.name for p in files}
    found = []
    for export in (
        [chosen] if chosen else (folder.rglob if path.is_dir() else folder.glob)(f"*{bundle.SUFFIX}")
    ):
        if not export.name.startswith("."):
            found.append(_export(export, names, None if path.is_dir() or chosen else path.name))
    found = [e for e in found if e]
    found.sort(key=lambda e: (not e.problem, e.covered, e.exported_at), reverse=True)
    usable = next((e for e in found if not e.problem), None)
    if chosen:
        watch, count = (folder, len(files)) if usable and usable.covered else (None, 0)
    elif usable:
        watch, count = folder, len(files)  # the export covers the experiment, not only this file
    else:
        watch, count = path, len(files) if path.is_dir() else 1
    name = usable.name if usable and usable.name else path.name if path.is_dir() else path.name.split(".")[0]
    selected = files if path.is_dir() else [path]
    volumes = [info for p in selected if (info := volume_info(p)) is not None]
    volumes.sort(key=lambda v: -v.area)
    return Found(name, str(watch) if watch else "", count - len(volumes), found, volumes)


def _export(path: Path, names: set[str], about: str | None) -> Export | None:
    """about: a file that it must hold to be of interest."""
    try:
        manifest, records = bundle.read(path)
    except (bundle.BundleError, OSError) as e:
        return Export(str(path), problem=str(e))
    held = {file_name(r) for r in records if isinstance(r, Acquisition)}
    if about and about not in held:
        return None
    return Export(
        str(path),
        str(manifest.get("name") or ""),
        str(manifest.get("exported_at") or ""),
        sum(isinstance(r, Acquisition) for r in records),
        sum(isinstance(r, Match) for r in records),
        len(held & names),
    )


def file_name(a: Acquisition) -> str:
    """Of its raw file, which another kind of computer may have written down."""
    return re.split(r"[\\/]", a.source_path or "")[-1]


def raw_files(records: Iterable[AnyRecord], folders: list[Path]) -> list[Path]:
    """Where the raw files of saved images may be now: where they were, or anywhere in the folders by name.

    Names can repeat between folders, so this may find too many. Identifiers decide once they are read.
    """
    here: dict[str, list[Path]] = {}
    for path in find_files(folders):
        here.setdefault(path.name, []).append(path)
    found: dict[Path, None] = {}  # in order, once each
    for a in records:
        if isinstance(a, Acquisition) and a.source_path:
            before = Path(a.source_path)
            for path in [before] if before.is_file() else here.get(file_name(a), []):
                found[path] = None
    return list(found)
