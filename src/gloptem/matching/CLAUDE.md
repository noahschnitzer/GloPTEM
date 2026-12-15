# Matching

Finds where a higher-magnification image sits inside a lower-magnification one. It does not decide where images
belong on the specimen; that is the solver's job.

| File | Job |
|---|---|
| `match.py` | `match` compares two images. `to_record` turns a good result into a `Match`, and a doubtful one into `None` |
| `linking.py` | `linking_image` decides whether an image needs a linking image, and suggests its field of view |
| `evaluate.py` | Scores the matcher on pairs with known answers |

## Using it

`match(parent, child, predicted, covariance)` takes two 2D arrays, the predicted child-to-parent transform, and
how uncertain the child's predicted centre is, in parent pixels squared. It can take several seconds, so run it off
the server's event loop.

Use `contrast="either"` unless you know how the two detectors compare. Detector names are not a reliable guide: in
one real session, an overview named DF-S had bright-field contrast. It takes twice as long.

`linking_image(target_id, acquisitions, solution)` needs a `Solution`, so it depends on area 2. Call it after matching
has been tried and before the stage moves. It only suggests; a person decides whether to expose the specimen.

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
