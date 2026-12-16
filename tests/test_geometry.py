import numpy as np
import pytest
from tests.test_records import records  # noqa: F401  (fixture)

from gloptem.core.models import Acquisition, Calibration, Event, Match, MatchDecision, Solution, StagePosition
from gloptem.geometry.model import place, stage_to_map, view
from gloptem.geometry.solve import match_by_hand, predicted_match, solve
from gloptem.matching.match import match, to_record
from gloptem.simulate.lamella import Shot, Truth, render, simulate, true_match

QUIET = Truth(height=0.0, drift=(0.0, 0.0), backlash=0.0)
OVERVIEW = Shot("overview", 0, 10e-6, (0.0, 0.0), 2048, rotation=12)
HERE = (1.0e-6, 0.5e-6)
TRIP = [
    OVERVIEW,
    Shot("before", 2, 1e-6, HERE),
    Shot("tilted", 6, 1e-6, HERE, alpha=5),
    Shot("slipped", 12, 1e-6, HERE, alpha=5, slip=(8e-7, -5e-7)),
    Shot("close", 14, 1.5e-7, HERE, alpha=5),
]


def placed(solution):
    return {p.acquisition_id: p for p in solution.placements}


def error(sim, placement, stage=False):
    return np.hypot(
        *(
            np.array(placement.stage_position if stage else placement.position)
            - sim.centres[placement.acquisition_id]
        )
    )


def test_undisturbed_images_land_exactly_right():
    """With tilt, rotation and beam shift, against positions projected separately in three dimensions."""
    shots = [
        OVERVIEW,
        Shot("flat", 2, 1e-6, HERE, rotation=-20),
        Shot("tilted", 5, 1e-6, (-1.1e-6, 6e-7), alpha=5, beta=-3, rotation=30, beam_shift=(5e-8, -3e-8)),
    ]
    sim = simulate(shots, np.random.default_rng(0), QUIET)
    for i, p in placed(solve(sim.records)).items():
        np.testing.assert_allclose(p.pixel_to_specimen, sim.transforms[i], atol=1e-15)
        np.testing.assert_allclose(p.stage_position, sim.centres[i], atol=1e-15)


def test_height_shifts_a_tilted_image_as_the_plan_says():
    sim = simulate(
        [OVERVIEW, Shot("tilted", 5, 1e-6, (0.0, 0.0), alpha=5)],
        np.random.default_rng(0),
        Truth(1e-6, (0, 0), 0),
    )
    assert error(sim, placed(solve(sim.records))["tilted"]) == pytest.approx(87e-9, abs=1e-9)


def test_matches_undo_a_slip_and_later_images_benefit():
    rng = np.random.default_rng(3)
    sim = simulate(TRIP, rng)
    matches = [true_match(sim, "overview", i, rng) for i in ("before", "tilted", "slipped")]
    p = placed(solve([*sim.records, *matches]))
    assert error(sim, p["slipped"], stage=True) > 500e-9
    for i in ("before", "tilted", "slipped"):
        assert p[i].support == "matched" and error(sim, p[i]) < 3e-9
    assert p["close"].support == "predicted"  # never matched, but taken where the slipped image was
    assert error(sim, p["close"]) < 20e-9


def test_one_good_match_outweighs_the_stage_however_large_the_slip():
    rng = np.random.default_rng(4)
    sim = simulate([OVERVIEW, Shot("far", 5, 1e-6, HERE, slip=(3e-6, 2e-6))], rng)
    p = placed(solve([*sim.records, true_match(sim, "overview", "far", rng)]))["far"]
    assert error(sim, p) < 3e-9 and not p.conflicting_match_ids


def test_a_wrong_match_is_set_aside_and_reported():
    rng = np.random.default_rng(5)
    sim = simulate(TRIP[:3], rng)
    good = [true_match(sim, "overview", "before", rng), true_match(sim, "before", "tilted", rng)]
    wrong = true_match(sim, "overview", "tilted", rng, wrong=(90.0, -60.0))
    solution = solve([*sim.records, *good, wrong])
    p = placed(solution)["tilted"]
    assert wrong.id not in solution.match_ids and p.conflicting_match_ids == (wrong.id,)
    assert error(sim, p) < 5e-9


