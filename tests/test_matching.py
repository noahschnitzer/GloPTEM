import numpy as np
import pytest

from gloptem.matching.choose import search_area
from gloptem.matching.evaluate import cut_pair, lamella, lattice_only, layers_only
from gloptem.matching.match import find, match, to_record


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


def test_the_unscanned_part_of_a_stopped_scan_is_ignored(specimen):
    parent = specimen[:1200, :1200].reshape(300, 4, 300, 4).mean(axis=(1, 3))
    parent[200:] = 0  # the child reaches row 180
    predicted = [[0.25, 0, 124], [0, 0.25, 97]]
    attempt = match(parent, specimen[400:720, 480:880], predicted, np.eye(2) * 9)
    assert attempt is not None and attempt.reason == ""
    np.testing.assert_allclose(attempt.child_to_parent @ [200, 160, 1], [170, 140], atol=0.2)


def test_a_scale_far_from_the_prediction_is_refused(specimen):
    parent = specimen[:1200, :1200].reshape(300, 4, 300, 4).mean(axis=(1, 3))
    middle = np.array([170, 140])
    linear = np.eye(2) * 0.25 * 0.92
    predicted = np.column_stack([linear, middle - linear @ [200, 160]])
    attempt = match(parent, specimen[400:720, 480:880], predicted, np.eye(2) * 4, scale_sigma=0.01)
    assert to_record(attempt, "a", "b") is None


def test_a_bright_edge_does_not_outweigh_small_landmarks():
    """A thick lamella edge fixes one direction only, so faint particles must fix the other."""
    rng = np.random.default_rng(2)
    y, x = np.mgrid[0:1600, 0:1600]
    scene = 60 * np.exp((x - 1600) / 120.0)
    for cx, cy in rng.uniform(100, 1500, (60, 2)):
        scene += 3 * np.exp(-((x - cx) ** 2 + (y - cy) ** 2) / (2 * 14.0**2))
    parent = scene.reshape(400, 4, 400, 4).mean(axis=(1, 3)) + rng.normal(size=(400, 400)) * 0.7
    child = scene[500:1140, 940:1580] + rng.normal(size=(640, 640)) * 2
    truth = np.array([315, 205])  # where the child's centre belongs
    attempt = match(parent, child, [[0.25, 0, 235 + 9], [0, 0.25, 125 - 14]], np.eye(2) * 100)
    assert attempt is not None and attempt.reason == ""
    np.testing.assert_allclose(attempt.child_to_parent @ [320, 320, 1], truth, atol=1)


def test_reversed_contrast_is_found_only_when_allowed(specimen):
    parent = specimen[:1200, :1200].reshape(300, 4, 300, 4).mean(axis=(1, 3))
    child = -specimen[400:720, 480:880]
    predicted = [[0.25, 0, 124], [0, 0.25, 97]]
    assert to_record(match(parent, child, predicted, np.eye(2) * 9), "a", "b") is None
    for contrast in ("reversed", "either"):
        attempt = match(parent, child, predicted, np.eye(2) * 9, contrast=contrast)
        assert attempt is not None and attempt.reason == "" and attempt.reversed
        np.testing.assert_allclose(attempt.child_to_parent @ [200, 160, 1], [170, 140], atol=0.2)
    ordinary = match(parent, -child, predicted, np.eye(2) * 9, contrast="either")
    assert ordinary is not None and ordinary.reason == "" and not ordinary.reversed


@pytest.mark.parametrize("make", [lattice_only, layers_only])
def test_trying_both_contrasts_does_not_make_repeats_look_certain(make):
    rng = np.random.default_rng(6)
    for _ in range(2):
        p = cut_pair(make(rng, 1536), rng, "")
        attempt = match(p.parent, p.child, p.predicted, p.covariance, contrast="either")
        assert to_record(attempt, "a", "b") is None


def selected(specimen):
    """A close-up of rows 400 to 720 and columns 480 to 880, and the region of the parent it came from."""
    parent = specimen[:1200, :1200].reshape(300, 4, 300, 4).mean(axis=(1, 3))
    return parent, specimen[400:720, 480:880], (0.4, 1 / 3, 1 / 3, 320 / 1200)


def test_a_selected_region_is_used(specimen):
    parent, child, region = selected(specimen)
    attempt = find(parent, child, region)
    assert attempt is not None and attempt.reason == "" and attempt.near_region
    np.testing.assert_allclose(attempt.child_to_parent @ [200, 160, 1], [170, 140], atol=0.2)


@pytest.mark.parametrize("region", [None, (0.05, 0.05, 1 / 3, 320 / 1200)])
def test_without_a_useful_region_the_whole_image_is_searched(specimen, region):
    """No region was selected, or the specimen slipped a long way from it."""
    parent, child, _ = selected(specimen)
    attempt = find(parent, child, region, scale=0.25)
    assert attempt is not None and attempt.reason == "" and not attempt.near_region
    np.testing.assert_allclose(attempt.child_to_parent @ [200, 160, 1], [170, 140], atol=0.2)


