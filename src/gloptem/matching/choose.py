"""Whether two images are worth comparing, and how widely to search."""

import numpy as np
from scipy.special import ndtr

from gloptem.matching.match import MIN_CHILD_PX, Array


def search_area(
    parent_shape: tuple[int, int], child_shape: tuple[int, int], predicted: Array, covariance: Array
) -> tuple[Array, Array] | str:
    """The prediction and covariance to give `match`, or why comparing would be pointless.

    Shapes are (columns, rows). A prediction so loose that the child could be anywhere becomes a search of the
    whole parent. One looser still says little about whether the child is there at all, so it is not compared.
    """
    parent, child = np.array(parent_shape, float), np.array(child_shape, float)
    linear = predicted[:, :2]
    span = np.linalg.norm(linear, axis=0) * child
    centre = linear @ (child / 2) + predicted[:, 2]
    spread = float(np.sqrt(np.linalg.eigvalsh(covariance)[-1]))
    if span.min() < MIN_CHILD_PX:
        return f"too small to find: {span.min():.0f} pixels across in the wider image"
    if spread > parent.max() / 2:
        return "the predicted position is too uncertain to say it is in the wider image"
    if (np.abs(centre - parent / 2) > parent / 2 + span.max() / 2 + 2 * spread).any():
        return "predicted to lie outside the wider image"
    if spread > parent.min() / 6:
        return np.column_stack([linear, parent / 2 - linear @ (child / 2)]), np.diag((parent / 6) ** 2)
    return predicted, covariance


def chance_inside(
    parent_shape: tuple[int, int], child_shape: tuple[int, int], predicted: Array, covariance: Array
) -> float:
    """Roughly how likely the child's centre is to lie in the parent.

    Takes what `search_area` does, not what it returns, which may be widened to the whole parent.
    """
    centre = predicted @ [child_shape[0] / 2, child_shape[1] / 2, 1]
    sigma = np.sqrt(np.maximum(np.diag(covariance), 1e-12))
    return float(np.prod(ndtr((np.array(parent_shape) - centre) / sigma) - ndtr(-centre / sigma)))
