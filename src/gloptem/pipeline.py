"""Take new recordings through linking, matching and solving. Used both for imports and live.

Like cli.py, this connects the other areas. They do not import it.
"""

from bisect import bisect_left
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from time import monotonic

import numpy as np

from gloptem.capture.readers import Recording, link
from gloptem.capture.state import fill
from gloptem.core import previews
from gloptem.core.models import AnyRecord, Calibration, Correlation, Match, Solution, StateSample
from gloptem.geometry.model import assumed_calibration
from gloptem.geometry.solve import predicted_match, solve
from gloptem.matching.choose import search_area
from gloptem.matching.match import match, to_record

CLOSER = 1.5  # how much narrower an image must be to count as a closer view
CACHE_BYTES = 96 * 1024**2  # retain recently decoded detector images, including previews
PARENTS = 3  # how many wider images to try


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
    ):
        self._session, self._publish, self._samples = session, publish, samples
        self._offsets = clock_offsets or {}
        self._compare = compare_images
        self._progress = progress
        self._correlation = correlation
        self._pixels: OrderedDict[tuple[str, str], np.ndarray] = OrderedDict()
        self._bytes = 0
        self._records: list[AnyRecord] = []  # all that the solver needs
        self._matched: set[str] = set()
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
        self.solution = max(
            (r for r in records if isinstance(r, Solution)), key=lambda s: s.version, default=None
        )
        self._version = self.solution.version if self.solution else 0

    def note(self, record: AnyRecord) -> None:
        """Tell the solver about a record that came from elsewhere, such as an event."""
        self._records.append(record)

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
                previews.save(
                    self._session, a.id, {d: self._image(r, d) for d in r.images}, r.detector_settings
                )
            self.recordings[a.id] = r
            fresh.append(r)
        fresh.sort(key=lambda r: r.acquisition.time_start)
        calibrated = {r.scan_system for r in self._records if isinstance(r, Calibration)}
        for system in sorted({r.acquisition.scan_system for r in fresh} - calibrated):
            if (assumed := assumed_calibration(system)) is not None:
                self._add(assumed)  # until one is measured; it also applies to images saved before
        for r in fresh:
            self._add(r.acquisition)
        for m in regions:
            if m.child_id not in self._matched:
                self._accept(m)
        self._solve()
        self._show()  # at once, from the stage and any drawn region; comparing images can take a minute
        if self._compare and self._match_images(set(new)):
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
        # The first solution chooses the reference. Keeping it stops the whole map from moving later.
        if self._progress:
            self._progress("Solving positions", "")
        reference = self.solution.reference_id if self.solution else None
        self.solution = solve(self._records, reference, self._version + 1) or self.solution
        self._around.clear()

    def _match_images(self, new: set[str]) -> bool:
        """Whether anything new was matched."""
        before = len(self._matched)
        images = sorted(
            (r for r in self.recordings.values() if r.images and _field(r)), key=_field, reverse=True
        )
        # A previously considered pair cannot become one of the closest three by adding
        # more images. Only new children and newly available wider parents need work.
        widths = [-_field(r) for r in images]
        widest_new = max((_field(r) for r in images if r.acquisition.id in new), default=0)
        for child in images:
            fresh = child.acquisition.id in new
            threshold = CLOSER * _field(child)
            if child.acquisition.id in self._matched or (not fresh and widest_new <= threshold):
                continue
            end = bisect_left(widths, -threshold)
            for parent in reversed(images[max(0, end - PARENTS) : end]):
                if not fresh and parent.acquisition.id not in new:
                    continue
                found = self._match(parent, child)
                if found is not None:
                    self._accept(found)
                    self._solve()
                    break
        return len(self._matched) > before

    def _match(self, parent: Recording, child: Recording) -> Match | None:
        p, a = parent.acquisition, child.acquisition
        assert self.solution and p.shape and a.shape
        # With the parent as reference, motion that both images share is not counted twice.
        if p.id not in self._around:
            self._around[p.id] = solve(self._records, p.id)
        around = self._around[p.id]
        expected = predicted_match(around, p.id, a.id) if around else None
        area = search_area(p.shape, a.shape, *expected) if expected else "it has no real-space pixels"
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
