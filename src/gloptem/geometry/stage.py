"""Place acquisitions from stage readings alone: the starting point the solver will improve on.

The beam is fixed in the lab and the stage moves the specimen, so the specimen point under a scan position is
  lab = R(scan rotation + offset) · F · scan position,   specimen = lab - stage_to_lab · stage.
The specimen frame is then turned so that the reference image appears as Velox shows it, with its centre at
the origin (see the conventions in core/models.py).

shortcut: in-plane only. Tilt, height and beam shift are ignored; at a few degrees of tilt the foreshortening
is below 0.2 %. Replace with the full forward model in phase 1.
"""

import numpy as np

from gloptem.core.models import Acquisition, Affine, Calibration, Placement, Solution, Surface

STAGE_SIGMA = (
    20e-9  # assumed one-sigma error of a stage reading, metres; to be measured (PLAN.md, first session)
)


def _rotation(angle: float) -> np.ndarray:
    c, s = np.cos(angle), np.sin(angle)
    return np.array([[c, -s], [s, c]])


def _turn(a: Acquisition, cal: Calibration) -> np.ndarray:
    """Scan frame to lab frame: rotation and flips, orthogonal."""
    flips = np.diag([-1.0 if cal.flip_x else 1.0, -1.0 if cal.flip_y else 1.0])
    return _rotation((a.scan_rotation or 0.0) + cal.scan_rotation_offset) @ flips


def _pixel_to_specimen_unaligned(a: Acquisition, cal: Calibration) -> tuple[np.ndarray, np.ndarray] | None:
    """(matrix, offset) mapping (column, row) to specimen coordinates before choosing the reference frame."""
    if (
        a.shape is None
        or a.pixel_size is None
        or a.scan_rotation is None
        or a.stage.x is None
        or a.stage.y is None
    ):
        return None
    (columns, rows), (pw, ph) = a.shape, a.pixel_size
    dx, dy = a.scan_offset or (0.0, 0.0)
    # Pixel to scan position, metres from the centre of the full field, y up
    to_scan = np.diag([pw, -ph])
    scan_origin = np.array([-columns / 2 * pw + dx, rows / 2 * ph - dy])
    turn = _turn(a, cal)
    stage = np.array(cal.stage_to_lab) @ [a.stage.x, a.stage.y]
    return turn @ to_scan * cal.pixel_scale, turn @ scan_origin * cal.pixel_scale - stage


def stage_solution(acquisitions: list[Acquisition], reference_id: str, calibration: Calibration) -> Solution:
    """Version 1 of the placements: stage readings only, so all but the reference are 'predicted'."""
    by_id = {a.id: a for a in acquisitions}
    reference = _pixel_to_specimen_unaligned(by_id[reference_id], calibration)
    if reference is None:
        raise ValueError(f"reference {reference_id} has no scan geometry")
    ref_matrix, ref_offset = reference
    columns, rows = by_id[reference_id].shape or (0, 0)
    origin = ref_matrix @ [columns / 2, rows / 2] + ref_offset
    align = _turn(by_id[reference_id], calibration).T  # undo the reference's own turn, so it is drawn upright

    placements = []
    for a in acquisitions:
        found = _pixel_to_specimen_unaligned(a, calibration)
        if found is None or a.shape is None:
            continue
        matrix, offset = align @ found[0], align @ (found[1] - origin)
        affine: Affine = (
            (float(matrix[0, 0]), float(matrix[0, 1]), float(offset[0])),
            (float(matrix[1, 0]), float(matrix[1, 1]), float(offset[1])),
        )
        centre = matrix @ [a.shape[0] / 2, a.shape[1] / 2] + offset
        position = (float(centre[0]), float(centre[1]))
        sigma2 = 0.0 if a.id == reference_id else STAGE_SIGMA**2
        placements.append(
            Placement(
                acquisition_id=a.id,
                position=position,
                pixel_to_specimen=affine,
                stage_position=position,
                stage_pixel_to_specimen=affine,
                support="reference" if a.id == reference_id else "predicted",
                absolute=((sigma2, 0.0), (0.0, sigma2)),
            )
        )
    return Solution(
        version=1, reference_id=reference_id, surface=Surface(), match_ids=(), placements=tuple(placements)
    )
