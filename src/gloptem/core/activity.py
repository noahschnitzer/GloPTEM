"""The log of a session: everything that happened, in words, for people to read.

Most of it is told by the records, so any session has a log, however old. What no record holds, such as a
comparison that failed, is kept in `activity.jsonl` in the session folder, one entry per line. Nothing is
calculated from the log, so losing that file loses only the story.
"""

import json
import math
import threading
from collections.abc import Iterable
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from gloptem.core.models import (
    Acquisition,
    AnyRecord,
    Calibration,
    ClockOffset,
    Correlation,
    Event,
    GridPlan,
    ImageDecision,
    Match,
    MatchDecision,
    Note,
    Session,
    Solution,
    StateSample,
)

FILE = "activity.jsonl"
Kind = Literal["file", "match", "position", "decision", "microscope", "problem", "program"]
MODALITIES = {
    "stem_image": "STEM image",
    "eds": "EDS",
    "eels": "EELS",
    "4dstem": "4D-STEM",
    "diffraction": "Diffraction",
}
MOVED = 1e-9  # metres on the map; smaller corrections are not worth a line
STAGE_STEP = 50e-9  # metres; readings differ by less while the stage is still
DEFOCUS_STEP = 1e-9


@dataclass(frozen=True)
class Entry:
    time: str  # ISO, UTC
    kind: Kind
    text: str
    detail: str = ""
    about: tuple[str, ...] = ()  # identifiers of the images, the main one first
    pair: str = ""  # of an accepted comparison, so that its match is not told twice


class ActivityLog:
    """Use from one thread, except for `prepare`. Without a session folder, it is forgotten at the end."""

    def __init__(self, folder: Path | None = None):
        self._path = folder / FILE if folder and (folder / "session.sqlite").is_file() else None
        self._own = _read(self._path) if self._path else []
        self._accepted = {e.pair for e in self._own if e.pair}
        self._teller = Teller()
        self._entries: list[Entry] | None = None  # in the order they became known, once prepared
        self._asked = False
        self._late: list[AnyRecord] = []  # saved while it was being prepared
        self._lock = threading.Lock()

    def add(self, kind: Kind, text: str, detail: str = "", about: Iterable[str] = (), pair: str = "") -> None:
        """Keep something that no record tells."""
        entry = Entry(datetime.now(UTC).isoformat(), kind, text, detail, tuple(about), pair)
        with self._lock:
            if pair:
                self._accepted.add(pair)
            self._own.append(entry)
            if self._entries is not None:
                self._entries.append(entry)
        if self._path:
            try:
                with self._path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(asdict(entry)) + "\n")
            except OSError:
                pass  # a full or read-only disk must not stop the session

    def follow(self, record: AnyRecord) -> None:
        """A record was saved just now."""
        if not self._asked:
            return  # it will be among the saved ones when someone asks
        with self._lock:
            if self._entries is None:
                self._late.append(record)
            else:
                self._entries += self._tell(record)

    def started(self) -> bool:
        return self._entries is not None

    def entries(self) -> list[Entry]:
        return self._entries or []

    def ask(self) -> bool:
        """Before taking a copy of the saved records for `prepare`. False if someone has asked already."""
        first, self._asked = not self._asked, True
        return first

    def prepare(self, records: Iterable[AnyRecord]) -> None:
        """Tell the story of the saved records. Slow for a long session, so this may run in another thread."""
        told = [e for r in records for e in self._tell(r)]
        with self._lock:
            entries = sorted([*told, *self._own], key=lambda e: datetime.fromisoformat(e.time))
            entries += [e for r in self._late for e in self._tell(r)]
            self._late.clear()
            self._entries = entries

    def _tell(self, record: AnyRecord) -> list[Entry]:
        return [
            replace(e, pair="")
            for e in self._teller.tell(record)
            if e.pair not in self._accepted or not e.pair
        ]


def _read(path: Path) -> list[Entry]:
    found = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    for line in lines:
        try:
            values = json.loads(line)
            entry = Entry(**{**values, "about": tuple(values.get("about", ()))})
            datetime.fromisoformat(entry.time)
            found.append(entry)
        except (ValueError, TypeError, AttributeError):
            continue  # cut short by a crash
    return found


