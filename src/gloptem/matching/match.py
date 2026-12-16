"""Find where a higher-magnification image (the child) sits inside a lower-magnification one (the parent).

The child is warped onto the parent's pixels using its predicted transform, then compared at every position
the prediction's uncertainty allows. Returns nothing unless one position is clearly better than the rest.

Pixel coordinates and affines follow core/models.py.
"""

import os
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from typing import Any, Literal, cast

import numpy as np
from scipy import fft, ndimage, optimize
from scipy.fft import next_fast_len

from gloptem.core.models import Affine, Match

Array = np.ndarray
# SciPy annotates its dispatch interface rather than the arrays returned for NumPy inputs.
rfft2 = cast(Callable[..., Array], fft.rfft2)
irfft2 = cast(Callable[..., Array], fft.irfft2)
Progress = Callable[[str, int, int, float | None], None]
Contrast = Literal["same", "reversed", "either"]

# Chosen on evaluate.py's tuning seeds, then checked on separate ones. Re-run it after changing any of these.
MIN_CHILD_PX = 24  # smallest useful child, across its narrower side, in parent pixels
SEARCH_CHILD_PX = 256  # larger children are searched for at reduced size, then adjusted at full size
MIN_CORRELATION = 0.25
MIN_LEAD = 6.0  # how far the best position beats the runner-up, in standard errors
QUICK_LEAD = 12.0  # as MIN_LEAD, to accept a match without trying other rotations and scales
MIN_OVERLAP = 0.6  # fraction of the child that must lie inside the parent
NOISE_SIGMA = 1.0  # parent pixels; removes noise and any lattice finer than this
BACKGROUND_PX = 8.0  # parent pixels; contrast wider than about this is ignored
EVEN_OUT = 0.3  # lower makes weak and strong contrast count more equally
MAX_SIGMAS = 5.0  # furthest the fitted rotation or scale may be from the prediction
FIT_PX = 512  # wider children are fine-tuned on every second or third pixel, which loses almost nothing
SIGMA_FLOOR = 0.1  # parent pixels; model errors the correlation peak cannot show

