"""Turn microscope files into Acquisition records, with their images loaded only when asked for.

    Velox .emd          images, with EDS and EELS maps placed by the scan they came from
    Velox .mrc + .xml   4D-STEM. Velox writes no stage position or scan size in these
    GMS .dm4, .dm3      images, 4D-STEM, EELS
    .tif from GloPTEM   images it took itself in a grid run, with their whole record (`write_capture`)
    .ser .emi .tif .mib .hspy .zspy .blo .mrc   pixel sizes only, through RosettaSciIO

A value the file does not hold is left empty and listed in `warnings`; nothing is guessed silently.
"""

import hashlib
import json
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from importlib import import_module
from pathlib import Path
from typing import Any

import numpy as np

from gloptem.capture.tomogram import volume_info
from gloptem.core.models import Acquisition, Match, Modality, Optics, StagePosition

Loader = Callable[[], Any]
OTHER = {
    ".ser": "tia",
    ".emi": "tia",
    ".tif": "tiff",
    ".tiff": "tiff",
    ".mib": "quantumdetector",
    ".hspy": "hspy",
    ".zspy": "zspy",
    ".blo": "blockfile",
    ".mrc": "mrc",
    ".emd": "emd",
}
SUFFIXES = {".dm3", ".dm4", *OTHER}
LENGTHS = {"m": 1.0, "mm": 1e-3, "um": 1e-6, "nm": 1e-9, "pm": 1e-12, "a": 1e-10, "å": 1e-10}
STAGE_STILL = 50e-9  # metres; readings differ by less than this while the stage is not moving
REGION_SIGMA = 2.0  # pixels of the survey; a landmark in a real 4D scan was within 1.5 of its recorded region


NO_TIME = "no time in the file, so the file's own date is used"


class ReadError(Exception):
    """The file could not be used. The message is meant for the operator."""


@dataclass(frozen=True)
class Region:
    """Where a scan was drawn on its survey image: left, top, right, bottom."""

    box: tuple[float, float, float, float]
    fractions: bool  # of the survey's full field, as Velox stores them. Otherwise survey pixels, as GMS does

    def in_pixels(self, shape: tuple[int, int]) -> np.ndarray:
        return np.array(self.box) * (np.tile(shape, 2) if self.fractions else 1)


@dataclass(frozen=True)
class Recording:
    acquisition: Acquisition
    images: dict[str, Loader] = field(default_factory=dict)  # real-space images, by detector
    patterns: Loader | None = None  # 4D-STEM as a lazy array: rows, columns, then the pattern
    spectra: Loader | None = None  # EELS as a lazy array: rows, columns, then the energy loss
    energy: tuple[float, float] | None = None  # eV of the first channel, and eV from one channel to the next
    region: Region | None = None
    warnings: tuple[str, ...] = ()
    local_time: datetime | None = (
        None  # the computer's own clock, if the file does not say how far it is from UTC
    )
    utc_offset: timedelta | None = None  # known only if the file holds both
    detector_settings: dict[str, dict[str, float]] = field(default_factory=dict)


def find_files(paths: list[Path]) -> list[Path]:
    """Every file that can be read, looking inside folders."""
    found = []
    for path in paths:
        inside = sorted(path.rglob("*")) if path.is_dir() else [path]
        found += [p for p in inside if p.suffix.lower() in SUFFIXES and not p.name.startswith(".")]
    return found


def read(path: Path) -> list[Recording]:
    """The acquisitions in one file. Raises ReadError if there is nothing usable in it."""
    suffix = path.suffix.lower()
    try:
        if suffix in (".dm3", ".dm4"):
            found = _gms(path)
        elif suffix == ".emd" and _is_velox(path):
            found = _velox(path)
        elif suffix == ".mrc" and path.with_suffix(".xml").exists():
            found = _velox_4d(path)
        elif suffix == ".mrc" and volume_info(path):
            raise ReadError(f"{path.name} is a 3D volume. Use Open to view it in 3D.")
        elif suffix in (".tif", ".tiff") and (about := _captured(path)) is not None:
            found = _capture(path, about)
        elif suffix in OTHER:
            found = _other(path)
        else:
            raise ReadError(f"{path.name}: files of this type cannot be read")
    except ReadError:
        raise
    except Exception as e:  # readers fail in many ways on incomplete or unusual files
        raise ReadError(f"{path.name}: {type(e).__name__}: {e}") from e
    if not found:
        raise ReadError(f"{path.name}: holds no image, pattern or scan")
    return found


# --- Gatan ------------------------------------------------------------------------------------------------


