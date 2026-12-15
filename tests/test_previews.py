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
    previews.save(tmp_path, "img-1", images)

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
            for missing in ("missing/preview", "img-1/preview?detector=no", "..%2F..%2Fx/preview"):
                assert (await ask(f"acquisitions/{missing}"))[0] == 404

    asyncio.run(run())
