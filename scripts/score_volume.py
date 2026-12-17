"""Compare all pose estimates with the RFI 3D scorer at a documented working resolution."""

import argparse
import json
from pathlib import Path

import numpy as np
from hackathon_alignment.compare import check_correlations_3d
from scipy.spatial.transform import Rotation

from gloptem.volume.registration import load, points


def errors(m, truth, child, parent):
    x = points(child, 10)
    delta = (m - truth)[:3]
    displacements = delta[:, :3] @ x + delta[:, 3, None]
    distances = np.linalg.norm(parent.pitch[:, None] * displacements, axis=0) / 10
    centre = (np.array(child.data.shape) - 1) / 2
    offset = delta[:, :3] @ centre + delta[:, 3]
    angle = np.diag(parent.pitch) @ m[:3, :3] @ np.linalg.inv(truth[:3, :3]) @ np.diag(1 / parent.pitch)
    return dict(
        rms_nm=float(np.sqrt(np.mean(distances**2))),
        centre_nm=float(np.linalg.norm(parent.pitch * offset) / 10),
        rotation_deg=float(np.degrees(Rotation.from_matrix(angle).magnitude())),
    )


def evaluate(report, truth_file, limit):
    data = json.loads(report.read_text())
    truth = json.loads(truth_file.read_text()) if truth_file else None
    parent = load(Path(data["reference"]), limit)
    rows = []
    for row in data["fields"]:
        path = Path(row["path"])
        label = truth[path.name]["matrix"] if truth is not None else None
        if truth is not None and label is None:
            continue
        child = load(path, limit)
        if len(child.data) < 32:
            raise ValueError("The starter's three central slabs require >=32 working Z sections")

        def working(m, child=child):
            return np.linalg.inv(parent.original) @ np.asarray(m) @ child.original

        for name, original in row["methods"].items():
            m = working(original)
            ssim, diff = check_correlations_3d(parent.data, (child.data, m))
            result = dict(field=path.name, method=name, ssim=float(ssim), difference=float(diff))
            if label is not None:
                result.update(errors(m, working(label), child, parent))
            rows.append(result)
    summary = {}
    for name in sorted({r["method"] for r in rows}):
        subset = [r for r in rows if r["method"] == name]
        stats = dict(n=len(subset), mean_ssim=float(np.mean([r["ssim"] for r in subset])))
        for key in ["rms_nm", "centre_nm", "rotation_deg"]:
            if key in subset[0]:
                stats["median_" + key] = float(np.median([r[key] for r in subset]))
        summary[name] = stats
    result = dict(limit=limit, reference_stride=parent.stride.tolist(), summary=summary, measurements=rows)
    report.with_name("benchmark.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--truth", type=Path)
    parser.add_argument("--limit", type=int, default=256)
    args = parser.parse_args()
    evaluate(args.report, args.truth, args.limit)
