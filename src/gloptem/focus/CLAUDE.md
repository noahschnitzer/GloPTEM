# Predictive focus

Says which STEM defocus to use at a fresh place, from places already focused on. It only suggests a number.

| File | Job |
|---|---|
| `points.py` | `collect` turns saved images into focus points. `target_at` describes the place to predict. `register` corrects slips |
| `predict.py` | `predict` gives the defocus, its uncertainty, warnings or a refusal |
| `view.py` | `view` gives everything the panel and `--at` show. `cli.py` and `dev.py` pass it to the server for `GET /api/focus` |
| `check.py` | Measures the predictions on a session, against copying the nearest point and leaving the focus alone |

`gloptem focus <session>` lists the points, `--at X Y` predicts, and `--check` measures. It works on a copy, so it is
safe while `gloptem live` is recording. Try the panel with `gloptem demo examples/focus/records.jsonl`.

The panel follows what the operator does: click the target, set the number, save an image, see how far off it was. The
plot stays above the answer so that it never moves under the pointer. `next_place` suggests where to focus next.

It is drawn like the map, over the same images. `View.to_map` takes stage readings there. It comes from `stage_to_map` in
`geometry/model.py`, which `pipeline.py` passes in as `focus_view`, and goes through the latest point's solved position.

## Keep

- **Predictions stay in stage coordinates.** Only the drawing, and the box whose coverage is asked for, use the map's.
- **STEM scans only.** The Velox reader also labels TEM images `stem_image`; they have no dwell time or scan rotation.
- **Moving without refocusing is not a focus point.** The defocus is only what was left from the last place. If it was
  in focus anyway, the operator says so with `--confirm`.
- **A left-out image still counts as where the focus was left**, or the next place would seem to be refocused.
- **Shading means `predict` gives no warning about the place.**
- **Never mix tilts, heights, convergence angles, voltages or sources of defocus.** Whether Velox's `Defocus` is the
  same sum as the live reading is unconfirmed.
- **Do not use `Placement.absolute` as the position error.** It covers the whole map and can be very large, while
  stage readings near each other agree well.
- **Matched positions only if matches connect every point and the calibration is measured.** Otherwise stage readings.
  Never some of each.
- **No sign is assumed** for tilt or defocus. The points show it.
- **Always report errors beside the two simpler ways**, and keep returns to an old place separate: they are easy.
- **Never choose settings on the session used to judge them.**
- **Astigmatism is not predicted.** It is corrected in the probe corrector, which no reading here shows.

## Not measured yet

Every constant at the top of `predict.py` is a guess, including how far away `next_place` suggests. On three past sessions, not planned for this, predictions between
points beat both simpler ways, predictions outside them did not, and the stated uncertainty was too small (6 of 14
within 1 sigma). To measure, on a robust or sacrificial area, with one tilt, z,
convergence angle and camera length, and without resetting defocus or running the corrector software:

1. Focus and save an image at 5 or more places around a target, about 0.3 um apart.
2. Return to the first, refocus and save. This shows how well focus repeats.
3. At 3 or more new places between them, write down the prediction **before** focusing. Then focus, save and compare.

## Not covered yet

- Points on the main map. The panel draws the map's images beneath its own plot instead. The Velox stage axes are
  assumed, not measured, so check that a known feature lies where the panel shows it
- Saving predictions, or which images were in focus, in the session. The browser remembers the latter
- `--check` uses stage readings only
- Applying the value. Nothing may change the microscope in version 1
