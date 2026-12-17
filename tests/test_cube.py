"""Looking inside spectrum images and 4D-STEM scans, and the picture an EELS scan is matched by."""

import asyncio
import json
import urllib.error
import urllib.request

import numpy as np
import pytest
from tests.test_readers import axis, gms, gms_signal, scan_4d, survey  # noqa: F401
from tests.test_server import running

from gloptem.capture.cube import Cube
from gloptem.capture.readers import SUMMED
from gloptem.pipeline import open_cube

ROWS, COLUMNS, CHANNELS = 20, 30, 64
SPECTRA = (
    np.random.default_rng(3).uniform(0, 100, (CHANNELS, ROWS, COLUMNS)).astype("float32")
)  # as GMS saves it


def si(left=200.0):
    return {
        "Date": "25/06/2025",
        "Start time": "17:26:42",
        "End time": "17:36:51",
        "Pixel time (s)": 0.02,
        "Survey Image": {
            "Spectrum Image Rect": (600.0, left, 696.0, left + 120.0),
            "Unique Image ID": (850550815, 761613770, -5, 7),
        },
    }


def eels(left=200.0):
    axes = [axis(CHANNELS, 0.5, "eV"), axis(ROWS, 8.0, "nm"), axis(COLUMNS, 8.0, "nm")]
    axes[0]["offset"] = -10.0
    tags = {"DigiScan": {"Rotation": 30.0}, "SI": {"Acquisition": si(left)}}
    return gms_signal(SPECTRA, axes, {}, tags)


def adf(left=200.0):
    axes = [axis(ROWS, 8.0, "nm"), axis(COLUMNS, 8.0, "nm")]
    tags = {
        "DigiScan": {"Rotation": 30.0},
        "DataBar": {"Signal Name": "HAADF"},
        "SI": {"Acquisition": si(left)},
    }
    return gms_signal(np.full((ROWS, COLUMNS), 7.0), axes, {f"Data{i}": i + 10 for i in range(4)}, tags)


def by_modality(recordings):
    return {r.acquisition.modality: r for r in recordings}


def test_an_eels_scan_is_shown_and_matched_by_the_adf_taken_with_it(gms):  # noqa: F811
    recordings, _ = gms(survey=survey(), spectra=eels(), adf=adf())
    scan = by_modality(recordings)["eels"]
    assert list(scan.images) == ["HAADF"] and scan.images["HAADF"]().mean() == 7
    assert scan.acquisition.shape == (COLUMNS, ROWS)


def test_an_adf_over_other_pixels_is_not_its_companion(gms):  # noqa: F811
    recordings, _ = gms(survey=survey(), spectra=eels(), elsewhere=adf(left=400.0))
    scan = by_modality(recordings)["eels"]
    assert list(scan.images) == [SUMMED]
    assert scan.images[SUMMED]().shape == (ROWS, COLUMNS)
    np.testing.assert_allclose(scan.images[SUMMED](), SPECTRA.sum(axis=0), rtol=1e-5)


def test_a_4d_scan_gets_no_virtual_image_unless_asked(gms):  # noqa: F811
    recordings, _ = gms(survey=survey(), scan=scan_4d())
    assert not by_modality(recordings)["4dstem"].images


def test_the_spectra_are_rows_columns_then_energy(gms):  # noqa: F811
    recordings, _ = gms(spectra=eels())
    scan = recordings[0]
    cube = Cube.of(scan)
    assert cube is not None and cube.data.shape == (ROWS, COLUMNS, CHANNELS)  # pyright: ignore[reportAttributeAccessIssue]
    np.testing.assert_array_equal(cube.data[3, 7], SPECTRA[:, 3, 7])  # pyright: ignore[reportIndexIssue]
    assert scan.energy == (-10.0, 0.5)


def test_the_mean_one_pixel_and_a_box_of_a_spectrum_image():
    cube = Cube("eels", np.moveaxis(SPECTRA, 0, 2), (-10.0, 0.5))
    mean, count = cube.signal()
    np.testing.assert_allclose(mean, SPECTRA.mean(axis=(1, 2)), rtol=1e-4)
    assert count <= 1024 and count > 100  # sampled, so that a big scan stays quick
    one, count = cube.signal((4, 2, 5, 3))
    assert count == 1
    np.testing.assert_array_equal(one, SPECTRA[:, 2, 4])
    box, count = cube.signal((2, 1, 6, 4))
    assert count == 12
    np.testing.assert_allclose(box, SPECTRA[:, 1:4, 2:6].mean(axis=(1, 2)), rtol=1e-5)
    edge, _ = cube.signal((COLUMNS - 1, ROWS - 1, 99, 99))  # past the edge is clipped
    np.testing.assert_array_equal(edge, SPECTRA[:, -1, -1])


