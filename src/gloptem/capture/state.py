"""Fill in what a file does not say, from the state log."""

from bisect import bisect_left
from datetime import timedelta

import numpy as np

from gloptem.core.models import Acquisition, StateSample

CLOSE = timedelta(seconds=3)  # a reading this near counts as taken at the same time
NEAR = timedelta(seconds=60)
STILL = 50e-9  # metres


def fill(a: Acquisition, samples: list[StateSample], clock_offset_s: float = 0.0) -> Acquisition:
    """Add the stage position and scan settings, if the file holds no stage position.

    clock_offset_s: add this to the file's time to get the time on the GloPTEM computer.
    """
    if a.stage.x is not None or not samples:
        return a
    start = a.time_start + timedelta(seconds=clock_offset_s)
    end = (a.time_end or a.time_start) + timedelta(seconds=clock_offset_s)
    times = [s.time for s in samples]
    first = max(bisect_left(times, start) - 1, 0)
    last = min(bisect_left(times, end), len(samples) - 1)
    around = samples[first : last + 1]
    nearest = min(around, key=lambda s: abs(s.time - start))
    if nearest.stage.x is None or abs(nearest.time - start) > NEAR:
        return a
    places = np.array([(s.stage.x, s.stage.y) for s in around if s.stage.x is not None], float)
    moved = any(s.stage_moving for s in around) or np.ptp(places, axis=0).max() > STILL
    covered = abs(nearest.time - start) < CLOSE and abs(around[-1].time - end) < CLOSE
    optics = a.optics.model_dump()
    return a.model_copy(
        update={
            "stage": nearest.stage,
            "optics": nearest.optics.model_copy(update={k: v for k, v in optics.items() if v is not None}),
            "scan_rotation": a.scan_rotation if a.scan_rotation is not None else nearest.scan_rotation,
            "state_match": "uncertain" if moved else "exact" if covered else "nearest",
        }
    )
