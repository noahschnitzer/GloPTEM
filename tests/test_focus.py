"""Focus prediction, tested on made-up surfaces whose true focus is known."""

import sys
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from gloptem import cli
from gloptem.core.models import (
    Acquisition,
    Calibration,
    Match,
    Optics,
    Placement,
    Solution,
    StagePosition,
    StateSample,
)
from gloptem.core.store import Store
from gloptem.focus.check import hide_each_site, replay, summary
from gloptem.focus.points import collect, groups, register, target_at
from gloptem.focus.predict import depth_of_focus, is_covered, next_place, predict
from gloptem.focus.view import CELLS, view

START = datetime(2026, 1, 1, 12, tzinfo=UTC)
CORNERS = [(-0.4, -0.4), (0.4, -0.4), (0.4, 0.4), (-0.4, 0.4)]


def image(n: int, x: float | None, y: float, defocus: float | None, minute: float | None = None, **changes):
    """x, y in um; defocus in nm."""
    stage = {"x": None if x is None else x * 1e-6, "y": y * 1e-6, "z": 0.0, "alpha": 0.0, "beta": 0.0}
    optics = {"convergence_angle": 30e-3, "high_tension": 300e3, "spot_size": 6}
    stage |= {k: changes.pop(k) for k in list(changes) if k in stage}
    optics |= {k: changes.pop(k) for k in list(changes) if k in Optics.model_fields}
    return Acquisition(
        **{
            "id": f"image-{n}",
            "name": f"image {n}",
            "modality": "stem_image",
            "scan_system": "Velox",
            "route": "simulated",
            "time_start": START + timedelta(minutes=n if minute is None else minute),
            "dwell_time": 1e-6,
            "stage": StagePosition(**stage),
            "optics": Optics(defocus=None if defocus is None else defocus * 1e-9, **optics),
            "state_match": "embedded",
        }
        | changes
    )


def confirmed(records):
    """Focus points, all of them in focus even if the defocus did not need changing."""
    return collect(records, confirm=[r.id for r in records])[0]


def ask(records, x, y, points=None):
    points = points or confirmed(records)
    target = target_at(records, points, x * 1e-6, y * 1e-6)
    return predict(points, target)


def surface(f, places=CORNERS):
    return [image(n, x, y, f(x, y)) for n, (x, y) in enumerate(places)]


@pytest.mark.parametrize("sign", [1, -1])
def test_tilted_plane(sign):
    found = ask(surface(lambda x, y: sign * (90 * x - 40 * y) + 500), 0.1, -0.2)
    assert found.defocus == pytest.approx((sign * 17 + 500) * 1e-9, abs=3e-9)
    assert found.surrounded and not found.refused and not found.warnings


def test_bent_surface():
    places = [(x, y) for x in (-0.6, -0.2, 0.2, 0.6) for y in (-0.6, -0.2, 0.2, 0.6)]
    found = ask(surface(lambda x, y: 60 * x + 80 * x * x, places), 0.0, 0.0)
    assert found.defocus == pytest.approx(0, abs=4e-9)


def test_sigma_is_honest():
    """Surfaces drawn at random, with a focus error, a stage error, drift and a height change at each move."""
    rng = np.random.default_rng(3)
    inside = []
    for _ in range(400):
        slope, phase = rng.normal(0, 150, 2), rng.uniform(0, 2 * np.pi, (2, 30))
        wave = rng.normal(0, 1 / 0.7, (30, 2))
        walk = np.cumsum(rng.normal(0, np.hypot(3, 1), 7))

        def true(x, y, slope=slope, phase=phase, wave=wave):
            bumps = np.cos(wave @ [x, y] + phase[0]).sum() * 40 * np.sqrt(2 / 30)
            return slope @ [x, y] + bumps

        places = [*CORNERS, (0.0, 0.5), (-0.5, 0.0)]
        records = [
            image(n, *(np.array(p) + rng.normal(0, 0.03, 2)), true(*p) + walk[n] + rng.normal(0, 3))
            for n, p in enumerate(places)
        ]
        x, y = rng.uniform(-0.3, 0.3, 2)
        points, _ = collect(records)
        target = target_at(records, points, x * 1e-6, y * 1e-6)
        found = predict(points, target)
        assert found.defocus is not None and found.sigma is not None
        actual = true(*(np.array([x, y]) + rng.normal(0, 0.03, 2))) + walk[6]
        inside.append(abs(found.defocus * 1e9 - actual) < found.sigma * 1e9)
    assert 0.62 < np.mean(inside) < 0.82


