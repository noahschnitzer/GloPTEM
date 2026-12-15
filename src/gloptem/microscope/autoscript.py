"""The only file that imports AutoScript. It reads state and never assigns to a microscope property.

Call names follow docs/autoscript.md (client 1.17). Not yet run on our microscope.
"""

from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from gloptem.core.models import Optics, StagePosition, StateSample

PATHS = {
    "stage": "specimen.stage.position",
    "stage_moving": "specimen.stage.is_moving",
    "scan_field_of_view": "optics.scan_field_of_view",
    "scan_rotation": "optics.scan_rotation",
    "optical_mode": "optics.optical_mode",
    "projector_mode": "optics.projector_mode",
    "beam_blanked": "optics.blanker.is_beam_blanked",
    "defocus": "optics.focusing.stem.objective.defocus",
    "convergence_angle": "optics.convergence_angle",
    "beam_shift": "optics.deflectors.beam_shift",
    "spot_size": "optics.spot_size_index",
    "high_tension": "source.acceleration_voltage.value",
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
            value = microscope
            for part in path.split("."):
                value = getattr(value, part)
            if name == "stage":
                value = StagePosition(x=value.x, y=value.y, z=value.z, alpha=value.a, beta=value.b)
            elif name == "beam_shift":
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
