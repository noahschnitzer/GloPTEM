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

1. Drag the maximum intensity projection to rotate it. Scroll to zoom.
2. Choose field 05. Switch from phase correlation to translation only, then rigid refinement.
3. Move the reference/field slider back and forth. Look for the same structures in all three
   planes. Change the depth of each slice independently.
4. Inspect the orange control. The solver always proposes a pose, even for an unrelated
   field. Its low score is a reason to inspect the match before using it.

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
| Phase correlation | 0.354 | 0.708 | 6.62° |
| Translation only | 0.459 | 0.658 | 6.62° |
| Rigid refinement | 0.805 | 0.023 | 0.17° |

The RMS value is measured over a regular interior grid and then summarised across 14 fields.
The CPU and CUDA runs produced identical refined matrices for this fixture.

The model used 2,400 candidate transforms on 20 training specimens. On 720 candidates from
six different specimens, ROC AUC was 0.983 and Brier score 0.047. At threshold 0.8 it passed
19 of 485 incorrect candidates and flagged 31 of 235 correct candidates.
A separate end-to-end run on six further specimens included standard, noisy, limited-tilt
and larger-rotation fields plus unrelated controls. All 24 related poses had RMS error under
one reference voxel. The review rule flagged one of these and all six unrelated fields.
No experimental Challenge 1.6 volumes have been scored yet.
