# UI milestones

Draft, 2026-12-15, branch `user-interface`. Derived from the User interface and Build order sections of
[PLAN.md](../../PLAN.md); that plan wins where they disagree.

## Where the UI is now (phase 0)

Works: records stream over the WebSocket; footprints are drawn as outlines from the latest `Solution`; a
stage-only / solved toggle; 2σ uncertainty ellipses; fixed-size markers; acquisition list, details panel,
events and notes list; scale bar; overview and zoom-to-selected buttons.

Missing against the plan: image pixels on the map, line style by support, flags, a real timeline, any input
from the user (notes, events, drag, point-pick, accept/reject), live position, capture. Coordinates are drawn
in absolute micrometres, which loses precision at lattice scale (plan: "draw each image relative to a local
origin").

## The one rule that makes this testable offline

**The browser does no geometry.** It draws `Solution` records and sends back records describing what the user
did. So every UI feature can be built and tested against hand-made or generated records, before the
simulator, ingest or solver exist. The UI never needs the microscope; it needs *sessions*.

## Milestones

Ordered by the plan's priorities: placement first, then correlation, then experiment state. Each ends in
something visible. Estimates are for one person and assume the backend part is small.

| # | Milestone | Done when | Needs from backend | Estimate |
|---|---|---|---|---|
| U1 | **Images on the map** | Previews draw inside their footprints, rotated and tilt-stretched by the affine, sharp from overview down to the atomic image | Preview routes, `GET /api/previews` and `GET /api/acquisitions/{id}/preview?detector=` | 2–3 days |
| U2 | **Placement you can trust at a glance** | Line style shows reference / predicted / matched / manual; alternatives and conflicts drawn; flags for suspected slip, conflicting matches, uncertainty larger than the field of view; stage↔solved toggle animates | None | 2 days |
| U3 | **Correlation and navigation** | Click a point: list everything acquired there. Coverage view. Matches drawn as links. Details panel shows preview, reported vs solved position, supporting matches | None | 2–3 days |
| U4 | **Timeline** | `d(t)`, tilt, defocus and events on a shared time axis; scrubbing it shows the map as it was at that time (solution version) | None | 3 days |
| U5 | **Operator input** | Note box and event buttons (cooling, refill, bias) save records that reappear after reload | `POST /api/records` for `note` and `event` only | 1–2 days |
| U6 | **Manual correction** | Drag an image or pick point pairs → `Match` with `method: "manual"`; accept/reject → `MatchDecision`. Dragged image moves at once; solved result follows | Same POST, plus a stand-in solver until phase 3 | 3–4 days |
| U7 | **Live view** | Live beam marker and field of view from state samples, with uncertainty; capture button showing exposure time first | State samples streaming; capture endpoint (disabled offline) | 2–3 days |

U1 to U4 can start now. U5 and U6 add the first writes from the browser: agree the endpoint with the team
first, because the server currently only reads. U7 waits for phase 5 for real data, but can be built against
replay.

## How we test without the microscope

### Four sources of sessions

| Source | Gives | Available | Use for |
|---|---|---|---|
| **Fixture sessions** (hand-written `.jsonl`) | Exactly the case you want | Now | Every edge case: null fields, no overview yet, diffraction with no pixel size, conflicting matches, huge uncertainty, many acquisitions, tilted affines |
| **Your example datasets** | Real images, real metadata, real sizes | Now, once converted | U1 previews, realistic layouts, performance with real image counts |
| **Simulator** (phase 1) | Known true positions | After phase 1 | Checking the map draws *where the truth is*; a dev-only "truth" overlay |
| **Recordings + `gloptem replay`** (phase 2) | Real sessions in real time | After the first microscope session | U4 timeline and U7 live view at realistic pace |

`gloptem demo <file.jsonl> --delay 0` already plays any fixture into the map, so fixtures need no new code.

**Converting the example datasets before ingest exists:** a small script that reads each file with
RosettaSciIO, writes a PNG preview and an `Acquisition` record, and a `Solution` that places each image at its
stage position (support `predicted`). This is stage-only placement, which is honest: it is what the plan says
real sessions get before matching. Keep the script in `examples/`, not in the package, until phase 2 replaces
it.

### Three levels of automated tests

1. **Unit (Vitest, add now):** pure functions: `ellipse`, `largestSigma`, `formatLength`, the session reducer
   in `session.ts` (e.g. an older solution version arriving late is ignored), affine → outline corners.
2. **Server (pytest, exists):** every new endpoint; POST accepts only `note`, `event`, `match` (manual) and
   `match_decision`, and rejects everything else.
3. **Browser (Playwright, add at U2):** start `gloptem demo <fixture> --delay 0`, open the page, assert what is
   on screen: footprint count, list contents, flags shown, toggle changes positions. A few screenshot
   comparisons for the map once its look settles.

### Manual check per milestone

Each milestone gets one fixture that shows it off, added to `examples/`. Reviewing a UI change means running
that fixture and looking.

## Datasets: what helps most

In order of value to the UI:

1. **A nested set:** overview, intermediate and high-magnification images of one area (`.emd` ideally). Drives
   U1 and U3.
2. **A tilt series** of one area, a few degrees. Shows tilt-stretched footprints in U1 and U2.
3. **Anything with a slip or drift** visible between images. Makes stage-only vs solved meaningful, once
   matched by hand.
4. **A long session** (many images). Performance and list usability.
5. **An EDS or 4D-STEM dataset with its survey image.** Checks the non-image modalities.

Not needed: full-size raw data in the repo. Previews and small extracts only; raw data stays on the shared
drive.

## Open questions

1. What formats are the example datasets: `.emd`, `.dm4`, TIFF?
2. Should the browser-to-server write endpoint be one generic `POST /api/records`, or one per kind? Needs the
   team, since it changes the server's security surface.
3. Who builds the preview endpoint: the UI side or the backend side?
