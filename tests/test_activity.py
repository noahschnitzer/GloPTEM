"""The log: what the records tell, what is kept beside them, and what the browser is sent."""

import asyncio
import json
from datetime import UTC, datetime, timedelta

from tests.test_past import finished, save
from tests.test_records import EXAMPLE, records  # noqa: F401  (fixture)
from tests.test_setup import launcher

from gloptem.core import activity, bundle
from gloptem.core.activity import ActivityLog, comparison
from gloptem.core.models import (
    Acquisition,
    Correlation,
    Event,
    ImageDecision,
    Match,
    MatchDecision,
    Optics,
    Placement,
    Session,
    Solution,
    StagePosition,
    StateSample,
    Surface,
)
from gloptem.core.store import Store

START = datetime(2027, 1, 20, 10, 0, tzinfo=UTC)
FLAT = ((1.0, 0.0), (0.0, 1.0))


def image(name):
    return Acquisition(
        id=name,
        name=name.upper(),
        modality="stem_image",
        scan_system="Velox",
        route="watched",
        time_start=START,
        shape=(100, 100),
        pixel_size=(1e-8, 1e-8),
        stage=StagePosition(),
        optics=Optics(),
        state_match="embedded",
    )


def match(child, parent, **more):
    return Match(
        parent_id=parent,
        child_id=child,
        child_to_parent=((1, 0, 0), (0, 1, 0)),
        covariance=FLAT,
        **{"method": "correlation", **more},
    )


def solution(version, **places):
    return Solution(
        version=version,
        reference_id="a",
        surface=Surface(),
        match_ids=(),
        placements=tuple(
            Placement(
                acquisition_id=i,
                position=p,
                pixel_to_specimen=None,
                stage_position=None,
                stage_pixel_to_specimen=None,
                support="predicted",
                absolute=FLAT,
            )
            for i, p in places.items()
        ),
    )


def told(*saved, log=None):
    log = log or ActivityLog()
    log.ask()
    log.prepare(saved)
    return [(e.kind, e.text, e.detail) for e in log.entries()]


def test_records_are_put_into_words():
    m, by_hand, region = (
        match("b", "a"),
        match("c", "a", method="manual"),
        match("d", "a", id="region-d", method="manual"),
    )
    lines = told(
        Session(name="L1", operator="F", specimen=""),
        *map(image, "abcd"),
        m,
        by_hand,
        region,
        MatchDecision(match_id=m.id, accepted=False, author="F"),
        ImageDecision(acquisition_ids=("b",), removed=True, author="F", reason="blurred"),
        ImageDecision(acquisition_ids=("b", "c"), group="edge", author="F"),
    )
    assert lines[0] == ("program", "Session L1 created", "operator F")
    assert lines[1] == ("file", "A added", "STEM image, 1 µm wide, taken 2027-01-20 10:00:00")
    assert [t for _, t, _ in lines[5:]] == [
        "B matched to A",
        "C placed by hand on A",
        "D placed on A",
        "F rejected the match of B to A",
        "F removed B",
        "F grouped 2 images as edge",
    ]
    assert lines[9][2] == "blurred"


def test_a_solution_is_told_only_if_it_changed_the_map():
    lines = told(
        image("a"),
        image("b"),
        solution(1, a=(0.0, 0.0)),
        solution(2, a=(0.0, 0.0), b=(1e-6, 0.0)),  # a new image has not moved
        solution(3, a=(0.0, 0.0), b=(1e-6, 1e-10)),
        solution(4, a=(0.0, 0.0), b=(1e-6, 2e-7)),
    )
    assert [line[1:] for line in lines[2:]] == [
        ("A is now the reference image", "positions are measured from it"),
        ("B moved on the map", "by 200 nm"),
    ]


