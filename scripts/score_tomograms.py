"""Score accepted matches with the RFI starter in PYTHONPATH. Optionally check fixture offsets."""

import argparse
import json
from pathlib import Path

import mrcfile
import numpy as np
from hackathon_alignment.compare import check_correlations_2d

from gloptem.capture.tomogram import project


def score(report: Path, truth_path: Path | None):
    data = json.loads(report.read_text())
    truth = json.loads(truth_path.read_text()) if truth_path else {}
    start, stop = data["sections"]
    reference = project(Path(data["parent"]), stop - start).pixels
    scores = []
    for row in data["matches"]:
        if not row["accepted"]:
            continue
        path = Path(row["source"])
        with mrcfile.mmap(str(path), mode="r") as volume:
            stack = volume.data
            if stack.ndim != 3 or stack.shape[0] < 10:
                raise ValueError("RFI scoring requires at least ten child sections")
            ssim, diff = check_correlations_2d(reference, (stack, np.asarray(row["scipy_yx"])))
            item = {"source": str(path), "ssim": float(ssim), "difference": float(diff)}
            if path.name in truth:
                centre = np.array(stack.shape[:0:-1]) / 2
                found = np.array(row["child_to_parent_xy"]) @ np.r_[centre, 1]
                expected = truth[path.name] + centre * row["angstrom"] / data["angstrom"]
                item["error_px"] = float(np.linalg.norm(found - expected))
            scores.append(item)
    errors = [s["error_px"] for s in scores if "error_px" in s]
    summary = {
        "accepted": len(scores),
        "total": len(data["matches"]),
        "mean_ssim": float(np.mean([s["ssim"] for s in scores])) if scores else None,
    }
    if errors:
        summary.update(median_error_px=float(np.median(errors)), max_error_px=max(errors))
    print(summary)
    report.with_name("scores.json").write_text(
        json.dumps(dict(summary=summary, scores=scores), indent=2, allow_nan=False)
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--truth", type=Path)
    args = parser.parse_args()
    score(args.report, args.truth)
