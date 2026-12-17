# Server

It saves records and passes them to browsers. Geometry, matching and microscope calls belong in their own areas.

## Keep

- **`Hub.publish` is the way in.** It saves first, then sends. Calling `Store.add` directly means browsers never
  see the record.
- **Use `Hub` and `Store` only from the event loop.** Run slow work in a thread or process, then hand each result
  back with `loop.call_soon_threadsafe(hub.publish, record)`.
- **No `await` between the two marked lines in `Hub.listen`.** One would let a record be missed or sent twice.
- **Each connection gets every saved record except superseded solutions, then live ones.** Those made a long session
  slow to open: each one holds every position. The browser clears its state when it reconnects
  and relies on this.
- **The server listens on `127.0.0.1`, and checks `Host` and `Origin`.** These stop other websites from reaching
  it, and later from triggering an exposure. Do not remove them or add permissive CORS to fix a connection.

## Previews

| Route | Gives |
|---|---|
| `GET /api/previews` | `{acquisition id: [detectors]}` for every acquisition that has a picture |
| `GET /api/levels` | `{"id/detector": range and detector settings}`, for a shared contrast scale without the pictures |
| `GET /api/acquisitions/{id}/preview` | Greyscale PNG from the first detector, or 404 |
| `...?detector=BF-S` | The same for another detector |
| `GET /api/acquisitions/{id}/image?detector=` | Full resolution from the raw file, up to 4096 pixels. 404 if that is not here |
| `GET /api/acquisitions/{id}/fft?detector=` | Fourier transform (`core/spectrum.py`), from the raw file or else the preview. `bounds` in `X-Levels` are in cycles per metre |

A preview covers exactly the area of its image, whatever its size in pixels. **Stretch it over the image's corners; do
not use its own size as a scale.** Parts that were never scanned are transparent. 4D-STEM scans and EDS or EELS maps have
none; show the image they were taken with.

The files are written by `core/previews.py`, from `cli.py`.

## Inside a spectrum image or 4D-STEM scan

`server/cube.py`, added by `create_app(cube=...)` (`open_cube` in `pipeline.py`) when there is a session folder. All read the raw file,
404 if it is not here, and save nothing. Numbers come as raw little-endian float32 with `X-Shape` (and `X-Count`, `X-Range`), not
JSON or a picture.

| Route | Gives |
|---|---|
| `GET /api/acquisitions/{id}/cube` | `{kind, rows, columns, signal, energy?, bright_field?}` |
| `.../cube/signal?left=&top=&right=&bottom=` | The average spectrum or pattern of a box, or of the whole scan without them. One pixel is `right=left+1` |
| `.../cube/virtual?low=&high=` | EELS: one value for each position, summed from `low` to `high` eV |
| `.../cube/virtual?column=&row=&inner=&outer=` | 4D-STEM: the same over a ring of the pattern. The undiffracted disc without them |

`/cube` also says `fits`: whether the scan is held in memory after the first look, so that the browser can wait less before asking
again. `signal` and `virtual` send `X-Seconds`, the time they took. Only one pass over a file runs at a time, identical requests
share one, and a queued one is skipped if everyone who asked for it has gone, as happens while a mask is dragged. Scans held in
memory are dropped, oldest first, above 4 GiB in all.

Look the acquisition up on the event loop, and open the file in a thread: the store may be used only on the loop.

## Decisions

`POST /api/decisions` saves an `ImageDecision` or `MatchDecision`, then has everything placed again. In a live session
`Hub.on_decision` hands it to the pipeline's thread, which does the solving. Otherwise the `resolve` function passed to
`create_app` runs in a thread. Only one of them may solve, or two solutions get the same version.

`POST /api/placements` saves where a person put an image, as a manual `Match` made by `match_by_hand` in
`geometry/solve.py` and a `MatchDecision` that accepts it. The image's earlier matches are rejected with it, so a
person's latest placement stands alone.

`POST /api/searches` registers one image only inside a box a person drew, or near where it is now when `box` is null,
with `match_in_box` in `pipeline.py` reading the raw files in a thread. A match found replaces the image's earlier ones in
the same way; none found is a 422 that says why.

