"""Turns the STEM images of a session into focus points: where the operator focused, and at what setting."""

from bisect import bisect_left
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from math import hypot, radians

import numpy as np

from gloptem.core.decisions import removed
from gloptem.core.models import (
    Acquisition,
    AnyRecord,
    Calibration,
    Match,
    Optics,
    Solution,
    StagePosition,
    StateSample,
)

SAME_PLACE = 30e-9  # metres; stage readings this close are one place
SAME_DEFOCUS = 0.1e-9  # metres; a smaller change is not a refocus
NEAR = timedelta(seconds=60)  # a state reading this close says which mode an image was taken in

# Focus points can be compared only if these agree: (part, name, tolerance in SI units)
FIXED = (
    ("stage", "alpha", radians(0.05)),
    ("stage", "beta", radians(0.05)),
    ("stage", "z", 20e-9),
    ("optics", "high_tension", 100.0),
    ("optics", "convergence_angle", 0.2e-3),
)


@dataclass(frozen=True)
class Point:
    """One stay at one place. Several images taken there count once."""

    id: str  # of the last image
    name: str
    images: tuple[str, ...]  # ids
    time: datetime
    order: int  # counts every stay, so the difference is the number of stage moves
    x: float
    y: float
    defocus: float  # the last one set here
    arrived: float | None  # defocus on arrival, which is what leaving the focus alone would give
    confirmed: bool  # False if the operator moved here and did not refocus, or said it was not in focus
    left_out: bool  # the operator said so
    leaving: float  # defocus of the last image here, in focus or not
    stage: StagePosition
    optics: Optics
    source: str  # defocus readings from different sources may not mean the same


@dataclass(frozen=True)
class Target:
    """A place to predict, with the conditions there."""

    x: float
    y: float
    time: datetime
    order: int
    stage: StagePosition
    optics: Optics
    source: str
    defocus: float | None = None  # the latest one known from the same source


def collect(
    records: Iterable[AnyRecord], leave_out: Sequence[str] = (), confirm: Sequence[str] = ()
) -> tuple[list[Point], dict[str, str]]:
    """Focus points in time order, and why any image was not used.

    leave_out, confirm: names or ids of images that the operator says were not, or were, in focus.
    """
    records = list(records)
    samples = sorted((r for r in records if isinstance(r, StateSample)), key=lambda s: s.time)
    times = [s.time for s in samples]
    points: list[Point] = []
    busy = None  # until when the scans so far were running
    skipped: dict[str, str] = {}
    gone = removed(records)
    images = sorted(
        (r for r in records if isinstance(r, Acquisition) and r.id not in gone), key=lambda a: a.time_start
    )
    for a in images:
        reason = _unusable(a, samples, times)
        if reason is not None:
            skipped[a.name] = reason
            continue
        assert a.stage.x is not None and a.stage.y is not None and a.optics.defocus is not None
        source = f"{a.scan_system} {'file' if a.state_match == 'embedded' else 'state log'}"
        new = Point(
            id=a.id,
            name=a.name,
            images=(a.id,),
            time=a.time_start,
            order=0,
            x=a.stage.x,
            y=a.stage.y,
            defocus=a.optics.defocus,
            arrived=None,
            confirmed=True,
            left_out=bool({a.id, a.name} & set(leave_out)),
            leaving=a.optics.defocus,
            stage=a.stage,
            optics=a.optics,
            source=source,
        )
        elsewhere = bool(points) and hypot(new.x - points[-1].x, new.y - points[-1].y) > SAME_PLACE
        if elsewhere and busy is not None and a.time_start < busy:
            # Velox gives an image saved a second time the time of saving, not of the scan.
            skipped[a.name] = "dated during a scan of another place, so probably an earlier image saved again"
            continue
        busy = max(filter(None, (busy, a.time_end)), default=None)
        told = bool({a.id, a.name} & set(confirm))
        last = points[-1] if points else None
        if last is None:
            points.append(replace(new, confirmed=not new.left_out))
        elif comparable(last, new) and hypot(new.x - last.x, new.y - last.y) <= SAME_PLACE:
            images_here = (*last.images, a.id)
            if new.left_out and not last.left_out:  # an earlier image here may still show the focus
                points[-1] = replace(last, images=images_here, leaving=new.leaving)
                continue
            refocused = abs(new.defocus - last.leaving) > SAME_DEFOCUS
            points[-1] = replace(
                new,
                images=images_here,
                order=last.order,
                arrived=last.arrived,
                confirmed=not new.left_out and (last.confirmed or refocused or told),
            )
        else:
            arrived = last.leaving if last.source == source else None
            refocused = arrived is None or abs(new.defocus - arrived) > SAME_DEFOCUS
            points.append(
                replace(
                    new,
                    order=last.order + 1,
                    arrived=arrived,
                    confirmed=not new.left_out and (refocused or told),
                )
            )
    return points, skipped


