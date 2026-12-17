# GloPTEM

A live map of a STEM experiment. Every image, spectrum and diffraction pattern is placed where it belongs on
the specimen, and stays there when the specimen tilts, the stage slips or the holder moves.

**Status:** real files can be imported, matched and placed, and a session can be followed live. The live part has been
tested only with a stand-in, not on the microscope.

| Start here | |
|---|---|
| [Challenge 1.6 team plan](docs/plans/challenge-1.6.md) | Current priorities, parallel tasks and experimental checks |
| [PLAN.md](PLAN.md) | Original STEM project plan and design |
| [docs/session_checklist.md](docs/session_checklist.md) | What to do at the microscope, step by step |
| [docs/autoscript.md](docs/autoscript.md) | Guide to controlling the microscope from Python. Read before writing any AutoScript code |
| [examples/autoscript_read_state.py](examples/autoscript_read_state.py) | Read-only example that logs the microscope state |
| [src/gloptem/core/models.py](src/gloptem/core/models.py) | The shared records that every part depends on |

## Specimen twin

Choose **Launch specimen twin demo** on the Start screen, or run `gloptem twin-demo --out sessions/twin`
and open `sessions/twin/index.html`. The [walkthrough](docs/specimen-twin.md) explains replay,
spatial queries, simulated scans and saving a portable snapshot.

## Challenge 1.6 · Multiscale electron tomography

Open [examples/tomography/index.html](examples/tomography/index.html) locally after cloning, or download
the raw HTML from GitHub and open it in a browser. It contains the full interactive synthetic demo.
Choose field 05 and switch between phase correlation, translation only and rigid refinement.

For the next run, see the [3D guide](docs/volumes.md), [2D projection workflow](docs/tomography.md)
and [one-page synthetic results summary](examples/tomography/GloPTEM-summary.pdf).
Experimental validation on the challenge reconstructions is pending.

## Run it