def test_drift_makes_recent_points_count_more():
    old = [image(n, x, y, 0) for n, (x, y) in enumerate(CORNERS)]
    new = [image(n + 4, x, y, 20, minute=60 + n) for n, (x, y) in enumerate(CORNERS)]
    found = ask(old + new, 0, 0)
    assert found.defocus is not None and found.defocus > 14e-9


def test_jump_is_noticed():
    before = [*CORNERS, (0.0, 0.0), (0.2, 0.0)]
    records = surface(lambda x, y: 10 * x, before)
    records += [image(6, 0.0, 0.2, 150), image(7, 0.1, 0.1, 151)]
    found = ask(records[:7], 0.05, 0.1)
    assert any("newest focus point disagrees" in w for w in found.warnings)
    assert found.defocus == pytest.approx(150e-9, abs=30e-9)
    assert any("Focus jumped at 12:06" in w for w in ask(records, 0.05, 0.1).warnings)
    assert not ask(records[:6], 0.05, 0.1).warnings


def test_moving_without_refocusing_is_not_a_focus_point():
    records = [image(0, 0, 0, 10), image(1, 1, 0, 10), image(2, 2, 0, 30), image(3, 2, 0, 35)]
    points, _ = collect(records)
    assert [p.confirmed for p in points] == [True, False, True]
    assert points[2].defocus == pytest.approx(35e-9)  # the last one set there
    assert points[2].arrived == pytest.approx(10e-9)
    assert points[2].images == ("image-2", "image-3")
    assert "image 1" not in ask(records, 1, 0, points).used
    assert collect(records, confirm=["image 1"])[0][1].confirmed
    assert collect(records, leave_out=["image 0"])[0][0].left_out


def test_what_is_not_a_focus_point():
    state = StateSample(
        time=START + timedelta(minutes=5), stage=StagePosition(), optics=Optics(), optical_mode="Tem"
    )
    records = [
        image(0, 0, 0, 10),
        image(1, 1, 0, 20, dwell_time=None),  # how the Velox reader returns a TEM image
        image(2, 1, 0, None),
        image(3, None, 0, 20),
        image(4, 1, 0, 20, survey_id="image-0", modality="eds"),
        image(5, 1, 0, 20),
        image(7, 1, 0, 30, time_end=START + timedelta(minutes=7.5)),
        image(8, 0, 0, 10, minute=7.1),
        state,
    ]
    points, skipped = collect(records)
    assert [p.name for p in points] == ["image 0", "image 7"]
    assert skipped == {
        "image 1": "not a STEM scan",
        "image 2": "no defocus",
        "image 3": "no stage position",
        "image 4": "recorded with, or drawn on, another image",
        "image 5": "the microscope was in Tem mode",
        "image 8": "dated during a scan of another place, so probably an earlier image saved again",
    }


@pytest.mark.parametrize(
    "change", [{"alpha": 0.01}, {"beta": 0.01}, {"z": 1e-7}, {"convergence_angle": 24e-3}]
)
def test_conditions_are_never_mixed(change):
    records = surface(lambda x, y: 0)
    moved = [image(9, 0.1, 0.1, 500, **change)]
    points = confirmed(records + moved)
    assert [len(g) for g in groups(points)] == [4, 1]
    assert ask(records + moved, 0, 0).used == ("image 9",)
    state = StateSample(
        time=START + timedelta(minutes=5),
        stage=moved[0].stage,
        optics=moved[0].optics.model_copy(update={"defocus": 1.0}),
    )
    found = ask([*records, state], 0, 0)
    name = next(iter(change)).replace("_", " ")
    assert found.defocus is None and name in found.refused[0]


def test_file_and_live_defocus_are_not_mixed():
    records = surface(lambda x, y: 0)
    live = StateSample(
        time=START + timedelta(minutes=5), stage=records[0].stage, optics=Optics(defocus=900e-9)
    )
    assert ask([*records, live], 0, 0).change == pytest.approx(0, abs=1e-9)
    logged = image(6, 0.1, 0, 900, state_match="exact")
    assert ask([*records, logged], 0, 0).used == ("image 6",)


def test_outside_the_points():
    records = surface(lambda x, y: 0)
    near, far = ask(records, 0.8, 0), ask(records, 2.5, 0)
    assert any("not surrounded" in w for w in near.warnings)
    sparse = ask(surface(lambda x, y: 0, [(5 * x, 5 * y) for x, y in CORNERS]), 1.5, 1.5)
    assert sparse.defocus is not None and not sparse.surrounded
    middle = ask(records, 0, 0)
    assert near.sigma and middle.sigma and near.sigma > middle.sigma
    assert far.defocus is None and "2.1 µm from the nearest" in far.refused[0]


