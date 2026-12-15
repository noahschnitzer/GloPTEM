"""Velox reading, stage placement and import. RosettaSciIO is replaced by what it returns for a Velox file."""

import math

import numpy as np
import pytest

from gloptem.capture import velox
from gloptem.capture.importer import ASSUMED_VELOX, import_velox
from gloptem.capture.velox import read_emd
from gloptem.core.models import Acquisition, Optics, StagePosition
from gloptem.core.store import Store
from gloptem.geometry.stage import stage_solution

NM = 1e-9


def metadata(
    detector="HAADF", x=0.0, y=0.0, rotation=-math.pi / 2, area=(0, 0, 1, 1), pixel=1 * NM, field=8 * NM
):
    left, top, right, bottom = area
    return {
        "Core": {"UserId": "tester"},
        "Acquisition": {"AcquisitionStartDatetime": {"DateTime": "1752151245"}},
        "Optics": {
            "FullScanFieldOfView": {"x": str(field), "y": str(field)},
            "AccelerationVoltage": "300000",
        },
        "Stage": {"Position": {"x": str(x), "y": str(y), "z": "0"}, "AlphaTilt": "0", "BetaTilt": "0"},
        "Scan": {
            "ScanRotation": str(rotation),
            "DwellTime": "1e-6",
            "FrameTime": "0.5",
            "ScanArea": {"left": str(left), "top": str(top), "right": str(right), "bottom": str(bottom)},
        },
        "BinaryResult": {"Detector": detector, "PixelSize": {"width": str(pixel), "height": str(pixel)}},
        "Detectors": {
            "Detector-0": {"DetectorName": "HAADF", "DetectorType": "ScanningDetector"},
            "Detector-1": {"DetectorName": "DualX1", "DetectorType": "AnalyticalDetector"},
        },
        "Sample": {"SampleId": "test sample"},
        "CustomProperties": {"StemMagnification": {"value": "1000000"}},
    }


FILES: dict[str, list[dict]] = {}  # path -> what RosettaSciIO returns for it


@pytest.fixture(autouse=True)
def fake_reader(monkeypatch):
    """Files written by write_emd are 'read' from FILES; any other file goes to the real RosettaSciIO."""
    real = velox.file_reader
    FILES.clear()
    monkeypatch.setattr(velox, "file_reader", lambda path, **kw: FILES.get(path) or real(path, **kw))


def write_emd(path, series):
    """series: {title: (data, Velox metadata)}, data (frames, rows, columns) or (rows, columns)."""
    path.write_bytes(b"")
    FILES[str(path)] = [
        {"data": data, "metadata": {"General": {"title": title}}, "original_metadata": meta}
        for title, (data, meta) in series.items()
    ]


def test_reads_series_labels_frames_and_scan_area(tmp_path):
    frames = np.stack([np.full((4, 6), k, dtype=np.uint16) for k in range(3)])
    area = (0.25, 0.5, 0.75, 1.0)  # a 4 x 2 nm part of an 8 nm field, below centre
    write_emd(
        tmp_path / "0001-test.emd",
        {"DCFI": (frames, metadata(area=area)), "HAADF": (frames, metadata(area=area))},
    )
    f = read_emd(tmp_path / "0001-test.emd")
    assert list(f.signals) == ["HAADF", "DCFI-HAADF"]  # the plain detector first
    assert f.signals["HAADF"][0, 0] == 0 and f.signals["DCFI-HAADF"][0, 0] == 2  # drift-corrected: last frame
    a = f.acquisition
    assert a.shape == (6, 4) and a.modality == "stem_image" and a.name.endswith("3 frames")
    assert a.scan_offset == pytest.approx((0.0, 0.25 * 8 * NM))
    assert a.time_end is not None and (a.time_end - a.time_start).total_seconds() == pytest.approx(1.5)


def image(id, x=0.0, y=0.0, rotation=-math.pi / 2, size=100, offset=None) -> Acquisition:
    return Acquisition(
        id=id,
        name=id,
        modality="stem_image",
        scan_system="Velox",
        route="watched",
        time_start="2025-07-10T12:00:00Z",
        shape=(size, size),
        pixel_size=(1 * NM, 1 * NM),
        scan_rotation=rotation,
        scan_offset=offset,
        stage=StagePosition(x=x, y=y),
        optics=Optics(),
        state_match="embedded",
    )


def placements(*images):
    return {p.acquisition_id: p for p in stage_solution(list(images), images[0].id, ASSUMED_VELOX).placements}


def test_reference_is_upright_at_the_origin():
    p = placements(image("ref", x=5e-6, y=-3e-6))["ref"]
    assert p.position == pytest.approx((0.0, 0.0), abs=1e-15)
    assert np.allclose(p.pixel_to_specimen, ((NM, 0, -50 * NM), (0, -NM, 50 * NM)), atol=1e-15)


def test_stage_moves_map_as_measured_on_the_spectra():
    # Measured on real nested images at -90 degrees: the image moves right by stage y, down by stage x
    p = placements(image("ref"), image("moved", x=30 * NM, y=20 * NM))["moved"]
    assert p.position == pytest.approx((20 * NM, -30 * NM), abs=1e-12)


def test_scan_area_offset_moves_the_image_in_its_own_directions():
    p = placements(image("ref"), image("part", offset=(10 * NM, 5 * NM)))["part"]
    assert p.position == pytest.approx((10 * NM, -5 * NM), abs=1e-12)  # rows go down the map


def test_a_scan_turned_by_minus_90_more_is_drawn_turned_counter_clockwise():
    # Measured: a -180 degree scan matches a -90 degree one after turning it counter-clockwise
    (a, _, _), (c, _, _) = placements(image("ref"), image("turned", rotation=-math.pi))[
        "turned"
    ].pixel_to_specimen
    assert (a, c) == pytest.approx((0.0, NM), abs=1e-15)  # its columns run up the map


def test_import_writes_records_previews_and_logs_unreadable_files(tmp_path):
    data = np.arange(64 * 64 * 2, dtype=np.uint16).reshape(2, 64, 64)
    write_emd(tmp_path / "0001-wide.emd", {"HAADF": (data, metadata(pixel=2 * NM, field=128 * NM))})
    write_emd(
        tmp_path / "0002-eds.emd",
        {"Sn": (data[0].astype(np.float32), metadata(detector="DualX")), "HAADF": (data, metadata())},
    )
    (tmp_path / "0003-broken.emd").write_bytes(b"not hdf5")
    session = tmp_path / "session"
    read = import_velox(sorted(tmp_path.glob("*.emd")), session)

    assert [f.acquisition.modality for f in read] == ["stem_image", "eds"]
    assert sorted(p.name for p in (session / "previews" / "0002-eds").iterdir()) == [
        "0_HAADF.png",
        "1_Sn.png",
    ]
    store = Store(session)
    records = [s.record for s in store.all()]
    store.close()
    kinds = [r.type for r in records]
    assert kinds[:2] == ["session", "calibration"] and kinds[-1] == "solution"
    assert any(r.type == "event" and r.kind == "error" and "0003-broken" in r.detail for r in records)
    assert records[-1].reference_id == "0001-wide"  # the widest image defines the map
    with pytest.raises(FileExistsError):
        import_velox(sorted(tmp_path.glob("*.emd")), session)
