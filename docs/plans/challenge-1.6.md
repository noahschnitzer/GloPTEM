# Challenge 1.6 · Multiscale registration of electron tomograms

**First deliverable** — Place the 14 high-magnification reconstructions in their medium-magnification reference. For each field, provide a 4×4 transform, evidence for the placement and a way to inspect possible errors. A reader should be able to reproduce the run and decide whether to trust any individual result.

[Try the offline demo](../../examples/tomography/index.html) · [Run the code](../volumes.md) · [Challenge brief on Miro](https://miro.com/app/board/uXjVH5mMH78=/?share_link_id=878404743989) · [RFI evaluation code](https://github.com/rosalindfranklininstitute/ML4MicroscopyHackathon3/tree/07daee431579a27525445f765c48aade109fe9da)

## Starting point

The branch includes 3D MRC import, CPU and CUDA translation search, rigid refinement, a learned review flag and a browser viewer. The [synthetic benchmark](../../examples/tomography/benchmark.json) covers 14 known placements. Mean three-slab SSIM was 0.354 for phase correlation, 0.459 for translation alone and 0.805 after rigid refinement. The unrelated control was flagged. The simulated fields share an underlying density, so these numbers only establish performance on this fixture.

**Experimental validation is the next priority.** Keep the current implementation as the baseline. Record its commit before changing the solver. Use one reconstruction family throughout the first run. Keep the low-magnification volume and the second reconstruction family for follow-up checks.

## Divide the work

Choose a row and create a topic branch from `origin/hackathon-project`. Record the owner and first result in the team's working notes. The file boundaries below let people work in parallel.

| Work | Start here | Hand off |
|---|---|---|
| A · Data and geometry | [MRC reader](../../src/gloptem/volume/registration.py), [download script](../../scripts/fetch_tomograms.sh) | Inventory, one verified pair, paths to the other 13 fields |
| B · Registration | [Solver](../../src/gloptem/volume/registration.py), [pipeline](../../src/gloptem/volume/pipeline.py) | Baseline run, then one tested improvement per change |
| C · Independent evaluation | [3D evaluation](../../scripts/score_volume.py), [stress tests](../../scripts/stress_volume.py), [model](../../src/gloptem/volume/confidence.py) | Per-field table, comparison plots, failures and review decisions |
| D · Review and communication | [Viewer](../../src/gloptem/volume/viewer.html), [launcher](../../ui/src/Setup.tsx), [pitch](../volume-pitch.md) | Reproducible demo, three-plane examples, two-minute walkthrough and short write-up |

To start a change from the shared branch, replace `your-topic` with a short task name.

```bash
git fetch origin
git switch -c your-topic origin/hackathon-project
```

While the download runs, B can test partial overlaps, C can prepare the results table and D can rehearse the demo. A should check the first available MRC header and free scratch space. With two people, combine A with B and C with D.

## 1 · Establish a trustworthy reference pair

- [ ] Verify archive checksums against the [medium](https://zenodo.org/records/24981332) and [high](https://zenodo.org/records/24986409) IsoNet records. Check free space before extracting. Keep downloads and intermediate volumes under ignored storage.
- [ ] List file identifiers, reconstruction family, dimensions, axis mapping, voxel pitch in Å, origin, physical extent and any available stage or tilt metadata. Exclude masks, raw tilt stacks, duplicate reconstructions and intermediate files from the field list.
- [ ] Inspect XY, XZ and YZ for one pair. Check handedness, contrast polarity, empty padding, orientation and whether the field fits in the reference in depth. Record any axis conversion as a matrix so it can be undone.
- [ ] Run the first pair through the entire pipeline, including evaluation and browser review. Confirm the field centre and an off-centre landmark map to the expected locations. If either is wrong, check axis order, units, transform direction and bin-centre offsets before adjusting the optimiser.

**Shared convention.** Multiply a child column vector [z, y, x, 1] by the stored matrix to obtain original reference voxel indices. Integer indices denote voxel centres. Test both directions on known landmarks. The browser uses reduced previews. Use the matrices in `transforms.json` for numerical work.

## 2 · Run the unchanged baseline on all fields

Use the [environment and starter setup](../tomography.md#reproduce-the-controlled-benchmark). In this example `high/` contains only the selected 14 volumes. Run from the same directory throughout. Use a new output folder per experiment.

```bash
data=sessions/challenge16/real
out=sessions/challenge16/baseline
gloptem register-3d "$data/medium.mrc" "$data"/high/*.mrc --out "$out" --device auto --limit 256
PYTHONPATH=sessions/challenge16/starter/src python scripts/score_volume.py "$out/transforms.json" --limit 256
```

- [ ] Preserve the manifest, Git revision, command, device, working strides, wall time, peak RAM and GPU usage. If one field stops the batch, isolate it and finish the others in separate output folders. Account for every input, including failures.
- [ ] Compare phase correlation, normalised translation search and rigid refinement on identical inputs at the same resolution. Report per-field SSIM and difference from the pinned RFI implementation. Record how many fields ran, how many were flagged and how many were independently confirmed.
- [ ] Label reduced-resolution evaluations clearly. For full-resolution verification, sample only the three required child slabs from the original reference with the original-index transform. First compare this implementation against the unmodified starter on small arrays, including interpolation and boundary handling. If exact equivalence is unverified, publish it separately as a diagnostic.
- [ ] Check several landmarks away from the central sections. Have a second person inspect the weakest field, a typical field and the largest improvement without seeing the model score first. Report landmark disagreement in physical units where correspondences are defensible. Reserve ground-truth pose errors for known transforms.

## 3 · Let the failures choose the next change

| Observed failure | First experiment | Evidence to keep |
|---|---|---|
| Child thicker than the reference or cut off at a boundary | Search a central subvolume and refine over valid overlap with a minimum support requirement | Overlap fraction, valid depth range and a cropped synthetic control |
| Correct structure, wrong orientation | Try several coarse physical rotations and refine the best distinct peaks | Initial and final orientations, runner-up margin and runtime |
| Repeated structures give plausible false matches | Compare independent depth bands and neighbouring high-field overlaps where available | Disagreement in nm and a visibly ambiguous example |
| Binning loses small features | Refine a local crop at higher resolution, composing crop and bin offsets into the original transform | Landmark error and memory use at two resolutions |
| Contrast or missing-wedge artefacts dominate | Compare masked, band-limited matching with the unchanged input | Side-by-side slices and per-field changes on the same reconstruction |

Use a small, declared development subset to choose parameters. Freeze the configuration before running the remaining fields. Record any later changes. Keep an improvement when it helps independent checks without introducing unexplained gross failures. Always keep the original baseline for comparison.

## 4 · Check whether the review flag helps

- [ ] Compare the learned flag with an NCC-only threshold and the peak-margin rule on the same held-out specimens. Report false accepts, correct placements sent for review and coverage at a fixed threshold.
- [ ] Include unrelated volumes, ambiguous repeated structures, partial overlap, larger tilts and changed noise. Keep source specimens separate between training and testing.
- [ ] Review disagreements between the classifier and human inspection. On experimental data, describe the model output as a review aid. Avoid interpreting it as a calibrated probability without independent validation.
- [ ] If both WARP and IsoNet reconstructions are available, compare poses for corresponding fields in common physical coordinates. They are paired reconstructions of the same acquisitions, so count each acquisition once.

## 5 · Deliver a result another team can inspect

- [ ] Publish a per-field table with field ID, method, evaluation resolution, SSIM, overlap, review status and reason. Include blanks with explanations for failed fields. Show the overall mean, median and worst field alongside coverage.
- [ ] Show the same feature before and after alignment in all three planes. Include one failure or review case. Distinguish synthetic and experimental figures throughout.
- [ ] Verify the standalone HTML on a second computer. Reproduce the CPU demo from a clean checkout, run the volume tests and build the UI. Confirm the **Open** path recognises the synthetic folder, an individual MRC and a normal image stack.
- [ ] Update the [draft summary](../../examples/tomography/GloPTEM-summary.pdf) and [video script](../volume-pitch.md) with verified results, team contributions, prior work and data/software credits. Check the [submission requirements](https://kaliningroup.github.io/mic_hackathon_3/submissions/). Test the final code revision, summary and video links in a signed-out browser.
- [ ] If time remains, register medium to low magnification and compose the transforms to show all three scales. Validate the composed map against independent landmarks before presenting it.

**If only part of the dataset arrives**, freeze the available subset, state exactly which fields were processed and show the complete synthetic control experiment separately. Prioritise one reproducible experimental comparison over adding another feature.
