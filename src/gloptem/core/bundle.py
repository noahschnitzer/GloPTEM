"""Save a session as one file, and open it again quickly.

A bundle is a zip holding what the program builds, in the formats it already uses:

    manifest.json    what this is: format, version, name, counts, the latest solution
    records.jsonl    every record, one per line, in the order saved (the format of examples/session/)
    placements.csv   the latest placements as a table, for spreadsheets and other programs
    activity.jsonl   what happened that no record tells, for the log (see activity.py)
    previews/        the pictures for the map, as in a session folder (left out if not wanted)

`records.jsonl` is the whole truth. `placements.csv` is only a readable copy of the latest `Solution`.
Opening a bundle makes a normal session folder (`session.sqlite` and `previews/`), so everything that opens a
session opens it. Coordinates follow the conventions at the top of models.py; the CSV names its units.
"""

import csv
import io
import json
import math
import os
import tempfile
import zipfile
from collections import Counter
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from gloptem.core import activity
from gloptem.core.models import Acquisition, AnyRecord, GloptemRecord, Placement, Session, Solution
from gloptem.core.store import Store

FORMAT = "gloptem-bundle"
VERSION = 1
SUFFIX = ".gloptem.zip"
RECORDS, MANIFEST, PLACEMENTS = "records.jsonl", "manifest.json", "placements.csv"
Which = Literal["all", "latest"]

COLUMNS = (
    "acquisition_id",
    "name",
    "modality",
    "support",
    "x_m",
    "y_m",
    "sigma_major_m",
    "sigma_minor_m",
    "stage_only_x_m",
    "stage_only_y_m",
    "rotation_deg",
    "pixel_size_m",
    "field_of_view_x_m",
    "field_of_view_y_m",
    "series_anchor_id",
    "survey_id",
    "source_path",
)


class BundleError(ValueError):
    """The file is not a bundle this version can open."""


def latest_solution(records: Iterable[AnyRecord]) -> Solution | None:
    return max((r for r in records if isinstance(r, Solution)), key=lambda s: s.version, default=None)


def file_name(records: Iterable[AnyRecord], when: datetime | None = None) -> str:
    """A safe name such as `Example_lamella_2027-01-20.gloptem.zip`."""
    records = list(records)
    session = next((r for r in records if isinstance(r, Session)), None)
    name = "".join(c if c.isalnum() or c in "-_" else "_" for c in (session.name if session else "session"))
    return f"{name.strip('_') or 'session'}_{(when or datetime.now(UTC)):%Y-%m-%d}{SUFFIX}"


def placement_rows(records: Iterable[AnyRecord]) -> list[dict[str, object]]:
    """One row for each placement of the latest solution. Empty if there is none."""
    records = list(records)
    solution = latest_solution(records)
    if solution is None:
        return []
    acquisitions = {r.id: r for r in records if isinstance(r, Acquisition)}
    return [_row(p, acquisitions.get(p.acquisition_id)) for p in solution.placements]


def _row(p: Placement, a: Acquisition | None) -> dict[str, object]:
    (sxx, sxy), (_, syy) = p.absolute
    mean, spread = (sxx + syy) / 2, math.hypot((sxx - syy) / 2, sxy)
    row: dict[str, object] = {
        "acquisition_id": p.acquisition_id,
        "name": a.name if a else "",
        "modality": a.modality if a else "",
        "support": p.support,
        "x_m": p.position[0],
        "y_m": p.position[1],
        "sigma_major_m": math.sqrt(max(mean + spread, 0.0)),
        "sigma_minor_m": math.sqrt(max(mean - spread, 0.0)),
        "stage_only_x_m": p.stage_position[0] if p.stage_position else "",
        "stage_only_y_m": p.stage_position[1] if p.stage_position else "",
        "series_anchor_id": p.series_anchor_id or "",
        "survey_id": (a.survey_id if a else None) or "",
        "source_path": (a.source_path if a else None) or "",
    }
    if p.pixel_to_specimen is not None:
        (a1, b1, _), (c1, d1, _) = p.pixel_to_specimen
        columns, rows = a.shape if a and a.shape else (None, None)
        across, down = (
            math.hypot(a1, c1),
            math.hypot(b1, d1),
        )  # specimen length of one column step, one row step
        row["rotation_deg"] = math.degrees(math.atan2(c1, a1))
        row["pixel_size_m"] = math.sqrt(abs(a1 * d1 - b1 * c1))
        row["field_of_view_x_m"] = across * columns if columns else ""
        row["field_of_view_y_m"] = down * rows if rows else ""
    return row


