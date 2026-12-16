"""Write the map previews for the example session from the real TIFFs in examples/example_data.

The images are not from this session and their metadata is ignored: each is drawn where the example records
place that acquisition. Simultaneous detectors become separate previews of one acquisition, as
`gloptem import` makes them, and `gloptem demo` serves them from beside the records.

    .venv/bin/python examples/make_previews.py

shortcut: hand-picked TIFFs from other sessions; replace with an imported real session once one can be shared.
"""

import re
import shutil
from pathlib import Path

import tifffile

from gloptem.core import previews

DATA = Path("examples/example_data")
SESSION = Path("examples/session")

# Acquisition id in records.jsonl -> files, one per simultaneous detector
SOURCES = {
    "overview": sorted(DATA.glob("overview_images/1303-1936_cold_24500_x_*.tif")),
    "intermediate": sorted(DATA.glob("intermediate_images/1315-1953_cold_70000_x_*.tif")),
    "detail": [DATA / "atomic_resolution_images/rI_1254-1828_cold_1.60_Mx_0_HAADF.tif"],
}


def detector(path: Path) -> str:
    """'..._x_1_DF-S.tif' -> 'DF-S'."""
    found = re.search(r"_\d+_([A-Za-z-]+)$", path.stem)
    if not found:
        raise ValueError(f"no detector in file name: {path.name}")
    return found[1]


def main() -> None:
    shutil.rmtree(SESSION / "previews", ignore_errors=True)
    for acquisition_id, files in SOURCES.items():
        if not files:
            raise FileNotFoundError(f"no files for {acquisition_id} in {DATA}")
        images = {}
        for f in files:
            name, n = detector(f), 2
            free = name
            while free in images:  # two DF-S detectors at different angles
                free, n = f"{name}_{n}", n + 1
            image = tifffile.imread(f)
            # Velox frame series: the later frame can be an unfinished scan
            images[free] = image[0] if image.ndim == 3 else image
        previews.save(SESSION, acquisition_id, images)
        print("wrote", acquisition_id, list(images))


if __name__ == "__main__":
    main()
