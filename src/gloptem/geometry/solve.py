"""Fit every image's position together, from stage readings and matches.

Each image has an unreported motion, a small rotation and a pixel-size correction; the specimen height is
shared. The stage is only evidence: a match outweighs it, however far the specimen slipped. When matches
contradict each other, the one whose removal leaves the most plausible story is set aside and reported.
"""

from collections import defaultdict, deque
from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np
from scipy.sparse import csc_matrix
from scipy.sparse.linalg import splu

from gloptem.core.decisions import removed
from gloptem.core.models import (
    Acquisition,
    Affine,
    AnyRecord,
    Calibration,
    Event,
    Match,
    MatchDecision,
    Placement,
    RelativeUncertainty,
    Solution,
    Surface,
)
from gloptem.geometry.model import Array, View, motion_for, place, rotation, view


@dataclass(frozen=True)
class Assumptions:
    """How wrong each reading may be, one standard deviation. Guesses until the return test measures them."""

    stage_move: float = 200e-9  # backlash after any move
    stage_fraction: float = 0.02  # of the distance moved, or of the change in beam shift
    tilt_move: float = 300e-9  # after any change of tilt
    drift: float = 0.05e-9  # metres per second
    settled: float = 2e-9  # between images with nothing moved
    event: float = 500e-9  # cooling, refill, bias or a noticed slip
    unknown_stage: float = 50e-6  # no usable stage reading
    height: float = 1e-6  # from the tilt axis
    scan_rotation: float = np.radians(1)
    pixel_size: float = 0.03
    match_floor: float = 0.2  # parent pixels; model errors that the matcher cannot know about


CONFLICT = 23.5  # a good match exceeds this one time in ten thousand (chi-squared, four values)
SET_ASIDE = 12.0  # how much more plausible the rest must become before a match is set aside or doubted
CLOSE_CALL = 9.0  # other explanations within this of the best one are kept as alternatives
DOUBT = 0.1  # weight given to the other explanation when a match is set aside, or believed against the odds
# Motion far beyond its expected size costs little more, because slips do happen. Lower is more forgiving.
TAIL_MOVED = 1.5  # after a stage move, tilt or event, a slip of any size is believable
TAIL_STILL = 4.0  # with nothing moved, a sudden jump may be a wrong match
CHI2_95 = 5.99  # 95% of a two-dimensional normal distribution lies within this
N = 4  # unknowns for each image: motion x, motion y, rotation, pixel size
UNIT = np.array([1e-8, 1e-8, 1e-3, 1e-3])  # typical size of each, to keep the fit well balanced
HEIGHT_UNIT = 1e-7


def solve(
    records: Iterable[AnyRecord],
    reference_id: str | None = None,
    version: int = 1,
    assume: Assumptions | None = None,
) -> Solution | None:
    """Place every acquisition. None if there is no image to act as the reference.

    reference_id: the overview that defines the map. Keep passing the same one, or the whole map moves.
        By default, the widest image.
    """
    solved = solve_with_uncertainty(records, reference_id, version, assume)
    return solved[0] if solved else None


def solve_with_uncertainty(
    records: Iterable[AnyRecord],
    reference_id: str | None = None,
    version: int = 1,
    assume: Assumptions | None = None,
) -> tuple[Solution, "Uncertainty"] | None:
    """As `solve`, with how well any two images are known relative to each other, for `predicted_match`."""
    records = list(records)
    gone = removed(records)
    acquisitions = {r.id: r for r in records if isinstance(r, Acquisition) and r.id not in gone}
    calibrations = {r.scan_system: r for r in records if isinstance(r, Calibration)}  # the latest applies
    views = {i: view(a, calibrations.get(a.scan_system)) for i, a in acquisitions.items()}
    imaged = {i: v for i, v in views.items() if v.pixel is not None}
    if reference_id is None:
        if not imaged:
            return None
        reference_id = max(imaged, key=lambda i: _field(imaged[i]))
    if reference_id not in imaged:
        raise ValueError(f"reference {reference_id!r} is not an image with a pixel size")

    decided = {r.match_id: r.accepted for r in records if isinstance(r, MatchDecision)}
    matches = [
        r
        for r in records
        if isinstance(r, Match) and decided.get(r.id, True) and {r.parent_id, r.child_id} <= imaged.keys()
    ]
    trusted = {i for i, accepted in decided.items() if accepted}
    events = [r for r in records if isinstance(r, Event)]

    problem = _Problem(
        views, reference_id, _links(acquisitions, views, events, assume or Assumptions()), assume
    )
    used, conflicts, doubts, fit = _settle(problem, matches, trusted)
    spread = _linear_solve(fit.information, np.eye(problem.size))
    solution = _solution(problem, acquisitions, used, conflicts, doubts, fit, spread, version)
    return solution, Uncertainty(problem, spread, tuple(doubts))


