"""Small 8-bit images for the map. Raw data stays where it is; previews are only for looking."""

import struct
import zlib
from pathlib import Path

import numpy as np

PREVIEW = 1024  # pixels along the longer side


def blur(image: np.ndarray, sigma: float) -> np.ndarray:
    """Gaussian blur by `sigma` pixels, as Velox shows EDS maps. Wraps at the edges: fine for a preview."""
    ky = np.fft.fftfreq(image.shape[0])[:, None]
    kx = np.fft.fftfreq(image.shape[1])[None, :]
    return np.real(np.fft.ifft2(np.fft.fft2(image) * np.exp(-2 * (np.pi * sigma) ** 2 * (kx**2 + ky**2))))


def to_preview(image: np.ndarray, sigma: float = 0.0) -> np.ndarray:
    """Optionally blur, average down to at most PREVIEW pixels a side, then stretch contrast to 8 bits."""
    image = np.asarray(image, dtype=np.float64)
    if sigma:
        image = blur(np.nan_to_num(image), sigma)
    step = int(np.ceil(max(image.shape) / PREVIEW))
    h, w = (image.shape[0] // step) * step, (image.shape[1] // step) * step
    image = image[:h, :w].reshape(h // step, step, w // step, step).mean(axis=(1, 3))
    finite = image[np.isfinite(image)]
    low, high = np.percentile(finite, (0.5, 99.5)) if finite.size else (0.0, 0.0)
    scaled = (image - low) / (high - low) if high > low else np.zeros_like(image)
    return (np.clip(np.nan_to_num(scaled), 0, 1) * 255).astype(np.uint8)


def write_png(path: Path, image: np.ndarray) -> None:
    """8-bit greyscale PNG, so the server needs no imaging library."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    h, w = image.shape
    rows = b"".join(b"\0" + row.tobytes() for row in image)
    header = struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows, 6))
        + chunk(b"IEND", b"")
    )