def _gms(path: Path) -> list[Recording]:
    from rsciio.digitalmicrograph import file_reader

    found = []
    signals = file_reader(str(path), lazy=True)
    for n, signal in enumerate(signals):
        tags = _tags(signal["original_metadata"], n)
        image = tags.get("ImageTags", {})
        axes = _sort_axes(signal["axes"])
        if axes is None:
            continue
        scan, si = image.get("DigiScan", {}), image.get("SI", {}).get("Acquisition", {})
        microscope = image.get("Microscope Info", {})
        warnings: list[str] = []
        unique = tags.get("UniqueID", {})
        name = _gms_id(unique.get(f"Data{i}") for i in range(4)) or _file_id(path, n)

        stage, position = StagePosition(), microscope.get("Stage Position", {})
        if "Stage X" in position:  # GMS uses micrometres and degrees
            x, y, z, a, b = (position.get(f"Stage {k}") for k in ("X", "Y", "Z", "Alpha", "Beta"))
            stage = StagePosition(
                x=_times(x, 1e-6), y=_times(y, 1e-6), z=_times(z, 1e-6), alpha=_radians(a), beta=_radians(b)
            )
        elif "StageOutX" in (nion := image.get("instrument", {}).get("ImageScanned", {})):
            # Exported from Nion Swift, which uses metres and radians.
            stage = StagePosition(
                **{k: _number(nion.get(f"StageOut{n}")) for k, n in (("x", "X"), ("y", "Y"), ("z", "Z"))},
                alpha=_number(nion.get("StageOutA")),
                beta=_number(nion.get("StageOutB")),
            )
        else:
            warnings.append("no stage position in the file")

        utc, local, end = _gms_times(image.get("DataBar", {}), scan, si, path, warnings)
        dwell = _positive(si.get("Pixel time (s)")) or _times(_positive(scan.get("Sample Time")), 1e-6)
        raster = not str(si.get("Scan Options", {}).get("Scan pattern", "Raster")).startswith("Spiral")
        flyback = scan.get("Flyback")
        line = None
        if dwell and axes.shape and flyback is not None and raster and not si:
            line = dwell * axes.shape[0] + flyback * 1e-6
        nion_scan = image.get("scan", {})
        if utc is None and nion_scan and isinstance(tagged := image.get("Timestamp"), str):
            zone = image.get("TimezoneOffset")  # such as +0100
            if isinstance(zone, str) and len(zone) == 5:
                utc = datetime.fromisoformat(f"{tagged}{zone[:3]}:{zone[3:]}").astimezone(UTC)
                warnings = [w for w in warnings if w != NO_TIME]
        if not scan and not nion_scan and axes.modality == "stem_image":
            warnings.append("not marked as a STEM image, so it may come from a camera")

        survey = si.get("Survey Image", {})
        box = survey.get("Spectrum Image Rect")
        region = None
        if box is not None:
            top, left, bottom, right = (float(v) for v in box)
            region = Region((left, top, right, bottom), fractions=False)
        elif si:
            warnings.append("the scanned region was not recorded, so it is placed at the centre of the field")

        start = utc or local or _modified(path)
        acquisition = Acquisition(
            id=name,
            name=path.stem if len(signals) == 1 else f"{path.stem} {n + 1}",
            modality=axes.modality,
            scan_system="Nion" if nion_scan else "GMS",
            route="watched",
            time_start=start.astimezone(UTC),
            time_end=(start + end).astimezone(UTC) if end is not None else None,
            source_path=str(path.resolve()),
            survey_id=_gms_id(survey.get("Unique Image ID")) if region else None,
            shape=axes.shape,
            pixel_size=axes.pixel_size,
            scan_rotation=_number(nion_scan["rotation"])
            if "rotation" in nion_scan
            else _radians(scan.get("Rotation")),
            dwell_time=dwell,
            line_time=line,
            stage=stage,
            optics=Optics(high_tension=_number(microscope.get("Voltage"))),
            state_match="embedded",
        )
        data = signal["data"]
        found.append(
            Recording(
                acquisition,
                detector_settings={
                    _gms_detector(image, path): _settings(scan) | _settings(image.get("DataBar", {}))
                },
                images={_gms_detector(image, path): _image(data, axes)}
                if axes.modality == "stem_image"
                else {},
                patterns=(lambda data=data: data) if axes.modality == "4dstem" else None,
                spectra=_spectra(data, signal["axes"]) if axes.modality == "eels" else None,
                energy=_energy(signal["axes"]) if axes.modality == "eels" else None,
                region=region,
                warnings=tuple([*warnings, *axes.warnings]),
                local_time=local if utc is None else None,
                utc_offset=_offset(utc, local),
            )
        )
    return found


