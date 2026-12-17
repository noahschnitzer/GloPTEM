"""Synthetic reliability model for rigid transforms. Scores are advisory on experimental data."""

import json
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi
from scipy.special import expit

from gloptem.volume.registration import ncc, points, warp

FEATURES = ["whole", "weakest_depth", "spread", "texture", "smoothed", "inside"]


def features(parent, child, m):
    """Six numbers on how well a placement agrees. Samples outside the reference are left out of five."""
    x = points(child, 12)
    coords = m[:3, :3] @ x + m[:3, 3, None]
    inside = np.all((coords >= 0) & (coords < np.array(parent.data.shape)[:, None]), axis=0)
    keep = inside if inside.sum() >= 30 else np.ones_like(inside)
    a = warp(parent.data, m, x)
    b = warp(child.data, np.eye(4), x)
    depths = np.array_split(np.arange(len(a)), 3)
    sections = [ncc(a[i[keep[i]]], b[i[keep[i]]]) for i in depths if keep[i].sum() >= 8]
    sections = sections or [ncc(a[keep], b[keep])]
    shape = tuple(min(12, s) for s in child.data.shape)
    low_a = ndi.gaussian_filter(a.reshape(shape), 0.85).ravel()
    low_b = ndi.gaussian_filter(b.reshape(shape), 0.85).ravel()
    return np.array(
        [
            ncc(a[keep], b[keep]),
            min(sections),
            np.std(sections),
            ncc((a - low_a)[keep], (b - low_b)[keep]),
            ncc(low_a[keep], low_b[keep]),
            inside.mean(),
        ]
    )


@lru_cache
def model():
    params = json.loads(Path(__file__).with_name("confidence.json").read_text())
    if params["features"] != FEATURES:
        raise ValueError("Feature schema does not match reliability model")
    return params


def predict(values):
    params = model()
    return float(expit(np.dot(values, params["weights"]) + params["bias"]))