def test_a_sudden_jump_with_nothing_moved_is_believed_but_doubted_until_confirmed():
    rng = np.random.default_rng(6)
    still = [OVERVIEW, Shot("wide", 2, 1e-6, HERE), Shot("jumped", 4, 1e-6, HERE, slip=(6e-7, 0.0))]
    sim = simulate([*still, Shot("again", 5, 1e-6, HERE)], rng)
    first = [true_match(sim, "overview", i, rng) for i in ("wide", "jumped")]
    p = placed(solve([*sim.records, *first]))["jumped"]
    assert p.support == "matched" and error(sim, p) < 3e-9 and not p.conflicting_match_ids
    assert len(p.alternatives) == 1 and np.sqrt(p.absolute[0][0]) > 100e-9
    p = placed(solve([*sim.records, *first, true_match(sim, "overview", "again", rng)]))["jumped"]
    assert not p.alternatives and np.sqrt(p.absolute[0][0]) < 5e-9


def test_a_wrong_match_with_nothing_to_contradict_it_still_shows_doubt():
    rng = np.random.default_rng(6)
    sim = simulate([OVERVIEW, Shot("wide", 2, 1e-6, HERE), Shot("close", 3, 1.5e-7, HERE)], rng)
    wide, close = (
        true_match(sim, "overview", "wide", rng),
        true_match(sim, "wide", "close", rng, wrong=(120.0, 0.0)),
    )
    p = placed(solve([*sim.records, wide, close]))["close"]
    assert error(sim, p) > 100e-9
    assert min(np.hypot(*(np.array(a) - sim.centres["close"])) for a in p.alternatives) < 10e-9


def test_a_person_has_the_last_word_on_a_match():
    rng = np.random.default_rng(7)
    sim = simulate(TRIP[:3], rng)
    good, other = true_match(sim, "overview", "before", rng), true_match(sim, "overview", "tilted", rng)

    def decide(accepted):
        return MatchDecision(match_id=other.id, accepted=accepted, author="someone")

    base = [*sim.records, good, other]
    assert other.id not in solve([*base, decide(False)]).match_ids
    assert other.id in solve([*base, decide(False), decide(True)]).match_ids


def test_stated_uncertainty_covers_the_truth():
    inside, count = 0, 0
    for seed in range(40):
        rng = np.random.default_rng(seed)
        sim = simulate(TRIP, rng, Truth(height=rng.normal() * 8e-7, pixel_error=0.02, rotation_error=0.5))
        for i, p in placed(
            solve([*sim.records, *(true_match(sim, "overview", j, rng) for j in ("before", "tilted"))])
        ).items():
            if i in ("before", "tilted"):
                e = np.array(p.position) - sim.centres[i]
                inside += e @ np.linalg.solve(np.array(p.absolute), e) < 5.99
                count += 1
    assert inside / count > 0.9


def test_uncertainty_grows_after_a_move_and_without_calibration():
    sim = simulate(
        [OVERVIEW, Shot("a", 1, 1e-6, HERE), Shot("b", 3, 1e-6, (-1e-6, 0.0))], np.random.default_rng(8)
    )
    sigma = [placed(solve(sim.records))[i].absolute[0][0] for i in ("overview", "a", "b")]
    assert sigma[0] == 0 < sigma[1] < sigma[2]
    uncalibrated = [r for r in sim.records if not isinstance(r, Calibration)]
    assert placed(solve(uncalibrated))["a"].absolute[0][0] > 10 * sigma[1]


def test_an_image_without_a_stage_reading_does_not_cut_off_later_ones():
    rng = np.random.default_rng(9)
    shots = [OVERVIEW, Shot("a", 2, 1e-6, HERE), Shot("lost", 3, 1e-6, HERE), Shot("b", 4, 1e-6, HERE)]
    sim = simulate(shots, rng)
    lost = [
        r.model_copy(update={"stage": StagePosition()})
        if isinstance(r, Acquisition) and r.id == "lost"
        else r
        for r in sim.records
    ]
    p = placed(solve([*lost, true_match(sim, "overview", "a", rng)]))
    assert p["lost"].stage_position is None and np.sqrt(p["lost"].absolute[0][0]) > 10e-6
    assert error(sim, p["b"]) < 20e-9 and np.sqrt(p["b"].absolute[0][0]) < 100e-9