def _spectra(data, axes: list[dict]) -> Loader | None:
    """A spectrum image as rows, columns, energy. Not for a line scan or a stack of them."""
    kinds = [_kind(a) for a in axes]
    if len(axes) != 3 or kinds.count("energy") != 1:
        return None
    energy = kinds.index("energy")
    rows, columns = (i for i in range(3) if i != energy)
    return lambda: np.moveaxis(data, (rows, columns, energy), (0, 1, 2))


def _energy(axes: list[dict]) -> tuple[float, float] | None:
    for a in axes:
        if _kind(a) == "energy":
            factor = 1e3 if _unit(a) == "kev" else 1.0
            return float(a.get("offset", 0.0)) * factor, float(a["scale"]) * factor
    return None


def _tags(original: dict, n: int) -> dict:
    groups = original.get("ImageList", {})
    # A GMS file may start with a thumbnail, which RosettaSciIO leaves out.
    real = [
        g for g in groups.values() if isinstance(g, dict) and "ImageTags" in g and len(g["ImageTags"]) > 0
    ]
    return (real or [g for g in groups.values() if isinstance(g, dict)] or [{}])[
        min(n, max(len(real) - 1, 0))
    ]


def _gms_id(values) -> str | None:
    parts = [v for v in values or () if v is not None]
    return "gms-" + "".join(f"{int(v) & 0xFFFFFFFF:08x}" for v in parts) if len(parts) == 4 else None


def _gms_detector(image: dict, path: Path) -> str:
    name = image.get("DataBar", {}).get("Signal Name")
    if isinstance(name, str) and name:
        return name
    return next((d for d in ("HAADF", "ADF", "ABF", "BF", "DF") if d in path.stem.upper()), "image")


def _gms_times(bar: dict, scan: dict, si: dict, path: Path, warnings: list[str]):
    """UTC start if the file holds it, the start on its own clock, and how long it took."""
    utc = local = end = None
    ticks = bar.get("Acquisition Time (OS)")
    if ticks:  # 100 ns steps since 1601, in UTC
        utc = datetime(1601, 1, 1, tzinfo=UTC) + timedelta(microseconds=float(ticks) / 10)
    if isinstance(scan.get("TimeStamp"), str):
        local = _parse(scan["TimeStamp"].strip(), ["%a %b %d %H:%M:%S %Y"], path, warnings)
    if si.get("Start time") and si.get("Date"):
        local = _clock(si["Date"], si["Start time"], path, warnings)
        finish = _clock(si["Date"], si.get("End time", ""), path, [])
        if local and finish:
            end = (finish - local) % timedelta(days=1)  # it may run past midnight
    elif local is None and bar.get("Acquisition Date"):
        local = _clock(bar["Acquisition Date"], bar.get("Acquisition Time", ""), path, warnings)
    if utc is None and local is None:
        warnings.append(NO_TIME)
    return utc, local, end


def _clock(date: str, time: str, path: Path, warnings: list[str]) -> datetime | None:
    days = ["%d/%m/%Y", "%m/%d/%Y", "%Y-%m-%d", "%d.%m.%Y", "%Y/%m/%d"]
    hours = ["%H:%M:%S", "%I:%M:%S %p", "%H:%M"]
    return _parse(f"{date} {time}".strip(), [f"{d} {h}" for d in days for h in hours], path, warnings)


def _parse(text: str, formats: list[str], path: Path, warnings: list[str]) -> datetime | None:
    options = set()
    for f in formats:
        try:
            options.add(datetime.strptime(text, f))
        except ValueError:
            continue
    if len(options) > 1:  # 07/01 may be January or July
        near = _modified(path).replace(tzinfo=None)
        options = {min(options, key=lambda t: abs(t - near))}
        warnings.append(
            f"the date {text.split()[0]} could be read two ways; took it as {options.copy().pop():%d %B %Y}"
        )
    return options.pop() if options else None


def _offset(utc: datetime | None, local: datetime | None) -> timedelta | None:
    if utc is None or local is None:
        return None
    quarters = round((local - utc.replace(tzinfo=None)) / timedelta(minutes=15))
    return timedelta(minutes=15) * quarters


# --- Velox ------------------------------------------------------------------------------------------------


def _is_velox(path: Path) -> bool:
    import h5py

    with h5py.File(path, "r") as f:
        return "Data/Image" in f or "Data/SpectrumStream" in f


