import numpy as np
import pytest
from tests.test_records import records  # noqa: F401  (fixture)

from gloptem.core.models import Acquisition, Calibration, Match, MatchDecision, Solution, StagePosition
from gloptem.geometry.model import place, view
from gloptem.geometry.solve import predicted_match, solve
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
