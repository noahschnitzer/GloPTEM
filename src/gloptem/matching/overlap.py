"""Find where two images of about the same scale meet, from the strip they share, as cells of a grid do.

The strip of one image predicted to lie inside the other is cut out and found with `match`, which then does
the work of refusing doubtful answers. Pixel coordinates and affines follow core/models.py.
"""

from dataclasses import replace

import numpy as np

from gloptem.matching.match import Attempt, Contrast, match

Array = np.ndarray

MIN_SHARED = 0.05  # fraction of the image's width or height the strip must cover; less is too thin to trust


def match_overlap(
    first: Array,
    second: Array,
    predicted: Array,
    covariance: Array,
    contrast: Contrast = "same",
) -> Attempt | None:
    """Where `second` lies on `first`. None if they are predicted to share too little to compare.

    predicted: second's pixels to first's pixels, from the plan or the stage. covariance: of that prediction's
    translation, in first's pixels squared. The answer is for the whole of `second`, as from `match`.
    """
    second = np.asarray(second, float)
    predicted = np.asarray(predicted, float)
    rows, columns = second.shape
    # Second's pixels that land inside first, as a box in second's own pixels.
    back = np.linalg.inv(np.vstack([predicted, [0, 0, 1]]))[:2]
    h, w = np.asarray(first).shape
    corners = back @ np.array([[0, w, 0, w], [0, 0, h, h], [1, 1, 1, 1]])
    left, top = np.maximum(np.floor(corners.min(axis=1)), 0).astype(int)
    right, bottom = np.minimum(np.ceil(corners.max(axis=1)), [columns, rows]).astype(int)
    if (right - left) < MIN_SHARED * columns or (bottom - top) < MIN_SHARED * rows:
        return None
    strip = second[top:bottom, left:right]
    shift = np.array([[1.0, 0, left], [0, 1, top], [0, 0, 1]])  # strip pixels to second's pixels
    found = match(first, strip, predicted @ shift, covariance, 0.0, 0.0, contrast)
    if found is None:
        return None
    # A thin strip pins down where it is better than how it is turned, so keep the predicted rotation and
    # scale, and move the whole image to put the strip's middle where it was found.
    middle = np.array([(right - left) / 2, (bottom - top) / 2])
    there = found.child_to_parent @ [*middle, 1]
    linear = predicted[:, :2]
    whole = np.column_stack([linear, there - linear @ (middle + [left, top])])
    return replace(found, child_to_parent=whole)
