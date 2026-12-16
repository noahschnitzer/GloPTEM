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
| `GET /api/acquisitions/{id}/preview` | Greyscale PNG from the first detector, or 404 |
| `...?detector=BF-S` | The same for another detector |

A preview covers exactly the area of its image, whatever its size in pixels. **Stretch it over the image's corners; do
not use its own size as a scale.** Parts that were never scanned are transparent. 4D-STEM scans and EDS or EELS maps have
none; show the image they were taken with.

The files are written by `core/previews.py`, from `cli.py`.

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

## Focus

`GET /api/focus` runs the function passed to `create_app` in a thread, on `Hub.records()`. It saves nothing. The answer
is `View` in `focus/view.py`, in metres. `left`, `bottom` and `width` are in map coordinates if it has `to_map`.

## Adding a route

- Put it under `/api/`; the development server forwards nothing else.
- Register it before the static files are mounted at `/`, because that mount catches everything after it.
- Check `Origin` for every new route that changes state, as in the setup POST handlers, and test it.
- Use models from `core`. Send images as previews or tiles, never as JSON.

`static/` is built from `ui/` and ignored by git. Never edit or commit it.
