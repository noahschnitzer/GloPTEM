"""Following a folder, filling gaps in files from the state log, and placing images as they arrive."""

import os
import threading
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from gloptem.capture.readers import Recording
from gloptem.capture.state import fill
from gloptem.capture.watcher import Watcher
from gloptem.core import previews
from gloptem.core.models import (
    Acquisition,
    ImageDecision,
    Match,
    Optics,
    Solution,
    StagePosition,
    StateSample,
)
from gloptem.pipeline import Pipeline
from gloptem.simulate.lamella import Shot, render, simulate

NOW = datetime(2027, 1, 20, 10, 0, tzinfo=UTC)


@pytest.fixture
def opened(monkeypatch):
    """Pretend that a .tif can be read once it holds 'whole'."""
    from gloptem.capture import watcher

    def read(path):
        if path.read_text() != "whole":
            raise watcher.ReadError(f"{path.name}: not complete")
        return [path.name]

    monkeypatch.setattr(watcher, "read", read)


def look(w):
    return [name for names in w.look() for name in names]


def test_a_file_is_read_once_after_it_stops_growing(tmp_path, opened):
    w = Watcher([tmp_path], datetime.now(UTC), settle=0.05)
    file = tmp_path / "a.tif"
    file.write_text("who")
    assert look(w) == []
    file.write_text("whole")
    assert look(w) == []  # it has just changed
    time.sleep(0.06)
    assert look(w) == ["a.tif"]
    time.sleep(0.06)
    assert look(w) == []


def test_watcher_counts_only_outstanding_files(tmp_path, opened):
    updates = []
    watcher = Watcher(
        [tmp_path],
        datetime.now(UTC),
        settle=0,
        progress=lambda phase, remaining, name: updates.append((phase, remaining)),
    )
    for name in ("a.tif", "b.tif"):
        (tmp_path / name).write_text("whole")
    assert not look(watcher)
    assert len(look(watcher)) == 2
    assert updates == [
        ("Waiting for files to finish writing", 2),
        ("Reading", 2),
        ("Reading", 1),
        ("Up to date", 0),
    ]


def test_the_files_still_to_be_read_are_listed_in_order(tmp_path, opened):
    w = Watcher([tmp_path], datetime.now(UTC), settle=0)
    for age, (name, text) in enumerate({"c.tif": "whole", "bad.tif": "bad", "a.tif": "whole"}.items()):
        (tmp_path / name).write_text(text)
        stamp = time.time() + age
        os.utime(tmp_path / name, (stamp, stamp))
    look(w)
    assert w.waiting == ["c.tif", "bad.tif", "a.tif"]
    assert [(names, w.waiting) for names in w.look()] == [
        (["c.tif"], ["bad.tif", "a.tif"]),
        (["a.tif"], ["bad.tif"]),  # tried, and will be tried again
    ]
    assert w.waiting == ["bad.tif"]


def test_a_file_that_is_full_size_but_not_finished_is_tried_again(tmp_path, opened):
    problems = []
    w = Watcher([tmp_path], datetime.now(UTC), problems.append, settle=0.02)
    file = tmp_path / "scan.tif"
    file.write_text("-----")
    stamp = file.stat().st_mtime
    look(w)
    time.sleep(0.03)
    assert look(w) == [] and not problems
    file.write_text("whole")
    os.utime(file, (stamp, stamp))  # same size and time as before
    assert look(w) == ["scan.tif"]


def test_a_bad_file_is_given_up_on_without_stopping_the_rest(tmp_path, opened):
    problems = []
    w = Watcher([tmp_path], datetime.now(UTC), problems.append, settle=0.01, patience=0.03)
    (tmp_path / "bad.tif").write_text("bad")
    (tmp_path / "good.tif").write_text("whole")
    found = []
    for _ in range(6):
        found += look(w)
        time.sleep(0.015)
    assert found == ["good.tif"] and len(problems) == 1 and "bad.tif" in problems[0]


def test_old_files_are_left_alone_and_a_missing_folder_is_reported_once(tmp_path, opened):
    (tmp_path / "old.tif").write_text("whole")
    os.utime(tmp_path / "old.tif", (1e9, 1e9))
    problems = []
    w = Watcher([tmp_path, tmp_path / "offline"], datetime.now(UTC), problems.append, settle=0)
    assert look(w) == look(w) == look(w) == []
    assert len(problems) == 1
    (tmp_path / "offline").mkdir()
    (tmp_path / "offline/new.tif").write_text("whole")
    assert look(w) + look(w) == ["new.tif"]


