"""Files are made here in the layout of real ones. No microscope data is kept in the repository."""

import json
from datetime import UTC, datetime, timedelta

import h5py
import numpy as np
import pytest
import rsciio.digitalmicrograph

from gloptem.capture.readers import ReadError, _clock, find_files, link, read
from gloptem.geometry.solve import solve

SURVEY_ID = {f"Data{i}": v for i, v in enumerate((850550815, 761613770, -5, 7))}
STAGE = {"Stage X": -76.164, "Stage Y": -218.983, "Stage Z": 38.9, "Stage Alpha": -2.5, "Stage Beta": 1.0}


def axis(size, scale, units):
    return {"name": "", "size": size, "scale": scale, "units": units, "offset": 0, "navigate": False}


def gms_signal(data, axes, unique, tags):
    microscope = {"Stage Position": dict(STAGE), "Voltage": 300000.0}
    group = {"UniqueID": unique, "ImageTags": {"Microscope Info": microscope, **tags}}
    return {
        "data": data,
        "axes": axes,
        "metadata": {},
        "original_metadata": {"ImageList": {"TagGroup0": group}},
    }


def survey():
    # 00:26:23 UTC, on a computer seven hours behind
    ticks = (
        datetime(2025, 6, 26, 0, 26, 23, tzinfo=UTC) - datetime(1601, 1, 1, tzinfo=UTC)
    ).total_seconds() * 1e7
    bar = {"Acquisition Time (OS)": ticks, "Signal Name": "HAADF"}
    scan = {"Rotation": 30.0, "Sample Time": 20.0, "Flyback": 200.0, "TimeStamp": "Wed Jun 25 17:26:23 2025 "}
    image = np.arange(1024 * 1024, dtype=float).reshape(1024, 1024)
    axes = [axis(1024, 0.0025, "µm"), axis(1024, 0.0025, "µm")]
    return gms_signal(image, axes, SURVEY_ID, {"DataBar": bar, "DigiScan": scan})


def scan_4d(**changes):
    """60 rows and 100 columns of patterns, drawn at left 200, top 600 on the survey."""
    si = {
        "Date": "25/06/2025",
        "Start time": "17:26:42",
        "End time": "17:36:51",
        "Pixel time (s)": 0.02,
        "Survey Image": {
            "Spectrum Image Rect": (600.0, 200.0, 792.0, 520.0),
            "Unique Image ID": (850550815, 761613770, -5, 7),
        },
    }
    axes = [axis(60, 8.0, "nm"), axis(100, 8.0, "nm"), axis(16, 0.08, "1/nm"), axis(16, 0.08, "1/nm")]
    tags = {"DigiScan": {"Rotation": 30.0}, "SI": {"Acquisition": si | changes}}
    return gms_signal(np.zeros((60, 100, 16, 16)), axes, {f"Data{i}": i for i in range(4)}, tags)


@pytest.fixture
def gms(monkeypatch, tmp_path):
    """Write files whose contents are the given signals."""

    def write(**signals):
        monkeypatch.setattr(
            rsciio.digitalmicrograph,
            "file_reader",
            lambda path, lazy: [signals[path.rsplit("/", 1)[-1][:-4]]],
        )
        for name in signals:
            (tmp_path / f"{name}.dm4").write_bytes(name.encode())
        return link([r for p in find_files([tmp_path]) for r in read(p)])

    return write


def test_gms_image_is_converted_to_si_units(gms):
    (r,), _ = gms(survey=survey())
    a = r.acquisition
    assert (a.modality, a.shape, a.scan_system) == ("stem_image", (1024, 1024), "GMS")
    assert a.pixel_size == pytest.approx((2.5e-9, 2.5e-9))
    assert (a.stage.x, a.stage.alpha) == pytest.approx((-76.164e-6, np.radians(-2.5)))
    assert a.scan_rotation == pytest.approx(np.radians(30)) and a.dwell_time == pytest.approx(20e-6)
    assert a.optics.high_tension == 300000
    assert a.time_start == datetime(2025, 6, 26, 0, 26, 23, tzinfo=UTC)
    assert list(r.images) == ["HAADF"] and r.images["HAADF"]()[0, 1] == 1
    assert not r.warnings


