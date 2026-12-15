# Writing AutoScript TEM code

A working guide for the GloPTEM team. It covers connecting to a Thermo Fisher microscope from Python, reading its state, taking images, and the mistakes to avoid.

> **How far to trust this.** Call names, units and types were checked against the AutoScript TEM **1.17.0** Python client. **Nothing here has been run on our microscope yet.** Anything that only the instrument can settle is listed in [Test on the microscope](#test-on-the-microscope). Update this file as we learn.

This guide is our own summary. For full details, use the official manual that comes with AutoScript. Do not commit the manual or the AutoScript packages to this repo.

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

- Failed connections and calls made while disconnected raise `ApiException`, from `autoscript_core.common`.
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
| Beam tilt, gun shift, gun tilt | no unit, −1 to +1 | not an angle |

## Read the microscope state

These only read. **Assigning to many of the same properties changes the microscope.**

| What | Path from `microscope` | Notes |
|---|---|---|
| Stage position | `specimen.stage.position` | `.x .y .z .a .b` |
| Stage moving? | `specimen.stage.is_moving` | check before trusting a position |
| Holder | `specimen.stage.get_holder_type()` | |
| TEM or STEM | `optics.optical_mode` | `"Tem"` or `"Stem"` |
| Imaging or diffraction | `optics.projector_mode` | `"Imaging"` or `"Diffraction"` |
| Scan field of view | `optics.scan_field_of_view` | STEM only |
| Scan rotation | `optics.scan_rotation` | STEM only |
| Beam shift, image shift | `optics.deflectors.beam_shift`, `.image_shift` | `.x .y` |
| Defocus, STEM | `optics.focusing.stem.objective.defocus` | |
| Defocus, TEM | `optics.focusing.tem.defocus` | |
| Convergence angle | `optics.convergence_angle` | may not be available on every system |
| Camera length | `optics.camera_length.value` | |
| Magnification | `optics.magnification.value` | TEM |
| Spot size | `optics.spot_size_index` | |
| Voltage | `source.acceleration_voltage.value` | |
| Beam blanked? | `optics.blanker.is_beam_blanked` | |
| Detectors present | `detectors.scanning_detectors`, `detectors.camera_detectors` | lists of names |

**Not every value exists in every mode.** Read each one separately, and store `None` if it fails. One failed reading must not lose the rest. [examples/autoscript_read_state.py](../examples/autoscript_read_state.py) does this, and is the best place to start.

### Avoid the old names

These are deprecated. Code found online may still use them.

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

These calls wait until the image is finished. Estimate the time first: `size² × dwell`. A 1024 image at 2 µs takes about 2 s, and a 4096 image at 10 µs takes nearly 3 minutes.

For a camera image, use `acquire_camera_image(camera, size, exposure_time)`.

### What comes back

```python
image.data                                        # numpy array
image.metadata.binary_result.pixel_size           # .x .y; units in pixel_size_x_unit, pixel_size_y_unit
image.metadata.stage_settings.stage_position      # where it was taken
image.metadata.scan_settings.scan_rotation
image.metadata.optics.defocus
image.metadata.acquisition.acquisition_start_date_time
image.save("overview.tiff")
```

- **Save as TIFF.** TIFF keeps the metadata; PNG does not.
- Any metadata part can be `None`, so check before using it.

## 4D-STEM

```python
from autoscript_tem_microscope_client.enumerations import CameraType
from autoscript_tem_microscope_client.structures import StemDataSettings

settings = StemDataSettings(dwell_time=1e-3, detector_types=[CameraType.BM_CETA], size=128)
microscope.acquisition.acquire_stem_data_advanced(settings)               # returns nothing
```

- **The data does not come back through Python.** The call only starts the scan, and the data is saved elsewhere. GloPTEM's folder watcher picks it up.
- Start watching the folder *before* the scan, and wait for the file to stop growing before reading it.
- Support depends on the camera. Check the release notes for ours.

## Seeing the operator's own images

We found no event or callback that reports images taken in other software. AutoScript returns only what it acquires itself. This is why GloPTEM also watches the save folder.

## Moving the stage

**Version 1 of GloPTEM must not move the stage.** This is here so you recognise the calls in review.

| Call | What it does |
|---|---|
| `stage.absolute_move(pos)`, `stage.relative_move(delta)` | moves directly |
| `..._move_safe(...)` | sets tilt to zero first, to avoid touching the pole piece |
| `stage.move_to_pixel(point, detector)` | centres a point in an image; useful later for click-to-move |
| `stage.get_axis_limits(axis)` | allowed range |

"Safe" only covers the tilt. It does not mean that any position is safe.

## Rules for our code

1. **Only `src/gloptem/microscope/autoscript.py` imports AutoScript**, and it does so inside a function, so the rest of the app works without it.
2. **Never assign to a microscope property** in version 1. `x = microscope.optics.scan_rotation` reads. `microscope.optics.scan_rotation = x` changes the instrument.
3. **Blank the beam in a `finally`** if your code unblanks it, so that an error cannot leave the sample exposed.
4. **Use one connection.** Route all calls through one place, so polling and captures do not collide.
5. **Use a timeout around waiting for files**, and report failures instead of retrying an exposure automatically.
6. **Log every call** with its time and arguments. It is the only way to work out afterwards what happened.
7. **Test with a fake first.** Write a small stand-in object with the same attribute paths for unit tests.

## Test on the microscope

Do these with the responsible operator, on a robust sample. Record the answers here.

| Question | Why it matters | Answer |
|---|---|---|
| Is AutoScript licensed, and which server version? | decides what we can use | |
| Which state values can we read in each mode? | decides what the probe history contains | |
| Do readings match the microscope's own screen? | catches unit and sign errors | |
| Can state be read during an acquisition? | decides whether long scans leave gaps | |
| Does reading once a second disturb anything? | sets the polling rate | |
| For a partial region, does `size` count pixels in the region or in the full field? | a mistake gives the wrong pixel size | |
| Does a positive stage x move the image left or right? And y? | needed to place images | |
| Which way is positive scan rotation? | needed to place images | |
| Does a HAADF capture need the detector inserted first? | a blank image otherwise | |
| Is the beam blanked after a capture? | dose | |
| Where are 4D-STEM files saved, and in what format? | needed by the folder watcher | |
