# GloPTEM project plan

**Status:** draft for the team to review. Items marked **[decide]** need a team decision; they are collected in [section 10](#10-open-decisions).

## 1. What we are building

GloPTEM is a map of a TEM experiment that **builds itself while the experiment is running on the real microscope**.

The operator starts with a low-magnification overview. From then on, each new image, diffraction pattern or spectrum appears on the map where it was taken, linked to the state of the probe at that moment. The operator can always see where they are, what they have already measured, and under what conditions.

The original concept is in [GloPTEM.md](GloPTEM.md).

**The demo we are aiming for:** a real session on the microscope. We take an overview, move to a feature, acquire at higher magnification, and watch the map fill in as we go.

### In scope
- Live connection to a Thermo Fisher microscope through AutoScript
- A "you are here" marker that follows the stage
- New acquisitions placed on the map within seconds
- A continuous log of probe and stage state
- Position refinement by image registration during the session
- Reopening a session afterwards

### Not in scope
- **A simulated microscope or digital twin.** We develop against the real instrument and recordings of our own sessions on it.

### Stretch goals
- Click on the map to move the stage
- Direct Gatan integration, beyond picking up saved files
- Tilt series and tomography
- Estimating aberrations, rather than logging reported settings

## 2. How it is packaged and launched

One Python package. It runs on a PC that can reach the microscope, and opens the map in a browser.

```bash
pip install -e ".[dev]"
gloptem check --host <scope-ip>                      # test the connection, change nothing
gloptem live ./session --host <scope-ip> --watch <data-folder>
gloptem open ./session                               # view a finished session
gloptem close ./session                              # finish a recording: copy raw files, write checksums
gloptem verify ./session                             # check a recording is complete
gloptem replay ./session                             # play a recorded session back, for development
```

- **Python 3.11 or newer**, because the AutoScript 1.17 client requires it.
- **Works offline.** Microscope PCs often have no internet, so browser libraries are stored in the repo.
- **AutoScript is installed separately** and never committed to this repo.
- **The session survives a crash.** Everything is saved as it arrives, and `gloptem live` can resume an existing session.

## 3. How context is captured live

In the AutoScript 1.17 client we found no way to be notified of images the operator takes in other software. It returns only the images it triggers itself. We therefore capture in two ways:

| Route | How it works | Good for | Limits |
|---|---|---|---|
| **A. Capture button** | GloPTEM asks AutoScript for an image at the current position | Overview and STEM/TEM images. The image comes back with its metadata attached | Exposes the sample to the beam, so the operator must press the button |
| **B. Watched folder** | The operator works as usual. GloPTEM notices each saved file and matches it to the state log by time | Diffraction, 4D-STEM, EDS, EELS and Gatan data | Only sees saved files. Needs the PC clocks to agree |

Both depend on the **state log**: GloPTEM reads stage position and probe settings about once a second throughout the session. That gives us the probe history, the "you are here" marker, and the position for any file whose own metadata is incomplete.

`acquire_stem_data` (used for 4D-STEM) does not return its data, so those files always arrive by route B.

We build route A first, because it is the shortest path to something on the map.

## 4. Architecture

```
                     ┌─> state monitor ──> state log ─────┐
 Real microscope ────┼─> capture button ──> image ────────┼──> Session ──> Server ──> Live map
 (AutoScript)        └─> operator's software              │     ^   |
                              └─> saved files ─> watcher ─┘     |   v
                                                           Registration
```

Four rules keep it safe and dependable:

1. **All AutoScript code lives in one folder.** Nothing else talks to the microscope.
2. **Raw data is never modified.** Sessions link to raw files while live, and copy them in when closed.
3. **Reported positions are never overwritten.** Refined positions are stored alongside.
4. **GloPTEM must never hold up the operator.** Registration and previews run in the background. If GloPTEM stops, the experiment carries on.

### Proposed tools

| Job | Choice | Why |
|---|---|---|
| Microscope | AutoScript TEM client 1.17 | the official Python interface |
| Records | Pydantic | validation and JSON for free |
| Storage | SQLite | one file, saved as we go |
| Server | FastAPI with WebSockets | pushes updates to the map |
| Map | OpenSeadragon, plain JavaScript | deep zoom with rotated images, no build step |
| EMD and DM4 reading | RosettaSciIO | reads both; GPL-licensed, see section 10 |
| Registration | scikit-image or OpenCV | try classical methods before training anything |
| Quality | ruff, pyright, bandit, pytest | linting, types, security, tests |

## 5. The shared contract

We agree this first, because all five workstreams depend on it.

### Conventions
- **Units are SI everywhere:** metres, radians, seconds, volts. Convert only for display. AutoScript reports stage position in metres and radians.
- **Time** is UTC in ISO 8601 format. Record the clock offset between PCs at the start of every session.
- **Map frame:** x to the right, y up, with the origin at the centre of the first overview.
- **Pixel frame:** origin at the top left, x to the right, y down.
- **Rotation** is counter-clockwise positive in the map frame.
- **Missing values are `null`**, never zero or a guess.

### `MicroscopeState`: one row per reading

| Field | Meaning |
|---|---|
| `time` | when it was read |
| `stage` | `x`, `y`, `z`, `alpha`, `beta` |
| `beam_shift_m`, `image_shift_m` | deflector settings |
| `scan_rotation_rad`, `scan_fov_m` | STEM only |
| `mode` | TEM or STEM, imaging or diffraction |
| `voltage_v`, `defocus_m`, `convergence_angle_rad`, `camera_length_m`, `spot_size` | probe settings |
| `beam_blanked` | whether the sample was exposed |

Some settings exist only in certain modes or on certain microscopes. `gloptem check` reports which ones ours provides. For defocus, use the properties under `optics.focusing`; the older `optics.defocus` is deprecated.

### `Acquisition`: one row per image, pattern or spectrum

| Field | Meaning |
|---|---|
| `id`, `parent_id` | unique ID, and the lower-magnification image it sits in |
| `kind` | `image`, `diffraction`, `4dstem`, `eds`, `eels` |
| `route` | `capture` or `watched` |
| `time_start`, `time_end` | acquisition period |
| `raw_path`, `preview_path` | raw file, and small PNG for the map |
| `shape_px`, `pixel_size_m` | real-space size |
| `state` | the matching `MicroscopeState` |
| `state_match` | `exact`, `nearest` or `uncertain` |
| `placement_reported` | map centre and rotation from the microscope's values |
| `placement_refined` | centre, rotation, scale, confidence and method, or `null` |
| `extra` | other vendor metadata, kept as is |

### `Note`: one row per operator comment

`time`, `author`, `text`, the `MicroscopeState` at that moment, and optionally the `acquisition_id` it refers to.

### From pixel to map

```
map_xy = centre + R(rotation) · pixel_size · (col − col_centre, −(row − row_centre))

centre   = M · (stage_xy − overview_stage_xy) + shift correction
rotation = scan_rotation + fixed offset
```

`M` covers axis signs and the rotation between stage and image axes. `M`, the offset and the shift correction are **calibration for our microscope**. We measure them in Session 2; we do not assume them. They may differ between imaging modes.

Version 1 assumes an untilted sample. Acquisitions at high tilt are flagged, not corrected.

### Interfaces

```python
class Microscope(Protocol):
    def read_state(self) -> MicroscopeState: ...
    def capture(self, settings: CaptureSettings) -> CapturedImage: ...

def register(child: Image, parent: Image, initial: Placement) -> RefinedPlacement | None: ...
```

`register` returns `None` when it is not confident. A missing refinement is much better than a wrong one.

### Server API

| Endpoint | Purpose |
|---|---|
| `GET /api/session` | session name, overview, map extent, connection status |
| `GET /api/acquisitions` | all records |
| `GET /api/acquisitions/{id}/preview` | preview PNG |
| `GET /api/states` | state log over a time range |
| `POST /api/capture` | take an image now |
| `POST /api/notes` | add an operator note |
| `WS /api/events` | new state, acquisition or refinement |

The server listens only on the local machine by default, because it can trigger an exposure.

## 6. Codebase layout

```
GloPTEM/
├── GloPTEM.md                original concept
├── PLAN.md                   this plan
├── README.md                 install and quick start
├── pyproject.toml            package, dependencies, tool config
├── src/gloptem/
│   ├── cli.py                all `gloptem` commands           (ML 2)
│   ├── core/                                                   (Scope 1)
│   │   ├── models.py         MicroscopeState, Acquisition, Placement
│   │   ├── geometry.py       pixel, stage and map transforms
│   │   ├── calibration.py    constants for our microscope
│   │   ├── session.py        SQLite storage, save and resume
│   │   └── archive.py        close and verify a recording
│   ├── microscope/                                             (Scope 3)
│   │   ├── base.py           Microscope interface
│   │   ├── autoscript.py     the only file that imports AutoScript
│   │   ├── monitor.py        polls state, writes the log
│   │   └── check.py          connection and capability report
│   ├── capture/                                                (Scope 2)
│   │   ├── trigger.py        route A: capture button
│   │   ├── watcher.py        route B: new files in a folder
│   │   ├── readers.py        EMD and DM4
│   │   └── match.py          match a file to the state log
│   ├── registration/                                           (ML 1)
│   │   ├── match.py          locate child in parent
│   │   ├── worker.py         runs in the background
│   │   └── evaluate.py       score against known answers
│   └── server/                                                 (ML 2)
│       ├── app.py            API and live events
│       └── static/           map UI and stored browser libraries
├── tests/
│   └── recordings/           very small extracts of real sessions
└── docs/
    ├── calibration.md        how to measure the constants      (Scope 1)
    └── session_checklist.md  what to do at the microscope      (Scope 3)
```

**Do not commit:** full raw datasets, AutoScript packages or manuals, or microscope addresses. Share large data by shared drive, and cover these in `.gitignore`.

## 7. Working with the real microscope

### Recording method

Microscope time is limited, and five people cannot develop on it at once. Every session is therefore recorded well enough to play back later with `gloptem replay`. This is recorded data from our own microscope, not a simulation.

**The test of a good recording:** someone who was not in the room can replay it, see what was done in order, and find the raw data behind every item on the map.

#### What we record

| What | When | How |
|---|---|---|
| **Session details** | Once, at the start | Typed in: operator, sample, holder, microscope, purpose, software versions, calibration used |
| **Clock offsets** | Start and end | Difference between the GloPTEM PC and each PC that saves data |
| **Microscope state** | About once a second, all session | Automatic. Every reading is kept, including when nothing changes |
| **State around a capture** | Just before and just after each capture | Automatic. Shows whether the stage or probe moved during it |
| **Acquisitions** | As they happen | Automatic, by capture button or watched folder |
| **Operator notes** | Any time | Typed into the map, saved with the time, position and current state |
| **Gaps and errors** | As they happen | Automatic. A lost connection or failed reading is logged, never filled in |

Notes matter more than they seem to. "Sample drifting", "refocused" or "ignore the last image" cannot be recovered from the data afterwards.

#### How a session is stored

```
2027-01-20_test-sample_01/       date, sample, run number
├── session.sqlite               states, acquisitions, notes, gaps
├── session.json                 session details and clock offsets
├── raw/                         images from the capture button,
│                                plus watched files copied in afterwards
├── previews/                    small PNGs for the map
└── checksums.txt                written when the session is closed
```

- **Save immediately.** Each reading, image and note is written as it arrives, so a crash costs seconds, not the session.
- **Never edit the record.** Corrections are added as new entries. Raw files are never renamed or changed.
- **Link now, copy later.** During the session, watched files stay where the microscope software saved them. Copying large files while acquiring could slow the microscope PC.
- **Keep original filenames**, so files can be traced back to the microscope software.

#### Matching saved files to the state log

1. Wait until the file has stopped growing.
2. Read the acquisition time from its metadata. Use the file's modified time only if there is nothing better, and flag it.
3. Correct for the clock offset.
4. Attach the state readings that cover the acquisition.
5. Prefer the file's own metadata where it has it. If it disagrees with the state log, keep both and flag it.
6. If the stage moved during the acquisition, or there is no reading close enough, mark it **uncertain** for a person to check.

#### Procedure

**Before**
- [ ] Check free disk space on the GloPTEM PC and the data folder
- [ ] Run `gloptem check`, and confirm the state values match the microscope's own screen
- [ ] Record the clock offsets
- [ ] Fill in the session details
- [ ] Save one test file, and confirm that it appears on the map

**During**
- [ ] Take the overview first, then work up in magnification, with each image inside the last
- [ ] Let the stage settle before acquiring
- [ ] Add a note for every change of plan, problem or bad image
- [ ] Return to one **reference feature** at the start, the middle and the end, to measure drift and stage error
- [ ] Retake the overview if the sample moves or changes noticeably

**After**
- [ ] Record the clock offsets again
- [ ] Run `gloptem close`, which copies in the watched files and writes checksums
- [ ] Run `gloptem verify`, and resolve anything missing or uncertain while people still remember
- [ ] Replay the session on a different PC
- [ ] Copy it to the shared drive, keeping the originals until that copy is verified

#### When a recording counts as usable

- Every acquisition has a raw file, a time and a position, or is clearly marked as uncertain
- Gaps in the state log are listed
- The reference feature was imaged at least twice
- It replays from start to finish on another PC

### Safety
- **No stage moves and no lens changes.** Version 1 only reads state and takes images.
- **Only a person can trigger an exposure**, using the capture button. Nothing is captured automatically.
- **The responsible operator is present** whenever GloPTEM connects, and can disconnect it at any time.
- **Start on a robust test sample**, not on anything precious or beam-sensitive.
- **Stage control needs its own reviewed plan**, with limits and a confirmation step, before anyone writes it.

### Microscope sessions

| Session | Goal | Bring back |
|---|---|---|
| **1. Connect and record** | Run `gloptem check`, log state while the operator works, capture an overview and nested images | Our first recording, and a list of which settings are available |
| **2. Calibrate** | Image one feature at several stage positions, rotations and magnifications. Run the first live map | Axis signs, rotation, and the size of the stage error |
| **3. Full rehearsal** | Run a real experiment with all features on | A list of bugs, and a backup recording of the demo |
| **4. Demo** | The real thing | The finished session |

Test everything possible on a recording first, so that microscope time goes on what only the microscope can tell us.

## 8. Who owns what

| Role | Name | Owns | At the microscope |
|---|---|---|---|
| **Scope 1** | _tbc_ | Record format, geometry, calibration, storage, merging | Runs calibration |
| **Scope 2** | _tbc_ | Capture button, folder watcher, file readers, experiment design | Operates the microscope |
| **Scope 3** | _tbc_ | AutoScript connection, state monitor, safety | Runs GloPTEM |
| **ML 1** | _tbc_ | Live registration and its evaluation | Checks matches as they arrive |
| **ML 2** | _tbc_ | Server, live map UI, command line | Watches the map, notes usability problems |

### Team milestones

| | Milestone | Done when | Needs microscope |
|---|---|---|---|
| **M0** | Contract agreed | The record format is merged, with one hand-written example | No |
| **M1** | Connected and recording | Session 1 meets the "usable" test in section 7 | **Session 1** |
| **M2** | Live map | The marker follows the stage, and captured images appear on the map within seconds | **Session 2** |
| **M3** | Full context | Files saved by the operator also appear, linked to the probe timeline | Recording, then Session 3 |
| **M4** | Self-correcting map | New images snap into place during the session | Recording, then Session 3 |
| **M5** | Demo ready | A full experiment runs without a restart | **Session 3** |

**M0 to M3 plus M5 are the minimum demo.** M4 is the most impressive addition. If registration is not reliable in time, the map uses calibrated stage positions.

### Scope 1: geometry and core

| For | Deliverable | Done when |
|---|---|---|
| M0 | `models.py` and the hand-written example | All five have reviewed it |
| M1 | Session storage with save and resume, plus `close` and `verify` | Killing the program loses no saved data, and `verify` finds a deliberately removed file |
| M2 | Geometry code and calibration procedure | The same feature, imaged at different stage positions, lands in the same place on the map |
| M3 | Positions for diffraction and spectra | Points and areas are placed correctly |
| M4 | Refined positions stored beside reported ones | The map can switch between them |
| M5 | Stable main branch | A fresh install works on the microscope-side PC |

### Scope 2: capture and data

| For | Deliverable | Done when |
|---|---|---|
| M0 | Session 1 booked, test sample chosen, saving software and formats confirmed | The whole team knows the date and the plan |
| M1 | Capture button logic (route A) | An overview is saved as a valid record |
| M2 | Nested captures at several magnifications | Each has a correct pixel size and parent |
| M3 | Folder watcher and readers (route B) | Files are picked up only once fully written, and matched to the right state |
| M4 | Hand-marked true positions for real images | ML 1 can score against them |
| M5 | Demo experiment | Rehearsed from start to finish |

### Scope 3: microscope connection and probe history

| For | Deliverable | Done when |
|---|---|---|
| M0 | AutoScript installed, licence and network access confirmed | We know which PC will run GloPTEM |
| M1 | `gloptem check` and the state monitor | State is logged for a full session without disturbing the operator, with any gaps marked |
| M2 | Live stage and field-of-view updates | The map marker keeps up with the stage |
| M3 | Probe history lookup | Returns the state for any time or acquisition |
| M4 | Change alerts, such as a large defocus change | Shown on the timeline |
| M5 | Reconnection and session checklist | Recovers from a dropped connection without losing data |

### ML 1: registration

| For | Deliverable | Done when |
|---|---|---|
| M0 | Test set cut from existing real TEM images, with known shift, rotation and scale | True answers are known for every pair |
| M1 | Classical baseline | Scored on the test set |
| M2 | Baseline run on Session 1 images, with a confidence score | We know how it performs on our own microscope |
| M4 | Background registration during a session | Meets the targets below without slowing the map |
| Stretch | Learned matching | Only if it beats the baseline on the same data |

**Proposed targets [decide]:** median error of 2 parent pixels or less, fewer than 5% of accepted matches wrong, and a result within 10 seconds.

**Approach:** use the reported position and measured stage error to limit the search area, rescale the new image to the parent's pixel size, then match. Register through intermediate magnifications rather than jumping straight to the overview.

### ML 2: server, live map and command line

| For | Deliverable | Done when |
|---|---|---|
| M0 | Map prototype with one image | Pan and zoom work |
| M1 | Server and `gloptem replay` | A recording plays back on the map |
| M2 | Live marker, footprints, capture button, note box, connection status | Usable by the operator without help |
| M3 | Data panel and probe timeline | Selecting a time highlights its acquisitions, and the reverse |
| M4 | Reported/refined switch and confidence display | The improvement is visible on screen |
| M5 | Fixes from the rehearsal | The operator is happy to use it in the demo |

### Hand-offs to watch

| From | To | What |
|---|---|---|
| Scope 1 | everyone | record format (M0) |
| Scope 3 | Scope 2 | working AutoScript connection (M1) |
| Session 1 | everyone | first real recording (M1) |
| Session 2 | ML 1 | measured stage error, which sets the search area (M2) |
| Scope 2 | ML 1 | hand-marked positions (M4) |

## 9. Ways of working

- **Branches:** short-lived, one per task. Merge by pull request with one reviewer.
- **`main` always works.** Replaying the latest recording must succeed before anything is merged.
- **Freeze code before each microscope session.** Take a tested version, and avoid writing new features at the microscope.
- **Two people review** any change in `microscope/`, one of them a microscope user.
- **Contract changes:** tell the whole team, then update `models.py`, the example and this file together.
- **Debrief after each session:** what worked, what broke, what to record next time.

```bash
ruff check --fix . && ruff format .
pyright
bandit -q -r src
pytest --cov
```

## 10. Open decisions

| Decision | Suggestion | Owner |
|---|---|---|
| Microscope session dates | Book all four now; the milestones follow from them | Scope 2 |
| Who takes which role | Give ML 2 to whoever has any web or dashboard experience | all |
| Which PC runs GloPTEM | One that can reach both the microscope and the data folder | Scope 3 |
| AutoScript licence and version on our microscope | Confirm before Session 1; this plan is based on client 1.17 | Scope 3 |
| What the operator saves, and where | Find out which software and formats are used for each data type | Scope 2 |
| Test sample | Robust, with distinctive, non-repeating features at every magnification | Scope 2 |
| Registration targets | As proposed in section 8 | ML 1 |
| Project licence | Decide before publishing: depending on RosettaSciIO (GPL) may limit the choice | Scope 1 |

## 11. Risks

| Risk | Effect | Response |
|---|---|---|
| AutoScript not licensed, or not reachable from our PC | No live state | Check this first. Fallback: watched folder only, using metadata in the files |
| Too little microscope time | Slow progress | Record everything, and develop on recordings |
| Microscope unavailable on demo day | No live demo | Replay the Session 3 recording, and say that it is a recording |
| Stage error larger than the field of view | Images in the wrong place | Measure it in Session 2; registration; intermediate magnifications |
| Wrong axis sign or rotation | Map looks plausible but is wrong | Check against a recognisable feature before M2 is signed off |
| PC clocks disagree | Files matched to the wrong state | Record the offset at the start and end; prefer the file's own metadata |
| State readings pause while the microscope is acquiring | No state for that period | Read just before and after each capture; mark the gap. Test in Session 1 |
| Files picked up while still being written | Corrupt or missing data | Wait until the file size stops changing |
| State polling interferes with the microscope | Disturbs the experiment | Start slowly, watch for side effects in Session 1, make the rate adjustable |
| Repeating structures, such as lattices, match in several places | Confident wrong matches | Reject ambiguous matches; use intermediate magnifications |
| Sample drifts or is damaged during the session | Older map areas no longer match | Show the age of each image; retake the overview when needed |

## 12. Kickoff checklist

- [ ] Confirm the AutoScript licence, version and network access
- [ ] Book the microscope sessions
- [ ] Assign the five roles
- [ ] Agree section 5
- [ ] Confirm that everyone can push to the repo
- [ ] Choose the test sample
- [ ] Scope 1 creates the package skeleton
- [ ] Scope 3 writes `gloptem check`, ready for Session 1