def test_gms_4d_scan_goes_where_it_was_drawn_on_the_survey(gms):
    (a, b), matches = gms(survey=survey(), scan=scan_4d())
    scan, image = sorted((a, b), key=lambda r: r.acquisition.modality)
    assert scan.acquisition.modality == "4dstem" and scan.acquisition.shape == (100, 60)  # columns, rows
    assert scan.patterns().shape == (60, 100, 16, 16) and not scan.images
    assert scan.acquisition.survey_id == image.acquisition.id
    # Its own clock has no time zone, so the survey's is used, and the two stay in order.
    assert scan.acquisition.time_start - image.acquisition.time_start == timedelta(seconds=19)
    assert scan.acquisition.time_end - scan.acquisition.time_start == timedelta(minutes=10, seconds=9)
    (m,) = matches
    np.testing.assert_allclose(np.array(m.child_to_parent) @ [50, 30, 1], [360, 696])
    placed = {p.acquisition_id: p for p in solve([a.acquisition, b.acquisition, m]).placements}
    p = placed[scan.acquisition.id]
    np.testing.assert_allclose(p.position, [(360 - 512) * 2.5e-9, (512 - 696) * 2.5e-9], atol=1e-9)
    assert np.sqrt(p.absolute[0][0]) < 10e-9 and not p.alternatives


def test_the_region_is_not_used_if_the_stage_moved_afterwards(gms):
    moved = scan_4d()
    tags = moved["original_metadata"]["ImageList"]["TagGroup0"]["ImageTags"]
    tags["Microscope Info"]["Stage Position"]["Stage X"] += 1.7
    recordings, matches = gms(survey=survey(), scan=moved)
    assert not matches and any("stage moved" in w for r in recordings for w in r.warnings)


def test_a_scan_without_its_survey_says_so(gms):
    (r,), matches = gms(scan=scan_4d())
    assert not matches
    assert any("survey image is not here" in w for w in r.warnings) and any(
        "time zone" in w for w in r.warnings
    )


def test_eels_frames_are_not_mistaken_for_4d_stem(gms):
    axes = [axis(5, 1.0, ""), axis(20, 0.07, "nm"), axis(30, 0.07, "nm"), axis(64, 0.1, "eV")]
    (r,), _ = gms(eels=gms_signal(np.zeros((5, 20, 30, 64)), axes, {}, {}))
    assert (r.acquisition.modality, r.acquisition.shape) == ("eels", (30, 20))


def test_dates_that_read_two_ways_are_reported(tmp_path):
    path = tmp_path / "file"
    path.write_text("")
    import os

    january = datetime(2025, 1, 20).timestamp()
    os.utime(path, (january, january))
    warnings = []
    assert _clock("07/01/2025", "15:27:14", path, warnings) == datetime(2025, 1, 7, 15, 27, 14)
    assert len(warnings) == 1
    assert _clock("25/06/2025", "5:27:14 PM", path, []) == datetime(2025, 6, 25, 17, 27, 14)


def velox_image(
    f,
    key,
    data,
    area=(0, 0, 1, 1),
    detector="HAADF",
    start=1709189884,
    analytical=None,
    detectors=None,
    **stage,
):
    group = f.create_group(f"Data/Image/{key}")
    group["Data"] = data
    position = {"x": "-9.3709862e-006", "y": "0.00014370586066", "z": "2.88e-005"} | stage
    meta = {
        "BinaryResult": {
            "Detector": detector,
            "PixelSize": {"width": "5e-9", "height": "5e-9"},
            "PixelUnitX": "m",
        },
        "Stage": {"Position": position, "AlphaTilt": "0.05", "BetaTilt": "0"},
        "Scan": {
            "ScanRotation": "1.5",
            "DwellTime": "2e-5",
            "ScanArea": dict(zip(("left", "top", "right", "bottom"), map(str, area), strict=True)),
        },
        "Optics": {"AccelerationVoltage": "300000", "Defocus": "-2e-8", "OperatingMode": "2"},
        "Acquisition": {"AcquisitionStartDatetime": {"DateTime": str(start)}},
    }
    if detectors:
        meta["Detectors"] = detectors
    if analytical:  # the EDS detector the file names, e.g. SuperX1 for a "SuperX" map
        meta["Detectors"] = {"Detector-1": {"DetectorType": "AnalyticalDetector", "DetectorName": analytical}}
    text = np.frombuffer(json.dumps(meta).encode() + b"\0" * 10, np.uint8)
    group["Metadata"] = np.tile(text[:, None], data.shape[2])