def test_an_energy_window_makes_a_virtual_image():
    cube = Cube("eels", np.moveaxis(SPECTRA, 0, 2), (-10.0, 0.5))
    image = cube.virtual(cube.window(0.0, 5.0))
    channels = slice(20, 31)  # -10 + 0.5 * n, from 0 to 5 eV
    np.testing.assert_allclose(image, SPECTRA[channels].sum(axis=0), rtol=1e-4)
    np.testing.assert_allclose(cube.virtual(cube.window(None, None)), SPECTRA.sum(axis=0), rtol=1e-4)


class Counting:
    """A scan that says how it was read, as a file too slow to read twice would be."""

    def __init__(self, data):
        self.data, self.shape, self.ndim = data, data.shape, data.ndim
        self.whole, self.parts = 0, []

    def __array__(self, dtype=None, copy=None):
        self.whole += 1
        return np.asarray(self.data, dtype=dtype)

    def __getitem__(self, key):
        self.parts.append(key)
        return self.data[key]


def test_a_big_scan_is_read_in_blocks(monkeypatch):
    monkeypatch.setattr("gloptem.capture.cube.BLOCK", 4 * CHANNELS * COLUMNS * 3)  # three rows at a time
    monkeypatch.setattr("gloptem.capture.cube.budget", lambda: 0)  # too big to keep
    cube = Cube("eels", np.moveaxis(SPECTRA, 0, 2), (-10.0, 0.5))
    assert not cube.fits and len(list(cube._blocks((slice(0, CHANNELS),)))) == 7
    np.testing.assert_allclose(cube.virtual(cube.window(None, None)), SPECTRA.sum(axis=0), rtol=1e-4)


def test_a_scan_that_fits_is_read_once_however_many_masks_are_tried():
    scan = Counting(np.moveaxis(SPECTRA, 0, 2))
    cube = Cube("eels", scan, (-10.0, 0.5))
    assert cube.fits
    for low in (0.0, 1.0, 2.0, 3.0):
        np.testing.assert_allclose(
            cube.virtual(cube.window(low, 8.0)), SPECTRA[int((low + 10) * 2) : 37].sum(axis=0), rtol=1e-4
        )
    cube.signal((3, 3, 4, 4))
    cube.signal()
    assert scan.whole == 1 and not scan.parts
    assert cube.resident_bytes == SPECTRA.nbytes


def test_a_scan_too_big_to_keep_is_read_only_where_the_mask_is(monkeypatch):
    monkeypatch.setattr("gloptem.capture.cube.budget", lambda: 0)
    scan = Counting(np.moveaxis(SPECTRA, 0, 2))
    cube = Cube("eels", scan, (-10.0, 0.5))
    got = cube.virtual(cube.window(0.0, 5.0))  # channels 20 to 30
    np.testing.assert_allclose(got, SPECTRA[20:31].sum(axis=0), rtol=1e-4)
    assert scan.whole == 0 and all(k[2] == slice(20, 31) for k in scan.parts)
    flat = Counting(patterns())
    ring = Cube("4dstem", flat)
    ring.virtual(ring.disc((20, 14), 0, 6))  # a disc of radius 6 is a 13 by 13 square of the 32 by 32 pattern
    assert all(k[2:] == (slice(8, 21), slice(14, 27)) for k in flat.parts)
    assert ring.virtual(ring.disc((20, 14), 0, 6)).shape == (3, 4)


def test_a_mask_that_covers_nothing_gives_zeros(monkeypatch):
    monkeypatch.setattr("gloptem.capture.cube.budget", lambda: 0)
    cube = Cube("eels", np.moveaxis(SPECTRA, 0, 2), (-10.0, 0.5))
    assert not cube.virtual(cube.window(900.0, 950.0)).any()


def patterns():
    """3 by 4 positions: a bright disc at (20, 14), radius 6, and a faint ring, stronger in lower rows."""
    y, x = np.mgrid[:32, :32]
    r = np.hypot(x - 20, y - 14)
    data = np.zeros((3, 4, 32, 32), np.float32)
    for row in range(3):
        data[row] += (r <= 6) * 100 + ((r > 10) & (r < 13)) * (row + 1)
    return data


