"""Time live registration with one synthetic overview and repeated, known centre crops.

Run with the Python environment used for GloPTEM. This includes preview generation and both solves
per matched file. It excludes file reads, the watcher delay, database writes and the browser.
"""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np

from gloptem.capture.readers import Recording
from gloptem.core.models import Acquisition
from gloptem.pipeline import Pipeline
from gloptem.simulate.lamella import Shot, simulate


def run(count: int) -> None:
    rng = np.random.default_rng(123)
    shots = [Shot("wide", 0, 8e-6, (0, 0), 256)]
    shots.extend(Shot(str(i), i + 1, 1e-6, (0, 0), 64) for i in range(count - 1))
    sample = simulate(shots, rng)
    overview = rng.normal(size=(256, 256))
    detail = overview[112:144, 112:144].repeat(2, axis=0).repeat(2, axis=1)
    acquisitions = [a for a in sample.records if isinstance(a, Acquisition)]
    with TemporaryDirectory() as folder:
        pipeline = Pipeline(Path(folder), lambda record: None)
        pipeline.note(next(r for r in sample.records if r.type == "calibration"))
        start = perf_counter()
        for n, acquisition in enumerate(acquisitions, 1):
            image = overview if acquisition.id == "wide" else detail
            pipeline.add([Recording(acquisition, {"HAADF": lambda image=image: image})])
            if n % 25 == 0 or n == count:
                matched = len(pipeline.solution.match_ids) if pipeline.solution else 0
                print(f"{n} images, {matched} matches, {perf_counter() - start:.2f} s elapsed", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--images", type=int, default=200)
    args = parser.parse_args()
    if args.images < 2:
        parser.error("Choose at least two images")
    run(args.images)
