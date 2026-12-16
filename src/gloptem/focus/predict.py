"""Predicts the STEM defocus that will be in focus at a new place, from places already focused on.

The in-focus setting is modelled as a Gaussian process: an offset, a slope and a smooth unevenness over stage
x and y, plus a random walk that grows with time and with every stage move. The walk makes recent points count
more. The points decide the sign of every effect, so no stage or defocus convention is assumed.

Inside this file lengths are nanometres, stage x and y micrometres, and times minutes.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from math import hypot, sqrt

import numpy as np

from gloptem.focus.points import SAME_PLACE, Point, Target, comparable, differences


@dataclass(frozen=True)
class Surface:
    slope: float  # nm per um, typical size
    unevenness: float  # nm, typical departure from a plane
    distance: float  # um, over which the unevenness changes


# Everything down to LIMITS is a guess until measured. See CLAUDE.md in this folder.
SURFACES = {
    "lamella": Surface(slope=150, unevenness=40, distance=0.7),
    "membrane": Surface(slope=150, unevenness=100, distance=1.5),
}
OFFSET = 1e4  # nm, wide enough to say nothing
FOCUS_NOISE = 3.0  # nm, how well the operator focuses
STAGE_NOISE = 0.03  # um, error of each reported coordinate
DRIFT = 1.0  # nm after one minute, growing with the square root of time
MOVE = 3.0  # nm, unreported height change at each stage move
JUMP = 100.0  # nm, allowed at a move where the points show that the height jumped

# LIMITS
ENOUGH = 4  # points within FAR
OLD = 30.0  # minutes
FAR = 1.0  # um; points further away than this say little about a place
STEP = 0.3e-6  # metres from the target to a suggested place
SURPRISE = 3.0  # standard deviations that count as a jump


@dataclass(frozen=True)
class Prediction:
    """In metres. `defocus` is None if refused."""

    defocus: float | None
    sigma: float | None
    change: float | None  # from the latest known defocus
    depth_of_focus: float | None
    used: tuple[str, ...]  # names of images
    surrounded: bool
    refused: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


def predict(points: Sequence[Point], target: Target, surface: Surface = SURFACES["lamella"]) -> Prediction:
    """Uses the confirmed points that share the target's tilt, height and optics."""
    confirmed = [p for p in points if p.confirmed]
    usable = [p for p in confirmed if comparable(p, target)]
    depth = depth_of_focus(target)
    if not usable:
        why = "No focus points yet"
        if confirmed:
            changed = differences(confirmed[-1], target) or ["source of the readings"]
            why = f"No focus points under these conditions. Changed since the last one: {', '.join(changed)}"
        return Prediction(None, None, None, depth, (), False, refused=(why,))
    used = tuple(p.name for p in usable)
    surrounded = is_surrounded(usable, target.x, target.y)
    nearest = min(hypot(p.x - target.x, p.y - target.y) for p in usable) * 1e6
    if not surrounded and nearest > FAR:
        why = f"The target is {nearest:.1f} µm from the nearest focus point"
        return Prediction(None, None, None, depth, used, False, refused=(why,))

    jumps = find_jumps(usable, surface)
    value, sigma = _fit(usable, target, surface, jumps)
    defocus = value * 1e-9
    return Prediction(
        defocus=defocus,
        sigma=sigma * 1e-9,
        change=None if target.defocus is None else defocus - target.defocus,
        depth_of_focus=depth,
        used=used,
        surrounded=surrounded,
        warnings=tuple(_warnings(usable, target, surrounded, jumps)),
    )


def _warnings(points: list[Point], target: Target, surrounded: bool, jumps: list[int]) -> list[str]:
    found = []
    near = len(_nearby(points, target.x, target.y))
    if near < ENOUGH:
        found.append(f"Only {near} focus points within {FAR:g} µm. Use at least {ENOUGH}, around the target")
    if not surrounded:
        found.append(f"The target is not surrounded by focus points within {FAR:g} µm")
    age = (target.time - points[-1].time).total_seconds() / 60
    if age > OLD:
        found.append(f"The last focus point is {age:.0f} minutes old")
    for p in points:
        if p.order in jumps:
            latest = (
                "The newest focus point disagrees" if p is points[-1] else f"Focus jumped at {p.time:%H:%M}"
            )
            found.append(
                f"{latest}: the height may have changed unreported, so earlier points count for less"
            )
    if target.stage.beta is None:
        found.append("Beta tilt is not reported, so a change would go unnoticed")
    if any(p.optics.spot_size != target.optics.spot_size for p in points):
        found.append("Spot size has changed")
    if any(_changed(p.optics.stigmator, target.optics.stigmator, 1e-4) for p in points):
        found.append("The condenser stigmator has changed")
    if any(_changed(p.optics.beam_shift, target.optics.beam_shift, SAME_PLACE) for p in points):
        found.append("Beam shift has changed, so the beam is not where the stage position says")
    return found


def _changed(a, b, tolerance: float) -> bool:
    return a is not None and b is not None and hypot(a[0] - b[0], a[1] - b[1]) > tolerance


