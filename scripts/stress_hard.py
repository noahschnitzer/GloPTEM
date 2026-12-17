"""Failures the plan expects first: big in-plane turns, a field cut off at an edge, a thin reference."""

import argparse
import json
from pathlib import Path

import numpy as np

from gloptem.volume.confidence import features, predict
from gloptem.volume.phantom import CASES, PITCH, failure, specimen
from gloptem.volume.registration import Grid, align, backend, points


def run(out, device):
    xp = backend(device)
    rows = []
    for seed in range(510, 516):
        scene = specimen(np.random.default_rng(seed))
        for label in CASES:
            rng = np.random.default_rng(seed * 7 + len(label))
            array, data, truth = failure(label, scene, rng)
            parent, child = Grid(array, PITCH, np.ones(3)), Grid(data, PITCH / 2, np.ones(3))
            try:
                methods, peak, rival = align(parent, child, xp)
            except ValueError as e:
                rows.append(dict(seed=seed, case=label, error=str(e), accurate=False, passed=False))
                continue
            fitted = methods["rigid"]
            delta = (fitted - truth)[:3]
            rms = float(
                np.sqrt(np.mean(np.sum((delta[:, :3] @ points(child) + delta[:, 3, None]) ** 2, axis=0)))
            )
            score = predict(features(parent, child, fitted))
            rows.append(
                dict(
                    seed=seed,
                    case=label,
                    rms_voxels=rms,
                    score=score,
                    accurate=rms < 1,
                    passed=score >= 0.8 and (rival is None or peak - rival >= 0.03),
                )
            )
    out.write_text(json.dumps(rows, indent=2, allow_nan=False) + "\n")
    for label in CASES:
        group = [r for r in rows if r["case"] == label]
        print(
            f"{label:34} accurate {sum(r['accurate'] for r in group)}/{len(group)}"
            f"  passed {sum(r['passed'] for r in group)}"
            f"  false accepts {sum(r['passed'] and not r['accurate'] for r in group)}"
            f"  errors {sum('error' in r for r in group)}"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto")
    args = parser.parse_args()
    run(args.out, args.device)
