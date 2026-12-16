"""One image opened on its own: its Fourier transform, its full resolution, and comments on it."""

import asyncio
import json
import urllib.error
import urllib.request
from datetime import UTC, datetime
from functools import partial

import h5py
import numpy as np
import pytest
from tests.test_readers import velox_image
from tests.test_server import running

from gloptem.capture.readers import read
from gloptem.core import previews
from gloptem.core.spectrum import spectrum
from gloptem.pipeline import raw_image

PIXEL = 20e-12


def lattice(shape, spacing, angle):
    y, x = np.indices(shape) * PIXEL
    return 1000 + 500 * np.cos(2 * np.pi * (x * np.cos(angle) + y * np.sin(angle)) / spacing)


def unpack(png, path, levels):
    path.with_suffix(".levels").write_bytes(png)
    return previews.load(path) * (levels["maximum"] - levels["minimum"]) + levels["minimum"]


@pytest.mark.parametrize("shape", [(512, 512), (300, 512), (511, 256), (2500, 2600)])
def test_a_spot_is_where_the_spacing_says(tmp_path, shape):
    angle = np.radians(12)
    png, levels = spectrum(lattice(shape, 0.39e-9, angle), (PIXEL, PIXEL))
    shown = unpack(png, tmp_path / "a.png", levels)
    left, top, right, bottom = levels["bounds"]
    assert right - left == pytest.approx(1 / PIXEL)
    half = shown[:, shown.shape[1] // 2 + 2 :]  # the other half mirrors it
    rows, columns = np.nonzero(shown == half.max())
    x = left + (columns + 0.5) / shown.shape[1] * (right - left)
    y = top + (rows + 0.5) / shown.shape[0] * (bottom - top)
    ahead = x > 2 * (right - left) / shown.shape[1]
    found = np.array([x[ahead].mean(), y[ahead].mean()])
    expected = np.array([np.cos(angle), np.sin(angle)]) / 0.39e-9
    assert np.abs(found - expected).max() < 1.5 / PIXEL / min(min(shape), 2048)


def test_a_stopped_scan_leaves_no_line_through_the_spots(tmp_path):
    image = np.random.default_rng(1).normal(1000, 50, (256, 256))
    image[100:] = 0
    png, levels = spectrum(image, None)
    shown = unpack(png, tmp_path / "a.png", levels)
    assert shown.shape == (100, 256)
    assert shown[:, 128].mean() < shown.mean() + shown.std()
    blank, _ = spectrum(np.zeros((8, 8)), None)
    assert blank.startswith(b"\x89PNG")


def test_a_preview_can_be_read_back(tmp_path):
    image = np.random.default_rng(2).uniform(0, 900, (40, 60))
    image[30:] = 0
    previews.save(tmp_path, "a", {"DF 4": image})
    path = previews.detectors(tmp_path, "a")["DF_4"]
    fine = previews.load(path)
    assert np.abs(fine[:29] * image.max() - image[:29]).max() < 0.1 and not fine[31:].any()
    path.with_suffix(".levels").unlink()  # as saved by older versions
    assert np.corrcoef(previews.load(path)[:29].ravel(), image[:29].ravel())[0, 1] > 0.99


def test_the_viewer_uses_the_raw_file_wherever_it_is_and_says_if_it_cannot(tmp_path):
    data = lattice((1500, 1500), 0.39e-9, 0.2)
    (tmp_path / "before").mkdir()
    file = tmp_path / "before" / "a.emd"
    with h5py.File(file, "w") as f:
        velox_image(f, "k", data[:, :, None].astype(np.uint16))
    (recording,) = read(file)
    a = recording.acquisition
    session, moved = tmp_path / "session", tmp_path / "moved"
    previews.save(session, a.id, {n: np.asarray(load()) for n, load in recording.images.items()})
    moved.mkdir()
    file.rename(moved / "a.emd")
    assert raw_image(a, session, [], "HAADF") is None
    found = raw_image(a, session, [moved], "HAADF")
    assert found is not None and found.shape == (1500, 1500)
    assert raw_image(a, session, [moved], "BF") is None

    async def ask(watched):
        async def source(hub):
            hub.publish(a)

        async with running(session, source, session=session, watched=watched, raw=raw_image) as address:

            def get(path):
                try:
                    with urllib.request.urlopen(
                        f"http://{address}/api/acquisitions/{path}", timeout=10
                    ) as response:
                        return response.status, json.loads(response.headers["X-Levels"])
                except urllib.error.HTTPError as e:
                    return e.code, {}

            return [
                await asyncio.to_thread(get, f"{path}detector=HAADF")
                for path in (f"{a.id}/fft?", f"{a.id}/image?", "other/fft?")
            ]

    here, away = asyncio.run(ask([moved])), asyncio.run(ask([]))
    assert [status for status, _ in here] == [200, 200, 404]
    assert [status for status, _ in away] == [200, 404, 404]
    assert (here[0][1]["source"], away[0][1]["source"]) == ("raw", "preview")
    widths = [(b := levels["bounds"])[2] - b[0] for levels in (here[0][1], away[0][1])]
    assert widths == [pytest.approx(1 / 5e-9), pytest.approx(1 / 5e-9 * 1024 / 1500)]


def test_a_comment_is_saved_as_a_note_and_told_in_the_log(tmp_path):
    from tests.test_activity import image

    async def run():
        hubs = []

        async def source(hub):
            hub.publish(image("a"))
            hubs.append(hub)

        async with running(tmp_path, source) as address:
            while not hubs:
                await asyncio.sleep(0.01)

            def post(body, origin="http://127.0.0.1"):
                request = urllib.request.Request(
                    f"http://{address}/api/notes",
                    json.dumps({"author": "F", **body}).encode(),
                    {"Content-Type": "application/json", "Origin": origin},
                )
                try:
                    with urllib.request.urlopen(request, timeout=5) as response:
                        return response.status
                except urllib.error.HTTPError as e:
                    return e.code

            send = partial(asyncio.to_thread, post)
            assert await send({"text": "x"}, "https://other.example") == 403
            assert await send({"text": "  ", "acquisition_id": "a"}) == 422
            assert await send({"text": "x", "acquisition_id": "gone"}) == 404
            assert await send({"text": " Good area\n", "acquisition_id": "a"}) == 200
            (note,) = [r for r in hubs[0].records() if r.type == "note"]
            assert (note.text, note.author, note.acquisition_id) == ("Good area", "F", "a")
            assert abs((datetime.now(UTC) - note.time).total_seconds()) < 60
            with await asyncio.to_thread(urllib.request.urlopen, f"http://{address}/api/log") as response:
                entry = json.load(response)["entries"][-1]
            assert (entry["text"], entry["detail"], entry["about"]) == (
                "Good area",
                "comment by F on A",
                ["a"],
            )

    asyncio.run(run())
