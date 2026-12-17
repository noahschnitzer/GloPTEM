"""The only file that imports AutoScript. It never assigns to a microscope property.

It reads state. For a grid run that a person started, it also moves the stage in x and y and takes STEM images
(`move_stage`, `take_stem_image`). Nothing else changes the microscope.

Call names follow docs/autoscript.md (client 1.17); the move and capture, client 1.19's source and tests.
Not yet run on our microscope.
"""

import time
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import numpy as np

from gloptem.core.models import Acquisition, Optics, StagePosition, StateSample

PATHS = {
    "stage": "specimen.stage.position",
    "stage_moving": "specimen.stage.is_moving",
    "scan_field_of_view": "optics.scan_field_of_view",
    "scan_rotation": "optics.scan_rotation",
    "optical_mode": "optics.optical_mode",
    "projector_mode": "optics.projector_mode",
    "beam_blanked": "optics.blanker.is_beam_blanked",
    "defocus": "optics.focusing.stem.objective.defocus",  # plus the part in CONDENSER_DEFOCUS
    "stigmator": "optics.stigmators.condenser_stigmator",
    "convergence_angle": "optics.convergence_angle",
    "beam_shift": "optics.deflectors.beam_shift",
    "spot_size": "optics.spot_size_index",
    "high_tension": "source.acceleration_voltage.value",
}

# The STEM defocus on the microscope's screen is the sum of both parts. Either alone is misleading.
CONDENSER_DEFOCUS = "optics.focusing.stem.intensity.defocus"

# Read once, to find out what this microscope offers.
DETAILS = {
    "system": "service.system.name",
    "system_version": "service.system.version",
    "autoscript_server": "service.autoscript.server.version",
    "autoscript_client": "service.autoscript.client.version",
    "is_simulator": "service.autoscript.server.is_offline",
    "objective_lens_mode": "optics.objective_lens_mode",
    "piezo_stage_enabled": "specimen.piezo_stage.is_enabled",
    "scanning_detectors": "detectors.scanning_detectors",
    "cameras": "detectors.camera_detectors",
}


@contextmanager
def connect(host: str, port: int = 7521):
    from autoscript_tem_microscope_client import TemMicroscopeClient  # pyright: ignore[reportMissingImports]

    microscope = TemMicroscopeClient()
    microscope.connect(host, port)
    try:
        yield microscope
    finally:
        microscope.disconnect()


def read_state(microscope: Any) -> StateSample:
    """Read each value separately, so that one unavailable in this mode does not hide the rest."""
    time = datetime.now(UTC)
    values: dict[str, Any] = {}
    unavailable: dict[str, str] = {}
    for name, path in PATHS.items():
        try:
            value = _get(microscope, path)
            if name == "stage":
                value = StagePosition(x=value.x, y=value.y, z=value.z, alpha=value.a, beta=value.b)
            elif name == "defocus":
                value += _get(microscope, CONDENSER_DEFOCUS)
            elif name in ("beam_shift", "stigmator"):
                value = (value.x, value.y)
            elif name in ("optical_mode", "projector_mode"):
                value = str(value)
            values[name] = value
        except Exception as e:
            values[name] = None
            unavailable[name] = f"{type(e).__name__}: {e}"
    return StateSample(
        time=time,
        stage=values["stage"] or StagePosition(),
        optics=Optics(**{k: values[k] for k in Optics.model_fields if k in values}),
        unavailable=unavailable,
        **{k: v for k, v in values.items() if k in StateSample.model_fields and k != "stage"},
    )


def describe(microscope: Any) -> dict[str, str]:
    """What this microscope and its software are, as text. Anything that cannot be read says why."""
    found = {}
    for name, path in DETAILS.items():
        try:
            found[name] = str(_get(microscope, path))
        except Exception as e:
            found[name] = f"not available ({type(e).__name__}: {e})"
    try:
        found["holder"] = str(microscope.specimen.stage.get_holder_type())
    except Exception as e:
        found["holder"] = f"not available ({type(e).__name__}: {e})"
    return found


MOVE_TIMEOUT = 60.0  # seconds for the stage to come to rest after a move
SETTLE = 1.0  # seconds more before scanning, so the image is not smeared by the last of the move


def move_stage(
    microscope: Any,
    x: float,
    y: float,
    timeout: float = MOVE_TIMEOUT,
    settle: float = SETTLE,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> None:
    """Move the stage to x and y, metres, and wait until it is at rest. z and the tilts are not touched.

    Client 1.19 makes a StagePosition with only x and y set from a tuple of two, and its own tests show that
    the other axes stay where they were. Not the `_safe` moves: those set the tilt to zero first.
    """
    stage = microscope.specimen.stage
    stage.absolute_move((float(x), float(y)))
    began = clock()
    while stage.is_moving:
        if clock() - began > timeout:
            raise TimeoutError(f"The stage was still moving {timeout:.0f} s after the move")
        sleep(0.1)
    sleep(settle)


def take_stem_image(
    microscope: Any, detector: str, pixels: int, dwell: float, name: str
) -> tuple[np.ndarray, Acquisition]:
    """One STEM image of the whole field of view, with what was read just before it.

    The call waits until the scan is finished. If the operator cancels it, it raises; never take it again.
    The record's id is a placeholder: the file saved from it gives the real one.
    """
    if str(_get(microscope, "optics.optical_mode")) != "Stem":
        raise RuntimeError("The microscope is not in STEM mode")
    before = read_state(microscope)
    if before.scan_field_of_view is None:
        raise RuntimeError(f"Cannot read the field of view: {before.unavailable.get('scan_field_of_view')}")
    start = datetime.now(UTC)
    image = microscope.acquisition.acquire_stem_image(detector, int(pixels), float(dwell))
    end = datetime.now(UTC)
    data = np.asarray(image.data)
    stage = before.stage
    try:  # where the image itself says it was taken, if it says; any part of the metadata can be None
        at = image.metadata.stage_settings.stage_position
        if at.x is not None and at.y is not None:
            stage = StagePosition(x=at.x, y=at.y, z=at.z, alpha=at.a, beta=at.b)
    except Exception:
        pass
    size = before.scan_field_of_view / int(pixels)  # `pixels` is across the full field
    acquisition = Acquisition(
        name=name,
        modality="stem_image",
        # AutoScript drives the Velox scan on the same stage, so its images take Velox's calibration. Labelled
        # otherwise they had none, landed 650 um away and mirrored, and matched nothing (2026-12-16, Au). As
        # "Velox", five of them matched the Velox overview.
        scan_system="Velox",
        route="capture",
        time_start=start,
        time_end=end,
        shape=(int(data.shape[1]), int(data.shape[0])),
        pixel_size=(size, size),
        scan_rotation=before.scan_rotation,
        dwell_time=float(dwell),
        stage=stage,
        optics=before.optics,
        state_match="embedded",
    )
    return data, acquisition


def _get(microscope: Any, path: str) -> Any:
    value = microscope
    for part in path.split("."):
        value = getattr(value, part)
    return value
