import json

import numpy as np
import pytest

from gloptem.volume.confidence import features, predict
from gloptem.volume.phantom import PITCH, acquire, generate, sample, specimen
from gloptem.volume.registration import Grid, align, coarse, load, points

mrcfile = pytest.importorskip("mrcfile")


def test_3d_search_rejects_wraparound():
    rng = np.random.default_rng(5)
    data = rng.standard_normal((24, 32, 32)).astype("f")
    loc, _, score, rival = coarse(data, 2 * data[16:, 3:15, 8:20] + 10)
    np.testing.assert_array_equal(loc, [16, 3, 8])
    assert score > 0.999 and rival < 0.5


def test_rigid_anisotropic_and_negative():
    rng = np.random.default_rng(615)
    scene = specimen(rng)
    p = Grid(acquire(scene, rng, 0.3, 65), PITCH, np.ones(3))
    for unrelated in (False, True):
        volume, truth = sample(scene, rng, unrelated=unrelated)
        c = Grid(volume, PITCH / 2, np.ones(3))
        methods, _, _ = align(p, c)
        m = methods["rigid"]
        score = predict(features(p, c, m))
        if unrelated:
            assert score < 0.8
        else:
            assert score > 0.8
            delta = (m - truth)[:3]
            assert np.linalg.norm(delta[:, :3] @ points(c) + delta[:, 3, None], axis=0).mean() < 0.3


def test_binned_voxel_centres_and_sizes(tmp_path):
    generate(tmp_path, count=1)
    path = tmp_path / "medium.mrc"
    grid = load(path, 72)
    raw = mrcfile.read(str(path))
    assert grid.data.shape == (64, 64, 72)
    np.testing.assert_allclose(grid.pitch, [6, 8, 8])
    assert grid.data[4, 2, 1] == pytest.approx(raw[4, 4:6, 2:4].mean(), abs=1e-6)
    np.testing.assert_allclose(grid.original @ [4, 2, 1, 1], [4, 4.5, 2.5, 1])
    truth = json.loads((tmp_path / "truth.json").read_text())
    assert truth["field-control.mrc"]["matrix"] is None


def test_bad_header_and_flat_volume(tmp_path):
    path = tmp_path / "flat.mrc"
    with mrcfile.new(str(path)) as f:
        f.set_data(np.zeros((10, 10, 10), dtype="f"))
        f.voxel_size = 2
    with pytest.raises(ValueError, match="constant"):
        load(path)
    with mrcfile.open(str(path), mode="r+") as f:
        f.header.mapc = 2
    with pytest.raises(ValueError, match="XYZ"):
        load(path)


def test_open_distinguishes_volumes_stacks_and_velox(tmp_path):
    from gloptem.capture import past
    from gloptem.capture.readers import ReadError, read

    for name in ("volume", "stack", "velox"):
        with mrcfile.new(str(tmp_path / f"{name}.mrc")) as m:
            m.set_data(np.ones((5, 8, 12), dtype="f"))
            m.voxel_size = 2
            if name == "stack":
                m.set_image_stack()
    (tmp_path / "velox.xml").write_text("<xml/>")
    result = past.inspect(tmp_path)
    assert result.files == 2
    assert [v.path for v in result.volumes] == [str(tmp_path / "volume.mrc")]
    with pytest.raises(ReadError, match="3D volume"):
        read(tmp_path / "volume.mrc")


def test_raw_volume_launcher(tmp_path):
    import asyncio
    from urllib.parse import urlencode

    from tests.test_setup import launcher

    folder = tmp_path / "raw"
    generate(folder, count=1)

    async def check():
        async with launcher(tmp_path / "sessions") as (_, api):
            found = await api("setup/inspect?" + urlencode(dict(path=folder)), {})
            assert found["files"] == 0 and len(found["volumes"]) == 3
            ref = found["volumes"][0]["path"]
            assert ref == str(folder / "medium.mrc")
            single = await api("setup/volume?" + urlencode(dict(path=ref, reference=ref)), {})
            assert single["reference"]["shape"] == [64, 128, 144] and not single["fields"]
            group = await api("setup/volume?" + urlencode(dict(path=folder, reference=ref)), {})
            assert len(group["fields"]) == 2
            assert (await api("setup"))["sessions"] == []

    asyncio.run(check())
