# GloPTEM: noahschnitzer's plan

> One of several independent proposals, to be merged into a shared plan. It does not replace the root
> [PLAN.md](../../PLAN.md).

Status: draft, 2026-12-15. Nothing is implemented yet.

This merges the project notes ([GloPTEM.md](../../GloPTEM.md)) with the earlier
[Hackathon Plan](https://claude.ai/artifact/RS2YEbPQPNWbJ2BwYdKNUW), revised after checking its
microscope-facing claims against published sources. [What changed](#what-changed-from-the-earlier-plan)
lists the differences. Points taken from FinHardy's root plan are listed
[near the end](#relation-to-finhardys-plan). Items marked **(verify)** still need checking on the instrument.

**Settled:** placement that survives tilt and slips is the core result, and reported stage position is never
enough by itself. Modelling and computation are in Python. The interface is in TypeScript. A geometry
simulator is used for testing, alongside recordings of real sessions.

## Working context

- **Instrument:** probe-corrected Spectra 300, available during the project.
- **Specimens:** mostly single crystals and thin films, occasionally polycrystalline. Several preparation
  types, with **FIB lamellae as the first case**.
- **In situ:** cryo and biasing.
- **Tilt:** typically a few degrees.
- **Accuracy:** as good as the data supports. No step in the design should impose a lower limit.
- **Corrector:** its output gives the starting state only. It needs a standard sample, so it cannot be
  run during an experiment.
- **EELS and 4D-STEM:** both mainly through the Gatan K3 and GMS. Not a first-order goal, but the design
  must not make them hard to add.

## Goal

A STEM session produces scattered images, spectra and diffraction patterns with no shared spatial
context. **GloPTEM's main job is to put every acquisition in the right place on the specimen, and keep it
there** when the specimen is tilted, the stage slips, or the holder moves during an in situ experiment.

In priority order:

1. **Correct placement in a global context.** A geometric model of the experiment links every image to
   one specimen-fixed map, whatever the stage reading says.
2. **Correlation and navigation.** Find every signal collected from a region, see what has been covered,
   and later return to it.
3. **Experiment state alongside the map.** Probe shape, focus and in situ conditions over time, giving a
   fuller model of the experiment. Useful, but not the key result.

### Minimum viable demo

Load an overview and nested Velox images that include a tilt change and a stage slip. The stage-only
placement is visibly wrong; GloPTEM's placement puts the images back on the right features and shows how
certain it is. It also runs on a laptop from simulated or recorded data.

### Not in the first version

Conventional TEM modes, moving the stage or changing lenses, full 3D reconstruction, specimens that
deform substantially, and quantitative aberration measurement.

## Architecture

**Python does the modelling, computation and instrument access. TypeScript does the visualisation and
interaction.** The boundary is a typed web API.

```
 Python backend (one package)                                  TypeScript UI (browser)
 ┌──────────────────────────────────────────────────────┐     ┌──────────────────────┐
 │ Sources                 Session          Modelling   │     │ specimen map         │
 │  AutoScript state log ─▶ SQLite      ◀─▶ geometry    │ API │ stage/solved toggle  │
 │  operator capture     ─▶ observations    matching    │◀───▶│ drag and point-pick  │
 │  folder watcher       ─▶ matches         pose solver │ WS  │ timeline             │
 │  replay, simulator    ─▶ solutions       probe       │     │ capture, notes       │
 └──────────────────────────────────────────────────────┘     └──────────────────────┘
```

| Job | Choice |
|---|---|
| Records and API | Pydantic models, FastAPI, WebSocket for live updates |
| Storage | SQLite |
| Geometry and solving | NumPy and SciPy |
| Matching | scikit-image or OpenCV; classical methods first |
| File reading | RosettaSciIO for `.emd` and `.dm4` |
| Interface | React, TypeScript, Vite, deck.gl |

- **One definition of every record.** The Pydantic models generate the API description, and the TypeScript
  types are generated from it.
- **The browser does no geometry.** It draws solved transforms and sends back what the user did: a drag, a
  pair of matching points, an accepted or rejected match. The solver turns these into constraints.
- **Interaction stays fast.** A dragged image moves at once in the browser; the solved result follows.
- **Matching and solving run in the background** and never hold up capture, logging or the operator. If
  GloPTEM stops, the experiment carries on.
- **Images are served as previews or tiles**, never as JSON.
- **It works offline.** Microscope PCs often have no internet, so the built interface ships with the Python
  package. Only people developing the interface need Node.
- **Sources can run on another PC**, such as the Gatan PC, and send events to the same backend.

The server listens on the local machine only by default, because it can trigger an exposure. Access from
another machine must be switched on and use a token. Electron packaging can come later.

### Commands

```bash
gloptem check --host <scope-ip>                           # what can be read here; changes nothing
gloptem live ./session --host <scope-ip> --watch <folder>
gloptem open ./session
gloptem close ./session                                   # copy raw files in, write checksums
gloptem verify ./session                                  # is the recording complete?
gloptem replay ./session                                  # play back a recording for development
gloptem simulate ./session                                # generated session with known true positions
```

### Where each kind of information comes from

| Information | Source | Why |
|---|---|---|
| Velox images and EDS | Watch the save folder for `.emd` | The operator works as usual; no extra exposure |
| Overview and linking images | Capture button, through AutoScript | Arrives with its metadata; only a person can press it |
| Stage, focus and stigmators over time | Poll AutoScript at about 1 Hz | Fills the gaps between acquisitions |
| **True position and motion** | Matching between overlapping images | The stage reading cannot show slips or drift |
| EELS and 4D-STEM (later) | Gatan connector, files first | Acquired in GMS with the K3 |
| Operator notes and in situ events | Typed into the interface | Cannot be recovered afterwards |
| Probe shape | Computed from suitable STEM images | No extra exposure |

File watching alone is enough for the minimum demo. AutoScript adds what happened between images.

### Simulator and recordings

Both are needed, for different reasons:

- **Simulator:** the only source with *known* true positions. It creates a lamella and injects tilt, slips,
  drift and noise. It tests geometry and solving; it does not imitate a microscope or AutoScript.
- **Recordings:** show whether the method works on real contrast, noise and stage behaviour. Every microscope
  session is recorded well enough to replay. Results on recordings decide what is ready.

## Microscope integration

### AutoScript TEM

Call names, units and pitfalls are in the team guide, [docs/autoscript.md](../autoscript.md), checked against
client **1.17** but not yet run on our microscope. That guide is the reference; this section covers only what
GloPTEM's geometry needs. Client 1.17 needs Python 3.11 or newer.

| Need | Path from `microscope` | Used for |
|---|---|---|
| Stage position | `specimen.stage.position` (`.x .y .z .a .b`) | Starting estimate of pose |
| Stage moving | `specimen.stage.is_moving` | Reject positions read during a move |
| Holder | `specimen.stage.get_holder_type()` | Whether beta tilt exists |
| Scan geometry | `optics.scan_field_of_view`, `optics.scan_rotation` | Image scale and rotation |
| Beam shift | `optics.deflectors.beam_shift` | Image moved while the stage did not |
| Focus | `optics.focusing.stem.objective.defocus` | Probe; also a clue to height changes |
| Convergence | `optics.convergence_angle` | Probe; may be unavailable |
| Mode | `optics.optical_mode`, `optics.projector_mode` | Which values are valid |
| Beam blanked | `optics.blanker.is_beam_blanked` | Whether the specimen was exposed |
| High tension | `source.acceleration_voltage.value` | Once per session |

Stigmator values are listed in the 1.12 release notes as `optics.stigmators.condenser_stigmator`, but are not
in the guide, so **(verify)** against the installed client. On a corrected instrument, the operator's
stigmation may act through the corrector and not appear there at all.

**Reading state**

- **Everything is SI:** metres, radians, seconds, volts. Stage tilts are in radians.
- **Read each value separately** and store `null` if it fails. What is available depends on the mode.
  [The example script](../../examples/autoscript_read_state.py) already does this and is the starting point
  for the state log.
- **Reading and writing look alike.** `x = microscope.optics.scan_rotation` reads;
  `microscope.optics.scan_rotation = x` changes the instrument. Version 1 never assigns to a microscope
  property, and review checks for it.
- **Use one connection**, with all calls through one place, so polling and capture do not collide.
- **Polling may pause during an acquisition (verify).** Read state just before and just after each capture,
  and record gaps as gaps.

**Images**

- **There is no notification of the operator's own images.** AutoScript returns only what it acquires
  itself. Never poll by acquiring: it would expose the specimen and compete with the operator.
- **Capture** uses `acquisition.acquire_stem_image(DetectorType.HAADF, size, dwell)`. It blocks until
  finished: about `size² × dwell`, or 2 s for 1024 pixels at 2 µs.
- **The returned image carries its own metadata**, including pixel size
  (`metadata.binary_result.pixel_size`), stage position (`metadata.stage_settings.stage_position`) and scan
  rotation (`metadata.scan_settings.scan_rotation`). Prefer these to the state log. Any part can be `None`.
- **Save captures as TIFF**, which keeps the metadata. PNG does not.
- **Dwell and start time matter here.** The geometry uses them to model drift during the scan.

**What to establish on the microscope first**, because placement depends on it:

1. Which way the image moves for positive stage x and y
2. Which direction of scan rotation is positive
3. Whether reported positions match the microscope's own screen
4. Whether state can be read during a scan, and whether polling disturbs anything

Record the answers in the table at the end of the guide.

**Structure:** only `microscope/autoscript.py` imports AutoScript, and does so inside a function, so
everything else runs without it. Unit tests use a small fake with the same attribute paths, including values
that raise errors.

### Safety

- **No stage moves, and no changes to lenses, deflectors or detectors** in version 1.
- **Only a person triggers an exposure.** GloPTEM can suggest a linking image; the operator decides.
- **The responsible operator is present** whenever GloPTEM connects.
- Microscope addresses, AutoScript packages and manuals are never committed.

### Velox files

RosettaSciIO reads Velox `.emd`, including `Stage.Position.x/y/z`, `Stage.AlphaTilt` and
`Stage.BetaTilt`.

**Use `original_metadata` for stage position, not the mapped `metadata`.** The mapped values are
rounded to six decimals in metres, which is 1 µm: larger than many high-magnification fields of view.

Other points:

- Wait until a file has stopped growing and opens cleanly before ingesting it.
- Match each file to the state log using its own acquisition time, corrected for the clock offset. Mark the
  match `exact`, `nearest` or `uncertain`; it is uncertain if the stage was moving or no reading is close.
- If the file and the state log disagree, keep both and flag it.
- One `.emd` can hold several signals. Group them as one acquisition with several datasets.
- Pruned Velox files keep spectrum images in a format RosettaSciIO cannot read.
- Scan rotation and shift keys **(verify)** by dumping the metadata of a real file.

### Gatan (later, but designed for now)

EELS and 4D-STEM come from the K3 through GMS, so this is a second connector, not just another file type.
It emits the same events, and the core needs no changes. What it has to handle:

- **A separate computer.** The Gatan source must be able to run on its own PC and send events to the backend,
  or the backend watches a shared folder.
- **A separate clock.** Measure and store the offset from the microscope PC.
- **A separate scan system (verify).** If GMS drives the scan for these datasets, its rotation, flips and
  pixel calibration can differ from Velox's. Calibration is therefore stored per scan system.
- **Missing position.** Which stage tags GMS writes depends on the installation **(verify)**. Otherwise
  take position from the AutoScript state log by timestamp.
- **Survey images.** A spectrum image or 4D scan is placed by its survey image plus the scan region
  within it, where GMS saves both.
- **Very large files.** Read headers and build previews lazily; never load or hash a full 4D dataset
  during a session.

Start with `.dm4` files through RosettaSciIO. Add a script inside GMS only if files lack something needed.

## Experiment geometry

This is the core of the project and its main technical risk. The stage reading is treated as *evidence*
about where the beam was, not as the answer.

### Frames

| Frame | Fixed to | Used for |
|---|---|---|
| **Specimen** (3D, metres) | The specimen itself | The map; everything is stored here |
| **Lab** (3D, metres) | The microscope column, z along the beam | Where the stage puts the specimen |
| **Image** (pixels) | One acquisition | Raw data |

Fixing the map to the specimen is the key choice. If the holder moves, the specimen's *pose* changes and
the map does not.

Conventions are shared with the team: SI units in storage and the API, converted only for display; UTC times;
map x right and y up; pixel origin top left; rotation counter-clockwise positive.

### Forward model

A specimen point **X** appears in the lab frame, then in the image, at:

```
X_lab = R(α, β) · X + T(x, y, z) + d(t)
pixel = centre + (1/p) · F⁻¹ · R(−θ) · ( [X_lab]xy − B · b )
```

- `R(α, β)`: holder tilt, with both angles allowed a small correction to the reported value
- `T`: stage translation, through calibrated axes and signs
- `d(t)`: **the motion the stage does not report**: slip, drift, holder movement
- `b`, `B`: beam shift and its calibration
- `θ`, `F`, `p`: scan rotation including its fixed offset, flips and pixel size, for that scan system

Tilt-axis order, tilt centre, and whether stage x/y move with the tilt are instrument conventions
**(verify)**, set by the calibration moves.

Because `d(t)` is evaluated at the time each pixel was recorded, steady drift during a scan is part of the
model: it shears or stretches the image and the result is still an affine transform.

An image is placed by running this backwards: follow the beam from each pixel to the specimen surface.
The surface starts as a plane with its own height and slope. For a plane this gives an affine transform,
so tilted images are stretched correctly and still simple to draw. A height map can replace the plane later.

### What each disturbance does

| Disturbance | Appears as | Handled by |
|---|---|---|
| Tilt | Foreshortening by cos(τ) perpendicular to the tilt axis | `R(α, β)` |
| Specimen off the tilt axis, or uneven | Sideways shift that changes with tilt | Surface height, fitted |
| Stage slip or backlash | Sudden offset, then constant | A step in `d(t)` |
| Thermal or mechanical drift | Smooth motion | A slowly varying `d(t)` |
| In situ change (cooling, biasing) | Fast motion near an event | `d(t)` allowed to move more around it |
| Beam shift | Image moves, stage reading does not | `b` |
| Steady drift during one scan | Shear or stretch within an image | `d(t)` at each pixel's time |
| Jump or vibration during one scan | Torn or jagged lines | Flagged; not corrected at first |

### What limits accuracy at a few degrees of tilt

Worked values for a 5° tilt:

| Effect | Size | Consequence |
|---|---|---|
| Height offset of 1 µm from the tilt axis | 87 nm sideways | Dominant. Height must be fitted, not assumed |
| Foreshortening across 10 µm | 38 nm | Small, but matters when linking to the overview |
| Top to bottom of a 50 nm thick lamella | 4.4 nm | A feature's position depends on its depth |
| 1% pixel-size error across 1 µm (any tilt) | 10 nm | Pixel size must be refined for each magnification |

The third row is a real limit on what a "position" means in projection. Positions are defined at one
reference depth, and the thickness term is included in the uncertainty when images at different tilts are
compared.

### Solving for placement

1. **Predict.** Place a new acquisition immediately from the stage reading and the latest `d(t)`.
2. **Match.** Compare it with images that overlap the predicted area, first warped to the same scale,
   rotation and tilt.
3. **Solve.** Fit all poses together so that the matches agree, with stage readings and tilt angles as
   soft constraints. Use a robust fit so one bad match cannot pull the map apart.
4. **Update.** New evidence can correct earlier placements too. A match back to the overview fixes
   everything since the last good match.

The matcher returns nothing when it is not confident: a missing match costs some accuracy, while a wrong one
misplaces everything linked to it.

Each placement records what supports it (stage only, matched, or manual) and its uncertainty. With no
recent match, uncertainty grows with time, and faster after a tilt or in situ event. When the evidence
conflicts, the interface says so instead of choosing silently.

Manual correction is part of the model: dragging an image onto its feature adds a strong constraint, and
everything linked to it moves accordingly.

### Reaching high resolution

Placement accuracy has two parts, always reported separately:

- **Absolute:** position in the global map. It is limited by the chain of matches back to the overview,
  and usually by the coarsest image in that chain.
- **Relative:** position between two overlapping images. This can be far better, down to a fraction of a
  lattice spacing when both resolve the lattice.

To let good data reach its potential:

1. **Work from coarse to fine.** Each match narrows the search for the next magnification.
2. **Use the lattice last.** Once the uncertainty is clearly below half a lattice repeat, the lattice
   removes the remaining error. Before that, keep the few possible positions as alternatives.
3. **Use the crystal as a ruler.** Where the substrate's lattice is known, its measured spacing and angles
   refine pixel size, rotation and shear for that image. Allow for strain, and thermal contraction in cryo.
4. **Keep full precision.** Solve in double precision. The browser draws each image relative to a local
   origin, because single-precision coordinates would otherwise add visible error.
5. **Never average uncertainty away.** A low-resolution image keeps a wide uncertainty, and cannot loosen a
   good match between sharper ones.

### Cryo, biasing and FIB lamellae

**FIB lamella (first case).** It offers good landmarks: the outline, protective layer, film interfaces,
thickness steps and the mounting post. Model it as a plane first. Lamellae often bend, so a smoothly curved
surface is the first upgrade when the fit errors show a pattern. In a cross-section, interfaces fix position
*across* the layers well and *along* them poorly; defects, edges and thickness changes must supply the rest.

**Cryo.** Expect large motion during cooling, then slower drift that may never fully settle, and jumps after
refilling or large moves. Stage readings from before cooling should carry little weight afterwards. Ice and
contamination build up and change contrast, so match against recent images and prefer fixed edges.

**Biasing.** Expect small shifts or jumps when the voltage changes. They may come from specimen motion or from
the field deflecting the beam; one image cannot tell them apart, and `d(t)` absorbs both. The bias may also
change the specimen itself, such as its domain contrast, so interfaces and edges are safer than features that
are expected to respond.

For both, cooling, refill and voltage steps are logged as events, entered by hand at first.

### Matching on these specimens

- **Lattice images can match in the wrong place.** An atomic-resolution image of a single crystal fits
  equally well at every lattice repeat. Filter out the lattice for the first match, using interfaces,
  edges, defects and thickness contrast, and search only within the predicted uncertainty.
- **Contrast changes with tilt.** Even a few degrees takes a crystal well off a zone axis. Prefer matches between
  neighbouring tilts, and features visible in HAADF at all tilts, such as edges and interfaces.
- **Scale gaps are hard.** Link overview to atomic resolution through intermediate magnifications.
- **Featureless areas stay uncertain.** A uniform film may offer nothing to match along the layer. The
  uncertainty is then long in that direction, and is drawn that way.
- **In situ changes can alter the specimen itself.** Weight recent images more, and let the operator mark
  a new overview as the reference while keeping the link to the old one.

A quick low-magnification image after a tilt, slip or in situ step is the most valuable thing the operator
can add. When uncertainty exceeds the field of view, GloPTEM
suggests one, and the operator can take it with the capture button.

### Spectra and 4D-STEM

These inherit placement from their simultaneous or survey image, plus the scan region within it.

### How correctness is measured

- **Simulation:** error against the known position, with injected tilts, slips, drift and bad matches.
- **Real data:** leave some matches or hand-marked features out of the fit and measure the error on them.
- **Return test:** go away, tilt, come back, and check that the same feature lands in the same place.
- **Accuracy against resolution:** plot the error against each image's pixel size. Errors that stop improving
  as pixels shrink reveal a limit in the model, not the data.
- **Honest uncertainty:** true positions fall inside the stated range about as often as claimed.

Always report the stage-only error next to the solved error.

**First targets for nested images** (from FinHardy's plan): median error of 2 pixels or less in the coarser
image, fewer than 5% of accepted matches wrong, and a result within 10 seconds. These are a floor to pass, not
a limit; sharper overlapping images should do far better.

## Probe shape (supporting)

A rough record of how the probe changed, shown on the same timeline as the geometry. It must never delay
or block placement.

The two support each other modestly: the geometry gives specimen height and tilt, which predict part of
the focus change between images; and a degraded probe warns that a match may be less reliable.

**Method.** The specimens are mostly single crystals, so an image FFT has discrete Bragg peaks and no smooth
envelope. For lattice-resolved HAADF images, measure:

- how much high-order peaks weaken relative to low-order ones (probe broadening)
- whether symmetry-equivalent peaks become unequal (astigmatism with defocus, drift or mistilt)

Report both relative to the sharpest image of the same material and orientation, analysing film and
substrate separately. Where there is amorphous material or many small grains, fit an elliptical envelope as
a cross-check.

**Starting state.** Corrector output is stored with its measurement time and shown with its age. It comes
from a standard sample and cannot be repeated during the experiment.

**Later, if the descriptor proves useful:** fit defocus (C1), twofold astigmatism (A1) and a blur to the
peaks, holding higher-order terms at the corrector values, and draw the estimated probe. This needs a focus
series, because one image cannot give the sign of defocus or separate astigmatism cleanly.

**Main limits.** Thickness, mistilt, channelling and drift also change peak heights, so comparisons across
different tilts are not reliable. Images that do not resolve the lattice are reported as "not measurable".

## Data model

```
Session        id, name, created, reference_overview_id, stage_calibration, clock_offsets,
               surface{type, height, slope, curvature?, reference_depth, thickness?},
               high_tension
ScanSystem     name (Velox, GMS), rotation_offset, flips, pixel_scale per magnification
Acquisition    id, scan_system, route (capture, watched), time_start, time_end, modality,
               source_path, datasets[], state_match (exact, nearest, uncertain),
               stage{x,y,z,alpha,beta} as reported, pixel_size, shape, scan_rotation,
               scan_timing, beam_shift, optics{}
Match          image_a, image_b, transform, uncertainty, method, accepted
Event          time, kind (tilt, slip, cooling, refill, bias, gap, error), detail
Note           time, author, text, acquisition_id?
PoseSolution   version, created, per acquisition: pose, d(t), tilt correction,
               image-to-specimen affine, absolute and relative uncertainty,
               alternatives[], support, conflicts
StateSample    time, stage{}, optics{defocus, stigmator, ...}, in_situ{}?, source
ProbeEstimate  acquisition_id, region, sharpness, anisotropy, angle, quality, reference_id
CorrectorState aberrations{}, measured_at, source_file?
```

Reported values are never overwritten. Solutions are versioned, so a placement can be traced to the
matches behind it and recomputed as the solver improves.

Modalities: STEM image, EDS, EELS, 4D-STEM, and single diffraction patterns (CBED, Ronchigram).
Diffraction has reciprocal-space pixels, so its footprint comes from the probe position or scan area,
never from its pixel size.

### Session folder and recording

```
2027-01-20_lamella_01/
  session.sqlite    acquisitions, matches, solutions, states, events, notes
  session.json      operator, specimen, holder, software versions, calibration, clock offsets
  raw/              captures at once; watched files copied in when the session is closed
  previews/         images for the map
  checksums.txt     written when the session is closed
```

- **Save as it arrives,** so a crash loses seconds. `gloptem live` can resume an existing session.
- **Link now, copy later.** Copying large files during acquisition could slow the microscope PC. Very large
  4D datasets may stay linked, and the record says so.
- **Never edit the record.** Corrections are new entries, and raw files keep their names.
- **Log gaps and errors** instead of filling them in.
- **A recording is good enough** when someone who was not there can replay it and find the raw data behind
  every item on the map.

OME-Zarr export can come later for images; spectra and 4D data need separate thought.

## User interface

React and TypeScript, built with Vite. The map uses deck.gl with a flat orthographic view, which handles
zooming from a wide overview down to nanometres, rotated images and many footprints. Positions are
shown in µm or nm, whichever suits the zoom.

- **Map:** drawn in the specimen frame, with acquisitions in place as images or outlines, coloured by
  modality
- **Uncertainty:** absolute and relative, shown for every footprint, with line style for stage-only, matched or manual
- **Stage versus solved:** a toggle that moves each image between where the stage said it was and where it
  belongs
- **Live position:** a marker and field-of-view outline following the predicted beam position, with its
  uncertainty
- **Capture and notes:** a capture button that shows the exposure time first, and a note box
- **Correction:** drag an image, or pick matching points in two images; accept or reject matches
- **Markers:** fixed screen size, because small footprints vanish when zoomed out
- **Timeline:** unreported motion `d(t)`, tilt and in situ events, with probe sharpness as an optional track
- **Acquisition list and details:** linked to the map, with preview, reported and solved position, and
  supporting matches

Flags cover placement first: suspected slip, conflicting matches, and uncertainty larger than the field of
view.

## Build order

Each phase ends in something that works. Cut from the bottom.

| Phase | Deliverable | Done when |
|---|---|---|
| 0. Skeleton | Python backend, TypeScript interface, shared records, `gloptem check` | A test event reaches the browser, and the team has agreed the records |
| 1. Geometry | Forward model with tilt, height and scan timing; simulated lamella with known poses, slips and drift; map | Undisturbed simulated images, tilted ones included, land exactly right |
| 2. Real sessions | `.emd` ingest, folder watcher, recording and replay, calibration | A real session replays on another PC, placed as well as stage readings allow |
| 3. Matching and solver | Nested image matching, joint fit, uncertainty, manual correction | **Minimum demo:** injected slips and drift are recovered; real error is well below stage-only |
| 4. Precision | Matching across a few degrees of tilt, fitted height and slope, pixel-size refinement, lattice-level alignment | One feature stays in place through a real tilt series, and error keeps falling with pixel size |
| 5. Live and in situ | Live map, capture button, events, time-varying `d(t)` | Placement survives a voltage step and a cryo drift series, real or simulated |
| 6. Probe descriptor | Peak-based sharpness and anisotropy on the timeline | A real focus or stigmator change is visible |
| 7. Gatan connector | K3 EELS, then 4D-STEM, from `.dm4` files | Both appear on the same map at the right scan region |
| 8. Probe model | C1/A1 fit from the corrector state | Known focus steps are recovered within the reported range |

The AutoScript state log does not wait for phase 5: the example script can record state from the first
microscope session.

Phases 1 to 5 are the project. **Matching and solving are not optional.** If time is short, improve phase 3 before starting phase 6. After phase 1,
file ingest, matching and the map interface can proceed in parallel.

### First microscope session

Go as early as possible; it needs no GloPTEM code, and its data decides phases 2 to 5. On a FIB
lamella:

1. **Nested set:** overview, intermediate and atomic-resolution images of one area, saved from Velox.
2. **Calibration moves:** one feature at three or more non-collinear stage positions, then with beam shift,
   then at two scan rotations.
3. **Tilt series:** the same area every degree or so to about ±5° in alpha, then beta if available, with a low and an intermediate
   magnification image at each. Include a feature that can be recognised throughout.
4. **Return test:** move far away and tilt, come back to the same stage reading, and image again. This
   measures real slip and backlash.
5. **Drift series:** repeated images of one area after a large move. If possible, repeat with the biasing
   holder across a voltage step, and with the cryo holder after cooling and after a refill.
6. **AutoScript check:** confirm the licence and version, run the read-only example while the operator works in
   Velox, and answer the four questions in the AutoScript section. Ideally do this first, so that everything
   above has a state log.
7. **If time allows:** corrector output with its time; a short focus and stigmator series on one
   lattice-resolved area; one small K3 EELS and one 4D-STEM dataset with survey images.

Throughout: record the clock offset at the start and end, note every problem as it happens, and return to one
reference feature at the start, middle and end.

### Later

Electron packaging, click-to-return navigation, Ronchigram analysis, live GMS scripting, curved
surfaces, height maps and tomography, deforming specimens, correction of jumps within a scan, thickness maps,
OME-Zarr export, suggested next targets.

Navigation is the first feature that moves hardware. It needs its own
reviewed plan, with limits, a visible target and confirmation each time. **Do not use AutoScript's
`..._move_safe` calls for this without thought:** they set the tilt to zero first, which would lose the zone
axis. Whether `move_to_pixel` does the same needs checking **(verify)**.

## Proposed layout

```
pyproject.toml
src/gloptem/
  cli.py
  core/            models.py, session.py, archive.py
  geometry/        model.py, calibrate.py, solve.py
  matching/        match.py, evaluate.py
  microscope/      autoscript.py, monitor.py, check.py
  capture/         trigger.py, watcher.py, readers.py, gatan.py (later)
  simulate/        lamella.py
  probe/           descriptor.py
  server/          app.py, static/ (built interface)
ui/                React and TypeScript source
tests/             with very small extracts of real recordings
docs/
```

## Open questions

1. **Which cryo and biasing holders are used?** Do they have a beta tilt, and can temperature or voltage be
   exported as a log?
2. **Are lamellae usually cross-sections of films?** That decides how much placement along the layers
   depends on defects and edges.
3. **Can an intermediate-magnification image be part of the normal routine?** It is the cheapest way to
   improve absolute accuracy.

4. **Is AutoScript TEM licensed and reachable on the Spectra, and which version?** If not, the log between images is lost, but
   placement still works from files.
5. **Where may software be installed?** This decides which PC runs the backend, and whether it can reach both the
   microscope and the data folder.
6. **How long is the hackathon, and how many people?** The earlier plan assumed 12 hours. Phases here have
   no hours until that is known.
7. **Are there past sessions with nested or tilted images?** Useful before the first microscope session.

## Relation to FinHardy's plan

**Taken from it:** the AutoScript guide and its updated call names, the capture button, recording and replay,
session folder, notes, matching files to the state log, shared conventions, safety rules, offline use, the
Python backend, and first matching targets.

**Still different, for the team to agree:**

| Topic | This plan | FinHardy's plan |
|---|---|---|
| Placement | Joint solution of all images in a specimen-fixed frame | Calibrated stage position, then each image matched to its parent |
| Tilt | In the model from the start | Assumed zero; high tilt flagged |
| Matching | Required for the demo | Can be dropped from the demo |
| Stored result | Versioned solutions with uncertainty and the matches behind them | One reported and one refined placement |
| Interface | TypeScript, built with Vite | Plain JavaScript, no build step |
| Simulator | Geometry simulator plus recordings | Recordings only |
| Scope | STEM | TEM and STEM |

The team roles and milestones in the root plan still fit, with geometry and matching given more weight and
started earlier.

## What changed from the earlier plan

Kept: the vision, the STEM focus, the overview-as-frame idea, folder watching, about 1 Hz state polling,
and a demo built on map plus overlays.

| Earlier plan | Now | Reason |
|---|---|---|
| `autoscript_sdb_microscope_client`, `beams.electron_beam.*`, `imaging.get_image()` | `autoscript_tem_microscope_client` and its `optics`, `specimen`, `acquisition` groups | The earlier names belong to the SEM/FIB product |
| Detect new images by hashing a grabbed frame each tick | Watch saved files | AutoScript image calls trigger an acquisition |
| Probe tracking means beam current and high tension over time | Rough probe shape from images, as a supporting track | Aberrations matter more than high tension, but placement comes first |
| napari plugin in Python | TypeScript interface on a Python backend | Better interaction in the browser; modelling keeps the Python ecosystem |
| Map fixed to the stage and overview pixels | Map fixed to the specimen | Slips and holder motion then change the pose, not the map |
| Position from stage only | Joint fit of stage readings and image matches | The stage cannot report its own slips or drift |
| Untilted only; tilt foreshortens stage X | Tilt in the model from phase 1, perpendicular to the tilt axis | Placement must survive tilting |
| Velox saves `.emd` or `.hspy` | `.emd` only | `.hspy` is HyperSpy's format |
| Single HDF5 file polled by the UI | SQLite index plus referenced raw files | Crash safety, no copying of large data during a session |
| Microscope connection first | Simulator first, real files next | Coding does not wait for instrument time |
| No Gatan route | Separate connector, later phase | EELS and 4D-STEM come from the K3 through GMS |
| Diffraction not treated separately | Own modality and footprint rule | Reciprocal-space pixels |
| OME-Zarr export in the main phases | Later | Not needed for the demo |

## Sources

- [Team AutoScript guide](../autoscript.md): call names, units and pitfalls for client 1.17
- [AutoScript TEM 1.12 release notes](https://documents.thermofisher.com/TFS-Assets/MSD/Product-Updates/autoscript-tem-release-notes-1-12.pdf):
  API list, offline mode, mode-dependent properties
- [RosettaSciIO Velox reader](https://github.com/hyperspy/rosettasciio/blob/main/rsciio/emd/_emd_velox.py):
  metadata keys and rounding
- [RosettaSciIO EMD documentation](https://rosettasciio.readthedocs.io/en/latest/supported_formats/emd.html):
  pruned-file limitation
- [Thermo Scientific Maps](https://www.thermofisher.com/order/catalog/product/de/en/MAPS2) and
  [pyTEM](https://github.com/basf/pyTEM): related tools to review before building navigation
