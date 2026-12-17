"""End-to-end pose recovery on independently generated specimens and unrelated controls."""

import argparse
import json
from pathlib import Path

import numpy as np

from gloptem.volume.confidence import features, predict
from gloptem.volume.phantom import PITCH, acquire, sample, specimen
from gloptem.volume.registration import Grid, align, backend, points


def run(out, device):
    xp = backend(device)
    rows = []
    for seed in range(410, 416):
        rng = np.random.default_rng(seed)
        scene = specimen(rng)
        parent = Grid(acquire(scene, rng, 0.45, 65), PITCH, np.ones(3))
        for label, angle, noise, tilt in [
            ("standard", 7, 0.55, 60),
            ("noisy", 7, 1.5, 60),
            ("limited tilt", 7, 0.55, 40),
            ("large rotation", 18, 0.55, 60),
            ("unrelated", 7, 0.55, 60),
        ]:
            data, truth = sample(scene, rng, angle, noise, tilt, unrelated=label == "unrelated")
            child = Grid(data, PITCH / 2, np.ones(3))
            methods, peak, rival = align(parent, child, xp)
            fitted = methods["rigid"]
            score = predict(features(parent, child, fitted))
            error = None
            if truth is not None:
                delta = (fitted - truth)[:3]
                rms = np.sqrt(
                    np.mean(np.sum((delta[:, :3] @ points(child) + delta[:, 3, None]) ** 2, axis=0))
                )
                error = float(rms)
            rows.append(
                dict(
                    seed=seed,
                    case=label,
                    rms_voxels=error,
                    score=score,
                    accurate=error is not None and error < 1,
                    passed=score >= 0.8 and (rival is None or peak - rival >= 0.03),
                )
            )
    out.write_text(json.dumps(rows, indent=2, allow_nan=False) + "\n")
    for case in sorted({r["case"] for r in rows}):
        group = [r for r in rows if r["case"] == case]
        print(
            case,
            "accurate",
            sum(r["accurate"] for r in group),
            "passed",
            sum(r["passed"] for r in group),
            "false accepts",
            sum(r["passed"] and not r["accurate"] for r in group),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto")
    args = parser.parse_args()
    run(args.out, args.device)
