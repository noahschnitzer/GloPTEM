"""How far a rigid placement could be wrong, from how sharply the correlation peaks, and reasons to doubt it.

The curvature of the correlation around the fitted pose says how well the data fix each translation and
rotation. A sharp peak on a large, detailed field fixes the pose tightly; a broad one does not. These are
approximate: they treat the voxels as independent after allowing for the data's own correlation length, and
they were checked against the known poses of the synthetic fields (see `tests/test_uncertainty.py`).
"""

import numpy as np
from scipy import ndimage as ndi
from scipy.spatial.transform import Rotation

from gloptem.volume.registration import MIN_INSIDE, inside, matrix, ncc, points

# Measured on 40 synthetic fields: the real worst-corner error was 12.5 times this formula's on median (7 to
# 18 for the middle 80%). 18 covers about 90% of them. Real reconstructions need this checked again.
INFLATE = 18.0


def decompose(parent, child, m):
    """The reference-index centre and rotation vector that `matrix` would take to build `m`."""
    cc = (np.array(child.data.shape) - 1) / 2
    centre = m[:3, :3] @ cc + m[:3, 3]
    rotation = np.diag(parent.pitch) @ m[:3, :3] @ np.diag(1 / child.pitch)
    return centre, Rotation.from_matrix(rotation).as_rotvec()


