"""Decide when an image is too poorly placed, and suggest what to image to connect it to the map.

Only a suggestion: a person decides whether to expose the specimen. Nothing here takes an image.
"""

from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np

from gloptem.core.models import Acquisition, Placement, Solution
from gloptem.matching.match import Array

# How wide an image must be, in pixels of the wider one, to be found reliably. Measured on one real lamella.
LINK_PX = 320  # a linking image in a noisy overview, where landmarks are sparse: rarely found at 250
CLOSE_PX = 128  # a close-up in a good linking image: 35 of 36 HAADF close-ups found, against 14 of 36 at 64
PIXELS = (1024, 2048)  # image sizes to suggest, smallest first
LARGEST_SHARE = 0.6  # of the wider image's field, so that the linking image falls well inside it
SMALLEST_STEP = 1.5  # a linking image closer in size to the close-up than this adds nothing
CHI2_95 = 5.99  # 95% of a two-dimensional normal distribution lies within this


@dataclass(frozen=True)
class LinkingImage:
    """Images to take now, in this order, at the same place and scan rotation as `target_id`."""

    target_id: str
    anchor_id: str  # the placed image to connect to
    fields: tuple[float, ...]  # widths in metres, widest first
    pixels: int  # columns and rows of each
    reason: str


def linking_image(
    target_id: str, acquisitions: Iterable[Acquisition], solution: Solution
) -> LinkingImage | None:
    """What to image next so that `target_id` can be placed, or None if it needs nothing.

    Call it after matching has been tried, and before the stage moves: a linking image only connects to the
    target if it is taken at the same place.
    """
    shapes = {a.id: a.shape for a in acquisitions}
    placed = {
        p.acquisition_id: p
        for p in solution.placements
        if p.pixel_to_specimen and shapes.get(p.acquisition_id)
    }
    target = placed.get(target_id)
    if target is None or target.support != "predicted":
        return None  # already located, or it has no real-space image to match
    field = _field(target, shapes[target_id]).min()
    if 2 * _radius(np.array(target.absolute)) <= field:
        return None

    wider = [
        p
        for p in placed.values()
        if p.support != "predicted" and _field(p, shapes[p.acquisition_id]).min() > field
    ]
    if not wider:
        return None
    around = [p for p in wider if _surrounds(p, shapes[p.acquisition_id], target)]
    if around:
        anchor = min(around, key=lambda p: _pixel(p, shapes[p.acquisition_id]))
        width, pixel = (
            _field(anchor, shapes[anchor.acquisition_id]).min(),
            _pixel(anchor, shapes[anchor.acquisition_id]),
        )
        fields, pixels = _steps(field, width, pixel)
        reason = "position is less certain than the field of view"
    else:  # it could be beyond every image so far, so look as widely as the widest one first
        anchor = max(wider, key=lambda p: _field(p, shapes[p.acquisition_id]).min())
        width = _field(anchor, shapes[anchor.acquisition_id]).min()
        fields, pixels = _steps(field, width, width / PIXELS[-1])
        fields = fields if fields[0] == width else (width, *fields)
        pixels = PIXELS[-1]
        reason = "position may lie outside every placed image"
    return LinkingImage(target_id, anchor.acquisition_id, tuple(float(f) for f in fields), pixels, reason)


def _steps(close: float, wide: float, wide_pixel: float) -> tuple[tuple[float, ...], int]:
    """Fields between a close-up and a wider image, so that each is easy to find in the one before it.

    Each linking image must span LINK_PX in the image before it, and the close-up CLOSE_PX in the last. The
    spare margin is shared equally. Uses as few images as possible, then as few pixels.
    """
    if SMALLEST_STEP * close > LARGEST_SHARE * wide:
        return (wide,), PIXELS[0]  # no room between them: repeat the wider view, with today's contrast
    count = 1
    while True:
        for pixels in PIXELS:
            step = LINK_PX / pixels  # smallest allowed size of one linking image relative to the one before
            smallest = (
                LINK_PX * wide_pixel * step ** (count - 1) * CLOSE_PX / pixels
            )  # close-up this could place
            margin = (close / smallest) ** (1 / (count + 1))
            if margin >= 1:
                fields = margin * LINK_PX * wide_pixel * (margin * step) ** np.arange(count)
                return tuple(np.clip(fields, SMALLEST_STEP * close, LARGEST_SHARE * wide)), pixels
        count += 1


def _linear(p: Placement) -> Array:
    return np.array(p.pixel_to_specimen)[:, :2]


def _field(p: Placement, shape) -> Array:
    """Width and height in metres."""
    return np.linalg.norm(_linear(p), axis=0) * shape


def _pixel(p: Placement, shape) -> float:
    return float((_field(p, shape) / shape).max())


def _radius(covariance: Array) -> float:
    """Radius that holds the true position 95% of the time, in the least certain direction."""
    return float(np.sqrt(CHI2_95 * np.linalg.eigvalsh(covariance)[-1]))


def _surrounds(wide: Placement, shape, target: Placement) -> bool:
    """Whether the target's centre is inside the wide image wherever it may really be."""
    away = np.linalg.solve(_linear(wide), np.array(target.position) - np.array(wide.position))
    room = _radius(np.array(target.absolute) + np.array(wide.absolute)) / (_field(wide, shape) / shape)
    return bool((np.abs(away) + room <= np.array(shape) / 2).all())
