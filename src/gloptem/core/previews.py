"""Small greyscale pictures of each acquisition, for the map. They cover exactly the same area as the image.

Kept in the session folder as previews/<acquisition id>/<order>-<detector>.png.
"""

import json
import re
import struct
import zlib
from concurrent.futures import ThreadPoolExecutor
from functools import cache
from pathlib import Path

import numpy as np

LARGEST = 1024  # pixels on the longer side
FULL = 4096  # the same for an image opened on its own; as much as any graphics card takes
CONTRAST = (0.5, 99.5)  # percentiles shown as black and white
COMPRESSION = 1  # 6 took most of the time spent on each new image, and made files only a tenth smaller


def save(
    session: Path,
    acquisition_id: str,
    images: dict[str, np.ndarray],
    settings: dict[str, dict[str, float]] | None = None,
) -> None:
    """Write one preview for each detector. The first is the one shown unless another is asked for."""
    folder = _folder(session, acquisition_id)
    folder.mkdir(parents=True, exist_ok=True)

    def write(n: int, detector: str, image: np.ndarray) -> None:
        path = folder / f"{n:02d}-{safe(detector)}.png"
        small, opacity, low, high = _shade(np.asarray(image, float))
        grey = np.clip((small - low) / max(high - low, 1e-30) * 255, 0, 255).astype(np.uint8)
        # Preserve the intensity range before auto-contrast clips the tails.
        packed, minimum, maximum = pack(small, opacity)
        info = dict(
            minimum=minimum, maximum=maximum, low=low, high=high, **(settings or {}).get(detector, {})
        )
        path.with_suffix(".json").write_text(json.dumps(info), encoding="ascii")
        path.with_suffix(".levels").write_bytes(packed)
        path.write_bytes(png(grey, opacity))

    with ThreadPoolExecutor(4) as pool:  # NumPy and zlib let threads run side by side
        for job in [pool.submit(write, n, d, image) for n, (d, image) in enumerate(images.items())]:
            job.result()


def safe(detector: str) -> str:
    """A detector's name as it is in the preview's file name."""
    return re.sub(r"[^A-Za-z0-9_-]+", "_", detector)


def pack(values: np.ndarray, opacity: np.ndarray | None = None) -> tuple[bytes, float, float]:
    """A PNG that keeps 16 bits, and the values its 0 and 65535 stand for.

    Packing the high and low bytes into R and G lets the GPU interpolate intensities directly, even when
    zooming.
    """
    minimum, maximum = float(values.min()), float(values.max())
    steps = np.rint((values - minimum) / max(maximum - minimum, 1e-30) * 65535).astype(np.uint16)
    rgba = np.zeros((*values.shape, 4), np.uint8)
    rgba[:, :, 0] = steps >> 8
    rgba[:, :, 1] = steps & 255
    rgba[:, :, 3] = 255 if opacity is None else opacity
    return _png(rgba.reshape(len(values), -1), values.shape[1], 6), minimum, maximum


def full(image: np.ndarray) -> tuple[bytes, dict]:
    """An image at its own resolution, up to FULL, packed as the previews are, with its intensity range."""
    small, opacity, low, high = _shade(np.asarray(image, float), FULL)
    data, minimum, maximum = pack(small, opacity)
    return data, dict(minimum=minimum, maximum=maximum, low=low, high=high)


def load(path: Path) -> np.ndarray:
    """The intensities in one of the previews from `detectors`, from 0 to 1. Rows never scanned are 0."""
    fine = path.with_suffix(".levels")
    data = (fine if fine.is_file() else path).read_bytes()
    columns, rows, _, kind = struct.unpack(">IIBB", data[16:26])
    at, body = 8, b""
    while at < len(data):
        (length,) = struct.unpack(">I", data[at : at + 4])
        if data[at + 4 : at + 8] == b"IDAT":
            body += data[at + 8 : at + 8 + length]
        at += length + 12
    channels = {0: 1, 4: 2, 6: 4}[kind]
    lines = np.frombuffer(zlib.decompress(body), np.uint8).reshape(rows, -1)[:, 1:]
    pixels = lines.reshape(rows, columns, channels).astype(float)
    values = (pixels[:, :, 0] * 256 + pixels[:, :, 1]) / 65535 if kind == 6 else pixels[:, :, 0] / 255
    return values if channels == 1 else np.where(pixels[:, :, -1] > 0, values, 0.0)


def scanned(image: np.ndarray) -> float | None:
    """Fraction of the rows that the scan reached. None if the image is blank, so there is no telling."""
    blank = _blank(image)
    return None if blank.all() else 1 - int(np.argmin(blank[::-1])) / len(image)


def _blank(image: np.ndarray) -> np.ndarray:
    return np.ptp(image, axis=1) == 0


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


def levels(session: Path) -> dict[str, dict]:
    """The intensity range and detector settings of every preview that has them, by "acquisition/detector"."""
    return {
        f"{acquisition}/{detector}": _info(path.with_suffix(".json"))
        for acquisition in available(session)
        for detector, path in detectors(session, acquisition).items()
        if path.with_suffix(".json").is_file()
    }


@cache  # a preview never changes once written
def _info(path: Path) -> dict:
    return json.loads(path.read_text(encoding="ascii"))


def _folder(session: Path, acquisition_id: str) -> Path:
    if not re.fullmatch(
        r"[A-Za-z0-9_-]+", acquisition_id
    ):  # as in core/models.py; keeps paths inside the session
        raise ValueError("not an acquisition identifier")
    return session / "previews" / acquisition_id


def _shade(image: np.ndarray, largest: int = LARGEST) -> tuple[np.ndarray, np.ndarray | None, float, float]:
    """Shrink in detector units. Rows a stopped scan never reached become transparent."""
    blank = _blank(image)
    last = len(image) - int(np.argmin(blank[::-1])) if blank.any() and not blank.all() else len(image)
    finite = np.isfinite(image)
    seen = image[:last][finite[:last]]
    low, high = np.percentile(seen, CONTRAST) if seen.size else (0.0, 1.0)
    filled = np.where(finite, image, low)
    small = shrink(shrink(filled, largest).T, largest).T
    if last == len(image):
        return small, None, low, high
    scanned = np.zeros(len(image))
    scanned[:last] = 255
    rows = shrink(scanned[:, None], size=small.shape[0])
    return small, np.broadcast_to(rows.astype(np.uint8), small.shape), low, high


def shrink(image: np.ndarray, largest: int = LARGEST, size: int | None = None) -> np.ndarray:
    """Average down the rows to at most `largest`, so that the result still spans the whole image.

    Averaging whole blocks would drop part of the last one, and the picture would be slightly off on the map.
    """
    rows = len(image)
    size = size or min(rows, largest)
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
    return _png(pixels, columns, 0 if opacity is None else 4)


def _png(pixels: np.ndarray, columns: int, kind: int) -> bytes:
    rows = len(pixels)
    lines = np.hstack(
        [np.zeros((rows, 1), np.uint8), pixels]
    ).tobytes()  # each line starts with its filter, none

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", columns, rows, 8, kind, 0, 0, 0)
    body = chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(lines, COMPRESSION)) + chunk(b"IEND", b"")
    return b"\x89PNG\r\n\x1a\n" + body
