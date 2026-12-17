"""Take new recordings through linking, matching and solving. Used both for imports and live.

Like cli.py, this connects the other areas. They do not import it.
"""

import threading
from bisect import bisect_left
from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from time import monotonic

import numpy as np
import tifffile

from gloptem.capture.cube import Cube
from gloptem.capture.past import raw_files
from gloptem.capture.readers import ReadError, Recording, link, read, write_capture
from gloptem.capture.state import fill
from gloptem.capture.stitch import stitch
from gloptem.core import previews
from gloptem.core.decisions import removed
from gloptem.core.models import (
    Acquisition,
    AnyRecord,
    Calibration,
    Correlation,
    GridPlan,
    ImageDecision,
    Match,
    Solution,
    StateSample,
)
from gloptem.focus.view import view
from gloptem.geometry.grid import taken
from gloptem.geometry.model import assumed_calibration, stage_to_map
from gloptem.geometry.solve import predicted_match, solve
from gloptem.matching.choose import search_area
from gloptem.matching.match import match, to_record
from gloptem.matching.overlap import match_overlap

CLOSER = 1.5  # how much narrower an image must be to count as a closer view
CACHE_BYTES = 96 * 1024**2  # retain recently decoded detector images, including previews
PARENTS = 3  # how many wider images to try, before the overview
COMPLETE = 0.99  # fraction of the rows; a complete scan may still end in a blank line


focus_view = partial(view, to_map=stage_to_map)  # for the Focus panel, drawn over the map's images


def match_in_box(
    records: list[AnyRecord],
    session: Path,
    child_id: str,
    box: tuple[tuple[float, float], tuple[float, float]] | None = None,
) -> Match | str:
    """Look for an image only inside a box a person drew on the map: its middle lies somewhere in the box.

    box: two opposite corners on the map, metres. Without one, a box twice the image's size around where it is
    now, as after placing it by hand. It is searched in the smallest image at least CLOSER times wider that
    holds the middle of the box, read from the raw files. Returns the match, or why there is none.
    """
    gone = removed(records)
    images = {r.id: r for r in records if isinstance(r, Acquisition) and r.id not in gone}
    solution = max((r for r in records if isinstance(r, Solution)), key=lambda s: s.version, default=None)
    child = images.get(child_id)
    if solution is None or child is None or not child.shape:
        return "That image is not on the map."
    placed = {
        p.acquisition_id: np.array(p.pixel_to_specimen) for p in solution.placements if p.pixel_to_specimen
    }
    if box is None:
        here = next((p.position for p in solution.placements if p.acquisition_id == child_id), None)
        if here is None or not child.pixel_size:
            return "Place it by hand first, then register near there."
        half = max(child.shape[0] * child.pixel_size[0], child.shape[1] * child.pixel_size[1])
        box = ((here[0] - half, here[1] - half), (here[0] + half, here[1] + half))
    corners = np.array([[x, y] for x in (box[0][0], box[1][0]) for y in (box[0][1], box[1][1])])

    def width(a: Acquisition) -> float:
        return a.shape[0] * a.pixel_size[0] if a.shape and a.pixel_size else 0.0

    def in_pixels(a: Acquisition, points: np.ndarray) -> np.ndarray:
        affine = placed[a.id]
        return np.linalg.solve(affine[:, :2], (points - affine[:, 2]).T).T

    def holds(a: Acquisition) -> bool:
        col, row = in_pixels(a, corners.mean(axis=0, keepdims=True))[0]
        return a.shape is not None and 0 <= col <= a.shape[0] and 0 <= row <= a.shape[1]

    wider = [
        a
        for a in images.values()
        if a.id in placed and a.id != child_id and width(a) >= CLOSER * width(child) and holds(a)
    ]
    if not wider:
        return "No image wide enough to search holds the middle of that box."
    parent = min(wider, key=width)
    around = solve(records, parent.id)  # with the parent as reference: only the size and turn are used
    told = predicted_match(around, parent.id, child_id) if around else None
    if told is None or not parent.shape:
        return "Those images have no pixel size."
    linear = told[0][:, :2]
    pixels = in_pixels(parent, corners)
    low, high = pixels.min(axis=0), pixels.max(axis=0)
    predicted = np.column_stack([linear, (low + high) / 2 - linear @ (np.array(child.shape) / 2)])
    covariance = np.diag(
        ((high - low) / 6) ** 2
    )  # the matcher searches three sigma either way: the whole box

    def detectors(a: Acquisition):
        path = Path(a.source_path or "")
        found = read(path if path.is_absolute() else session / path)
        return next((r.images for r in found if r.acquisition.id == a.id), {})

    try:
        wide, close = detectors(parent), detectors(child)
    except (ReadError, OSError) as e:
        return f"Could not read the raw files: {e}"
    if not wide or not close:
        return "The raw files hold no image for these acquisitions."
    shared = next((d for d in close if d in wide), None)
    attempt = match(
        np.asarray(wide[shared or next(iter(wide))]()),
        np.asarray(close[shared or next(iter(close))]()),
        predicted,
        covariance,
        np.radians(1),
        0.03,
        "same" if shared else "either",
    )
    if attempt is None:
        return f"{child.name} is too small to find in {parent.name}."
    if attempt.reason:
        return f"Not found in the box: {attempt.reason}."
    found = to_record(attempt, parent.id, child_id)
    assert found is not None
    return found