def test_a_scan_drawn_on_a_survey_does_not_drag_later_images_with_it():
    rng = np.random.default_rng(12)
    shots = [OVERVIEW, Shot("scan", 2, 1e-6, (2e-6, 1e-6)), Shot("after", 3, 1e-6, (0.0, 0.0))]
    sim = simulate(shots, rng, QUIET)
    first = next(r for r in sim.records if isinstance(r, Acquisition))
    # The stage stays put for the scan: only the scan coils point elsewhere.
    still = [
        r.model_copy(update={"stage": first.stage, "survey_id": "overview"}) if r.id == "scan" else r
        for r in sim.records
    ]
    alone = placed(solve(still))["scan"]
    assert np.sqrt(alone.absolute[0][0]) > 2e-6  # it could be anywhere in the survey
    p = placed(solve([*still, true_match(sim, "overview", "scan", rng)]))
    assert error(sim, p["scan"]) < 3e-9 and not p["scan"].alternatives
    assert error(sim, p["after"]) < 3e-9


def test_a_prediction_is_ready_for_the_matcher():
    sim = simulate([OVERVIEW, Shot("a", 2, 1e-6, HERE)], np.random.default_rng(10), QUIET)
    told, covariance = predicted_match(solve(sim.records), "overview", "a")
    whole = [np.vstack([sim.transforms[i], [0, 0, 1]]) for i in ("overview", "a")]
    np.testing.assert_allclose(told, np.linalg.solve(*whole)[:2], atol=1e-6)
    assert np.sqrt(covariance[0, 0]) == pytest.approx(200e-9 / (10e-6 / 2048), rel=0.1)


def test_rendered_images_are_matched_and_solved_together():
    rng = np.random.default_rng(11)
    sim = simulate([OVERVIEW, Shot("tilted", 6, 1.5e-6, HERE, 512, alpha=5, slip=(4e-7, -3e-7))], rng)
    wide, close = (render(sim.transforms[i], n, 1, rng) for i, n in (("overview", 2048), ("tilted", 512)))
    attempt = match(wide, close, *predicted_match(solve(sim.records), "overview", "tilted"))
    p = placed(solve([*sim.records, to_record(attempt, "overview", "tilted")]))["tilted"]
    assert error(sim, p, stage=True) > 300e-9
    assert error(sim, p) < 5e-9


def test_nothing_to_place_and_bad_references():
    sim = simulate([OVERVIEW], np.random.default_rng(0))
    assert solve(sim.records[:2]) is None
    with pytest.raises(ValueError, match="reference"):
        solve(sim.records, reference_id="missing")


def test_the_example_session_follows_the_geometry(records):  # noqa: F811
    """The demo's numbers are written by hand, so check them against the model, stage-only and solved."""
    acquisitions = {r.id: r for r in records if isinstance(r, Acquisition)}
    calibration = next(r for r in records if isinstance(r, Calibration))
    for solution in (r for r in records if isinstance(r, Solution)):
        reference = view(acquisitions[solution.reference_id], calibration)
        for p in solution.placements:
            v = view(acquisitions[p.acquisition_id], calibration)
            alone, affine = place(v, reference, np.zeros(2))
            np.testing.assert_allclose(alone, p.stage_position, atol=1e-15)
            if p.unreported_motion is not None:
                there, solved = place(v, reference, np.array(p.unreported_motion), surface=solution.surface)
                np.testing.assert_allclose(there, p.position, atol=1e-15)
                if solved is not None:
                    np.testing.assert_allclose(solved, p.pixel_to_specimen, atol=1e-15)
    assert any(isinstance(r, Match) for r in records)