def test_a_velox_scan_waits_for_its_description(tmp_path):
    w = Watcher([tmp_path], datetime.now(UTC), settle=0)
    (tmp_path / "Velox-1.mrc").write_bytes(b"")
    assert look(w) == look(w) == []
    when = "<DateTimeWithTimeZone>2026-09-28T14:15:56+01:00</DateTimeWithTimeZone>"
    text = f"<A><Info>{when}</Info><Images><Image/></Images></A>"
    (tmp_path / "Velox-1.xml").write_text(text)
    assert len(look(w) + look(w)) == 1


def test_watching_stops_when_told(tmp_path):
    stop = threading.Event()
    stop.set()
    assert list(Watcher([tmp_path], datetime.now(UTC)).run(stop)) == []


def scan(start=0.0, length=10.0, **fields):
    begin = NOW + timedelta(seconds=start)
    fields = {"stage": StagePosition(), "optics": Optics(), "state_match": "uncertain"} | fields
    return Acquisition(
        name="scan",
        modality="4dstem",
        scan_system="Velox",
        route="watched",
        time_start=begin,
        time_end=begin + timedelta(seconds=length),
        **fields,
    )


def log(seconds, x=lambda t: 1e-6, moving=lambda t: False):
    return [
        StateSample(
            time=NOW + timedelta(seconds=t),
            stage=StagePosition(x=x(t), y=0.0, alpha=0.1),
            stage_moving=moving(t),
            optics=Optics(defocus=-1e-8, high_tension=3e5),
            scan_rotation=0.5,
        )
        for t in seconds
    ]


def test_a_missing_stage_position_comes_from_the_log():
    a = fill(scan(optics=Optics(defocus=-9e-8)), log(range(-20, 30)))
    assert (a.stage.x, a.stage.alpha, a.scan_rotation, a.state_match) == (1e-6, 0.1, 0.5, "exact")
    assert (a.optics.defocus, a.optics.high_tension) == (-9e-8, 3e5)  # what the file says comes first


def test_how_well_the_log_fits_is_stated():
    blocked = [*range(-20, 0), *range(40, 60)]  # nothing while the scan ran
    assert fill(scan(length=35), log(blocked)).state_match == "nearest"
    assert fill(scan(), log(range(-60, -20))).state_match == "nearest"
    assert fill(scan(), log(range(-20, 30), moving=lambda t: t == 5)).state_match == "uncertain"
    assert fill(scan(), log(range(-20, 30), x=lambda t: 1e-6 * (t > 5))).state_match == "uncertain"
    far = fill(scan(), log(range(-500, -400)))
    assert far.stage.x is None and far.state_match == "uncertain"


