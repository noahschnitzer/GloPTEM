import numpy as np
import pytest

from gloptem.matching.evaluate import cut_pair, lamella, lattice_only, layers_only
from gloptem.matching.match import match, to_record


def run(pair):
    return match(pair.parent, pair.child, pair.predicted, pair.covariance)


@pytest.fixture(scope="module")
def specimen():
    return lamella(np.random.default_rng(7), 1536)


def test_whole_pixel_crop_is_found_exactly(specimen):
    """The answer here comes from slicing an array, so it does not rely on the pair generator."""
    parent = specimen[:1200, :1200].reshape(300, 4, 300, 4).mean(axis=(1, 3))
    child = specimen[400:720, 480:880]  # rows 400 on, columns 480 on: not square, to catch swapped axes
    truth = np.array([[0.25, 0, 120], [0, 0.25, 100]])
    attempt = match(parent, child, truth + [[0, 0, 4], [0, 0, -3]], np.eye(2) * 9)
    assert attempt is not None and attempt.reason == ""
    corners = np.array([[0, 400, 0, 400], [0, 0, 320, 320], [1, 1, 1, 1]])
    np.testing.assert_allclose(attempt.child_to_parent @ corners, truth @ corners, atol=0.2)


def test_rotated_noisy_images_land_within_the_target(specimen):
    rng = np.random.default_rng(11)
    accepted = 0
    for _ in range(6):
        pair = cut_pair(specimen, rng, "lamella")
        attempt = run(pair)
        if attempt is None or attempt.reason:
            continue
        accepted += 1
        middle = [pair.child.shape[1] / 2, pair.child.shape[0] / 2, 1]
        assert np.hypot(*((attempt.child_to_parent - pair.truth) @ middle)) < 2
    assert accepted >= 4


@pytest.mark.parametrize("make", [lattice_only, layers_only])
def test_repeating_specimens_are_refused(make):
    rng = np.random.default_rng(5)
    for _ in range(3):
        assert to_record(run(cut_pair(make(rng, 1536), rng, "")), "a", "b") is None


def test_an_image_from_elsewhere_is_refused(specimen):
    rng = np.random.default_rng(3)
    for _ in range(3):
        assert to_record(run(cut_pair(specimen, rng, "", absent=True)), "a", "b") is None


@pytest.mark.parametrize("blank", ["parent", "child"])
def test_blank_images_are_refused(specimen, blank):
    images = {"parent": specimen[::4, ::4], "child": specimen[400:720, 480:800]}
    images[blank] = np.zeros_like(images[blank])
    predicted = [[0.25, 0, 120], [0, 0.25, 100]]
    assert to_record(match(**images, predicted=predicted, covariance=np.eye(2) * 9), "a", "b") is None


def test_a_child_too_small_to_compare_is_refused(specimen):
    assert match(specimen, specimen[:200, :200], [[0.05, 0, 500], [0, 0.05, 500]], np.eye(2)) is None


def test_unreadable_pixels_are_an_error(specimen):
    bad = specimen[:400, :400].copy()
    bad[0, 0] = np.nan
    with pytest.raises(ValueError, match="NaN"):
        match(specimen, bad, [[0.25, 0, 100], [0, 0.25, 100]], np.eye(2))


def test_an_accepted_match_becomes_a_record(specimen):
    parent = specimen[:1200, :1200].reshape(300, 4, 300, 4).mean(axis=(1, 3))
    predicted = [[0.25, 0, 121], [0, 0.25, 99]]
    record = to_record(match(parent, specimen[400:720, 480:880], predicted, np.eye(2) * 4), "wide", "close")
    assert record is not None
    assert (record.parent_id, record.child_id, record.method) == ("wide", "close", "correlation")


def test_a_large_child_is_searched_small_then_adjusted_at_full_size(specimen):
    parent = specimen.reshape(768, 2, 768, 2).mean(axis=(1, 3))
    child = specimen[300:1000, 200:900]
    truth = np.array([[0.5, 0, 100], [0, 0.5, 150]])
    attempt = match(parent, child, truth + [[0, 0, 9], [0, 0, -7]], np.eye(2) * 36)
    assert attempt is not None and attempt.reason == ""
    np.testing.assert_allclose(attempt.child_to_parent @ [350, 350, 1], truth @ [350, 350, 1], atol=0.2)
