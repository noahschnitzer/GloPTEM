"""Whether two images are worth comparing, and how widely to search."""

import numpy as np

from gloptem.matching.match import MIN_CHILD_PX, Array


def search_area(
    parent_shape: tuple[int, int],
    child_shape: tuple[int, int],
    predicted: Array,
    covariance: Array,
    overview: bool = False,
) -> tuple[Array, Array] | str:
    """The prediction and covariance to give `match`, or why comparing would be pointless.

    Shapes are (columns, rows). A prediction so loose that the child could be anywhere becomes a search of the
    whole parent. One looser still says little about whether the child is there at all, so it is not compared.

    overview: the parent is the overview. Stage positions are often wrong by more than they claim, so one that
        puts the child outside, or anywhere, is ignored and the whole overview is searched.
    """
    parent, child = np.array(parent_shape, float), np.array(child_shape, float)
    linear = predicted[:, :2]
    span = np.linalg.norm(linear, axis=0) * child
    centre = linear @ (child / 2) + predicted[:, 2]
    spread = float(np.sqrt(np.linalg.eigvalsh(covariance)[-1]))
    if span.min() < MIN_CHILD_PX:
        return f"too small to find: {span.min():.0f} pixels across in the wider image"
    outside = (np.abs(centre - parent / 2) > parent / 2 + span.max() / 2 + 2 * spread).any()
    if not overview and spread > parent.max() / 2:
        return "the predicted position is too uncertain to say it is in the wider image"
    if not overview and outside:
        return "predicted to lie outside the wider image"
    if outside or spread > parent.min() / 6:
        return np.column_stack([linear, parent / 2 - linear @ (child / 2)]), np.diag((parent / 6) ** 2)
    return predicted, covariance
