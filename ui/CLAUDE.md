# Interface

React, TypeScript and deck.gl. It shows what the backend worked out.

| File | Job |
|---|---|
| `src/records.ts` | **Generated** from `core/models.py` |
| `src/api.ts` | Where the open session's API is: `/api`, or `/api/s/<key>` in a tab. Build every session URL from `useApi()` |
| `src/Setup.tsx` | The launcher: a start page with two choices, Open and Live acquisition, and tabs for the open sessions. Keep it to two |
| `src/session.ts` | Connection and session state |
| `src/Map.tsx` | The map. Handles the wheel itself: two fingers on a trackpad pan, a pinch or a mouse wheel zooms about the pointer. + and − zoom about the middle, and the magnifier (Z) zooms to a box dragged on the map. Images pop in as they appear |
| `src/Replay.tsx` | The timeline along the bottom of the map: two handles choose which images are shown, in the order they were taken, and play moves the right one along. Images outside are left off the map, not counted as hidden |
| `src/App.tsx` | Page layout, list and details |
| `src/format.ts` | Turning SI values into text |
| `src/colours.ts` | Colour and name of each modality |
| `src/symbols.tsx` | Shape of each modality, for the map, the list and the key |
| `src/previews.ts` | Fetching previews from the server, and naming their detectors |
| `src/flags.ts` | Placement warnings, read from the records |
| `src/layers.ts` | Nesting images in the list by which image holds all of another |
| `src/packing.ts` | Which nearby images of a similar size pack into one circle |
| `src/Packs.tsx` | The circles, and the ring of thumbnails a circle opens into |
| `src/Thumbnail.tsx` | A preview turned the way the map draws it |
| `src/Curate.tsx` | Removing, restoring and grouping images, and checking placements |
| `src/autoContrast.ts` | The intensity range of what can be seen in the image that fills most of the view |
| `src/stacks.ts` | Which unmatched images lie in which wider one |
| `src/Fan.tsx` | Their decks on the map, and the fan a deck opens into |
| `src/Focus.tsx` | The Focus panel, over the map's images. Asks and answers in stage coordinates, using `to_map` from the server |
| `src/Viewer.tsx` | One image over the map, with its FFT, metadata and comments as cards |
| `src/Cube.tsx` | The virtual image and the spectrum or diffraction pattern, for EELS and 4D-STEM. `CubeView` holds their shared state and hands the two bodies to `Viewer.tsx`, which lays them out as cards (no FFT card for these). Draws in SVG so that the picture and what is marked on it share one scale |
| `src/Log.tsx` | The Log tab: what is running, and the history from `/api/log`, asked for only while it is shown |
| `src/Export.tsx` | The Export menu in the header. A download link to `/api/export`; the server builds the file |
| `src/Corrections.tsx` | How far matching moved each image from the stage reading, over time |
| `src/icons.tsx` | Every icon, and `Keys` for drawing a shortcut. Icon buttons keep an `aria-label`, which the tests use |
| `src/Tooltips.tsx` | The one hover card, for anything with `data-tip` (and `data-tip-body`, `data-key`). Adopts `title` |
| `src/Menu.tsx` | The right-click menu, for list rows and the map |
| `src/Palette.tsx` | The command palette (Ctrl or Cmd K) and the shortcuts list (`?`). Shortcuts themselves are in `App.tsx` |
| `src/Toasts.tsx` | Short confirmations, such as a copy. Not for anything that must be kept |
| `src/chrome.css` | Styles for the header, tabs, hover cards, menus, palette and toasts |
| `e2e/` | Browser tests, on `examples/u2/records.jsonl` and `examples/focus/records.jsonl`. `curate.spec.ts` and `grid.spec.ts` change their sessions, so they have their own servers |

## Keep

- **Never edit `records.ts` by hand.** Change `models.py`, following
  [core/CLAUDE.md](../src/gloptem/core/CLAUDE.md), then run `npm run types`. This needs the project's `.venv`.
- **A click that selects an image goes through `tap` in `App.tsx`**, so that a second click opens it. Selecting moves the list, so
  the browser's own double click would land on something else, such as Remove.
- **No geometry in the browser.** Draw the transforms in the solution and send back what the user did. If a
  position looks wrong, fix it in the backend, not with an offset or a sign change here.
- **Values stay in SI until they are shown.** Use `format.ts` for text. `Map.tsx` alone draws in micrometres.
- **Map y points up**, so `flipY: false` is correct.
- **`session.ts` owns the only WebSocket for a session.** Each tab has its own, and only the shown tab is mounted. Handle a new record type in its `add` function; do not open another
  connection. Unknown types are ignored on purpose.
- **An unmatched image inside a wider one is drawn only in its stack**, so that the map does not show a position nobody
  knows. The stage-only and coverage views still draw every image.
- **Records are applied in bursts**, every 50 ms, so that a busy session does not draw once for each.
- **Only pictures that can be seen are fetched.** A shared contrast scale takes every picture's range from `/api/levels`.
- **State is cleared on reconnection**, because the server sends everything again. Removing this duplicates
  every record.
- **After the first view of the overview, the view belongs to the user.** New records must not move it.
- `COLOURS`, `MODALITY_NAMES` and `SUPPORT` list every value so that the compiler reports a missing one. Keep
  those types.
- It must work offline: no fonts, scripts or map tiles from the internet.

## Check a change

`npm run build` checks types as well. `npm run test:browser` runs the browser tests in the installed Chrome. Then
look at it: run `gloptem --dev` for a populated simulated map with hot reload on port 5173, or `gloptem demo` in one
terminal and `npm run dev` in another. `examples/u2/records.jsonl` has one image for each placement case.
