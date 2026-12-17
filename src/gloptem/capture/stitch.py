"""Join images into one, at the places the solver found for them. The images themselves are never changed.

Pixel coordinates and affines follow core/models.py. The joined image's rows go down the specimen (y falls).
"""

import numpy as np
from scipy import ndimage

Array = np.ndarray


def stitch(tiles: list[tuple[Array, Array]], pixel: float) -> tuple[Array, Array]:
    """One image of all the tiles, and its pixel-to-specimen transform.

    tiles: each image with its pixel-to-specimen transform (2 x 3, metres). pixel: the joined image's pixel
    size, metres.
    Where tiles overlap they are blended, each weighted by how far inside it the point is, so no edge shows.
    Places no tile covers are NaN.
    """
    corners = []
    for image, affine in tiles:
        rows, columns = image.shape
        corners.append(affine @ np.array([[0, columns, 0, columns], [0, 0, rows, rows], [1, 1, 1, 1]]))
    xs, ys = np.hstack(corners)
    left, top = xs.min(), ys.max()
    width, height = int(np.ceil((xs.max() - left) / pixel)), int(np.ceil((top - ys.min()) / pixel))
    to_specimen = np.array([[pixel, 0, left], [0, -pixel, top]])
    total, weights = np.zeros((height, width)), np.zeros((height, width))
    for (image, affine), corner in zip(tiles, corners, strict=True):
        # Only the joined image's pixels this tile can reach.
        c0, c1 = np.clip(np.floor((corner[0] - left) / pixel), 0, width), np.ceil((corner[0] - left) / pixel)
        r0, r1 = np.clip(np.floor((top - corner[1]) / pixel), 0, height), np.ceil((top - corner[1]) / pixel)
        c, r = (
            slice(int(c0.min()), int(min(c1.max(), width))),
            slice(int(r0.min()), int(min(r1.max(), height))),
        )
        v, u = np.mgrid[r, c] + 0.5
        x, y = (row[0] * u + row[1] * v + row[2] for row in to_specimen)
        back = np.linalg.inv(np.vstack([affine, [0, 0, 1]]))[:2]
        tu, tv = (row[0] * x + row[1] * y + row[2] for row in back)  # this tile's pixel coordinates
        rows, columns = image.shape
        inside = np.minimum.reduce([tu, columns - tu, tv, rows - tv])  # pixels in from the nearest edge
        weight = np.clip(inside, 0, None)
        values = ndimage.map_coordinates(
            np.asarray(image, float), [tv - 0.5, tu - 0.5], order=1, mode="nearest"
        )
        total[r, c] += weight * values
        weights[r, c] += weight
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(weights > 0, total / weights, np.nan), to_specimen
