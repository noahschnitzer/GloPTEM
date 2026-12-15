# Core: shared records and storage

Everything else depends on this folder, including the TypeScript interface and every saved session. Make the
smallest change that works, and tell the team before changing `models.py`.

## Changing a record

Saved sessions are read back through these models, and unknown fields are rejected. So:

- **Safe:** adding an optional field with a default.
- **Makes old sessions unreadable:** removing or renaming a field, adding a required one, narrowing a type, or
  removing an allowed value. Ask first, and agree what happens to existing sessions.
- **Never change what a field means** (its unit, sign, origin or axis order) while keeping its name. No type
  check will catch it.

Make all of these in the same commit:

1. `models.py`. A new record type must also be added to `AnyRecord`.
2. `ui/src/records.ts`, by running `npm run types` in `ui/`. Never edit it by hand.
3. `examples/session/records.jsonl`, so the demo and tests cover the change.
4. Any code using the field: search both `src/` and `ui/src/`. A new `Modality` also needs an entry in
   `ui/src/colours.ts`, and a new `support` value one in `ui/src/App.tsx`.

## Keep

- The conventions at the top of `models.py` are the only definition. Refer to them; do not restate or vary them
  elsewhere.
- `None` means "could not be read". Never replace it with zero or a guess.
- Records are frozen. A correction is a new record: `MatchDecision` for a match, a higher `version` for a
  `Solution`.
- The settings on `Model` (`extra="forbid"`, `frozen`, `allow_inf_nan=False`) and the validators catch real
  mistakes. Do not loosen them to get data through.
- `Store` has no update or delete, on purpose. Do not add one, and do not write to `session.sqlite` elsewhere.
- `Store` works only from the thread that created it.
- `schema.py` exists to make the generated TypeScript readable. After changing it, run `npm run types` and
  check the diff of `records.ts`.
