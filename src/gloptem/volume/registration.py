"""Rigid registration in physical coordinates. Matrices map child ZYX indices to parent ZYX indices."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi
from scipy.optimize import minimize
from scipy.spatial.transform import Rotation


@dataclass
class Grid:
    data: np.ndarray
    pitch: np.ndarray
    stride: np.ndarray

    @property
    def original(self):
        # Mean pooling places each sample at the centre of its block.
        m = np.diag([*self.stride, 1.0])
        m[:3, 3] = (self.stride - 1) / 2
        return m


def load(path: Path, limit=256) -> Grid:
    """Bin a mapped volume in slabs without materialising the full-resolution stack."""
    import mrcfile

    with mrcfile.mmap(str(path), mode="r") as m:
        a = m.data
        h = m.header
        if h is None or (int(h.maps), int(h.mapr), int(h.mapc)) != (3, 2, 1):
            raise ValueError(f"{path} needs standard XYZ MRC axes")
        if a is None or a.ndim != 3 or np.iscomplexobj(a):
            raise ValueError(f"{path} needs a real 3D volume")
        pitch = np.array([m.voxel_size.z, m.voxel_size.y, m.voxel_size.x], float)
        if not np.isfinite(pitch).all() or min(pitch) <= 0:
            raise ValueError(f"{path} needs positive calibrated voxel sizes")
        shape = np.array(a.shape)
        stride = np.ceil(shape / limit).astype(int)
        nz, ny, nx = shape // stride
        dz, dy, dx = stride
        out = np.empty((nz, ny, nx), dtype=np.float32)
        for i in range(nz):
            slab = a[i * dz : (i + 1) * dz, : ny * dy, : nx * dx]
            out[i] = slab.reshape(dz, ny, dy, nx, dx).mean(axis=(0, 2, 4), dtype=np.float64)
    if not np.isfinite(out).all() or not np.ptp(out):
        raise ValueError(f"{path} has constant or nonfinite data")
    return Grid(out, pitch * stride, stride)


def backend(device):
    if device != "cpu":
        try:
            import cupy

            cupy.fft.rfftn(cupy.ones((2, 2, 2), dtype="f"))
            return cupy
        except (ImportError, RuntimeError, OSError):
            if device == "cuda":
                raise
    return np


def coarse(parent, child, xp=np):
    """3D template correlation and phase baseline. Only keep fully overlapping translations."""
    if min(child.shape) < 5 or np.any(np.array(child.shape) > parent.shape):
        raise ValueError(
            f"Projected child {child.shape} must fit reference {parent.shape} and span >=5 voxels"
        )
    shape = parent.shape
    region = tuple(slice(0, n - k + 1) for n, k in zip(shape, child.shape, strict=True))
    p = xp.asarray(parent, dtype="f")
    c = xp.asarray(child, dtype="f")
    p = p - p.mean()
    c = c - c.mean()
    axes = (0, 1, 2)

    def spec(x):
        return xp.fft.rfftn(x, s=shape, axes=axes)

    def valid(x):
        return xp.fft.irfftn(x, s=shape, axes=axes)[region]

    ps = spec(p)
    cross = ps * spec(c).conj()
    phase = valid(cross / xp.maximum(xp.abs(cross), 1e-8))
    box = spec(xp.ones_like(c)).conj()
    var = valid(spec(p * p) * box) - valid(ps * box) ** 2 / c.size
    scores = valid(cross) / xp.sqrt(xp.maximum(var * (c * c).sum(), 1e-12))
    scores = xp.where(var > 1e-7 * c.size * p.var(), scores, -1.0)

    def peak(a):
        return np.array(np.unravel_index(int(a.argmax()), a.shape))

    best = peak(scores)
    value = float(scores[tuple(best)])
    scores[tuple(slice(max(0, b - 4), b + 5) for b in best)] = -np.inf
    runner = float(scores.max())
    return best, peak(phase), value, runner if np.isfinite(runner) else None


def matrix(grid, child, centre, angles):
    m = np.eye(4)
    m[:3, :3] = np.diag(1 / grid.pitch) @ Rotation.from_rotvec(angles).as_matrix() @ np.diag(child.pitch)
    m[:3, 3] = centre - m[:3, :3] @ ((np.array(child.data.shape) - 1) / 2)
    return m


def ncc(a, b):
    a = a - a.mean()
    b = b - b.mean()
    return float((a * b).sum() / max(np.sqrt((a * a).sum() * (b * b).sum()), 1e-12))


def points(child, n=17):
    # Fixed interior samples avoid a changing objective at the rotating field boundary.
    return np.array(
        np.meshgrid(
            *(np.linspace(0.06 * (s - 1), 0.94 * (s - 1), min(s, n)) for s in child.data.shape), indexing="ij"
        )
    ).reshape(3, -1)


def warp(data, m, xyz):
    return ndi.map_coordinates(
        data, m[:3, :3] @ xyz + m[:3, 3, None], output=np.float64, order=1, mode="nearest"
    )


def refine(parent, child, centre):
    """Two smoothing levels. Optimisation variables in pixels and hundredths of a radian."""
    xyz = points(child)
    x = np.zeros(6)

    def transform(v):
        return matrix(parent, child, centre + v[:3], v[3:] * 0.01)

    for sigma in (1.25, 0.45):
        p = ndi.gaussian_filter(parent.data, sigma)
        c = ndi.gaussian_filter(child.data, sigma * parent.pitch / child.pitch)
        target = warp(c, np.eye(4), xyz)

        def loss(v, p=p, target=target):
            return -ncc(target, warp(p, transform(v), xyz))

        fit = minimize(
            loss,
            x,
            method="L-BFGS-B",
            bounds=[(-5, 5)] * 3 + [(-26, 26)] * 3,
            options={"maxiter": 45, "eps": 1e-4},
        )
        x = fit.x
    return transform(x)


def align(parent, child, xp=np):
    ratio = child.pitch / parent.pitch
    extent = (np.array(child.data.shape) - 1) * ratio
    size = np.rint(extent).astype(int) + 1
    if min(size) < 5 or np.any(size > parent.data.shape):
        raise ValueError(f"Field spans {size} reference voxels. Check voxel sizes and binning.")
    smoothed = ndi.gaussian_filter(child.data, 0.45 / ratio)
    template = ndi.affine_transform(
        smoothed,
        np.diag(1 / ratio),
        offset=(extent - size + 1) / 2 / ratio,
        output_shape=tuple(size),
        order=1,
        mode="nearest",
    )
    best, phase, peak, rival = coarse(parent.data, template, xp)
    half = (size - 1) / 2
    start = matrix(parent, child, best + half, np.zeros(3))
    fitted = refine(parent, child, best + half)
    return (
        {"phase": matrix(parent, child, phase + half, np.zeros(3)), "coarse": start, "rigid": fitted},
        peak,
        rival,
    )
