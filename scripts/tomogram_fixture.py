"""Create synthetic multiscale MRCs with known crop offsets and independent noise."""

import argparse
import json
from pathlib import Path

import mrcfile
import numpy as np
from scipy.ndimage import gaussian_filter


def generate(out: Path):
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(1601)
    noise = rng.standard_normal((1024, 1024))
    scene = gaussian_filter(noise, 3) + 3 * gaussian_filter(noise, 12)
    scene /= scene.std()

    def save(name, image, size):
        with mrcfile.new(str(out / name)) as m:
            m.set_data((image + rng.normal(0, 0.7, (12, *image.shape))).astype(np.float32))
            m.voxel_size = size

    save("medium.mrc", scene.reshape(512, 2, 512, 2).mean((1, 3)), 4)
    truth = {}
    for i, (x, y) in enumerate(rng.integers(0, 832, (14, 2))):
        name = f"high-{i:02}.mrc"
        save(name, scene[y : y + 192, x : x + 192], 2)
        truth[name] = [x / 2, y / 2]
    save("unrelated.mrc", gaussian_filter(rng.normal(size=(192, 192)), 2) * 8, 2)
    (out / "truth.json").write_text(json.dumps(truth, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    generate(parser.parse_args().out)