_UPSETS = {"slip", "cooling", "refill", "bias"}


def _field(v: View) -> float:
    assert v.pixel is not None
    return float(np.linalg.norm(v.pixel, axis=0) @ v.centre)


@dataclass(frozen=True)
class _Link:
    """How far unreported motion may change between two acquisitions."""

    before: str
    after: str
    sigma: float
    tail: float
    series_anchor_id: str | None = None
    motion_delta: tuple[float, float] = (0.0, 0.0)

    def cost(self, r: Array) -> float:
        return float(self.tail * np.log1p(r @ r / self.tail))


def _links(acquisitions, views: dict[str, View], events: list[Event], assume: Assumptions) -> list[_Link]:
    interruptions = [e.time.timestamp() for e in events]
    upsets = [e.time.timestamp() for e in events if e.kind in _UPSETS]
    links: list[_Link] = []
    latest: View | None = None
    usable = False
    anchor: View | None = None
    for after in sorted(views.values(), key=lambda v: v.time):
        a = acquisitions[after.id]
        survey = views.get(a.survey_id) if a.survey_id != after.id else None
        before = survey or latest
        # An image whose stage position is unknown must not cut later ones off from what came before it.
        good = after.stage is not None and after.certain_state
        # A scan drawn on a survey is off-centre because of where it was drawn, not because the specimen
        # moved, so later images must not follow it.
        if a.survey_id is None and (latest is None or good or not usable):
            latest, usable = after, good
        # Associated scans do not interrupt or inherit the series.
        if a.survey_id is None:
            if not good or after.pixel is None:
                anchor = None
            elif (
                anchor is None
                or before is None
                or not _continues_series(acquisitions, before, after, anchor, interruptions)
            ):
                anchor = after
        if before is None:
            continue
        gap = abs(after.time - before.time)
        still = variance = assume.settled**2 + (assume.drift * gap) ** 2
        if before.stage is None or after.stage is None or not (before.certain_state and after.certain_state):
            variance += assume.unknown_stage**2
        else:
            # With axes only assumed, a move may have been in any direction.
            fraction = assume.stage_fraction if before.calibrated and after.calibrated else 1.0
            moved = float(np.linalg.norm(after.stage - before.stage))
            variance += (fraction * np.linalg.norm(after.beam - before.beam)) ** 2
            if moved > 1e-9:
                variance += assume.stage_move**2 + (fraction * moved) ** 2
        if np.abs(after.tilt_angles - before.tilt_angles).max() > np.radians(0.05):
            variance += assume.tilt_move**2
        low, high = sorted((before.time, after.time))
        variance += assume.event**2 * sum(low < t <= high for t in upsets)
        if survey is not None and not _same_scan(a, acquisitions[survey.id]) and survey.pixel is not None:
            variance += (_field(survey) / 2) ** 2  # anywhere in the survey, unless its region was recorded
        tail = TAIL_MOVED if variance > still else TAIL_STILL
        series_id, delta = None, (0.0, 0.0)
        if a.survey_id is None and anchor is not None and anchor is not after:
            # Treat sub-nm readout jitter as zero movement in the centre prior. Keep the original
            # stage-only placement for comparison. Drift and robust tails still allow real motion.
            assert before.stage is not None and after.stage is not None
            delta = _pair(before.stage - after.stage)
            series_id = anchor.id
        links.append(_Link(before.id, after.id, float(np.sqrt(variance)), tail, series_id, delta))
    return links


