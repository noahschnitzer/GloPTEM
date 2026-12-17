# GloPTEM · Two-minute demonstration

Use the synthetic example in `sessions/challenge16/demo3d/index.html`. Keep the specimen
label visible. Update the results segment only after evaluating experimental volumes.

| Time | Screen | Narration |
|---|---|---|
| 0–15 s | Start on the full specimen. Rotate it slowly. | A high-magnification tomogram shows a tiny part of a specimen. Where exactly does that part belong in the wider view? And how would you know if the computer put it in the wrong place? |
| 15–33 s | Select field 05. Hide the other placements. Switch to phase correlation. | We created a synthetic reference with fourteen overlapping fields and one unrelated control. We know where each field belongs, so we can measure how well a method recovers its position. Here a phase correlation search picks the wrong neighbourhood. |
| 33–54 s | Switch to translation only, then rigid refinement. | GloPTEM uses the voxel sizes to compare volumes at a common physical scale. GPU-accelerated normalised correlation searches all three dimensions. A second step adjusts position and orientation together, including rotations out of the image plane. |
| 54–73 s | Scroll down. Move the reference/field slider. Scrub across several Z slices. | Watch the structures as I switch between the reference and the measured field. I can check the match in all three planes. Each volume also gets a four-by-four transform in its original voxel coordinates for downstream analysis. |
| 73–94 s | Select the unrelated control. Show its review label and low score. | Correlation will always find a best candidate, even when nothing belongs here. We trained a classifier to look for consistent agreement across depths and scales. This control was deliberately taken from another specimen. GloPTEM flags it for review. |
| 94–112 s | Show the numerical comparison in the summary. | On fourteen simulated fields, mean structural similarity rose from 0.46 with translation alone to 0.81 after rigid refinement, using the challenge team's scoring code. Median rotation error was 0.17 degrees. We still need experimental validation. |
| 112–120 s | Return to the full specimen. | GloPTEM gives microscopists a shared spatial map, with a way to inspect every proposed match. You can try this example offline. |
