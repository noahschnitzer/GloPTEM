"""Register projected tomograms in a calibrated medium-magnification reference frame."""

import json

import numpy as np

from gloptem.capture.tomogram import Projection, project
from gloptem.matching.match import find


def scipy_matrix(xy: np.ndarray) -> np.ndarray:
    """Convert corner-based XY into a scipy pull matrix on row/column pixel centres."""
    swap = np.array([[0, 1, 0.5], [1, 0, 0.5], [0, 0, 1]])
    return np.linalg.inv(swap) @ np.vstack([xy, [0, 0, 1]]) @ swap


def register(parent: Projection, child: Projection) -> dict:
    if not np.ptp(parent.pixels) or not np.ptp(child.pixels):
        return {"accepted": False, "reason": "constant image"}
    attempt = find(parent.pixels, child.pixels, scale=child.angstrom / parent.angstrom, contrast="same")
    if attempt is None:
        return {"accepted": False, "reason": "insufficient projected extent or overlap"}
    result = {
        "accepted": not attempt.reason,
        "reason": attempt.reason,
        "correlation": float(attempt.correlation),
    }
    if not attempt.reason:
        result.update(
            child_to_parent_xy=attempt.child_to_parent.tolist(),
            scipy_yx=scipy_matrix(attempt.child_to_parent).tolist(),
            centre_covariance_px2=attempt.covariance.tolist(),
        )
    return result


def run(args) -> None:
    from gloptem.tomogram_report import layer
    from gloptem.tomogram_report import report as render

    layers = []
    parent = project(args.parent, args.frames)
    args.out.mkdir(parents=True, exist_ok=True)
    results = []
    for path in args.children:
        child = project(path, args.frames)
        row = {
            "source": str(path),
            "shape": list(child.pixels.shape),
            "angstrom": child.angstrom,
            "sections": [child.start, child.stop],
            **register(parent, child),
        }
        print(path.name, row["reason"] or "accepted", row.get("correlation", ""), flush=True)
        if row["accepted"]:
            layers.append(layer(len(results), child.pixels, row["child_to_parent_xy"]))
        results.append(row)
    report = {
        "title": args.title,
        "parent": str(args.parent),
        "angstrom": parent.angstrom,
        "sections": [parent.start, parent.stop],
        "matches": results,
        "suggestions": suggest(parent.pixels, results),
    }
    (args.out / "registration.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    (args.out / "index.html").write_text(render(report, parent.pixels, layers), encoding="utf-8")


def suggest(pixels: np.ndarray, matches: list[dict], count: int = 3) -> list[dict]:
    """Rank unmeasured windows by robust, smoothed edge strength in the reference."""
    from PIL import Image, ImageDraw
    from scipy.ndimage import gaussian_gradient_magnitude

    h, w = pixels.shape
    side = max(8, min(h, w) // 8)
    if min(h, w) < side:
        return []
    mask = Image.new("L", (w, h))
    draw = ImageDraw.Draw(mask)
    for row in matches:
        if row["accepted"]:
            height, width = row["shape"]
            corners = np.array([[0, width, width, 0], [0, 0, height, height], [1] * 4])
            draw.polygon((np.asarray(row["child_to_parent_xy"]) @ corners).T.flatten().tolist(), fill=1)
    covered = np.asarray(mask)
    edges = gaussian_gradient_magnitude(pixels.astype(np.float32, copy=False), sigma=2, mode="reflect")
    candidates = []
    margin = side
    for y in range(margin, h - side - margin + 1, side // 4):
        for x in range(margin, w - side - margin + 1, side // 4):
            if covered[y : y + side, x : x + side].any():
                continue
            score = float(np.percentile(edges[y : y + side, x : x + side], 75))
            if score > 0:
                candidates.append((score, x, y))
    selected = []
    for score, x, y in sorted(candidates, reverse=True):
        if len(selected) >= count:
            break
        if any(abs(r["x"] - x) < side and abs(r["y"] - y) < side for r in selected):
            continue
        selected.append(dict(x=x, y=y, side=side, edge_strength=score))
    return selected