def test_magnification_series_uses_corrected_centre_with_drift_uncertainty():
    rng = np.random.default_rng(2)
    shots = [
        OVERVIEW,
        Shot("low", 1, 1e-6, HERE, slip=(2e-7, 0.0)),
        Shot("mid", 2, 4e-7, HERE),
        Shot("high", 3, 5e-8, (HERE[0] + 0.6e-9, HERE[1])),
    ]
    sim = simulate(shots, rng, QUIET)
    p = placed(solve([*sim.records, true_match(sim, "overview", "low", rng)]))
    assert p["low"].series_anchor_id is None
    for i in ("mid", "high"):
        assert p[i].series_anchor_id == "low"
        assert p[i].support == "predicted"
        np.testing.assert_allclose(p[i].position, p["low"].position, atol=1e-14, rtol=0)
        assert error(sim, p[i], stage=True) > 100e-9
        assert p[i].absolute[0][0] > p["low"].absolute[0][0]


def test_magnification_series_yields_to_image_evidence():
    rng = np.random.default_rng(42)
    shots = [OVERVIEW, Shot("high", 1, 1e-6, OVERVIEW.aim, slip=(100e-9, 0.0))]
    sim = simulate(shots, rng, QUIET)
    high = placed(solve([*sim.records, true_match(sim, "overview", "high", rng)]))["high"]
    assert high.series_anchor_id == "overview"
    assert high.support == "matched"
    assert error(sim, high) < 5e-9


@pytest.mark.parametrize("change", ["move", "tilt", "unknown", "beam", "event", "resolution", "survey"])
def test_no_series_across_changes(change):
    rng = np.random.default_rng(2)
    sim = simulate([OVERVIEW, Shot("high", 1, 1e-6, OVERVIEW.aim)], rng, QUIET)
    high = next(a for a in sim.records if isinstance(a, Acquisition) and a.id == "high")
    changes = {
        "move": {"stage": high.stage.model_copy(update={"x": 1e-7})},
        "tilt": {"stage": high.stage.model_copy(update={"alpha": 0.1})},
        "unknown": {"state_match": "uncertain"},
        "beam": {"optics": high.optics.model_copy(update={"beam_shift": (1e-8, 0.0)})},
        "resolution": {"shape": (10240, 10240)},
        "event": {},
        "survey": {"survey_id": "overview"},
    }
    data = [a for a in sim.records if a is not high] + [high.model_copy(update=changes[change])]
    if change == "event":
        data.append(Event(time=high.time_start, kind="slip", source="operator"))
    assert placed(solve(data))["high"].series_anchor_id is None


@pytest.mark.parametrize(
    "parent,child", [("overview", "tilted"), ("tilted", "before"), ("tilted", "overview")]
)
def test_solver_derivatives_match_finite_differences(parent, child):
    from gloptem.geometry.solve import _Problem

    rng = np.random.default_rng(33)
    sample = simulate(TRIP, rng)
    calibration = next(r for r in sample.records if isinstance(r, Calibration))
    views = {a.id: view(a, calibration) for a in sample.records if isinstance(a, Acquisition)}
    problem = _Problem(views, "overview", [], None)
    m = true_match(sample, parent, child, rng)
    x = rng.normal(size=problem.size)
    _, jac = problem.match_terms(x, m)
    columns = problem.columns(parent, child)

    def derivative(f):
        steps = np.eye(problem.size)[columns] * 0.01
        return np.column_stack([(f(x + h) - f(x - h)) / 0.02 for h in steps])

    numeric = derivative(lambda y: problem.match_terms(y, m)[0])
    np.testing.assert_allclose(jac, numeric, atol=2e-8, rtol=1e-7)
    centre = derivative(lambda y: problem.place(y, parent)[0] - problem.place(y, child)[0])
    np.testing.assert_allclose(problem.centre_derivative(parent, child), centre, atol=1e-19)


