# Working on GloPTEM

Several people and their agents work on this repo at once. The main risks are breaking something another area
relies on, and rebuilding something that already exists. These rules are here to prevent both.

[README.md](README.md) has setup and commands. [PLAN.md](PLAN.md) has the design and the reasons for it.
Each code area has its own `CLAUDE.md`; read it before changing that area, and also the one for any area your
change affects.

## Work areas: stay inside one

The project is split into six areas so that people do not overlap. Each task belongs to one of them.

| # | Area | Status | Owns |
|---|---|---|---|
| 1 | Map UI | Taken | `ui/` |
| 2 | Geometry and solver | Taken (FinHardy) | `src/gloptem/geometry/`, `src/gloptem/simulate/` |
| 3 | Files and recording | Taken (FinHardy) | `src/gloptem/capture/` except `trigger.py`; session folders, previews, replay |
| 4 | Matching and linking images | Taken (FinHardy) | `src/gloptem/matching/`, `src/gloptem/capture/trigger.py` |
| 5 | Live microscope | Taken (FinHardy) | `src/gloptem/microscope/`, `docs/autoscript.md`, `examples/autoscript_read_state.py` |
| 6 | Predictive focus | Taken (RahilHaria) | `src/gloptem/focus/`, `ui/src/Focus.tsx`, `ui/src/focus.css`, `examples/focus/` |

**Shared, owned by nobody:** `core/`, `server/app.py`, `cli.py`, `pyproject.toml`, `examples/session/` and the
`CLAUDE.md` files. Make only the small change your area needs, and tell the user, so they can tell the team.

### Start every task with this

Do these before writing or editing any code:

1. **Name the area.** Work it out from the request. If it could be more than one, ask the user.
2. **Check the real progress.** Run `git fetch`, then look at `git status`, recent commits on `main` and the
   remote branches. Compare the area's checklist below with the code. The code is right if they disagree.
3. **Report to the user**, briefly:
   - Area, and the checklist item this task belongs to
   - Done, in progress (and on which branch), and not started
   - Anyone else's work that touches the same files, including uncommitted changes you did not make
   - What you will do next, and which files you will change
4. **Then continue**, unless the task is outside the area, overlaps someone's work, or is already done. In those
   cases stop and ask.

If the work turns out to need a change in another area, do not make it. Tell the user what is needed and from
which area, and carry on with what does not depend on it. Cross over only if the user says so. Do not build a
temporary copy of another area's job; use a small fake in the tests instead.

When an item is finished, tick it in the same commit. `[x]` is on `main` and tested, `[~]` is started, `[ ]` is
not started. Never tick something that is only partly working.

### 1. Map UI

Everything the operator sees and clicks. It shows results and sends back what the user did; it calculates no
positions.

- [x] Map with footprints, markers, uncertainty ellipses, scale bar and zoom
- [x] Stage-only and solved toggle
- [x] Acquisition list and details panel
- [~] Timeline: events and notes are listed. Still needed: tracks for tilt, unreported motion and in situ events
- [x] Images drawn on the map from previews, not just outlines, with a choice of detector for each image
- [x] Stacks of unmatched images on the wider image they lie in, and placing one by hand
- [~] Dragging an image, and picking matching points in two images: dragging, and matching again near there or in a
      drawn box, work. Picking points does not
- [x] Accepting and rejecting matches while checking placements
- [x] Removing, restoring and grouping images, and going through doubtful placements one at a time
- [~] Line style for predicted, matched and manual placements, and relative uncertainty: line styles and
      alternatives are drawn, relative uncertainty is not
- [x] Warnings: suspected slip, conflicting matches, uncertainty larger than the field of view. A slip shows once
      area 2 records it as an event
- [ ] Forms for notes and in situ events
- [~] Live position marker, and the capture button with its exposure time: the marker is drawn, the button is not

**Not here:** calculating positions (2), making previews (3), taking the image (4), reading the microscope (5).

### 2. Geometry and solver

Turns stage readings and matches into positions on the specimen, with honest uncertainty.

