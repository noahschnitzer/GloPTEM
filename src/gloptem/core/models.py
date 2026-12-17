"""The shared records. Every other part of GloPTEM depends on these, so change them as a team.

Conventions
- SI units: metres, radians, seconds, volts. Convert only for display.
- Times are UTC.
- A value that could not be read is None, never zero or a guess.
- Records are never edited. A correction is a new record.
- Pixel coordinates are (column, row). (0, 0) is the outer corner of the top-left pixel, so the centre of
  that pixel is (0.5, 0.5) and the centre of the image is (columns / 2, rows / 2).
- Specimen coordinates are (x, y) on the specimen surface: x right and y up as seen in the reference
  overview, with the origin at that overview's centre. Rotation is counter-clockwise positive.

The TypeScript types in ui/src/records.ts are generated from this file. See the README.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, RootModel, model_validator

UtcTime = Annotated[AwareDatetime, AfterValidator(lambda t: t.astimezone(UTC))]
Positive = Annotated[float, Field(gt=0)]
Vec2 = tuple[float, float]
Matrix2 = tuple[Vec2, Vec2]
# Rows of [[a, b, tx], [c, d, ty]]: maps (column, row) to (a*column + b*row + tx, c*column + d*row + ty).
Affine = tuple[tuple[float, float, float], tuple[float, float, float]]

Modality = Literal["stem_image", "eds", "eels", "4dstem", "diffraction"]


@dataclass(frozen=True)
class Correlation:
    """Transient status for a single image comparison, never saved as a match."""

    pair: str
    phase: str
    done: int
    total: int
    score: float | None
    seconds: float
    outcome: str = ""


def _now() -> datetime:
    return datetime.now(UTC)


def _check_covariance(m: Matrix2) -> Matrix2:
    (xx, xy), (yx, yy) = m
    if xy != yx:
        raise ValueError("covariance must be symmetric")
    if xx < 0 or yy < 0 or xx * yy - xy * xy < -1e-9 * xx * yy:
        raise ValueError("covariance must not be negative")
    return m


Covariance = Annotated[Matrix2, AfterValidator(_check_covariance)]


class Model(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, allow_inf_nan=False, json_schema_serialization_defaults_required=True
    )


class Record(Model):
    """Fields that every stored record has."""

    id: str = Field(default_factory=lambda: uuid4().hex, pattern=r"^[A-Za-z0-9_-]+$")
    recorded_at: UtcTime = Field(default_factory=_now)


# --- What the microscope reported -------------------------------------------------------------------------


class StagePosition(Model):
    """As reported by the stage. Evidence about where the specimen was, not the answer."""

    x: float | None = None
    y: float | None = None
    z: float | None = None
    alpha: float | None = None
    beta: float | None = None


class Optics(Model):
    defocus: float | None = None
    convergence_angle: float | None = None
    beam_shift: Vec2 | None = None
    stigmator: Vec2 | None = Field(default=None, description="Instrument units, not calibrated")
    spot_size: int | None = None
    high_tension: float | None = None


class Session(Record):
    type: Literal["session"] = "session"
    name: str
    operator: str
    specimen: str
    holder: str = ""


class ClockOffset(Record):
    """Add `offset_s` to a time from `computer` to get the time on the GloPTEM computer."""

    type: Literal["clock_offset"] = "clock_offset"
    computer: str
    offset_s: float


class Calibration(Record):
    """Axis signs, rotation and scale for one scan system. Velox and GMS may differ."""

    type: Literal["calibration"] = "calibration"
    scan_system: str
    measured: bool = Field(description="False while the values are only assumed")
    stage_to_lab: Matrix2
    beam_shift_to_lab: Matrix2
    scan_rotation_offset: float
    flip_x: bool
    flip_y: bool
    pixel_scale: Positive = Field(description="True pixel size divided by reported pixel size")


class StateSample(Record):
    """One reading of the microscope, about once a second."""

    type: Literal["state"] = "state"
    time: UtcTime
    stage: StagePosition
    stage_moving: bool | None = None
    optics: Optics
    scan_field_of_view: Positive | None = None
    scan_rotation: float | None = None
    optical_mode: str | None = None
    projector_mode: str | None = None
    beam_blanked: bool | None = None
    unavailable: dict[str, str] = Field(default_factory=dict, description="Field name to reason")


class Acquisition(Record):
    """One image, spectrum image, 4D scan or diffraction pattern, with what was reported about it."""

    type: Literal["acquisition"] = "acquisition"
    name: str
    modality: Modality
    scan_system: str
    route: Literal["capture", "watched", "simulated"]
    time_start: UtcTime
    time_end: UtcTime | None = None
    source_path: str | None = Field(default=None, description="Raw file; relative paths start at the session")
    survey_id: str | None = Field(default=None, description="Image that a spectrum or 4D scan was placed on")
    shape: tuple[Annotated[int, Field(gt=0)], Annotated[int, Field(gt=0)]] | None = Field(
        default=None, description="Scan (columns, rows). None for a single diffraction pattern"
    )
    pixel_size: tuple[Positive, Positive] | None = Field(
        default=None, description="Reported real-space size (column, row) in metres"
    )
    scan_rotation: float | None = None
    dwell_time: Positive | None = None
    line_time: Positive | None = Field(
        default=None, description="Start of one line to the next, with flyback"
    )
    stage: StagePosition
    optics: Optics
    scanned: float | None = Field(
        default=None, ge=0, le=1, description="Fraction of the rows that the scan reached. None if unknown"
    )
    state_match: Literal["embedded", "exact", "nearest", "uncertain"] = Field(
        description="'embedded' if read from the file itself, otherwise how well the state log fits"
    )

    @model_validator(mode="after")
    def _consistent(self):
        if self.time_end is not None and self.time_end < self.time_start:
            raise ValueError("time_end is before time_start")
        if self.modality == "diffraction" and self.pixel_size is not None:
            raise ValueError("a diffraction pattern has no real-space pixel size")
        return self


class Event(Record):
    type: Literal["event"] = "event"
    time: UtcTime
    kind: Literal["tilt", "slip", "cooling", "refill", "bias", "gap", "error"]
    source: Literal["operator", "detected"]
    detail: str = ""


class Note(Record):
    type: Literal["note"] = "note"
    time: UtcTime
    author: str
    text: str
    acquisition_id: str | None = None


# --- What GloPTEM worked out ------------------------------------------------------------------------------


class Match(Record):
    """Evidence that two images show the same place: maps pixels of `child_id` to pixels of `parent_id`."""

    type: Literal["match"] = "match"
    parent_id: str
    child_id: str
    child_to_parent: Affine
    covariance: Covariance = Field(description="Of the child's centre, in parent pixels squared")
    method: Literal["features", "correlation", "lattice", "manual"]

    @model_validator(mode="after")
    def _different_images(self):
        if self.parent_id == self.child_id:
            raise ValueError("an image cannot be matched to itself")
        return self


class GridCell(Model):
    """One cell of a grid, as a square in its parent's pixels. Rows go down and columns across the parent."""

    row: int = Field(ge=0)
    column: int = Field(ge=0)
    centre: Vec2 = Field(description="In the parent's pixels")
    size: Positive = Field(description="Width and height, in the parent's pixels")