def _velox(path: Path) -> list[Recording]:
    """Read directly, as RosettaSciIO rounds stage positions to 1 um and cannot open every EDS file."""
    import h5py

    scans: dict[tuple, dict] = {}
    with h5py.File(path, "r") as opened:
        f: Any = opened
        names = _velox_names(f)
        for key, group in f.get("Data/Image", {}).items():
            data = group["Data"]
            if data.dtype.names or data.ndim != 3:
                continue  # complex images are calculated from the others
            meta = json.loads(bytes(group["Metadata"][:, 0]).split(b"\0")[0])
            size = meta.get("BinaryResult", {}).get("PixelSize") or {}
            if not size:
                continue  # fitted element maps, which repeat a scan that is already here
            area = tuple(sorted((meta.get("Scan", {}).get("ScanArea") or {}).items()))
            one = scans.setdefault(
                (data.shape[:2], area),
                {"meta": meta, "measured": {}, "calculated": {}, "maps": [], "settings": {}},
            )
            kind = "measured" if np.issubdtype(data.dtype, np.integer) else "calculated"
            if kind == "measured" and not one["measured"]:
                one["meta"] = meta
            detector = names.get(key) or meta["BinaryResult"].get("Detector") or "image"
            name = _free(detector, one["measured"] | one["calculated"])
            one[kind][name] = key
            one["settings"][name] = _velox_settings(meta, detector)
            if kind == "calculated" and _is_element_map(meta):
                one["maps"].append(name)
        spectra = {"eds": bool(f.get("Data/SpectrumImage")), "eels": bool(f.get("Data/EelsSpectrumImage"))}

    found = []
    for (shape, *_), one in scans.items():
        # What a detector recorded, then its EDS maps; other calculated images only if there is nothing else.
        maps = {d: one["calculated"][d] for d in one["maps"]}
        recording = _velox_scan(
            path, one["meta"], shape, one["measured"] | maps if one["measured"] else one["calculated"]
        )
        found.append(replace(recording, detector_settings=one["settings"]))
        mapped = recording.region is not None or len(scans) == 1
        for modality in (m for m, present in spectra.items() if present and mapped):
            image = recording.acquisition
            spectrum = {
                "id": f"{image.id}-{modality}",
                "name": f"{path.stem} {modality.upper()}",
                "modality": modality,
            }
            # Same scan, so it belongs exactly where its image does and needs no region of its own.
            found.append(Recording(image.model_copy(update={**spectrum, "survey_id": image.id})))
    return found


def _settings(fields: dict) -> dict[str, float]:
    values = {}
    for label, keys in (
        ("gain", ("Gain", "Detector Gain", "DetectorGain")),
        ("bias", ("Bias", "Detector Bias", "DetectorBias", "DetectorOffset")),
    ):
        for key in keys:
            if (number := _number(fields.get(key))) is not None:
                values[label] = number
                break
    return values


def _velox_settings(meta: dict, name: str) -> dict[str, float]:
    result = meta["BinaryResult"]
    detectors = meta.get("Detectors") or {}
    for label in (name, result.get("Detector")):
        if not label:
            continue
        matches = [
            d for k, d in detectors.items() if isinstance(d, dict) and label in (k, d.get("DetectorName"))
        ]
        if len(matches) == 1:
            fields = matches[0]
            if "Bias" not in fields and "Offset" in fields:
                fields = fields | {"Bias": fields["Offset"]}
            return _settings(fields) | _settings(result)
    return _settings(result)