def test_velox_keeps_the_stage_position_exactly_and_averages_frames(tmp_path):
    with h5py.File(tmp_path / "a.emd", "w") as f:
        velox_image(f, "k1", np.dstack([np.zeros((20, 30), np.uint16), np.full((20, 30), 4, np.uint16)]))
    (r,) = read(tmp_path / "a.emd")
    a = r.acquisition
    assert (a.stage.x, a.stage.alpha, a.scan_rotation) == (-9.3709862e-06, 0.05, 1.5)
    assert a.shape == (30, 20) and a.pixel_size == (5e-9, 5e-9) and a.id == "velox-k1"
    assert a.time_start == datetime.fromtimestamp(1709189884, UTC)
    assert r.images["HAADF"]().shape == (20, 30) and (r.images["HAADF"]() == 2).all()


def test_velox_eds_is_placed_with_the_scan_it_came_from(tmp_path):
    with h5py.File(tmp_path / "eds.emd", "w") as f:
        velox_image(f, "full", np.zeros((128, 128, 1), np.uint16), start=1709189000)
        # A few nanometres of noise in the stage reading is not a move.
        part = {"area": (0.25, 0.5, 0.375, 0.625), "x": "-9.375e-006"}
        velox_image(f, "part", np.zeros((16, 16, 1), np.uint16), **part)
        velox_image(f, "map", np.zeros((16, 16, 1), np.float32), detector="SuperX", **part)
        f["Data/SpectrumImage/s"] = 1
    recordings, (m,) = link(read(tmp_path / "eds.emd"))
    by_id = {r.acquisition.id: r for r in recordings}
    assert set(by_id) == {"velox-full", "velox-part", "velox-part-eds"}
    assert list(by_id["velox-part"].images) == ["HAADF"]  # not the calculated map
    assert (m.parent_id, m.child_id) == ("velox-full", "velox-part")
    np.testing.assert_allclose(np.array(m.child_to_parent) @ [8, 8, 1], [40, 72])
    placed = {p.acquisition_id: p for p in solve([*(r.acquisition for r in recordings), m]).placements}
    np.testing.assert_allclose(placed["velox-part-eds"].position, placed["velox-part"].position, atol=1e-12)


def test_velox_eds_element_maps_are_images_of_their_scan(tmp_path):
    with h5py.File(tmp_path / "si.emd", "w") as f:
        velox_image(f, "haadf", np.zeros((16, 16, 2), np.uint16))
        velox_image(f, "map", np.full((16, 16, 1), 3, np.float32), detector="SuperX", analytical="SuperX1")
        f["SharedProperties/ImageSeriesDataReference/r"] = [json.dumps({"dataPath": "/Data/Image/map"})]
        f["Displays/ImageDisplay/d"] = [
            json.dumps({"id": "Si", "data": "/SharedProperties/ImageSeriesDataReference/r"})
        ]
        f["Data/SpectrumImage/s"] = 1
    image, eds = read(tmp_path / "si.emd")
    assert list(image.images) == ["HAADF", "Si"]  # the recorded image first, so matching uses it
    assert (image.images["Si"]() == 3).all()
    assert eds.acquisition.modality == "eds" and eds.acquisition.survey_id == image.acquisition.id