def _continues_series(
    acquisitions: dict[str, Acquisition], before: View, after: View, anchor: View, events: list[float]
) -> bool:
    """Require a smaller physical field in both axes. More pixels alone do not mean higher magnification."""
    prev, curr, first = (acquisitions[v.id] for v in (before, after, anchor))
    if (
        after.time <= before.time
        or curr.scan_system != prev.scan_system
        or curr.stage.z != prev.stage.z
        or curr.stage.alpha != prev.stage.alpha
        or curr.stage.beta != prev.stage.beta
        or curr.optics.beam_shift != prev.optics.beam_shift
        or any(before.time < t <= after.time for t in events)
    ):
        return False
    for v in (before, anchor):
        if v.stage is None or after.stage is None or np.linalg.norm(after.stage - v.stage) > 1e-9:
            return False

    def field(a: Acquisition) -> Array:
        assert a.shape is not None and a.pixel_size is not None
        return np.multiply(a.shape, a.pixel_size)

    # Repeated frames at the same zoom can continue a series once the first zoom is established.
    size = field(curr)
    return bool(np.all(size <= field(prev) * 1.001) and np.all(size < field(first) * 0.99))


def _same_scan(a: Acquisition, b: Acquisition) -> bool:
    """Such as an EDS map and the image recorded with it."""
    return a.shape == b.shape and a.pixel_size == b.pixel_size


@dataclass
class _Fit:
    x: Array
    information: Array
    cost: float
    strain: dict[str, float]  # chi-squared of each match