def write(
    records: Iterable[AnyRecord],
    target: Path,
    session: Path | None = None,
    solutions: Which = "all",
    previews: bool = True,
    when: datetime | None = None,
) -> dict:
    """Write the bundle and return its manifest.

    session: the session folder, for the log and previews. Without it there are none.
    solutions: "latest" leaves out older versions of the solution, which makes the file a little smaller.
    """
    records = list(records)
    newest = latest_solution(records)
    if solutions == "latest":
        records = [r for r in records if not isinstance(r, Solution) or r is newest]
    folders = (
        [d for d in sorted((session / "previews").glob("*")) if d.is_dir()] if previews and session else []
    )
    named = {r.id for r in records if isinstance(r, Acquisition)}
    folders = [d for d in folders if d.name in named]
    session_record = next((r for r in records if isinstance(r, Session)), None)
    manifest = {
        "format": FORMAT,
        "version": VERSION,
        "exported_at": (when or datetime.now(UTC)).isoformat(),
        "name": session_record.name if session_record else "",
        "records": len(records),
        "counts": dict(sorted(Counter(r.type for r in records).items())),
        "solutions": solutions,
        "latest_solution": newest.version if newest else None,
        "reference_id": newest.reference_id if newest else None,
        "previews": [d.name for d in folders],
    }
    table = io.StringIO(newline="")
    writer = csv.writer(table, lineterminator="\n")
    writer.writerow(COLUMNS)
    writer.writerows([row.get(c, "") for c in COLUMNS] for row in placement_rows(records))
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(MANIFEST, json.dumps(manifest, indent=2) + "\n")
        z.writestr(RECORDS, "".join(r.model_dump_json() + "\n" for r in records))
        z.writestr(PLACEMENTS, table.getvalue())
        if session and (session / activity.FILE).is_file():
            z.write(session / activity.FILE, activity.FILE)
        for folder in folders:
            for file in sorted(folder.iterdir()):
                if file.is_file():
                    z.write(file, f"previews/{folder.name}/{file.name}")
    return manifest


def data_folder(records: Iterable[AnyRecord], watched: Iterable[Path] = ()) -> Path | None:
    """The folder that holds all the raw files, or the one folder being followed. None if there is none."""
    paths = (Path(r.source_path) for r in records if isinstance(r, Acquisition) and r.source_path)
    parents = {p.parent for p in paths if p.is_absolute() and p.is_file()}
    if not parents:  # as when the records come from another computer
        parents = {p if p.is_dir() else p.parent for p in watched}
        if len(parents) != 1:
            return None
    try:
        folder = Path(os.path.commonpath(parents))
    except ValueError:  # on different drives
        return None
    return None if folder in (Path(folder.anchor), Path.home(), *Path.home().parents) else folder


def save_beside(records: Iterable[AnyRecord], folder: Path, session: Path | None = None) -> Path:
    """Write the results, without pictures, into the folder of the raw files. Never replaces a file."""
    records = list(records)
    handle, name = tempfile.mkstemp(dir=folder, prefix=".gloptem-", suffix=".tmp")
    os.close(handle)
    part = Path(name)
    try:
        write(records, part, session, previews=False)
        wanted = file_name(records)
        target, n = folder / wanted, 2
        while True:
            try:
                target.touch(exist_ok=False)  # takes the name, so that nothing can be replaced
                break
            except FileExistsError:
                target, n = folder / f"{wanted.removesuffix(SUFFIX)}-{n}{SUFFIX}", n + 1
        part.chmod(target.stat().st_mode)  # a temporary file is private, but colleagues may need this one
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)
    return target


def read(path: Path) -> tuple[dict, list[AnyRecord]]:
    """The manifest and records of a bundle, checked."""
    try:
        with zipfile.ZipFile(path) as z:
            manifest = json.loads(z.read(MANIFEST))
            lines = z.read(RECORDS).decode("utf-8").splitlines()
    except (zipfile.BadZipFile, KeyError, json.JSONDecodeError, UnicodeDecodeError) as e:
        raise BundleError(f"{path} is not a GloPTEM bundle ({e})") from e
    if manifest.get("format") != FORMAT:
        raise BundleError(f"{path} is not a GloPTEM bundle")
    if not isinstance(manifest.get("version"), int) or manifest["version"] > VERSION:
        raise BundleError(f"{path} was made by a newer GloPTEM (bundle version {manifest.get('version')})")
    try:
        records = [GloptemRecord.model_validate_json(line).root for line in lines if line.strip()]
    except ValueError as e:
        raise BundleError(f"{path} holds a record this version cannot read: {e}") from e
    if len(records) != manifest.get("records"):
        raise BundleError(f"{path} is incomplete: {len(records)} records, expected {manifest.get('records')}")
    return manifest, records


def unpack(path: Path, folder: Path) -> list[AnyRecord]:
    """Make a normal session folder from a bundle. Refuses to add to one that already holds a session."""
    manifest, records = read(path)
    if (folder / "session.sqlite").exists():
        raise FileExistsError(f"{folder} already holds a session")
    store = Store(folder, create=True)
    try:
        for record in records:
            store.add(record)
    finally:
        store.close()
    with zipfile.ZipFile(path) as z:
        if activity.FILE in z.namelist():
            (folder / activity.FILE).write_bytes(z.read(activity.FILE))
        for info in z.infolist():
            parts = Path(info.filename).parts
            if info.is_dir() or len(parts) != 3 or parts[0] != "previews" or ".." in parts:
                continue
            if parts[1] not in manifest.get("previews", []):
                continue
            out = folder / "previews" / parts[1] / parts[2]
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(z.read(info))
    return records