def _velox_scan(path: Path, meta: dict, shape: tuple, keys: dict[str, str]) -> Recording:
    result, scan, optics = (meta.get(k) or {} for k in ("BinaryResult", "Scan", "Optics"))
    warnings: list[str] = []
    size = result["PixelSize"]
    reciprocal = result.get("PixelUnitX", "m") not in ("m", "")
    stem = scan.get("ScanRotation") is not None or optics.get("OperatingMode") == "2"
    if not stem:
        warnings.append("taken in TEM mode, which GloPTEM does not place yet")
    position = (meta.get("Stage") or {}).get("Position") or {}
    stage = StagePosition()
    if position:
        tilts = {k: _number(meta["Stage"].get(n)) for k, n in (("alpha", "AlphaTilt"), ("beta", "BetaTilt"))}
        stage = StagePosition(**{k: _number(position.get(k)) for k in "xyz"}, **tilts)
    else:
        warnings.append("no stage position in the file")
    region = None
    area = {k: _number(v) for k, v in (scan.get("ScanArea") or {}).items()}
    box = tuple(area.get(k) for k in ("left", "top", "right", "bottom"))
    if None not in box and box != (0.0, 0.0, 1.0, 1.0):
        region = Region(box, fractions=True)  # pyright: ignore[reportArgumentType]
    began = _number((meta.get("Acquisition", {}).get("AcquisitionStartDatetime") or {}).get("DateTime"))
    if not began:
        warnings.append(NO_TIME)
    start = datetime.fromtimestamp(began, UTC) if began else _modified(path)
    frame = _positive(_number(scan.get("FrameTime")))
    rows, columns = shape
    first = next(iter(keys.values()))
    return Recording(
        Acquisition(
            id=f"velox-{first}",
            name=path.stem if region is None else f"{path.stem} scan",
            modality="diffraction" if reciprocal else "stem_image",
            scan_system="Velox",
            route="watched",
            time_start=start,
            time_end=start + timedelta(seconds=frame) if frame else None,
            source_path=str(path.resolve()),
            shape=None if reciprocal else (columns, rows),
            pixel_size=None if reciprocal else (float(size["width"]), float(size["height"])),
            scan_rotation=_number(scan.get("ScanRotation")),
            dwell_time=_positive(_number(scan.get("DwellTime"))),
            line_time=_positive(_number(scan.get("LineTime"))),
            stage=stage,
            optics=Optics(
                defocus=_number(optics.get("Defocus")),
                convergence_angle=_number(optics.get("BeamConvergence")),
                high_tension=_number(optics.get("AccelerationVoltage")),
                spot_size=int(optics["SpotIndex"]) if str(optics.get("SpotIndex", "")).isdigit() else None,
            ),
            state_match="embedded",
        ),
        images={} if reciprocal else {d: _velox_image(path, k) for d, k in keys.items()},
        region=region,
        warnings=tuple(warnings),
    )


def _velox_image(path: Path, key: str) -> Loader:
    def load() -> np.ndarray:
        import h5py

        with h5py.File(path, "r") as f:
            return np.asarray(f[f"Data/Image/{key}/Data"], dtype=float).mean(axis=2)  # over repeated frames

    return load


def _velox_names(f: Any) -> dict[str, str]:
    """Detector name of each image: segments of one detector share a name in the image's own metadata."""
    names = {}
    for path, title in (
        ("Operations/StemInputOperation", "detector"),
        ("Operations/CameraInputOperation", "cameraName"),
    ):
        for item in f.get(path, {}).values():
            told = json.loads(item[0]) if item.shape else {}
            key = str(told.get("dataPath", "")).rsplit("/", 1)[-1]
            if key and told.get(title):
                names[key] = told[title]
    for item in f.get("Displays/ImageDisplay", {}).values():  # element maps are named only here, e.g. "Si"
        told = json.loads(item[0]) if item.shape else {}
        reference = f.get(told.get("data") or "")
        key = str(json.loads(reference[0]).get("dataPath", "") if reference is not None else "").rsplit(
            "/", 1
        )[-1]
        if key and told.get("id"):
            names.setdefault(key, told["id"])
    return names


def _is_element_map(meta: dict) -> bool:
    """An EDS map names an analytical detector, e.g. "DualX" for DualX1 and DualX2, not a scanning one."""
    name = (meta.get("BinaryResult") or {}).get("Detector") or ""
    return bool(name) and any(
        d.get("DetectorType") == "AnalyticalDetector" and str(d.get("DetectorName", "")).startswith(name)
        for d in (meta.get("Detectors") or {}).values()
    )


def _velox_4d(path: Path) -> list[Recording]:
    """Velox saves 4D-STEM as a stack of patterns, with an .xml that has only times and the detector."""
    info = {}
    count = 0
    for _, element in ET.iterparse(path.with_suffix(".xml")):
        tag = element.tag.rsplit("}", 1)[-1]
        if tag == "Image":
            count += 1
            element.clear()
        elif tag != "Images" and tag not in info and element.text:
            info[tag] = element.text.strip()  # the header comes first, so its values win
    if count == 0:
        raise ReadError(f"{path.name}: no patterns have been saved yet")
    began = datetime.fromisoformat(info["DateTimeWithTimeZone"])
    exposure = _positive(_number(info.get("ExposureTime")))
    side = round(count**0.5)
    warnings = ["Velox writes no stage position, scan size or pixel size in 4D-STEM files"]
    if side * side == count:
        warnings.append(f"took the {count} patterns as a {side} x {side} scan")

    def load():
        from rsciio.mrc import file_reader

        data = file_reader(str(path), lazy=True)[0]["data"]
        return data.reshape(side, side, *data.shape[1:]) if side * side == count else data

    return [
        Recording(
            Acquisition(
                id=path.stem.lower() if path.stem.lower().startswith("velox-") else _file_id(path, 0),
                name=f"{info.get('Detector', '4D-STEM')} {began:%H:%M:%S}",
                modality="4dstem",
                scan_system="Velox",
                route="watched",
                time_start=began,
                time_end=began + timedelta(seconds=exposure * count) if exposure else None,
                source_path=str(path.resolve()),
                shape=(side, side) if side * side == count else None,
                dwell_time=exposure,
                stage=StagePosition(),
                optics=Optics(),
                state_match="uncertain",
            ),
            patterns=load,
            warnings=tuple(warnings),
        )
    ]


