"""Opt-in MRC projections. A Velox diffraction stack must never be projected automatically."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class Projection:
    pixels: np.ndarray
    angstrom: float
    start: int
    stop: int


def project(path: Path, frames: int = 10) -> Projection:
    """Average central sections in storage order, accumulating one plane at a time."""
    import mrcfile

    if frames < 1:
        raise ValueError("frames must be positive")
    with mrcfile.mmap(str(path), mode="r") as volume:
        h = volume.header
        if h is None:
            raise ValueError(f"{path} has no MRC header")
        if (int(h.mapc), int(h.mapr), int(h.maps)) != (1, 2, 3):
            raise ValueError(f"{path} requires standard X, Y, Z axis order")
        size = float(volume.voxel_size.x)
        if not np.isfinite(size) or size <= 0 or not np.isclose(size, volume.voxel_size.y):
            raise ValueError(f"{path} requires positive square XY voxel sizes in angstroms")
        data = volume.data
        if data is None or data.ndim not in (2, 3) or np.iscomplexobj(data):
            raise ValueError(f"{path} requires a real image or single volume")
        planes = data[None] if data.ndim == 2 else data
        count = min(frames, len(planes))
        start = len(planes) // 2 - count // 2
        mean = np.mean(planes[start : start + count], axis=0, dtype=np.float64).astype(np.float32)
        if not np.isfinite(mean).all():
            raise ValueError(f"{path} contains nonfinite projection values")
        return Projection(np.asarray(mean), size, start, start + count)


def export_projection(args) -> None:
    import tifffile

    p = project(args.source, args.frames)
    with args.out.open("xb") as output:
        tifffile.imwrite(
            output, p.pixels, resolution=(1e8 / p.angstrom, 1e8 / p.angstrom), resolutionunit="CENTIMETER"
        )
    print(f"{args.out} · sections [{p.start}, {p.stop}) · {p.angstrom:g} Å/px")


@dataclass(frozen=True)
class VolumeInfo:
    path: str
    shape: tuple[int, int, int]
    area: float


def volume_info(path: Path) -> VolumeInfo | None:
    """Use the MRC space group to distinguish reconstructions from stacks of 2D images."""
    if path.suffix.lower() != ".mrc" or path.with_suffix(".xml").exists():
        return None
    import mrcfile

    try:
        with mrcfile.open(str(path), header_only=True) as m:
            h = m.header
            if h is None or not 1 <= int(h.ispg) <= 230 or int(h.nz) < 2:
                return None
            area = float(m.voxel_size.x) * float(m.voxel_size.y) * int(h.nx) * int(h.ny)
            return VolumeInfo(
                str(path), (int(h.nz), int(h.ny), int(h.nx)), area if np.isfinite(area) else 0.0
            )
    except (ValueError, OSError, OverflowError):
        # An unfinished or unreadable MRC still goes through the standard reader's error handling.
        return None