class GridPlan(Record):
    """Cells to image over one image, each with more pixels, to join into a wider view than any one image.

    Neighbouring cells overlap, so that each can be matched with the next. Cells are taken row by row, each
    row in the same direction.
    """

    type: Literal["grid_plan"] = "grid_plan"
    parent_id: str
    rows: int = Field(ge=1)
    columns: int = Field(ge=1)
    overlap: float = Field(ge=0, lt=0.5, description="Fraction of a cell shared with each neighbour")
    pixels: int = Field(gt=0, description="Pixels across each cell")
    dwell_time: Positive
    field_of_view: Positive = Field(description="Width of each cell on the specimen, metres")
    cells: tuple[GridCell, ...] = Field(min_length=1)
    author: str


class MatchDecision(Record):
    """A person accepts or rejects a match. The latest decision for a match applies."""

    type: Literal["match_decision"] = "match_decision"
    match_id: str
    accepted: bool
    author: str


class ImageDecision(Record):
    """Someone removes, restores or groups images. Files and earlier records are never touched.

    For each image, the latest decision that says something applies. None leaves that part as it was.
    """

    type: Literal["image_decision"] = "image_decision"
    acquisition_ids: tuple[str, ...] = Field(min_length=1)
    removed: bool | None = Field(default=None, description="Removed images are not placed, matched or drawn")
    group: str | None = Field(default=None, max_length=80, description="Name of a group. Empty for none")
    author: str
    reason: str = ""


class Surface(Model):
    """The specimen surface in the specimen frame: z = height + slope_x * x + slope_y * y."""

    height: float = 0.0
    height_sigma: float | None = Field(default=None, ge=0)
    slope_x: float = 0.0
    slope_y: float = 0.0
    thickness: Positive | None = None


class RelativeUncertainty(Model):
    to_id: str
    covariance: Covariance = Field(description="Metres squared")


class Placement(Model):
    """Where one acquisition belongs on the specimen."""

    acquisition_id: str
    position: Vec2 = Field(description="Specimen coordinates of the centre, or of the probe")
    pixel_to_specimen: Affine | None = Field(description="None if it has no real-space pixels")
    stage_position: Vec2 | None = Field(description="Centre from stage readings alone, for comparison")
    stage_pixel_to_specimen: Affine | None
    support: Literal["reference", "predicted", "matched", "manual"] = Field(
        description="'predicted' means no match yet: stage readings plus the latest known slip and drift"
    )
    absolute: Covariance = Field(description="Uncertainty on the map, in metres squared")
    relative: tuple[RelativeUncertainty, ...] = Field(default=(), description="To directly matched images")
    unreported_motion: Vec2 | None = Field(default=None, description="Slip and drift, lab frame, in metres")
    alternatives: tuple[Vec2, ...] = Field(default=(), description="Other positions that fit about as well")
    conflicting_match_ids: tuple[str, ...] = ()
    series_anchor_id: str | None = Field(
        default=None, description="Low-magnification image in a possible common-centre series"
    )


class Solution(Record):
    """Placements of everything so far. The highest version is current; older ones are kept."""

    type: Literal["solution"] = "solution"
    version: int = Field(ge=1)
    reference_id: str = Field(description="Overview that defines the specimen frame")
    surface: Surface
    match_ids: tuple[str, ...] = Field(description="Matches used")
    placements: tuple[Placement, ...]

    @model_validator(mode="after")
    def _one_placement_each(self):
        ids = [p.acquisition_id for p in self.placements]
        if len(ids) != len(set(ids)):
            raise ValueError("an acquisition is placed twice")
        return self


AnyRecord = Annotated[
    Session
    | ClockOffset
    | Calibration
    | StateSample
    | Acquisition
    | Event
    | Note
    | Match
    | MatchDecision
    | ImageDecision
    | GridPlan
    | Solution,
    Field(discriminator="type"),
]


class StoredRecord(Model):
    """What the browser receives: a record and its place in the order they were saved."""

    seq: int
    record: AnyRecord


class GloptemRecord(RootModel[AnyRecord]):
    """Parses any record from its `type`."""
