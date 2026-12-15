import numpy as np
import pytest

from gloptem.core.models import Acquisition, Placement, Solution, Surface
from gloptem.matching.linking import CLOSE_PX, LINK_PX, linking_image


def scene(*images):
    """Each image: name, field in metres, columns, support, position error in metres, centre."""
    acquisitions, placements = [], []
    for name, field, columns, support, sigma, centre in images:
        p = field / columns
        acquisitions.append(
            Acquisition.model_validate(
                {
                    "id": name,
                    "name": name,
                    "modality": "stem_image",
                    "scan_system": "Velox",
                    "route": "simulated",
                    "time_start": "2027-01-20T10:00:00Z",
                    "shape": (columns, columns),
                    "pixel_size": (p, p),
                    "stage": {},
                    "optics": {},
                    "state_match": "embedded",
                }
            )
        )
        x, y = centre
        affine = ((p, 0.0, x - field / 2), (0.0, -p, y + field / 2))
        placements.append(
            Placement(
                acquisition_id=name,
                position=centre,
                pixel_to_specimen=affine,
                stage_position=None,
                stage_pixel_to_specimen=None,
                support=support,
                absolute=((sigma**2, 0.0), (0.0, sigma**2)),
            )
        )
    solution = Solution(
        version=1, reference_id=images[0][0], surface=Surface(), match_ids=(), placements=tuple(placements)
    )
    return acquisitions, solution


OVERVIEW = ("overview", 10e-6, 2048, "reference", 0.0, (0.0, 0.0))


def close_up(field=100e-9, support="predicted", sigma=300e-9, centre=(1e-6, 1e-6)):
    return ("close", field, 2048, support, sigma, centre)


def check_every_step_can_be_found(link, close, wide_pixel):
    pixel = wide_pixel
    for field in link.fields:
        assert field / pixel >= LINK_PX * 0.999
        pixel = field / link.pixels
    assert close / pixel >= CLOSE_PX * 0.999


@pytest.mark.parametrize("support", ["matched", "manual", "reference"])
def test_a_located_image_needs_nothing(support):
    assert linking_image("close", *scene(OVERVIEW, close_up(support=support))) is None


def test_a_prediction_good_enough_for_its_field_needs_nothing():
    assert linking_image("close", *scene(OVERVIEW, close_up(sigma=10e-9))) is None


def test_one_image_bridges_a_moderate_gap():
    link = linking_image("close", *scene(OVERVIEW, close_up()))
    assert link is not None and link.anchor_id == "overview" and len(link.fields) == 1
    assert 100e-9 < link.fields[0] < 10e-6
    check_every_step_can_be_found(link, 100e-9, 10e-6 / 2048)


def test_a_large_gap_gets_several_images_widest_first():
    wide = ("overview", 100e-6, 1024, "reference", 0.0, (0.0, 0.0))
    link = linking_image("close", *scene(wide, close_up(field=20e-9)))
    assert link is not None and len(link.fields) > 1
    assert list(link.fields) == sorted(link.fields, reverse=True)
    check_every_step_can_be_found(link, 20e-9, 100e-6 / 1024)


def test_it_links_to_the_sharpest_placed_image_around_it():
    middle = ("middle", 4e-6, 2048, "matched", 5e-9, (1e-6, 1e-6))
    link = linking_image("close", *scene(OVERVIEW, middle, close_up()))
    assert link is not None and link.anchor_id == "middle"
    elsewhere = ("middle", 4e-6, 2048, "matched", 5e-9, (-3e-6, -3e-6))
    assert linking_image("close", *scene(OVERVIEW, elsewhere, close_up())).anchor_id == "overview"
    unplaced = ("middle", 4e-6, 2048, "predicted", 5e-9, (1e-6, 1e-6))
    assert linking_image("close", *scene(OVERVIEW, unplaced, close_up())).anchor_id == "overview"


def test_a_lost_image_starts_from_the_widest_view():
    link = linking_image("close", *scene(OVERVIEW, close_up(sigma=5e-6)))
    assert link is not None and link.fields[0] == pytest.approx(10e-6)
    assert "outside" in link.reason
    check_every_step_can_be_found(link, 100e-9, 10e-6 / 2048)


def test_no_room_between_the_images_repeats_the_wider_view():
    link = linking_image("close", *scene(OVERVIEW, close_up(field=6e-6, sigma=1.5e-6, centre=(0.0, 0.0))))
    assert link is not None and link.fields == (pytest.approx(10e-6),)


def test_an_image_without_pixels_or_anything_wider_gets_no_suggestion():
    acquisitions, solution = scene(close_up())
    assert linking_image("close", acquisitions, solution) is None
    assert linking_image("missing", acquisitions, solution) is None


def test_tilted_rotated_placements_use_true_lengths():
    acquisitions, solution = scene(OVERVIEW, close_up())
    c, s = np.cos(0.7), np.sin(0.7)
    plain = linking_image("close", acquisitions, solution)
    turned = []
    for p in solution.placements:
        m = np.array([[c, -s], [s, c]]) @ np.array(p.pixel_to_specimen)[:, :2]
        centre = np.array(p.position)
        n = 1024
        affine = np.column_stack([m, centre - m @ [n, n]]).tolist()
        turned.append(p.model_copy(update={"pixel_to_specimen": tuple(map(tuple, affine))}))
    link = linking_image("close", acquisitions, solution.model_copy(update={"placements": tuple(turned)}))
    assert plain is not None and link is not None
    assert link.fields == pytest.approx(plain.fields)
