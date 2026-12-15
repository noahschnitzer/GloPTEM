"""Append-only storage for one session."""

import sqlite3
from pathlib import Path

from gloptem.core.models import AnyRecord, GloptemRecord, StoredRecord

_TABLE = """
CREATE TABLE IF NOT EXISTS records (
    seq  INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL,
    id   TEXT NOT NULL UNIQUE,
    json TEXT NOT NULL
)"""


class Store:
    """Each record is committed as it arrives, so a crash loses nothing already added.

    Use from one thread. There is deliberately no way to change or delete a record.
    """

    def __init__(self, folder: Path, create: bool = False):
        path = folder / "session.sqlite"
        if create:
            folder.mkdir(parents=True, exist_ok=True)
        elif not path.exists():
            raise FileNotFoundError(f"no session at {folder}")
        self._db = sqlite3.connect(path)
        self._db.execute(_TABLE)

    def add(self, record: AnyRecord) -> StoredRecord:
        with self._db:
            cursor = self._db.execute(
                "INSERT INTO records (type, id, json) VALUES (?, ?, ?)",
                (record.type, record.id, record.model_dump_json()),
            )
        assert cursor.lastrowid is not None
        return StoredRecord(seq=cursor.lastrowid, record=record)

    def all(self) -> list[StoredRecord]:
        rows = self._db.execute("SELECT seq, json FROM records ORDER BY seq")
        return [StoredRecord(seq=s, record=GloptemRecord.model_validate_json(j).root) for s, j in rows]

    def close(self) -> None:
        self._db.close()