def test_warnings():
    later = StateSample(
        time=START + timedelta(minutes=60),
        stage=StagePosition(alpha=0.0),
        optics=Optics(spot_size=8),
    )
    text = " ".join(ask([*surface(lambda x, y: 0)[:3], later], 0, -0.1).warnings)
    assert "Only 3 focus points" in text and "58 minutes old" in text and "Spot size" in text


def test_depth_of_focus():
    points, _ = collect([image(0, 0, 0, 0)])
    assert depth_of_focus(points[0]) == pytest.approx(1.9687e-12 / 0.03**2, rel=1e-3)


def test_check_compares_with_simpler_ways():
    places = [(x, y) for x in (-0.5, 0.0, 0.5) for y in (-0.5, 0.0, 0.5)]
    points = confirmed([*surface(lambda x, y: 100 * x + 100 * y, places), image(20, 0, 0, 1)])
    trials = hide_each_site(points)
    assert len(trials) == 9  # the place visited twice counts once, and neither visit predicts the other
    middle = next(t for t in trials if t.surrounded)
    assert middle.error is not None and abs(middle.error) < 5e-9 < 40e-9 < abs(middle.nearest)
    assert [t.returned for t in replay(points)] == [False] * 8 + [True]
    assert "Too few places" in " ".join(summary(trials))


def slipped(measured: bool, matched: bool):
    """The specimen slips 0.5 um along stage x between images 1 and 2. Lab axes are turned from stage axes."""
    records = [image(0, 0, 0, 0), image(1, 0.4, 0, 40), image(2, 0.2, 0.3, 20), image(3, 0.3, 0.1, 30)]
    turn = ((0.0, -1.0), (1.0, 0.0))
    calibration = Calibration(
        scan_system="Velox", measured=measured, stage_to_lab=turn, beam_shift_to_lab=turn,
        scan_rotation_offset=0, flip_x=False, flip_y=False, pixel_scale=1,
    )  # fmt: skip
    pairs = [(0, 1), (0, 2), (0, 3)] if matched else [(0, 1)]
    matches = [
        Match(
            id=f"match-{b}", parent_id=f"image-{a}", child_id=f"image-{b}", method="manual",
            child_to_parent=((1, 0, 0), (0, 1, 0)), covariance=((1, 0), (0, 1)),
        )
        for a, b in pairs
    ]  # fmt: skip
    motion = [(0.0, 0.0), (0.0, 0.0), (0.0, 0.5e-6), (0.0, 0.5e-6)]
    wide = ((1e-12, 0.0), (0.0, 1e-12))
    placements = [
        Placement(
            acquisition_id=f"image-{n}", position=(0, 0), unreported_motion=m, absolute=wide,
            support="matched" if n else "reference", stage_position=None, pixel_to_specimen=None,
            stage_pixel_to_specimen=None,
        )
        for n, m in enumerate(motion)
    ]  # fmt: skip
    solution = Solution(
        version=1, reference_id="image-0", placements=placements, match_ids=[m.id for m in matches],
        surface={"height": 0, "slope_x": 0, "slope_y": 0},
    )  # fmt: skip
    return [*records, calibration, *matches, solution]


def test_matches_correct_a_slip_only_when_they_connect_everything():
    records = slipped(measured=True, matched=True)
    points, _ = collect(records)
    corrected, how = register(points, records)
    assert how == "matched images"
    # The specimen moved by +0.5 um, so the stage must now go 0.5 um back to reach the earlier places.
    assert [p.x * 1e6 for p in corrected] == pytest.approx([-0.5, -0.1, 0.2, 0.3])
    for other in (slipped(measured=True, matched=False), slipped(measured=False, matched=True)):
        assert register(points, other) == (points, "stage readings")


def test_command(tmp_path, monkeypatch, capsys):
    store = Store(tmp_path, create=True)
    for record in surface(lambda x, y: 50 * x):
        store.add(record)
    store.close()
    before = (tmp_path / "session.sqlite").read_bytes()
    for options, expected in (
        ([], "image 3"),
        (["--at", "0", "0"], "Defocus"),
        (["--check"], "copy the nearest point"),
        (["--at", "9", "9"], "No prediction"),
    ):
        monkeypatch.setattr(sys, "argv", ["gloptem", "focus", str(tmp_path), *options])
        cli.main()
        assert expected in capsys.readouterr().out
    assert (tmp_path / "session.sqlite").read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["session.sqlite"]