class _Problem:
    def __init__(
        self, views: dict[str, View], reference: str, links: list[_Link], assume: Assumptions | None
    ):
        self.views, self.reference, self.links = views, reference, links
        self.assume = assume or Assumptions()
        self.index = {i: k for k, i in enumerate(j for j in views if j != reference)}
        self.size = N * len(self.index) + 1
        # An unreported stage position is taken as unchanged; its link is loose enough to allow anything.
        order = sorted(views.values(), key=lambda v: v.time)
        self.stage: dict[str, Array | None] = {}
        last = views[reference].stage
        for v in order:
            last = v.stage if v.stage is not None else last
            self.stage[v.id] = last

        # In this fit the surface has height but no slope. Centre derivatives therefore
        # depend only on the reported tilt and reference axes, even after a large slip.
        ref = views[reference]
        axes = rotation(ref.rotation) @ ref.flips
        self.to_lab = {i: v.tilt[:2, :2] @ axes for i, v in views.items()}
        self.from_lab = {i: np.linalg.inv(matrix) for i, matrix in self.to_lab.items()}
        self.height_shift = {
            i: -self.from_lab[i] @ (v.tilt[:2, 2] - ref.tilt[:2, 2]) * HEIGHT_UNIT for i, v in views.items()
        }

    def centre_derivative(self, i: str, relative_to: str | None = None) -> Array:
        """Derivative of centre(i) - centre(relative_to), in the order returned by columns()."""
        blocks = []
        height = self.height_shift[i]
        for key, sign in ((i, -1), (relative_to, 1)):
            if key is not None and key != self.reference:
                block = np.zeros((2, N))
                block[:, :2] = sign * self.from_lab[key] * UNIT[:2]
                blocks.append(block)
        if relative_to is not None:
            height = height - self.height_shift[relative_to]
        return np.column_stack([*blocks, height])

    def unknowns(self, x: Array, i: str) -> Array:
        if i == self.reference:
            return np.zeros(N)
        k = N * self.index[i]
        return x[k : k + N] * UNIT

    def surface(self, x: Array) -> Surface:
        return Surface(height=float(x[-1] * HEIGHT_UNIT))

    def place(self, x: Array, i: str) -> tuple[Array, Array | None]:
        dx, dy, turn, stretch = self.unknowns(x, i)
        return place(
            self.views[i],
            self.views[self.reference],
            np.array([dx, dy]),
            turn,
            stretch,
            self.surface(x),
            self.stage[i],
        )

    def columns(self, *ids: str, height: bool = True) -> Array:
        own = [np.arange(N) + N * self.index[i] for i in ids if i != self.reference]
        return np.concatenate([*own, [self.size - 1] if height else []]).astype(int)

    # Residuals, each divided by its standard deviation ------------------------------------------------------

    def match_terms(self, x: Array, m: Match) -> tuple[Array, Array]:
        """Whitened residual and local Jacobian, without re-placing both images for every perturbation."""
        p, c = m.parent_id, m.child_id
        parent_pos, parent = self.place(x, p)
        middle, child = self.place(x, c)
        assert parent is not None and child is not None
        told = np.array(m.child_to_parent)
        centre = self.views[c].centre
        back = np.linalg.inv(parent[:, :2])
        delta = back @ (middle - parent_pos)
        off = delta + self.views[p].centre - told @ [*centre, 1]
        covariance = np.array(m.covariance) + self.assume.match_floor**2 * np.eye(2)
        whiten = np.linalg.inv(np.linalg.cholesky(covariance))
        inverse = np.linalg.inv(told[:, :2])
        ratio = back @ child[:, :2] @ inverse
        half = np.abs(told[:, :2] @ centre).max()
        spread = np.sqrt(np.trace(covariance) / 2) / half * (20 if m.method == "manual" else 1)
        turn, stretch = (ratio[1, 0] - ratio[0, 1]) / 2, (ratio[0, 0] + ratio[1, 1]) / 2 - 1
        residual = np.array([*(whiten @ off), turn / spread, stretch / spread])

        # Rotation and scale change the pixel basis about each centre. Only the parent's
        # inverse basis acts on the centre displacement. d(A^-1) = -A^-1 dA A^-1.
        pos = -back @ self.centre_derivative(p, c)
        jac = np.zeros((4, pos.shape[1]))
        column = 0
        for key, basis in ((p, parent[:, :2]), (c, child[:, :2])):
            if key == self.reference:
                continue
            lab = self.to_lab[key] @ basis
            rotation_step = self.from_lab[key] @ np.stack([-lab[1], lab[0]]) * UNIT[2]
            scale_step = basis * UNIT[3] / (1 + self.unknowns(x, key)[3])
            for k, step in enumerate((rotation_step, scale_step), column + 2):
                if key == p:
                    pos[:, k] = -back @ step @ delta
                    change = -back @ step @ ratio
                else:
                    change = back @ step @ inverse
                jac[2, k] = (change[1, 0] - change[0, 1]) / (2 * spread)
                jac[3, k] = (change[0, 0] + change[1, 1]) / (2 * spread)
            column += N
        jac[:2] = whiten @ pos
        return residual, jac

    def link_residual(self, x: Array, link: _Link) -> Array:
        return (
            self.unknowns(x, link.after)[:2] - self.unknowns(x, link.before)[:2] - link.motion_delta
        ) / link.sigma

    # Fitting ------------------------------------------------------------------------------------------------

    def start(self, matches: list[Match]) -> Array:
        """Follow the matches out from the reference, best first, so that any size of slip is a fair start."""
        x = np.zeros(self.size)
        tree = _tree(matches, self.reference)
        reached = {self.reference}
        for link in _outward(self.links, self.reference):
            self._carry(x, *link)
        for m, known, new in tree:
            reached.add(new)
            self._attach(x, m, known, new)
        for known, new in _outward(self.links, self.reference):
            if new not in reached:
                self._carry(x, known, new)
        for m, known, new in _tree([m for m in matches if not {m.parent_id, m.child_id} <= reached], None):
            self._attach(x, m, known, new)
        return x

    def _carry(self, x: Array, known: str, new: str) -> None:
        if new != self.reference:
            k = N * self.index[new]
            x[k : k + 2] = self.unknowns(x, known)[:2] / UNIT[:2]

    def _attach(self, x: Array, m: Match, known: str, new: str) -> None:
        if new == self.reference:
            return
        told = np.vstack([m.child_to_parent, [0, 0, 1]])
        to_known = told if new == m.child_id else np.linalg.inv(told)
        _, placed = self.place(x, known)
        _, now = self.place(x, new)
        assert placed is not None and now is not None
        wanted = placed @ to_known
        ratio = wanted[:, :2] @ np.linalg.inv(now[:, :2])
        position = wanted @ [*self.views[new].centre, 1]
        k = N * self.index[new]
        v, reference = self.views[new], self.views[self.reference]
        motion = motion_for(v, reference, position, self.surface(x), self.stage[new])
        turn = (ratio[1, 0] - ratio[0, 1]) / 2
        x[k : k + N] = np.array([*motion, turn, np.sqrt(abs(np.linalg.det(ratio))) - 1]) / UNIT

    def fit(self, matches: list[Match]) -> _Fit:
        x = self.start(matches)
        limits = np.tile([0, 0, self.assume.scan_rotation, self.assume.pixel_size], len(self.index))
        prior = np.zeros(self.size)
        np.divide(np.tile(UNIT, len(self.index)), limits, out=prior[:-1], where=limits > 0)
        prior[-1] = HEIGHT_UNIT / self.assume.height
        information = np.empty((0, 0))
        for _ in range(30):
            information = np.diag(prior**2)
            gradient = prior**2 * x
            for link in self.links:
                r = self.link_residual(x, link)
                weight = 1 / (1 + r @ r / link.tail)
                for i, sign in ((link.after, 1), (link.before, -1)):
                    if i == self.reference:
                        continue
                    k = N * self.index[i] + np.arange(2)
                    j = sign * UNIT[:2] / link.sigma
                    gradient[k] += weight * j * r
                    information[k, k] += weight * j**2
                if self.reference not in (link.after, link.before):
                    a, b = (N * self.index[i] + np.arange(2) for i in (link.after, link.before))
                    cross = weight * (UNIT[:2] / link.sigma) ** 2
                    information[a, b] -= cross
                    information[b, a] -= cross
            for m in matches:
                where = self.columns(m.parent_id, m.child_id)
                r, j = self.match_terms(x, m)
                gradient[where] += j.T @ r
                information[np.ix_(where, where)] += j.T @ j
            step = -_linear_solve(information, gradient)
            x = x + step
            if np.abs(step).max() < 1e-3:
                break
        cost = float(((prior * x) ** 2).sum())
        for link in self.links:
            r = self.link_residual(x, link)
            cost += link.cost(r)
        strain = {m.id: float(r @ r) for m in matches for r, _ in [self.match_terms(x, m)]}
        return _Fit(x, information, cost + sum(strain.values()), strain)