def depth_of_focus(target: Point | Target) -> float | None:
    """Wavelength over convergence angle squared."""
    volts, angle = target.optics.high_tension, target.optics.convergence_angle
    if not volts or not angle:
        return None
    return 1.226426e-9 / sqrt(volts * (1 + 0.978476e-6 * volts)) / angle**2


def is_surrounded(points: Sequence[Point], x: float, y: float) -> bool:
    """False if some straight line through the place has every nearby point on one side."""
    away = _nearby(points, x, y)
    if not len(away):
        return False
    if np.hypot(*away.T).min() <= SAME_PLACE:
        return True
    angles = np.sort(np.arctan2(away[:, 1], away[:, 0]))
    return bool(np.diff(angles, append=angles[0] + 2 * np.pi).max() < np.pi)


def is_covered(points: Sequence[Point], x: float, y: float) -> bool:
    """Whether there are enough points around a place, so that predicting there gives no warning about it."""
    return len(_nearby(points, x, y)) >= ENOUGH and is_surrounded(points, x, y)


def next_place(points: Sequence[Point], x: float, y: float) -> tuple[float, float] | None:
    """Where focusing next would help most to predict at x, y. None once there are enough points around it."""
    if is_covered(points, x, y):
        return None
    away = _nearby(points, x, y)
    away = away[np.hypot(*away.T) > SAME_PLACE]
    middle = 0.0
    if len(away):
        # The middle of the widest gap between the points, as seen from the target.
        angles = np.sort(np.arctan2(away[:, 1], away[:, 0]))
        gaps = np.diff(angles, append=angles[0] + 2 * np.pi)
        widest = int(np.argmax(gaps))
        middle = angles[widest] + gaps[widest] / 2
    return x + STEP * np.cos(middle), y + STEP * np.sin(middle)


def _nearby(points: Sequence[Point], x: float, y: float) -> np.ndarray:
    """Steps from a place to the points within FAR of it."""
    away = np.array([(p.x - x, p.y - y) for p in points]).reshape(-1, 2)
    return away[np.hypot(*away.T) <= FAR * 1e-6]


def find_jumps(points: Sequence[Point], surface: Surface) -> list[int]:
    """Orders of the points that earlier ones failed badly to predict."""
    jumps: list[int] = []
    for k in range(3, len(points)):
        p = points[k]
        value, sigma = _fit(points[:k], p, surface, jumps)
        if abs(p.defocus * 1e9 - value) > SURPRISE * hypot(sigma, FOCUS_NOISE):
            jumps.append(p.order)
    return jumps


def _fit(
    points: Sequence[Point], target: Point | Target, surface: Surface, jumps: list[int]
) -> tuple[float, float]:
    """In-focus setting at the target and its standard deviation. Points may be later than the target."""
    xy = np.array([((p.x - target.x) * 1e6, (p.y - target.y) * 1e6) for p in points])
    readings = np.array([p.defocus for p in points]) * 1e9
    middle = readings.mean()

    everything = [*points, target]
    start = min(p.time for p in everything)
    first = min(p.order for p in everything)
    minutes = np.array([(p.time - start).total_seconds() / 60 for p in everything])
    walked = np.array(
        [MOVE**2 * (p.order - first) + JUMP**2 * sum(first < j <= p.order for j in jumps) for p in everything]
    )
    # Two moments share the walk up to the earlier of them.
    walk = DRIFT**2 * np.minimum.outer(minutes, minutes) + np.minimum.outer(walked, walked)

    apart = np.sum((xy[:, None] - xy[None]) ** 2, axis=-1)
    covariance = (
        OFFSET**2
        + surface.slope**2 * xy @ xy.T
        + surface.unevenness**2 * np.exp(-apart / (2 * surface.distance**2))
        + walk[:-1, :-1]
    )
    bump = surface.unevenness**2 * np.exp(-np.sum(xy**2, axis=1) / (2 * surface.distance**2))
    # The last two columns ask for the slope at the target instead of the value.
    wanted = np.column_stack(
        [OFFSET**2 + bump + walk[:-1, -1], surface.slope**2 * xy + bump[:, None] * xy / surface.distance**2]
    )

    # A stage error matters more on a steeper surface, so find the slope first and then allow for it.
    bend = sqrt(2) * surface.unevenness / surface.distance
    slope, from_stage = np.zeros(2), 0.0
    inverse, estimate = np.eye(len(points)), np.zeros(3)
    for _ in range(2):
        from_stage = STAGE_NOISE**2 * float(slope @ slope + bend**2)
        inverse = np.linalg.inv(covariance + (FOCUS_NOISE**2 + from_stage) * np.eye(len(points)))
        estimate = wanted.T @ inverse @ (readings - middle)
        slope = estimate[1:]
    before = OFFSET**2 + surface.unevenness**2 + walk[-1, -1]
    variance = max(before - wanted[:, 0] @ inverse @ wanted[:, 0], 0.0) + from_stage

    # If the points fit each other worse than expected, the surface is rougher than assumed. Widen to match.
    if len(points) >= ENOUGH:
        scores = inverse @ (readings - middle) / np.sqrt(np.diag(inverse))
        variance *= max(1.0, float(np.mean(scores**2)))
    return float(middle + estimate[0]), sqrt(variance)
