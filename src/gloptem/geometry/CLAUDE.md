# Geometry and solver

Turns what the microscope reported, and the matches, into positions on the specimen.

| File | Job |
|---|---|
| `model.py` | `place` gives one image's position for a known motion. PLAN.md, "Forward model", has the formula |
| `solve.py` | `solve` fits all images together into a `Solution`. `predicted_match` tells the matcher where to look |
| `grid.py` | `plan_grid` lays square, overlapping cells over an image as a `GridPlan`. `taken` says which image was taken for which cell, and `progress` how far the grid has got and where to put the stage next |

## Using it

`solve(records, reference_id, version)` takes every record of the session so far and places everything again.
Without `reference_id` the widest image defines the map, and the pipeline relies on that: the first image of a
session may be a close-up. A wider image arriving later moves the whole map, and the map shows it as the overview. It took 0.1 s for 20 images and
0.4 s for 120, so run it off the server's event loop.

## Keep

- **Signs.** `stage_to_lab` and `unreported_motion` say how the *specimen* moves in the lab, so the view moves the
  other way. The example session had this reversed; a test now checks it against the model.
- **A match outweighs the stage, whatever the slip.** Do not add a limit on how far a match may move an image.
- **A match is set aside only when other matches contradict it.** One that merely implies a sudden jump is believed,
  since specimens do jump, but the other position goes in `alternatives` and the uncertainty widens until another
  match confirms it.
- **Unmeasured calibration means a move could have been in any direction.** The uncertainty grows with its length.
- **A scan drawn on a survey hangs off that survey.** Its offset is where it was drawn, not specimen motion, so later
  images do not follow it. Without a recorded region it could be anywhere in the survey.
- **The simulator works out true positions separately.** Never make it use `model.py`.

## Not measured yet

Every number in `Assumptions` is a guess until the return test on the microscope. If slips are larger than
`stage_move` allows, unmatched images will be further out than stated: in simulations with frequent 1 um slips, 87%
were inside the stated 95% range.

The tilt-axis order, and whether the stage moves along lab axes when tilted, are also assumed. See `model.py`.

Velox axis signs are assumed too: `assumed_calibration` in `model.py`, which the pipeline records once per
session, as `measured=False`, until a measured `Calibration` replaces it.

## Not covered yet

Drift within a scan, surface slope, calculating the calibration, and recording slips as events. A wrong match cannot
be noticed if no other match overlaps it and the stage had just moved.