def test_the_undiffracted_disc_is_found():
    cube = Cube("4dstem", patterns())
    (column, row), radius = cube.bright_field()
    assert (column, row) == pytest.approx((20, 14), abs=0.2) and radius == pytest.approx(6, abs=0.4)


def test_a_ring_of_the_pattern_makes_a_virtual_image():
    cube = Cube("4dstem", patterns())
    ring = cube.virtual(cube.disc((20, 14), 10, 13))
    np.testing.assert_allclose(ring[:, 0], [ring[0, 0] * k for k in (1, 2, 3)])
    assert ring[0, 0] > 0
    bright = cube.virtual(cube.disc((20, 14), 0, 8))
    assert bright.std() == 0 and bright[0, 0] > 100 * 100
    mean, count = cube.signal()
    assert mean.shape == (32, 32) and count == 12


def test_the_routes_give_the_spectrum_pattern_and_virtual_image(gms, tmp_path):  # noqa: F811
    recordings, _ = gms(survey=survey(), spectra=eels(), adf=adf())
    scan = by_modality(recordings)["eels"].acquisition

    async def run():
        async def source(hub):
            hub.publish(scan)

        async with running(tmp_path / "s", source, session=tmp_path / "s", cube=open_cube) as address:

            def get(path):
                try:
                    with urllib.request.urlopen(
                        f"http://{address}/api/acquisitions/{scan.id}/{path}", timeout=10
                    ) as r:
                        return r.status, r.read(), r.headers
                except urllib.error.HTTPError as e:
                    return e.code, b"", {}

            about = await asyncio.to_thread(get, "cube")
            mean = await asyncio.to_thread(get, "cube/signal")
            pixel = await asyncio.to_thread(get, "cube/signal?left=4&top=2&right=5&bottom=3")
            window = await asyncio.to_thread(get, "cube/virtual?low=0&high=5")
            gone = await asyncio.to_thread(get, "nowhere/cube")
            return about, mean, pixel, window, gone

    about, mean, pixel, window, gone = asyncio.run(run())
    info = json.loads(about[1])
    assert (info["kind"], info["rows"], info["columns"], info["signal"]) == (
        "eels",
        ROWS,
        COLUMNS,
        [CHANNELS],
    )
    assert info["energy"] == {"first": -10.0, "step": 0.5}
    np.testing.assert_array_equal(np.frombuffer(pixel[1], "<f4"), SPECTRA[:, 2, 4])
    assert (pixel[2]["X-Shape"], pixel[2]["X-Count"]) == (str(CHANNELS), "1")
    assert len(np.frombuffer(mean[1], "<f4")) == CHANNELS
    image = np.frombuffer(window[1], "<f4").reshape(ROWS, COLUMNS)
    np.testing.assert_allclose(image, SPECTRA[20:31].sum(axis=0), rtol=1e-4)
    assert window[2]["X-Shape"] == f"{ROWS},{COLUMNS}"
    assert gone[0] == 404


def test_the_same_virtual_image_asked_for_at_once_is_made_once(gms, tmp_path, monkeypatch):  # noqa: F811
    recordings, _ = gms(survey=survey(), spectra=eels(), adf=adf())
    scan = by_modality(recordings)["eels"].acquisition
    calls = []
    real = Cube.virtual

    def counted(self, mask):
        calls.append(1)
        return real(self, mask)

    monkeypatch.setattr(Cube, "virtual", counted)

    async def run():
        async def source(hub):
            hub.publish(scan)

        async with running(tmp_path / "s", source, session=tmp_path / "s", cube=open_cube) as address:

            def get(path):
                with urllib.request.urlopen(
                    f"http://{address}/api/acquisitions/{scan.id}/{path}", timeout=20
                ) as r:
                    return r.status, r.read(), r.headers

            about = await asyncio.to_thread(get, "cube")
            same = await asyncio.gather(
                *[asyncio.to_thread(get, "cube/virtual?low=0&high=5") for _ in range(4)]
            )
            return json.loads(about[1]), same

    about, same = asyncio.run(run())
    assert about["fits"] is True
    assert len(calls) == 1 and {r[1] for r in same} == {same[0][1]}
    assert all(float(r[2]["X-Seconds"]) >= 0 for r in same)
