import numpy as np
import pytest

from gloptem.capture.tomogram import project

mrcfile = pytest.importorskip("mrcfile")


def write_mrc(path, data, size):
    with mrcfile.new(str(path)) as f:
        f.set_data(data.astype(np.float32))
        f.voxel_size = size
    return path


def test_projection(tmp_path):
    data = np.arange(7 * 4 * 5).reshape(7, 4, 5)
    source = write_mrc(tmp_path / "input.mrc", data, 2.5)
    p = project(source, 4)
    assert (p.start, p.stop, p.angstrom) == (1, 5, 2.5)
    np.testing.assert_allclose(p.pixels, data[1:5].mean(0))
    np.testing.assert_allclose(project(source).pixels, data.mean(0))
    with pytest.raises(ValueError, match="positive"):
        project(source, 0)


def test_image_and_missing_calibration(tmp_path):
    data = np.ones((5, 6))
    assert project(write_mrc(tmp_path / "im.mrc", data, 1)).pixels.shape == data.shape
    with pytest.raises(ValueError, match="voxel"):
        project(write_mrc(tmp_path / "bad.mrc", data, 0))


def test_multiscale_registration(tmp_path):
    from gloptem.tomography import register

    scene = np.random.default_rng(16).standard_normal((384, 384))
    parent = project(write_mrc(tmp_path / "medium.mrc", scene.reshape(192, 2, 192, 2).mean((1, 3)), 4))
    child = project(write_mrc(tmp_path / "high.mrc", scene[28:188, 100:260], 2))
    result = register(parent, child)
    assert result["accepted"]
    np.testing.assert_allclose(np.array(result["scipy_yx"]) @ [79.5, 79.5, 1], [53.5, 89.5, 1], atol=0.2)
    flat = project(write_mrc(tmp_path / "blank.mrc", np.ones((128, 128)), 2))
    assert not register(parent, flat)["accepted"]


def test_recommendations_respect_coverage():
    from gloptem.tomography import suggest

    pytest.importorskip("PIL")
    image = np.random.default_rng(3).normal(size=(128, 128))
    matches = [dict(accepted=True, shape=[128, 64], child_to_parent_xy=[[1, 0, 0], [0, 1, 0]])]
    tips = suggest(image, matches)
    assert len(tips) == 3
    for i, t in enumerate(tips):
        assert t["x"] >= 64
        for other in tips[:i]:
            assert other["edge_strength"] >= t["edge_strength"]
            assert max(abs(t[k] - other[k]) for k in ("x", "y")) >= t["side"]
    assert not suggest(np.zeros_like(image), [])
    matches[0]["shape"] = [128, 128]
    assert not suggest(image, matches)