Needs Python 3.11 or newer, and Node 22 to build the interface.

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
(cd ui && npm ci && npm run build)
.venv/bin/gloptem
```

Open [GloPTEM setup](http://127.0.0.1:8000). Files are chosen in Finder or Explorer. Over VS Code Remote
SSH, forward port 8000 in the **Ports** panel and open the forwarded address. There, files are chosen from a list in the
page, of the computer running GloPTEM. If a window still opens on the other computer, start with `gloptem setup --no-windows`.

The start page offers two things:

- **Open** a folder or file you already have: microscope files, or an exported `.gloptem.zip`. See
  [Open a past experiment](#open-a-past-experiment).
- **Live acquisition** follows the folders where your software saves files, subfolders included. It starts with the folders
  of the last live session. Choose **Continue** under **Session** to carry on an earlier one. Leave **Microscope logging** off
  for files alone, and only enable it with the responsible operator present. **Options** holds image matching and clock
  corrections.

**Recent** reopens a saved map. In the map, **Session settings → Stop & edit setup** changes the folders. Closing a browser
tab leaves monitoring running. Ctrl+C stops the server.

Each session saves its settings in
`./sessions/<name>/gloptem.local.json`. Keep that file private as it can contain a microscope address.
To choose another location or port, run `gloptem setup --sessions ./sessions --port 18443`.

| Command | |
|---|---|
| `gloptem` or `gloptem setup` | Open files or start a live session in the browser |
| `gloptem demo` | Play the example records into the map |
| `gloptem open <session>` | View a saved session, or unpack and view an exported `.gloptem.zip` (into `./sessions/`) |
| `gloptem live <session> --host <scope-ip> --watch <folder>` | Follow a session as it happens. Read-only, but have the operator present |
| `gloptem import <session> <files or folders>` | Make a session from `.emd`, `.dm4`, `.dm3`, `.mrc` and other files |
| `gloptem simulate <session>` | Save a made-up session with a tilt and a slip, matched and solved. Takes about 30 seconds |
| `gloptem stitch <session>` | Join the cells of the session's latest grid into one TIFF in the session folder. `--out` chooses the file |
| `gloptem focus <session>` | List where the focus was set. `--at X Y` predicts the defocus at a stage position in um; `--check` tests the predictions |
| `gloptem check --host <scope-ip>` | Read the microscope state once. Read-only, but have the operator present |

## Open a past experiment

Run `gloptem`, choose **Open**, and pick a folder or one file. GloPTEM looks inside for a registration
exported before (`.gloptem.zip`) and shows what it found. With one, the saved positions, matches and decisions are used,
pictures are remade from the raw files, and only files that it does not hold are registered. Tick **Register everything
again** to start afresh. The folder may have been moved or renamed. `gloptem import` does the same, and `--register-again` turns it off.

To have it found next time, open **Export** in the header and choose **Save beside the data**. This adds one small file
to the folder of the raw files, and never changes or replaces a file there.

## Look at one image

Double-click an image anywhere, on the map or in a list, or press **Open** in its details. Four cards open over the map: the
image, its FFT, its metadata and comments on it. **Double-click a card** to fill the view with it, and again to get the others
back. Scroll to zoom, drag to move, and use the sliders for contrast and brightness; **Reset** undoes all of it. Point at a
spot in the FFT to read its spacing. Selecting another image shows that one instead. Escape or **← Map** goes back.

The image and the FFT use the full resolution of the raw file if it can be found, and otherwise the reduced picture, whose FFT
reaches less far. The image is turned as it was recorded, not as on the map. Comments cannot be edited or deleted; they are
saved with the session, and go into the log and exports.

### Inside an EELS or 4D-STEM scan

For these, the FFT card is replaced by two others, because an FFT means little for them. The **virtual image** (one number for each
scan position) is top left, the image recorded with the scan (the ADF) is top right, and the spectrum or diffraction pattern is
stretched along the bottom. This is for looking, not for analysis, and it reads the raw file, so it needs the file to be where it
was or in a watched folder. Click the virtual image to see one position, drag to average a box, or press **Whole scan** for the
average (of a sample of at most 1,000 positions, so that it stays quick). The bottom card shows what you chose:

- **EELS:** the spectrum. Drag across it to choose the energies the virtual image adds up, and **All energies** to go back.
- **4D-STEM:** the diffraction pattern, with the ring that the virtual image adds up, which starts as the undiffracted disc.
  Click to move the centre, type the inner and outer radius, or use **Bright field** and **Dark field**.

The first look at a scan reads the file into memory (about a second for 270 MB), shown by a spinner and a clock. After that, moving a
mask takes milliseconds, and the card's header says how long each virtual image took. If an update takes longer than a moment, the
picture is shaded yellow until the new one arrives. A scan too big for memory is read again for each
new mask, which can take a long time, and the spinner says so.

The map and the Image card show the image recorded at the same time as an EELS scan (the HAADF taken with it), not the sum of its
spectrum, which is noisy. That image is also what is matched against the survey. Without one, the summed spectrum is used. A 4D-STEM
scan has no picture until it has an image taken with it, because making its virtual image reads the whole file.

## Log

The **Log** tab shows what is running now, then everything that has happened, newest first: files, comparisons and why they
failed, images that moved on the map, people's decisions, stage and lens changes, problems, exports, and when the session was
opened and closed. Filter it by kind or search it. Click an entry to select its image. Times are UTC. Sessions made before
this was added have a log too, without failed comparisons. The log goes with an export. It does not hold the **In focus**
marks, which stay in the browser.

## Export a session

Use **Export** in the header to download the session as one `<name>_<date>.gloptem.zip`. It holds `records.jsonl` (every
record, the same format as `examples/session/records.jsonl`), `placements.csv` (the latest position of every acquisition,
with its uncertainty, for spreadsheets and other programs) and a `manifest.json`. You can include the map
pictures, which can make it hundreds of MB, or keep only the latest positions. Open it again with `gloptem open <file>.gloptem.zip`: it is unpacked once into
`./sessions/` as a normal session, which then also appears under **Recent** on the start page.

In the browser launcher (`gloptem` or `gloptem setup`), **Open** does the same, in a new tab. Several sessions can be open at once, each in its own tab. **+ Open or start** adds
another, and **×** closes one. A tab that logs the microscope through AutoScript is marked **Live acquisition**, and
one that only follows folders is marked **Watching**. Only one tab at a time can log the microscope. Switching tabs redraws the
map, so the zoom is not kept.

## Review a recorded dataset

Use **Open** on the start page. Importing into a new session keeps previous results intact. Older previews lack the original intensity
range needed for shared contrast, and saved solutions predate magnification series detection.

- **Registration** shows files processed in the current batch, the current operation and the image pair
  being compared. A completed file can still have an uncertain or unmatched placement. Check failures
  under **Events and notes**. Click **Registration** to expand the side panel. It shows the rotation
  and scale search, peak refinement, rival checks, scores and the last ten completed comparisons.
  The blue bar counts trials within the current step. The file bar shows the whole batch.
  A correlation can pass the image test and still be disputed by the geometry solver.
- **Queue**, in the same tab, lists what is being registered now and then what is waiting, in the order it will
  be done: images to match, then files to read. Files saved during a long batch join when it ends.
- **Auto contrast** sets the brightness and contrast from the visible part of the image that fills most of the view, and
  follows as you pan and zoom. The other images share its range, so they may look too dark or too bright.
- **Contrast → Global**, the default, uses one intensity range for every image. **Per image** stretches
  each one. **Detector + gain + bias** shares a range only when the signal name and both recorded values match. Unknown settings fall back to
  per-image contrast. Select an image and choose **Adjust → Selected signal** for local display gain
  and brightness. Reset all adjustments before comparing intensities across the map. Display changes
  last until reload and leave the recorded pixels and registration unchanged.
- Hover over a sidebar symbol to identify the acquisition type. An image and a spectrum recorded in the
  same scan share a row.
- **Series estimate** indicates that a smaller field of view inherited a likely centre from a wider image.
  The current threshold allows up to 1 nm of stage jitter. Select the image to see its low-magnification
  reference and uncertainty. Drift can shift the centre, and image matches can override the estimate.
  Use **Stage only** to compare the original coordinates.

## How matching scales

A recorded survey region can place a scan directly. Otherwise each unmatched image can try up to
three images whose physical widths exceed 1.5 times its own, closest in width first. The overview
qualifies only if it is among those candidates. The solver checks the predicted overlap and uncertainty
before loading pixels. A successful correlation stops the search for that child. A new wide image can
also help earlier unmatched children. Adding a file never triggers a retry between two old images.

Broad position uncertainty increases the number of translations to test. Without a common detector
the matcher tries both contrast directions. Each accepted match updates the whole map so subsequent
comparisons use the latest positions. Recorded regions and skipped candidates do not count as correlations.

Run `python examples/benchmark_registration.py --images 200` to time map growth on a support PC.
It uses a 256 × 256 overview and repeated 64 × 64 crops in a temporary folder. Larger images and broad
searches can take considerably longer. No microscope connection or recorded dataset is needed.

## Tidy a session

Nothing here deletes a file or a record, and everything can be undone.

- **Remove images:** click one in the list, Ctrl or Cmd click to add more, Shift click for a range, then **Remove**.
  They leave the map, the matching and the focus points. **Removed** at the bottom of the list brings them back. The
  reference image cannot be removed, because it defines the map.
- **Group images:** select them, type a name and choose **Group**. A group can be hidden or selected in one click. It
  does not move its images.
- **Check placements**, above the list, goes through the matched images, the most doubtful first. Fade each one to
  compare it with the image beneath, then choose **Right place** or **Wrong place**. It also selects the images placed by
  the stage only.
- **Unmatched close-ups:** an image that could not be matched, but lies in a wider one, goes into a stack at the corner of
  that image. Click the stack to fan it out, and turn it with the wheel or the arrow keys. A dashed circle shows roughly
  where the front image was taken. **Place here** lets you click where it belongs. "Definitely inside" means it would be even with the stage off by the **Stage error**, 100 nm unless you
  change it. Untick **Stack unmatched** to draw them all at their stage positions.
- **Manual registration**, in the Registration tab, for the selected image when matching got it wrong or found nothing.
  **Move**, then drag it on the map to where it belongs. **Register near here** then matches it again, only in an area
  twice its size around that place. **Register in a box** matches it only inside a box you drag on the map. Each
  replaces the image's earlier placement.
- **Grid**, in the Registration tab, divides the selected image into rows and columns of overlapping cells, to image
  each with more pixels. **Plan grid** divides all of it, **Plan in a box** only the part you drag a box over. It images
  nothing. The section then gives the stage x and y for the next cell, worked out from where the last cell was found,
  so the move error and drift so far are allowed for. Move the stage there and take the cell as usual. GloPTEM
  matches it in the image it divides and with its neighbours, so they meet without seams. On the map, cells waiting
  are dashed, joined ones green, and one that landed too far off to overlap its neighbours red: take it again.
  **Stitch** joins the cells into one TIFF in the session folder, from the raw files, and draws it on the map.
  `gloptem stitch <session>` does the same from the command line.
- **Take with the microscope**, in the Grid section of a session with **Microscope logging** on, takes the cells for
  you, with the operator present. First set the field of view to the planned cell width in Velox; the run refuses
  anything more than 10 % off. For each cell still to take, it moves the stage in x and y to where the panel says, scans
  it on HAADF with the planned pixels and dwell, saves it into `gloptem-grid-<id>` in the first watched folder, and
  waits until it is placed. It stops at a cell too far off, at any error, and on **Stop**, and puts the stage back where
  it started. Stop ends it after the step under way; cancel a scan from the AutoScript icon. Not yet tried on the
  microscope.
- **Incomplete scans:** a scan stopped early has an orange outline on the map, and the list shows how much of it was
  scanned. **Remove all** above the list removes every one. To have it done automatically, choose **Remove incomplete images** in the advanced settings, or add `--remove-incomplete` to
  `gloptem import` or `gloptem live`. A session imported before this was added has to be imported again to find them.

## Predict the focus at a new place

Open **Focus** at the top of the side panel, in any live or saved session. It suggests a defocus; you set it yourself.

1. Focus and save a STEM image at 5 or more places around the target, about 0.3 µm apart, at one tilt and height.
2. Click the target on the image and set the defocus shown. **Overview** shows the widest image around the latest point. If a dashed ring appears, focus there first.
3. If you moved without changing the defocus, the panel asks whether that place was in focus. Click any other point to
   mark it as not in focus.
4. Save an image at the target. The panel then says how far off the prediction was.

Try it with `gloptem demo examples/focus/records.jsonl`. The uncertainty has not been tested on the microscope yet, so
confirm a prediction on a nearby place first.

## Preview changes with fake data

```bash
.venv/bin/gloptem --dev
```

Open [the simulated map](http://127.0.0.1:5173) or forward **5173** in VS Code over SSH.
The map starts with ten simulated acquisitions, including a tilt and a slip. It uses a temporary
session and never starts a watcher or microscope connection. Select an acquisition and switch
between **Solved** and **Stage only** to compare positions.

With Node 22 and the dependencies installed in `ui/`, Vite reloads frontend edits on save.
Otherwise the command serves the last built interface if available. Restart after Python edits.
Ctrl+C stops both servers. Use `gloptem --dev --port 18446` to choose a different port.
For a slower replay of example records, use `gloptem demo`.

## Develop

```bash
.venv/bin/ruff format . && .venv/bin/ruff check . && .venv/bin/pyright && .venv/bin/pytest
(cd ui && npm run dev)          # live-reloading interface; needs `gloptem demo` running
(cd ui && npm run types)        # after any change to models.py; commit the result
(cd ui && npm run test:browser) # map tests in Chrome, on examples/u2/records.jsonl
```

Tell the team before changing `models.py`, and update the example in `examples/session/` with it.

## Never commit

- Microscope addresses
- AutoScript packages or manuals
- Full raw datasets; share these by shared drive