def raw_image(a: Acquisition, session: Path, watched: Sequence[Path], detector: str) -> np.ndarray | None:
    """One detector's image from the raw file, named as its preview is. None if the file is not here.

    A file that has moved is looked for by name in the folders this session watches.
    """
    own = session / (a.source_path or "")  # an absolute path stays as it is
    for path in [own] if own.is_file() else raw_files([a], [f for f in watched if f.is_dir()]):
        try:
            images = next((r.images for r in read(path) if r.acquisition.id == a.id), {})
            for name, load in images.items():
                if previews.safe(name) == detector:
                    return np.asarray(load(), float)
        except (ReadError, OSError):
            continue
    return None


SHOWN = 2048  # pixels on the longer side of the stitched grid drawn on the map


@dataclass(frozen=True)
class Stitched:
    plan_id: str
    file: Path  # the joined image at the cells' own pixel size, as 32-bit TIFF
    picture: Path  # a PNG of it for the map, at most SHOWN pixels across; transparent where no cell reached
    corners: tuple[
        tuple[float, float], ...
    ]  # of the picture on the map, metres: bottom left, top left, top right,
    # bottom right
    used: int  # cells joined
    total: int  # cells in the plan
    missing: tuple[str, ...]  # names of cells taken but left out, as their raw file or detector was not found
    shape: tuple[int, int]  # columns and rows of the TIFF


def stitch_grid(
    records: list[AnyRecord], session: Path, watched: Sequence[Path], detector: str | None = None
) -> Stitched | str:
    """Join the cells of the latest grid, from their raw files, where the solution places them.

    Writes grid-<plan>.tif and grid-<plan>.png into the session folder. Returns why not, if it cannot.
    detector: as the previews name it; by default each image's first.
    """
    plan = next((r for r in reversed(records) if isinstance(r, GridPlan)), None)
    solution = max((r for r in records if isinstance(r, Solution)), key=lambda s: s.version, default=None)
    if plan is None or solution is None:
        return "This session has no grid, or nothing placed yet."
    gone = removed(records)
    images = {r.id: r for r in records if isinstance(r, Acquisition) and r.id not in gone}
    cells = taken(plan, solution, list(images.values()))
    shown = previews.available(session)
    placed = {p.acquisition_id: p.pixel_to_specimen for p in solution.placements}
    tiles, missing = [], []
    for _, id in sorted(cells.items()):
        named = detector or next(iter(shown.get(id, [])), None)
        image = raw_image(images[id], session, watched, named) if named else None
        if image is None or placed[id] is None:
            missing.append(images[id].name)
            continue
        tiles.append((image, np.array(placed[id])))
    if not tiles:
        if missing:
            return f"The raw files of the cells taken are not here: {', '.join(missing)}."
        return "No image has been taken for any cell of the grid yet."
    joined, to_specimen = stitch(tiles, plan.field_of_view / plan.pixels)
    file = session / f"grid-{plan.id[:8]}.tif"
    # Where each pixel is on the specimen, in metres, so the result can be placed again.
    tifffile.imwrite(file, joined.astype(np.float32), metadata={"pixel_to_specimen": to_specimen.tolist()})
    rows, columns = joined.shape
    covered = np.isfinite(joined)
    low, high = np.percentile(joined[covered], previews.CONTRAST)
    grey = np.clip((np.where(covered, joined, low) - low) / max(high - low, 1e-30) * 255, 0, 255)
    small = previews.shrink(previews.shrink(grey, SHOWN).T, SHOWN).T
    opacity = previews.shrink(previews.shrink(covered * 255.0, SHOWN).T, SHOWN).T
    picture = session / f"grid-{plan.id[:8]}.png"
    picture.write_bytes(previews.png(np.rint(small).astype(np.uint8), np.rint(opacity).astype(np.uint8)))
    corners = [to_specimen @ [u, v, 1] for u, v in ((0, rows), (0, 0), (columns, 0), (columns, rows))]
    return Stitched(
        plan_id=plan.id,
        file=file,
        picture=picture,
        corners=tuple((float(x), float(y)) for x, y in corners),
        used=len(tiles),
        total=len(plan.cells),
        missing=tuple(missing),
        shape=(columns, rows),
    )


