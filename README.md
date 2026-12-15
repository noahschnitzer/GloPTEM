# GloPTEM

A live map of a STEM experiment. Every image, spectrum and diffraction pattern is placed where it belongs on
the specimen, and stays there when the specimen tilts, the stage slips or the holder moves.

**Status:** real files can be imported, matched and placed, and a session can be followed live. The live part has been
tested only with a stand-in, not on the microscope.

| Start here | |
|---|---|
| [PLAN.md](PLAN.md) | What we are building, the design, and the build order |
| [docs/session_checklist.md](docs/session_checklist.md) | What to do at the microscope, step by step |
| [docs/autoscript.md](docs/autoscript.md) | Guide to controlling the microscope from Python. Read before writing any AutoScript code |
| [examples/autoscript_read_state.py](examples/autoscript_read_state.py) | Read-only example that logs the microscope state |
| [src/gloptem/core/models.py](src/gloptem/core/models.py) | The shared records that every part depends on |

## Run it

Needs Python 3.11 or newer, and Node 22 to build the interface.

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
(cd ui && npm ci && npm run build)
.venv/bin/gloptem demo          # plays example records into the map at http://127.0.0.1:8000
```

| Command | |
|---|---|
| `gloptem demo` | Play the example records into the map |
| `gloptem open <session>` | View a saved session |
| `gloptem live <session> --host <scope-ip> --watch <folder>` | Follow a session as it happens. Read-only, but have the operator present |
| `gloptem import <session> <files or folders>` | Make a session from `.emd`, `.dm4`, `.dm3`, `.mrc` and other files |
| `gloptem simulate <session>` | Save a made-up session with a tilt and a slip, matched and solved. Takes about 30 seconds |
| `gloptem check --host <scope-ip>` | Read the microscope state once. Read-only, but have the operator present |

## Develop

```bash
.venv/bin/ruff format . && .venv/bin/ruff check . && .venv/bin/pyright && .venv/bin/pytest
(cd ui && npm run dev)          # live-reloading interface; needs `gloptem demo` running
(cd ui && npm run types)        # after any change to models.py; commit the result
```

Tell the team before changing `models.py`, and update the example in `examples/session/` with it.

## Never commit

- Microscope addresses
- AutoScript packages or manuals
- Full raw datasets; share these by shared drive
