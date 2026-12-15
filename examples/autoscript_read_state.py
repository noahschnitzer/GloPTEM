"""Print the microscope's state once a second. Read-only: changes nothing, takes no images.

    python examples/autoscript_read_state.py --host <scope-ip>

Values that are unavailable in the current mode are shown as null, with the reason on stderr.
Checked against the AutoScript TEM 1.17.0 client; not yet run on our microscope.
"""

import argparse
import json
import sys
import time
from datetime import UTC, datetime

# name -> attribute path on the client. SI units throughout: metres, radians, volts.
PATHS = {
    "stage": "specimen.stage.position",
    "stage_moving": "specimen.stage.is_moving",
    "optical_mode": "optics.optical_mode",
    "projector_mode": "optics.projector_mode",
    "scan_fov_m": "optics.scan_field_of_view",
    "scan_rotation_rad": "optics.scan_rotation",
    "beam_shift_m": "optics.deflectors.beam_shift",
    "image_shift_m": "optics.deflectors.image_shift",
    # The STEM defocus on the microscope's screen is the sum of these two.
    "defocus_stem_objective_m": "optics.focusing.stem.objective.defocus",
    "defocus_stem_condenser_m": "optics.focusing.stem.intensity.defocus",
    "defocus_tem_m": "optics.focusing.tem.defocus",
    "convergence_angle_rad": "optics.convergence_angle",
    "camera_length": "optics.camera_length.value",
    "spot_size": "optics.spot_size_index",
    "voltage_v": "source.acceleration_voltage.value",
    "beam_blanked": "optics.blanker.is_beam_blanked",
}


def plain(value):
    """Turn AutoScript points and stage positions into dicts that can be saved as JSON."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    fields = {k: getattr(value, k) for k in ("x", "y", "z", "a", "b") if hasattr(value, k)}
    return fields or str(value)


def read_state(microscope):
    """Return (state, errors). One unavailable value never hides the others."""
    state = {"time": datetime.now(UTC).isoformat(timespec="milliseconds")}
    errors = {}
    for name, path in PATHS.items():
        try:
            value = microscope
            for part in path.split("."):
                value = getattr(value, part)
            state[name] = plain(value)
        except Exception as e:  # what is readable depends on the mode and the microscope
            state[name] = None
            errors[name] = f"{type(e).__name__}: {e}"
    return state, errors


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, default=7521)
    parser.add_argument("--interval", type=float, default=1.0, help="seconds between readings")
    args = parser.parse_args()

    from autoscript_tem_microscope_client import TemMicroscopeClient

    microscope = TemMicroscopeClient()
    microscope.connect(args.host, args.port)
    reported = set()
    try:
        while True:
            state, errors = read_state(microscope)
            print(json.dumps(state), flush=True)
            for name in errors.keys() - reported:
                print(f"unavailable: {name}: {errors[name]}", file=sys.stderr)
            reported |= errors.keys()
            time.sleep(args.interval)
    except KeyboardInterrupt:
        pass
    finally:
        microscope.disconnect()


if __name__ == "__main__":
    main()
