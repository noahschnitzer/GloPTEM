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
.venv/bin/gloptem
```

Open [GloPTEM setup](http://127.0.0.1:8000). Over VS Code Remote SSH, forward port
8000 in the **Ports** panel and open the forwarded address. **Browse** shows folders
on the computer running GloPTEM.

1. Keep the suggested session name or enter your own. Operator and specimen are optional.
2. Choose **Browse** beside **Watch folders**. Use **Add folder** for a second source such as GMS.
   Each folder includes its subfolders. For an existing dataset, tick **Include files saved before this session**.
3. Leave **Microscope logging** off for files alone. Only enable it with the responsible operator present.
   **Advanced settings** contains image matching and clock corrections.
4. Select **Start session**. In the map, use **Session settings → Stop & edit setup** to change folders.
   Closing a browser tab leaves monitoring running. Ctrl+C stops the server.

Use **Resume** to continue a session, **View** to open its map without monitoring, or **Reuse last setup**
to start another session with the same folders. Each session saves its settings in
`./sessions/<name>/gloptem.local.json`. Keep that file private as it can contain a microscope address.
To choose another location or port, run `gloptem setup --sessions ./sessions --port 18443`.

| Command | |
|---|---|
| `gloptem` or `gloptem setup` | Choose folders and start, resume or view a session in the browser |
| `gloptem demo` | Play the example records into the map |
| `gloptem open <session>` | View a saved session |
| `gloptem live <session> --host <scope-ip> --watch <folder>` | Follow a session as it happens. Read-only, but have the operator present |
| `gloptem import <session> <files or folders>` | Make a session from `.emd`, `.dm4`, `.dm3`, `.mrc` and other files |
| `gloptem simulate <session>` | Save a made-up session with a tilt and a slip, matched and solved. Takes about 30 seconds |
| `gloptem focus <session>` | List where the focus was set. `--at X Y` predicts the defocus at a stage position in um; `--check` tests the predictions |
| `gloptem check --host <scope-ip>` | Read the microscope state once. Read-only, but have the operator present |

## Preview changes with fake data

```bash
.venv/bin/gloptem --dev
```

Open [the simulated map](http://127.0.0.1:5173) or forward **5173** in VS Code over SSH.
The map starts with ten simulated acquisitions, including a tilt and a slip. It uses a temporary
session and never starts a watcher or microscope connection. Select an acquisition and switch
between **Solved** and **Stage only** to compare positions.

With Node 22 and the dependencies installed in `ui/`, Vite reloads frontend edits on save.
Otherwise the command serves the last built interface if available. Restart after Python edits.
Ctrl+C stops both servers. Use `gloptem --dev --port 18446` to choose a different port.
For a slower replay of example records, use `gloptem demo`.

## Develop

```bash
.venv/bin/ruff format . && .venv/bin/ruff check . && .venv/bin/pyright && .venv/bin/pytest
(cd ui && npm run dev)          # live-reloading interface; needs `gloptem demo` running
(cd ui && npm run types)        # after any change to models.py; commit the result
(cd ui && npm run test:browser) # map tests in Chrome, on examples/u2/records.jsonl
```

Tell the team before changing `models.py`, and update the example in `examples/session/` with it.

## Never commit

- Microscope addresses
- AutoScript packages or manuals
- Full raw datasets; share these by shared drive