def test_sparse_map_positions_and_uncertainty_agree_with_dense_solve(monkeypatch):
    from gloptem.geometry import solve as solver

    rng = np.random.default_rng(19)
    shots = [OVERVIEW] + [Shot(str(i), i + 1, 1e-6, HERE, alpha=i / 10) for i in range(36)]
    sample = simulate(shots, rng, QUIET)
    matches = [true_match(sample, "overview", str(i), rng) for i in range(36)]
    data = [*sample.records, *matches]
    sparse = solve(data)
    monkeypatch.setattr(solver, "_linear_solve", np.linalg.solve)
    dense = solve(data)
    assert sparse.match_ids == dense.match_ids
    for a, b in zip(sparse.placements, dense.placements, strict=True):
        np.testing.assert_allclose(a.position, b.position, atol=1e-15)
        np.testing.assert_allclose(a.absolute, b.absolute, atol=1e-28)
        for x, y in zip(a.relative, b.relative, strict=True):
            np.testing.assert_allclose(x.covariance, y.covariance, atol=1e-28)


def test_stage_readings_are_drawn_where_the_solver_puts_them():
    sim = simulate(TRIP, np.random.default_rng(3))
    given = [r for r in sim.records if r.type != "calibration"]
    given.append(
        Calibration(
            scan_system="Velox", measured=True, stage_to_lab=((-0.98, 0.05), (0.02, 1.01)),
            beam_shift_to_lab=((1, 0), (0, 1)), scan_rotation_offset=0.3, flip_x=False, flip_y=True,
            pixel_scale=1.0,
        )
    )  # fmt: skip
    images = [r for r in given if isinstance(r, Acquisition)]
    given = [
        r.model_copy(update={"scan_system": "Velox"}) if isinstance(r, Acquisition) else r for r in given
    ]
    solution = solve(given)
    placed = {p.acquisition_id: p for p in solution.placements}
    compared = 0
    for a in images:
        chart = stage_to_map([*given, solution], a.id)
        here = placed[a.id]
        motion = np.subtract(here.position, here.stage_position)
        for b in images:
            if (a.stage.alpha, a.stage.beta) != (b.stage.alpha, b.stage.beta) or a.optics != b.optics:
                continue
            compared += a is not b
            expected = np.add(placed[b.id].stage_position, motion)
            assert chart[:, :2] @ (b.stage.x, b.stage.y) + chart[:, 2] == pytest.approx(expected, abs=1e-12)
    assert compared > 2
    assert stage_to_map(given, images[0].id) is None  # not solved yet


def test_an_image_placed_by_hand_goes_where_the_person_put_it():
    sim = simulate(TRIP, np.random.default_rng(5))
    given = list(sim.records)
    assert match_by_hand(given, "overview", "before", (0.0, 0.0), 5e-9) is None  # not solved yet
    given.append(solve(given))
    before = placed(given[-1])["before"]
    put = (before.position[0] + 8e-8, before.position[1] - 5e-8)
    match = match_by_hand(given, "overview", "before", put, 5e-9)
    assert match is not None and match.method == "manual"
    given += [match, MatchDecision(match_id=match.id, accepted=True, author="someone")]
    after = placed(solve(given))["before"]
    assert after.support == "manual"
    assert np.hypot(*np.subtract(after.position, put)) < 5e-9
    undone = placed(solve([*given, MatchDecision(match_id=match.id, accepted=False, author="someone")]))
    assert undone["before"].support == "predicted"
    assert undone["before"].position == pytest.approx(before.position, abs=1e-12)
    assert match_by_hand(given, "overview", "nothing", put, 5e-9) is None