def test_leaving_an_image_out():
    """The next place must still be compared with the setting it was reached with."""
    records = [image(0, 0, 0, 10), image(1, 1, 0, 20), image(2, 2, 0, 20)]
    assert [p.confirmed for p in collect(records)[0]] == [True, True, False]
    points, _ = collect(records, leave_out=["image-1"])
    assert [(p.confirmed, p.left_out) for p in points] == [(True, False), (False, True), (False, False)]
    again = [image(0, 0, 0, 10), image(1, 0, 0, 60), image(2, 1, 0, 60)]
    points, _ = collect(again, leave_out=["image-1"])
    assert points[0].confirmed and points[0].defocus == pytest.approx(10e-9)  # the earlier image here
    assert points[1].arrived == pytest.approx(60e-9) and not points[1].confirmed


def test_covered_means_no_warning_about_place():
    points = confirmed(surface(lambda x, y: 0, [*CORNERS, (0.0, 0.0)]))
    for x in np.linspace(-1.2, 1.2, 13):
        for y in (0.0, 0.3, 0.7):
            found = predict(points, target_at([], points, x * 1e-6, y * 1e-6))
            complaint = found.refused or any("within 1 µm" in w for w in found.warnings)
            assert is_covered(points, x * 1e-6, y * 1e-6) == (not complaint)


def test_view():
    tilted = [image(n + 10, x, y, 50 * x + 10 + n, alpha=0.1) for n, (x, y) in enumerate(CORNERS)]
    records = [*surface(lambda x, y: 20 * x + y), *tilted]
    found = view(records, at=(0.0, 0.0), box=(-1e-6, -1e-6, 2e-6))
    assert (found.group, found.latest_group, [c.points for c in found.conditions]) == (1, 1, [4, 4])
    assert [p.name for p in found.points] == [r.name for r in tilted]
    assert found.prediction and found.prediction.used == tuple(r.name for r in tilted)
    assert len(found.covered) == CELLS and found.covered[CELLS // 2][CELLS // 2]
    assert not found.covered[0][0]

    earlier = view(records, group=0, at=(0.0, 0.0))
    assert earlier.prediction and earlier.prediction.used == tuple(f"image {n}" for n in range(4))
    assert earlier.time == records[3].time_start and earlier.stage is None

    left = view(records, leave_out=["image-10"], at=(0.0, 0.0))
    assert left.points[0].status == "left out" and left.prediction
    assert "image 10" not in left.prediction.used
    state = StateSample(
        time=START + timedelta(minutes=30),
        stage=StagePosition(x=1e-6, y=2e-6, z=0.0, alpha=0.2, beta=0.0),
        optics=tilted[0].optics,
    )
    moved = view([*records, state], at=(0.0, 0.0))
    assert moved.group is None and not moved.points and moved.prediction
    assert "alpha" in moved.prediction.refused[0]
    assert view([]).points == ()


def test_coverage_is_asked_for_in_map_coordinates_when_they_are_known():
    records = [image(n, x, y, 10 * n) for n, (x, y) in enumerate([*CORNERS, (0.0, 0.0)])]
    chart = np.array([[0.0, 1.0, 5e-6], [1.0, 0.0, -3e-6]])  # axes swapped, and moved
    asked = []

    def to_map(given, acquisition_id):
        asked.append(acquisition_id)
        return chart

    plain = view(records, box=(-1e-6, -0.5e-6, 2e-6))
    found = view(records, box=(4.5e-6, -4e-6, 2e-6), to_map=to_map)
    assert asked == ["image-4"]  # the latest
    assert found.to_map == tuple(map(tuple, chart)) and plain.to_map is None
    assert 0 < np.sum(plain.covered) < CELLS**2
    assert (np.array(found.covered) == np.array(plain.covered).T).all()


def test_following_the_suggestions_covers_any_target():
    points = confirmed([image(0, 0.2, 0.1, 5)])
    for start in ([], points):
        places, records = list(start), [image(0, 0.2, 0.1, 5)] if start else []
        for n in range(1, 6):
            found = next_place(places, 0.0, 0.0)
            if found is None:
                break
            records.append(image(n, found[0] * 1e6, found[1] * 1e6, n))
            places = confirmed(records)
        assert next_place(places, 0.0, 0.0) is None and len(places) <= 5
