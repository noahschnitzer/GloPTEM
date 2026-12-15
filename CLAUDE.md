# Working on GloPTEM

Several people and their agents work on this repo at once. The main risks are breaking something another area
relies on, and rebuilding something that already exists. These rules are here to prevent both.

[README.md](README.md) has setup and commands. [PLAN.md](PLAN.md) has the design and the reasons for it.
Each code area has its own `CLAUDE.md`; read it before changing that area, and also the one for any area your
change affects.

## Before writing code

1. **Look for it first.** Search `src/`, `ui/src/` and the remote branches (`git fetch`, then `git branch -r`).
   Extend what is there. Do not write a second version beside it, or a new file that replaces it.
2. **Find what depends on it.** Search for every use of a function, field or file before you change, rename,
   move or delete it. Update all of them in the same change, or leave it alone.
3. **Keep the change to what was asked.** Do not reformat, rename, restructure or "clean up" nearby code. If
   working code seems to need a rewrite, say why and ask first.
4. **If code looks odd, read its comments and tests before simplifying it.** Much of it is deliberate.

## What already exists

| Need | Use |
|---|---|
| A record, type, unit or coordinate convention | `src/gloptem/core/models.py` |
| Saving and loading a session | `Store` in `core/store.py` |
| Sending a record to the browser | `Hub.publish` in `server/app.py` |
| Reading the microscope | `connect` and `read_state` in `microscope/autoscript.py` |
| Finding one image inside another | `match` and `to_record` in `matching/match.py` |
| Test or demo data | `examples/session/records.jsonl` |
| TypeScript record types | `ui/src/records.ts` (generated) |
| Session state in the browser | `useSession` in `ui/src/session.ts` |
| Showing lengths, positions and times | `ui/src/format.ts` |

## Shared contracts

Other areas rely on these. Changing one needs the team's agreement, not just passing tests.

- The records and conventions in `core/models.py`
- The `/api/events` messages: one `StoredRecord` as JSON each, saved ones first, then live ones
- `Store` is append-only
- Only `microscope/autoscript.py` imports AutoScript, and nothing changes the microscope

## Package dependencies

- Do not add, remove, upgrade or swap a package unless the task needs it. Check first whether the standard
  library or an installed package already does the job, and say what you added and why.
- Python packages go in `pyproject.toml`: `dependencies` for anything imported by `src/`, `dev` for tests and
  tools. Keep Python 3.11 support.
- Interface packages go through `npm install <package>`, committing `package.json` and `package-lock.json`
  together. Use `npm ci` to install. Never delete or hand-edit the lock file.

## Before committing

```bash
.venv/bin/ruff format . && .venv/bin/ruff check . && .venv/bin/pyright && .venv/bin/pytest
(cd ui && npm run build)        # if ui/ or models.py changed
```

- If pyright says `UTC` is an unknown import, it found an older Python. Run it with `--pythonversion 3.11`.
- Fix the cause of a failure. Do not weaken or delete a test, or silence a check, to make it pass.
- Review `git diff`: every changed line should belong to the task.
- Pull before pushing. Never force-push `main`, and never discard changes that you did not make.
- Never commit microscope addresses, AutoScript packages or manuals, or full raw datasets.
- If a change makes a `CLAUDE.md`, the README or PLAN.md wrong, correct it in the same commit.
