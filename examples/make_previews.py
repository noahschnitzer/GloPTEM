"""Write the map previews for the example session from the real TIFFs in examples/example_data.

The images are not from this session and their metadata is ignored: each is drawn where the example records
place that acquisition. Simultaneous detectors become separate signals of one acquisition.

    .venv/bin/python examples/make_previews.py

shortcut: hand-picked files and fixed contrast; replace with real ingest (phase 2) once it exists.
"""

import re
import shutil
from pathlib import Path

import tifffile

from gloptem.capture.previews import to_preview, write_png

DATA = Path("examples/example_data")
OUT = Path("examples/session/previews")

# Acquisition id in records.jsonl -> files, one per simultaneous detector
SOURCES = {
    "overview": sorted(DATA.glob("overview_images/1303-1936_cold_24500_x_*.tif")),
    "intermediate": sorted(DATA.glob("intermediate_images/1315-1953_cold_70000_x_*.tif")),
    "detail": [DATA / "atomic_resolution_images/rI_1254-1828_cold_1.60_Mx_0_HAADF.tif"],
}


def signal_name(path: Path) -> str:
    """'..._x_1_DF-S.tif' -> '1_DF-S': detector channel and name, unique within one acquisition."""
    found = re.search(r"_(\d+)_([A-Za-z-]+)$", path.stem)
    if not found:
        raise ValueError(f"no detector in file name: {path.name}")
    return f"{found[1]}_{found[2]}"


def main() -> None:
    shutil.rmtree(OUT, ignore_errors=True)
    for acquisition_id, files in SOURCES.items():
        if not files:
            raise FileNotFoundError(f"no files for {acquisition_id} in {DATA}")
        (OUT / acquisition_id).mkdir(parents=True)
        for f in files:
            path = OUT / acquisition_id / f"{signal_name(f)}.png"
            image = tifffile.imread(f)
            # Velox frame series: the later frame can be an unfinished scan
            write_png(path, to_preview(image[0] if image.ndim == 3 else image))
            print("wrote", path)


if __name__ == "__main__":
    main()
