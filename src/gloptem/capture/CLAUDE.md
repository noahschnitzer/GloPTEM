# Files

| File | Job |
|---|---|
| `watcher.py` | `Watcher` notices new files once they are complete. It looks every second, as that also works on network drives |
| `past.py` | `inspect` says what an earlier experiment holds, and which export covers it. `raw_files` finds its files after a move |
| `state.py` | `fill` adds the stage position from the state log to a file that has none |
| `readers.py` | `read` turns one file into `Recording`s. `link` connects scans to the survey images they were drawn on |
| `stitch.py` | `stitch` joins images into one at their solved places, blending where they overlap. Used by `gloptem stitch` |

A `Recording` holds the `Acquisition` record, functions that load its images, the lazy 4D-STEM array, and warnings.

## What each file holds

| | Stage | Time | Scan region |
|---|---|---|---|
| GMS `.dm4`, `.dm3` | Micrometres and degrees | Survey images have UTC. Scans have only the computer's clock | `Spectrum Image Rect`, in survey pixels |
| Velox `.emd` | Metres and radians | UTC | `Scan.ScanArea`, as fractions of the full field |
| Velox 4D-STEM `.mrc` + `.xml` | None | With time zone | None |
| Nion Swift `.dm3` | Metres and radians | With time zone, when present | None |
| GloPTEM's own `.tif` (`write_capture`) | Metres and radians, read at the scan | UTC | None |
| Others | None | Sometimes | None |

## Keep

- **The recorded region is better evidence than comparing images** for a 4D scan, whose own image is small and full of
  scan artefacts. On one real scan a landmark was within 1.5 survey pixels of where the region put it.
- **It is void if the stage moved after the survey image.** This happens in real data.
- **Anything missing or assumed goes in `warnings`.** Never fill in a stage position or pixel size.
- **Velox `.emd` is read with h5py.** RosettaSciIO drops metadata stored per frame, such as DCFI measured shifts and
  objective lens strength, which matter for Lorentz sweeps. Its standard metadata also rounds stage positions to 1 um,
  and it needs another package to open any file with EDS in it. Agreed with the team in December 2026.
- **EDS element maps are images of their scan,** listed after what the detectors recorded, so matching uses the
  recorded image. Velox names each map only in `Displays/ImageDisplay`. Other calculated images are kept only when
  nothing was recorded.
- **Load lazily.** Real 4D-STEM files reach 35 GB. Opening one must read only its header.
- **Identifiers come from the file,** so importing it twice, or a copy of it, gives the same acquisition.
- **Tests build their own files.** Do not commit real data.

## Still to do

- Where the scanned area of a Velox image sits when its full-field image is missing: the `Acquisition` record has no
  place for it
- The scan size and region of Velox 4D-STEM. Its stage position now comes from the state log
- The rotation sign of GMS and Velox relative to each other, which must be measured
