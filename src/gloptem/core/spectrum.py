"""The Fourier transform of an image, as a picture: where its spots lie gives the spacings in the specimen."""

import numpy as np
from scipy import fft, ndimage

from gloptem.core.previews import pack, shrink

LARGEST = 2048  # pixels on the longer side; fine enough to keep neighbouring spots apart


def spectrum(image: np.ndarray, pixel: tuple[float, float] | None) -> tuple[bytes, dict]:
    """The logarithm of the amplitude, zero frequency in the middle, turned as the image is.

    pixel: size of one (column, row). Also returns the range to show, and `bounds`: left, top, right and
    bottom in cycles per metre, or per pixel without a size. Rows a stopped scan never reached are left out,
    as their edge would draw a bright line through the spots.
    """
    image = np.asarray(image, np.float32)
    used = np.flatnonzero(np.ptp(np.nan_to_num(image), axis=1))
    image = image[: used[-1] + 1] if used.size else image
    image = np.nan_to_num(image - np.nanmean(image))
    rows, columns = image.shape
    # Fading out towards the edges avoids the bright cross that they would otherwise make.
    window = np.outer(np.hanning(rows + 2)[1:-1], np.hanning(columns + 2)[1:-1]).astype(np.float32)
    amplitude = np.abs(np.asarray(fft.fftshift(fft.fft2(image * window, workers=-1)))).astype(float)
    small = shrink(shrink(amplitude, LARGEST).T, LARGEST).T
    small = ndimage.maximum_filter(small, 3)  # a spot is a pixel or two, too small to see in a small card
    shown = np.log(small + max(float(np.median(small)), 1e-30) * 1e-2)
    low, high = np.percentile(shown, (20, 99.98))
    data, minimum, maximum = pack(shown)
    across, down = (1 / p for p in pixel or (1.0, 1.0))
    left, top = (
        -across * (0.5 + 0.5 / columns),
        -down * (0.5 + 0.5 / rows),
    )  # each value is at its pixel's middle
    return data, dict(
        minimum=minimum,
        maximum=maximum,
        low=float(low),
        high=float(high),
        bounds=(left, top, left + across, top + down),
    )
