"""Lay out a grid of cells over one image, and find which images were taken for which cell.

Cells are squares in the parent's pixels, as in core/models.py. On the specimen, they move with the parent.
"""

import numpy as np

from gloptem.core.models import Acquisition, GridCell, GridPlan, Solution

Region = tuple[float, float, float, float]  # left, top, width, height, as fractions of the parent

SAME_SIZE = 0.1  # how far an image's width may differ from a cell's and still count as taken for it


def plan_cells(parent: Acquisition, rows: int, columns: int, overlap: float, region: Region = (0, 0, 1, 1)):
    """Square cells covering the region, sharing `overlap` of a cell with each neighbour, centred on it."""
    if not parent.shape or rows < 1 or columns < 1 or not 0 <= overlap < 0.5:
        raise ValueError(
            "a grid needs an image with pixels, at least one row and column, and overlap under half"
        )
    left, top, width, height = np.array(region) * np.tile(parent.shape, 2)
    # Enough to cover both directions; the shorter one is covered with some to spare.
    size = max(width / (columns - (columns - 1) * overlap), height / (rows - (rows - 1) * overlap))
    step = size * (1 - overlap)
    first = np.array([left + width / 2, top + height / 2]) - step * np.array([columns - 1, rows - 1]) / 2
    return tuple(
        GridCell(
            row=r, column=c, centre=(float(first[0] + c * step), float(first[1] + r * step)), size=float(size)
        )
        for r in range(rows)
        for c in range(columns)
    )


def plan_grid(
    parent: Acquisition,
    rows: int,
    columns: int,
    overlap: float,
    pixels: int,
    dwell_time: float,
    author: str,
    region: Region = (0, 0, 1, 1),
) -> GridPlan:
    """A grid over the whole of `parent`, or the region of it, ready to save."""
    if not parent.pixel_size:
        raise ValueError("a grid needs an image with a known pixel size")
    cells = plan_cells(parent, rows, columns, overlap, region)
    return GridPlan(
        parent_id=parent.id,
        rows=rows,
        columns=columns,
        overlap=overlap,
        pixels=pixels,
        dwell_time=dwell_time,
        field_of_view=cells[0].size * parent.pixel_size[0],
        cells=cells,
        author=author,
    )


def cell_to_parent(cell: GridCell, pixels: int) -> np.ndarray:
    """Where a cell image of `pixels` across lies in the parent, if taken exactly as planned: 2 x 3."""
    k = cell.size / pixels
    return np.array([[k, 0, cell.centre[0] - k * pixels / 2], [0, k, cell.centre[1] - k * pixels / 2]])


def taken(plan: GridPlan, solution: Solution, acquisitions: list[Acquisition]) -> dict[tuple[int, int], str]:
    """The image taken for each cell, as far as the solution places them: the nearest of the right size.

    An image counts for a cell if it is about a cell wide and its centre is within half a step of the cell's.
    """
    placed = {p.acquisition_id: p for p in solution.placements}
    parent = placed.get(plan.parent_id)
    if parent is None or parent.pixel_to_specimen is None:
        return {}
    affine = np.array(parent.pixel_to_specimen)
    step = plan.cells[0].size * (1 - plan.overlap) * np.sqrt(abs(np.linalg.det(affine[:, :2])))
    found: dict[tuple[int, int], tuple[float, str]] = {}
    for a in acquisitions:
        p = placed.get(a.id)
        if a.id == plan.parent_id or p is None or not a.shape or not a.pixel_size:
            continue
        if abs(a.shape[0] * a.pixel_size[0] / plan.field_of_view - 1) > SAME_SIZE:
            continue
        for cell in plan.cells:
            distance = float(np.hypot(*(affine @ [*cell.centre, 1] - p.position)))
            key = cell.row, cell.column
            if distance < step / 2 and distance < found.get(key, (np.inf, ""))[0]:
                found[key] = distance, a.id
    return {key: id for key, (_, id) in found.items()}
