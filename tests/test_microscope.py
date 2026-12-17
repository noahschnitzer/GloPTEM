import threading
from contextlib import contextmanager
from types import SimpleNamespace as NS

import pytest

from gloptem.microscope.autoscript import describe, read_state
from gloptem.microscope.monitor import StateLog


class Optics:
    optical_mode = "Stem"
    projector_mode = "Diffraction"
    scan_field_of_view = 1e-7
    scan_rotation = 0.1
    spot_size_index = 6
    blanker = NS(is_beam_blanked=False)
    deflectors = NS(beam_shift=NS(x=1e-9, y=-2e-9))
    focusing = NS(stem=NS(objective=NS(defocus=-5e-9), intensity=NS(defocus=2e-9)))
    stigmators = NS(condenser_stigmator=NS(x=0.1, y=-0.2))

    @property
    def convergence_angle(self):
        raise RuntimeError("not available in this mode")


def test_one_unavailable_value_does_not_hide_the_rest():
    stage = NS(position=NS(x=1e-6, y=2e-6, z=0.0, a=0.05, b=None), is_moving=False)
    microscope = NS(
        specimen=NS(stage=stage), optics=Optics(), source=NS(acceleration_voltage=NS(value=300e3))
    )
    state = read_state(microscope)
    assert state.stage.alpha == 0.05 and state.stage.beta is None
    assert state.optics.beam_shift == (1e-9, -2e-9)
    assert state.optics.defocus == pytest.approx(-3e-9)  # both parts, as on the microscope's screen
    assert state.optics.stigmator == (0.1, -0.2)
    assert state.optics.convergence_angle is None
    assert state.unavailable == {"convergence_angle": "RuntimeError: not available in this mode"}


def test_nothing_readable_still_gives_a_record():
    assert len(read_state(NS()).unavailable) == 13


def test_half_a_defocus_is_not_reported():
    optics = NS(focusing=NS(stem=NS(objective=NS(defocus=-5e-9))))
    state = read_state(NS(optics=optics))
    assert state.optics.defocus is None and "defocus" in state.unavailable


def test_describing_a_microscope_never_fails():
    found = describe(NS(service=NS(system=NS(name="Spectra"))))
    assert found["system"] == "Spectra" and found["holder"].startswith("not available")


def fake(alpha, moving=False):
    stage = NS(position=NS(x=1e-6, y=2e-6, z=0.0, a=alpha, b=None), is_moving=moving)
    return NS(specimen=NS(stage=stage), optics=Optics(), source=NS(acceleration_voltage=NS(value=300e3)))


def log_of(*connections):
    """What is logged when each connection gives these microscopes in turn, then fails."""
    stop, records = threading.Event(), []
    remaining = iter(connections)
    closed = []

    @contextmanager
    def connect():
        states = next(remaining, None)
        if states is None:
            stop.set()
            raise ConnectionError("switched off")
        if isinstance(states, Exception):
            raise states
        turn = iter(states)

        class Microscope:
            def __getattr__(self, name):
                if name == "specimen":
                    self.now = next(turn, NS())  # an empty microscope: every reading fails
                return getattr(self.now, name)

        try:
            yield Microscope()
        finally:
            closed.append(True)

    log = StateLog(connect, records.append, interval=0.001, retry=0.001)
    log.run(stop)
    return log, records, closed


def events(records, kind):
    return [r.detail for r in records if r.type == "event" and r.kind == kind]


def test_the_log_keeps_every_reading_and_reconnects(monkeypatch):
    monkeypatch.setattr("gloptem.microscope.monitor.read_state", lambda m: read_state(m.specimen and m.now))
    log, records, closed = log_of([fake(0.0)] * 3, OSError("busy"), OSError("busy"), [fake(0.0)] * 2)
    assert len(log.samples) == 5 == sum(r.type == "state" for r in records)
    gaps = events(records, "gap")
    assert len(gaps) == 3  # stopped, back, stopped again; not one for each failed attempt
    assert "No readings" in gaps[0] and "back after" in gaps[1]
    assert len(closed) == 2  # every connection that opened was closed


def test_tilts_are_noticed_once_the_stage_rests(monkeypatch):
    monkeypatch.setattr("gloptem.microscope.monitor.read_state", lambda m: read_state(m.specimen and m.now))
    noise = 1e-5
    states = [fake(0.0), fake(noise), fake(0.04, True), fake(0.07, True), fake(0.0873), fake(0.0873 + noise)]
    _, records, _ = log_of(states)
    assert events(records, "tilt") == ["alpha 0.00 to 5.00 degrees"]