- [~] Forward model: tilt, height, stage axes, beam shift, scan rotation, flips and pixel size. No scan timing yet
- [~] Its inverse: from image pixels to the specimen surface, as an affine transform
- [~] Simulated lamella with known positions, and injected tilt, slips, drift, noise and bad matches
- [~] Immediate prediction for a new acquisition, from the stage and the latest known motion
- [~] Joint fit of all positions, using matches and stage readings, that withstands a wrong match
- [~] Unreported motion over time: one value for each image, looser around in situ events. Slips are not recorded as
      events yet
- [~] Absolute and relative uncertainty, alternatives and conflicts in each `Solution`
- [~] Manual corrections used as strong constraints: manual matches and decisions work. A drag has no record yet
- [ ] Calibration calculated from the calibration moves
- [~] Fitted height, slope and pixel size: height and pixel size are fitted, slope is not
- [~] Error against known positions, always reported beside the stage-only error

**Not here:** comparing image contents (4), reading files (3), drawing (1), performing the calibration moves (5).

### 3. Files and recording

Gets files into a session safely, and makes a session possible to replay elsewhere.

- [x] Append-only storage of records, and `gloptem open`
- [x] `gloptem demo`, which plays example records
- [~] Velox `.emd` reader: images, metadata and exact stage position. EDS and EELS maps are placed, not loaded
- [~] GMS `.dm4` and `.dm3` reader: images, 4D-STEM and EELS, placed by the region drawn on their survey image
- [~] Velox 4D-STEM (`.mrc` and `.xml`): read, but the files hold no stage position or scan size
- [~] Folder watcher that waits until a file is complete, and survives a bad one
- [~] Matching each file to the state log by time, with clock offsets and `state_match`, when the file has no position
- [x] Finding scans stopped early, and removing them if wanted
- [~] Previews, and the server route that sends them. No tiles yet, so deep zoom into a large image is blurred
- [ ] Session folder: `session.json`, `raw/`, `previews/`, and resuming after a crash
- [ ] `gloptem close`: copy linked files in and write checksums
- [ ] Replay of a recorded session at its original or a faster pace, on another PC
- [ ] Very small extracts of real files for tests

**Not here:** polling the microscope (5), finding overlaps (4), calculating positions (2).

### 4. Matching and linking images

Finds where one image sits inside another, and gets the image that connects two when there is a gap.

- [~] Matcher for nested images, giving a `Match` with its uncertainty, or nothing when not confident
- [~] Scoring on image pairs with known answers: position error, wrong matches and time taken
- [~] Choosing which images to compare, from their predicted positions: `gloptem import` does, live use does not yet
- [~] Running in the background, with results published as records
- [~] Safe handling of crystal lattices and featureless layers: refused, but alternatives are not listed yet
- [ ] Matching across a few degrees of tilt, and after in situ changes
- [ ] Lattice-level alignment, once the position is known to within half a repeat
- [~] Deciding when a linking image is needed, and suggesting its field of view: works on records, but a full link is
      not yet shown on real images, and nothing calls it yet
- [ ] Capture of that image when a person asks: exposure time first, TIFF saved, `Acquisition` recorded
- [~] Tests on real nested images: two sessions checked by hand, none in the test suite

**Not here:** fitting all positions together or choosing the final position (2), the button (1), opening files (3),
the microscope connection (5).

### 5. Live microscope

Everything that depends on the instrument, and what we learn from it.

- [x] Reading the state once, and `gloptem check`. Tested with a fake, not yet on the microscope
- [~] State log, about once a second, with gaps recorded as gaps. Tested only with a stand-in
- [ ] One connection shared by polling and capture. A grid run opens its own for the run
- [~] Grid run: moves the stage to each cell and takes it, after a person presses **Take with the microscope**.
      Run once on the microscope: moves and scans work, but stage error (0.4–1.5 µm) stops it at the first cell
- [~] `gloptem live`: connects the state log, folder watcher, matching and server. Tested only with a stand-in
- [~] Detecting tilts from the state log, and recording them as events
- [~] First microscope session: the checklist is in docs/session_checklist.md. Not done yet
- [~] Calibration moves: the steps are in docs/session_checklist.md, but not yet a record of what was done. The operator moves the
      stage; our code never does