def test_a_microscope_reading_is_told_once_it_has_settled():
    def reading(n, x=0.0, defocus=0.0, moving=False):
        stage = StagePosition(x=x, y=0.0, z=0.0)
        when = START + timedelta(seconds=n)
        return StateSample(time=when, stage=stage, stage_moving=moving, optics=Optics(defocus=defocus))

    lines = told(
        reading(0),
        reading(1),
        reading(2, 1e-6, moving=True),
        reading(3, 2e-6),
        reading(4, 2e-6 + 1e-9),
        reading(5, 2e-6, -5e-9),
        reading(6, 2e-6, -2e-8),
        reading(7, 2e-6, -2e-8),
        reading(8, 2e-6, -2e-8),
        Event(time=START, kind="error", source="detected", detail="Broken"),
    )
    assert [t for k, t, _ in lines if k == "microscope"] == [
        "Microscope readings started",
        "Stage moved to x 2.00, y 0.00, z 0.00 µm",
        "Defocus set to -20.0 nm",
    ]
    assert ("problem", "Broken", "") in lines


def test_what_no_record_tells_is_kept_and_a_match_is_told_once(tmp_path):
    Store(tmp_path, create=True).close()
    log = ActivityLog(tmp_path)
    log.add(**comparison(Correlation("B ↔ A", "Finished", 1, 1, 0.9, 1.2, "Accepted"), ["b", "a"]))
    log.add(**comparison(Correlation("C ↔ A", "Finished", 1, 1, 0.2, 0.5, "too little in common")))
    with (tmp_path / activity.FILE).open("a") as f:
        f.write('{"time": "2027-')  # cut short by a crash
    lines = told(image("a"), image("b"), match("b", "a"), log=ActivityLog(tmp_path))
    assert [line for line in lines if line[0] == "match"] == [
        ("match", "B matched to A", "peak 0.900, 1.2 s"),
        ("match", "C not matched with A", "too little in common, peak 0.200, 0.5 s"),
    ]


def test_what_is_saved_while_the_story_is_prepared_is_not_lost():
    log = ActivityLog()
    log.follow(image("a"))  # nobody has asked, so it will be among the saved records
    log.ask()
    log.follow(image("b"))
    log.prepare([image("a")])
    log.follow(image("c"))
    assert [e.text for e in log.entries()] == ["A added", "B added", "C added"]


def test_the_log_travels_with_an_export(tmp_path):
    Store(tmp_path / "s", create=True).close()
    ActivityLog(tmp_path / "s").add("program", "Something")
    (tmp_path / "data").mkdir()
    saved = bundle.save_beside(
        [Session(name="L", operator="", specimen="")], tmp_path / "data", tmp_path / "s"
    )
    bundle.unpack(saved, tmp_path / "t")
    assert [e.text for e in ActivityLog(tmp_path / "t")._own] == ["Something"]


def test_a_live_session_is_logged_and_still_is_when_reopened(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    save(raw / "a.emd", "a")
    body = {"name": "Night", "watch": [str(raw)], "include_existing": True}

    async def run():
        async with launcher(tmp_path / "sessions") as (_, api), asyncio.timeout(40):
            live = await api("setup/start", body)
            await finished(api)
            log = await api("log")
            texts = [e["text"] for e in log["entries"]]
            assert texts[0] == "Session Night created" and "Session opened" in texts and "a added" in texts
            assert f"Following {raw}" in texts and log["total"] == len(texts)
            more = f"log?key={log['key']}&after={log['total']}"
            assert (await api(more))["entries"] == []
            decision = {"type": "image_decision", "acquisition_ids": ["velox-a"], "group": "g", "author": "F"}
            await api("decisions", decision)
            new = (await api(more))["entries"]
            assert [e["text"] for e in new] == ["F grouped a as g"] and new[0]["about"] == ["velox-a"]
            again = await api("log?key=other&after=5")  # a page left open from an earlier run
            assert len(again["entries"]) == log["total"] + 1
            await api("setup/stop?session_key=" + live["key"], {})
            await api("setup/start", {"name": "Night", "mode": "view"})
            texts = [e["text"] for e in (await api("log"))["entries"]]
            assert texts[-2:] == ["Session closed", "Saved session opened"] and "F grouped a as g" in texts

    asyncio.run(run())


def test_only_a_session_folder_is_written_to(tmp_path):
    ActivityLog(tmp_path).add("program", "x")  # as for `gloptem demo`, which plays from the examples
    assert list(tmp_path.iterdir()) == []


def test_the_example_session_can_be_told(records):  # noqa: F811
    log = ActivityLog()
    log.ask()
    log.prepare(records)
    assert len(log.entries()) > 10 and json.dumps([e.text for e in log.entries()])
