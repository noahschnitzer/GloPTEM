"""Lay out a grid of cells over one image, and find which images were taken for which cell.

Cells are squares in the parent's pixels, as in core/models.py. On the specimen, they move with the parent.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np

from gloptem.core.decisions import removed
from gloptem.core.models import Acquisition, AnyRecord, GridCell, GridPlan, Solution
from gloptem.geometry.model import stage_to_map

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
    box: tuple[tuple[float, float], tuple[float, float]] | None = None,
    to_specimen: np.ndarray | None = None,
) -> GridPlan:
    """A grid over the whole of `parent`, the region of it, or the part of it inside a box drawn on the map.

    box: two opposite corners on the map, metres, used with `to_specimen`, the parent's solved placement.
    """
    if not parent.pixel_size:
        raise ValueError("a grid needs an image with a known pixel size")
    if box is not None:
        region = region_in(parent, box, to_specimen)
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


def region_in(parent: Acquisition, box, to_specimen: np.ndarray | None) -> Region:
    """The part of `parent` a box drawn on the map covers, as (left, top, width, height) fractions of it."""
    if to_specimen is None or not parent.shape:
        raise ValueError("that image has no place on the map yet, so a box cannot be drawn on it")
    back = np.linalg.inv(np.vstack([to_specimen, [0, 0, 1]]))[:2]
    corners = np.array([[x, y, 1] for x in (box[0][0], box[1][0]) for y in (box[0][1], box[1][1])]) @ back.T
    size = np.array(parent.shape, float)
    low, high = np.clip(corners.min(axis=0), 0, size), np.clip(corners.max(axis=0), 0, size)
    if np.any(high - low < 1):
        raise ValueError("the box does not lie on that image")
    left, top = low / size
    width, height = (high - low) / size
    return (float(left), float(top), float(width), float(height))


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


@dataclass(frozen=True)
class CellState:
    row: int
    column: int
    # waiting: not taken. taken: placed, but not joined with a neighbour. joined: matched with a neighbour.
    # off: found further from the plan than half the strip it should share, so a neighbour may not overlap it.
    state: Literal["waiting", "taken", "joined", "off"]
    acquisition_id: str | None
    offset: tuple[float, float] | None  # metres on the map: where it was found, less where it was planned
    stage: (
        tuple[float, float] | None
    )  # the stage x, y, metres, that would put its centre in the middle of the view


@dataclass(frozen=True)
class Progress:
    plan_id: str
    stage_from: (
        str | None
    )  # the image the stage readings are worked out from: the latest cell taken, or the parent
    cells: tuple[CellState, ...]


def progress(records: Sequence[AnyRecord]) -> Progress | None:
    """How far the latest grid has got, and where to put the stage for each cell. None without a placed grid.

    The stage reading for a cell comes from the latest image taken, so the move error and drift found so far
    are allowed for.
    """
    records = list(records)
    plan = next((r for r in reversed(records) if isinstance(r, GridPlan)), None)
    solution = max((r for r in records if isinstance(r, Solution)), key=lambda s: s.version, default=None)
    if plan is None or solution is None:
        return None
    placed = {p.acquisition_id: p for p in solution.placements}
    parent = placed.get(plan.parent_id)
    if parent is None or parent.pixel_to_specimen is None:
        return None
    gone = removed(records)
    images = {r.id: r for r in records if isinstance(r, Acquisition) and r.id not in gone}
    found = taken(plan, solution, list(images.values()))
    affine = np.array(parent.pixel_to_specimen)
    planned = {(c.row, c.column): affine @ [*c.centre, 1] for c in plan.cells}

    stage_from, back = None, None
    for id in [*sorted(found.values(), key=lambda i: images[i].time_start, reverse=True), plan.parent_id]:
        chart = stage_to_map(records, id)
        if chart is not None:
            stage_from, back = id, np.linalg.inv(np.vstack([chart, [0, 0, 1]]))[:2]
            break

    def linked(a: str, b: str) -> bool:
        return any(r.to_id == b for r in placed[a].relative) or any(r.to_id == a for r in placed[b].relative)

    cells = []
    for key, centre in planned.items():
        id = found.get(key)
        state, offset = "waiting", None
        if id is not None:
            offset = placed[id].position - centre
            row, column = key
            beside = [found.get((row + dr, column + dc)) for dr, dc in ((0, 1), (0, -1), (1, 0), (-1, 0))]
            found_here = placed[id].support in (
                "matched",
                "manual",
            )  # a prediction says nothing about the move
            if found_here and np.hypot(*offset) > plan.overlap * plan.field_of_view / 2:
                state = "off"
            else:
                state = "joined" if any(n and linked(id, n) for n in beside) else "taken"
        stage = back @ [*centre, 1] if back is not None else None
        cells.append(
            CellState(
                row=key[0],
                column=key[1],
                state=state,
                acquisition_id=id,
                offset=None if offset is None else (float(offset[0]), float(offset[1])),
                stage=None if stage is None else (float(stage[0]), float(stage[1])),
            )
        )
    return Progress(plan_id=plan.id, stage_from=stage_from, cells=tuple(cells))
