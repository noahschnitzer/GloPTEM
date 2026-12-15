"""Small greyscale pictures of each acquisition, for the map. They cover exactly the same area as the image.

Kept in the session folder as previews/<acquisition id>/<order>-<detector>.png.
"""

import re
import struct
import zlib
from pathlib import Path

import numpy as np

LARGEST = 1024  # pixels on the longer side
CONTRAST = (0.5, 99.5)  # percentiles shown as black and white


def save(session: Path, acquisition_id: str, images: dict[str, np.ndarray]) -> None:
    """Write one preview for each detector. The first is the one shown unless another is asked for."""
    folder = _folder(session, acquisition_id)
    folder.mkdir(parents=True, exist_ok=True)
    for n, (detector, image) in enumerate(images.items()):
        name = re.sub(r"[^A-Za-z0-9_-]+", "_", detector)
        (folder / f"{n:02d}-{name}.png").write_bytes(png(*_shade(np.asarray(image, float))))


def detectors(session: Path, acquisition_id: str) -> dict[str, Path]:
    """The previews of one acquisition, in order. Empty if it has none."""
    return {p.stem[3:]: p for p in sorted(_folder(session, acquisition_id).glob("*.png"))}


def available(session: Path) -> dict[str, list[str]]:
    """Every acquisition that has previews, with its detectors."""
    return {
        p.name: list(detectors(session, p.name))
        for p in sorted((session / "previews").glob("*"))
        if p.is_dir()
    }


def _folder(session: Path, acquisition_id: str) -> Path:
    if not re.fullmatch(
        r"[A-Za-z0-9_-]+", acquisition_id
    ):  # as in core/models.py; keeps paths inside the session
        raise ValueError("not an acquisition identifier")
    return session / "previews" / acquisition_id


def _shade(image: np.ndarray) -> tuple[np.ndarray, np.ndarray | None]:
    """Shrink to 8-bit grey. Rows a stopped scan never reached become transparent."""
    blank = np.ptp(image, axis=1) == 0
    last = len(image) - int(np.argmin(blank[::-1])) if blank.any() and not blank.all() else len(image)
    finite = np.isfinite(image)
    seen = image[:last][finite[:last]]
    low, high = np.percentile(seen, CONTRAST) if seen.size else (0.0, 1.0)
    filled = np.where(finite, image, low)
    small = _shrink(_shrink(filled).T).T
    grey = np.clip((small - low) / max(high - low, 1e-30) * 255, 0, 255).astype(np.uint8)
    if last == len(image):
        return grey, None
    scanned = np.zeros(len(image))
    scanned[:last] = 255
    rows = _shrink(scanned[:, None], grey.shape[0])
    return grey, np.broadcast_to(rows.astype(np.uint8), grey.shape)


def _shrink(image: np.ndarray, size: int | None = None) -> np.ndarray:
    """Average down the rows to at most LARGEST, so that the result still spans the whole image.

    Averaging whole blocks would drop part of the last one, and the picture would be slightly off on the map.
    """
    rows = len(image)
    size = size or min(rows, LARGEST)
    if size == rows:
        return image
    total = np.concatenate([np.zeros((1, image.shape[1])), np.cumsum(image, axis=0)])
    edges = np.linspace(0, rows, size + 1)
    whole = np.minimum(edges.astype(int), rows - 1)
    part = (edges - whole)[:, None]
    reached = total[whole] + part * image[whole]
    return np.diff(reached, axis=0) * size / rows


def png(grey: np.ndarray, opacity: np.ndarray | None = None) -> bytes:
    """An 8-bit greyscale PNG, with transparency if given."""
    rows, columns = grey.shape
    pixels = grey if opacity is None else np.dstack([grey, opacity]).reshape(rows, -1)
    lines = np.hstack(
        [np.zeros((rows, 1), np.uint8), pixels]
    ).tobytes()  # each line starts with its filter, none

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", columns, rows, 8, 0 if opacity is None else 4, 0, 0, 0)
    body = chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(lines, 6)) + chunk(b"IEND", b"")
    return b"\x89PNG\r\n\x1a\n" + body
