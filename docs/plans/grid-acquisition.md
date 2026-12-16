# Grid acquisition and stitching

Draft, 2026-12-16. A proposal for the team. **It needs agreement before any code**, because it changes the safety
rules in [PLAN.md](../../PLAN.md): version 1 does not move the stage, change deflectors or trigger exposures by
itself. [PLAN.md](../../PLAN.md) wins until it is changed.

## Goal

Pick any image in the session, divide it into an N × M grid, and have GloPTEM collect every cell at a higher
sampling (for example 2048 × 2048 pixels each), then join the cells into one larger field of view with no visible
seams. STEM images first. EDX, EELS and 4D-STEM later, on the same grid.

The stage is wrong by tens to hundreds of nanometres per move, so a grid driven by stage readings alone leaves gaps
and steps. Each cell is therefore **registered as soon as it is taken**, and the error found corrects the next
move.

## What changes in the safety rules

A proposed replacement for "No stage moves" and "Only a person triggers an exposure", for grid runs only:

1. **A person starts every run**, after seeing the grid, the number of cells, the dose per cell and the total time.
   Nothing starts a run by itself, and nothing retries one.
2. **Moves stay inside the plan.** Beam shift only within a range the operator sets (the start value plus or minus a
   limit), and stage moves only within the grid's own area plus one cell. No tilt, z, focus, lens or detector
   changes.
3. **Stop is always one click**, in the map and from the AutoScript icon on the microscope PC. Either one ends the
   run; it does not pause it. A cancelled scan is never taken again.
4. **Everything is put back.** At the end, on stop and on any error: beam shift back to the value read at the start,
   stage back to where it started (if it moved), and the beam blanked if our code unblanked it, all in a `finally`.
5. **The responsible operator is present** for the whole run.
6. **Every call is logged** with time and arguments, in the session's activity log.

Only `microscope/autoscript.py` may make these calls, as now.

## How a run works

### 1. Plan (area 1, one new record)

The operator selects an image, then sets:

| Setting | Example | Notes |
|---|---|---|
| Grid | 3 × 3 | any N × M |
| Area | the whole image, or a box drawn on it | |
| Overlap | 15 % | 10–20 % is needed for registration between neighbours |
| Pixels per cell | 2048 | sets the cell's pixel size |
| Dwell time | 2 µs | with pixels, sets the time and dose per cell |
| Detectors | HAADF (+ BF) | |

GloPTEM works out each cell's centre and field of view, in map coordinates, and saves a **`GridPlan`** record:
the parent image, the cells in order, and the settings. The map draws the cells; the panel shows the cell count,
total time and dose. **`GridPlan` is a new record in `models.py`, so agree its fields first** (see
[core/CLAUDE.md](../../src/gloptem/core/CLAUDE.md)).

### 2. Move to each cell (area 5)

Two ways to move, chosen per run from the cell spacing:

| | Beam shift | Stage |
|---|---|---|
| Use for | cells within the beam-shift limit of the start | larger grids, or cells beyond that limit |
| Precision | about a nanometre, no backlash | tens to hundreds of nm, backlash, settling |
| Needs | the measured `beam_shift_to_lab` (area 2). Today it is only assumed | `stage_to_lab`, wait until `is_moving` is false, then a settle time |
| Risk | image distortion and descan at large shifts: measure the limit | collision is not a risk in x and y, but stay inside the plan |

Recommended: **beam shift inside the limit, stage between groups of cells**, approaching every stage target from
the same direction to cancel backlash. Order the cells in rows, all the same way, not back and forth.

### 3. Take the cell (area 5)

`acquire_stem_image` or `acquire_stem_images_advanced`, as in [docs/autoscript.md](../autoscript.md). Save as TIFF
into the watched folder, and publish an `Acquisition` with `route="capture"`, the cell's index, and the stage and beam
shift read just before.

### 4. Register it, before the next move (area 4, then area 2)

Each new cell gets two kinds of match:

1. **In the parent image.** The existing nested matcher (`match` in `matching/match.py`), with the planned position
   as the prediction. The search window can be small, because only this move's error is unknown, not the whole
   stage error.
2. **With each neighbour already taken, through the overlap.** A new matcher for images of the same scale: phase
   correlation on the overlapping strips. This is what removes seams. It must refuse featureless overlaps and
   periodic lattices, as the nested matcher does.

Both are published as `Match` records, and the joint fit in `solve` places all cells together. A cell whose overlap
cannot be matched still has its parent match, with an honest, larger uncertainty.

### 5. Correct the next move

The difference between where a cell was planned and where it was found is the move error. The next move adds that
error back (beam shift), or carries the running offset (stage). Consecutive errors also give the drift rate, which
the solver already models as unreported motion over time.

**If a cell is too far off** (error larger than half the overlap, so neighbours may not touch), the run stops and
says where. It does not retake the cell by itself; the operator chooses to continue, re-plan or end.

Optional, off by default: a **pilot scan** (small, short dwell) at each cell to measure the error before the full
scan, for specimens that drift fast. It adds dose, so it shows in the dose estimate.

### 6. Stitch (area 3)

From the solved placements, resample the cells onto one grid with feathered blending in the overlaps. Output a
preview for the map and a full-resolution TIFF or HDF5 beside the session, with its pixel size and origin. The
cells themselves are never changed.

## EDX, EELS and 4D-STEM later

