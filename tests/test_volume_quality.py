"""Harder placements, the uncertainty on a pose, and the tools that check or export a registration."""

import json
from argparse import Namespace

import numpy as np
import pytest

from gloptem.volume import agree, export
from gloptem.volume.confidence import features, predict
from gloptem.volume.phantom import CASES, PITCH, acquire, failure, generate, sample, specimen
from gloptem.volume.pipeline import review
from gloptem.volume.registration import Grid, align, points
from gloptem.volume.uncertainty import summary

mrcfile = pytest.importorskip("mrcfile")


def error(fitted, truth, child):
    delta = (fitted - truth)[:3]
    return float(np.sqrt(np.mean(np.sum((delta[:, :3] @ points(child) + delta[:, 3, None]) ** 2, axis=0))))


@pytest.mark.parametrize("label", CASES)
def test_the_failures_the_plan_expects_are_now_placed_and_trusted(label):
    scene = specimen(np.random.default_rng(510))
    array, data, truth = failure(label, scene, np.random.default_rng(3510 + len(label)))
    parent, child = Grid(array, PITCH, np.ones(3)), Grid(data, PITCH / 2, np.ones(3))
    methods, peak, rival = align(parent, child)
    assert error(methods["rigid"], truth, child) < 1
    assert predict(features(parent, child, methods["rigid"])) > 0.8


def test_the_uncertainty_follows_the_real_error_and_is_larger_for_an_unrelated_field():
    rng = np.random.default_rng(821)
    scene = specimen(rng)
    parent = Grid(acquire(scene, rng, 0.4, 65), PITCH, np.ones(3))
    ratios, edges = [], []
    for noise in (0.3, 0.6, 1.0, 1.6) * 2:
        data, truth = sample(scene, rng, 6, noise, 60)
        child = Grid(data, PITCH / 2, np.ones(3))
        fitted = align(parent, child)[0]["rigid"]
        corners = (
            np.array([[i, j, k] for i in (0, 1) for j in (0, 1) for k in (0, 1)]) * (np.array(data.shape) - 1)
        ).T
        delta = (fitted - truth)[:3]
        worst = (
            np.linalg.norm((delta[:, :3] @ corners + delta[:, 3, None]) * PITCH[:, None], axis=0).max() / 10
        )
        edge = summary(parent, child, fitted)["edge_nm"]
        ratios.append(worst <= edge)
        edges.append(edge)
    assert np.mean(ratios) >= 0.75  # calibrated to cover about 90%
    stranger, _ = sample(scene, rng, 6, 0.6, 60, unrelated=True)
    other = Grid(stranger, PITCH / 2, np.ones(3))
    assert summary(parent, other, align(parent, other)[0]["rigid"])["edge_nm"] > 2 * np.median(edges)


def test_a_review_gives_reasons_and_overlap_checks(tmp_path):
    generate(tmp_path, count=4)
    fields = sorted(tmp_path.glob("field-0*.mrc")) + [tmp_path / "field-control.mrc"]
    result = review(tmp_path / "medium.mrc", fields, "t", "cpu")
    good, control = result["fields"][:-1], result["fields"][-1]
    assert all(f["passed"] and not f["reasons"] for f in good)
    assert not control["passed"] and any("weak agreement" in why for why in control["reasons"])
    assert all(len(f["sigma_nm"]) == 3 and f["edge_nm"] > 0 for f in result["fields"])
    among_good = [o for f in good for o in f["overlaps"] if o["name"] != control["name"]]
    assert among_good and all(o["correlation"] > 0.3 for o in among_good)
    assert all(o["correlation"] < 0.3 for o in control["overlaps"])


def test_two_registrations_of_the_same_fields_agree_and_a_shifted_one_does_not(tmp_path):
    generate(tmp_path / "data", count=3)
    fields = sorted((tmp_path / "data").glob("field-0*.mrc"))
    for name, limit in (("a", 256), ("b", 96)):
        out = tmp_path / name
        out.mkdir()
        review(tmp_path / "data" / "medium.mrc", fields, "t", "cpu", limit, out)
    result = agree.compare(tmp_path / "a" / "transforms.json", tmp_path / "b" / "transforms.json")
    assert result["paired_by"] == "name" and result["worst_rms_nm"] < 1.5
    moved = json.loads((tmp_path / "b" / "transforms.json").read_text())
    for row in moved["fields"]:
        row["methods"]["rigid"][2][3] += 5  # five reference voxels in x, 0.4 nm each
    (tmp_path / "moved.json").write_text(json.dumps(moved))
    shifted = agree.compare(tmp_path / "a" / "transforms.json", tmp_path / "moved.json")
    assert shifted["median_rms_nm"] == pytest.approx(2.0, abs=0.3)


def test_export_writes_the_field_and_the_reference_on_one_grid(tmp_path):
    generate(tmp_path / "data", count=2)
    fields = sorted((tmp_path / "data").glob("field-0*.mrc"))
    (tmp_path / "run").mkdir()
    review(tmp_path / "data" / "medium.mrc", fields, "t", "cpu", 256, tmp_path / "run")
    export.run(Namespace(report=tmp_path / "run" / "transforms.json", out=tmp_path / "aligned"))
    with (
        mrcfile.open(str(tmp_path / "aligned" / "field-01_in_reference.mrc")) as a,
        mrcfile.open(str(tmp_path / "aligned" / "field-01_reference_crop.mrc")) as b,
    ):
        assert a.data.shape == b.data.shape
        np.testing.assert_allclose([a.voxel_size.x, a.voxel_size.z], [4, 6])
        assert float(a.header.origin.x) == float(b.header.origin.x) > 0
        covered = a.data != 0
        assert covered.mean() > 0.3
        x, y = a.data[covered], b.data[covered]
        assert np.corrcoef(x, y)[0, 1] > 0.5