def _linear_solve(information: Array, rhs: Array) -> Array:
    """Large maps have a few neighbours per acquisition and one shared height column.

    Factor this sparse system once. Small groups of columns keep the uncertainty calculation
    from launching a large dense BLAS operation for every image.
    """
    if len(information) < 128:
        return np.linalg.solve(information, rhs)
    factor = splu(csc_matrix(information))
    if rhs.ndim == 1:
        return factor.solve(rhs)
    result = np.empty_like(rhs)
    for start in range(0, rhs.shape[1], 16):
        block = slice(start, start + 16)
        result[:, block] = factor.solve(rhs[:, block])
    return result


def _outward(links: list[_Link], start: str) -> list[tuple[str, str]]:
    """Links as (known, new) pairs, spreading from the start."""
    near = defaultdict(list)
    for k in links:
        near[k.before].append(k.after)
        near[k.after].append(k.before)
    seen, queue, out = {start}, deque([start]), []
    while queue:
        known = queue.popleft()
        for new in near[known]:
            if new not in seen:
                seen.add(new)
                queue.append(new)
                out.append((known, new))
    return out


def _tree(matches: list[Match], start: str | None) -> list[tuple[Match, str, str]]:
    """The most precise matches that connect everything they can, as (match, known, new), from the start.

    With no start, begins anew in each separate group.
    """
    ranked = sorted(matches, key=lambda m: np.trace(np.array(m.covariance)))
    parts: dict[str, str] = {}

    def root(i: str) -> str:
        while parts.setdefault(i, i) != i:
            i = parts[i]
        return i

    near = defaultdict(list)
    for m in ranked:
        a, b = root(m.parent_id), root(m.child_id)
        if a != b:
            parts[a] = b
            near[m.parent_id].append((m, m.child_id))
            near[m.child_id].append((m, m.parent_id))
    out, seen = [], set()
    for first in [start] if start is not None else list(near):
        if first in seen:
            continue
        seen.add(first)
        queue = deque([first])
        while queue:
            known = queue.popleft()
            for m, new in near[known]:
                if new not in seen:
                    seen.add(new)
                    queue.append(new)
                    out.append((m, known, new))
    return out


