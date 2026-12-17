"""Adapt the local HAADF example to MRC for a visual check. Pixel sizes are relative only."""

import io
import zipfile
from pathlib import Path

import mrcfile
import numpy as np
import tifffile

out = Path("sessions/challenge16/haadf")
out.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile("example_data.zip") as archive:
    for folder, name, magnification in [
        ("overview_images", "survey", 24500),
        ("intermediate_images", "scan", 70000),
    ]:
        (source,) = [p for p in archive.namelist() if folder in p and p.endswith("_HAADF.tif")]
        image = tifffile.imread(io.BytesIO(archive.read(source)))
        if name == "survey":
            # The second frame of this local example is incomplete.
            image = image[0]
        with mrcfile.new(str(out / f"{name}.mrc")) as volume:
            volume.set_data(image.astype(np.float32))
            volume.voxel_size = 24500 * 1024 / (magnification * image.shape[1])
