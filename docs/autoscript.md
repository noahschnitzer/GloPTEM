# Writing AutoScript TEM code

A working guide for the GloPTEM team. It covers connecting to a Thermo Fisher microscope from Python, reading its state, taking images, and the mistakes to avoid.

> **How far to trust this.** Call names, units and types were checked against the AutoScript TEM **1.17.0** Python client, and behaviour against the **1.18.0** reference manual. We do not know yet which version our microscope has. **Nothing here has been run on it.** Anything that only the instrument can settle is listed in [Test on the microscope](#test-on-the-microscope). Update this file as we learn.

This guide is our own summary. For full details, use the official manual that comes with AutoScript. Do not commit the manual or the AutoScript packages to this repo, and do not paste manual text into it.

## The traps that matter most here

Each of these gives a wrong answer without an error.

1. **STEM defocus is two numbers.** The value on the microscope's screen is `focusing.stem.intensity.defocus` plus `focusing.stem.objective.defocus`. Read both. `read_state` adds them, and the example script shows each.
2. **There may be a second stage.** `specimen.piezo_stage` has its own position, separate from `specimen.stage.position`. If it is in use, the specimen can move while the main stage reading stays the same. We do not log it yet.
3. **Beam shift is not in image or stage axes.** It is a raw coil value in metres, measured from the alignment origin, with no rotation applied. Its direction must be calibrated, and may change with scan rotation.
4. **`==` on stage positions is approximate.** Positions within 1e-6 count as equal, which is 1 µm or 1 µrad. Compare `.x`, `.y` and so on yourself.
5. **A beta of `None` does not mean zero tilt.** `"SingleTilt"` also covers holders whose second axis is set by hand, so there can be a beta tilt that nobody reports. Ask the operator and record it.
6. **`is_beam_blanked` does not prove that the specimen is protected, or exposed.** It shows only the manual state of the main blanker. Automatic blanking can differ from it during a scan.
7. **Zero is not "reset".** If code ever changes a value, it must put back the value it read before, not zero.

## Look something up in the manual

Never write a call from memory or by analogy with another microscope library. If it is not in this guide, find its page. The manual is a folder of HTML files, kept outside this repo. Point to your own copy:

```bash
export AUTOSCRIPT_DOCS=<folder containing autoscript_tem_microscope_client/>
find "$AUTOSCRIPT_DOCS" -name 'scan_rotation.html'                  # by name
grep -rl 'piezo_stage' "$AUTOSCRIPT_DOCS" --include='*.html'        # by content
sed 's/<[^>]*>//g' <page> | grep -v '^\s*$'                         # read as text
```

| Looking for | Folder |
|---|---|
| Worked examples | `Extras/UserGuide/` |
| Several clients, offline mode, scan timing, errors | `Extras/AutoScriptTEM/AutoscriptIntroduction/` |
| Calls and properties | `autoscript_tem_microscope_client/tem_microscope/`; folders starting with `_` hold the real pages |
| What an image's metadata contains | `autoscript_tem_microscope_client/_structures_metadata/` |
| Settings objects and allowed values | `autoscript_tem_microscope_client/structures/`, `.../enumerations/` |

- **Read the whole page, especially "Remarks".** Units, required modes, side effects and removal dates are there, not in the signature.
- Use the enumerations (`DetectorType.HAADF`) rather than typed-out names. Check that the detector is really fitted with `detectors.scanning_detectors`.
- If you cannot find a call, say so. Do not write something plausible.
- Add what you learn to this guide, in your own words.

## Setup

- You need Python 3.11 or newer.
- Install the client from the wheels on the AutoScript installer: `autoscript_core`, `autoscript_tem_microscope_client` and `thermoscientific_logging`. The toolkit wheel is optional.
- The client also needs `numpy`, `pillow`, `opencv-python`, `lxml` and `cryptography`. If `import` fails with `No module named 'cv2'`, then `opencv-python` is missing.
- You can import the client and build settings objects without a microscope. Any call to the instrument fails until you connect.

## Connect

```python
from autoscript_tem_microscope_client import TemMicroscopeClient

microscope = TemMicroscopeClient()
microscope.connect("<scope-ip>")     # port 7521 by default
try:
    print(microscope.service.system.name, microscope.service.system.version)
finally:
    microscope.disconnect()
```

- Failed connections and calls made while disconnected raise `ApiException`, from `autoscript_core.common`. Errors from the microscope side are `ApplicationServerException`, and bad arguments can raise ordinary ones such as `ValueError`. This is why `read_state` catches `Exception`.
- Connecting twice, or disconnecting when not connected, is an error.
- **The server may ask for a key.** From 1.18 an administrator can require one. `connect()` then uses the private key stored on that computer, with no change to our code, but the administrator must approve it first. Ask before the first session. A `.key` file is a password: never commit or share it.
- `service.autoscript.server.is_offline` is true if you are connected to the simulator instead of a microscope.
- Always pass the host. The built-in default is `192.168.0.1`, which may not be our microscope.
- Keep the address in a local config file or the command line, never in the repo.

## Units

**Everything is SI.** Most mistakes come from forgetting this.

| Quantity | Unit | Example |
|---|---|---|
| Stage x, y, z | metres | 5 µm is `5e-6` |
| Stage a, b (alpha, beta tilt) | **radians** | 10° is `math.radians(10)` |
| Field of view, beam shift, image shift, defocus | metres | 100 nm is `100e-9` |
| Scan rotation, convergence angle | radians | 25 mrad is `25e-3` |
| Dwell time, exposure time | seconds | 2 µs is `2e-6` |
| Voltage | volts | 300 kV is `300e3` |
| Image tilt (diffraction shift) | radians | 5 mrad is `5e-3` |
| Beam tilt, gun shift, gun tilt | no unit, −1 to +1 | not an angle |
| Stigmators | no unit, about −1 to +1 | not comparable between systems |
| Holder temperature, in image metadata | kelvin | 100 K is `100` |

## Read the microscope state

These only read. **Assigning to many of the same properties changes the microscope.**

| What | Path from `microscope` | Notes |
|---|---|---|
| Stage position | `specimen.stage.position` | `.x .y .z .a .b`; `.b` is `None` for single tilt holders |
| Stage moving? | `specimen.stage.is_moving` | check before trusting a position; also true while jogging or wobbling |
| Piezo stage | `specimen.piezo_stage.position` | check `.is_enabled` first, because reading it while off is an error. Updated every 0.2 s |
| Holder | `specimen.stage.get_holder_type()` | `"SingleTilt"`, `"DoubleTilt"` and others |
| TEM or STEM | `optics.optical_mode` | `"Tem"` or `"Stem"` |
| Imaging or diffraction | `optics.projector_mode` | `"Imaging"` or `"Diffraction"`; `"Diffraction"` is normal in STEM |
| Scan field of view | `optics.scan_field_of_view` | STEM only |
| Scan rotation | `optics.scan_rotation` | STEM only |
| Beam shift, image shift | `optics.deflectors.beam_shift`, `.image_shift` | `.x .y`; see trap 3 |
| Defocus, STEM | `optics.focusing.stem.intensity.defocus` **plus** `optics.focusing.stem.objective.defocus` | the objective part is not available in low magnification (LM) mode |
| Focus, STEM | the same two paths, ending in `.focus` | better for a history: the operator can reset defocus to zero at any time, which leaves focus unchanged |
| Condenser stigmator | `optics.stigmators.condenser_stigmator` | `.x .y`; an error if not fitted. Does not show changes made through the corrector |
| Objective lens mode | `optics.objective_lens_mode` | `"HM"`, `"LM"` or `"Lorentz"` |
| Defocus, TEM | `optics.focusing.tem.defocus` | |
| Convergence angle | `optics.convergence_angle` | readable in any mode with three condenser lenses; otherwise may be STEM only |
| Camera length | `optics.camera_length.value` | |
| Magnification | `optics.magnification.value` | TEM |
| Spot size | `optics.spot_size_index` | |
| Voltage | `source.acceleration_voltage.value` | |
| Beam blanked? | `optics.blanker.is_beam_blanked` | see trap 6 |
| Detectors present | `detectors.scanning_detectors`, `detectors.camera_detectors` | lists of names |

**Not every value exists in every mode.** Read each one separately, and store `None` if it fails. One failed reading must not lose the rest. [examples/autoscript_read_state.py](../examples/autoscript_read_state.py) does this, and is the best place to start.

### Reading while something else is running

- **All clients share one queue.** A long scan started through AutoScript holds up every other AutoScript call until it ends, including our state log. Extra threads or connections do not help.
- So read the state just before and just after a capture, and record the time between as a gap.
- The manual does not say whether a scan started in Velox also blocks reading. That is on the list to test.

### Avoid the old names

Code found online may still use these. The blanking and voltage names are due to be removed in version 1.21; the focus names are no longer in the 1.18 manual.

| Old | Use instead |
|---|---|
| `optics.defocus`, `optics.focus` | `optics.focusing...` as above |
| `optics.blank()`, `optics.unblank()`, `optics.is_beam_blanked` | `optics.blanker...` |
| `optics.acceleration_voltage` | `source.acceleration_voltage` |

## Take a STEM image

**This exposes the sample.** In GloPTEM, only a person pressing the capture button may trigger it.

```python
from autoscript_tem_microscope_client.enumerations import DetectorType, RegionCoordinateSystem
from autoscript_tem_microscope_client.structures import Region, StemAcquisitionSettings

# Simple: the full field of view
image = microscope.acquisition.acquire_stem_image(DetectorType.HAADF, 1024, 2e-6)

# Advanced: part of the field, as [left, top, width, height] fractions
settings = StemAcquisitionSettings(
    dwell_time=2e-6,
    detector_types=[DetectorType.HAADF],
    region=Region(RegionCoordinateSystem.RELATIVE, [0.25, 0.25, 0.5, 0.5]),
    size=512,
)
images = microscope.acquisition.acquire_stem_images_advanced(settings)   # a list
```

These calls wait until the image is finished. Estimate the time first: `size² × dwell`. A 1024 image at 2 µs takes about 2 s, and a 4096 image at 10 µs takes nearly 3 minutes. The real time is longer, because the beam has to fly back after each line. The manual's own test of a 4096 image at 1 µs took about 24 s instead of 17 s.

**Before capturing**

- Check that `optical_mode` is `"Stem"`, and refuse if it is not. **Do not set it:** that also changes the projector and probe modes, and can change the magnification.
- **A capture moves hardware by itself.** It inserts the detector and deals with the fluorescent screen. Tell the operator this before the first one.

**Part of the field**

- `size` is the number of pixels across the **full** field. The image that comes back is cropped to the region, so its pixel size is still the full field of view divided by `size`.
- The image's centre is then not the centre of the scan field. Use the region's position when placing it, or it lands in the wrong place.
- Fractions are rounded down to whole pixels. Take the real size from `image.data.shape`.
- Without `size`, the largest scan the licence allows is assumed.

**If it is stopped.** The operator can cancel a scan from the AutoScript icon on the microscope PC, and our call then raises an error. Treat it as a decision: never retry the exposure.

For a camera image, use `acquire_camera_image(camera, size, exposure_time)`.

### What comes back

```python
image.data                                        # numpy array
image.metadata.binary_result.pixel_size           # .x .y; units in pixel_size_x_unit, pixel_size_y_unit
image.metadata.stage_settings.stage_position      # where it was taken
image.metadata.scan_settings.scan_rotation
image.metadata.optics.defocus
image.metadata.acquisition.acquisition_start_date_time   # text, in UTC
image.save("overview.tiff")
```

More that is useful for placement, all under `image.metadata`:

| What | Where |
|---|---|
| Time per line, with flyback, and per frame | `scan_settings.line_time`, `.frame_time` |
| Full scan size, and the part scanned, in pixels | `scan_settings.scan_size`, `.scan_area` |
| Field of view of the image, and of the full scan | `optics.scan_field_of_view`, `.full_scan_field_of_view` (both `.x .y`) |
| Beam shift and convergence when the image was taken | `optics.beam_shift`, `.beam_convergence` |
| Holder type and temperature | `stage_settings.holder_type`, `.holder_temperature` |
| A pixel-to-optical-axis matrix | `binary_result.reference_transformation`; worth comparing with our own geometry |

- **Save as TIFF.** TIFF keeps the metadata; PNG does not, and can lose data.
- **Do not load a raw file and save it again.** Some metadata is lost. Copy the file instead.
- Any metadata part can be `None`, so check before using it.
- **Check the pixel unit.** It can be metres, 1/metres or radians. Only metres give a real-space pixel size.

## 4D-STEM

```python
from autoscript_tem_microscope_client.enumerations import CameraType
from autoscript_tem_microscope_client.structures import StemDataSettings

settings = StemDataSettings(dwell_time=1e-3, detector_types=[CameraType.BM_CETA], size=128)
microscope.acquisition.acquire_stem_data_advanced(settings)               # returns nothing
```

- **The data does not come back through Python.** The call only starts the scan, and the data is saved elsewhere. GloPTEM's folder watcher picks it up.
- Start watching the folder *before* the scan, and wait for the file to stop growing before reading it.
- Support depends on the camera. AutoScript handles only the EMPAD (128 × 128 pixels per point) and Ceta (256 × 256).
- With no detector given, it runs the scan alone, for another maker's camera that is wired to the scan.
- The manual does not say where the files go or what they are called, and the data can appear some time after the call returns.

**Gatan K3:** AutoScript's list of cameras has no Gatan model, and its only EELS detector is Thermo Fisher's own. Our EELS and 4D-STEM from the K3 therefore have to come through GMS and its files, as planned.

## Velox files

- `.emd` files are HDF5, so `h5py` can read them. **Never write to one**, because that can make it unreadable in Velox.
- The EDS cube uses a private compression that only Velox reads. Other software needs the event stream, so ask the operator not to turn off saving it.
- AutoScript's own `EmdFile` works only with the exact Python version it was built for. Use RosettaSciIO, as in PLAN.md.

## Working without a microscope

AutoScript has an offline mode, which needs its own licence. It is good for checking that calls and settings are accepted, and little else:

- It mostly gives back whatever value was last set. Changing one thing affects nothing else.
- **Its images do not change with stage, tilt, focus or magnification**, so it cannot test placement. Use our own simulator for that.
- `service.offline.set_image(image)` makes later captures return an image you supply, which can test the capture path.
- Continuous scans and spectrum images do not work in it.

Unit tests use a small fake instead, and need no AutoScript at all.

## Seeing the operator's own images

We found no event or callback that reports images taken in other software. AutoScript returns only what it acquires itself. This is why GloPTEM also watches the save folder.

## Moving the stage

**GloPTEM moves the stage only in a grid run that a person started** (`move_stage` in `autoscript.py`). This is
here so you recognise the calls in review.

- `absolute_move((x, y))`: client 1.19 turns a tuple of two into a `StagePosition` with only x and y set. Its own tests
  move one axis this way and check that the others stay put, and read the position straight after the call, so the
  call seems to wait for the move. **Test both on the microscope.** `move_stage` still waits on `is_moving`.

| Call | What it does |
|---|---|
| `stage.absolute_move(pos)`, `stage.relative_move(delta)` | moves directly |
| `..._move_safe(...)` | sets tilt to zero first, to avoid touching the pole piece |
| `stage.move_to_pixel(point, detector)` | centres a point in an image; useful later for click-to-move |
| `stage.get_axis_limits(axis)` | allowed range |
| `piezo_stage.relative_move(...)`, `.reset_position(...)` | moves the piezo stage; a reset moves both stages against each other |

"Safe" only covers the tilt. It does not mean that any position is safe.

**`move_to_pixel` is not harmless either.** By default it moves the stage, and sets the tilt to zero first, which loses the zone axis. It also assumes the largest possible image unless `image_size` is given, and then goes to the wrong place.

## Changing anything else

**Version 1 does not do this either.** For later, and for reviewing code from elsewhere:

- Read the old value first, and put that value back in a `finally`.
- `blank()` and `unblank()` switch off automatic blanking until it is set again.
- The toolkit's `blanker_context` **unblanks** the beam inside the `with` block, and leaves it blanked afterwards whatever it was before.
- The automatic focus and correction functions are marked experimental, and may leave the beam unblanked.

## Rules for our code

1. **Only `src/gloptem/microscope/autoscript.py` imports AutoScript**, and it does so inside a function, so the rest of the app works without it.
2. **Never assign to a microscope property** in version 1. A grid run calls methods (`absolute_move`,
   `acquire_stem_image`) and assigns nothing. `x = microscope.optics.scan_rotation` reads. `microscope.optics.scan_rotation = x` changes the instrument.
3. **Blank the beam in a `finally`** if your code unblanks it, so that an error cannot leave the sample exposed.
4. **Use one connection.** Route all calls through one place, so polling and captures do not collide.
5. **Use a timeout around waiting for files**, and report failures instead of retrying an exposure automatically.
6. **Log every call** with its time and arguments. It is the only way to work out afterwards what happened.
7. **Test with a fake first.** Write a small stand-in object with the same attribute paths for unit tests.

## Test on the microscope

Do these with the responsible operator, on a robust sample. Record the answers here. An answer marked "Manual" is what the 1.18 manual says, and is not yet confirmed on our microscope.

| Question | Why it matters | Answer |
|---|---|---|
| Is AutoScript licensed, and which server version? | decides what we can use | |
| Does the server require a key? | we cannot connect without approval | |
| Which state values can we read in each mode? | decides what the probe history contains | |
| Do readings match the microscope's own screen? | catches unit and sign errors | |
| Can state be read during an acquisition? | decides whether long scans leave gaps | Manual: not during one started through AutoScript. **Test:** one started in Velox |
| Is the piezo stage present, and does the operator use it? | the specimen can move with no change in the stage reading | |
| Does the main stage reading change when the piezo moves? | decides how to combine the two | |
| Do the two STEM defocus values add up to the one on screen? | focus history, and height changes | Manual: yes. **Test** |
| Does beam shift turn with scan rotation, and which way? | needed to place images | Manual: no rotation is applied to it. **Test** the direction |
| Does reading once a second disturb anything? | sets the polling rate | |
| For a partial region, does `size` count pixels in the region or in the full field? | a mistake gives the wrong pixel size | Manual: the full field. **Test** with one small image |
| Does a positive stage x move the image left or right? And y? | needed to place images | |
| Which way is positive scan rotation? | needed to place images | |
| Does a HAADF capture need the detector inserted first? | a blank image otherwise | Manual: no, it is inserted automatically. **Test:** is it left in? |
| Is the beam blanked after a capture? | dose | |
| Where are 4D-STEM files saved, and in what format? | needed by the folder watcher | |