@dataclass(frozen=True)
class _Doubt:
    """Another explanation that the data did not rule out."""

    chosen: Array
    other: Array
    weight: float


@dataclass(frozen=True)
class Uncertainty:
    """How well images are placed relative to each other, rather than on the map.

    Two images taken at one place may both be far from certain on the map, yet certain relative to each other,
    because they share whatever moved the specimen before them.
    """

    problem: _Problem
    spread: Array  # covariance of every unknown
    doubts: tuple[_Doubt, ...]

    def between(self, i: str, other: str) -> Array:
        """Covariance of the distance between two image centres, in metres squared."""
        covariance = np.array(_covariance(self.problem, self.spread, i, other))
        total = covariance
        for d in self.doubts:
            step = _step(self.problem, i, d) - _step(self.problem, other, d)
            if step @ np.linalg.solve(covariance, step) > CHI2_95:
                total = total + min(d.weight, 1.0) * np.outer(step, step)
        return total


def _covariance(problem: _Problem, spread: Array, *ids: str) -> tuple:
    """Of one image's position on the map, or of one relative to another."""
    where, j = problem.columns(*ids), problem.centre_derivative(*ids)
    c = j @ spread[np.ix_(where, where)] @ j.T
    xy = float(c[0, 1] + c[1, 0]) / 2
    return ((float(c[0, 0]), xy), (xy, float(c[1, 1])))


def _step(problem: _Problem, i: str, d: _Doubt) -> Array:
    """How far the other explanation would move an image."""
    return problem.place(d.other, i)[0] - problem.place(d.chosen, i)[0]


def _settle(problem: _Problem, matches: list[Match], trusted: set[str]):
    """Fit, setting aside matches that contradict others. A match that only implies a sudden jump is believed,
    because specimens do jump, but the doubt is kept until another match confirms it."""
    used, conflicts, doubts = list(matches), [], []
    fit = problem.fit(used)

    def without(suspects: list[Match]) -> Iterable[tuple[Match, _Fit]]:
        # For a possible jump we need only one alternate information matrix at a time.
        for m in suspects:
            if m.id not in trusted:
                yield m, problem.fit([u for u in used if u is not m])

    while strained := [m for m in used if fit.strain[m.id] > CONFLICT]:
        worst = max(strained, key=lambda m: fit.strain[m.id])
        # Any match on the loop that the worst one closes could be the wrong one.
        trials = list(without([worst, *_path(used, worst)]))
        if not trials:
            break
        dropped, best = min(trials, key=lambda t: t[1].cost)
        if fit.cost - best.cost < SET_ASIDE:
            break
        doubts.append(_Doubt(best.x, fit.x, DOUBT))
        for m, other in trials:
            if m is not dropped and other.cost - best.cost < CLOSE_CALL:
                doubts.append(_Doubt(best.x, other.x, float(np.exp((best.cost - other.cost) / 2))))
        used = [u for u in used if u is not dropped]
        conflicts.append(dropped)
        fit = best

    jumps = [k for k in problem.links if k.cost(problem.link_residual(fit.x, k)) > SET_ASIDE]
    ends = {i for k in jumps for i in (k.before, k.after)}
    for _, other in without([m for m in used if {m.parent_id, m.child_id} & ends]):
        if fit.cost - other.cost > SET_ASIDE:
            doubts.append(_Doubt(fit.x, other.x, DOUBT))
    return used, conflicts, doubts, fit


def _path(matches: list[Match], closing: Match) -> list[Match]:
    """The shortest chain of other matches between the two images of this one."""
    near = defaultdict(list)
    for m in matches:
        if m is not closing:
            near[m.parent_id].append((m, m.child_id))
            near[m.child_id].append((m, m.parent_id))
    came: dict[str, tuple[Match, str] | None] = {closing.parent_id: None}
    queue = deque([closing.parent_id])
    while queue:
        known = queue.popleft()
        for m, new in near[known]:
            if new not in came:
                came[new] = (m, known)
                queue.append(new)
    chain, at = [], closing.child_id
    while (step := came.get(at)) is not None:
        chain.append(step[0])
        at = step[1]
    return chain


