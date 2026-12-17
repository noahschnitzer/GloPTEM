"""Rigid registration in physical coordinates. Matrices map child ZYX indices to parent ZYX indices."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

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


def inside(data, m, xyz):
    """Where each sample lands in `data`, and whether it lands in it at all."""
    coords = m[:3, :3] @ xyz + m[:3, 3, None]
    within = np.all((coords >= 0) & (coords <= np.array(data.shape)[:, None] - 1), axis=0)
    return ndi.map_coordinates(data, coords, output=np.float64, order=1, mode="nearest"), within


def refine(parent, child, centre, angles=None):
    """Two smoothing levels. Optimisation variables in pixels and hundredths of a radian from the start.

    Only samples that land inside the reference count, so a field hanging over an edge is fitted on the part
    that is there. A pose that leaves less than `MIN_INSIDE` of the field in the reference scores nothing.
    """
    angles = np.zeros(3) if angles is None else angles
    xyz = points(child)
    x = np.zeros(6)

    def transform(v):
        return matrix(parent, child, centre + v[:3], angles + v[3:] * 0.01)

    for sigma in (1.25, 0.45):
        p = ndi.gaussian_filter(parent.data, sigma)
        c = ndi.gaussian_filter(child.data, sigma * parent.pitch / child.pitch)
        target = warp(c, np.eye(4), xyz)

        def loss(v, p=p, target=target):
            values, within = inside(p, transform(v), xyz)
            if within.mean() < MIN_INSIDE:
                return 0.0
            return -ncc(target[within], values[within])

        fit = minimize(
            loss,
            x,
            method="L-BFGS-B",
            bounds=[(-5, 5)] * 3 + [(-26, 26)] * 3,
            options={"maxiter": 45, "eps": 1e-4},
        )
        x = fit.x
    return transform(x)


MIN_INSIDE = 0.3  # of a field's samples that must lie in the reference for a pose to count
MIN_OVERLAP = 0.35  # of a field's volume that a position must overlap the reference
SPREAD = (8, -8, 16, -16, 24, -24, 32, -32, 40, -40)  # in-plane turns to try when the first search is unsure
SWITCH = 0.05  # how much better another turn must score than none
CLEAR = (0.3, 0.12)  # a peak this high, and this far above the best rival, needs no other rotation


def template(parent, child, angles):
    """The field on the reference's voxel grid, turned by `angles`, and which voxels of it are covered."""
    r = Rotation.from_rotvec(angles).as_matrix()
    a = np.diag(1 / parent.pitch) @ r @ np.diag(child.pitch)  # field index -> reference index, linear part
    cc = (np.array(child.data.shape) - 1) / 2
    corners = np.array([[i, j, k] for i in (-1, 1) for j in (-1, 1) for k in (-1, 1)]) * cc
    span = np.ptp(corners @ a.T, axis=0)
    size = np.ceil(span).astype(int) + 1
    if min(size) < 5:
        raise ValueError(f"Field spans {size} reference voxels. Check voxel sizes and binning.")
    inverse = np.linalg.inv(a)
    offset = cc - inverse @ ((size - 1) / 2)
    ratio = child.pitch / parent.pitch
    smoothed = ndi.gaussian_filter(child.data, 0.45 / ratio)
    shape = tuple(int(n) for n in size)
    data = ndi.affine_transform(smoothed, inverse, offset=offset, output_shape=shape, order=1, cval=0.0)
    covered = ndi.affine_transform(np.ones(child.data.shape, "f"), inverse, offset=offset, output_shape=shape)
    return data.astype("f"), covered > 0.999


