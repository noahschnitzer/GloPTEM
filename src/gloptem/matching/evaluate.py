"""Score the matcher on image pairs whose true answer is known.

    python -m gloptem.matching.evaluate                     # generated lamellae
    python -m gloptem.matching.evaluate --images *.tif      # cut pairs from real images (kept off git)
    python -m gloptem.matching.evaluate --images haadf.tif --close df.tif    # two detectors, one scan

Generated pairs show whether the matcher works in principle. Only real recordings show whether it is ready.
"""

import argparse
import time
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from scipy import ndimage

from gloptem.matching.match import Array, Contrast, match

WRONG_PX = 5.0  # an accepted match further out than this, in parent pixels, counts as wrong


@dataclass(frozen=True)
class Pair:
    kind: str
    parent: Array
    child: Array
    truth: Array | None  # child pixels to parent pixels. None if the child is not in the search area
    predicted: Array
    covariance: Array


def lamella(rng: np.random.Generator, size: int = 2048) -> Array:
    """A film cross-section: layers, protective cap, bend contrast, defects, grains and dirt."""
    y, x = np.mgrid[0:size, 0:size] / size
    rough = ndimage.gaussian_filter1d(rng.normal(size=size), size / 60) * 0.15
    depth = y + rough[None, :] * 0.1 + 0.03 * np.sin(2 * np.pi * (x + rng.random()))
    image = np.full((size, size), 0.2)
    top = 0.15 + 0.1 * rng.random()
    for _ in range(rng.integers(3, 8)):
        image[depth > top] = rng.uniform(0.4, 1.0)
        top += rng.uniform(0.03, 0.12)
    for sigma, strength in ((size / 12, 0.1), (size / 50, 0.05), (size / 250, 0.05)):
        blob = ndimage.gaussian_filter(rng.normal(size=(size, size)), sigma)
        image += strength * blob / blob.std() * (image > 0.3)
    for _ in range(120):
        cx, cy, r = rng.random() * size, rng.random() * size, rng.uniform(3, 25)
        lo = np.maximum(np.array([cy, cx]) - 4 * r, 0).astype(int)
        hi = np.minimum(np.array([cy, cx]) + 4 * r + 1, size).astype(int)
        v, u = np.mgrid[lo[0] : hi[0], lo[1] : hi[1]]
        image[lo[0] : hi[0], lo[1] : hi[1]] += rng.uniform(-0.25, 0.25) * np.exp(
            -((u - cx) ** 2 + (v - cy) ** 2) / (2 * r**2)
        )
    return image * (0.8 + 0.4 * x)