# --- Images GloPTEM took itself ---------------------------------------------------------------------------

CAPTURE = "gloptem capture"  # in the description of a TIFF that `write_capture` saved


def write_capture(folder: Path, data: np.ndarray, acquisition: Acquisition, detector: str) -> Path:
    """Save an image GloPTEM took, with its record, as a TIFF that `read` turns back into that record.

    It appears under its own name only once complete, so a folder watcher never reads half of it.
    """
    import tifffile

    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{acquisition.name}.tif"
    if path.exists():
        raise FileExistsError(f"{path.name} is already there")
    about = {
        "gloptem": CAPTURE,
        "detector": detector,
        "acquisition": acquisition.model_dump(mode="json", exclude={"id", "recorded_at", "source_path"}),
    }
    partial = path.with_name(f".{path.name}.part")  # a name the readers skip
    tifffile.imwrite(partial, np.asarray(data), description=json.dumps(about), metadata=None)
    partial.replace(path)
    return path


def _captured(path: Path) -> dict | None:
    """What `write_capture` saved in this TIFF, or None if it is someone else's."""
    import tifffile

    with tifffile.TiffFile(path) as tif:
        text = tif.pages.first.description
    try:
        about = json.loads(text)
    except ValueError:
        return None
    return about if isinstance(about, dict) and about.get("gloptem") == CAPTURE else None


def _capture(path: Path, about: dict) -> list[Recording]:
    import tifffile

    fields = {**about["acquisition"], "id": _file_id(path, 0), "source_path": str(path.resolve())}
    acquisition = Acquisition.model_validate(fields)

    def load() -> np.ndarray:  # the page itself: tifffile takes a JSON description for its own and fails
        with tifffile.TiffFile(path) as tif:
            return tif.pages.first.asarray()

    return [Recording(acquisition, images={str(about["detector"]): load})]


# --- Everything else --------------------------------------------------------------------------------------


def _other(path: Path) -> list[Recording]:
    reader = import_module(f"rsciio.{OTHER[path.suffix.lower()]}").file_reader
    found = []
    signals = reader(str(path), lazy=True)
    for n, signal in enumerate(signals):
        axes = _sort_axes(signal["axes"])
        if axes is None:
            continue
        general = signal.get("metadata", {}).get("General", {})
        start = None
        if general.get("date") and general.get("time"):
            start = datetime.fromisoformat(f"{general['date']}T{general['time']}")
        warnings = ["this type of file gives no stage position", *axes.warnings]
        if start is None:
            warnings.append(NO_TIME)
        data = signal["data"]
        acquisition = Acquisition(
            id=_file_id(path, n),
            name=path.stem if len(signals) == 1 else f"{path.stem} {n + 1}",
            modality=axes.modality,
            scan_system=OTHER[path.suffix.lower()],
            route="watched",
            time_start=(start or _modified(path)).astimezone(UTC),
            source_path=str(path.resolve()),
            shape=axes.shape,
            pixel_size=axes.pixel_size,
            stage=StagePosition(),
            optics=Optics(),
            state_match="uncertain",
        )
        found.append(
            Recording(
                acquisition,
                images={"image": _image(data, axes)} if axes.modality == "stem_image" else {},
                patterns=(lambda data=data: data) if axes.modality == "4dstem" else None,
                warnings=tuple(warnings),
            )
        )
    return found


# --- Putting a scan on its survey image -------------------------------------------------------------------


