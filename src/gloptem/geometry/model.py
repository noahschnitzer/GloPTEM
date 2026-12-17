"""Where each pixel of an image lies on the specimen, given what the microscope reported.

    R(alpha, beta) X + T(stage) + d = B b + R(rotation) F p (pixel - centre)

X is a point on the specimen surface, T the calibrated stage movement since the reference overview, d the
motion the stage did not report, b the beam shift, F the flips and p the pixel size. PLAN.md explains it.

Assumed until measured on the microscope: beta turns inside alpha, alpha turns about lab x, and the stage
moves along lab axes whatever the tilt. Drift during a scan is not modelled yet.
"""

from dataclasses import dataclass
from datetime import UTC, datetime

import numpy as np

from gloptem.core.decisions import removed
from gloptem.core.models import Acquisition, AnyRecord, Calibration, Solution, StateSample, Surface

Array = np.ndarray


@dataclass(frozen=True)
class View:
    """One acquisition, reduced to what the geometry needs. Lab frame, metres and radians."""

    id: str
    time: float  # seconds
    centre: Array  # pixel coordinates of the middle of the image
    pixel: Array | None  # 2 x 2, pixels to lab before any correction. None if it has no real-space pixels
    tilt: Array  # 3 x 3 rotation of the holder
    tilt_angles: Array  # alpha, beta
    stage: Array | None  # x, y calibrated to the lab
    beam: Array  # beam shift calibrated to the lab
    rotation: float  # of the scan, with its calibrated offset
    flips: Array  # 2 x 2
    calibrated: bool
    certain_state: bool  # False if the stage was moving, or no reading is close in time


def rotation(angle: float) -> Array:
    c, s = np.cos(angle), np.sin(angle)
    return np.array([[c, -s], [s, c]])


def tilt(alpha: float, beta: float) -> Array:
    ca, sa, cb, sb = np.cos(alpha), np.sin(alpha), np.cos(beta), np.sin(beta)
    about_x = np.array([[1, 0, 0], [0, ca, -sa], [0, sa, ca]])
    about_y = np.array([[cb, 0, sb], [0, 1, 0], [-sb, 0, cb]])
    return about_x @ about_y


def assumed_calibration(scan_system: str) -> Calibration | None:
    """Axis signs to use until the calibration moves are measured, or None if nothing is known for the system.

    Velox: the only signs that put nested images where cross-correlation finds them, on Bi2Se3 (issue #9) and
    on Au (2026-12-16). Without them a stage move goes the wrong way and a turned scan is 180 degrees off.
    The beam shift axes have not been checked.
    """
    if scan_system != "Velox":
        return None
    return Calibration(
        scan_system="Velox",
        measured=False,
        stage_to_lab=((-1, 0), (0, 1)),
        beam_shift_to_lab=((1, 0), (0, 1)),
        scan_rotation_offset=0.0,
        flip_x=False,
        flip_y=True,
        pixel_scale=1.0,
    )


def view(a: Acquisition, calibration: Calibration | None) -> View:
    """Values that were not reported are taken as zero, except the stage position, which stays unknown."""
    c = calibration
    stage_to_lab = np.array(c.stage_to_lab) if c else np.eye(2)
    beam_to_lab = np.array(c.beam_shift_to_lab) if c else np.eye(2)
    flips = np.diag([-1.0 if c and c.flip_x else 1.0, -1.0 if c and c.flip_y else 1.0])
    angle = (a.scan_rotation or 0.0) + (c.scan_rotation_offset if c else 0.0)
    pixel = None
    if a.pixel_size is not None and a.shape is not None:
        size = np.array(a.pixel_size) * (c.pixel_scale if c else 1.0)
        pixel = rotation(angle) @ flips @ np.diag([size[0], -size[1]])  # rows run down, lab y runs up
    angles = np.array([a.stage.alpha or 0.0, a.stage.beta or 0.0])
    known = a.stage.x is not None and a.stage.y is not None
    return View(
        id=a.id,
        time=a.time_start.timestamp(),
        centre=np.array(a.shape or (0, 0)) / 2,
        pixel=pixel,
        tilt=tilt(*angles),
        tilt_angles=angles,
        stage=stage_to_lab @ np.array([a.stage.x, a.stage.y], float) if known else None,
        beam=beam_to_lab @ (a.optics.beam_shift or (0.0, 0.0)),
        rotation=angle,
        flips=flips,
        calibrated=c is not None and c.measured,
        certain_state=a.state_match != "uncertain",
    )


