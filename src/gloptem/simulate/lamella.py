"""A made-up specimen and session with known true positions, to test the geometry.

It imitates the specimen and how the stage misbehaves, not a microscope or AutoScript. The true positions come
from projecting points in three dimensions, separately from geometry/model.py, so a mistake there shows.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import numpy as np

from gloptem.core.models import Acquisition, Calibration, Event, Match, Optics, Session, StagePosition

Array = np.ndarray
START = datetime(2027, 1, 20, 10, 0, tzinfo=UTC)


@dataclass(frozen=True)
class Shot:
    """One image to take. Lengths in metres, angles in degrees."""

    name: str
    minute: float
    field: float
    aim: tuple[float, float]  # where the operator means to look, in holder axes
    columns: int = 1024
    alpha: float = 0.0
    beta: float = 0.0
    rotation: float = 0.0
    beam_shift: tuple[float, float] = (0.0, 0.0)
    slip: tuple[float, float] = (0.0, 0.0)  # the specimen moves this far just before, unreported


@dataclass(frozen=True)
class Truth:
    """What the solver does not get to see."""

    height: float = 0.8e-6
    drift: tuple[float, float] = (0.02e-9, -0.01e-9)  # metres per second
    backlash: float = 150e-9  # random error of each stage move
    pixel_error: float = 0.0  # random error of each reported pixel size, as a fraction
    rotation_error: float = 0.0  # random error of each reported scan rotation, in degrees


@dataclass(frozen=True)
class Simulated:
    records: tuple  # session, calibration, acquisitions and tilt events, in order
    transforms: dict[str, Array]  # true pixel-to-specimen transform of each image, on the overview's map
    centres: dict[str, Array]  # true specimen position of each image's centre


# The pretend microscope's calibration: stage x reversed and slightly turned.
STAGE_TO_LAB = np.array([[-0.9986, 0.0523], [0.0523, 0.9986]])


# Two areas at three magnifications, then a tilt, a slip and a return to the first area.
TILT_AND_SLIP = [
    Shot("overview", 0, 10e-6, (0.0, 0.0), 2048),
    Shot("area-1", 2, 1.5e-6, (1.2e-6, 0.8e-6), rotation=10),
    Shot("area-1-close", 4, 0.25e-6, (1.2e-6, 0.8e-6), rotation=10),
    Shot("area-2", 7, 1.5e-6, (-1.6e-6, 1.1e-6), rotation=10),
    Shot("area-2-close", 9, 0.25e-6, (-1.6e-6, 1.1e-6), rotation=10),
    Shot("tilted", 14, 1.5e-6, (-1.6e-6, 1.1e-6), alpha=5, rotation=10),
    Shot("tilted-close", 16, 0.25e-6, (-1.6e-6, 1.1e-6), alpha=5, rotation=10),
    Shot("after-slip", 22, 1.5e-6, (1.2e-6, 0.8e-6), alpha=5, rotation=10, slip=(0.5e-6, -0.35e-6)),
    Shot("after-slip-close", 24, 0.25e-6, (1.2e-6, 0.8e-6), alpha=5, rotation=10),
    Shot("return", 30, 1.5e-6, (1.2e-6, 0.8e-6), rotation=10),
]


def simulate(shots: list[Shot], rng: np.random.Generator, truth: Truth | None = None) -> Simulated:
    """Take the shots in order. The first is the reference overview."""
    truth = truth or Truth()
    calibration = Calibration(
        id="calibration",
        recorded_at=START,
        scan_system="Simulated",
        measured=True,
        stage_to_lab=_matrix(STAGE_TO_LAB),
        beam_shift_to_lab=((1.0, 0.0), (0.0, 1.0)),
        scan_rotation_offset=0.0,
        flip_x=False,
        flip_y=False,
        pixel_scale=1.0,
    )
    session = Session(
        id="session", recorded_at=START, name="Simulated", operator="Simulated", specimen="Made up"
    )
    records: list = [session, calibration]
    transforms, centres = {}, {}
    hidden = np.zeros(2)  # unreported motion so far
    first, previous = shots[0], None
    origin, to_map = np.zeros(2), np.eye(2)
    for shot in shots:
        time = START + timedelta(minutes=shot.minute)
        if previous is not None:
            hidden = hidden + shot.slip + np.array(truth.drift) * 60 * (shot.minute - previous.minute)
            if (shot.aim, shot.alpha, shot.beta) != (previous.aim, previous.alpha, previous.beta):
                hidden = hidden + rng.normal(size=2) * truth.backlash
            if (shot.alpha, shot.beta) != (previous.alpha, previous.beta):
                detail = f"Alpha {shot.alpha:g}, beta {shot.beta:g} degrees"
                when = time - timedelta(seconds=10)
                event = {"id": f"tilt-{shot.name}", "recorded_at": when, "time": when, "kind": "tilt"}
                records.append(Event.model_validate(event | {"source": "detected", "detail": detail}))
        # The operator sets the stage so that the aim would be centred if nothing were hidden or raised.
        turned = _turn(shot.alpha, shot.beta)
        move = -(turned @ [*shot.aim, 0.0])[:2]
        stage = np.linalg.solve(STAGE_TO_LAB, move)
        pixel = shot.field / shot.columns
        angle = np.radians(shot.rotation)
        # True landing point of each specimen point, in pixels.
        there = np.array(
            [(x, y, truth.height) for x, y in np.random.default_rng(0).uniform(-1, 1, (12, 2)) * 5e-6]
        )
        lab = (
            (turned @ there.T).T[:, :2]
            + move
            + hidden
            - np.array(shot.beam_shift)
            + np.array(first.beam_shift)
        )
        along, up = np.array([np.cos(angle), np.sin(angle)]), np.array([-np.sin(angle), np.cos(angle)])
        columns, rows = lab @ along / pixel + shot.columns / 2, shot.columns / 2 - lab @ up / pixel
        seen = np.column_stack([columns, rows, np.ones(len(there))])
        transform = np.linalg.lstsq(seen, there[:, :2], rcond=None)[0].T
        if shot is first:  # the map has its origin at the overview's centre, x along its columns, y up
            origin = transform @ [shot.columns / 2, shot.columns / 2, 1]
            to_map = np.linalg.inv(transform[:, :2] @ np.diag([1, -1]) / pixel)
        transform = to_map @ (transform - np.outer(origin, [0, 0, 1]))
        transforms[shot.name] = transform
        centres[shot.name] = transform @ [shot.columns / 2, shot.columns / 2, 1]

        reported = pixel * (1 + rng.normal() * truth.pixel_error * (shot is not first))
        turn = angle + np.radians(rng.normal() * truth.rotation_error * (shot is not first))
        tilts = {"alpha": float(np.radians(shot.alpha)), "beta": float(np.radians(shot.beta))}
        records.append(
            Acquisition(
                id=shot.name,
                recorded_at=time + timedelta(seconds=5),
                name=shot.name,
                modality="stem_image",
                scan_system="Simulated",
                route="simulated",
                time_start=time,
                time_end=time + timedelta(seconds=4),
                shape=(shot.columns, shot.columns),
                pixel_size=(float(reported), float(reported)),
                scan_rotation=float(turn),
                stage=StagePosition(x=float(stage[0]), y=float(stage[1]), z=0.0, **tilts),
                optics=Optics(beam_shift=shot.beam_shift),
                state_match="embedded",
            )
        )
        previous = shot
    return Simulated(tuple(records), transforms, centres)


def true_match(
    s: Simulated,
    parent: str,
    child: str,
    rng: np.random.Generator,
    sigma: float = 0.1,
    wrong: tuple = (0.0, 0.0),
) -> Match:
    """What a matcher would report: the truth, with noise of `sigma` and any mistake, in parent pixels."""
    whole = [np.vstack([s.transforms[i], [0, 0, 1]]) for i in (parent, child)]
    told = np.linalg.solve(*whole)
    told[:2, 2] += rng.normal(size=2) * sigma + wrong
    (a, b, tx), (c, d, ty) = told[:2].tolist()
    return Match(
        id=f"{child}-in-{parent}",
        recorded_at=START,
        parent_id=parent,
        child_id=child,
        child_to_parent=((a, b, tx), (c, d, ty)),
        covariance=((sigma**2, 0.0), (0.0, sigma**2)),
        method="features",
    )


def render(transform: Array, columns: int, seed: int, rng: np.random.Generator, noise: float = 0.15) -> Array:
    """The image that this pixel-to-specimen transform would show, with detail at every magnification."""
    v, u = np.mgrid[0:columns, 0:columns] + 0.5
    x, y = (row[0] * u + row[1] * v + row[2] for row in transform)
    pixel = np.sqrt(abs(np.linalg.det(transform[:, :2])))
    image = np.zeros((columns, columns))
    size = 1.5e-6
    for octave in range(14):
        if size < 2 * pixel:
            break  # finer than this image can show
        image += _texture(x / size, y / size, seed + octave)
        size /= 2
    image = image / image.std() + 2.0 / (1 + np.exp(-(y - 2.5e-6) / 30e-9))  # a brighter layer across the top
    return image + rng.normal(size=image.shape) * noise


def _texture(x: Array, y: Array, seed: int) -> Array:
    """Smooth random bumps about one unit across, the same wherever and however they are viewed."""
    i, j = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
    fx, fy = x - i, y - j
    fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)

    def corner(a: Array, b: Array) -> Array:
        h = (a * 374761393 + b * 668265263 + seed * 974634777) & 0xFFFFFFFF
        h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
        return ((h ^ (h >> 16)) & 0xFFFF) / 65535 - 0.5

    low = corner(i, j) * (1 - fx) + corner(i + 1, j) * fx
    high = corner(i, j + 1) * (1 - fx) + corner(i + 1, j + 1) * fx
    return low * (1 - fy) + high * fy


def _turn(alpha: float, beta: float) -> Array:
    """Holder tilt in degrees: beta about y, then alpha about x."""
    a, b = np.radians([alpha, beta])
    first = np.array([[np.cos(b), 0, np.sin(b)], [0, 1, 0], [-np.sin(b), 0, np.cos(b)]])
    then = np.array([[1, 0, 0], [0, np.cos(a), -np.sin(a)], [0, np.sin(a), np.cos(a)]])
    return then @ first


def _matrix(m: Array):
    (a, b), (c, d) = m.tolist()
    return (a, b), (c, d)