def open_cube(a: Acquisition, session: Path, watched: Sequence[Path]) -> Cube | None:
    """The spectra or patterns of one acquisition, read lazily from its raw file. None if it is not here."""
    own = session / (a.source_path or "")
    for path in [own] if own.is_file() else raw_files([a], [f for f in watched if f.is_dir()]):
        try:
            found = next((r for r in read(path) if r.acquisition.id == a.id), None)
        except (ReadError, OSError):
            continue
        if found and (cube := Cube.of(found)):
            return cube
    return None


def resolve(records: list[AnyRecord]) -> Solution | None:
    """Place everything again after a decision, when no pipeline is running. The widest image is reference."""
    latest = max((r for r in records if isinstance(r, Solution)), key=lambda s: s.version, default=None)
    return solve(records, None, latest.version + 1 if latest else 1)


class Pipeline:
    """Use from one thread. `publish` receives every new record, in order."""

    def __init__(
        self,
        session: Path,
        publish: Callable[[AnyRecord], None],
        samples: Callable[[], list[StateSample]] = list,
        clock_offsets: dict[str, float] | None = None,
        compare_images: bool = True,
        progress: Callable[[str, str], None] | None = None,
        correlation: Callable[[Correlation], None] | None = None,
        remove_incomplete: bool = False,
        decisions: Callable[[], list[AnyRecord]] = list,
        queue: Callable[[list[str]], None] | None = None,
    ):
        self._session, self._publish, self._samples = session, publish, samples
        self._offsets = clock_offsets or {}
        self._compare = compare_images
        self._progress = progress
        self._correlation = correlation
        self._remove_incomplete = remove_incomplete
        self._queue = queue  # told the names of the images to match, the current one first
        self._decisions = decisions  # people's decisions since it was last called, already published
        self._pixels: OrderedDict[tuple[str, str], np.ndarray] = OrderedDict()
        self._bytes = 0
        self._restored: set[str] = set()  # brought back, and not yet compared with other images
        self._records: list[AnyRecord] = []  # all that the solver needs
        self._matched: set[str] = set()
        self._joined: set[tuple[str, str]] = set()  # neighbouring cells of a grid already compared
        self._version = 0  # of the last solution published
        self.recordings: dict[str, Recording] = {}
        self.solution: Solution | None = None
        self._around: dict[
            str, Solution | None
        ] = {}  # solved with each parent as reference, until the next solve

    def restore(self, records: list[AnyRecord], recordings: list[Recording]) -> None:
        """Carry on from a saved session. Nothing here is published again."""
        self._records = [r for r in records if r.type not in ("state", "solution", "session")]
        saved = {r.id: r for r in records if r.type == "acquisition"}
        for r in recordings:
            if r.acquisition.id in saved:
                self.recordings[r.acquisition.id] = r
        self._matched = {r.child_id for r in records if isinstance(r, Match)}
        self._joined = {(r.parent_id, r.child_id) for r in records if isinstance(r, Match)}
        self.solution = max(
            (r for r in records if isinstance(r, Solution)), key=lambda s: s.version, default=None
        )
        self._version = self.solution.version if self.solution else 0

    def without_previews(self) -> list[Recording]:
        """Images whose raw file was found again but whose pictures were not saved, as in an export."""
        saved = previews.available(self._session)
        return [r for r in self.recordings.values() if r.images and not saved.get(r.acquisition.id)]

    def save_previews(self, r: Recording) -> None:
        images = {d: self._image(r, d) for d in r.images}
        previews.save(self._session, r.acquisition.id, images, r.detector_settings)

    def note(self, record: AnyRecord) -> None:
        """Tell the solver about a record that came from elsewhere, such as an event."""
        self._records.append(record)

    def catch_up(self) -> None:
        """Act on people's decisions: place everything again, and match images that were brought back."""
        if self._note_decisions():
            self._show()
        restored, self._restored = self._restored, set()
        if self._compare and (bool(restored and self._match_images(restored)) | self._join_cells()):
            self._show()

    def _note_decisions(self) -> bool:
        new = self._decisions()
        if new:
            before = removed(self._records)
            self._records += new
            self._matched |= {r.child_id for r in new if isinstance(r, Match)}  # placed by hand
            self._restored |= before - removed(self._records)
            self._solve()
        return bool(new)

    def _image(self, recording: Recording, detector: str) -> np.ndarray:
        key = recording.acquisition.id, detector
        if key in self._pixels:
            self._pixels.move_to_end(key)
            return self._pixels[key]
        image = np.asarray(recording.images[detector]())
        if image.nbytes <= CACHE_BYTES:
            while self._bytes + image.nbytes > CACHE_BYTES:
                self._bytes -= self._pixels.popitem(last=False)[1].nbytes
            # A view may otherwise retain an entire multi-frame file.
            if image.base is not None:
                image = image.copy()
            self._pixels[key] = image
            self._bytes += image.nbytes
        return image

    def add(self, recordings: list[Recording]) -> list[Recording]:
        """Returns the ones that were new, with any warnings."""
        known = {r.id for r in self._records if r.type == "acquisition"}
        new = {r.acquisition.id: r for r in recordings if r.acquisition.id not in known}
        if not new:
            return []
        linked, regions = link([*self.recordings.values(), *new.values()])
        fresh = []
        for r in linked:
            a = r.acquisition
            if a.id not in new:
                continue
            filled = fill(a, self._samples(), self._offsets.get(a.scan_system, 0.0))
            r = replace(r, acquisition=filled)
            if r.images:
                images = {d: self._image(r, d) for d in r.images}
                previews.save(self._session, a.id, images, r.detector_settings)
                reached = [s for s in map(previews.scanned, images.values()) if s is not None]
                r = replace(r, acquisition=filled.model_copy(update={"scanned": max(reached, default=None)}))
            self.recordings[a.id] = r
            fresh.append(r)
        fresh.sort(key=lambda r: r.acquisition.time_start)
        calibrated = {r.scan_system for r in self._records if isinstance(r, Calibration)}
        for system in sorted({r.acquisition.scan_system for r in fresh} - calibrated):
            if (assumed := assumed_calibration(system)) is not None:
                self._add(assumed)  # until one is measured; it also applies to images saved before
        for r in fresh:
            self._add(r.acquisition)
        short = {r.acquisition.id for r in fresh if (r.acquisition.scanned or 1) < COMPLETE}
        # A spectrum recorded in the same scan goes with its image.
        starts = {r.acquisition.id: r.acquisition.time_start for r in fresh}
        short |= {
            a.id
            for r in fresh
            if (a := r.acquisition).survey_id in short and a.time_start == starts[a.survey_id]
        }
        if short and self._remove_incomplete:
            self._add(
                ImageDecision(
                    acquisition_ids=tuple(sorted(short)),
                    removed=True,
                    author="GloPTEM",
                    reason="incomplete scan",
                )
            )
        for m in regions:
            if m.child_id not in self._matched:
                self._accept(m)
        self._solve()
        self._show()  # at once, from the stage and any drawn region; comparing images can take a minute
        if self._compare and (self._match_images(set(new)) | self._join_cells()):
            self._show()
        return fresh

    def _add(self, record: AnyRecord) -> None:
        self._records.append(record)
        self._publish(record)

    def _accept(self, m: Match) -> None:
        self._matched.add(m.child_id)
        self._add(m)

    def _show(self) -> None:
        if self.solution is not None:
            self._version = self.solution.version
            self._publish(self.solution)

    def _solve(self) -> None:
        # The widest image is the reference, even if it came later: the first image may be a close-up.
        # A wider one arriving moves the whole map, and the map then shows the new overview.
        if self._progress:
            self._progress("Solving positions", "")
        self.solution = solve(self._records, None, self._version + 1) or self.solution
        self._around.clear()

    def _match_images(self, new: set[str]) -> bool:
        """Whether anything new was matched."""
        before = len(self._matched)
        gone = removed(self._records)
        images = sorted(
            (r for r in self.recordings.values() if r.images and _field(r) and r.acquisition.id not in gone),
            key=_field,
            reverse=True,
        )
        # A previously considered pair cannot become one of the closest three by adding
        # more images. Only new children and newly available wider parents need work.
        widths = [-_field(r) for r in images]
        widest_new = max((_field(r) for r in images if r.acquisition.id in new), default=0)

        def due(r: Recording) -> bool:
            threshold = CLOSER * _field(r)
            wider = _field(images[0]) > threshold and (r.acquisition.id in new or widest_new > threshold)
            return wider and r.acquisition.id not in self._matched | gone

        for n, child in enumerate(images):
            if self._note_decisions():  # between images, so nobody waits for the whole batch
                gone = removed(self._records)
                self._show()
            if child.acquisition.id in gone:
                continue
            if self._queue and due(child):
                self._queue([r.acquisition.name for r in images[n:] if due(r)])
            fresh = child.acquisition.id in new
            threshold = CLOSER * _field(child)
            if child.acquisition.id in self._matched or (not fresh and widest_new <= threshold):
                continue
            end = bisect_left(widths, -threshold)
            wider = [r for r in reversed(images[:end]) if r.acquisition.id not in gone]
            # The overview always has its turn: it is the one place to look when the stage is wrong.
            for parent in wider[:PARENTS] + wider[PARENTS:][-1:]:
                if not fresh and parent.acquisition.id not in new:
                    continue
                found = self._match(parent, child)
                if found is not None:
                    self._accept(found)
                    self._solve()
                    break
        if self._queue:
            self._queue([])
        return len(self._matched) > before

    def _join_cells(self) -> bool:
        """Match each cell of the latest grid with those beside and above it, through the strip they share.

        Each cell is first placed in the image the grid divides. This makes neighbours meet without seams.
        """
        plan = next((r for r in reversed(self._records) if isinstance(r, GridPlan)), None)
        if plan is None or self.solution is None:
            return False
        gone = removed(self._records)
        imaged = [
            r.acquisition for r in self.recordings.values() if r.images and r.acquisition.id not in gone
        ]
        cells = taken(plan, self.solution, imaged)
        found = False
        for (row, column), second in sorted(cells.items()):
            for first in (cells.get((row, column - 1)), cells.get((row - 1, column))):
                if first is None or (first, second) in self._joined:
                    continue
                self._joined.add((first, second))
                joined = self._join(self.recordings[first], self.recordings[second])
                if joined is not None:
                    self._add(joined)
                    found = True
        if found:
            self._solve()
        return found

    def _join(self, first: Recording, second: Recording) -> Match | None:
        a, b = first.acquisition, second.acquisition
        around = solve(
            self._records, a.id
        )  # with the first as reference, so the covariance is the pair's own
        expected = predicted_match(around, a.id, b.id) if around else None
        if expected is None or not (a.shape and b.shape and a.pixel_size and b.pixel_size):
            return None
        told, covariance = expected
        if a.scan_rotation == b.scan_rotation:
            # Cells scanned alike are scaled and turned alike. The solver's estimate of that, from the coarser
            # parent, is worse, and the strip is far from the middle, where the error would show.
            middle = np.array(b.shape) / 2
            linear = np.eye(2) * b.pixel_size[0] / a.pixel_size[0]
            told = np.column_stack([linear, told @ [*middle, 1] - linear @ middle])
        shared = next((d for d in second.images if d in first.images), None)
        one = self._image(first, shared or next(iter(first.images)))
        two = self._image(second, shared or next(iter(second.images)))
        start, pair = monotonic(), f"{b.name} ↔ {a.name}"
        if self._progress:
            self._progress("Joining grid cells", pair)
        attempt = match_overlap(one, two, told, covariance, "same" if shared else "either")
        if self._correlation:
            outcome = (attempt.reason or "Accepted") if attempt else "Not enough overlap"
            score = attempt.correlation if attempt else None
            self._correlation(Correlation(pair, "Finished", 1, 1, score, monotonic() - start, outcome))
        return to_record(attempt, a.id, b.id)

    def _match(self, parent: Recording, child: Recording) -> Match | None:
        p, a = parent.acquisition, child.acquisition
        assert self.solution and p.shape and a.shape
        # With the parent as reference, motion that both images share is not counted twice.
        if p.id not in self._around:
            self._around[p.id] = solve(self._records, p.id)
        around = self._around[p.id]
        expected = predicted_match(around, p.id, a.id) if around else None
        overview = p.id == self.solution.reference_id
        area = (
            search_area(p.shape, a.shape, *expected, overview) if expected else "it has no real-space pixels"
        )
        if isinstance(area, str):
            if self._correlation:
                self._correlation(Correlation(f"{a.name} ↔ {p.name}", "Not compared", 0, 0, None, 0.0, area))
            return None
        if self._progress:
            self._progress("Matching images", f"{a.name} ↔ {p.name}")
        shared = next((d for d in child.images if d in parent.images), None)
        close = self._image(child, shared or next(iter(child.images)))
        wide = self._image(parent, shared or next(iter(parent.images)))
        contrast = "same" if shared else "either"
        start = monotonic()
        pair = f"{a.name} ↔ {p.name}"

        def report(phase, done, total, score, outcome=""):
            if self._correlation:
                self._correlation(Correlation(pair, phase, done, total, score, monotonic() - start, outcome))

        attempt = match(wide, close, *area, np.radians(1), 0.03, contrast, progress=report)
        outcome = (attempt.reason or "Accepted") if attempt else "Not enough overlap"
        report("Finished", 1, 1, attempt.correlation if attempt else None, outcome)
        return to_record(attempt, p.id, a.id)


