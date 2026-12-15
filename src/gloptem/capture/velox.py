"""Read Velox `.emd` files: one acquisition per file, one signal per detector, corrected series or EDS map.

RosettaSciIO reads the file (lazily, images only, so multi-gigabyte stacks and spectrum streams are not
loaded). Its standard metadata leaves the stage empty, so the values come from Velox's own metadata, which
it passes through as `original_metadata`.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import numpy as np
from rsciio.emd import file_reader

from gloptem.core.models import Acquisition, Optics, StagePosition


@dataclass(frozen=True)
class VeloxFile:
    acquisition: Acquisition
    signals: dict[str, np.ndarray]  # name -> one 2D frame, the main image first
    metadata: dict[str, Any]  # of the main image, as Velox wrote it


def _is_element_map(om: dict[str, Any]) -> bool:
    """EDS maps name an analytical detector (e.g. 'DualX' for DualX1 and DualX2); images a scanning one."""
    name = om["BinaryResult"].get("Detector", "")
    return any(
        d.get("DetectorType") == "AnalyticalDetector" and d.get("DetectorName", "").startswith(name)
        for d in om.get("Detectors", {}).values()
    )


def _number(d: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        if not isinstance(d, dict) or key not in d:
            return None
        d = d[key]
    try:
        return float(d)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _signal_name(label: str) -> str:
    """'DCFI(HAADF)' -> 'DCFI-HAADF': safe as a file name and in a URL."""
    return re.sub(r"[^A-Za-z0-9-]+", "-", label).strip("-") or "signal"


def read_emd(path: Path) -> VeloxFile:
    series: dict[str, dict[str, Any]] = {}
    for d in file_reader(str(path), lazy=True, select_type="images", load_SI_image_stack=True):
        om = d["original_metadata"]
        label = unquote(d["metadata"]["General"]["title"])
        if label == "DCFI":  # RosettaSciIO drops the detector Velox shows, as in "DCFI(HAADF)"
            label = f"DCFI-{om['BinaryResult'].get('Detector', '')}"
        name = _signal_name(label)
        while name in series:
            name += "-2"
        series[name] = d
    if not series:
        raise ValueError(f"{path.name}: no images")
    maps = {n for n, d in series.items() if _is_element_map(d["original_metadata"])}
    # shortcut: a spectrum image saved without element maps is read as a plain image; check the spectrum
    # stream (select_type=None, needs `sparse`) when spectra are shown
    is_eds = bool(maps)

    # The main image carries the scan and stage values: HAADF if present, never an EDS map
    order = sorted(series, key=lambda n: (n in maps, n != "HAADF", not n.startswith("DCFI"), n))
    main = order[0]

    signals = {}
    for name in order:
        data = series[name]["data"]  # (frames, rows, columns) for a series, else (rows, columns)
        if data.ndim == 3:
            # A drift-corrected series accumulates, so its last frame is the finished image
            data = data[-1 if name.startswith("DCFI") else 0]
        signals[name] = np.asarray(data)
    m = series[main]["original_metadata"]
    frames = series[main]["data"].shape[0] if series[main]["data"].ndim == 3 else 1

    scan, optics, stage = m.get("Scan", {}), m.get("Optics", {}), m.get("Stage", {})
    rows, columns = signals[main].shape
    start = datetime.fromtimestamp(int(m["Acquisition"]["AcquisitionStartDatetime"]["DateTime"]), UTC)
    frame_time = _number(scan, "FrameTime")

    scan_offset = None
    area = [_number(scan, "ScanArea", k) for k in ("left", "top", "right", "bottom")]
    field = (_number(optics, "FullScanFieldOfView", "x"), _number(optics, "FullScanFieldOfView", "y"))
    if None not in area and None not in field:
        left, top, right, bottom = area  # fractions of the full field
        scan_offset = (((left + right) / 2 - 0.5) * field[0], ((top + bottom) / 2 - 0.5) * field[1])  # type: ignore[operator]

    magnification = _number(m.get("CustomProperties", {}), "StemMagnification", "value")
    kind = "EDS" if is_eds else main
    name = (
        f"{path.stem[:4]} · {magnification / 1e6:.3g} Mx {kind}"
        if magnification
        else f"{path.stem[:4]} {kind}"
    )
    if frames > 1 and not is_eds:
        name += f", {frames} frames"

    width, height = (
        _number(m, "BinaryResult", "PixelSize", "width"),
        _number(m, "BinaryResult", "PixelSize", "height"),
    )
    spot = _number(optics, "SpotIndex")
    acquisition = Acquisition(
        id=re.sub(r"[^A-Za-z0-9_-]", "-", path.stem),
        name=name,
        modality="eds" if is_eds else "stem_image",
        scan_system="Velox",
        route="watched",
        time_start=start,
        time_end=start + timedelta(seconds=frame_time * frames) if frame_time else None,
        source_path=str(path),
        shape=(columns, rows),
        pixel_size=(width, height) if width and height else None,
        scan_rotation=_number(scan, "ScanRotation"),
        scan_offset=scan_offset,
        dwell_time=_number(scan, "DwellTime") or None,
        line_time=_number(scan, "LineTime") or None,
        stage=StagePosition(
            x=_number(stage, "Position", "x"),
            y=_number(stage, "Position", "y"),
            z=_number(stage, "Position", "z"),
            alpha=_number(stage, "AlphaTilt"),
            beta=_number(stage, "BetaTilt"),
        ),
        optics=Optics(
            defocus=_number(optics, "Defocus"),
            convergence_angle=_number(optics, "BeamConvergence"),
            spot_size=int(spot) if spot is not None else None,
            high_tension=_number(optics, "AccelerationVoltage"),
        ),
        state_match="embedded",
    )
    return VeloxFile(acquisition, signals, m)
