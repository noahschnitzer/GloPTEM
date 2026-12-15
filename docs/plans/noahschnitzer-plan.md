# GloPTEM: noahschnitzer's plan

> One of several independent proposals, to be merged into a shared plan. It does not replace the root
> [PLAN.md](../../PLAN.md).

Status: draft, 2026-12-15. Nothing is implemented yet.

This merges the project notes ([GloPTEM.md](../../GloPTEM.md)) with the earlier
[Hackathon Plan](https://claude.ai/artifact/RS2YEbPQPNWbJ2BwYdKNUW), revised after checking its
microscope-facing claims against published sources. [What changed](#what-changed-from-the-earlier-plan)
lists the differences. API names marked **(verify)** still need checking on the instrument.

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

TypeScript for the app, with a small Python bridge for what only Python can do here: AutoScript,
RosettaSciIO, and array numerics.

```
 Python bridge                  TypeScript server (Node)      TypeScript UI (browser)
 ┌──────────────────────┐      ┌──────────────────────┐      ┌──────────────────┐
 │ sources              │      │ session + SQLite     │      │ map              │
 │  simulator/replay    │ JSON │ matches, state log   │  WS  │ acquisition list │
 │  file watcher        │─────▶│ placements           │─────▶│ details          │
 │  AutoScript polling  │      │ HTTP: previews       │ HTTP │ timeline         │
 │ numerics             │◀─────│                      │◀─────│                  │
 │  geometry, matching, │ jobs └──────────┬───────────┘      └──────────────────┘
 │  previews, probe     │                 ▼
 └──────────────────────┘        session folder on disk
```

- The bridge is stateless. It emits `AcquisitionEvent` (a new dataset) and `StateEvent` (a timestamped
  stage and optics reading), and answers numeric jobs.
- The server owns the session: observations, matches and solved placements.
- All geometry lives in the bridge, next to the numerical solver. The server sends observations and
  matches and gets placements back; the UI only draws the result. The maths exists in one language only.
- Event and job types are defined once as JSON Schema, which generates the TypeScript types and
  validates on the Python side.
- Arrays never travel as JSON. The bridge writes previews to the session folder and the server serves them.
- The bridge can run on the microscope PC with AutoScript's own Python while the app runs elsewhere.

**Local web app first, Electron later.** The UI is the same either way. Electron adds packaging work but
little function for a demo. The server listens on localhost only by default; access from another machine
needs to be switched on and use a token.

### Where each kind of information comes from

| Information | Source | Why |
|---|---|---|
| Images, EDS, other Velox data | Watch the save folder for `.emd` | Passive: never triggers a scan |
| EELS and 4D-STEM (later) | Gatan connector, files first | Acquired in GMS with the K3 |
| Stage, focus and stigmators over time | Poll AutoScript TEM at about 1 Hz | Fills the gaps between acquisitions |
| True position and motion | Matching between overlapping images | The stage reading cannot show slips or drift |
| Probe shape | Computed from suitable STEM images | No extra exposure |
| Everything, off the microscope | Simulator and recorded sessions | Development, tests, demo fallback |

File watching alone is enough for the minimum demo. AutoScript adds what happened between images.

## Microscope integration

### AutoScript TEM

The client is `TemMicroscopeClient` from `autoscript_tem_microscope_client`. These names appear in
Thermo Fisher's 1.12 release notes:

| Need | API |
|---|---|
| Stage position | `microscope.specimen.stage.position`, `.is_moving` |
| Scan geometry | `microscope.optics.scan_field_of_view`, `.scan_rotation` |
| High tension | `microscope.optics.acceleration_voltage.value`, read once per session |
| Probe | `microscope.optics.convergence_angle`, `.spot_size_index`, `.focusing.stem.*.defocus` |
| Stigmators | `microscope.optics.stigmators.condenser_stigmator` |
| Shifts | `microscope.optics.deflectors.beam_shift` |
| Mode | `microscope.optics.optical_mode`, `.probe_mode`, `.is_beam_blanked` |
| Acquire (later) | `microscope.acquisition.acquire_stem_image()` |

Constraints that shape the design:

- **Do not poll for images.** The listed image calls *acquire*; none reads "the latest frame". Calling
  one every second would expose the specimen and compete with the operator.
- **Beam current is not tracked.** The only current call listed is a screen measurement, which is not
  passive. It can be added as an optional logged value.
- **Some properties depend on mode.** Convergence angle is only available in the corresponding
  illumination mode, so each field is read independently and may be missing.
- **Offline mode exists.** AutoScript TEM can be installed as a simulation, useful for testing this
  source. Our own simulator is still needed for machines without AutoScript.
- **Units and signs (verify)** for stage, field of view, scan rotation, defocus and stigmators.
- **Which control does the operator's stigmation change (verify)?** On a corrected instrument it may act
  through the corrector and not appear in `condenser_stigmator`. If so, stigmator changes cannot be logged
  this way and the probe history has to rely on images.

### Velox files

RosettaSciIO reads Velox `.emd`, including `Stage.Position.x/y/z`, `Stage.AlphaTilt` and
`Stage.BetaTilt`.

**Use `original_metadata` for stage position, not the mapped `metadata`.** The mapped values are
rounded to six decimals in metres, which is 1 µm: larger than many high-magnification fields of view.

Other points:

- Wait until a file has stopped growing and opens cleanly before ingesting it.
- One `.emd` can hold several signals. Group them as one acquisition with several datasets.
- Pruned Velox files keep spectrum images in a format RosettaSciIO cannot read.
- Scan rotation and shift keys **(verify)** by dumping the metadata of a real file.

### Gatan (later, but designed for now)

EELS and 4D-STEM come from the K3 through GMS, so this is a second connector, not just another file type.
It emits the same events, and the core needs no changes. What it has to handle:

- **A separate computer.** The bridge must be able to run on the Gatan PC, or watch a shared folder, and
  send events to the same server. Several bridges can be connected at once.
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
| **Specimen** (3D, µm) | The specimen itself | The map; everything is stored here |
| **Lab** (3D, µm) | The microscope column, z along the beam | Where the stage puts the specimen |
| **Image** (pixels) | One acquisition | Raw data |

Fixing the map to the specimen is the key choice. If the holder moves, the specimen's *pose* changes and
the map does not.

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
can add. When uncertainty exceeds the field of view, GloPTEM suggests one; it never acquires it itself.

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
Acquisition    id, scan_system, time, modality, source_path, datasets[],
               stage{x,y,z,alpha,beta} as reported, pixel_size, shape, scan_rotation,
               scan_timing, beam_shift, optics{}
Match          image_a, image_b, transform, uncertainty, method, accepted
Event          time, kind (tilt, slip, cooling, refill, bias, note), detail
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

On disk, each session is a folder:

```
session/
  session.db      SQLite: acquisitions, matches, solutions, events, state log
  previews/       images for the map, thumbnails, power spectra
```

Raw data stays where the vendor software saved it and is referenced by path, size and modification time.
Only the server writes to SQLite. OME-Zarr export can come later for images; spectra and 4D data need
separate thought.

## User interface

React and TypeScript, built with Vite. The map uses deck.gl with a flat orthographic view, which handles
zooming from a wide overview down to nanometres, rotated images and many footprints. World coordinates
are in µm.

- **Map:** drawn in the specimen frame, with acquisitions in place as images or outlines, coloured by
  modality
- **Uncertainty:** absolute and relative, shown for every footprint, with line style for stage-only, matched or manual
- **Stage versus solved:** a toggle that moves each image between where the stage said it was and where it
  belongs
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
| 0. Skeleton | TypeScript app, Python bridge, shared schema | A simulated event reaches the browser |
| 1. Geometry | Forward model with tilt, height and scan timing; simulated lamella with known poses, slips and drift; map | Undisturbed simulated images, tilted ones included, land exactly right |
| 2. Velox files | `.emd` ingest, folder watcher, calibration | A real session is placed as well as stage readings allow |
| 3. Matching and solver | Nested image matching, joint fit, uncertainty, manual correction | **Minimum demo:** injected slips and drift are recovered; real error is well below stage-only |
| 4. Precision | Matching across a few degrees of tilt, fitted height and slope, pixel-size refinement, lattice-level alignment | One feature stays in place through a real tilt series, and error keeps falling with pixel size |
| 5. State log and in situ | AutoScript polling, events, time-varying `d(t)` | Placement survives a voltage step and a cryo drift series, real or simulated |
| 6. Probe descriptor | Peak-based sharpness and anisotropy on the timeline | A real focus or stigmator change is visible |
| 7. Gatan connector | K3 EELS, then 4D-STEM, from `.dm4` files | Both appear on the same map at the right scan region |
| 8. Probe model | C1/A1 fit from the corrector state | Known focus steps are recovered within the reported range |

Phases 1 to 5 are the project. If time is short, improve phase 3 before starting phase 6. After phase 1,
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
6. **AutoScript check:** confirm it is licensed and can be read while Velox is in use.
7. **If time allows:** corrector output with its time; a short focus and stigmator series on one
   lattice-resolved area; one small K3 EELS and one 4D-STEM dataset with survey images.

### Later

Electron packaging, click-to-return navigation, Ronchigram analysis, live GMS scripting, curved
surfaces, height maps and tomography, deforming specimens, correction of jumps within a scan, thickness maps,
OME-Zarr export, suggested next targets.

Navigation is the first feature that moves hardware. It should use AutoScript's safe stage move, show
the target, require confirmation each time, and be off by default.

## Proposed layout

```
schema/             JSON Schema for events and jobs
app/
  server/           session, SQLite, HTTP and WebSocket
  web/              React UI
bridge/gloptem_bridge/
  sources/          simulator.py, velox.py, autoscript.py, gatan.py (later)
  geometry/         model.py, calibrate.py, match.py, solve.py
  numerics/         preview.py, probe.py
```

## Open questions

1. **Which cryo and biasing holders are used?** Do they have a beta tilt, and can temperature or voltage be
   exported as a log?
2. **Are lamellae usually cross-sections of films?** That decides how much placement along the layers
   depends on defects and edges.
3. **Can an intermediate-magnification image be part of the normal routine?** It is the cheapest way to
   improve absolute accuracy.

4. **Is AutoScript TEM licensed and reachable on the Spectra?** If not, the log between images is lost, but
   placement still works from files.
5. **Where may software be installed?** This decides whether the bridge runs on the microscope PC or only
   watches a shared folder.
6. **How long is the hackathon, and how many people?** The earlier plan assumed 12 hours. Phases here have
   no hours until that is known.
7. **Are there past sessions with nested or tilted images?** Useful before the first microscope session.

## What changed from the earlier plan

Kept: the vision, the STEM focus, the overview-as-frame idea, folder watching, about 1 Hz state polling,
and a demo built on map plus overlays.

| Earlier plan | Now | Reason |
|---|---|---|
| `autoscript_sdb_microscope_client`, `beams.electron_beam.*`, `imaging.get_image()` | `autoscript_tem_microscope_client` and its `optics`, `specimen`, `acquisition` groups | The earlier names belong to the SEM/FIB product |
| Detect new images by hashing a grabbed frame each tick | Watch saved files | Listed image calls trigger an acquisition |
| Probe tracking means beam current and high tension over time | Rough probe shape from images, as a supporting track | Aberrations matter more than high tension, but placement comes first |
| napari plugin in Python | TypeScript web app with a Python bridge | Project decision; Python stays for AutoScript and file reading |
| Map fixed to the stage and overview pixels | Map fixed to the specimen | Slips and holder motion then change the pose, not the map |
| Position from stage only | Joint fit of stage readings and image matches | The stage cannot report its own slips or drift |
| Untilted only; tilt foreshortens stage X | Tilt in the model from phase 1, perpendicular to the tilt axis | Placement must survive tilting |
| Velox saves `.emd` or `.hspy` | `.emd` only | `.hspy` is HyperSpy's format |
| Single HDF5 file polled by the UI | SQLite index plus referenced raw files | Crash safety, easy access from Node, no copying of large data |
| Microscope connection first | Simulator first, real files next | Coding does not wait for instrument time |
| No Gatan route | Separate connector, later phase | EELS and 4D-STEM come from the K3 through GMS |
| Diffraction not treated separately | Own modality and footprint rule | Reciprocal-space pixels |
| OME-Zarr export in the main phases | Later | Not needed for the demo |

## Sources

- [AutoScript TEM 1.12 release notes](https://documents.thermofisher.com/TFS-Assets/MSD/Product-Updates/autoscript-tem-release-notes-1-12.pdf):
  API list, offline mode, mode-dependent properties
- [RosettaSciIO Velox reader](https://github.com/hyperspy/rosettasciio/blob/main/rsciio/emd/_emd_velox.py):
  metadata keys and rounding
- [RosettaSciIO EMD documentation](https://rosettasciio.readthedocs.io/en/latest/supported_formats/emd.html):
  pruned-file limitation
- [Thermo Scientific Maps](https://www.thermofisher.com/order/catalog/product/de/en/MAPS2) and
  [pyTEM](https://github.com/basf/pyTEM): related tools to review before building navigation
