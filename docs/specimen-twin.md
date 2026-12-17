# Specimen twin

The twin brings registered fields into one specimen coordinate system. Move a probe through the
reference and see which fields contain that point. Replay the acquisition sequence, compare
coverage at different depths and save a view for someone else to inspect.

## Try the demo

Choose **Launch specimen twin demo** on the GloPTEM Start screen. The first launch fits the
synthetic fields on CPU. The server caches that result until it restarts. Each viewer has its
own independent history. Alternatively, from a project installation, run

```bash
gloptem twin-demo --out sessions/twin
```

Open `sessions/twin/index.html` in a browser. The file contains the previews, transforms and
viewer and works offline. Use a separate output directory from the registration report.

1. Choose **Replay**. The reference appears first. The coloured outlines in the 3D view show
   fitted fields as they arrive. Drag that view to rotate the specimen.
2. Choose **Coverage**. Move **Z slice** to see where high-magnification volumes overlap.
   On the default fixture, **Reset** returns to a point covered by five fields.
3. Click an acquisition to centre the probe on its location. Click or drag on the XY section,
   or use the arrow keys. The probe lists only fields that pass the review rule and contain
   this point at the current depth. The orange unrelated control remains visible for inspection.
4. At the end of the timeline, try an unmeasured point near a corner. Add an EELS scan and a
   4D-STEM scan. Compare the two projected layers and **Exposure**, then step back twice.
   Adding a scan is disabled while viewing earlier history. Move to the end to continue.
5. **Save twin** downloads an offline HTML snapshot with the probe, view, added scans and
   timeline position. Open that file directly to continue. **Reset** removes extra scans in
   the open view. **Export probe record** saves the current point and contributing fields as JSON.

## Inspect a reconstruction

Use **Open → Open in 3D** with a calibrated MRC volume or folder. Alternatively, choose
**Review 3D registration report** and load a [registration report](volumes.md).
Select **Specimen twin** at the top of the review window. Switch back with **Registration review**.
Report mode uses the report's field order for replay. It cannot infer the original acquisition
times. It contains no artificial spectroscopy, diffraction or exposure layers.

## Interpretation

- The visible section is the XY plane of the reduced reference. The viewer inverts each rigid
  child-to-reference transform to sample the field at that reference point. The probe reports
  distances in nm from the centre of the first reference preview voxel. JSON index arrays
  follow Z, Y, X order. They refer to previews. Use the original transforms for numerical work.
- Structure blends 25% reference with 75% mean field intensity at covered pixels, using nearest
  preview samples. The images are scaled independently. Use this for spatial review only.
  Coverage is the percentage of XY reference samples in this slice covered by at least one
  accepted field. Excluded fields never contribute to the blend, count or probe matches.
- Only the synthetic demo contains modelled scan signals. Two maps derived from a projection
  and smooth spatial variations control illustrative peaks and a sixfold spot pattern.
  Both are XY measurements, so they stay fixed when changing depth. No element identification
  or crystal orientation is inferred from experimental data.
- Exposure is an arbitrary relative counter. The reference contributes one unit, each EELS
  scan adds three and each diffraction scan adds two in its footprint. This omits tomography
  exposures and cannot be used to estimate a physical dose or guide an instrument.
- The viewer runs locally and has no microscope control. Snapshots include specimen previews
  and field names. Check these before sharing experimental data.
