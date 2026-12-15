# Matching

Finds where a higher-magnification image sits inside a lower-magnification one. It does not decide where images
belong on the specimen; that is the solver's job.

| File | Job |
|---|---|
| `match.py` | `match` compares two images. `to_record` turns a good result into a `Match`, and a doubtful one into `None` |
| `evaluate.py` | Scores the matcher on pairs with known answers |

## Using it

`match(parent, child, predicted, covariance)` takes two 2D arrays, the predicted child-to-parent transform, and
how uncertain the child's predicted centre is, in parent pixels squared. It can take several seconds, so run it off
the server's event loop.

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

- Contrast that reverses between images. Bright field against dark field or HAADF is always refused
- A change of tilt between the images
- Lattice-level alignment (`method="lattice"`), and listing the alternatives when several positions fit
- Images that tear or jump during the scan
- A close-up with almost no contrast except the lattice, even when its position is right

## Seen on real data

- **Nested FIB lamella, at about 24.5 kx, 70 kx and 1.15 Mx.** The whole chain was found, and each link confirmed
  by locating separate parts of the image independently. The 70 kx image was rotated about 6 degrees.
- **Pass an honest `rotation_sigma` and `scale_sigma`.** That rotation is refused with the defaults. In another
  session, the pixel sizes reported for two images disagreed by 9%.
- **Use every detector.** Only some detector pairs were accepted for the same two images, and all of those agreed.
- **Searching a whole 2048-pixel image takes about 25 s.** A prediction within a few hundred pixels is much faster.

One lamella was used to choose `BACKGROUND_PX` and `EVEN_OUT`, so results on it are not an independent test.