def test_a_grid_covers_its_image_with_cells_that_overlap_by_the_amount_asked():
    from gloptem.core.models import Optics
    from gloptem.geometry.grid import cell_to_parent, plan_grid

    parent = Acquisition(
        id="wide", name="Wide", time_start="2027-01-20T10:00:00Z", modality="stem_image", scan_system="Velox",
        route="simulated", shape=(1000, 1000), pixel_size=(4e-9, 4e-9),
        stage=StagePosition(x=0, y=0, alpha=0), optics=Optics(), state_match="embedded",
    )  # fmt: skip
    plan = plan_grid(parent, 3, 4, 0.2, 2048, 2e-6, "test")
    size = 1000 / (3 - 2 * 0.2)  # three rows down 1000 pixels, each sharing a fifth with the next
    assert [c.size for c in plan.cells] == pytest.approx([size] * 12)
    assert plan.field_of_view == pytest.approx(size * 4e-9)
    assert [(c.row, c.column) for c in plan.cells[:5]] == [
        (0, 0),
        (0, 1),
        (0, 2),
        (0, 3),
        (1, 0),
    ]  # row by row
    tops = [plan.cells[k].centre[1] - size / 2 for k in (0, 4, 8)]
    assert tops[0] == pytest.approx(0) and tops[-1] + size == pytest.approx(1000)
    assert np.diff(tops) == pytest.approx([size * 0.8] * 2)
    middles = [c.centre[0] for c in plan.cells[:4]]
    assert np.mean(middles) == pytest.approx(
        500
    )  # four columns are wider than the image, so they hang over evenly
    assert np.diff(middles) == pytest.approx([size * 0.8] * 3)
    corners = cell_to_parent(plan.cells[0], 2048) @ [[0, 2048], [0, 2048], [1, 1]]
    np.testing.assert_allclose(corners.T, [[500 - size * 1.7, 0], [500 - size * 0.7, size]], atol=1e-9)
    with pytest.raises(ValueError):
        plan_grid(parent.model_copy(update={"pixel_size": None}), 2, 2, 0.1, 512, 1e-6, "test")


def test_a_box_drawn_on_the_map_is_the_part_of_the_image_divided():
    from gloptem.core.models import Optics
    from gloptem.geometry.grid import region_in

    parent = Acquisition(
        id="wide", name="Wide", time_start="2027-01-20T10:00:00Z", modality="stem_image", scan_system="Velox",
        route="simulated", shape=(1000, 1000), pixel_size=(4e-9, 4e-9),
        stage=StagePosition(x=0, y=0, alpha=0), optics=Optics(), state_match="embedded",
    )  # fmt: skip
    placed = np.array([[4e-9, 0, 0], [0, -4e-9, 0]])  # top left at the origin; the map's y is up
    # x from 2 to 4 um is columns 500 to 1000; y from -1 to -3 um is rows 250 to 750
    assert region_in(parent, ((4e-6, -3e-6), (2e-6, -1e-6)), placed) == pytest.approx((0.5, 0.25, 0.5, 0.5))
    assert region_in(parent, ((3e-6, -1e-6), (6e-6, -2e-6)), placed) == pytest.approx(
        (0.75, 0.25, 0.25, 0.25)
    )
    with pytest.raises(ValueError, match="does not lie"):
        region_in(parent, ((5e-6, -1e-6), (6e-6, -2e-6)), placed)
    with pytest.raises(ValueError, match="no place"):
        region_in(parent, ((2e-6, -1e-6), (4e-6, -3e-6)), None)


def test_the_microscope_is_drawn_where_the_stage_reading_puts_it_through_the_latest_matched_image():
    from datetime import timedelta

    from gloptem.core.models import StateSample
    from gloptem.geometry.model import where_now

    sim = simulate(TRIP, np.random.default_rng(3))
    solution = solve(sim.records)
    given = [*sim.records, solution]
    assert where_now(given) is None  # no stage reading yet
    placed = {p.acquisition_id: p for p in solution.placements if p.support != "predicted"}
    images = [r for r in given if isinstance(r, Acquisition) and r.id in placed]
    last = max(images, key=lambda a: a.time_start)
    reading = StateSample(
        time=last.time_start,
        stage=last.stage,
        optics=last.optics,
        stage_moving=False,
        scan_field_of_view=2e-6,
    )
    here = where_now([*given, reading], now=last.time_start + timedelta(seconds=4))
    assert here is not None and here.from_image == last.name and here.age == pytest.approx(4)
    assert here.centre == pytest.approx(
        placed[last.id].position, abs=1e-12
    )  # its own reading: where it was put
    sides = np.linalg.norm(np.diff(np.array([*here.corners, here.corners[0]]), axis=0), axis=1)
    assert sides == pytest.approx([2e-6] * 4)

    moved = reading.model_copy(update={"stage": last.stage.model_copy(update={"x": last.stage.x + 1e-6})})
    there = where_now([*given, reading, moved])
    chart = stage_to_map(given, last.id)
    assert there is not None and chart is not None
    assert there.centre == pytest.approx(chart @ (last.stage.x + 1e-6, last.stage.y, 1), abs=1e-12)
