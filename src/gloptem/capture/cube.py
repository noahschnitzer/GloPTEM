"""Looking inside a spectrum image or a 4D-STEM scan: the average, one place, a region, and a virtual image.

Only for inspecting. The arrays stay lazy, and each function reads only what it needs, in blocks, so that a
scan far larger than memory can be looked at. `virtual` reads everything, so it is the slow one.
"""

import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import numpy as np

from gloptem.capture.readers import Recording

LIMIT = 1024  # most scan positions averaged for "the whole scan": every few rows and columns
BLOCK = 256 * 2**20  # bytes read at a time


def budget() -> int:
    """Bytes of a scan that may be held in memory: 40% of what is free up to 4 GiB, else 2 GiB if unknown."""
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(min(4 * 2**30, int(line.split()[1]) * 1024 * 0.4))
    except (OSError, ValueError):
        pass
    return 2 * 2**30


@dataclass(frozen=True)
class Cube:
    kind: Literal["eels", "4dstem"]
    data: object  # rows, columns, then the energy (EELS) or rows and columns of the pattern (4D-STEM); lazy
    energy: tuple[float, float] | None = None  # eV of the first channel, and the step
    _kept: dict = field(
        default_factory=dict, compare=False, repr=False
    )  # the whole scan, once it has been read
    _lock: threading.Lock = field(default_factory=threading.Lock, compare=False, repr=False)

    @classmethod
    def of(cls, r: Recording) -> "Cube | None":
        if r.spectra is not None:
            return cls("eels", r.spectra(), r.energy)
        if r.patterns is not None:
            data = r.patterns()
            return cls("4dstem", data) if data.ndim == 4 else None
        return None

    @property
    def shape(self) -> tuple[int, int]:
        """Rows and columns of the scan."""
        return int(self.data.shape[0]), int(self.data.shape[1])  # pyright: ignore[reportAttributeAccessIssue]

    @property
    def signal_shape(self) -> tuple[int, ...]:
        return tuple(int(n) for n in self.data.shape[2:])  # pyright: ignore[reportAttributeAccessIssue]

    @property
    def fits(self) -> bool:
        """Whether the whole scan is small enough to keep in memory, so that only the first look reads it."""
        return int(np.prod(self.data.shape)) * 4 <= budget()  # pyright: ignore[reportAttributeAccessIssue]

    @property
    def resident_bytes(self) -> int:
        return sum(a.nbytes for a in self._kept.values())

    def _whole(self) -> np.ndarray | None:
        """The whole scan as float32 if it fits in memory, read once however many ask at the same time."""
        if not self.fits:
            return None
        with self._lock:
            if "data" not in self._kept:
                self._kept["data"] = np.asarray(self.data, dtype=np.float32)
            return self._kept["data"]

    def signal(self, box: tuple[int, int, int, int] | None = None) -> tuple[np.ndarray, int]:
        """The spectrum or pattern averaged over a box, or over the whole scan, and how many went in.

        The box is (left, top, right, bottom) in scan pixels, without the right and bottom edges.

        A large box is sampled every few pixels, so that it stays quick. One pixel is exact.
        """
        rows, columns = self.shape
        left, top, right, bottom = box or (0, 0, columns, rows)
        left, right = max(0, min(left, columns - 1)), max(1, min(max(right, left + 1), columns))
        top, bottom = max(0, min(top, rows - 1)), max(1, min(max(bottom, top + 1), rows))
        step = max(1, int(np.ceil(np.sqrt((right - left) * (bottom - top) / LIMIT))))
        source = self._whole()
        if source is None:
            source = self.data  # pyright: ignore[reportAssignmentType]
        part = np.asarray(source[top:bottom:step, left:right:step], dtype=np.float64)  # pyright: ignore[reportIndexIssue]
        count = part.shape[0] * part.shape[1]
        return part.reshape(count, *part.shape[2:]).mean(axis=0).astype(np.float32), count

    def virtual(self, mask: np.ndarray) -> np.ndarray:
        """One number for each scan position: its signal times `mask`, summed.

        The mask is a window of channels for EELS, and a picture of the pattern's size for 4D-STEM."""
        whole = self._whole()
        if whole is not None:  # in memory: one multiplication, a few milliseconds
            rows, columns = self.shape
            return (
                (whole.reshape(rows * columns, -1) @ mask.ravel()).reshape(rows, columns).astype(np.float32)
            )
        out = np.zeros(self.shape, np.float32)
        where = tuple(slice(int(i.min()), int(i.max()) + 1) for i in np.nonzero(mask)) if mask.any() else None
        if where is None:
            return out
        part = mask[where]  # only what the mask covers is read: a few channels, or a square around a ring
        for top, block in self._blocks(where):
            if self.kind == "eels":
                out[top : top + len(block)] = block @ part
            else:
                out[top : top + len(block)] = np.tensordot(block, part, axes=([2, 3], [0, 1]))
        return out

    def _blocks(self, where: tuple[slice, ...]) -> Iterator[tuple[int, np.ndarray]]:
        rows, columns = self.shape
        each = int(np.prod([w.stop - w.start for w in where])) * columns * 4
        step = max(1, BLOCK // max(each, 1))
        for top in range(0, rows, step):
            rows_wanted = (slice(top, top + step), slice(None), *where)
            yield top, np.asarray(self.data[rows_wanted], dtype=np.float32)  # pyright: ignore[reportIndexIssue]

    def window(self, low: float | None, high: float | None) -> np.ndarray:
        """Channels from `low` to `high` eV as a mask. Everything if neither is given."""
        (n,) = self.signal_shape
        mask = np.ones(n, np.float32)
        if self.energy is not None and (low is not None or high is not None):
            axis = self.energy[0] + self.energy[1] * np.arange(n)
            lo, hi = low if low is not None else -np.inf, high if high is not None else np.inf
            mask = ((axis >= lo) & (axis <= hi)).astype(np.float32)
        return mask

    def disc(self, centre: tuple[float, float], inner: float, outer: float) -> np.ndarray:
        """A ring of the pattern's size, `inner` to `outer` pixels from `centre` (column, row)."""
        rows, columns = self.signal_shape
        y, x = np.mgrid[:rows, :columns]
        r = np.hypot(x - centre[0], y - centre[1])
        return ((r >= inner) & (r <= outer)).astype(np.float32)

    def bright_field(self) -> tuple[tuple[float, float], float]:
        """Centre (column, row) and radius, in pixels, of the undiffracted disc in the mean pattern."""
        mean, _ = self.signal()
        rows, columns = mean.shape
        lit = mean > 0.5 * float(np.percentile(mean, 99.9))
        if not lit.any():
            return (columns / 2, rows / 2), min(rows, columns) / 8
        y, x = np.nonzero(lit)
        return (float(x.mean()), float(y.mean())), float(np.sqrt(lit.sum() / np.pi))