def link(recordings: list[Recording]) -> tuple[list[Recording], list[Match]]:
    """Connect scans to the survey images they were drawn on, and put files without a time zone in order.

    The matches come from the recorded regions, not from comparing images. They are marked "manual" because a
    person drew the region.
    """
    recordings = [_with_image(r, recordings) for r in recordings]
    known = {r.acquisition.id: r for r in recordings}
    offsets = {}
    for r in recordings:
        if r.utc_offset is not None:
            offsets.setdefault(_folder(r), r.utc_offset)
    linked, matches = [], []
    for r in recordings:
        a = r.acquisition
        survey = known.get(a.survey_id or "")
        if r.local_time is not None:
            offset = (
                survey.utc_offset if survey and survey.utc_offset is not None else offsets.get(_folder(r))
            )
            if offset is not None:
                start = (r.local_time - offset).replace(tzinfo=UTC)
                length = a.time_end - a.time_start if a.time_end else None
                a = a.model_copy(update={"time_start": start, "time_end": start + length if length else None})
            else:
                r = replace(
                    r, warnings=(*r.warnings, "time zone not recorded; assumed to be this computer's")
                )
        if r.region is not None and r.region.fractions and (survey is None or a.modality in ("stem_image",)):
            survey = _velox_survey(a, recordings)
            if survey is not None:
                a = a.model_copy(update={"survey_id": survey.acquisition.id})
        if r.region is not None:
            match, problem = _from_region(a, r.region, survey.acquisition) if survey else (None, NO_SURVEY)
            if match is not None:
                matches.append(match)
            else:
                r = replace(r, warnings=(*r.warnings, problem))
        linked.append(replace(r, acquisition=a))
    return linked, matches


def _with_image(r: Recording, recordings: list[Recording]) -> Recording:
    """The picture to show and match a spectrum image by: the ADF taken with it, else its summed spectrum.

    The sum of an EELS scan is noisy and depends on the energy range, so the image recorded at the same time,
    over the same pixels, is better evidence of where it is. A 4D-STEM scan gets none unless there is one:
    its own virtual image needs the whole file, so it is made when someone asks (`capture/cube.py`).
    """
    if r.images or not (r.spectra or r.patterns):
        return r
    a = r.acquisition
    options = [
        c
        for c in recordings
        if c.images
        and c.acquisition.modality == "stem_image"
        and c.acquisition.scan_system == a.scan_system
        and a.shape is not None
        and c.acquisition.shape == a.shape
        and _same_pixels(c.acquisition.pixel_size, a.pixel_size)
        and (r.region is None or c.region == r.region)
        and not any("not marked as a STEM image" in w for w in c.warnings)
        and (a.stage.x is None or c.acquisition.stage.x is None or _still(a, c.acquisition))
    ]
    if options:
        nearest = min(options, key=lambda c: abs((c.acquisition.time_start - a.time_start).total_seconds()))
        return replace(r, images=dict(nearest.images))
    if r.spectra is not None:
        spectra = r.spectra
        return replace(r, images={SUMMED: lambda: np.asarray(spectra().sum(axis=2), dtype=float)})
    return r


SUMMED = "Summed spectrum"


def _same_pixels(a: tuple[float, float] | None, b: tuple[float, float] | None) -> bool:
    return a is not None and b is not None and bool(np.allclose(a, b, rtol=1e-3))


def _velox_survey(a: Acquisition, recordings: list[Recording]) -> Recording | None:
    """The latest full-field image with the same stage position and rotation, taken before the scan."""
    options = [
        r
        for r in recordings
        if r.images
        and r.region is None
        and r.acquisition.scan_system == a.scan_system
        and _still(r.acquisition, a)
        and abs((r.acquisition.scan_rotation or 0) - (a.scan_rotation or 0)) < 1e-3
        and r.acquisition.time_start <= a.time_start
    ]
    return max(options, key=lambda r: r.acquisition.time_start, default=None)


NO_SURVEY = "the survey image is not here, so the scan is placed at the centre of the field"


def _still(a: Acquisition, b: Acquisition) -> bool:
    if None in (a.stage.x, a.stage.y, b.stage.x, b.stage.y):
        return False
    here, there = (np.array([s.x, s.y], float) for s in (a.stage, b.stage))
    moved = np.linalg.norm(here - there)
    tilted = max(abs((getattr(a.stage, k) or 0) - (getattr(b.stage, k) or 0)) for k in ("alpha", "beta"))
    return bool(moved < STAGE_STILL and tilted < 1e-3)


def _from_region(a: Acquisition, region: Region, survey: Acquisition) -> tuple[Match | None, str]:
    """The match, or why the recorded region cannot be used."""
    if a.shape is None or a.pixel_size is None or survey.shape is None or survey.pixel_size is None:
        return None, "the recorded region cannot be used without pixel sizes"
    if a.stage.x is not None and not _still(a, survey):
        return None, "the stage moved after the survey image, so the recorded region is not used"
    left, top, right, bottom = region.in_pixels(survey.shape)
    scale = np.array(a.pixel_size) / np.array(survey.pixel_size)
    size = np.array([right - left, bottom - top])
    if (np.abs(np.array(a.shape) * scale / size - 1) > 0.1).any():
        return None, "the recorded region does not fit the scan's pixel size, so it is not used"
    if abs((a.scan_rotation or 0) - (survey.scan_rotation or 0)) > 1e-2:
        return None, "the scan was rotated after the survey image, so the recorded region is not used"
    x, y = np.array([left + right, top + bottom]) / 2 - scale * np.array(a.shape) / 2
    match = Match(
        id=f"region-{a.id}",
        recorded_at=a.recorded_at,
        parent_id=survey.id,
        child_id=a.id,
        child_to_parent=((float(scale[0]), 0.0, float(x)), (0.0, float(scale[1]), float(y))),
        covariance=((REGION_SIGMA**2, 0.0), (0.0, REGION_SIGMA**2)),
        method="manual",
    )
    return match, ""


