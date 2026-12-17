# Matching

Finds where a higher-magnification image sits inside a lower-magnification one. It does not decide where images
belong on the specimen; that is the solver's job.

| File | Job |
|---|---|
| `match.py` | `find` uses the region selected in GloPTEM, or searches the whole image. `match` compares two images around any prediction. `to_record` turns a good result into a `Match`, and a doubtful one into `None` |
| `choose.py` | `search_area` decides whether two images are worth comparing, and how widely to search. The overview is searched whatever the stage says |
| `linking.py` | `linking_image` decides whether an image needs a linking image, and suggests its field of view |
| `overlap.py` | `match_overlap` finds where two images of the same scale meet, such as cells of a grid, from the strip they share |
| `evaluate.py` | Scores the matcher on pairs with known answers |

## Using it

`find(parent, child, region, scale)` is the usual way in. Pass `region` when the close-up was selected in GloPTEM, as
(left, top, width, height) fractions of the parent. Pass `None` when it was not, such as a region picked in Velox.

- It looks near the region first, then searches the whole parent if the child is not there. `near_region` says which.
- Always pass `scale` from the pixel sizes if known, in case the close-up was not taken exactly as selected.
- On real images, a region took about 1.4 s and placed 96 of 112. Without one it took about 11 s and placed 89. A full
  search of a 2048-pixel image can take over a minute when both contrasts are tried.
- If the region is found to be wrong, the result is still a normal match. Deciding that the specimen slipped is area
  2's job.

`match(parent, child, predicted, covariance)` takes two 2D arrays, the predicted child-to-parent transform, and
how uncertain the child's predicted centre is, in parent pixels squared. It can take several seconds, so run it off
the server's event loop.

Use `contrast="either"` unless you know how the two detectors compare. Detector names are not a reliable guide: in
one real session, an overview named DF-S had bright-field contrast. It takes twice as long.

`linking_image(target_id, acquisitions, solution)` needs a `Solution`, so it depends on area 2. Call it after matching
has been tried and before the stage moves. It only suggests; a person decides whether to expose the specimen.

`match` first takes the predicted rotation and scale as right, which needs one comparison rather than about 35. On
2026-12-16, 23 real matches were all within 0.06 degrees and 0.3% of the metadata. If the child is not found beyond
doubt (`QUICK_LEAD`), everything the sigmas allow is searched, so a wrong rotation costs time and not the match.

`match_overlap(first, second, predicted, covariance)` cuts out the strip of `second` predicted to lie inside `first` and
finds it with `match`, so the same refusals apply. It keeps the predicted rotation and scale: a thin strip fixes where
it is far better than how it is turned. So pass a rotation and scale that are right, such as those from the metadata
for two images scanned alike. Taking them from a coarse parent left neighbours 2 to 3 nm apart on simulated cells.

## Keep

- **A wrong match is worse than none.** Do not loosen a threshold to accept more without running `evaluate.py`.
- **The best position and its rivals get the same fine adjustment.** Comparing an adjusted winner with unadjusted
  rivals made perfect lattices look certain.
- **The parent patch is filtered within the child's outline.** Filtering it with its surroundings skews the scale.
- **A rival must be a separate peak.** A point on the slope of the right answer climbs back to it, which made good
  matches look doubtful.
- **Tune on seeds below 1000 and report on seeds from 1000 up.** Once you have tuned on a seed, its score means
  nothing.
- **Contrast is evened out before comparing.** Without it, the thick edge of a real lamella outweighs the small
  landmarks, and the answer slides along the edge.
- **Rows never scanned are ignored in the parent.** Crop them off a child before matching it; its centre would
  otherwise be wrong.

## Not covered yet

- A change of tilt between the images
- Lattice-level alignment (`method="lattice"`), and listing the alternatives when several positions fit
- Images that tear or jump during the scan
- A close-up with almost no contrast except the lattice, even when its position is right

## Seen on real data

- **Nested FIB lamella, at about 24.5 kx, 70 kx and 1.15 Mx.** The whole chain was found, and each link confirmed
  by locating separate parts of the image independently. The 70 kx image was rotated about 6 degrees.
- **Pass an honest `rotation_sigma` and `scale_sigma`.** That rotation is refused with the defaults. In another
  session, the pixel sizes reported for two images disagreed by 9%.
- **Use every detector, with `contrast="either"`.** For the same two images, 13 of 24 detector and frame pairs were
  accepted, and all of those agreed. With `"same"`, 6 were.
- **Searching a whole 2048-pixel image takes about 25 s.** A prediction within a few hundred pixels is much faster.

- **A linking image must be wide.** In the noisy overview, views under about 250 pixels across were almost never
  found, and those of 320 nearly always were, because landmarks are sparse.

One lamella was used to choose `BACKGROUND_PX`, `EVEN_OUT`, `LINK_PX` and `CLOSE_PX`, so results on it are not an independent test.