class Teller:
    """Puts records into words. Give it every record in order, as some only make sense after earlier ones."""

    def __init__(self):
        self._names: dict[str, str] = {}
        self._matches: dict[str, Match] = {}
        self._places: dict[str, tuple[float, float]] = {}
        self._reference = ""
        self._latest: datetime | None = None
        self._before: dict[str, object] = {}  # the last reading of the microscope
        self._told: dict[str, object] = {}  # each of its values when last put into words

    def tell(self, r: AnyRecord) -> list[Entry]:
        if isinstance(r, Event | Note | StateSample):
            when = r.time
        else:  # files are read before they are saved, so keep to the order of saving
            when = self._latest = max(r.recorded_at, self._latest or r.recorded_at)
        return [replace(e, time=when.isoformat()) for e in self._words(r)]

    def _name(self, image: str) -> str:
        return self._names.get(image, "an image")

    def _some(self, images: tuple[str, ...]) -> str:
        return self._name(images[0]) if len(images) == 1 else f"{len(images)} images"

    def _words(self, r: AnyRecord) -> list[Entry]:
        def entry(kind: Kind, text: str, detail: str = "", *about: str, pair: str = "") -> list[Entry]:
            return [Entry("", kind, text, detail, about, pair)]

        if isinstance(r, Session):
            people = [
                f"operator {r.operator}" * bool(r.operator),
                f"specimen {r.specimen}" * bool(r.specimen),
            ]
            return entry("program", f"Session {r.name} created", ", ".join(filter(None, people)))
        if isinstance(r, ClockOffset):
            return entry("program", f"{r.computer} clock corrected by {r.offset_s:+g} s")
        if isinstance(r, Calibration):
            how = "measured" if r.measured else "assumed, not measured"
            return entry("program", f"{r.scan_system} axis directions set", how)
        if isinstance(r, Acquisition):
            self._names[r.id] = r.name
            facts = [MODALITIES.get(r.modality, r.modality)]
            if r.shape and r.pixel_size:
                facts.append(f"{length(r.shape[0] * r.pixel_size[0])} wide")
            facts.append(f"taken {r.time_start:%Y-%m-%d %H:%M:%S}")
            if r.scanned is not None and r.scanned < 0.99:
                facts.append(f"incomplete, {100 * r.scanned:.0f}% scanned")
            return entry("file", f"{r.name} added", ", ".join(facts), r.id)
        if isinstance(r, Match):
            self._matches[r.id] = r
            child, parent = self._name(r.child_id), self._name(r.parent_id)
            if r.id.startswith("region-"):
                text = f"{child} placed on {parent}"
                return entry(
                    "match", text, "from the scan area recorded in its file", r.child_id, r.parent_id
                )
            if r.method == "manual":
                return entry("match", f"{child} placed by hand on {parent}", "", r.child_id, r.parent_id)
            return entry(
                "match",
                f"{child} matched to {parent}",
                "",
                r.child_id,
                r.parent_id,
                pair=f"{child} ↔ {parent}",
            )
        if isinstance(r, MatchDecision):
            match = self._matches.get(r.match_id)
            did = "accepted" if r.accepted else "rejected"
            if match is None:
                return entry("decision", f"{r.author} {did} a match")
            text = (
                f"{r.author} {did} the match of {self._name(match.child_id)} to {self._name(match.parent_id)}"
            )
            return entry("decision", text, "", match.child_id, match.parent_id)
        if isinstance(r, ImageDecision):
            did = [] if r.removed is None else ["removed" if r.removed else "restored"]
            if r.group is not None:
                did.append(f"grouped as {r.group}" if r.group else "ungrouped")
            text = (
                f"{r.author} {' and '.join(did) or 'changed nothing about'} {self._some(r.acquisition_ids)}"
            )
            if r.group:
                text = text.replace(f"grouped as {r.group} ", "grouped ") + f" as {r.group}"
            return entry("decision", text, r.reason, *r.acquisition_ids)
        if isinstance(r, Event):
            kind = "problem" if r.kind == "error" else "microscope"
            return entry(kind, r.detail or r.kind.capitalize(), "" if r.kind == "error" else r.kind)
        if isinstance(r, Note):
            about = [r.acquisition_id] if r.acquisition_id else []
            on = f" on {self._name(about[0])}" if about else ""
            return entry("decision", r.text, f"comment by {r.author}{on}", *about)
        if isinstance(r, Solution):
            return self._solution(r)
        if isinstance(r, GridPlan):
            text = f"{r.author} planned a {r.rows} × {r.columns} grid on {self._name(r.parent_id)}"
            detail = f"{len(r.cells)} cells of {r.pixels} pixels, {r.overlap:.0%} shared with each neighbour"
            return entry("decision", text, detail, r.parent_id)
        return self._reading(r)

    def _solution(self, r: Solution) -> list[Entry]:
        """Only what changed: every new file gives a solution, and most leave the older images alone."""
        found = []
        if r.reference_id != self._reference:
            text = f"{self._name(r.reference_id)} is now the reference image"
            found.append(Entry("", "position", text, "positions are measured from it", (r.reference_id,)))
        places = {p.acquisition_id: p.position for p in r.placements}
        moved = {i: math.dist(p, self._places[i]) for i, p in places.items() if i in self._places}
        moved = {i: d for i, d in moved.items() if d > MOVED}
        if moved and r.reference_id == self._reference:
            most = max(moved, key=lambda i: moved[i])
            text = f"{self._some(tuple(moved))} moved on the map"
            detail = f"by {length(moved[most])}" if len(moved) == 1 else f"by up to {length(moved[most])}"
            found.append(Entry("", "position", text, detail, (most,)))
        self._reference, self._places = r.reference_id, places
        return found

    def _reading(self, r: StateSample) -> list[Entry]:
        """A value is told once two readings agree on it, not while it is still changing."""
        s, o = r.stage, r.optics
        still = None not in (s.x, s.y, s.z) and not r.stage_moving
        now: dict[str, object] = {
            "stage": (s.x, s.y, s.z) if still else None,
            "Defocus": o.defocus,
            "Field of view": r.scan_field_of_view,
            "High tension": o.high_tension,
            "Spot size": o.spot_size,
            "Mode": r.optical_mode,
            "Projector": r.projector_mode,
            "Beam": None if r.beam_blanked is None else "blanked" if r.beam_blanked else "on",
        }
        found = [] if self._before else [Entry("", "microscope", "Microscope readings started")]
        for name, value in now.items():
            if value is None or not _same(name, value, self._before.get(name)):
                continue
            if name not in self._told:
                self._told[name] = value
            elif not _same(name, value, self._told[name]):
                self._told[name] = value
                found.append(Entry("", "microscope", _say(name, value)))
        self._before = now
        return found