def test_a_bad_region_or_a_missing_scale_is_an_error(specimen):
    parent, child, _ = selected(specimen)
    with pytest.raises(ValueError, match="scale"):
        find(parent, child)
    for region in [(0.9, 0.1, 0.3, 0.3), (0.1, 0.1, 0.0, 0.3), (-0.1, 0.1, 0.3, 0.3), (100, 80, 100, 80)]:
        with pytest.raises(ValueError, match="fractions"):
            find(parent, child, region)


def test_a_region_does_not_make_a_lattice_certain():
    rng = np.random.default_rng(8)
    source = lattice_only(rng, 1536)
    parent = (
        source[:1200, :1200].reshape(300, 4, 300, 4).mean(axis=(1, 3)) + rng.normal(size=(300, 300)) * 0.02
    )
    child = source[400:720, 480:880] + rng.normal(size=(320, 400)) * 0.1
    assert to_record(find(parent, child, (0.4, 1 / 3, 1 / 3, 320 / 1200)), "a", "b") is None


@pytest.mark.parametrize("turn, searches", [(0.0, 1), (1.5, 2)])
def test_other_rotations_are_searched_only_if_the_predicted_one_is_not_enough(specimen, turn, searches):
    """The rotation in the metadata is nearly always right, and trying the others takes most of the time."""
    parent, child = specimen, specimen[300:620, 400:720]
    angle = np.radians(turn)
    linear = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])
    predicted = np.column_stack([linear, np.array([560, 460]) - linear @ [160, 160]])
    tried = []

    def progress(phase, done, total, score):
        if phase.endswith("Rotation and scale") and "Full size" not in phase and done == 0:
            tried.append(total)

    a = match(parent, child, predicted, np.eye(2) * 25, np.radians(1), 0.03, progress=progress)
    assert not a.reason and np.hypot(*(a.child_to_parent @ [160, 160, 1] - [560, 460])) < 0.5
    assert tried[0] == 1 and len(tried) == searches


def test_only_plausible_pairs_are_compared():
    def area(centre, sigma, scale=0.25, overview=False):
        predicted = np.array([[scale, 0, centre[0] - 64], [0, scale, centre[1] - 64]])
        return search_area((1024, 1024), (512, 512), predicted, np.eye(2) * sigma**2, overview)

    predicted, covariance = area((300, 400), 20)
    assert covariance[0, 0] == 400 and predicted[0, 2] == 236  # passed on as it was
    predicted, covariance = area((300, 400), 300)
    np.testing.assert_allclose(predicted @ [256, 256, 1], [512, 512])  # search everywhere
    assert 3 * np.sqrt(covariance[0, 0]) == 512
    assert "outside" in area((3000, 400), 20)  # nowhere near
    assert "too uncertain" in area((300, 400), 5000)  # could be anywhere on the specimen
    assert "too small" in area((300, 400), 20, scale=0.02)  # too small to recognise
    for centre, sigma in (((3000, 400), 20), ((300, 400), 5000)):  # the overview is searched all the same
        predicted, covariance = area(centre, sigma, overview=True)
        np.testing.assert_allclose(predicted @ [256, 256, 1], [512, 512])
        assert 3 * np.sqrt(covariance[0, 0]) == 512
    assert area((300, 400), 20, overview=True)[0][0, 2] == 236  # a useful position is still used
    assert isinstance(area((300, 400), 20, scale=0.02, overview=True), str)  # still too small


def test_neighbours_are_joined_exactly_from_the_strip_they_share(specimen):
    """Two cells of a grid, cut from one array, so the answer is known to the pixel."""
    from gloptem.matching.overlap import match_overlap

    first, second = specimen[:512, :512], specimen[40:552, 430:942]  # 82 columns shared: 16%
    truth = np.array([[1.0, 0, 430], [0, 1, 40]])
    found = match_overlap(first, second, truth + [[0, 0, 6], [0, 0, -5]], np.eye(2) * 16)
    assert found is not None and found.reason == ""
    corners = np.array([[0, 512, 0, 512], [0, 0, 512, 512], [1, 1, 1, 1]])
    np.testing.assert_allclose(found.child_to_parent @ corners, truth @ corners, atol=0.2)
    match_record = to_record(found, "first", "second")
    assert match_record is not None and match_record.child_to_parent[0][2] == pytest.approx(430, abs=0.2)

    below = specimen[430:942, 20:532]  # the neighbour underneath
    found = match_overlap(first, below, [[1.0, 0, 26], [0, 1, 426]], np.eye(2) * 16)
    assert found is not None and found.reason == ""
    assert found.child_to_parent[:, 2] == pytest.approx([20, 430], abs=0.2)


def test_neighbours_that_share_too_little_or_nothing_useful_are_refused(specimen):
    from gloptem.matching.overlap import match_overlap

    first = specimen[:512, :512]
    assert match_overlap(first, specimen[:512, 500:1012], [[1.0, 0, 500], [0, 1, 0]], np.eye(2) * 4) is None
    blank = np.random.default_rng(1).normal(size=(512, 512))
    found = match_overlap(first, blank, [[1.0, 0, 430], [0, 1, 40]], np.eye(2) * 16)
    assert to_record(found, "first", "second") is None
    lattice = lattice_only(np.random.default_rng(2), 1024)
    found = match_overlap(
        lattice[:512, :512], lattice[40:552, 430:942], [[1.0, 0, 433], [0, 1, 38]], np.eye(2) * 400
    )
    assert to_record(found, "first", "second") is None
