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

## Not covered yet

- Contrast that reverses between images, such as bright field against dark field, or a large change of tilt
- Lattice-level alignment (`method="lattice"`), and listing the alternatives when several positions fit
- Images that tear or jump during the scan
- Real recordings, beyond one nested pair. All settings come from generated images

## Seen on real data

Two HAADF images from one real session matched correctly, but their reported pixel sizes disagreed by 9%. Pass a
realistic `scale_sigma` until pixel sizes are calibrated, and do not treat a scale mismatch as a bad match. A
lattice-only close-up from the same session was refused, as it should be: it needs an intermediate image with
landmarks.