# --- Small helpers ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Axes:
    modality: Modality
    shape: tuple[int, int] | None  # columns, rows
    pixel_size: tuple[float, float] | None
    stack: tuple[int, ...] = ()  # array axes to average over
    warnings: tuple[str, ...] = ()


def _sort_axes(axes: list[dict]) -> _Axes | None:
    """Work out what an array is from the units of its axes."""
    kinds = [_kind(a) for a in axes]
    real = [i for i, k in enumerate(kinds) if k == "length"]
    energy, reciprocal = kinds.count("energy"), kinds.count("reciprocal")
    warnings: tuple[str, ...] = ()
    if energy > 1 or (energy and reciprocal):
        return None  # momentum-resolved spectra have no real-space image
    if len(axes) == 4 and not energy and len(real) != 2:
        modality, real = "4dstem", [0, 1]  # units are missing, but a scan of patterns is the usual case
    elif len(axes) == 4 and not energy:
        modality = "4dstem"
    elif energy:
        modality = "eels"
        real = [i for i in range(len(axes)) if kinds[i] != "energy"]
        real = [i for i in real if kinds[i] == "length"] or real
        if len(real) != 2:
            real = []  # a line scan has no image
    elif len(axes) == 3 and reciprocal == 2:
        return _Axes("4dstem", None, None, warnings=("the number of scan rows and columns is not recorded",))
    elif reciprocal == 2:
        return _Axes("diffraction", None, None)
    elif len(axes) == 2 or len(real) == 2 or len(axes) == 3:
        modality = "stem_image"
        real = real if len(real) == 2 else [len(axes) - 2, len(axes) - 1]
    else:
        return None
    if len(real) != 2:
        return _Axes(modality, None, None)
    rows, columns = (axes[i] for i in real)
    sizes = [_times(abs(float(a["scale"])), LENGTHS.get(_unit(a), np.nan)) for a in (columns, rows)]
    pixel = None
    if all(s is not None and 1e-13 < s < 1e-3 for s in sizes):
        pixel = (float(sizes[0]), float(sizes[1]))  # pyright: ignore[reportArgumentType]
    else:
        warnings = ("no usable pixel size in the file",)
    stack = tuple(i for i in range(len(axes)) if i not in real) if modality == "stem_image" else ()
    return _Axes(modality, (int(columns["size"]), int(rows["size"])), pixel, stack, warnings)


def _unit(axis: dict) -> str:
    unit = axis.get("units")
    return unit.strip().lower().replace("µ", "u").replace("μ", "u") if isinstance(unit, str) else ""


def _kind(axis: dict) -> str:
    unit = _unit(axis)
    if unit in LENGTHS:
        return "length"
    if unit in ("ev", "kev"):
        return "energy"
    return (
        "reciprocal"
        if unit.startswith("1/") or unit.endswith(("^-1", "-1")) or unit in ("mrad", "rad")
        else "none"
    )


def _image(data, axes: _Axes) -> Loader:
    return lambda: np.asarray(data.mean(axis=axes.stack) if axes.stack else data, dtype=float)


def _free(name: str, taken) -> str:
    n, free = 2, name
    while free in taken:
        free, n = f"{name} {n}", n + 1
    return free


def _file_id(path: Path, n: int) -> str:
    """The same file gives the same identifier, so importing it twice adds nothing."""
    with path.open("rb") as f:
        start = f.read(1 << 20)
    digest = hashlib.sha1(start + str(path.stat().st_size).encode(), usedforsecurity=False).hexdigest()
    return f"file-{digest[:24]}-{n}"


def _folder(r: Recording) -> str:
    return str(Path(r.acquisition.source_path or "").parent)


def _modified(path: Path) -> datetime:
    return datetime.fromtimestamp(path.stat().st_mtime, UTC)


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if np.isfinite(number) else None


def _positive(value) -> float | None:
    number = _number(value)
    return number if number is not None and number > 0 else None


def _times(value, factor: float) -> float | None:
    number = _number(value)
    return None if number is None else number * factor


def _radians(degrees) -> float | None:
    return _times(degrees, float(np.pi / 180))