def place(
    v: View,
    reference: View,
    motion: Array,
    turn: float = 0.0,
    stretch: float = 0.0,
    surface: Surface | None = None,
    stage: Array | None = None,
) -> tuple[Array, Array | None]:
    """Position of the image centre on the specimen, and the pixel-to-specimen transform (2 x 3).

    motion: movement of the specimen that the stage did not report.
    turn, stretch: corrections to the scan rotation (radians) and pixel size (fraction).
    stage: where to take the stage to be, if it was not reported.
    """
    surface = surface or Surface()
    stage = v.stage if v.stage is not None else stage
    moved = np.zeros(2) if stage is None or reference.stage is None else stage - reference.stage
    # Specimen axes are the reference image's columns and upward rows, so its rotation and flips set them.
    axes = rotation(reference.rotation) @ reference.flips
    slope = np.array([surface.slope_x, surface.slope_y])
    to_lab = v.tilt[:2, :2] @ axes + np.outer(v.tilt[:2, 2], slope)
    lift = (v.tilt[:2, 2] - reference.tilt[:2, 2]) * surface.height
    middle = np.linalg.solve(to_lab, v.beam - reference.beam - moved - motion - lift)
    if v.pixel is None:
        return middle, None
    linear = np.linalg.solve(to_lab, (1 + stretch) * rotation(turn) @ v.pixel)
    return middle, np.column_stack([linear, middle - linear @ v.centre])


def stage_to_map(records: list[AnyRecord], acquisition_id: str) -> Array | None:
    """Stage readings to solved map positions (2 x 3), for the tilt and beam shift of one image.

    It passes through that image's own reading and solved position, so a slip found before it is included.
    None if the image is not placed, or has no stage reading.
    """
    solution = max((r for r in records if isinstance(r, Solution)), key=lambda s: s.version, default=None)
    images = {r.id: r for r in records if isinstance(r, Acquisition)}
    a = images.get(acquisition_id)
    reference = images.get(solution.reference_id) if solution else None
    if solution is None or a is None or reference is None or a.stage.x is None or a.stage.y is None:
        return None
    position = next((p.position for p in solution.placements if p.acquisition_id == a.id), None)
    if position is None:
        return None
    calibrations = {r.scan_system: r for r in records if isinstance(r, Calibration)}  # the latest applies
    c = calibrations.get(a.scan_system)
    v, w = view(a, c), view(reference, calibrations.get(reference.scan_system))
    start, _ = place(v, w, np.zeros(2), surface=solution.surface)
    # The stage and unreported motion move the specimen in the same way.
    steps = [
        place(v, w, e, surface=solution.surface)[0] - start
        for e in np.array(c.stage_to_lab if c else np.eye(2)).T
    ]
    linear = np.column_stack(steps)
    return np.column_stack([linear, np.array(position) - linear @ (a.stage.x, a.stage.y)])


@dataclass(frozen=True)
class Here:
    """Where the microscope is looking now, on the map, from the latest reading. Metres."""

    centre: tuple[float, float]
    corners: tuple[tuple[float, float], ...]  # the scan field, if its size was read; else empty
    field_of_view: float | None
    stage: tuple[float, float]
    moving: bool | None
    age: float  # seconds since the reading; long during a scan, which holds up readings
    from_image: str  # the placed image the stage reading is worked out from


def where_now(records: list[AnyRecord], now: datetime | None = None) -> Here | None:
    """The latest stage reading, put on the map through the latest image placed by matching.

    That image carries the slips and drift found so far, as `stage_to_map` says. The scan field is drawn
    square, turned as that image is: a scan rotation changed since then is not shown. None without a reading
    or a placed image.
    """
    state = next((r for r in reversed(records) if isinstance(r, StateSample) and r.stage.x is not None), None)
    solution = max((r for r in records if isinstance(r, Solution)), key=lambda s: s.version, default=None)
    if state is None or solution is None or state.stage.y is None:
        return None
    placed = {p.acquisition_id: p for p in solution.placements if p.support != "predicted"}
    gone = removed(records)
    images = [r for r in records if isinstance(r, Acquisition) and r.id in placed and r.id not in gone]
    for a in sorted(images, key=lambda a: a.time_start, reverse=True):
        chart = stage_to_map(records, a.id)
        if chart is None:
            continue
        stage = np.array([state.stage.x, state.stage.y])
        centre = chart @ [*stage, 1]
        corners: tuple[tuple[float, float], ...] = ()
        affine = placed[a.id].pixel_to_specimen
        if state.scan_field_of_view and affine is not None:
            axes = np.array(affine)[:, :2]
            u, v = (axes / np.linalg.norm(axes, axis=0) * state.scan_field_of_view / 2).T
            corners = tuple(
                (float(x), float(y))
                for x, y in (centre - u + v, centre + u + v, centre + u - v, centre - u - v)
            )
        age = ((now or datetime.now(UTC)) - state.time).total_seconds()
        return Here(
            centre=(float(centre[0]), float(centre[1])),
            corners=corners,
            field_of_view=state.scan_field_of_view,
            stage=(float(stage[0]), float(stage[1])),
            moving=state.stage_moving,
            age=max(0.0, age),
            from_image=a.name,
        )
    return None


def motion_for(
    v: View, reference: View, position: Array, surface: Surface, stage: Array | None = None
) -> Array:
    """The unreported motion that would put the image centre at `position`. The inverse of `place`."""
    start, _ = place(v, reference, np.zeros(2), surface=surface, stage=stage)
    step = np.column_stack(
        [place(v, reference, e, surface=surface, stage=stage)[0] - start for e in np.eye(2) * 1e-6]
    )
    return 1e-6 * np.linalg.solve(step, np.asarray(position) - start)
