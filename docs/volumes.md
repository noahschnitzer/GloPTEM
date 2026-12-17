# Challenge 1.6 · Where does this tomogram belong?

GloPTEM fits a rigid 3D pose for each high-magnification field within a calibrated reference.
The browser shows the proposed poses together and lets an operator compare the underlying
volumes on three orthogonal planes. The review is offline and never controls an instrument.

## Run the demonstration

For a quick look, open the [precomputed CPU demo](../examples/tomography/index.html) locally.
The [benchmark](../examples/tomography/benchmark.json) and [stress cases](../examples/tomography/stress.json)
are included alongside the [editable summary](../examples/tomography/summary.html).
The steps below regenerate the volumes and transforms.

From the repository root, install into a Python 3.11+ environment. Use a fresh output
directory for each demo so existing MRCs are never replaced.

```bash
python -m pip install -e '.[tomography]'
gloptem demo-3d --out sessions/demo3d
```

Open `sessions/demo3d/index.html` directly in a browser. The file is self-contained.
Alternatively, in a current build of GloPTEM choose **Start → Review 3D registration report**
and select the same HTML file. No Zenodo account, GPU or Node build is needed for the
standalone demo. To enable GPU search on a CUDA 12 workstation with the runtime libraries
installed, add `python -m pip install -e '.[cuda]'` and specify `--device cuda`.
The automatic backend falls back to NumPy if the CUDA smoke test is unavailable.

The review is a workspace. The 3D view, the slice and the evidence are floating windows: drag one by its title
bar, resize it from any edge or corner (each has a minimum size), expand it with ⤢ or a double-click on its bar,
and let them overlap. The side panel lists the windows. Click a name to bring that window to the front and flash
its edge, untick it to hide it, or choose **Arrange** to put them all back. Below the windows it lists the data:
the wide field (the reference) first, then every volume placed in it.

1. In the 3D view, drag to orbit and shift-drag (or right-drag) to pan. On a trackpad, two-finger scrolling
   orbits, pinching zooms, and shift with two-finger scrolling pans. A mouse wheel zooms. Double-click resets.
   If the direction feels backwards, tick **Invert scroll**.
2. Click a field's name in the side panel, or click its box in 3D. Switch the placement from phase correlation to
   translation only, then rigid refinement.
3. In the slice, choose the plane (XY, XZ or YZ) and move the depth slider, or scroll over the slice. The yellow
   plane in the 3D view marks it. Compare the reference and the field with **Blend**, **Overlay** (reference in
   magenta, field in green) or **Difference**.
4. To look at a few volumes, choose **None**, then tick them. Use ★ to mark volumes you find interesting and
   **★ Marked** to show only those. **! Review** shows only the placements with a red mark. Click the wide field
   to see just the reference in the slice.
5. Inspect the orange control. The solver always proposes a pose, even for an unrelated field. Its low score and
   the reasons in the evidence window are a reason to inspect the match before using it.

## Open raw MRC files from the Start screen

Choose **Open**, select a reconstructed MRC file or a folder, then choose **Open in 3D**.
For the demo, select the `synthetic` subfolder. The launcher reads the MRC headers and
selects the largest physical XY footprint as the reference. Change the reference if needed.
Clear **Register other volumes in 3D** to inspect just the selected volume. The viewer
shows a reduced preview with independent XY, XZ and YZ sliders. The launcher computes
the review in memory. Use the CLI below to save the matrices and a portable report.

Automatic detection requires multiple sections and an MRC volume space group (1–230).
MRC image stacks (space group 0) and Velox MRC/XML pairs keep their existing import paths.
For a known reconstruction with an ambiguous stack header, use the explicit CLI below.

## Register experimental reconstructions

