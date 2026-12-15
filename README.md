# GloPTEM

A live map of a STEM experiment. Every image, spectrum and diffraction pattern is placed where it belongs on
the specimen, and stays there when the specimen tilts, the stage slips or the holder moves.

**Status:** planning complete, no application code yet.

| Start here | |
|---|---|
| [PLAN.md](PLAN.md) | What we are building, the design, and the build order |
| [docs/autoscript.md](docs/autoscript.md) | Guide to controlling the microscope from Python. Read before writing any AutoScript code |
| [examples/autoscript_read_state.py](examples/autoscript_read_state.py) | Read-only example that logs the microscope state |

The backend and modelling are in Python (3.11 or newer). The interface is in TypeScript.

## Never commit

- Microscope addresses
- AutoScript packages or manuals
- Full raw datasets; share these by shared drive