def _unusable(a: Acquisition, samples: list[StateSample], times: list[datetime]) -> str | None:
    if a.modality == "diffraction":
        return "a diffraction pattern"
    if a.survey_id is not None:
        return "recorded with, or drawn on, another image"
    # The Velox reader also calls TEM images stem_image, but only a scan has these.
    if a.dwell_time is None and a.scan_rotation is None:
        return "not a STEM scan"
    if samples:
        k = bisect_left(times, a.time_start)
        nearest = min(samples[max(k - 1, 0) : k + 1], key=lambda s: abs(s.time - a.time_start))
        mode = nearest.optical_mode
        if mode and abs(nearest.time - a.time_start) <= NEAR and not mode.lower().endswith("stem"):
            return f"the microscope was in {mode} mode"
    if a.state_match == "uncertain":
        return "the stage moved during it"
    if a.stage.x is None or a.stage.y is None:
        return "no stage position"
    if a.optics.defocus is None:
        return "no defocus"
    return None


def comparable(a: Point | Target, b: Point | Target) -> bool:
    """Same tilt, height, optics and source of readings, so that focus depends only on x, y and time."""
    return a.source == b.source and not differences(a, b)


def differences(a: Point | Target, b: Point | Target) -> list[str]:
    found = []
    for part, name, tolerance in FIXED:
        one, two = (getattr(getattr(p, part), name) for p in (a, b))
        if (one is None) != (two is None) or (one is not None and abs(one - two) > tolerance):
            found.append(name.replace("_", " "))
    return found


def groups(points: Sequence[Point]) -> list[list[Point]]:
    found: list[list[Point]] = []
    for p in points:
        for g in found:
            if comparable(g[0], p):
                g.append(p)
                break
        else:
            found.append([p])
    return found


def target_at(records: Iterable[AnyRecord], points: Sequence[Point], x: float, y: float) -> Target:
    """Stage position x, y, with everything else as it was last known. Needs at least one point."""
    last = points[-1]
    time, stage = last.time, last.stage
    optics = last.optics.model_copy(update={"defocus": last.leaving})
    states = [r for r in records if isinstance(r, StateSample) and r.time > time]
    newest = max(states, key=lambda s: s.time, default=None)
    if newest is not None:
        # A value that could not be read just now is taken as unchanged.
        time = newest.time
        stage = stage.model_copy(update=newest.stage.model_dump(exclude_none=True))
        optics = optics.model_copy(
            update=newest.optics.model_dump(
                exclude_none=True, exclude=None if "log" in last.source else {"defocus"}
            )
        )
    been = [(x, y), *((r.stage.x, r.stage.y) for r in states)]
    moves = any(
        a is not None and b is not None and hypot(a - last.x, b - last.y) > SAME_PLACE for a, b in been
    )
    return Target(x, y, time, last.order + moves, stage, optics, last.source, optics.defocus)


def register(points: Sequence[Point], records: Iterable[AnyRecord]) -> tuple[list[Point], str]:
    """Correct stage positions for slips, but only if matches connect every point.

    Positions stay in today's stage coordinates: where the stage would read now for each place.
    """
    points, records = list(points), list(records)
    unchanged = points, "stage readings"
    solution = max((r for r in records if isinstance(r, Solution)), key=lambda s: s.version, default=None)
    if solution is None or len(points) < 2:
        return unchanged
    system = next((a.scan_system for a in records if isinstance(a, Acquisition) and a.id == points[0].id), "")
    calibration = next(
        (r for r in reversed(records) if isinstance(r, Calibration) and r.scan_system == system), None
    )
    if calibration is None or not calibration.measured:
        return unchanged  # the motion would be along axes that are only assumed
    together = {points[0].id}
    links = [
        (r.parent_id, r.child_id) for r in records if isinstance(r, Match) and r.id in solution.match_ids
    ]
    for _ in links:
        together |= {i for link in links if together & set(link) for i in link}
    motion = {p.acquisition_id: p.unreported_motion for p in solution.placements}
    if not all(p.id in together and motion.get(p.id) is not None for p in points):
        return unchanged
    moved = np.array([motion[p.id] for p in points], dtype=float)
    shift = np.linalg.solve(np.array(calibration.stage_to_lab), (moved - moved[-1]).T).T
    corrected = [
        replace(p, x=p.x + float(dx), y=p.y + float(dy)) for p, (dx, dy) in zip(points, shift, strict=True)
    ]
    return corrected, "matched images"
