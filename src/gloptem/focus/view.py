"""Everything the Focus panel and `gloptem focus --at` show, worked out from a session's records."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from math import degrees

from gloptem.core.models import AnyRecord
from gloptem.focus.points import Point, Target, collect, comparable, groups, register, target_at
from gloptem.focus.predict import SURFACES, Prediction, is_covered, next_place, predict

CELLS = 40  # along each side of the coverage map


@dataclass(frozen=True)
class Shown:
    id: str  # of the last image
    name: str
    images: tuple[str, ...]  # ids
    time: datetime
    x: float
    y: float
    defocus: float
    status: str  # "in focus", "not confirmed" or "left out"


@dataclass(frozen=True)
class Conditions:
    """Points can be compared only under the same ones."""

    group: int
    label: str
    points: int


@dataclass(frozen=True)
class View:
    conditions: tuple[Conditions, ...]
    group: int | None  # the one shown. None if nothing was focused under the latest conditions
    latest: str | None  # the conditions now
    latest_group: int | None
    time: datetime | None  # when a prediction is for
    stage: tuple[float, float] | None  # latest reading, if it was under the conditions shown
    positions: str  # what the points are placed by
    points: tuple[Shown, ...]
    covered: tuple[tuple[bool, ...], ...]  # rows from the bottom of the box up
    prediction: Prediction | None
    next_place: tuple[float, float] | None  # where to focus to predict better at the target
    skipped: int  # images that could not be used


def view(
    records: Sequence[AnyRecord],
    leave_out: Sequence[str] = (),
    confirm: Sequence[str] = (),
    specimen: str = "lamella",
    group: int | None = None,
    at: tuple[float, float] | None = None,
    box: tuple[float, float, float] | None = None,
) -> View:
    """Lengths are metres, in stage coordinates.

    group: which conditions to show, from `conditions`. The latest ones by default.
    at: where to predict. box: left, bottom and width of the square whose coverage is wanted.
    """
    points, skipped = collect(records, leave_out, confirm)
    if not points:
        return View((), None, None, None, None, None, "stage readings", (), (), None, at, len(skipped))
    found = groups(points)
    now = target_at(records, points, *_latest_place(records, points))
    latest = next((n for n, g in enumerate(found) if comparable(g[-1], now)), None)
    if group is None or not 0 <= group < len(found):
        group = latest
    current = group == latest
    shown = [] if group is None else found[group]
    placed, positions = register(shown, records)
    used = [p for p in placed if p.confirmed]

    prediction = None
    # Under earlier conditions, predict for when they were last used.
    time = now.time if current else shown[-1].time
    if at is not None:
        if current:
            target = target_at(records, points, *at)
            prediction = predict(used or points, target, SURFACES[specimen])
        else:
            prediction = predict(placed, target_at([], placed, *at), SURFACES[specimen])
    covered = ()
    if box is not None and used:
        left, bottom, width = box
        steps = [(n + 0.5) * width / CELLS for n in range(CELLS)]
        covered = tuple(tuple(is_covered(used, left + dx, bottom + dy) for dx in steps) for dy in steps)
    return View(
        conditions=tuple(Conditions(n, _describe(g[-1]), len(g)) for n, g in enumerate(found)),
        group=group,
        latest=_describe(now),
        latest_group=latest,
        time=time,
        stage=(now.x, now.y) if current else None,
        positions=positions,
        points=tuple(Shown(p.id, p.name, p.images, p.time, p.x, p.y, p.defocus, _status(p)) for p in placed),
        covered=covered,
        prediction=prediction,
        next_place=next_place(used, *at) if at and current else None,
        skipped=len(skipped),
    )


def _latest_place(records: Sequence[AnyRecord], points: Sequence[Point]) -> tuple[float, float]:
    last = points[-1]
    states = (
        r for r in records if r.type == "state" and r.time > last.time and None not in (r.stage.x, r.stage.y)
    )
    newest = max(states, key=lambda s: s.time, default=None)
    if newest is None or newest.stage.x is None or newest.stage.y is None:
        return last.x, last.y
    return newest.stage.x, newest.stage.y


def _status(p: Point) -> str:
    return "in focus" if p.confirmed else "left out" if p.left_out else "not confirmed"


def _describe(p: Point | Target) -> str:
    stage, optics = p.stage, p.optics
    parts = [
        f"{name} {degrees(angle):.1f}\N{DEGREE SIGN}"
        for name, angle in (
            ("\N{GREEK SMALL LETTER ALPHA}", stage.alpha),
            ("\N{GREEK SMALL LETTER BETA}", stage.beta),
        )
        if angle is not None
    ]
    if stage.z is not None:
        parts.append(f"z {stage.z * 1e6:.2f} \N{MICRO SIGN}m")
    if optics.convergence_angle is not None:
        parts.append(f"{optics.convergence_angle * 1e3:.1f} mrad")
    if optics.high_tension is not None:
        parts.append(f"{optics.high_tension / 1e3:.0f} kV")
    return ", ".join(parts) or "not reported"
