"""Measures how good the predictions would have been on a session, against doing something simpler."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from math import hypot

from gloptem.focus.points import Point, Target, groups
from gloptem.focus.predict import FOCUS_NOISE, SURFACES, Surface, depth_of_focus, predict

SAME_SITE = 50e-9  # metres


@dataclass(frozen=True)
class Trial:
    """Errors are in metres: predicted minus what the operator set."""

    point: Point
    surrounded: bool
    returned: bool  # to a place already focused on, which is easier than predicting a new one
    error: float | None  # None if refused
    sigma: float | None  # of the difference, so it includes how well the operator focuses
    nearest: float  # error of copying the nearest focus point
    alone: float | None  # error of leaving the focus as it was
    depth_of_focus: float | None


def hide_each_site(points: Sequence[Point], surface: Surface = SURFACES["lamella"]) -> list[Trial]:
    """Predict each site from all the others, earlier and later. Every site counts once."""
    trials, done = [], []
    for group in groups([p for p in points if p.confirmed]):
        for p in reversed(group):
            if any(_site(p, q) and q in group for q in done):
                continue
            done.append(p)
            trials.append(_try(p, [q for q in group if not _site(p, q)], surface))
    return sorted((t for t in trials if t), key=lambda t: t.point.time)


def replay(points: Sequence[Point], surface: Surface = SURFACES["lamella"]) -> list[Trial]:
    """Predict each point from earlier ones only, as it would have been on the day."""
    trials = []
    for group in groups([p for p in points if p.confirmed]):
        trials += [_try(p, group[:k], surface) for k, p in enumerate(group)]
    return sorted((t for t in trials if t), key=lambda t: t.point.time)


def _site(a: Point, b: Point) -> bool:
    return hypot(a.x - b.x, a.y - b.y) <= SAME_SITE


def _try(p: Point, others: list[Point], surface: Surface) -> Trial | None:
    if not others:
        return None
    found = predict(others, Target(p.x, p.y, p.time, p.order, p.stage, p.optics, p.source), surface)
    nearest = min(others, key=lambda q: hypot(q.x - p.x, q.y - p.y))
    return Trial(
        point=p,
        surrounded=found.surrounded,
        returned=any(_site(p, q) for q in others),
        error=None if found.defocus is None else found.defocus - p.defocus,
        sigma=None if found.sigma is None else hypot(found.sigma, FOCUS_NOISE * 1e-9),
        nearest=nearest.defocus - p.defocus,
        alone=None if p.arrived is None else p.arrived - p.defocus,
        depth_of_focus=depth_of_focus(p),
    )


def summary(trials: Sequence[Trial]) -> list[str]:
    """Compares the methods on the same places, leaving out any that the prediction refused."""
    lines = []
    for name, part in (
        ("new place, surrounded by points", [t for t in trials if t.surrounded and not t.returned]),
        ("new place, outside the points", [t for t in trials if not t.surrounded and not t.returned]),
        ("back at a place already focused on", [t for t in trials if t.returned]),
    ):
        answered = [t for t in part if t.error is not None]
        refused = len(part) - len(answered)
        if not part:
            continue
        lines.append(f"{name}: {len(answered)} predicted, {refused} refused")
        if not answered:
            continue
        depths = [t.depth_of_focus for t in answered if t.depth_of_focus]
        depth = sum(depths) / len(depths) if depths else None
        ways: tuple[tuple[str, Callable[[Trial], float | None]], ...] = (
            ("prediction", lambda t: t.error),
            ("copy the nearest point", lambda t: t.nearest),
            ("leave the focus alone", lambda t: t.alone),
        )
        for way, error in ways:
            values = [e for t in answered if (e := error(t)) is not None]
            if not values:
                continue
            rms = (sum(v * v for v in values) / len(values)) ** 0.5
            worst = max(abs(v) for v in values)
            times = f", {rms / depth:.1f} x depth of focus" if depth else ""
            lines.append(
                f"    {way:24} rms {rms * 1e9:6.1f} nm{times}; worst {worst * 1e9:.1f} nm (n={len(values)})"
            )
        inside = sum(abs(t.error) < t.sigma for t in answered if t.error is not None and t.sigma is not None)
        lines.append(f"    within 1 sigma: {inside} of {len(answered)} (about 68% expected)")
        if len(answered) < 5:
            lines.append("    Too few places to judge by")
    return lines