def test_a_long_silence_is_recorded_as_a_gap(monkeypatch):
    import time

    waits = iter([0, 0.05, 0])

    def slow(microscope):
        time.sleep(next(waits, 0))
        return read_state(microscope.specimen and microscope.now)

    monkeypatch.setattr("gloptem.microscope.monitor.read_state", slow)
    _, records, _ = log_of([fake(0.0)] * 3)
    assert any("scan was running" in g for g in events(records, "gap"))


class Stage:
    """Records the moves it is asked for, and is still moving for the first few looks after each."""

    def __init__(self, looks_moving=2, fails=False):
        self.position = NS(x=1e-6, y=2e-6, z=3e-7, a=0.2, b=None)
        self.moves, self.looks, self.left, self.fails = [], looks_moving, 0, fails

    def absolute_move(self, position):
        if self.fails:
            raise RuntimeError("Stage limit reached")
        self.moves.append(position)
        self.left = self.looks

    @property
    def is_moving(self):
        self.left -= 1
        return self.left >= 0


def test_a_stage_move_sets_only_x_and_y_and_waits_until_it_is_at_rest():
    from gloptem.microscope.autoscript import move_stage

    stage, waits = Stage(), []
    move_stage(NS(specimen=NS(stage=stage)), 4e-6, -5e-6, settle=0.5, sleep=waits.append)
    assert stage.moves == [(4e-6, -5e-6)]  # a tuple of two: the client moves x and y alone
    assert waits == [0.1, 0.1, 0.5]


def test_a_stage_that_does_not_come_to_rest_or_refuses_is_an_error():
    from gloptem.microscope.autoscript import move_stage

    times = iter(range(0, 1000, 10))
    with pytest.raises(TimeoutError):
        move_stage(
            NS(specimen=NS(stage=Stage(10**6))),
            0,
            0,
            timeout=60,
            sleep=lambda s: None,
            clock=lambda: next(times),
        )
    with pytest.raises(RuntimeError, match="limit"):
        move_stage(NS(specimen=NS(stage=Stage(fails=True))), 0, 0, sleep=lambda s: None)


class Acquiring:
    def __init__(self, metadata):
        self.calls, self.metadata = [], metadata

    def acquire_stem_image(self, detector, size, dwell):
        self.calls.append((detector, size, dwell))
        return NS(data=[[0.0] * size] * (size // 2), metadata=self.metadata)


def scope(metadata, mode="Stem"):
    optics = Optics()
    optics.optical_mode = mode
    stage = NS(position=NS(x=1e-6, y=2e-6, z=0.0, a=0.05, b=None), is_moving=False)
    return NS(
        specimen=NS(stage=stage), optics=optics, source=NS(acceleration_voltage=NS(value=300e3)),
        acquisition=Acquiring(metadata),
    )  # fmt: skip


def test_a_stem_image_comes_with_where_it_was_taken():
    from gloptem.microscope.autoscript import take_stem_image

    at = NS(x=5e-6, y=6e-6, z=0.0, a=0.05, b=None)
    microscope = scope(NS(stage_settings=NS(stage_position=at)))
    data, a = take_stem_image(microscope, "HAADF", 8, 2e-6, "cell")
    assert microscope.acquisition.calls == [("HAADF", 8, 2e-6)]
    assert data.shape == (4, 8) and a.shape == (8, 4)  # columns, rows
    assert a.pixel_size == (1e-7 / 8, 1e-7 / 8)  # the field of view over the pixels across it
    assert (a.stage.x, a.stage.y) == (5e-6, 6e-6) and a.route == "capture" and a.state_match == "embedded"
    assert a.scan_system == "Velox"  # the same scan as Velox's, so the same calibration"
    assert a.scan_rotation == 0.1 and a.optics.beam_shift == (1e-9, -2e-9)


def test_without_stage_metadata_the_reading_before_is_used_and_tem_mode_is_refused():
    from gloptem.microscope.autoscript import take_stem_image

    _, a = take_stem_image(scope(None), "HAADF", 8, 2e-6, "cell")
    assert (a.stage.x, a.stage.y) == (1e-6, 2e-6)
    tem = scope(None, mode="Tem")
    with pytest.raises(RuntimeError, match="STEM"):
        take_stem_image(tem, "HAADF", 8, 2e-6, "cell")
    assert tem.acquisition.calls == []