THREADS = max(1, min(8, (os.cpu_count() or 1) // 2))  # leaves room for the microscope's own software
WORKING_PX = 30_000_000  # searched at once, over all threads; each million takes about 70 MB

AMBIGUOUS = "another position fits about as well"


@dataclass(frozen=True)
class Attempt:
    """What was found, accepted or not. `reason` is empty if it was accepted."""

    child_to_parent: Array  # 2 x 3
    covariance: Array  # of the child's centre, parent pixels squared
    correlation: float
    strength: float  # the correlation in standard errors, as used for the lead
    lead: float  # how far ahead of the runner-up it is, in standard errors
    reason: str
    reversed: bool = False  # bright in one image is dark in the other
    near_region: bool = False  # found where it was selected, without searching the whole image


def match(
    parent: Array,
    child: Array,
    predicted: Affine | Array,
    covariance: Array,
    rotation_sigma: float = np.radians(0.5),
    scale_sigma: float = 0.01,
    contrast: Contrast = "same",
    progress: Progress | None = None,
) -> Attempt | None:
    """Compare two images. None if the child is too small in the parent to compare at all.

    predicted: child pixels to parent pixels, from the stage readings and latest known motion.
    covariance: of the predicted child centre, in parent pixels squared. Searches three sigma.
    rotation_sigma, scale_sigma: how far the predicted rotation (radians) and scale may be wrong.
    contrast: "reversed" if bright in one is dark in the other, such as bright field against HAADF. "either"
        tries both, takes twice as long, and needs one to be clearly better than the other.

    The predicted rotation and scale are tried first, as they are usually right and the rest take most of the
    time. Unless that finds the child beyond doubt, everything the sigmas allow is searched.
    """
    parent, child = np.asarray(parent, float), np.asarray(child, float)
    if not (np.isfinite(parent).all() and np.isfinite(child).all()):
        raise ValueError("images must not contain NaN or infinity")
    parent = _scanned(parent)
    predicted, covariance = np.asarray(predicted, float), np.asarray(covariance, float)
    span = np.linalg.norm(predicted[:, :2], axis=0) * child.shape[::-1]
    if span.min() < MIN_CHILD_PX:
        return None
    if span.max() > SEARCH_CHILD_PX and span.min() > 2 * MIN_CHILD_PX:
        compare = _match_large
    else:
        compare = _match

    def attempt(turn: float, stretch: float, name: str) -> Attempt | None:
        return _either(compare, parent, child, predicted, covariance, turn, stretch, contrast, progress, name)

    if not rotation_sigma and not scale_sigma:
        return attempt(0.0, 0.0, "")
    quick = attempt(0.0, 0.0, "")
    if quick is not None and not quick.reason and quick.lead >= QUICK_LEAD:
        return quick
    return attempt(rotation_sigma, scale_sigma, "Wider search · ")


def _either(
    compare, parent, child, predicted, covariance, rotation_sigma, scale_sigma, contrast, progress, name
) -> Attempt | None:
    """Compare with each contrast allowed, and keep the better."""

    def report(stage, done, total, score):
        if progress:
            progress(f"{name}{polarity}{stage}", done, total, score)

    attempts = []
    polarity = "Same contrast · " if contrast == "either" else ""
    if contrast != "reversed":
        attempts.append(compare(parent, child, predicted, covariance, rotation_sigma, scale_sigma, report))
    if contrast != "same":
        polarity = "Reversed contrast · "
        negative = compare(parent, -child, predicted, covariance, rotation_sigma, scale_sigma, report)
        attempts.append(replace(negative, reversed=True) if negative else None)
    found = sorted((a for a in attempts if a), key=lambda a: a.strength, reverse=True)
    if not found:
        return None
    best = found[0]
    if len(found) == 2:
        best = replace(best, lead=min(best.lead, best.strength - found[1].strength))
        if not best.reason and best.lead < MIN_LEAD:
            best = replace(best, reason=AMBIGUOUS)
    return best


def _match_large(parent, child, predicted, covariance, rotation_sigma, scale_sigma, report) -> Attempt | None:
    """Decide where the child is at reduced size, then adjust the answer once at full size."""
    span = np.linalg.norm(predicted[:, :2], axis=0) * child.shape[::-1]
    k = min(int(np.ceil(span.max() / SEARCH_CHILD_PX)), int(span.min() / MIN_CHILD_PX))
    small = _match(
        _shrink(parent, k), child, predicted / k, covariance / k**2, rotation_sigma, scale_sigma, report
    )
    if small is None:
        return None
    small = replace(small, child_to_parent=small.child_to_parent * k, covariance=small.covariance * k**2)
    if small.reason:
        return small
    full = _match(
        parent,
        child,
        small.child_to_parent,
        small.covariance,
        0.0,
        0.0,
        lambda phase, *args: report("Full size · " + phase, *args),
    )
    if full is None or full.reason:  # for example, too noisy at full size
        return small
    # Rivals were judged at reduced size, where the whole search area was seen.
    return replace(full, strength=small.strength, lead=small.lead)


def _match(parent, child, predicted, covariance, rotation_sigma, scale_sigma, report) -> Attempt | None:
    rows, columns = child.shape
    centre = np.array([columns / 2, rows / 2])
    linear = predicted[:, :2]

    expected = linear @ centre + predicted[:, 2]
    reach = np.ceil(3 * np.sqrt(np.diag(covariance))).astype(int) + 3
    corners = linear @ (np.array([[0, columns, 0, columns], [0, 0, rows, rows]]) - centre[:, None])
    half = np.ceil(np.abs(corners).max(axis=1) * 1.05).astype(int) + 2
    background = min(max(4.0, half.min() / 4), BACKGROUND_PX)

    # Work in a window of the parent that holds the child at every allowed position. `origin` is its corner.
    origin = np.floor(expected).astype(int) - half - reach
    window, inside = _crop(parent, origin, 2 * (half + reach) + 1)
    if inside.sum() < MIN_CHILD_PX**2:
        return None
    raw, window = window, _band(window, inside, background)

    reduced, step = _reduce(child, linear)
    finer = 1 / np.sqrt(abs(np.linalg.det(linear))) / step  # reduced pixels per parent pixel
    reduced = _band(reduced, np.ones(reduced.shape, bool), background, finer)
    patch_shape = 2 * half + 1
    patch_centre = half + expected - np.floor(expected)

    def template(turn: float, stretch: float, shift: Array, every: int = 1) -> tuple[Array, Array]:
        m = (1 + stretch) * _rotation(turn) @ linear
        image, mask = _warp(reduced, step, m, centre, patch_centre + shift, patch_shape, every)
        return image, mask

    # 1. Coarse: every position, at a few rotations and scales. Keep the best of these at each position.
    turns = _steps(rotation_sigma, 1.0 / half.max())
    stretches = _steps(scale_sigma, 1.0 / half.max())
    options = [(turn, stretch) for turn in turns for stretch in stretches]

    def score(pair):
        return spectrum.correlate(*template(pair[0], pair[1], np.zeros(2)))

    # Keep only the best surface and its option indices. Limit live FFT buffers on broad searches.
    workers = min(THREADS, len(options), max(1, WORKING_PX // window.size))
    spectrum = _Spectrum(window, inside, patch_shape)
    surface = np.full(tuple(2 * reach[::-1] + 1), -np.inf)
    option = np.zeros(surface.shape, dtype=int)
    report("Rotation and scale", 0, len(options), None)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for start in range(0, len(options), workers):
            group = options[start : start + workers]
            results = pool.map(score, group) if workers > 1 else map(score, group)
            for n, values in enumerate(results, start):
                option[values > surface] = n
                np.maximum(surface, values, out=surface)
            report("Rotation and scale", start + len(group), len(options), float(surface.max()))

    # 2. Fine: adjust position, rotation and scale together to a fraction of a pixel.
    unit = np.array([1, 1, 1 / half.max(), 1 / half.max()])  # each step moves the edge about one pixel

    skip = min(3, int(np.ceil(2 * half.max() / FIT_PX)))

    def refine(peak, precision: float):
        turn, stretch = options[option[peak]]
        cut = tuple(slice(c, c + n) for c, n in zip(peak, patch_shape[::-1], strict=True))
        # Filter the parent within the child's outline, as the child was. Otherwise edges pull on the scale.
        _, outline = template(turn, stretch, np.zeros(2))
        target_inside = inside[cut]
        target = _band(raw[cut], target_inside & outline, background)[::skip, ::skip]
        usable = (target_inside & outline)[::skip, ::skip]

        def loss(p: Array) -> float:
            dx, dy, dt, ds = p * unit
            image, mask = template(turn + dt, stretch + ds, np.array([dx, dy]), skip)
            return -_ncc(target, image, usable & mask)

        simplex = np.vstack([np.zeros(4), np.eye(4) * 0.7])
        options_ = {"initial_simplex": simplex, "xatol": precision, "fatol": precision / 1000}
        return loss, optimize.minimize(loss, np.zeros(4), method="Nelder-Mead", options=options_)

    peak = np.unravel_index(surface.argmax(), surface.shape)
    near = _main_peak(surface, peak)
    report("Refining peak", 0, 1, float(surface[peak]))
    loss, fit = refine(peak, 0.01)
    dx, dy, dt, ds = fit.x * unit
    correlation = -float(fit.fun)
    turn, stretch = options[option[peak]]
    m = (1 + stretch + ds) * _rotation(turn + dt) @ linear
    found = origin + np.array(peak[::-1]) + patch_centre + [dx, dy]
    result = np.column_stack([m, found - m @ centre])

    # 3. How sure is it? The runner-up gets the same fine adjustment, or the comparison would be unfair.
    _, mask = template(turn, stretch, np.zeros(2))
    samples = max(4.0, mask.sum() / (4 * np.pi * NOISE_SIGMA**2))
    cov = _covariance(loss, fit.x, correlation, samples) + _spread(surface, near, peak, samples)
    rival = 0.0
    rivals = _rivals(surface, near)
    for index, other in enumerate(rivals):
        report("Checking rival peaks", index, len(rivals), correlation)
        _, refit = refine(other, 0.05)  # only its score matters
        moved = np.array(other[::-1]) + refit.x[:2] - np.array(peak[::-1]) - fit.x[:2]
        if np.hypot(*moved) > 2:  # otherwise it climbed back to the same answer
            rival = max(rival, -float(refit.fun))
    strength, rival_strength = np.arctanh(np.minimum([correlation, rival], 0.999)) * np.sqrt(samples)
    lead = strength - rival_strength
    # Even a perfect prediction leaves room for the edge of the child to move by two pixels.
    allowed = np.maximum([MAX_SIGMAS * rotation_sigma, MAX_SIGMAS * scale_sigma], 2 / half.max())
    edge = any(i in (0, n - 1) for i, n in zip(peak, surface.shape, strict=True))
    if correlation < MIN_CORRELATION:
        reason = "too little in common"
    elif edge:
        reason = "best position is at the edge of the search area"
    elif lead < MIN_LEAD:
        reason = AMBIGUOUS
    elif abs(turn + dt) > allowed[0] or abs(stretch + ds) > allowed[1]:
        reason = "rotation or scale is too far from the prediction"
    elif max(abs(dx), abs(dy)) > 3:
        reason = "fine adjustment did not settle"
    else:
        reason = ""
    return Attempt(result, cov, correlation, float(strength), float(lead), reason)


def find(
    parent: Array,
    child: Array,
    region: tuple[float, float, float, float] | None = None,
    scale: float | None = None,
    rotation: float = 0.0,
    region_sigma: float = 0.1,
    contrast: Contrast = "either",
) -> Attempt | None:
    """Find the child near the region selected for it, if there was one, otherwise anywhere in the parent.

    region: (left, top, width, height) as fractions of the parent, as AutoScript takes them. None if it was
        not selected in GloPTEM. If the child is not there, as after a slip, all of the parent is searched.
    scale: parent pixels per child pixel, from their pixel sizes. Needed when there is no region to give it.
    rotation: of the child relative to the parent, in radians, as an angle in pixel coordinates.
    region_sigma: how far the child may be from the region, as a fraction of the region's size.
    """
    rows, columns = np.shape(child)
    size = np.array(np.shape(parent)[::-1], float)
    middle = np.array([columns / 2, rows / 2])

    def predict(linear: Array, centre: Array) -> Array:
        linear = _rotation(rotation) @ linear
        return np.column_stack([linear, centre - linear @ middle])

    if region is not None:
        left, top, width, height = region
        if not (
            width > 0 and height > 0 and min(left, top) >= 0 and max(left + width, top + height) <= 1 + 1e-6
        ):
            raise ValueError("region must be (left, top, width, height) as fractions inside the image")
        extent = np.array([width, height]) * size
        linear = np.diag(extent / [columns, rows])
        centre = np.array([left, top]) * size + extent / 2
        spread = np.diag(np.maximum(region_sigma * extent, 1.0) ** 2)
        near = match(parent, child, predict(linear, centre), spread, np.radians(1), 0.02, contrast)
        if near is not None and not near.reason:
            return replace(near, near_region=True)
        if scale is None:
            scale = float(np.sqrt(abs(np.linalg.det(linear))))
    if scale is None:
        raise ValueError("scale is needed when no region was selected")
    everywhere = np.diag((size / 6) ** 2)  # three sigma reaches every edge from the middle
    return match(
        parent, child, predict(np.eye(2) * scale, size / 2), everywhere, np.radians(3), 0.03, contrast
    )


def to_record(attempt: Attempt | None, parent_id: str, child_id: str) -> Match | None:
    """The record to publish, or None if the match was not good enough."""
    if attempt is None or attempt.reason:
        return None
    (a, b, tx), (c, d, ty) = attempt.child_to_parent.tolist()
    (xx, xy), (_, yy) = attempt.covariance.tolist()
    return Match(
        parent_id=parent_id,
        child_id=child_id,
        child_to_parent=((a, b, tx), (c, d, ty)),
        covariance=((xx, xy), (xy, yy)),
        method="correlation",
    )


def _scanned(image: Array) -> Array:
    """Drop rows at the bottom that were never filled, because the scan was stopped early."""
    flat = np.ptp(image, axis=1) == 0
    return image[: len(image) - int(np.argmin(flat[::-1]))] if flat.any() and not flat.all() else image


def _rotation(angle: float) -> Array:
    c, s = np.cos(angle), np.sin(angle)
    return np.array([[c, -s], [s, c]])


def _steps(sigma: float, edge: float) -> Array:
    """Values covering two sigma either way. Each step moves the child's edge by two pixels or less."""
    n = int(np.ceil(2 * sigma / (2 * edge)))
    return np.linspace(-2 * sigma, 2 * sigma, 2 * n + 1) if n else np.zeros(1)


def _crop(image: Array, origin: Array, size: Array) -> tuple[Array, Array]:
    """Cut out a window that may run past the image. The mask says which pixels are real."""
    out, inside = np.zeros(size[::-1]), np.zeros(size[::-1], bool)
    lo = np.maximum(origin, 0)
    hi = np.minimum(origin + size, image.shape[::-1])
    if (hi > lo).all():
        to = tuple(slice(a - o, b - o) for a, b, o in zip(lo[::-1], hi[::-1], origin[::-1], strict=True))
        out[to] = image[lo[1] : hi[1], lo[0] : hi[0]]
        inside[to] = True
    return out, inside


def _shrink(image: Array, k: int) -> Array:
    """Average k x k blocks. Drops a last part-block, so coordinates simply divide by k."""
    rows, columns = (n // k for n in image.shape)
    return image[: rows * k, : columns * k].reshape(rows, k, columns, k).mean(axis=(1, 3))


def _reduce(child: Array, linear: Array) -> tuple[Array, int]:
    """Blur and shrink the child to about two samples per parent pixel, so warping it does not alias."""
    factor = 1 / np.sqrt(abs(np.linalg.det(linear)))
    step = max(1, int(factor / 2))
    child = _shrink(child, step)
    blur = 0.29 * factor / step  # standard deviation of a pixel-wide box
    return ndimage.gaussian_filter(child, blur) if factor > 1 else child, step


def _warp(reduced: Array, step: int, m: Array, centre: Array, at: Array, shape: Array, every: int):
    """Draw every n-th pixel of an image of the given (columns, rows), with the child's centre at `at`."""
    back = np.linalg.inv(m) / step
    # ndimage indexes (row, column) from pixel centres; our coordinates are (column, row) from corners.
    offset = centre / step - back @ (at - 0.5) - 0.5
    back = back * every
    flipped = back[::-1, ::-1]
    size = (int(np.ceil(shape[1] / every)), int(np.ceil(shape[0] / every)))
    shift: Any = offset[::-1]  # SciPy's type hints allow only a number here
    # SciPy already checks pixel bounds. A sentinel avoids rebuilding coordinate grids for
    # every refinement step. The inputs were checked for non-finite pixels before searching.
    image = ndimage.affine_transform(reduced, flipped, shift, size, order=1, mode="constant", cval=np.nan)
    mask = ~np.isnan(image)
    image[~mask] = 0
    return image, mask


def _blur(image: Array, sigma: float) -> Array:
    """Gaussian blur, with zeros outside. A wide one is done on a shrunken copy, which is far quicker."""
    k = int(sigma / 4)
    if k < 2:
        return ndimage.gaussian_filter(image, sigma, mode="constant", truncate=3)
    padded = np.pad(image, [(0, -n % k) for n in image.shape])
    small = ndimage.gaussian_filter(_shrink(padded, k), sigma / k, mode="constant", truncate=3)
    shift: Any = 0.5 / k - 0.5  # centre of each pixel, on the shrunken copy
    return ndimage.affine_transform(
        small, np.array([1 / k, 1 / k]), shift, image.shape, order=1, mode="nearest"
    )


def _band(image: Array, mask: Array, background: float, scale: float = 1.0) -> Array:
    """Remove fine noise and slow background, and even out contrast. Uses only real pixels.

    Without the last step, one bright edge of a lamella outweighs every small landmark.
    """

    def blur(sigma: float) -> Array:
        weight = _blur(mask.astype(float), sigma)
        total = _blur(np.where(mask, image, 0.0), sigma)
        return np.divide(total, weight, out=np.zeros_like(total), where=weight > 1e-3)

    detail = np.where(mask, blur(NOISE_SIGMA * scale) - blur(background * scale), 0.0)
    image = detail**2
    local = np.sqrt(np.maximum(blur(background * scale), 0))
    typical = np.sqrt(image[mask].mean()) if mask.any() else 0.0
    return detail / (local + EVEN_OUT * typical) if typical > 0 else detail


def _ncc(a: Array, b: Array, mask: Array) -> float:
    if mask.sum() < 16:
        return 0.0
    x, y = a[mask], b[mask]
    x -= x.mean()
    y -= y.mean()
    # Avoid starting a BLAS thread team for every small inner product.
    size = np.sqrt(np.einsum("i,i", x, x) * np.einsum("i,i", y, y))
    return float(np.einsum("i,i", x, y) / size) if size > 0 else 0.0


class _Spectrum:
    """Masked normalised correlation of one window with many templates of the same size."""

    def __init__(self, window: Array, inside: Array, patch: Array):
        self._shape: list[int] = [next_fast_len(n, real=True) or n for n in window.shape]
        self._valid = tuple(slice(0, w - p + 1) for w, p in zip(window.shape, patch[::-1], strict=True))
        self._power = float((window**2).sum())
        self._window = rfft2(window, self._shape)
        self._square = rfft2(window**2, self._shape)
        self._inside = None if inside.all() else rfft2(inside.astype(float), self._shape)

    def correlate(self, image: Array, mask: Array) -> Array:
        t = np.conj(rfft2(image, self._shape))
        m = np.conj(rfft2(mask.astype(float), self._shape))

        def back(x) -> Array:
            return irfft2(x, self._shape)[self._valid]

        sw = back(self._window * m)
        if self._inside is None:
            # With no padding the entire template overlaps at every valid translation.
            n = max(float(mask.sum()), 1e-6)
            st = image.sum()
            vt = (image**2).sum() - st**2 / n
        else:
            n = np.maximum(back(self._inside * m), 1e-6)
            st = back(self._inside * t)
            t2 = np.conj(rfft2(image**2, self._shape))
            vt = back(self._inside * t2) - st**2 / n
        top = back(self._window * t) - sw * st / n
        vw = back(self._square * m) - sw**2 / n
        size = np.sqrt(np.maximum(vw, 0) * np.maximum(vt, 0))
        usable = (n >= MIN_OVERLAP * mask.sum()) & (size > 1e-9 * max(self._power, 1e-300))
        return np.where(usable, top / np.where(usable, size, 1), -1.0)


def _covariance(loss, at: Array, correlation: float, samples: float) -> Array:
    """Position uncertainty from how sharply the correlation falls away from its peak."""
    h = np.array([0.5, 0.5, 0.5, 0.5])
    f0, e = loss(at), np.diag(h)
    curve = np.empty((4, 4))
    for i in range(4):
        for j in range(i, 4):
            if i == j:
                v = (loss(at + e[i]) - 2 * f0 + loss(at - e[i])) / h[i] ** 2
            else:
                v = (
                    loss(at + e[i] + e[j])
                    - loss(at + e[i] - e[j])
                    - loss(at - e[i] + e[j])
                    + loss(at - e[i] - e[j])
                ) / (4 * h[i] * h[j])
            curve[i, j] = curve[j, i] = v
    information = samples * correlation / max(1 - correlation**2, 1e-3) * curve
    values, vectors = np.linalg.eigh(information)
    # A flat direction carries no information: give it a wide uncertainty, not an infinite or negative one.
    inverse = vectors @ np.diag(1 / np.maximum(values, 1e-4)) @ vectors.T
    cov = inverse[:2, :2] + SIGMA_FLOOR**2 * np.eye(2)
    return (cov + cov.T) / 2


def _main_peak(surface: Array, peak) -> Array:
    """Positions that belong to the peak itself: joined to it, above half its height, and close by."""
    labels: Array = ndimage.label(surface > surface[peak] / 2)[0]  # pyright: ignore[reportAssignmentType, reportIndexIssue]
    y, x = np.indices(surface.shape)
    close = (y - peak[0]) ** 2 + (x - peak[1]) ** 2 <= 8**2  # further along a ridge is a rival, not the peak
    return ndimage.binary_dilation((labels == labels[peak]) & close, iterations=2)


def _rivals(surface: Array, near: Array, count: int = 3) -> list[tuple[int, int]]:
    """The highest separate peaks elsewhere in the search area."""
    tops = (surface == ndimage.maximum_filter(surface, 5)) & ~near & (surface > 0)
    found = np.argwhere(tops)
    order = np.argsort(-surface[tops])[:count]
    return [(int(r), int(c)) for r, c in found[order]]


def _spread(surface: Array, near: Array, peak, samples: float) -> Array:
    """Extra uncertainty from nearby positions that fit about as well, such as along a flat layer."""
    fit = -samples / 2 * np.log(1 - np.clip(surface, 0, 0.999) ** 2)
    weight = np.where(near, np.exp(fit - fit[peak]), 0.0)
    y, x = np.indices(surface.shape)
    away = np.stack([x - peak[1], y - peak[0]])
    return np.einsum("iyx,jyx,yx->ij", away, away, weight) / weight.sum()