def test_velox_4d_stem_admits_what_it_does_not_know(tmp_path):
    times = "".join(
        "<Image><ImageID>0</ImageID><DateTimeWithTimeZone>x</DateTimeWithTimeZone></Image>" for _ in range(9)
    )
    head = "<DateTimeWithTimeZone>2026-09-28T14:15:56+01:00</DateTimeWithTimeZone>"
    head += "<ExposureTime>0.01</ExposureTime>"
    text = (
        f"<Acquisition><Info><Detector>Ceta-2</Detector>{head}</Info><Images>{times}</Images></Acquisition>"
    )
    (tmp_path / "Velox-ab12.xml").write_text(text)
    (tmp_path / "Velox-ab12.mrc").write_bytes(b"")
    (r,) = read(tmp_path / "Velox-ab12.mrc")
    a = r.acquisition
    assert a.modality == "4dstem" and a.shape == (3, 3) and a.pixel_size is None and a.stage.x is None
    assert a.time_start == datetime(2026, 9, 28, 13, 15, 56, tzinfo=UTC)
    assert len(r.warnings) == 2


def test_a_broken_or_unknown_file_gives_a_clear_error(tmp_path):
    for name in ("half.dm4", "half.emd", "notes.txt"):
        (tmp_path / name).write_bytes(b"not finished")
        with pytest.raises(ReadError, match=name):
            read(tmp_path / name)
    (tmp_path / "._half.dm4").write_bytes(b"")
    assert [p.name for p in find_files([tmp_path])] == ["half.dm4", "half.emd"]


def test_the_same_file_always_gets_the_same_identifier(tmp_path):
    import tifffile

    for name in ("a.tif", "copy.tif"):
        tifffile.imwrite(tmp_path / name, np.arange(12, dtype=np.uint16).reshape(3, 4))
    (a,), (b,) = read(tmp_path / "a.tif"), read(tmp_path / "copy.tif")
    assert a.acquisition.id == b.acquisition.id and a.acquisition.shape == (4, 3)
    assert a.acquisition.pixel_size is None and any("pixel size" in w for w in a.warnings)


def test_velox_reads_gain_and_bias_for_each_matching_detector(tmp_path):
    detectors = {
        "Detector-0": {"DetectorName": "HAADF", "Gain": "1.5", "Offset": "0"},
        "Detector-1": {"DetectorName": "BF", "Gain": "3", "Bias": "-1"},
    }
    with h5py.File(tmp_path / "a.emd", "w") as f:
        for name in ("HAADF", "BF", "DF"):
            velox_image(f, name, np.ones((4, 4, 1), np.uint16), detector=name, detectors=detectors)
    (r,) = read(tmp_path / "a.emd")
    assert r.detector_settings == {"HAADF": {"gain": 1.5, "bias": 0}, "BF": {"gain": 3, "bias": -1}, "DF": {}}


def test_an_image_gloptem_took_is_read_back_with_its_whole_record(tmp_path):
    import tifffile

    from gloptem.capture.readers import write_capture
    from gloptem.core.models import Acquisition

    taken = Acquisition(
        name="grid-cell", modality="stem_image", scan_system="autoscript", route="capture",
        time_start=datetime(2027, 1, 20, 10, tzinfo=UTC), shape=(6, 4), pixel_size=(2e-9, 2e-9),
        scan_rotation=0.1, dwell_time=2e-6, stage={"x": 1e-6, "y": -2e-6, "alpha": 0.05}, optics={},
        state_match="embedded",
    )  # fmt: skip
    data = np.arange(24, dtype=np.float32).reshape(4, 6)
    path = write_capture(tmp_path / "cells", data, taken, "HAADF")
    assert path.name == "grid-cell.tif" and find_files([tmp_path]) == [path]  # nothing half-written is left
    (again,) = read(path)
    a = again.acquisition
    assert a.model_dump(exclude={"id", "recorded_at", "source_path"}) == taken.model_dump(
        exclude={"id", "recorded_at", "source_path"}
    )
    assert a.id == read(path)[0].acquisition.id != taken.id and a.source_path == str(path.resolve())
    assert np.array_equal(again.images["HAADF"](), data)
    with pytest.raises(FileExistsError):
        write_capture(tmp_path / "cells", data, taken, "HAADF")
    tifffile.imwrite(tmp_path / "other.tif", data)  # anyone else's TIFF is read as before
    assert read(tmp_path / "other.tif")[0].acquisition.route == "watched"
