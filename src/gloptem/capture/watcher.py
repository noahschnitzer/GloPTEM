"""Notice new microscope files once they are completely written.

Looks at the folder every so often rather than asking the operating system for changes, because that also
works on network drives.
"""

import threading
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import suppress
from datetime import datetime
from pathlib import Path

from gloptem.capture.readers import ReadError, Recording, find_files, read


class Watcher:
    """Finds files saved since a given time, so that nothing is missed if GloPTEM is restarted."""

    def __init__(
        self,
        folders: list[Path],
        since: datetime,
        problem: Callable[[str], None] = print,
        settle: float = 3.0,
        patience: float = 600.0,
        progress: Callable[[str, int, str], None] | None = None,
    ):
        # The file server's clock may be a little behind.
        self._folders, self._since, self._problem = folders, since.timestamp() - 60, problem
        self._settle = settle  # seconds a file must stay the same size
        self._patience = patience  # seconds to keep trying a file that cannot be read
        self._progress = progress
        self._seen: dict[Path, tuple[tuple, float]] = {}  # what it looked like, and since when
        self._done: dict[Path, tuple] = {}
        self._missing: set[Path] = set()
        self.waiting: list[str] = []  # names of files still to be read, in order, without the one in hand

    def skip(self, paths: Iterable[Path]) -> None:
        """These have been read already. One that changes is read again."""
        known = {p.resolve() for p in paths}
        for path in find_files(self._folders) if known else []:
            if path.resolve() in known:
                with suppress(OSError):
                    self._done[path] = _state(path)

    def run(
        self, stop: threading.Event, interval: float = 1.0, between: Callable[[], None] | None = None
    ) -> Iterator[list[Recording]]:
        """between: called after each look, for other work on this thread."""
        while not stop.is_set():
            yield from self.look()
            if between:
                between()
            stop.wait(interval)

    def look(self) -> Iterator[list[Recording]]:
        """Read whatever has become ready since the last look, oldest first."""
        now = time.monotonic()
        changed = self._changed()
        pending = len(changed)
        order = sorted(changed.items(), key=lambda item: item[1][1])
        left = [path for path, _ in order]
        self.waiting = [p.name for p in left]
        for path, state in order:
            known, since = self._seen.get(path, (None, now))
            if known != state:
                self._seen[path] = (state, now)
                continue
            waited = now - since
            if waited < self._settle:
                continue
            self.waiting = [p.name for p in left if p != path]
            if self._progress:
                self._progress("Reading", pending, path.name)
            try:
                if path.suffix.lower() == ".mrc" and path.stem.startswith("Velox-") and len(state) < 4:
                    raise ReadError(f"{path.name}: its .xml file has not been saved yet")
                recordings = read(path)
            except ReadError as e:
                # A large scan can keep its full size while it is still being filled in, so keep trying.
                if waited > self._patience:
                    self._finish(path, state)
                    left.remove(path)
                    pending -= 1
                    if self._progress:
                        self._progress("Skipped", pending, path.name)
                    self._problem(f"Gave up on {e}")
                continue
            self._finish(path, state)
            left.remove(path)
            yield recordings
            pending -= 1
        self.waiting = [p.name for p in left]
        if self._progress:
            if self._missing:
                self._progress(
                    "Folder unavailable · retrying", pending, ", ".join(p.name for p in sorted(self._missing))
                )
            elif pending:
                self._progress("Waiting for files to finish writing", pending, "")
            else:
                self._progress("Up to date", 0, "")

    def _finish(self, path: Path, state: tuple) -> None:
        self._done[path] = state
        del self._seen[path]

    def _changed(self) -> dict[Path, tuple]:
        found = {}
        for folder in self._folders:
            if not folder.exists():
                if folder not in self._missing:
                    self._missing.add(folder)
                    self._problem(f"Cannot reach {folder}. Still trying.")
                continue
            self._missing.discard(folder)
            for path in find_files([folder]):
                try:
                    state = _state(path)
                except OSError:
                    continue  # renamed or removed just now
                if state[1] >= self._since and self._done.get(path) != state:
                    found[path] = state
        return found


def _state(path: Path) -> tuple:
    info = path.stat()
    state = (info.st_size, info.st_mtime)
    beside = path.with_suffix(".xml")
    if beside.exists():
        more = beside.stat()
        state += (more.st_size, more.st_mtime)
    return state
