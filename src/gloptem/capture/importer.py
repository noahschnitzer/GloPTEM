"""Build a session from Velox files that were saved earlier: records, previews and stage-only placement."""

from pathlib import Path

from gloptem.capture.previews import to_preview, write_png
from gloptem.capture.velox import VeloxFile, read_emd
from gloptem.core.models import Calibration, Event, Session
from gloptem.core.store import Store
from gloptem.geometry.stage import stage_solution

# Signs found by matching nested images in a 2025-07-10 Spectra session (instrument 4106): of the eight sign
# combinations, only this one puts three nested images within the stage's own error (2-14 nm) and turns a
# -180 degree scan the right way onto a -90 degree one. Velox scan rotation runs opposite to the plan's sense.
# shortcut: not yet checked on our own Spectra 300; `measured` stays False until then (PLAN.md)
ASSUMED_VELOX = Calibration(
    scan_system="Velox",
    measured=False,
    stage_to_lab=((-1.0, 0.0), (0.0, 1.0)),
    beam_shift_to_lab=((1.0, 0.0), (0.0, 1.0)),
    scan_rotation_offset=0.0,
    flip_x=False,
    flip_y=True,
    pixel_scale=1.0,
)


EDS_BLUR = 2.0  # pixels, for previews of element maps only


def _field_of_view(f: VeloxFile) -> float:
    a = f.acquisition
    return a.shape[0] * a.pixel_size[0] if a.shape and a.pixel_size else 0.0


def import_velox(
    files: list[Path], folder: Path, calibration: Calibration = ASSUMED_VELOX
) -> list[VeloxFile]:
    """Write a new session in `folder`. Unreadable files are logged as errors, not skipped silently."""
    if (folder / "session.sqlite").exists():
        raise FileExistsError(f"{folder} already holds a session")
    read, errors = [], []
    for path in files:
        try:
            read.append(read_emd(path))
        except (OSError, KeyError, ValueError) as e:
            errors.append(f"{path.name}: {e}")
    if not read:
        raise ValueError("no readable files:\n" + "\n".join(errors))
    read.sort(key=lambda f: f.acquisition.time_start)
    images = [f for f in read if f.acquisition.modality == "stem_image"] or read
    # The widest image defines the map; the earliest wins a tie
    reference = max(images, key=lambda f: (_field_of_view(f), -f.acquisition.time_start.timestamp()))

    store = Store(folder, create=True)
    try:
        first = read[0].metadata
        store.add(
            Session(
                name=folder.name,
                operator=first.get("Core", {}).get("UserId", ""),
                specimen=first.get("Sample", {}).get("SampleId", ""),
                holder=first.get("Stage", {}).get("HolderType", ""),
            )
        )
        store.add(calibration)
        for message in errors:
            store.add(
                Event(time=read[0].acquisition.time_start, kind="error", source="detected", detail=message)
            )
        for f in read:
            out = folder / "previews" / f.acquisition.id
            out.mkdir(parents=True, exist_ok=True)
            for i, (name, image) in enumerate(f.signals.items()):
                element_map = (
                    f.acquisition.modality == "eds" and i > 0
                )  # counts are sparse; the first is the image
                write_png(out / f"{i}_{name}.png", to_preview(image, sigma=EDS_BLUR if element_map else 0))
            store.add(f.acquisition)  # after its previews, so a browser never asks before they exist
        store.add(stage_solution([f.acquisition for f in read], reference.acquisition.id, calibration))
    finally:
        store.close()
    for message in errors:
        print("could not read", message)
    return read
