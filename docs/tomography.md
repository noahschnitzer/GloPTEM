# Challenge 1.6 · Multiscale registration of tomogram projections

GloPTEM searches for high-magnification fields in a medium-magnification reference.
The alignment is in XY only. It assumes similar orientations, contrast polarity and
comparable central sections. It cannot resolve depth or compensate for out-of-plane tilt.
This workflow runs independently of live microscope capture.

## Reproduce the controlled benchmark

From the repository root in the project virtual environment, use a fresh data directory.
The scorer needs the [RFI starter](https://github.com/rosalindfranklininstitute/ML4MicroscopyHackathon3)
and its metadata reader. Skip the clone if the starter is already present.

```bash
python -m pip install -e '.[tomography]' mdocfile pandas
d=sessions/challenge16
git clone https://github.com/rosalindfranklininstitute/ML4MicroscopyHackathon3 "$d/starter"
git -C "$d/starter" checkout 07daee4
s="$d/synthetic"
python scripts/tomogram_fixture.py "$s"
gloptem register-mrc "$s/medium.mrc" "$s"/high-*.mrc "$s/unrelated.mrc" \
    --out "$s/results" --title 'Synthetic benchmark · 14 crops and one negative control'
PYTHONPATH="$d/starter/src" python scripts/score_tomograms.py \
    "$s/results/registration.json" --truth "$s/truth.json"
```

Open `results/index.html` locally. Toggle each green outline and vary opacity to compare
the images. The orange squares suggest up to three non-overlapping fields outside accepted
placements. The ranking uses the 75th percentile of gradient magnitude after Gaussian smoothing
(σ = 2 pixels), excluding a one-field border. Scores depend on image intensity and can
favour noise or artefacts. Use operator judgement. The report sends no instrument commands.

The fixture uses repeated noisy sections of a synthetic 2D scene, a known 2× scale difference
and translation only. All 14 crops were accepted and the unrelated control rejected.
Median centre error was 0.015 reference pixels, maximum 0.027. Mean starter SSIM was
0.712 over accepted matches. These figures do not establish accuracy on cryo-ET data.

## Run on the challenge volumes

The [medium](https://zenodo.org/records/24981332) and [high](https://zenodo.org/records/24986409)
IsoNet archives by Nikolai Juraschko and Tobias Starborg (CC BY 4.0) total about 64 GB
compressed. Allow additional extraction space. `bash scripts/fetch_tomograms.sh` resumes
downloads in `sessions/challenge16/archives` and checks the published MD5 digests.
Inspect archive paths with `tar --zstd -tf` and select the corresponding reconstructions.
The data host refused this workspace's download requests. Challenge results are pending.

```bash
gloptem project-mrc medium.mrc medium.tif --frames 10
gloptem register-mrc medium.mrc high/*.mrc --out sessions/challenge16/real
PYTHONPATH=sessions/challenge16/starter/src python scripts/score_tomograms.py \
    sessions/challenge16/real/registration.json
```

The TIFF export is optional. Commands expect uncompressed, standard XYZ MRC files with
positive square XY calibration. The mean uses up to ten central planes by default.
The starter always scores the central ten child sections and requires at least ten.
Run scoring from the same directory as registration. Use a separate output folder per run.

- `registration.json` gives section intervals (zero-based, end exclusive), rejection reasons,
  correlation, centre covariance in reference pixels squared and proposed fields.
  `child_to_parent_xy` maps child pixel corners to reference corners. `scipy_yx` maps child
  row/column centres to reference centres for sampling with SciPy and the starter.
- `scores.json` gives accepted-only SSIM and difference scores. Report acceptance counts
  alongside the mean. Centre errors require known fixture offsets.

## Local HAADF visual check

With the project's local `example_data.zip`, run the following once in a fresh HAADF folder.

```bash
python scripts/haadf_example.py
d=sessions/challenge16/haadf
gloptem register-mrc "$d/survey.mrc" "$d/scan.mrc" --out "$d/results" \
    --title 'Local HAADF · estimated relative scale'
```

This example uses the first complete overview frame. Including the partly blank second
frame gave an ambiguous match. The complete frame gave correlation 0.476. The MRC sizes
encode a ratio inferred from nominal magnifications and scan dimensions, with the reference
set to one arbitrary unit. No absolute physical calibration or ground truth is available.
