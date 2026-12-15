# Python package

## Which way imports go

```
core          imports nothing else from gloptem
microscope    imports core
server        imports core
cli           imports any of them, and connects them
```

- Keep it one-way. `core` never imports another area, and `microscope` and `server` never import each other.
  Anything that links areas belongs in `cli.py`, or is passed in, as `source` is to `create_app`.
- Areas exchange records from `core/models.py`, not private classes or loose dictionaries.
- `cli.py` imports `uvicorn`, the server and the microscope code inside functions. Keep it that way, so one
  command does not need what another uses.
- Command names and options are used in the README and by the team. Add new ones; do not rename old ones.

## Areas that are planned but not built

PLAN.md ("Proposed layout") gives each one a place. Use that folder instead of adding the code to an existing
area, and check remote branches first in case someone has started. Add a `CLAUDE.md` when you create one.

| Folder | Job | Must respect |
|---|---|---|
| `geometry/` | Forward model, calibration, solver | Reported stage positions are evidence, not the answer. Results are new `Solution` records |
| `matching/` | Find where two images overlap | Results are `Match` records. Return nothing when not confident: a wrong match is worse than none |
| `capture/` | Folder watcher, file readers, capture button | Only a person triggers an exposure. Take Velox stage positions from `original_metadata`; the mapped ones are rounded to 1 µm |
| `simulate/` | Simulated specimen with known positions | Tests geometry. Does not imitate AutoScript |
| `probe/` | Probe sharpness | Never delays or blocks placement |

- NumPy is only a `dev` dependency today. The first code in `src/` to import it must move it to
  `dependencies`, or a normal install will break.
- Slow work, such as matching and solving, must not run on the server's event loop. See
  [server/CLAUDE.md](server/CLAUDE.md) for how to hand results back.
