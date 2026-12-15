"""Log the microscope's state about once a second, for as long as the session lasts.

Every reading is kept. Time without readings is recorded as a gap, never filled in. Only reads.
"""

import threading
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from typing import Any

import numpy as np

from gloptem.core.models import AnyRecord, Event, StateSample
from gloptem.microscope.autoscript import PATHS, read_state

TILT_CHANGE = np.radians(0.05)
LATE = 3.0  # intervals without a reading that count as a gap


class StateLog:
    """Run `run` in its own thread. It reconnects by itself, so a lost connection never ends the session."""

    def __init__(
        self,
        connect: Callable[[], AbstractContextManager[Any]],
        publish: Callable[[AnyRecord], None],
        interval: float = 1.0,
        retry: float = 5.0,
    ):
        self._connect, self._publish = connect, publish
        self._interval, self._retry = interval, retry
        self._last: StateSample | None = None
        self._settled: StateSample | None = None  # the last reading with the stage at rest
        self._broken = ""  # why there are no readings now; empty while there are
        self.samples: list[StateSample] = []  # added to only here; others may read it

    def run(self, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                with self._connect() as microscope:
                    while not stop.is_set():
                        began = time.monotonic()
                        self._read(microscope)
                        stop.wait(max(0.0, self._interval - (time.monotonic() - began)))
            except Exception as e:  # AutoScript has many errors, and none may end the log
                reason = f"{type(e).__name__}: {e}"
                if not self._broken:
                    self._gap(f"No readings from the microscope. {reason}")
                self._broken = reason
                stop.wait(self._retry)

    def _read(self, microscope: Any) -> None:
        sample = read_state(microscope)
        if len(sample.unavailable) == len(PATHS):
            raise ConnectionError(next(iter(sample.unavailable.values())))
        if self._last is not None:
            missed = (sample.time - self._last.time).total_seconds()
            if self._broken:
                self._gap(f"Readings are back after {missed:.0f} s")
            elif missed > LATE * self._interval:
                self._gap(f"No readings for {missed:.0f} s, probably while a scan was running")
        self._broken = ""
        self._last = sample
        self.samples.append(sample)
        self._publish(sample)
        self._notice_tilt(sample)

    def _notice_tilt(self, now: StateSample) -> None:
        if now.stage_moving or now.stage.alpha is None:
            return
        before, self._settled = self._settled, now
        if before is None:
            return
        changes = []
        for axis in ("alpha", "beta"):
            old, new = getattr(before.stage, axis), getattr(now.stage, axis)
            if old is not None and new is not None and abs(new - old) > TILT_CHANGE:
                changes.append(f"{axis} {np.degrees(old):.2f} to {np.degrees(new):.2f} degrees")
        if changes:
            self._publish(Event(time=now.time, kind="tilt", source="detected", detail=", ".join(changes)))
        elif self._drifting(before, now):
            self._settled = before  # so that a tilt made in tiny steps is still noticed

    @staticmethod
    def _drifting(before: StateSample, now: StateSample) -> bool:
        pairs = [(getattr(before.stage, a), getattr(now.stage, a)) for a in ("alpha", "beta")]
        return any(a is not None and b is not None and a != b for a, b in pairs)

    def _gap(self, detail: str) -> None:
        self._publish(Event(time=datetime.now(UTC), kind="gap", source="detected", detail=detail))
