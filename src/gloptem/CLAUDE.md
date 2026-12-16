# Python package

## Which way imports go

```
core          imports nothing else from gloptem
microscope    imports core
server        imports core
matching      imports core
geometry      imports core
simulate      imports core
focus         imports core
capture       imports core
pipeline      imports any but server and microscope, and connects reading, matching and solving
cli           imports any of them, and connects them
```

- Keep it one-way. `core` never imports another area, and and the other areas never import each other.
  Anything that links areas belongs in `pipeline.py` or `cli.py`, or is passed in, as `source` is to `create_app`.
- Areas exchange records from `core/models.py`, not private classes or loose dictionaries.
- `cli.py` imports `uvicorn`, the server and the microscope code inside functions. Keep it that way, so one
  command does not need what another uses.
- Command names and options are used in the README and by the team. Add new ones; do not rename old ones.

## Areas that are planned but not built

PLAN.md ("Proposed layout") gives each one a place. Use that folder instead of adding the code to an existing
area, and check remote branches first in case someone has started. Add a `CLAUDE.md` when you create one.

| Folder | Job | Must respect |
|---|---|---|
| `capture/trigger.py` | Capture button | Only a person triggers an exposure |
| `probe/` | Probe sharpness | Never delays or blocks placement |

- Slow work, such as matching and solving, must not run on the server's event loop. See
  [server/CLAUDE.md](server/CLAUDE.md) for how to hand results back.