def layers_only(rng: np.random.Generator, size: int = 2048) -> Array:
    """Perfect flat layers: nothing fixes the position along them."""
    line = np.repeat(rng.uniform(0.4, 1.0, size // 64), 64)
    return np.repeat(ndimage.gaussian_filter1d(line, 3)[:, None], size, axis=1)


def lattice_only(rng: np.random.Generator, size: int = 2048) -> Array:
    """A perfect crystal, resolved in both images: every repeat fits equally well."""
    y, x = np.mgrid[0:size, 0:size]
    period = rng.uniform(36, 60)
    return 0.6 + 0.2 * (np.cos(2 * np.pi * x / period) + np.cos(2 * np.pi * y / period))


def cut_pair(
    source: Array, rng: np.random.Generator, kind: str, absent: bool = False, close: Array | None = None
) -> Pair:
    """Treat `source` as the specimen. The parent is a blurred, shrunken view; the child a close-up.

    close: cut the child from this instead, such as another detector's image from the same scan.
    """
    size = min(source.shape)
    shrink = int(rng.choice([4, 6, 8]))  # source pixels per parent pixel
    usable = size // shrink * shrink
    square = source[:usable, :usable]
    parent = square.reshape(usable // shrink, shrink, usable // shrink, shrink).mean(axis=(1, 3))
    n = int(rng.integers(320, 640))  # child pixels
    zoom = rng.uniform(0.6, 1.2)  # source pixels per child pixel
    angle = np.radians(rng.uniform(-180, 180))
    c, s = np.cos(angle), np.sin(angle)
    linear = zoom * np.array([[c, -s], [s, c]]) @ np.diag([1, np.cos(np.radians(rng.uniform(0, 5)))])
    room = 0.75 * n * zoom
    centre = rng.uniform(room, usable - room, 2)
    child = _sample(square if close is None else close, linear, centre, n)

    sigma = rng.uniform(2, 12)  # error of the prediction, in parent pixels
    miss = rng.normal(size=2) * sigma
    if absent:  # somewhere else entirely, well beyond the search area
        away = rng.uniform(0, 2 * np.pi)
        miss = (6 * sigma + n * zoom / shrink) * np.array([np.cos(away), np.sin(away)])
    turn, stretch = rng.normal() * np.radians(0.5), rng.normal() * 0.01
    ct, st = np.cos(turn), np.sin(turn)
    wrong = (1 + stretch) * np.array([[ct, -st], [st, ct]]) @ linear / shrink
    mid = np.array([n / 2, n / 2])
    truth = np.column_stack([linear / shrink, centre / shrink - linear @ mid / shrink])
    predicted = np.column_stack([wrong, centre / shrink + miss - wrong @ mid])
    return Pair(
        kind,
        _detector(parent, rng, rng.uniform(0.02, 0.06)),
        _detector(child, rng, rng.uniform(0.05, 0.3)),
        None if absent else truth,
        predicted,
        np.eye(2) * sigma**2,
    )


def _sample(source: Array, linear: Array, centre: Array, n: int) -> Array:
    offset: Any = (centre - linear @ [n / 2 - 0.5, n / 2 - 0.5] - 0.5)[::-1]
    return ndimage.affine_transform(source, linear[::-1, ::-1], offset, (n, n), order=1, mode="nearest")


def _detector(image: Array, rng: np.random.Generator, noise: float) -> Array:
    """Different gain, contrast curve, shading and noise for each image."""
    image = (image - image.min()) / max(np.ptp(image), 1e-9)
    y, x = np.mgrid[0 : image.shape[0], 0 : image.shape[1]] / max(image.shape)
    shade = 0.2 * (rng.uniform(-1, 1) * x + rng.uniform(-1, 1) * y)
    out = image ** rng.uniform(0.7, 1.4) + shade + rng.normal(size=image.shape) * noise
    return out * rng.uniform(500, 5000) + rng.uniform(0, 1000)


def generated(seed: int, count: int) -> Iterator[Pair]:
    rng = np.random.default_rng(seed)
    for _ in range(count):
        specimen = lamella(rng)
        for _ in range(4):
            yield cut_pair(specimen, rng, "lamella")
        yield cut_pair(specimen, rng, "absent", absent=True)
        yield cut_pair(layers_only(rng), rng, "layers only")
        yield cut_pair(lattice_only(rng), rng, "lattice only")


def from_images(paths: list[Path], seed: int, count: int, close_path: Path | None = None) -> Iterator[Pair]:
    from PIL import Image  # pyright: ignore[reportMissingImports]  # needed only here, so not a dependency

    rng = np.random.default_rng(seed)

    def read(path: Path) -> Array:
        image = np.asarray(Image.open(path), float)
        size = min(image.shape)
        return image[:size, :size]

    close = read(close_path) if close_path else None
    for path in paths:
        source = read(path)
        if close is not None and close.shape != source.shape:
            raise ValueError("images from one scan must have the same size")
        for _ in range(count):
            yield cut_pair(source, rng, path.name, close=close)
            yield cut_pair(source, rng, "absent", absent=True, close=close)


def score(pairs: Iterator[Pair], contrast: Contrast = "same") -> list[dict]:
    rows = []
    for p in pairs:
        start = time.perf_counter()
        a = match(p.parent, p.child, p.predicted, p.covariance, contrast=contrast)
        row = {"kind": p.kind, "seconds": time.perf_counter() - start, "error": np.inf, "chi2": np.nan}
        row |= {"accepted": a is not None and not a.reason, "reason": a.reason if a else "too small"}
        row |= {"lead": a.lead if a else 0.0, "correlation": a.correlation if a else 0.0}
        if a is not None and p.truth is not None:
            mid = np.array([p.child.shape[1] / 2, p.child.shape[0] / 2, 1])
            miss = (a.child_to_parent - p.truth) @ mid
            row["error"] = float(np.hypot(*miss))
            row["chi2"] = float(miss @ np.linalg.solve(a.covariance, miss))
        rows.append(row)
    return rows


def report(rows: list[dict]) -> None:
    print(f"{'':16}{'pairs':>6}{'accepted':>10}{'wrong':>7}{'median px':>11}{'95% px':>8}")
    for kind in dict.fromkeys(r["kind"] for r in rows):
        group = [r for r in rows if r["kind"] == kind]
        taken = [r for r in group if r["accepted"]]
        errors = [r["error"] for r in taken]
        wrong = sum(e > WRONG_PX for e in errors)
        mid, high = np.percentile(errors, [50, 95]) if errors and not wrong else (np.median(errors or [0]), 0)
        print(f"{kind[:15]:16}{len(group):6}{len(taken):10}{wrong:7}{mid:11.3f}{high:8.3f}")
    taken = [r for r in rows if r["accepted"]]
    good = [r for r in taken if r["error"] <= WRONG_PX]
    if good:
        inside = np.mean([r["chi2"] < 5.99 for r in good])
        print(f"wrong among accepted: {1 - len(good) / len(taken):.1%} (target: under 5%)")
        print(f"median error: {np.median([r['error'] for r in good]):.3f} parent pixels (target: 2)")
        print(f"true position inside the stated 95% region: {inside:.0%} of the time")
    print(f"slowest: {max(r['seconds'] for r in rows):.2f} s (target: 10)")
    print("rejected:", dict(Counter(r["reason"] for r in rows if not r["accepted"])))


def main() -> None:
    parser = argparse.ArgumentParser(description="Score the matcher on pairs with known answers")
    parser.add_argument("--images", type=Path, nargs="*", help="large real images to cut pairs from")
    parser.add_argument("--close", type=Path, help="cut close-ups from this: another detector, same scan")
    parser.add_argument("--contrast", choices=["same", "reversed", "either"], default="same")
    parser.add_argument("--count", type=int, default=20, help="specimens, or pairs per real image")
    parser.add_argument("--seed", type=int, default=1000, help="tune on 0 to 999, report on 1000 and up")
    args = parser.parse_args()
    if args.images:
        make = from_images(args.images, args.seed, args.count, args.close)
    else:
        make = generated(args.seed, args.count)
    report(score(make, args.contrast))


if __name__ == "__main__":
    main()