`POST /api/grids` saves a `GridPlan` over one image, laid out by `plan_grid` from `geometry/grid.py`, passed in as
`grid`. It only plans: nothing is imaged. `box`, two corners on the map, divides only that part of the image. A live
session's pipeline then joins the cells it is given through their overlaps.

`GET /api/grids/progress` says, for each cell of the latest grid, whether it is waiting, taken, joined or too far off,
and the stage reading that would centre it, from `progress` in `geometry/grid.py`. `POST /api/grids/stitch` joins the
cells from their raw files with `stitch_grid` in `pipeline.py`, in a thread, writing a TIFF and a PNG into the session
folder. `GET /api/grids/stitched` sends that PNG; the answer to the POST says where its corners go on the map.

`GET /api/grids/run` says whether this session can take a grid with the microscope (`available`: it logs the
microscope) and how a run is going. `POST /api/grids/run` starts `run` passed to `create_app` (`grid_runner` in
`cli.py`) in its own thread; `POST /api/grids/run/stop` ends it after the step under way. Both check `Origin`. Only one
run at a time, and closing the session waits up to `RUN_ENDING` for it to put the stage back.

## Live position

`GET /api/live` runs the function passed to `create_app` as `live` (`where_now` in `geometry/model.py`) in a thread: the
latest stage reading put on the map through the latest matched image, with the scan field's corners, in metres. 204, with no body, until
there is a reading and a matched image. The map asks once a second, and draws it over everything.

## Focus

`GET /api/focus` runs the function passed to `create_app` in a thread, on `Hub.records()`. It saves nothing. The answer
is `View` in `focus/view.py`, in metres. `left`, `bottom` and `width` are in map coordinates if it has `to_map`.

## Choosing files

`POST /api/setup/choose` shows the computer's own window (`dialog.py`) and answers once the person has chosen. `dialog` in
`GET /api/setup/sessions` says which windows there are. Without any, the page lists folders from `/api/setup/folders`. Browser
tests run with `--no-windows`, so that none opens.

## Comments

`POST /api/notes` with `text`, `author` and an optional `acquisition_id` saves a `Note`. Nothing is placed again.

## Log

`GET /api/log?key=&after=` gives `{key, total, entries}` from `core/activity.py`. Send back `key` and `total` to get only what is
new. The records tell most of it. `hub.activity.add` keeps the rest in `activity.jsonl` in the session folder; call it on the
event loop, and never give it a microscope address, as the log goes with exports.

## Export

`POST /api/export/beside` saves the same file, without pictures, in the folder of the raw files. It checks `Origin` and never
replaces a file. `POST /api/setup/inspect?path=` says what a file or folder holds (`capture/past.py`, passed in as `past`), and
`registration` in `/api/setup/start` is the export a new session starts from.

`GET /api/export` builds one `.gloptem.zip` of the whole session with `core/bundle.py`, in a thread, and deletes its temporary
file after sending. `?previews=true` adds the pictures and `?solutions=latest` leaves out the older solutions. It saves nothing.

## Several sessions at once (`setup.py`)

The launcher keeps every open session, each with its own `create_app`. `/api/s/<key>/x` reaches `/api/x` of that session, for
HTTP and WebSocket alike. With exactly one session open, `/api/x` still reaches it. `GET /api/setup` lists the sessions with
their `key`, `kind` (`live` if it logs the microscope through AutoScript, `watching`, or `saved`) and settings. `POST
/api/setup/import` takes an exported bundle as the request body and opens it as a saved session. These all check `Origin`.

- Only one session may log the microscope, and opening a folder that is already open returns its tab.
- Keep the session folder private to its `Opened`: closing a tab closes its store and watcher, nothing else.

## Adding a route

- Put it under `/api/`; the development server forwards nothing else.
- Register it before the static files are mounted at `/`, because that mount catches everything after it.
- Check `Origin` for every new route that changes state, as in the setup POST handlers, and test it.
- Use models from `core`. Send images as previews or tiles, never as JSON.

`static/` is built from `ui/` and ignored by git. Never edit or commit it.
