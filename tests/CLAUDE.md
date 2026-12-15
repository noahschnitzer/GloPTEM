# Tests

- **A failing test usually means the code is wrong.** Change the test only when the intended behaviour has changed,
  and say so.
- Add to the existing file for that area. Reuse its fixtures and helpers: `records`, `running`, `note`.
- `examples/session/records.jsonl` is shared by these tests and `gloptem demo`. Its positions, transforms and
  matches agree with each other, and `test_records.py` checks this. If you change one, recalculate the others; do
  not loosen the tolerances.
- `test_server.py` runs a real server because disconnects are part of what it tests. Do not replace it with
  FastAPI's `TestClient`.
- Microscope tests use a fake with the same attribute paths, including one that raises an error. No test may need
  AutoScript, a microscope or the internet.
- Test geometry against known answers, not against the output of the code being tested.
- Commit only very small extracts of real data.
