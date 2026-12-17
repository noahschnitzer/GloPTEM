"""Train on perturbed transforms and unrelated fields. Test on entirely different specimens."""

import argparse
import json
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_auc_score

from gloptem.volume.confidence import FEATURES, features
from gloptem.volume.phantom import PITCH, acquire, sample, specimen
from gloptem.volume.registration import Grid, points


def cases(seed):
    rng = np.random.default_rng(seed)
    scene = specimen(rng)
    ref = Grid(acquire(scene, rng, rng.uniform(0.2, 1), rng.uniform(45, 75)), PITCH, np.ones(3))
    for i in range(6):
        data, truth = sample(
            scene, rng, noise=rng.uniform(0.15, 1.6), tilt=rng.uniform(40, 75), unrelated=i == 5
        )
        child = Grid(data, PITCH / 2, np.ones(3))
        xyz = points(child, 6)
        centre = (np.array(data.shape) - 1) / 2
        for j in range(20):
            m = truth.copy() if truth is not None else np.diag([0.5, 0.5, 0.5, 1])
            rotation = Rotation.from_rotvec(rng.normal(size=3) * rng.uniform(0.001, 0.009) * j).as_matrix()
            origin = m[:3, :3] @ centre + m[:3, 3]
            m[:3, :3] = np.diag(1 / PITCH) @ rotation @ np.diag(PITCH) @ m[:3, :3]
            m[:3, 3] = origin - m[:3, :3] @ centre + rng.normal(size=3) * (0.008 * j * j)
            if truth is None:
                m[:3, 3] = rng.uniform([0, 0, 0], [40, 90, 100])
            good = False
            if truth is not None:
                delta = (m - truth)[:3]
                error = np.linalg.norm(delta[:, :3] @ xyz + delta[:, 3, None], axis=0)
                good = bool(np.mean(error**2) < 1)
            yield features(ref, child, m), good


def dataset(seeds):
    x, y = zip(*(case for seed in seeds for case in cases(seed)), strict=True)
    return np.array(x), np.array(y)


def train(out):
    x, y = dataset(range(200, 220))
    xt, yt = dataset(range(300, 306))
    model = LogisticRegression(C=5, max_iter=500).fit(x, y)
    score = model.predict_proba(xt)[:, 1]
    accepted = score >= 0.8
    metrics = dict(
        train=len(y),
        test=len(yt),
        positives=int(yt.sum()),
        auc=float(roc_auc_score(yt, score)),
        brier=float(brier_score_loss(yt, score)),
        accepted=int(accepted.sum()),
        false_accepts=int((accepted & ~yt).sum()),
        false_rejections=int((~accepted & yt).sum()),
    )
    params = dict(
        features=FEATURES,
        weights=model.coef_[0].tolist(),
        bias=float(model.intercept_[0]),
        synthetic_metrics=metrics,
    )
    print(metrics)
    out.write_text(json.dumps(params, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    train(parser.parse_args().out)