def _field(r: Recording) -> float:
    a = r.acquisition
    return a.shape[0] * a.pixel_size[0] if a.shape and a.pixel_size else 0.0


# --- Taking a grid with the microscope ---------------------------------------------------------------------

SETTLED = 120.0  # seconds, after a cell is saved, for it to be read and placed
DETECTOR = "HAADF"


@dataclass(frozen=True)
class Scope:
    """What a grid run needs from the microscope. cli.py makes one from microscope/autoscript.py."""

    read: Callable[[], StateSample]
    move: Callable[[float, float], None]  # stage x and y, metres; returns once the stage is at rest
    take: Callable[[int, float, str], tuple[np.ndarray, Acquisition]]  # pixels, dwell, name


@dataclass(frozen=True)
class RunState:
    """How a grid run is getting on, for the Grid panel."""

    running: bool
    text: str
    done: int = 0  # cells taken in this run
    total: int = 0  # cells this run set out to take


Note = Callable[..., None]  # `ActivityLog.add`, handed over to the server's event loop


def run_grid(
    records: Callable[[], list[AnyRecord]],
    scope: Scope,
    folder: Path,
    note: Note,
    stop: threading.Event,
    state: Callable[[RunState], None] = lambda s: None,
    detector: str = DETECTOR,
    poll: float = 1.0,
    settled: float = SETTLED,
) -> str:
    """Take the cells of the latest grid not yet taken, one by one, and say how the run ended.

    A person started it. For each cell the stage goes where `progress` says, worked out from where the last
    cell was found, and the image is saved into `folder`, a watched folder, as a TIFF read back like any other
    file. The next move waits until the cell is placed. The run ends at the first cell found further off
    than half the overlap, at any error, and when `stop` is set, and is never retried. Moves stay within the
    grid plus one cell. The stage goes back to where it started, whatever happened.
    """
    from gloptem.geometry.grid import SAME_SIZE, progress

    now = records()
    plan = next((r for r in reversed(now) if isinstance(r, GridPlan)), None)
    first = progress(now)
    if plan is None or first is None:
        return "No grid is planned, or the image it divides is not placed yet."
    reading = scope.read()
    if reading.optical_mode != "Stem":
        return f"The microscope is not in STEM mode ({reading.optical_mode or 'unknown'})."
    view = reading.scan_field_of_view
    if view is None or abs(view / plan.field_of_view - 1) > SAME_SIZE:
        shown = "unknown" if view is None else f"{view * 1e6:.2f} µm"
        return (
            f"Set the field of view to {plan.field_of_view * 1e6:.2f} µm, as planned, before starting. "
            f"It is {shown}."
        )
    if reading.stage.x is None or reading.stage.y is None:
        return "Cannot read the stage position."
    if any(c.stage is None for c in first.cells):
        return "There is no stage reading to work out the moves from."
    aims = np.array([c.stage for c in first.cells if c.stage is not None])
    low, high = aims.min(axis=0) - plan.field_of_view, aims.max(axis=0) + plan.field_of_view
    todo = [(c.row, c.column) for c in first.cells if c.state in ("waiting", "off")]
    if not todo:
        return "Every cell is taken already."

    start = (reading.stage.x, reading.stage.y)
    where = lambda key: f"Row {key[0] + 1}, column {key[1] + 1}"  # noqa: E731
    done, moved, ended, failed = 0, False, "Every cell is taken.", False
    seconds = len(todo) * plan.pixels**2 * plan.dwell_time
    note(
        "microscope",
        f"Grid run started: {len(todo)} of {len(first.cells)} cells",
        f"{plan.pixels} pixels at {plan.dwell_time * 1e6:g} µs, about {seconds:.0f} s of scanning",
    )
    try:
        for key in todo:
            if stop.is_set():
                ended = "Stopped."
                break
            state(RunState(True, f"{where(key)}: moving the stage", done, len(todo)))
            now = records()
            cells = progress(now)
            if cells is None or cells.plan_id != plan.id:
                ended = "The grid was planned again, so the run stopped."
                break
            aim = next(c.stage for c in cells.cells if (c.row, c.column) == key)
            if aim is None or not (np.all(low <= aim) and np.all(aim <= high)):
                ended = f"{where(key)} would take the stage outside the grid, so the run stopped."
                break
            note("microscope", f"Stage to x {aim[0] * 1e6:.3f} µm, y {aim[1] * 1e6:.3f} µm", where(key))
            moved = True
            scope.move(*aim)
            if stop.is_set():
                ended = "Stopped."
                break
            state(RunState(True, f"{where(key)}: scanning", done, len(todo)))
            name = f"grid-{plan.id[:8]}-r{key[0] + 1}c{key[1] + 1}-{datetime.now(UTC):%H%M%S}"
            note("microscope", f"STEM image {name}", f"{detector}, {plan.pixels} pixels")
            data, acquisition = scope.take(plan.pixels, plan.dwell_time, name)
            write_capture(folder, data, acquisition, detector)
            state(RunState(True, f"{where(key)}: placing it", done, len(todo)))
            placed = _placed(records, name, stop, poll, settled)
            if placed is None:
                ended = (
                    "Stopped."
                    if stop.is_set()
                    else f"{name} was saved but not placed within {settled:.0f} s, so the run stopped."
                )
                break
            done += 1
            after = progress(placed)
            cell = next((c for c in after.cells if (c.row, c.column) == key), None) if after else None
            if cell is None or cell.acquisition_id != _named(placed, name):
                # Not on its cell, so the next move would be aimed blind. Usually it was not matched.
                ended = (
                    f"{name} was placed, but not on {where(key)}, so the run stopped. Check it on the map."
                )
                failed = True
                break
            if cell.state == "off" and cell.offset is not None:
                off = float(np.hypot(*cell.offset))
                ended = (
                    f"{where(key)} landed {off * 1e9:.0f} nm from the plan, more than half the overlap, "
                    "so the run stopped. Start again to take it again, or plan again."
                )
                break
    except Exception as e:  # a cancelled scan raises too: it is the operator's decision, never retried
        ended, failed = f"Stopped by an error: {type(e).__name__}: {e}", True
    finally:
        if moved:
            try:
                scope.move(*start)
                note("microscope", "Stage back to where the grid run started")
            except Exception as e:
                ended, failed = f"{ended} The stage could not be moved back: {type(e).__name__}: {e}", True
        note("problem" if failed else "microscope", "Grid run ended", ended)
        state(RunState(False, ended, done, len(todo)))
    return ended


def _named(records: list[AnyRecord], name: str) -> str | None:
    return next((r.id for r in records if isinstance(r, Acquisition) and r.name == name), None)


def _placed(
    records: Callable[[], list[AnyRecord]], name: str, stop: threading.Event, poll: float, settled: float
) -> list[AnyRecord] | None:
    """The records once the image of that name has a place, or None if it has none in time."""
    deadline = monotonic() + settled
    while not stop.is_set() and monotonic() < deadline:
        now = records()
        image = next((r for r in now if isinstance(r, Acquisition) and r.name == name), None)
        solution = max((r for r in now if isinstance(r, Solution)), key=lambda s: s.version, default=None)
        if image and solution and any(p.acquisition_id == image.id for p in solution.placements):
            return now
        stop.wait(poll)
    return None