def search(parent, data, covered, xp=np):
    """Normalised correlation over the voxels both volumes cover, for every shift with enough overlap.

    Returns the template's first corner in reference indices (negative if it hangs over), the best score and
    the best rival's score at least a few voxels away. Scores are correlation times the fraction
    of the template that overlaps, so a lucky match on a sliver does not beat a full overlap. Where the whole
    template is inside, a score is the correlation itself.
    """
    shape = np.array(parent.shape)
    full = tuple(int(n + k - 1) for n, k in zip(shape, data.shape, strict=True))
    import scipy.fft as sfft

    def forward(a) -> Any:
        return sfft.rfftn(a, s=full, workers=-1) if xp is np else xp.fft.rfftn(a, s=full)

    def back(a) -> Any:
        return sfft.irfftn(a, s=full, workers=-1) if xp is np else xp.fft.irfftn(a, s=full)

    p = xp.asarray(parent, dtype="f")
    p = p - p.mean()
    m = xp.asarray(covered, dtype="f")
    t = xp.asarray(data, dtype="f") * m
    t = (t - t.sum() / m.sum()) * m
    one = xp.ones(p.shape, dtype="f")
    fm, ft, ft2 = forward(m), forward(t), forward(t * t)
    fp, fp2, f1 = forward(p), forward(p * p), forward(one)

    def over(a, b):  # sum over the overlap of a[x + shift] * b[x], for every shift
        return back(a * b.conj())

    n = over(f1, fm)
    sp, sp2, st, st2, spt = over(fp, fm), over(fp2, fm), over(f1, ft), over(f1, ft2), over(fp, ft)
    total = float(m.sum())
    ok = n >= MIN_OVERLAP * total
    safe = xp.maximum(n, 1.0)
    var_p = xp.maximum(sp2 - sp * sp / safe, 0.0)
    var_t = xp.maximum(st2 - st * st / safe, 0.0)
    scores = (spt - sp * st / safe) / xp.sqrt(xp.maximum(var_p * var_t, 1e-12))
    ok &= (var_p > 1e-7 * safe * float(p.var())) & (var_t > 1e-9 * safe)
    scores = xp.where(ok, scores, -1.0)
    rank = xp.where(ok, scores * xp.maximum(n, 0.0) / total, -np.inf)
    rank = np.asarray(rank.get() if hasattr(rank, "get") else rank)
    scores = np.asarray(scores.get() if hasattr(scores, "get") else scores)
    best = np.array(np.unravel_index(int(rank.argmax()), rank.shape))
    peak = float(rank[tuple(best)])
    rank[tuple(slice(max(0, b - 4), b + 5) for b in best)] = -np.inf
    rival = float(rank.max())
    origin = np.where(best >= shape, best - np.array(full), best)
    return origin, peak, rival if np.isfinite(rival) else None


def align(parent, child, xp=np):
    """Place a field in the reference. Returns the poses of each stage, the peak and its best rival.

    A first search assumes the same orientation. If its peak is weak or ambiguous, the field is also turned
    in-plane in steps and the best-supported turn is refined, so a field taken with the stage rotated can
    still be found. Fields thicker than the reference, or hanging over its edge, are fitted on the overlap.
    """
    flat = np.zeros(3)
    data, covered = template(parent, child, flat)
    first = (flat, (data, covered), *search(parent.data, data, covered, xp))
    tries = [first]
    if first[3] < CLEAR[0] or first[4] is None or first[3] - first[4] < CLEAR[1]:
        for degrees in SPREAD:
            angles = np.array([np.radians(degrees), 0.0, 0.0])
            turned = template(parent, child, angles)
            tries.append((angles, turned, *search(parent.data, *turned, xp)))
    # No turn is the prior: another must beat it clearly, or weak similar peaks would pick one at random.
    best = max(tries, key=lambda t: t[3])
    angles, (data, _), origin, peak, rival = best if best[3] > first[3] + SWITCH else first
    centre = origin + (np.array(data.shape) - 1) / 2
    fitted = refine(parent, child, centre, angles)
    translation = matrix(parent, child, first[2] + (np.array(first[1][0].shape) - 1) / 2, flat)
    return (
        {"phase": phase(parent, child, translation, xp), "coarse": translation, "rigid": fitted},
        peak,
        rival,
    )


def phase(parent, child, fallback, xp=np):
    """The phase-correlation baseline. It needs the whole field in the reference; if not, the fallback."""
    data, _ = template(parent, child, np.zeros(3))
    if np.any(np.array(data.shape) > parent.data.shape):
        return fallback
    _, found, _, _ = coarse(parent.data, data, xp)
    return matrix(parent, child, found + (np.array(data.shape) - 1) / 2, np.zeros(3))