def test_the_clock_offset_is_used_and_a_known_position_is_kept():
    shifted = log(range(0, 40), x=lambda t: 1e-6 * (t // 20))
    assert fill(scan(start=2, length=1), shifted).stage.x == 0
    assert fill(scan(start=2, length=1), shifted, clock_offset_s=25).stage.x == 1e-6
    known = scan(stage=StagePosition(x=7e-6, y=0.0))
    assert fill(known, shifted) is known


@pytest.fixture(scope="module")
def session():
    """An overview, then a close-up after a slip, as files would give them."""
    rng = np.random.default_rng(11)
    shots = [
        Shot("overview", 0, 6e-6, (0.0, 0.0), 1024),
        Shot("close", 6, 1.5e-6, (1e-6, 5e-7), 512, slip=(4e-7, -3e-7)),
    ]
    made = simulate(shots, rng)

    def picture(a):
        return lambda: render(made.transforms[a.id], a.shape[0], 1, np.random.default_rng(2))

    recordings = [Recording(a, {"HAADF": picture(a)}) for a in made.records if isinstance(a, Acquisition)]
    calibration = next(r for r in made.records if r.type == "calibration")
    return made, calibration, recordings


def test_images_are_placed_as_they_arrive(session, tmp_path):
    made, calibration, (overview, close) = session
    records = []
    phases, correlations = [], []
    pipeline = Pipeline(
        tmp_path,
        records.append,
        correlation=correlations.append,
        progress=lambda phase, detail: phases.append(phase),
    )
    pipeline.note(calibration)
    pipeline.add([overview])
    assert [r.type for r in records] == ["acquisition", "solution"]
    pipeline.add([close])
    assert [r.type for r in records[2:]] == ["acquisition", "solution", "match", "solution"]
    assert phases == ["Solving positions", "Solving positions", "Matching images", "Solving positions"]
    assert correlations[-1].outcome == "Accepted"
    assert correlations[-1].score > 0 and correlations[-1].seconds > 0
    search = [c for c in correlations if c.phase == "Rotation and scale"]
    assert search[0].done == 0 and search[-1].done == search[-1].total
    assert any(c.phase == "Refining peak" for c in correlations)
    assert pipeline.add([close]) == []  # the same file again
    first = next(p for p in records[3].placements if p.acquisition_id == "close")
    assert first.support == "predicted"  # shown at once, then corrected
    last = records[-1]
    assert last.version == 3 and last.reference_id == "overview"
    p = next(p for p in last.placements if p.acquisition_id == "close")
    assert np.hypot(*(np.array(p.position) - made.centres["close"])) < 5e-9
    assert set(previews.available(tmp_path)) == {"overview", "close"}


def test_a_restarted_session_carries_on(session, tmp_path):
    _, calibration, (overview, close) = session
    before = [calibration]
    first = Pipeline(tmp_path, before.append)
    first.note(calibration)
    first.add([overview])
    after = []
    second = Pipeline(tmp_path, after.append)
    second.restore(before, [overview])
    assert second.add([overview]) == [] and after == []
    second.add([close])
    assert any(isinstance(r, Match) for r in after)
    solution = after[-1]
    assert isinstance(solution, Solution) and solution.version == 3 and solution.reference_id == "overview"


def test_an_overview_taken_late_becomes_the_reference(session, tmp_path):
    made, calibration, (overview, close) = session
    records = []
    pipeline = Pipeline(tmp_path, records.append)
    pipeline.note(calibration)
    pipeline.add([close])
    assert records[-1].reference_id == "close"  # the only image so far
    pipeline.add([overview])
    assert any(isinstance(r, Match) for r in records)
    last = records[-1]
    assert last.reference_id == "overview"  # the widest, though it came second
    placed = {p.acquisition_id: p for p in last.placements}
    assert placed["overview"].support == "reference" and placed["close"].support == "matched"
    # Positions are in the new overview's frame, which here is the specimen's own
    assert np.hypot(*(np.array(placed["close"].position) - made.centres["close"])) < 5e-9


def test_matching_only_checks_three_closest_wider_candidates_the_overview_and_new_pairs(
    tmp_path, session, monkeypatch
):
    _, calibration, (overview, close) = session
    pipeline = Pipeline(tmp_path, lambda record: None)
    pipeline.note(calibration)
    tried = []

    def compare(parent, child):
        tried.append((parent.acquisition.id, child.acquisition.id))

    monkeypatch.setattr(pipeline, "_match", compare)

    def recording(source, name, width):
        a = source.acquisition.model_copy(
            update={"id": name, "pixel_size": (width / source.acquisition.shape[0],) * 2}
        )
        return Recording(a, {"HAADF": lambda: np.ones((4, 4))})

    pipeline.add([recording(overview, str(n), n * 1e-6) for n in (10, 9, 8, 7)])
    pipeline.add([recording(overview, "wide", 10.3e-6)])
    pipeline.add([recording(close, "detail", 2e-6)])
    assert tried == [(n, "detail") for n in ("7", "8", "9", "wide")]
    tried.clear()
    pipeline.add([recording(overview, "late", 6.9e-6)])
    assert tried == [("late", "detail")]


def test_an_image_whose_stage_puts_it_outside_the_overview_is_still_found(session, tmp_path):
    """As in a real session, where the stage said 6.1 um from the middle of an overview reaching 5.7 um."""
    made, calibration, (overview, close) = session
    a = close.acquisition
    wrong = a.model_copy(update={"stage": a.stage.model_copy(update={"x": a.stage.x + 30e-6})})
    records = []
    pipeline = Pipeline(tmp_path, records.append)
    pipeline.note(calibration)
    pipeline.add([overview])
    pipeline.add([Recording(wrong, close.images)])
    p = next(p for p in records[-1].placements if p.acquisition_id == "close")
    assert p.support == "matched"
    assert np.hypot(*(np.array(p.position) - made.centres["close"])) < 5e-9


def test_the_images_still_to_be_matched_are_listed_in_order(tmp_path, session, monkeypatch):
    _, calibration, (overview, close) = session
    queue, tried = [], []
    pipeline = Pipeline(tmp_path, lambda _: None, queue=queue.append)
    pipeline.note(calibration)
    monkeypatch.setattr(pipeline, "_match", lambda parent, child: tried.append(child.acquisition.name))
    closer = [
        replace(close, acquisition=close.acquisition.model_copy(update={"id": n, "name": n})) for n in "ab"
    ]
    pipeline.add([overview, *closer])
    assert queue == [["a", "b"], ["b"], []] and tried == ["a", "b"]  # nothing is wider than the overview


def test_image_cache_evicts_old_frames(tmp_path, session, monkeypatch):
    from gloptem import pipeline

    monkeypatch.setattr(pipeline, "CACHE_BYTES", 16)
    _, _, (overview, close) = session
    loaded = []

    def load():
        loaded.append(1)
        return np.ones((4, 4), np.uint8)

    a, b = [Recording(r.acquisition, {"HAADF": load}) for r in (overview, close)]
    worker = Pipeline(tmp_path, lambda r: None)
    for recording in (a, a, b, a):
        worker._image(recording, "HAADF")
    assert len(loaded) == 3


def test_a_pair_is_judged_by_its_own_motion_not_by_the_move_from_the_reference(
    tmp_path, session, monkeypatch
):
    from gloptem import pipeline as module

    _, _, (overview, close) = session
    stage = overview.acquisition.stage

    def at(source, name, x, minute):
        when = {
            "time_start": NOW + timedelta(minutes=minute),
            "time_end": NOW + timedelta(minutes=minute, seconds=5),
        }
        moved = {"id": name, "name": name, "stage": stage.model_copy(update={"x": x}), **when}
        return Recording(source.acquisition.model_copy(update=moved), source.images)

    compared, correlations = [], []
    monkeypatch.setattr(module, "match", lambda *args, **kwargs: compared.append(np.sqrt(args[3][0, 0])))
    worker = Pipeline(
        tmp_path, lambda r: None, correlation=correlations.append
    )  # no calibration: any direction
    worker.add([at(close, "far", 30e-6, 0)])  # the reference, 30 um from the rest
    worker.add([at(overview, "wide", 0.0, 1)])
    worker.add([at(close, "detail", 0.0, 2)])  # the stage did not move, so it is surely inside "wide"
    small = at(close, "small", 0.0, 3)
    size = tuple(v / 100 for v in small.acquisition.pixel_size)
    worker.add([replace(small, acquisition=small.acquisition.model_copy(update={"pixel_size": size}))])
    searched = dict(zip(("far", "detail"), compared, strict=True))
    whole = overview.acquisition.shape[0] / 6
    assert searched["far"] == pytest.approx(whole)  # the overview is searched even for one this uncertain
    assert searched["detail"] < whole / 5
    skipped = [c for c in correlations if c.phase == "Not compared"]
    assert {c.pair for c in skipped} == {"small ↔ far", "small ↔ detail", "small ↔ wide"}
    assert all(c.outcome.startswith("too small to find") for c in skipped)


def test_velox_images_get_the_assumed_calibration_once(tmp_path, session):
    _, _, (overview, close) = session
    velox = [
        Recording(r.acquisition.model_copy(update={"scan_system": "Velox"}), r.images)
        for r in (overview, close)
    ]
    records = []
    worker = Pipeline(tmp_path, records.append, compare_images=False)
    worker.add(velox[:1])
    worker.add(velox[1:])
    calibrations = [r for r in records if r.type == "calibration"]
    assert len(calibrations) == 1 and calibrations[0].scan_system == "Velox" and not calibrations[0].measured
    # Before the first image, so that every solution uses it
    assert [r.type for r in records[:2]] == ["calibration", "acquisition"]


def test_a_removed_image_is_left_alone_and_matched_once_restored(session, tmp_path):
    _, calibration, (overview, close) = session
    inbox, records = [], []

    def decisions():
        new, inbox[:] = inbox[:], []
        return new

    def decide(removed):
        inbox.append(ImageDecision(acquisition_ids=("close",), removed=removed, author="someone"))

    pipeline = Pipeline(tmp_path, records.append, decisions=decisions)
    pipeline.note(calibration)
    pipeline.add([overview])
    decide(True)
    pipeline.catch_up()
    pipeline.add([close])
    assert not any(isinstance(r, Match) for r in records)
    assert [p.acquisition_id for p in records[-1].placements] == ["overview"]
    decide(False)
    pipeline.catch_up()
    assert any(isinstance(r, Match) for r in records)
    assert {p.acquisition_id: p.support for p in records[-1].placements}["close"] == "matched"
    count = len(records)
    pipeline.catch_up()
    assert len(records) == count  # nothing new was decided


@pytest.mark.parametrize("remove", [True, False])
def test_incomplete_scans_are_measured_and_removed_if_wanted(session, tmp_path, remove):
    _, calibration, (overview, close) = session
    image = close.images["HAADF"]()
    image[len(image) // 4 :] = 0
    spectrum = Recording(
        close.acquisition.model_copy(update={"id": "eds", "modality": "eds", "survey_id": "close"})
    )
    short = Recording(close.acquisition, {"HAADF": lambda: image, "Off": lambda: np.zeros_like(image)})
    records = []
    pipeline = Pipeline(tmp_path, records.append, compare_images=False, remove_incomplete=remove)
    pipeline.note(calibration)
    pipeline.add([overview, short, spectrum])
    scanned = {r.id: r.scanned for r in records if isinstance(r, Acquisition)}
    assert scanned == {"overview": 1, "close": 0.25, "eds": None}
    placed = {p.acquisition_id for p in records[-1].placements}
    assert placed == ({"overview"} if remove else {"overview", "close", "eds"})
    assert [r.acquisition_ids for r in records if isinstance(r, ImageDecision)] == [("close", "eds")] * remove


def test_a_box_drawn_on_the_map_is_searched_and_only_there(session, tmp_path, monkeypatch):
    from gloptem import pipeline as module
    from gloptem.geometry.solve import match_by_hand
    from gloptem.pipeline import match_in_box, resolve

    made, calibration, (overview, close) = session
    files = {r.acquisition.id: r for r in (overview, close)}
    monkeypatch.setattr(module, "read", lambda path: [files[path.name]])
    acquisitions = [
        r.acquisition.model_copy(update={"source_path": r.acquisition.id}) for r in (overview, close)
    ]
    records = [calibration, *acquisitions]
    records.append(resolve(records))
    x, y = made.centres["close"]  # the overview is the reference, so the map is the specimen

    def box(dx, dy, half=0.4e-6):
        return ((x + dx - half, y + dy - half), (x + dx + half, y + dy + half))

    found = match_in_box(records, tmp_path, "close", box(0.1e-6, -0.1e-6))
    assert isinstance(found, Match) and found.parent_id == "overview"
    placed = {p.acquisition_id: p for p in resolve([*records, found]).placements}
    assert np.hypot(*(np.array(placed["close"].position) - made.centres["close"])) < 5e-9
    assert isinstance(match_in_box(records, tmp_path, "close", box(-2e-6, -2.4e-6)), str)  # it is not there

    # Placed by hand a little off, then registered near there: found where it really is.
    rough = match_by_hand(records, "overview", "close", (x + 0.15e-6, y - 0.1e-6), 1e-8)
    assert rough is not None
    near = match_in_box([*records, rough, resolve([*records, rough])], tmp_path, "close")
    assert isinstance(near, Match) and near.method == "correlation"
    placed = {p.acquisition_id: p for p in resolve([*records, near]).placements}
    assert np.hypot(*(np.array(placed["close"].position) - made.centres["close"])) < 5e-9
    assert match_in_box(records, tmp_path, "close", box(20e-6, 0)).startswith("No image wide enough")
    assert match_in_box(records, tmp_path, "overview", box(0, 0)).startswith("No image wide enough")


def test_a_grid_taken_cell_by_cell_is_joined_without_seams(tmp_path, monkeypatch):
    """A 3 x 3 grid over a coarse, noisy overview, each cell tens of nanometres off its aim, and drifting.

    Matched only in the overview, neighbours are pixels apart where they meet. Joined through their overlaps,
    they meet to a small fraction of a pixel. The middle cell shows nothing: it is matched with nothing, and
    kept where the stage and drift put it, with an uncertainty that says so.
    """
    from gloptem.geometry.grid import plan_grid
    from gloptem.simulate.lamella import Truth

    overview = Shot("overview", 0, 4e-6, (0.0, 0.0), 256)  # 16 nm pixels; the cells' are 1.5 nm
    truth = Truth(backlash=30e-9, drift=(0.2e-9, -0.1e-9))  # metres a second: 100 nm over the run
    alone = simulate([overview], np.random.default_rng(3), truth)
    wide = next(r for r in alone.records if isinstance(r, Acquisition))
    plan = plan_grid(wide, 3, 3, 0.15, 512, 2e-6, "test", region=(0.2, 0.2, 0.6, 0.6))
    aims = [alone.transforms["overview"] @ [*c.centre, 1] for c in plan.cells]  # the map is the specimen here
    shots = [overview] + [
        Shot(f"cell-{c.row}-{c.column}", 2 + k, plan.field_of_view, tuple(aim), 512)
        for k, (c, aim) in enumerate(zip(plan.cells, aims, strict=True))
    ]
    made = simulate(shots, np.random.default_rng(3), truth)
    np.testing.assert_allclose(made.transforms["overview"], alone.transforms["overview"])
    cells = [s.name for s in shots[1:]]
    blank = "cell-1-1"

    def run(joined: bool):
        def picture(a):
            if a.id == blank:
                return lambda: np.random.default_rng(9).normal(size=a.shape)
            noise = 1.0 if a.id == "overview" else 0.15
            return lambda: render(
                made.transforms[a.id], a.shape[0], 1, np.random.default_rng(len(a.id)), noise
            )

        recordings = {
            a.id: Recording(a, {"HAADF": picture(a)}) for a in made.records if isinstance(a, Acquisition)
        }
        records = []
        pipeline = Pipeline(tmp_path / str(joined), records.append)
        pipeline.note(next(r for r in made.records if r.type == "calibration"))
        pipeline.add([recordings["overview"]])
        if joined:
            pipeline.note(plan)
        for name in cells:
            pipeline.add([recordings[name]])
        assert pipeline.solution is not None
        return records, recordings, pipeline.solution

    def transforms(solution):
        return {p.acquisition_id: np.array(p.pixel_to_specimen) for p in solution.placements}

    def seams(placed):
        """How far a cell's pixels near a neighbour land from where they should, in the neighbour's pixels."""

        def lands(a, b, point):
            return (np.linalg.inv(np.vstack([a, [0, 0, 1]])) @ np.vstack([b, [0, 0, 1]]) @ [*point, 1])[:2]

        pairs = [((r, c), (r, c + 1), (40, 256)) for r in range(3) for c in range(2)]
        pairs += [((r, c), (r + 1, c), (256, 40)) for r in range(2) for c in range(3)]
        found = []
        for (r0, c0), (r1, c1), point in pairs:
            a, b = f"cell-{r0}-{c0}", f"cell-{r1}-{c1}"
            if blank in (a, b):
                continue  # nothing there to show a seam
            wrong = lands(placed[a], placed[b], point) - lands(made.transforms[a], made.transforms[b], point)
            found.append(np.hypot(*wrong))
        return np.array(found)

    _, _, alone = run(joined=False)
    assert seams(transforms(alone)).max() > 1  # pixels: the overview alone is not enough

    records, recordings, solution = run(joined=True)
    placed = transforms(solution)
    joins = {(m.parent_id, m.child_id) for m in records if isinstance(m, Match) and m.parent_id != "overview"}
    assert len(joins) == 8  # every pair of neighbours, across and down, but none with the blank cell
    assert not [m for m in records if isinstance(m, Match) and blank in (m.parent_id, m.child_id)]
    assert seams(placed).max() < 0.1
    guess = next(p for p in solution.placements if p.acquisition_id == blank)
    off = np.hypot(*(np.array(guess.position) - made.centres[blank]))
    assert guess.support == "predicted" and off < 3 * np.sqrt(np.array(guess.absolute)[0, 0])

    # Joined from the raw files, here the simulated pictures. The blank cell goes in too, where it was put.
    import tifffile

    from gloptem import pipeline as joining

    def raw(a, session, watched, detector):
        return None if a.id == "cell-2-2" else recordings[a.id].images[detector]()

    monkeypatch.setattr(joining, "raw_image", raw)
    stitched = joining.stitch_grid([*made.records, plan, *records], tmp_path / "True", [])
    assert not isinstance(stitched, str)
    assert (stitched.used, stitched.total, stitched.missing) == (8, 9, ("cell-2-2",))
    joined = tifffile.imread(stitched.file)
    rows, columns = joined.shape
    assert stitched.shape == (columns, rows)
    span = 512 * (3 - 2 * 0.15)  # three cells sharing two strips; the cells are turned a little on the map
    assert rows == pytest.approx(span, abs=100) and columns == pytest.approx(span, abs=100)
    assert not np.isnan(joined[rows // 4 : rows // 2, columns // 4 : columns // 2]).any()
    assert np.isnan(joined[-20:, -20:]).all()  # where the cell left out would be
    bottom_left, top_left, top_right, _ = np.array(stitched.corners)
    assert top_right[0] - top_left[0] == pytest.approx(columns * plan.field_of_view / plan.pixels)
    assert top_left[1] - bottom_left[1] == pytest.approx(rows * plan.field_of_view / plan.pixels)  # y is up
    assert stitched.picture.read_bytes().startswith(b"\x89PNG")


def test_a_grid_taken_where_progress_says_stays_on_its_plan_and_cells_too_far_off_are_flagged(tmp_path):
    """Each stage move lands up to tens of nanometres off, and the specimen drifts.

    Aimed at the plan, the errors add up until cells no longer overlap. Aimed where `progress` says, from the
    latest cell, each is only one move's error away. Either way, a cell further off than half the strip it
    should share is flagged.
    """
    from gloptem.geometry.grid import plan_grid, progress
    from gloptem.simulate.lamella import STAGE_TO_LAB, Truth

    truth = Truth(backlash=30e-9, drift=(0.2e-9, -0.1e-9))
    overview = Shot("overview", 0, 4e-6, (0.0, 0.0), 256)
    alone = simulate([overview], np.random.default_rng(3), truth)
    wide = next(r for r in alone.records if isinstance(r, Acquisition))
    plan = plan_grid(wide, 3, 3, 0.15, 512, 2e-6, "test", region=(0.2, 0.2, 0.6, 0.6))
    wanted = [
        alone.transforms["overview"] @ [*c.centre, 1] for c in plan.cells
    ]  # the map is the specimen here
    limit = plan.overlap * plan.field_of_view / 2

    def run(guided: bool):
        shots, published, made = [overview], [], alone
        pipeline = Pipeline(tmp_path / str(guided), published.append)
        pipeline.note(next(r for r in made.records if r.type == "calibration"))
        overview_image = render(made.transforms["overview"], 256, 1, np.random.default_rng(8), 1.0)
        pipeline.add([Recording(wide, {"HAADF": lambda: overview_image})])
        pipeline.note(plan)
        for k, cell in enumerate(plan.cells):
            aim = tuple(wanted[k])
            if guided:
                cells = progress([*made.records, plan, *published])
                assert cells is not None and cells.stage_from == (shots[-1].name if k else "overview")
                stage = next(c.stage for c in cells.cells if (c.row, c.column) == (cell.row, cell.column))
                aim = tuple(-(STAGE_TO_LAB @ np.array(stage)))  # how the simulated operator sets the stage
            shots.append(Shot(f"cell-{cell.row}-{cell.column}", 2 + k, plan.field_of_view, aim, 512))
            made = simulate(shots, np.random.default_rng(3), truth)
            a = next(r for r in made.records if isinstance(r, Acquisition) and r.id == shots[-1].name)
            image = render(made.transforms[a.id], 512, 1, np.random.default_rng(len(a.id)), 0.15)
            pipeline.add([Recording(a, {"HAADF": lambda image=image: image})])
        off = np.array(
            [np.hypot(*(made.centres[s.name] - w)) for s, w in zip(shots[1:], wanted, strict=True)]
        )
        cells = progress([*made.records, plan, *published])
        assert cells is not None
        return off, [c.state for c in cells.cells]

    plain, plain_states = run(guided=False)
    guided, guided_states = run(guided=True)
    assert plain.max() > 2 * limit and guided.max() < 1.2 * limit
    for off, states in ((plain, plain_states), (guided, guided_states)):
        assert [s == "off" for s in states] == list(off > limit)  # none of these is within 5 nm of the limit
        assert all(s in ("joined", "off") for s in states)  # each cell was found and matched with a neighbour


class GridScope:
    """A simulated microscope for a grid run: each move lands up to tens of nanometres off, and it drifts."""

    def __init__(self, overview, truth, first, fail_at: int | None = None, wander=(0.0, 0.0)):
        from gloptem.simulate.lamella import STAGE_TO_LAB

        self.overview, self.truth, self.made = overview, truth, first
        self.shots = [overview]
        self.at = self.start = (first_image(first).stage.x, first_image(first).stage.y)
        self.moves: list[tuple[float, float]] = []
        self.fail_at, self.field, self.wander = fail_at, 0.0, wander
        self.to_lab = STAGE_TO_LAB

    def read(self):
        return StateSample(
            time=NOW,
            stage=StagePosition(x=self.at[0], y=self.at[1]),
            optics=Optics(),
            scan_field_of_view=self.field,
            optical_mode="Stem",
        )

    def move(self, x, y):
        self.at = (x, y)
        self.moves.append((x, y))

    def take(self, pixels, dwell, name):
        if self.fail_at is not None and len(self.shots) == self.fail_at:
            raise RuntimeError("Acquisition cancelled")
        aim = tuple(-(self.to_lab @ np.array(self.at)) + self.wander)  # where the stage reading puts the view
        self.shots.append(Shot(name, 2 + len(self.shots), self.field, aim, pixels))
        self.made = simulate(self.shots, np.random.default_rng(3), self.truth)
        a = next(r for r in self.made.records if isinstance(r, Acquisition) and r.id == name)
        image = render(self.made.transforms[a.id], pixels, 1, np.random.default_rng(len(name)), 0.15)
        return image, a.model_copy(update={"name": name, "route": "capture"})


def first_image(made):
    return next(r for r in made.records if isinstance(r, Acquisition))


def grid_run(tmp_path, fail_at=None, field=None, stop_after=None, backlash=10e-9, wander=(0.0, 0.0)):
    """A 3 x 3 grid taken by `run_grid`, with the files it saves read back as a watcher would."""
    from gloptem.capture.readers import read
    from gloptem.geometry.grid import plan_grid
    from gloptem.pipeline import Scope, run_grid
    from gloptem.simulate.lamella import Truth

    truth = Truth(backlash=backlash, drift=(0.2e-9, -0.1e-9))
    overview = Shot("overview", 0, 4e-6, (0.0, 0.0), 256)
    alone = simulate([overview], np.random.default_rng(3), truth)
    wide = first_image(alone)
    plan = plan_grid(wide, 3, 3, 0.15, 512, 2e-6, "test", region=(0.2, 0.2, 0.6, 0.6))
    published: list = []
    pipeline = Pipeline(tmp_path / "session", published.append)
    pipeline.note(next(r for r in alone.records if r.type == "calibration"))
    overview_image = render(alone.transforms["overview"], 256, 1, np.random.default_rng(8), 1.0)
    pipeline.add([Recording(wide, {"HAADF": lambda: overview_image})])
    pipeline.note(plan)
    scope = GridScope(overview, truth, alone, fail_at, wander)
    scope.field = plan.field_of_view if field is None else field
    folder, seen, notes, states = tmp_path / "watched", set(), [], []
    stop = threading.Event()

    def records():
        for path in sorted(folder.glob("*.tif")) if folder.is_dir() else []:
            if path not in seen:
                seen.add(path)
                pipeline.add(read(path))
                if stop_after is not None and len(seen) == stop_after:
                    stop.set()
        fixed = [r for r in alone.records if not isinstance(r, Acquisition)]
        return [*fixed, plan, *published]

    s = Scope(read=scope.read, move=scope.move, take=scope.take)
    ended = run_grid(records, s, folder, lambda *a, **k: notes.append(a), stop, states.append, poll=0.0)
    return ended, scope, records(), plan, notes, states


def test_a_grid_run_takes_every_cell_where_progress_says_and_puts_the_stage_back(tmp_path):
    from gloptem.geometry.grid import progress

    ended, scope, records, plan, notes, states = grid_run(tmp_path)
    assert ended == "Every cell is taken."
    cells = progress(records)
    assert cells is not None and [c.state for c in cells.cells] == ["joined"] * 9
    assert len(scope.moves) == 10 and scope.moves[-1] == scope.start
    taken = [r for r in records if isinstance(r, Acquisition) and r.route == "capture"]
    assert len(taken) == 9 and all(r.state_match == "embedded" and r.id.startswith("file-") for r in taken)
    assert states[-1].running is False and states[-1].done == 9
    assert notes[0][1].startswith("Grid run started: 9 of 9") and notes[-1][1] == "Grid run ended"


def test_a_cell_too_far_off_ends_the_run_so_a_person_decides(tmp_path):
    """With 30 nm moves, as in the guided run above, one cell lands beyond half the overlap."""
    ended, scope, records, *_ = grid_run(tmp_path, backlash=30e-9)
    assert "more than half the overlap, so the run stopped" in ended
    assert len(scope.shots) < 10 and scope.moves[-1] == scope.start


def test_a_cell_that_lands_on_another_cell_ends_the_run_instead_of_aiming_blind(tmp_path):
    """As when every cell was given the wrong calibration on the microscope, and none was counted."""
    ended, scope, *_ = grid_run(tmp_path, wander=(1.0e-6, 0.0))  # most of a cell along
    assert "was placed, but not on Row 1, column 1, so the run stopped" in ended
    assert len(scope.shots) == 2 and scope.moves[-1] == scope.start


def test_a_grid_run_refuses_a_field_of_view_other_than_planned_and_moves_nothing(tmp_path):
    ended, scope, *_ = grid_run(tmp_path, field=5.72e-6)
    assert ended.startswith("Set the field of view") and scope.moves == []


def test_a_cancelled_scan_ends_the_run_without_retrying_and_the_stage_goes_back(tmp_path):
    ended, scope, records, *_ = grid_run(tmp_path, fail_at=3)
    assert "Acquisition cancelled" in ended
    assert len(scope.shots) == 3  # the overview and two cells; the third was not tried again
    assert scope.moves[-1] == scope.start


def test_stop_ends_the_run_after_the_cell_under_way(tmp_path):
    ended, scope, records, *_ = grid_run(tmp_path, stop_after=2)
    assert ended == "Stopped." and len(scope.shots) == 3
    assert scope.moves[-1] == scope.start