- [ ] Answers to the open questions in `docs/autoscript.md`
- [~] Clock offsets between computers: measured by hand and given to `gloptem live`

**Not here:** calculating the calibration (2), reading `.emd` files (3), deciding when to capture (4), live display
(1).

### 6. Predictive focus

Predicts the STEM defocus at a fresh place from places already focused on, so that focusing does not damage it.

- [x] Focus points from saved STEM images, leaving out those where the focus was not set
- [x] Prediction with uncertainty, warnings and refusals, and `gloptem focus`
- [x] Error against copying the nearest point and leaving the focus alone, with `gloptem focus --check`
- [ ] Constants measured on the microscope, and predictions tested at places not yet focused on
- [x] Focus panel beside the map: focus points, coverage, and the focus expected where the operator clicks
- [~] Following a session as it is recorded. The panel updates itself, but has not been used on the microscope
- [ ] Marks of what was in focus saved in the session. Needs a record type, so agree it first
- [ ] Focus points on the map itself. Needs a measured stage calibration, and agreement with 1

**Not here:** reading the microscope (5), reading files (3), positions and slips (2), drawing (1). Nothing sets the focus.

### Where areas meet

| Job | Who does what |
|---|---|
| Linking image | 4 decides, and runs the capture. 1 draws the button. 5 owns the connection; agree the AutoScript call with them, as it goes in `microscope/autoscript.py` |
| Calibration | 5 gets the data. 2 calculates the `Calibration` record |
| Dragging and point picking | 1 sends what the user did. 2 turns it into a constraint. The record for a drag does not exist yet, so agree it first |
| Slips | 4 supplies matches. 2 decides that a slip happened and records the event. 1 shows it |
| Images on the map | 3 makes and serves previews. 1 draws them |
| Simulated data | 2 owns the simulated specimen. 4 may make image pairs, but only to score the matcher |
| `gloptem live` | 5 assembles it from the other areas' code, without rewriting that code |

Probe shape, Gatan data and anything else in PLAN.md outside these lists has no owner yet. Ask before starting it.

## Before writing code

1. **Look for it first.** Search `src/`, `ui/src/` and the remote branches (`git fetch`, then `git branch -r`).
   Extend what is there. Do not write a second version beside it, or a new file that replaces it.
2. **Find what depends on it.** Search for every use of a function, field or file before you change, rename,
   move or delete it. Update all of them in the same change, or leave it alone.
3. **Keep the change to what was asked.** Do not reformat, rename, restructure or "clean up" nearby code. If
   working code seems to need a rewrite, say why and ask first.
4. **If code looks odd, read its comments and tests before simplifying it.** Much of it is deliberate.

## What already exists