The grid, moves and registration stay the same. Each cell is placed by the HAADF image taken with it, and the
spectra or diffraction data follow that placement.

| Signal | Who takes it | Note |
|---|---|---|
| EDX | Velox | Our guide does not say whether AutoScript can start a spectrum image; check the manual. If not, a guided run: GloPTEM moves, the operator starts each map |
| 4D-STEM, Ceta or EMPAD | `acquire_stem_data_advanced` | data arrives as files, through the watcher |
| EELS and 4D-STEM, Gatan K3 | GMS | AutoScript has no Gatan camera; needs GMS scripting or a guided run |

## Who does what

| Area | Part |
|---|---|
| 1 Map UI | Grid drawing and settings, progress, the stop button, the stitched result |
| 2 Geometry and solver | Cell targets in map coordinates, `beam_shift_to_lab` from calibration, the joint fit with overlap matches |
| 3 Files and recording | Saving cells, the stitched image and its preview |
| 4 Matching | The overlap matcher, and running both matches on each cell before the next move |
| 5 Live microscope | Moves, captures, restoring state, stop, the call log |
| Shared | `GridPlan` record, a `POST /api/grids` route and a stop route, both checking `Origin` |

The run itself (plan → move → take → register → correct, repeated) links areas, so it belongs in `pipeline.py`,
with the microscope calls passed in, like `source` is to `create_app`.

## AutoScript calls

The guide lists the move calls by name only, as things to recognise in review. **None of these has been checked
against the manual or run.** The manual is not in this checkout (`AUTOSCRIPT_DOCS` is not set).

| Need | Call, as far as we know | Status |
|---|---|---|
| Read beam shift | `optics.deflectors.beam_shift` | in the guide, read only |
| Set beam shift | assigning to `optics.deflectors.beam_shift` | **unchecked**: type of the value, limits, settle time |
| Move the stage | `specimen.stage.relative_move(delta)`, `absolute_move(pos)` | **unchecked**: position type, whether it blocks |
| Wait for the stage | `specimen.stage.is_moving` | in the guide |
| Stage limits | `specimen.stage.get_axis_limits(axis)` | **unchecked** |
| Take a cell | `acquisition.acquire_stem_image(...)` | in the guide |
| Blank, unblank | `optics.blanker.blank()`, `.unblank()` | in the guide; automatic blanking is switched off until set again |

Do **not** use `move_to_pixel` or the `_safe` moves: they set the tilt to zero and lose the zone axis.

## To measure on the microscope first

Add the answers to [docs/autoscript.md](../autoscript.md).

1. Beam shift direction and scale against the image (`beam_shift_to_lab`), at two scan rotations
2. The largest beam shift before the image distorts or the descan shows, at the magnifications we use
3. Stage move error and backlash for steps the size of a cell, and the settle time before an image is sharp
4. Drift rate over a run as long as a real grid
5. Whether setting beam shift needs a wait before scanning
6. Whether the operator can still cancel from the AutoScript icon during a grid run

## Milestones

Times are for one person, after the rule change is agreed.

| # | Done when | Areas | Time |
|---|---|---|---|
| G1 | A grid can be planned on any image and drawn on the map; `GridPlan` saved | 1, shared | 1 day |
| G2 | The overlap matcher works on simulated grids with known answers, including refusals | 4, 2 | 1–2 days |
| G3 | A whole simulated run (moves with injected error, drift, featureless cells) registers and stitches without seams | 2, 3, 4, pipeline | 2 days |
| G4 | Moves and captures through a fake microscope, with stop, restore and logging tested, including a call that fails | 5 | 1–2 days |
| G5 | Calibration of beam shift and the measurements above, on the microscope | 5, 2 | 1 session |
| G6 | First real grid, 2 × 2 on a robust sample, operator present | all | 1 session |
| G7 | EDX or 4D-STEM cells | 3, 4, 5 | later |

G1 to G3 need no microscope and no rule change, and are useful on their own: G3 also stitches grids the operator
takes by hand.

**Status, 2026-12-16, branch `grid-stitching`:** G1 to G3 are built. A grid is planned in the Registration tab and drawn
on the map. The pipeline matches each cell with its neighbours (`match_overlap`), and `gloptem stitch` writes the
joined TIFF. On a simulated 3 × 3 grid over a 16 nm-pixel overview, seams were 2 to 5 cell pixels with the overview
alone, and under 0.05 pixels with the overlaps.

**Guided run, same branch:** the operator moves the stage, GloPTEM does the rest. A grid can be planned over a box drawn
on the map. The Grid section gives the stage reading for the next cell, from where the latest cell was found, so the
steps "Correct the next move" and "If a cell is too far off" above work with a person moving the stage. On a simulated
3 × 3 run with 30 nm stage error and 100 nm of drift, aiming at the plan let cells wander up to 178 nm and 6 of 9 no
longer overlapped; aiming where GloPTEM said kept them within 72 nm, and the one beyond half the overlap was flagged.
A blank cell is matched with nothing and placed by the stage alone. **Stitch** writes the TIFF and draws it on the map.
Not tried on the microscope yet.

## Decisions for the team

1. Accept the safety rules above, or change them, before G4.
2. Who owns the grid run, which crosses areas 1 to 5.
3. The fields of `GridPlan`.
4. Beam shift, stage or both in the first version.