Use **one medium reference and the corresponding high fields**, all from one reconstruction
series. Inputs must be extracted, real, standard-axis XYZ MRC volumes with positive voxel
sizes in angstroms. Do not pass raw tilt series or diffraction stacks. See the
[dataset links and archive checksums](tomography.md#run-on-the-challenge-volumes).

```bash
gloptem register-3d medium.mrc high/*.mrc --device cuda --out sessions/real3d
```

- `transforms.json` contains phase, translation-only and refined 4×4 matrices per field.
  Multiplying a column vector [z, y, x, 1] of original child voxel indices returns original
  reference indices. Use that matrix directly with SciPy affine_transform on the reference,
  setting the output shape to the child shape. Voxel centres have integer indices.
- `index.html` contains reduced 8-bit previews. Intensities are scaled per volume. Review
  scores and pass labels always refer to rigid refinement, even when inspecting baselines.
- The working grid uses slab-wise mean pooling to at most 256 samples per axis. Incomplete
  trailing blocks are discarded. Use `--limit` to adjust the resolution and memory cost.
  A matrix expressed in original indices is still estimated at the working resolution.
- Only fully contained axis-aligned templates spanning at least five working voxels per axis
  are searched. The initial search assumes common orientation, accurate scale and similar
  contrast. Severe rotations, cropped thickness, missing structure, repeated texture and
  nonrigid distortions can all cause failure. The solver does not search arbitrary rotations.

## Checking and exporting a registration

Each field in `transforms.json` and in the review carries more than a pass or review label.

- `sigma_nm`, `sigma_deg` and `edge_nm` give the 1σ uncertainty of the pose, from the curvature of the correlation
  at the fit: per axis in nm and degrees, and the displacement at the worst corner of the field. The formula is
  inflated by a factor measured on synthetic fields (`INFLATE` in `volume/uncertainty.py`), so it covers about 90%
  of them there. It has not been checked on experimental volumes. Treat it as relative until it has.
- `reasons` says in words why a field should be looked at: part of it outside the reference, weak or unevenly
  distributed agreement, a rival position that scores almost as well, a large uncertainty, or disagreement with an
  overlapping field that passed.
- `overlaps` lists the correlation between each field and the fields it overlaps, sampled at the same reference
  points. It does not use the reference, so it is an independent check.

```bash
# the WARP and IsoNet reconstructions of the same fields: how far apart are the two answers?
gloptem compare-3d sessions/warp/transforms.json sessions/isonet/transforms.json --out sessions/agreement.json
# each field resampled onto the reference grid, with the reference over the same box (origin set for ChimeraX)
gloptem export-3d sessions/real3d/transforms.json --out sessions/real3d/aligned
```

`compare-3d` pairs fields by file name, or by order if the names differ, and assumes both reconstructions share a
physical origin. `export-3d` writes `<field>_in_reference.mrc` and `<field>_reference_crop.mrc`; voxels the field
does not cover are zero.

### Harder placements

The search also handles a field turned in-plane, a field that hangs over the reference's edge and a reference
thinner than the field. If the first search (same orientation) is weak or ambiguous, the field is turned in steps
of 8° up to 40° and refined from the best-supported turn, which has to beat no turn by a clear margin. Positions are
searched with a masked correlation over the voxels both volumes cover, weighted by the fraction that overlaps.

`python scripts/stress_hard.py out.json` runs these cases. On six specimens each, 0 of 24 placements were within one
reference voxel before and 24 of 24 are now, with no false accepts. The original stress cases are unchanged except
that one of six large three-axis rotations (about 14°, 18° and 14°) is now missed rather than barely hit. Both
times it was flagged.

## How it works

After voxel calibration, FFT phase correlation gives a baseline. A separate 3D normalised
cross-correlation search supplies the translation for bounded rigid refinement. FFTs and
peak search can run on CUDA. The CPU refines translation and a physical rotation vector
at two smoothing levels, sampling the child interior. The search allows five working
voxels of adjustment and up to 0.26 radians per rotation-vector component.

The logistic classifier uses global correlation, depth consistency, texture and smooth
correlations, and the fraction of samples inside the parent. Training labels use RMS
error below one reference voxel. The UI requests review if the score is below 0.80
or a competing translation is within 0.03 correlation of the best. The scores are
**simulation-derived and uncalibrated on experimental specimens**.

## Reproduce the evaluation

Use the [Rosalind Franklin Institute starter](https://github.com/rosalindfranklininstitute/ML4MicroscopyHackathon3)
at revision 07daee4, with mdocfile and pandas installed as in the [projection guide](tomography.md).
Run from the same directory as registration. The scorer includes all related fields, even
when flagged for review. The synthetic negative control has no target pose and is excluded
from the similarity and error averages.

```bash
d=sessions/demo3d
PYTHONPATH=sessions/challenge16/starter/src python scripts/score_volume.py \
  "$d/transforms.json" --truth "$d/synthetic/truth.json"
python scripts/stress_volume.py "$d/stress.json"
python -m pip install -e '.[training]'
python scripts/train_volume.py "$d/retrained.json"
```

For real data omit `--truth`. The starter compares three central slabs after warping the
reference and requires at least 32 working Z planes. The scorer uses the same default
working limit as the solver. Its JSON records the evaluation resolution.

### Synthetic results

Seed 1601 generates one textured specimen with shell-like structures, 14 fields and one
unrelated control. The fields are interpolated from the same underlying density at twice
the sampling rate, with rotations, anisotropic voxels, approximate Fourier missing wedges
and independent noise. They lack independent high-frequency detail and realistic microscope
transfer functions. These are controlled software tests.

| Method | Mean RFI 3D SSIM | Median RMS displacement (nm) | Median rotation error |
|---|---:|---:|---:|
| Phase correlation | 0.380 | 0.728 | 6.62° |
| Translation only | 0.455 | 0.658 | 6.62° |
| Rigid refinement | 0.805 | 0.023 | 0.17° |

The RMS value is measured over a regular interior grid and then summarised across 14 fields.
The CPU and CUDA runs produced identical refined matrices for this fixture.

The model used 2,400 candidate transforms on 20 training specimens. On 720 candidates from
six different specimens, ROC AUC was 0.983 and Brier score 0.047. At threshold 0.8 it passed
19 of 485 incorrect candidates and flagged 31 of 235 correct candidates.
A separate end-to-end run on six further specimens included standard, noisy, limited-tilt
and larger-rotation fields plus unrelated controls. 23 of the 24 related poses had RMS error
under one reference voxel. The one that did not (a rotation of about 14°, 18° and 14° about
the three axes) and all six unrelated fields were flagged for review.
No experimental Challenge 1.6 volumes have been scored yet.