def cells(data):
    """Volume of one independent sample of the data, in voxels, from the width of its autocorrelation."""
    d = data - data.mean()
    power = np.abs(np.fft.rfftn(d)) ** 2
    ac = np.fft.irfftn(power, s=d.shape)
    ac /= ac.flat[0]
    width = []
    for axis, n in enumerate(d.shape):
        line = np.moveaxis(ac, axis, 0)[: n // 2].reshape(n // 2, -1).mean(axis=1)
        below = np.nonzero(line < 0.5)[0]
        width.append(max(1.0, 2.0 * (below[0] if len(below) else n // 4)))
    return float(np.prod(width))


def covariance(parent, child, m, step=(0.25, 0.01)):
    """6×6 covariance of (translation in reference voxels, rotation in radians about the field centre)."""
    centre, angles = decompose(parent, child, m)
    xyz = points(child, 17)
    sigma = 0.45
    p = ndi.gaussian_filter(parent.data, sigma)
    c = ndi.gaussian_filter(child.data, sigma * parent.pitch / child.pitch)
    target = ndi.map_coordinates(c, xyz, order=1, mode="nearest")

    def rho(v):
        values, within = inside(p, matrix(parent, child, centre + v[:3], angles + v[3:]), xyz)
        if within.mean() < MIN_INSIDE:
            return 0.0
        return ncc(target[within], values[within])

    steps = np.array([step[0]] * 3 + [step[1]] * 3)
    base = rho(np.zeros(6))
    n = 6
    hess = np.zeros((n, n))
    f = {}
    for i in range(n):
        for sign in (1, -1):
            v = np.zeros(n)
            v[i] = sign * steps[i]
            f[i, sign] = rho(v)
        hess[i, i] = (f[i, 1] - 2 * base + f[i, -1]) / steps[i] ** 2
    for i in range(n):
        for j in range(i + 1, n):
            v = np.zeros(n)
            vals = []
            for si, sj in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
                v[:] = 0
                v[i], v[j] = si * steps[i], sj * steps[j]
                vals.append(rho(v))
            hess[i, j] = hess[j, i] = (vals[0] - vals[1] - vals[2] + vals[3]) / (4 * steps[i] * steps[j])
    curvature = -hess  # positive definite at a maximum of the correlation
    samples = max(child.data.size / cells(child.data), 8.0)
    rho0 = float(np.clip(base, 1e-3, 0.999))
    scale = (1 - rho0**2) / (samples * rho0)
    w, v = np.linalg.eigh(0.5 * (curvature + curvature.T))
    w = np.maximum(w, 1e-9)  # a flat direction is not tightly known
    return INFLATE**2 * scale * (v / w) @ v.T


def summary(parent, child, m):
    """Per-axis uncertainty in nm and degrees, and the 1σ displacement at the worst corner in nm."""
    cov = covariance(parent, child, m)
    nm = np.sqrt(np.diag(cov)[:3]) * parent.pitch / 10
    deg = np.degrees(np.sqrt(np.diag(cov)[3:]))
    # Displacement of a corner, in reference voxels: translation plus rotation about the centre.
    cc = (np.array(child.data.shape) - 1) / 2
    worst = 0.0
    for sign in np.array([[i, j, k] for i in (-1, 1) for j in (-1, 1) for k in (-1, 1)]):
        r = sign * cc * child.pitch / parent.pitch  # corner relative to the centre, in reference voxels
        skew = np.array([[0, -r[2], r[1]], [r[2], 0, -r[0]], [-r[1], r[0], 0]])
        jac = np.hstack([np.eye(3), -skew])
        d = jac @ cov @ jac.T
        worst = max(worst, float(np.sqrt(np.trace(np.diag(parent.pitch) @ d @ np.diag(parent.pitch)))) / 10)
    return dict(sigma_nm=nm.tolist(), sigma_deg=deg.tolist(), edge_nm=worst)


def reasons(values, score, peak, rival, edge_nm, pitch_nm, neighbours=()):
    """Why a placement should be looked at, in words. Empty when nothing is wrong."""
    whole, weakest, _, _, _, within = values
    found = []
    if within < 0.9:
        found.append(f"{100 * (1 - within):.0f}% of the field lies outside the reference")
    if whole < 0.35:
        found.append(f"weak agreement with the reference (correlation {whole:.2f})")
    elif weakest < min(0.2, whole - 0.25):
        found.append(f"agreement drops at some depths (weakest third {weakest:.2f}, whole {whole:.2f})")
    if rival is not None and peak - rival < 0.03:
        found.append(f"another position scores almost as well ({rival:.2f} against {peak:.2f})")
    if edge_nm > 2 * pitch_nm:
        found.append(f"position uncertain by about {edge_nm:.1f} nm at the field's edge")
    for other, value in neighbours:
        if value < 0.1:
            found.append(f"disagrees with overlapping field {other} (correlation {value:.2f})")
    if score < 0.8 and not found:
        found.append(f"the reliability model scores it low ({score:.2f})")
    return found


def overlaps(parent, fields, minimum=200):
    """How well fields that share ground agree with each other, independent of the reference.

    `fields` is a list of (grid, rigid matrix). For every pair whose footprints overlap, both are sampled at
    the same reference points and correlated. Returns, for each field, a list of (other field number,
    correlation, shared samples).
    """
    prepared = []
    for child, m in fields:
        c = ndi.gaussian_filter(child.data, 0.45 * parent.pitch / child.pitch)
        corners = np.array([[i, j, k] for i in (0, 1) for j in (0, 1) for k in (0, 1)]) * (
            np.array(child.data.shape) - 1
        )
        reach = corners @ m[:3, :3].T + m[:3, 3]
        prepared.append((c, np.linalg.inv(m), reach.min(axis=0), reach.max(axis=0)))
    found: list[list[tuple[int, float, int]]] = [[] for _ in fields]
    for i in range(len(fields)):
        for j in range(i + 1, len(fields)):
            low = np.maximum(prepared[i][2], prepared[j][2])
            high = np.minimum(np.minimum(prepared[i][3], prepared[j][3]), np.array(parent.data.shape) - 1.0)
            if np.any(high - low < 3):
                continue
            axes = [np.arange(a, b, max(1.0, (b - a) / 28)) for a, b in zip(low, high, strict=True)]
            xyz = np.array(np.meshgrid(*axes, indexing="ij")).reshape(3, -1)
            values = []
            keep = np.ones(xyz.shape[1], bool)
            for k in (i, j):
                data, inverse = prepared[k][0], prepared[k][1]
                v, within = inside(data, inverse, xyz)
                values.append(v)
                keep &= within
            if keep.sum() < minimum:
                continue
            value = ncc(values[0][keep], values[1][keep])
            found[i].append((j + 1, value, int(keep.sum())))
            found[j].append((i + 1, value, int(keep.sum())))
    return found
