# Microscope

**This code talks to a real, expensive instrument.** Use the `autoscript-tem` skill and read
[docs/autoscript.md](../../../docs/autoscript.md) before changing anything here.

## Never

- Run `gloptem check`, `examples/autoscript_read_state.py` or anything else that connects to the microscope,
  unless the user asks for that run and says the operator is present.
- Assign to a microscope property. `x = microscope.optics.scan_rotation` reads;
  `microscope.optics.scan_rotation = x` changes the instrument.
- Move the stage, or add code that takes an image without a person asking for it, except through the grid run:
  `move_stage` and `take_stem_image`, called only by `run_grid` in `pipeline.py` after a person presses Start.
  Keep it to stage x and y and STEM images. Never the `_safe` moves, which zero the tilt.
- Guess a call name. If it is not in the guide or the installed client, say that it is unchecked.

## The state log

`StateLog` in `monitor.py` reads about once a second in its own thread and reconnects by itself. It never raises: a lost
connection becomes a `gap` event. `gloptem live` runs it.

## Keep

- `autoscript.py` is the only file that imports AutoScript, and does so inside `connect`. Everything else must
  run without it installed.
- `connect` always disconnects. Use it; do not open a second connection elsewhere.
- `read_state` reads each value separately, and its broad `except Exception` is deliberate: one unavailable
  value must not lose the rest. Failures go in `unavailable` with a reason.

## Adding a value to read

1. Add the field to `StateSample` or `Optics`, following [core/CLAUDE.md](../core/CLAUDE.md).
2. Add it to `PATHS` **under exactly the same name**. A name that matches no field is dropped without an error.
3. Convert AutoScript objects to plain values in `read_state`, as `stage` and `beam_shift` are.
4. Update `tests/test_microscope.py`, which counts the paths.

`defocus` is the sum of two readings, and is left empty if either fails. The example script has its own `PATHS` so
that it can run on a microscope PC without GloPTEM; do not merge the two.