| Need | Use |
|---|---|
| A record, type, unit or coordinate convention | `src/gloptem/core/models.py` |
| Saving and loading a session | `Store` in `core/store.py` |
| The picture of an acquisition | `core/previews.py`, and `/api/acquisitions/{id}/preview` (see `server/CLAUDE.md`) |
| Which images are removed | `removed` in `core/decisions.py` |
| Saving what a person decided | `POST /api/decisions`, or `decide` in `ui/src/session.ts` |
| Sending a record to the browser | `Hub.publish` in `server/app.py` |
| Reading the microscope | `connect` and `read_state` in `microscope/autoscript.py` |
| Focus points, and the focus expected at a place | `collect` in `focus/points.py`, `predict` in `focus/predict.py`, both together with `view` in `focus/view.py` |
| Finding one image inside another | `find` (with or without a selected region), `match` and `to_record` in `matching/match.py` |
| Following a live session | `StateLog` in `microscope/monitor.py`, `Watcher` in `capture/watcher.py` |
| Taking new files through matching and solving | `Pipeline` in `pipeline.py` |
| Reading a microscope file | `read` and `link` in `capture/readers.py` |
| Whether two images are worth comparing | `search_area` in `matching/choose.py` |
| Where a pixel lies on the specimen | `place` in `geometry/model.py` |
| Where the microscope is looking now, on the map | `where_now` in `geometry/model.py`, and `GET /api/live` |
| Positions from stage readings and matches | `solve` and `predicted_match` in `geometry/solve.py` |
| A session with known true positions | `simulate` in `simulate/lamella.py` |
| Deciding what to image next to place an image | `linking_image` in `matching/linking.py` |
| A grid of cells over an image, and which image was taken for each | `plan_grid` and `taken` in `geometry/grid.py` |
| Where two images of the same scale meet | `match_overlap` in `matching/overlap.py` |
| Where to put the stage for the next cell of a grid, and which cells are done | `progress` in `geometry/grid.py` |
| Joining images into one | `stitch` in `capture/stitch.py`; for a grid's cells from their raw files, `stitch_grid` in `pipeline.py` |
| Saving a whole session as one file, and opening it again | `write`, `unpack` in `core/bundle.py`; the Export menu and `gloptem open <file>` |
| Opening files from an earlier experiment, and finding their export | `inspect`, `raw_files` in `capture/past.py` |
| Looking inside an EELS or 4D-STEM scan: spectrum, pattern, virtual image | `Cube` in `capture/cube.py`, the `/cube` routes in `server/cube.py`, and `Cube.tsx` |
| Telling the operator that something happened | A record if it is data. Otherwise `hub.activity.add` (`core/activity.py`), shown in the Log tab |
| Test or demo data | `examples/session/records.jsonl` |
| TypeScript record types | `ui/src/records.ts` (generated) |
| Session state in the browser | `useSession` in `ui/src/session.ts` |
| Showing lengths, positions and times | `ui/src/format.ts` |

## Shared contracts

Other areas rely on these. Changing one needs the team's agreement, not just passing tests.

- The records and conventions in `core/models.py`
- The `/api/events` messages: one `StoredRecord` as JSON each, saved ones first, then live ones. Superseded solutions
  are left out of the saved ones
- `Store` is append-only
- Only `microscope/autoscript.py` imports AutoScript, and nothing changes the microscope, except a grid run that a
  person starts: stage x and y and STEM images only (`move_stage`, `take_stem_image`, `run_grid` in `pipeline.py`)

## Package dependencies

- Do not add, remove, upgrade or swap a package unless the task needs it. Check first whether the standard
  library or an installed package already does the job, and say what you added and why.
- Python packages go in `pyproject.toml`: `dependencies` for anything imported by `src/`, `dev` for tests and
  tools. Keep Python 3.11 support.
- Interface packages go through `npm install <package>`, committing `package.json` and `package-lock.json`
  together. Use `npm ci` to install. Never delete or hand-edit the lock file.

## When offering changes for review

Run both viewers with the latest changes and leave them available for the user to try.
Rebuild the UI first if its source has changed. Use separate terminals or background processes.

- **Normal viewer** — run `.venv/bin/gloptem` and verify the session setup screen opens on port 8000.
  Leave microscope logging off and do not start a real acquisition session for review.
- **Test viewer** — run `.venv/bin/gloptem --dev` and verify the simulated map loads on port 5173.
  Select an acquisition and switch between **Solved** and **Stage only**.

Reuse a running viewer if it serves the current changes. If a port is busy, use
`.venv/bin/gloptem setup --port <port>` or `.venv/bin/gloptem --dev --port <port>` without
interrupting another session. Give the user both working links and the ports to forward in VS Code over SSH.
If either viewer cannot run, explain what blocked it and which checks remain.

## Before committing

```bash
.venv/bin/ruff format . && .venv/bin/ruff check . && .venv/bin/pyright && .venv/bin/pytest
(cd ui && npm run build)        # if ui/ or models.py changed
```

- If pyright says `UTC` is an unknown import, it found an older Python. Run it with `--pythonversion 3.11`.
- Fix the cause of a failure. Do not weaken or delete a test, or silence a check, to make it pass.
- Review `git diff`: every changed line should belong to the task.
- Pull before pushing. Never force-push `main`, and never discard changes that you did not make.
- Never commit microscope addresses, AutoScript packages or manuals, or full raw datasets.
- If a change makes a `CLAUDE.md`, the README or PLAN.md wrong, correct it in the same commit.
