import asyncio
import json
import struct
import urllib.error
import urllib.request
import zlib

import numpy as np
import pytest
from tests.test_server import running

from gloptem.core import previews


def decode(data):
    """Grey levels, and opacity if there is any. Reads only the kind of PNG written here."""
    columns, rows, _, kind = struct.unpack(">IIBB", data[16:26])
    start = data.index(b"IDAT")
    size = struct.unpack(">I", data[start - 4 : start])[0]
    lines = np.frombuffer(zlib.decompress(data[start + 4 : start + 4 + size]), np.uint8).reshape(rows, -1)[
        :, 1:
    ]
    return (lines, None) if kind == 0 else (lines[:, ::2], lines[:, 1::2])


def saved(folder, image):
    previews.save(folder, "a", {"HAADF": image})
    return decode(previews.detectors(folder, "a")["HAADF"].read_bytes())


def test_small_images_are_kept_whole_and_the_right_way_up(tmp_path):
    grey, opacity = saved(tmp_path, np.arange(60.0).reshape(6, 10))
    assert grey.shape == (6, 10) and opacity is None
    assert grey[0, 0] == 0 and grey[-1, -1] == 255 and (np.diff(grey.astype(int)) >= 0).all()


def test_a_shrunken_preview_still_spans_the_whole_image(tmp_path):
    """2500 pixels do not divide into 1024. A mark must stay at the same fraction of the way across."""
    image = np.random.default_rng(0).normal(size=(1500, 2500))
    image[1480:1490, 2440:2450] = 500
    grey, _ = saved(tmp_path, image)
    assert grey.shape == (1024, 1024)
    rows, columns = np.nonzero(grey == 255)
    bright = grey[-40:, -60:] == 255
    assert bright.any()
    rows, columns = np.nonzero(bright)
    assert (columns.mean() + 1024 - 60 + 0.5) / 1024 == pytest.approx(2445 / 2500, abs=1e-3)
    assert (rows.mean() + 1024 - 40 + 0.5) / 1024 == pytest.approx(1485 / 1500, abs=1e-3)


def test_rows_never_scanned_are_transparent_and_do_not_affect_contrast(tmp_path):
    image = np.random.default_rng(1).uniform(1000, 1100, (100, 50))
    image[60:] = 0
    grey, opacity = saved(tmp_path, image)
    assert (opacity[:60] == 255).all() and (opacity[60:] == 0).all()
    assert grey[:60].std() > 50


@pytest.mark.parametrize("image", [np.zeros((8, 8)), np.full((8, 8), np.nan), np.full((8, 8), 7.0)])
def test_empty_images_do_not_fail(tmp_path, image):
    assert saved(tmp_path, image)[0].shape == (8, 8)


def test_identifiers_cannot_leave_the_session(tmp_path):
    with pytest.raises(ValueError):
        previews.detectors(tmp_path, "../secrets")


def test_the_server_sends_previews(tmp_path):
    images = {"HAADF": np.eye(8), "BF-S": 1 - np.eye(8), "DF4 2": np.eye(8)}
    previews.save(tmp_path, "img-1", images, {"HAADF": {"gain": 1.5, "bias": 0}})

    def get(address, path):
        try:
            with urllib.request.urlopen(f"http://{address}/api/{path}") as r:
                return r.status, r.headers["content-type"], r.read()
        except urllib.error.HTTPError as e:
            return e.code, None, b""

    async def run():
        async with running(tmp_path, session=tmp_path) as address:
            ask = lambda path: asyncio.to_thread(get, address, path)  # noqa: E731
            assert json.loads((await ask("previews"))[2]) == {"img-1": ["HAADF", "BF-S", "DF4_2"]}
            status, kind, data = await ask("acquisitions/img-1/preview")
            assert (status, kind) == (200, "image/png") and decode(data)[0][0, 0] == 255
            assert decode((await ask("acquisitions/img-1/preview?detector=BF-S"))[2])[0][0, 0] == 0

            def levels():
                with urllib.request.urlopen(
                    f"http://{address}/api/acquisitions/img-1/preview?levels=true"
                ) as r:
                    return json.loads(r.headers["X-Levels"]), r.read()

            info, packed = await asyncio.to_thread(levels)
            assert info == dict(minimum=0, maximum=1, low=0, high=1, gain=1.5, bias=0)
            assert packed[25] == 6  # RGBA
            for missing in ("missing/preview", "img-1/preview?detector=no", "..%2F..%2Fx/preview"):
                assert (await ask(f"acquisitions/{missing}"))[0] == 404

    asyncio.run(run())


def test_ranges_are_listed_without_the_pictures(tmp_path):
    ramp = np.linspace(0, 1, 100).reshape(10, 10)
    previews.save(tmp_path, "a", {"HAADF": 100 + ramp, "BF": ramp}, {"HAADF": {"gain": 2.0}})
    (previews.detectors(tmp_path, "a")["BF"].with_suffix(".json")).unlink()  # as in an older session
    found = previews.levels(tmp_path)
    assert list(found) == ["a/HAADF"]
    assert (
        found["a/HAADF"]["gain"] == 2.0 and 100 <= found["a/HAADF"]["low"] < found["a/HAADF"]["high"] <= 101
    )


def test_levels_preserve_extremes_before_per_image_clipping(tmp_path):
    original = np.arange(10000).reshape(100, 100) + 18000
    saved(tmp_path, original)
    path = previews.detectors(tmp_path, "a")["HAADF"]
    info = json.loads(path.with_suffix(".json").read_text())
    assert info["minimum"] < info["low"] < info["high"] < info["maximum"]
    data = path.with_suffix(".levels").read_bytes()
    start = data.index(b"IDAT")
    size = struct.unpack(">I", data[start - 4 : start])[0]
    rows = np.frombuffer(zlib.decompress(data[start + 4 : start + 4 + size]), np.uint8).reshape(100, -1)
    red, green, _, alpha = rows[:, 1:].reshape(100, 100, 4).transpose(2, 0, 1)
    values = red.astype(float) * 256 + green
    restored = info["minimum"] + values * (info["maximum"] - info["minimum"]) / 65535
    assert np.all(alpha == 255) and np.allclose(restored, original, atol=0.1)


def test_tiles_join_back_into_the_image_they_were_cut_from():
    from scipy import ndimage

    from gloptem.capture.stitch import stitch

    rng = np.random.default_rng(4)
    whole = ndimage.gaussian_filter(rng.normal(size=(300, 400)), 3)
    pixel = 2e-9
    tiles = []
    for top, left in [(0, 0), (0, 180), (130, 0), (130, 180)]:  # 220 square, sharing 40 pixels each way
        tile = whole[top : top + 170, left : left + 220]
        affine = np.array([[pixel, 0, left * pixel], [0, -pixel, -top * pixel]])  # y up the specimen
        tiles.append((tile, affine))
    joined, to_specimen = stitch(tiles, pixel)
    assert joined.shape == (300, 400)
    assert to_specimen == pytest.approx(np.array([[pixel, 0, 0], [0, -pixel, 0]]))
    np.testing.assert_allclose(joined, whole, atol=1e-9)
    corners, _ = stitch([tiles[0], tiles[3]], pixel)
    assert np.isnan(corners[200, 50]) and corners[50, 50] == pytest.approx(whole[50, 50])  # nothing covers it