def _solution(
    problem: _Problem, acquisitions, used, conflicts, doubts, fit: _Fit, spread: Array, version: int
) -> Solution:
    x, reference = fit.x, problem.reference
    neighbours, disputed = defaultdict(list), defaultdict(list)
    for group, into in ((used, neighbours), (conflicts, disputed)):
        for m in group:
            into[m.parent_id].append((m, m.child_id))
            into[m.child_id].append((m, m.parent_id))
    joined = {new: m for m, _, new in _tree(used, reference)}

    series = {link.after: link.series_anchor_id for link in problem.links}
    placements = []
    for i in acquisitions:
        position, affine = problem.place(x, i)
        v = problem.views[i]
        alone, alone_affine = (
            (None, None) if v.stage is None else place(v, problem.views[reference], np.zeros(2))
        )
        if i == reference:
            support = "reference"
        elif i in joined:
            support = "manual" if any(m.method == "manual" for m, _ in neighbours[i]) else "matched"
        else:
            support = "predicted"
        absolute, alternatives = ((0.0, 0.0), (0.0, 0.0)), []
        if i != reference:
            absolute = _covariance(problem, spread, i)
            absolute, alternatives = _admit(problem, i, position, absolute, doubts)
        placements.append(
            Placement(
                acquisition_id=i,
                series_anchor_id=series.get(i),
                position=_pair(position),
                pixel_to_specimen=_affine(affine),
                stage_position=None if alone is None else _pair(alone),
                stage_pixel_to_specimen=_affine(alone_affine),
                support=support,
                absolute=absolute,
                relative=tuple(
                    RelativeUncertainty(
                        to_id=other,
                        covariance=_covariance(problem, spread, i, other),
                    )
                    for other in dict.fromkeys(o for _, o in neighbours[i])
                ),
                unreported_motion=None if i == reference else _pair(problem.unknowns(x, i)[:2]),
                alternatives=tuple(alternatives),
                conflicting_match_ids=tuple(m.id for m, _ in disputed[i]),
            )
        )
    surface = problem.surface(x).model_copy(
        update={"height_sigma": float(np.sqrt(spread[-1, -1])) * HEIGHT_UNIT}
    )
    return Solution(
        version=version,
        reference_id=reference,
        surface=surface,
        match_ids=tuple(m.id for m in used),
        placements=tuple(placements),
    )


def _admit(problem: _Problem, i: str, position: Array, covariance, doubts: list[_Doubt]):
    """Widen the uncertainty to cover explanations not ruled out, and list where they put the image."""
    total, others = np.array(covariance), []
    for d in doubts:
        step = _step(problem, i, d)
        if step @ np.linalg.solve(np.array(covariance), step) > CHI2_95:
            total = total + min(d.weight, 1.0) * np.outer(step, step)
            others.append(_pair(position + step))
    xy = float(total[0, 1])
    return ((float(total[0, 0]), xy), (xy, float(total[1, 1]))), others


def _pair(v: Array) -> tuple[float, float]:
    return float(v[0]), float(v[1])


def _affine(m: Array | None) -> Affine | None:
    if m is None:
        return None
    (a, b, tx), (c, d, ty) = m.tolist()
    return (a, b, tx), (c, d, ty)


def predicted_match(
    solution: Solution, parent_id: str, child_id: str, uncertainty: Uncertainty | None = None
) -> tuple[Array, Array] | None:
    """Where the child should be in the parent: child-to-parent transform, and the covariance of its centre.

    In parent pixels, ready for matching. None if either has no real-space pixels.

    uncertainty: from `solve_with_uncertainty`. Without it, the two positions are taken to be independent,
        which overstates how far apart they may be when both are uncertain for the same reason.
    """
    placed = {p.acquisition_id: p for p in solution.placements}
    parent, child = placed[parent_id], placed[child_id]
    if parent.pixel_to_specimen is None or child.pixel_to_specimen is None:
        return None
    p, c = np.array(parent.pixel_to_specimen), np.array(child.pixel_to_specimen)
    back = np.linalg.inv(p[:, :2])
    told = np.column_stack([back @ c[:, :2], back @ (c[:, 2] - p[:, 2])])
    if uncertainty is None:
        covariance = np.array(parent.absolute) + np.array(child.absolute)
    else:
        covariance = uncertainty.between(child_id, parent_id)
    return told, back @ covariance @ back.T