def _same(name: str, a: object, b: object) -> bool:
    if isinstance(a, tuple) and isinstance(b, tuple):
        return math.dist(a, b) < STAGE_STEP
    if isinstance(a, float) and isinstance(b, float):
        return abs(a - b) < DEFOCUS_STEP if name == "Defocus" else math.isclose(a, b, rel_tol=1e-3)
    return a == b


def _say(name: str, value: object) -> str:
    if isinstance(value, tuple):
        x, y, z = (f"{v * 1e6:.2f}" for v in value)
        return f"Stage moved to x {x}, y {y}, z {z} µm"
    if name == "Defocus" and isinstance(value, float):
        return f"Defocus set to {value * 1e9:+.1f} nm"
    if name == "Field of view" and isinstance(value, float):
        return f"Field of view set to {length(value)}"
    if name == "High tension" and isinstance(value, float):
        return f"High tension set to {value / 1e3:g} kV"
    return f"{name} {value}" if name == "Beam" else f"{name} set to {value}"


def comparison(update: Correlation, about: Iterable[str] = ()) -> dict:
    """What `ActivityLog.add` needs to tell a finished comparison of two images."""
    child, _, parent = update.pair.partition(" ↔ ")
    facts = [] if update.score is None else [f"peak {update.score:.3f}"]
    facts += [f"{update.seconds:.1f} s"] if update.seconds else []
    matched = update.outcome == "Accepted"
    if matched:
        text = f"{child} matched to {parent}"
    else:
        text = f"{child} {'not compared' if update.phase == 'Not compared' else 'not matched'} with {parent}"
        facts.insert(0, update.outcome)
    return {
        "kind": "match",
        "text": text,
        "detail": ", ".join(facts),
        "about": tuple(about),
        "pair": update.pair if matched else "",
    }


def length(metres: float) -> str:
    scale, unit = (1e6, "µm") if metres >= 1e-6 else (1e9, "nm") if metres >= 1e-9 else (1e12, "pm")
    return f"{metres * scale:.3g} {unit}"
