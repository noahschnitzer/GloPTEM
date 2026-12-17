"""The `gloptem` command."""

import argparse
import asyncio
import sys
import tempfile
from pathlib import Path

from gloptem.core.models import GloptemRecord
from gloptem.core.store import Store


def serve(store: Store, port: int, source=None, session: Path | None = None, watched=(), run=None) -> None:
    import uvicorn

    from gloptem.geometry.grid import plan_grid, progress
    from gloptem.geometry.model import where_now
    from gloptem.geometry.solve import match_by_hand
    from gloptem.pipeline import focus_view, match_in_box, open_cube, raw_image, resolve, stitch_grid
    from gloptem.server.app import STATIC, create_app

    if not STATIC.is_dir():
        print("The interface is not built. Run `npm install && npm run build` in ui/.", file=sys.stderr)
    print(f"GloPTEM: http://127.0.0.1:{port}")
    uvicorn.run(
        create_app(
            store,
            source,
            session,
            focus_view,
            resolve,
            match_by_hand,
            watched,
            match_in_box,
            raw_image,
            plan_grid,
            progress,
            stitch_grid,
            run,
            where_now,
            open_cube,
        ),
        host="127.0.0.1",
        port=port,
        log_level="warning",
    )


def grid_runner(host: str, port: int):
    """A grid run on the microscope at host, for the Grid panel's Start button. It connects only for the run.

    Only a person starts it. It moves the stage in x and y and takes STEM images; nothing else.
    """

    def run(records, folder, note, stop, state) -> str:
        from gloptem.microscope.autoscript import connect, move_stage, read_state, take_stem_image
        from gloptem.pipeline import DETECTOR, Scope, run_grid

        with connect(host, port) as microscope:
            scope = Scope(
                read=lambda: read_state(microscope),
                move=lambda x, y: move_stage(microscope, x, y),
                take=lambda pixels, dwell, name: take_stem_image(microscope, DETECTOR, pixels, dwell, name),
            )
            return run_grid(records, scope, folder, note, stop, state)

    return run


def demo(args: argparse.Namespace) -> None:
    """Feed example records to the browser one at a time, as if they were arriving live."""
    lines = args.records.read_text(encoding="utf-8").splitlines()
    records = [GloptemRecord.model_validate_json(line).root for line in lines if line.strip()]

    async def source(hub):
        for record in records:
            hub.publish(record)
            await asyncio.sleep(args.delay)

    with tempfile.TemporaryDirectory() as folder:
        store = Store(Path(folder), create=True)
        try:
            serve(store, args.port, source, session=args.records.parent)  # previews/ beside the records
        finally:
            store.close()


def open_session(args: argparse.Namespace) -> None:
    session = args.session
    if session.is_file():  # a bundle saved with Export: make a session folder from it, once
        from gloptem.core import bundle

        folder = args.sessions / session.name.removesuffix(".zip").removesuffix(".gloptem")
        try:
            bundle.unpack(session, folder)
        except bundle.BundleError as e:
            sys.exit(str(e))
        except FileExistsError:
            sys.exit(f"{folder} already holds a session. Open it with: gloptem open {folder}")
        print(f"Unpacked to {folder}. Next time: gloptem open {folder}")
        session = folder
    store = Store(session)
    try:
        serve(store, args.port, session=session)
    finally:
        store.close()


def simulate(args: argparse.Namespace) -> None:
    """Save a made-up session with a tilt and a slip, matched and solved one image at a time."""
    import numpy as np

    from gloptem.core import previews
    from gloptem.core.models import Acquisition
    from gloptem.geometry.solve import predicted_match, solve
    from gloptem.matching.match import match, to_record
    from gloptem.simulate import lamella

    if (args.session / "session.sqlite").exists():
        sys.exit(f"{args.session} already holds a session")
    rng = np.random.default_rng(args.seed)
    made = lamella.simulate(lamella.TILT_AND_SLIP, rng, lamella.Truth(pixel_error=0.01, rotation_error=0.3))
    records, images, version = [], {}, 0
    store = Store(args.session, create=True)

    def save(record) -> None:
        records.append(record)
        store.add(record)

    try:
        for record in made.records:
            save(record)
            if not isinstance(record, Acquisition) or record.shape is None:
                continue
            image = lamella.render(made.transforms[record.id], record.shape[0], args.seed, rng)
            previews.save(args.session, record.id, {"Simulated": image})
            solution = solve(records, reference_id=next(iter(images), record.id), version=version + 1)
            assert solution is not None
            for parent in reversed(images):  # the latest first; the matcher declines what it cannot compare
                expected = predicted_match(solution, parent, record.id)
                if expected is None or abs(np.linalg.det(expected[0][:, :2])) > 0.5:
                    continue  # not a closer view than that one
                found = to_record(
                    match(images[parent], image, *expected, np.radians(1), 0.03), parent, record.id
                )
                if found is not None:
                    save(found)
                    solution = solve(records, reference_id=next(iter(images)), version=version + 1)
                    assert solution is not None
                    break
            images[record.id] = image
            version = solution.version
            save(solution)
            placed = next(p for p in solution.placements if p.acquisition_id == record.id)
            truth = made.centres[record.id]
            solved, stage = (
                1e9 * np.hypot(*(np.array(p) - truth))
                for p in (placed.position, placed.stage_position or truth)
            )
            print(f"{record.id:17}{placed.support:10} off by {solved:7.1f} nm; stage alone {stage:7.1f} nm")
    finally:
        store.close()
    print(f"View it with: gloptem open {args.session}")


def import_files(args: argparse.Namespace) -> None:
    """Make a session from microscope files: read them, match the images, and place everything."""
    from gloptem.capture.past import inspect
    from gloptem.capture.readers import ReadError, find_files, read
    from gloptem.core import bundle
    from gloptem.core.activity import ActivityLog, comparison
    from gloptem.core.models import AnyRecord, Correlation, Match, Session
    from gloptem.pipeline import Pipeline

    if (args.session / "session.sqlite").exists():
        sys.exit(f"{args.session} already holds a session")
    recordings = []
    for path in find_files(args.files):
        try:
            recordings += read(path)
        except ReadError as e:
            print(f"Skipped {e}", file=sys.stderr)
    if not recordings:
        sys.exit("Nothing to import")
    matches = 0
    saved: list[AnyRecord] = []
    exports = [e for p in args.files if p.exists() and not args.register_again for e in inspect(p).exports]
    export = max(
        (e for e in exports if not e.problem), key=lambda e: (e.covered, e.exported_at), default=None
    )
    if export and export.covered:
        print(f"Starting from the saved registration {export.path}", file=sys.stderr)
        saved = bundle.unpack(Path(export.path), args.session)
    store = Store(args.session, create=True)

    def publish(record: AnyRecord) -> None:
        nonlocal matches
        matches += isinstance(record, Match)
        store.add(record)

    try:
        if not saved:
            publish(Session(name=args.session.name, operator=args.operator, specimen=args.specimen))

        activity = ActivityLog(args.session)
        ids = {r.acquisition.name: r.acquisition.id for r in recordings}

        def correlation(update: Correlation) -> None:
            if update.outcome:
                activity.add(**comparison(update, [ids[n] for n in update.pair.split(" ↔ ") if n in ids]))

        def progress(phase: str, detail: str) -> None:
            print(f"{phase} {detail}".rstrip(), file=sys.stderr, flush=True)

        pipeline = Pipeline(
            args.session,
            publish,
            compare_images=args.match,
            progress=progress,
            correlation=correlation,
            remove_incomplete=args.remove_incomplete,
        )
        if saved:
            pipeline.restore(saved, recordings)
            for r in pipeline.without_previews():
                progress("Remaking pictures", r.acquisition.name)
                pipeline.save_previews(r)
        added = pipeline.add(recordings)
        for r in added:
            for warning in r.warnings:
                activity.add("problem", f"{r.acquisition.name}: {warning}", about=(r.acquisition.id,))
    finally:
        store.close()
    for line in report(pipeline, added):
        print(line)
    already = f"{len(pipeline.recordings) - len(added)} already registered, " if saved else ""
    print(f"{already}{len(added)} acquisitions, {matches} matches. View it with: gloptem open {args.session}")


def report(pipeline, added) -> list[str]:
    placed = {p.acquisition_id: p for p in pipeline.solution.placements} if pipeline.solution else {}
    lines = []
    for r in added:
        a, p = r.acquisition, placed.get(r.acquisition.id)
        spread = 1e9 * max(p.absolute[0][0], p.absolute[1][1]) ** 0.5 if p else 0
        where = f"{p.support} +-{spread:.3g} nm" if p else "not placed"
        lines.append(f"{a.time_start:%Y-%m-%d %H:%M}  {a.modality:11} {a.name:40.40} {where}")
        lines += [f"{'':20}- {warning}" for warning in r.warnings]
    return lines


QUEUE_SHOWN = 50  # sent to the browser several times a second
WORKING = ("Reading", "Preparing previews", "Solving positions", "Matching images")


def prepare_live(args: argparse.Namespace):
    """Follow a session as it happens: log the microscope, and place each file as it is saved."""
    import queue
    import threading
    from datetime import UTC, datetime
    from functools import partial

    from gloptem.capture.past import raw_files
    from gloptem.capture.readers import ReadError, read
    from gloptem.capture.watcher import Watcher
    from gloptem.core.activity import comparison
    from gloptem.core.models import Acquisition, ClockOffset, Correlation, Event, Session
    from gloptem.microscope.autoscript import connect
    from gloptem.microscope.monitor import StateLog
    from gloptem.pipeline import Pipeline
    from gloptem.server.app import Queued, Registration

    if not args.host and not args.watch:
        raise ValueError("Give --host to log the microscope, --watch to follow a folder, or both")
    resuming = (args.session / "session.sqlite").exists()
    store = Store(args.session, create=True)
    try:
        saved = [s.record for s in store.all()]
        if not resuming:
            store.add(Session(name=args.session.name, operator=args.operator, specimen=args.specimen))
        offsets = {
            name: value for name, value in (("Velox", args.velox_clock), ("GMS", args.gms_clock)) if value
        }
        for computer, offset in offsets.items():
            store.add(ClockOffset(computer=computer, offset_s=offset))
    except Exception:
        store.close()
        raise
    began = next((r.recorded_at for r in saved if isinstance(r, Session)), datetime.now(UTC))

    if getattr(args, "include_existing", False):
        began = datetime(1970, 1, 1, tzinfo=UTC)

    async def source(hub) -> None:
        loop, stop = asyncio.get_running_loop(), threading.Event()

        def publish(record) -> None:
            if not stop.is_set():
                loop.call_soon_threadsafe(hub.publish, record)

        def note(**entry) -> None:
            if not stop.is_set():
                loop.call_soon_threadsafe(partial(hub.activity.add, **entry))

        def problem(text: str) -> None:
            print(text, file=sys.stderr)
            publish(Event(time=datetime.now(UTC), kind="error", source="detected", detail=text))

        inbox: queue.SimpleQueue = queue.SimpleQueue()

        def decisions() -> list:
            return [inbox.get_nowait() for _ in range(inbox.qsize())]

        log = StateLog(lambda: connect(args.host, args.microscope_port), publish, args.interval)
        log.samples += [r for r in saved if r.type == "state"]

        compare = getattr(args, "match", True)
        for folder in args.watch:
            note(kind="program", text=f"Following {folder}")
        if args.watch:
            note(kind="program", text=f"Image matching {'on' if compare else 'off'}")
        if args.host:
            note(kind="program", text="Microscope logging on", detail="read-only")
        if args.watch:
            hub.update_registration(Registration(compare))
            hub.on_decision = inbox.put

        def follow() -> None:
            done = pending = failed = 0
            current = ""
            images: list[str] = []  # being matched, then waiting to be
            files: list[str] = []  # waiting to be read
            recent: tuple[Correlation, ...] = ()
            compared = accepted = 0

            def progress(phase: str, detail: str = "", active: Correlation | None = None) -> None:
                if not stop.is_set():
                    now = images[:1] or [current] * bool(current and phase in WORKING)
                    queue = [Queued(n, "now") for n in now]
                    queue += [Queued(n, "image") for n in images[1 : QUEUE_SHOWN + 1]]
                    queue += [Queued(n, "file") for n in files[:QUEUE_SHOWN]]
                    snapshot = Registration(
                        queue=tuple(queue[:QUEUE_SHOWN]),
                        queued=len(now) + len(images[1:]) + len(files),
                        phase=phase,
                        detail=detail or current,
                        compare=compare,
                        done=done,
                        total=done + pending,
                        failed=failed,
                        correlation=active,
                        recent=recent,
                        compared=compared,
                        accepted=accepted,
                    )
                    loop.call_soon_threadsafe(hub.update_registration, snapshot)

            def correlation(update: Correlation) -> None:
                nonlocal recent, compared, accepted
                if stop.is_set():
                    raise InterruptedError("Session stopped")
                if update.outcome:
                    compared += int(update.phase != "Not compared")
                    accepted += int(update.outcome == "Accepted")
                    recent = (update, *recent[:9])
                    ids = {r.acquisition.name: r.acquisition.id for r in pipeline.recordings.values()}
                    note(**comparison(update, [ids[n] for n in update.pair.split(" ↔ ") if n in ids]))
                progress("Matching images", update.pair, None if update.outcome else update)

            def matching(names: list[str]) -> None:
                nonlocal images
                images = names

            def watching(phase: str, remaining: int, name: str) -> None:
                nonlocal current, pending, failed, done, images, files
                images, files = [], watcher.waiting
                if phase == "Skipped":
                    failed += 1
                    done += 1
                elif remaining and not pending:
                    done = failed = 0  # a new batch after the queue emptied
                current, pending = name, remaining
                progress(phase)

            pipeline = Pipeline(
                args.session,
                publish,
                lambda: list(log.samples),
                offsets,
                compare_images=compare,
                progress=progress,
                correlation=correlation,
                remove_incomplete=getattr(args, "remove_incomplete", False),
                decisions=decisions,
                queue=matching,
            )
            again, known = [], []
            ids = {r.id for r in saved if isinstance(r, Acquisition)}
            for path in raw_files(saved, args.watch):
                if stop.is_set():
                    return
                try:
                    progress("Reopening", path.name)
                    inside = read(path)
                except ReadError as e:
                    print(f"Could not reopen {e}", file=sys.stderr)
                    note(kind="problem", text=f"Could not reopen {e}")
                    continue
                again += inside
                if all(r.acquisition.id in ids for r in inside):
                    known.append(path)
            pipeline.restore(saved, again)
            lost = len(ids - {r.acquisition.id for r in again})
            if ids:
                text = f"{len(ids) - lost} of {len(ids)} saved images linked to their raw files"
                note(kind="problem" if lost else "program", text=text)
            bare = pipeline.without_previews()
            pending = len(bare)
            for r in bare:
                if stop.is_set():
                    return
                progress("Remaking pictures", r.acquisition.name)
                try:
                    pipeline.save_previews(r)
                except Exception as e:  # its outline is still shown
                    problem(f"Could not remake the picture of {r.acquisition.name}: {type(e).__name__}: {e}")
                pending -= 1
                done += 1
            if done:
                note(kind="program", text=f"Pictures remade from {done} raw file{'s' * (done != 1)}")
            done = 0

            def catch_up() -> None:
                try:
                    pipeline.catch_up()
                except Exception as e:  # nor must one decision
                    if not stop.is_set():
                        problem(f"Could not apply a decision: {type(e).__name__}: {e}")

            catch_up()
            watcher = Watcher(args.watch, began, problem, progress=watching)
            watcher.skip(known)
            for recordings in watcher.run(stop, between=catch_up):
                progress("Preparing previews")
                try:
                    added = pipeline.add(recordings)
                    for line in report(pipeline, added):
                        print(line)
                    for r in added:
                        for warning in r.warnings:
                            a = r.acquisition
                            note(kind="problem", text=f"{a.name}: {warning}", about=(a.id,))
                except Exception as e:  # one bad file must not end the session
                    if stop.is_set():
                        return
                    failed += 1
                    problem(f"Could not place {recordings[0].acquisition.name}: {type(e).__name__}: {e}")

                done += 1

        def monitor() -> None:
            try:
                follow()
            except Exception as e:
                if not stop.is_set():
                    loop.call_soon_threadsafe(setattr, hub, "on_decision", None)  # the server solves instead
                    loop.call_soon_threadsafe(
                        hub.update_registration, Registration(compare, "Stopped", str(e), failed=1)
                    )
                    problem(f"Folder monitoring stopped: {e}")

        jobs = [threading.Thread(target=log.run, args=(stop,), daemon=True)] if args.host else []
        jobs += [threading.Thread(target=monitor, daemon=True)] if args.watch else []
        for job in jobs:
            job.start()
        try:
            await asyncio.Event().wait()
        finally:
            stop.set()
            for job in jobs:
                await asyncio.to_thread(job.join, 10)

    return store, source


def live(args: argparse.Namespace) -> None:
    resuming = (args.session / "session.sqlite").exists()
    try:
        store, source = prepare_live(args)
    except ValueError as e:
        sys.exit(str(e))
    print(f"{'Continuing' if resuming else 'Starting'} {args.session}. Press Ctrl+C to stop.")
    try:
        serve(
            store,
            args.port,
            source,
            args.session,
            args.watch,
            grid_runner(args.host, args.microscope_port) if args.host else None,
        )
    finally:
        store.close()


def stitch(args: argparse.Namespace) -> None:
    """Join the cells of the latest grid into one TIFF, from the raw files, at the places found for them."""
    from gloptem.pipeline import stitch_grid

    store = Store(args.session)
    try:
        records = [r.record for r in store.all()]
    finally:
        store.close()
    made = stitch_grid(records, args.session, args.watch, args.detector)
    if isinstance(made, str):
        sys.exit(made)
    file = made.file
    if args.out:
        file = made.file.replace(args.out)
    columns, rows = made.shape
    for name in made.missing:
        print(f"Left out {name}: its raw file or detector was not found")
    print(f"Joined {made.used} of {made.total} cells into {file}: {columns} x {rows} pixels")


def check(args: argparse.Namespace) -> None:
    """Connect, read the state once and print it. Changes nothing and takes no images."""
    from gloptem.microscope.autoscript import connect, describe, read_state

    with connect(args.host, args.microscope_port) as microscope:
        for name, value in describe(microscope).items():
            print(f"{name:22}{value}")
        print(read_state(microscope).model_dump_json(indent=2))


def focus(args: argparse.Namespace) -> None:
    """List focus points, predict the focus at a place, or test the predictions. Writes nothing."""
    import sqlite3
    from contextlib import closing

    from gloptem.focus.check import hide_each_site, replay, summary
    from gloptem.focus.points import collect, groups
    from gloptem.focus.predict import SURFACES
    from gloptem.focus.view import view

    original = args.session / "session.sqlite"
    if not original.exists():
        sys.exit(f"No session at {args.session}")
    with tempfile.TemporaryDirectory() as folder:  # a copy, so a session being recorded is not disturbed
        with (
            closing(sqlite3.connect(f"{original.resolve().as_uri()}?mode=ro", uri=True)) as source,
            closing(sqlite3.connect(Path(folder) / "session.sqlite")) as copy,
        ):
            source.backup(copy)
        store = Store(Path(folder))
        try:
            records = [s.record for s in store.all()]
        finally:
            store.close()

    names = {n for r in records if r.type == "acquisition" for n in (r.id, r.name)}
    for name in (*args.leave_out, *args.confirm):
        if name not in names:
            sys.exit(f"No image called {name!r} in this session")
    points, skipped = collect(records, args.leave_out, args.confirm)
    surface = SURFACES[args.specimen]
    if not points:
        sys.exit("No usable STEM images: " + "; ".join(f"{n}: {why}" for n, why in skipped.items()))

    if args.at:
        x, y = (v * 1e-6 for v in args.at)
        found = view(records, args.leave_out, args.confirm, args.specimen, at=(x, y))
        p = found.prediction
        assert p is not None
        for why in p.refused:
            print(f"No prediction. {why}")
        if p.defocus is not None and p.sigma is not None:
            print(
                f"Defocus {p.defocus * 1e9:+.1f} +- {p.sigma * 1e9:.1f} nm at {args.at[0]}, {args.at[1]} um"
            )
            if p.change is not None:
                print(f"Change by {p.change * 1e9:+.1f} nm from the latest known defocus")
            if p.depth_of_focus:
                print(f"Depth of focus is about {p.depth_of_focus * 1e9:.1f} nm")
            print(f"From {len(p.used)} focus points, placed by {found.positions}: {', '.join(p.used)}")
        for warning in p.warnings:
            print(f"Warning: {warning}")
        if p.defocus is not None:
            print("The uncertainty is untested on the microscope and may be too small. Confirm nearby first.")
    elif args.check:
        for title, trials in (
            ("Each site hidden, and predicted from the others", hide_each_site(points, surface)),
            ("In time order, from earlier points only", replay(points, surface)),
        ):
            print(title)
            for line in summary(trials):
                print(f"  {line}")
    else:
        print("group  time (UTC)  stage x, y (um)         defocus (nm)  mrad  in focus?      last image")
        for n, group in enumerate(groups(points), 1):
            for p in group:
                angle = p.optics.convergence_angle
                print(
                    f"{n:5}  {p.time:%H:%M:%S}  {p.x * 1e6:10.3f} {p.y * 1e6:10.3f}  "
                    f"{p.defocus * 1e9:12.1f}  "
                    f"{f'{angle * 1e3:.1f}' if angle else '?':>4}  "
                    f"{'yes' if p.confirmed else 'left out' if p.left_out else 'not confirmed':13}  {p.name}"
                )
        for name, why in skipped.items():
            print(f"Not used: {name}: {why}")


def setup(args: argparse.Namespace) -> None:
    import uvicorn

    from gloptem.capture import past
    from gloptem.geometry.grid import plan_grid, progress
    from gloptem.geometry.model import where_now
    from gloptem.geometry.solve import match_by_hand
    from gloptem.pipeline import focus_view, match_in_box, open_cube, raw_image, resolve, stitch_grid
    from gloptem.server.app import STATIC
    from gloptem.server.setup import create_setup_app

    if not STATIC.is_dir():
        print("Build the interface with npm ci && npm run build in ui/.", file=sys.stderr)
    print(f"GloPTEM setup at http://127.0.0.1:{args.port}")
    uvicorn.run(
        create_setup_app(
            args.sessions,
            prepare_live,
            focus_view,
            resolve,
            match_by_hand,
            past,
            match_in_box,
            raw_image,
            open_cube,
            windows=args.windows,
            grid=plan_grid,
            progress=progress,
            stitched=stitch_grid,
            runner=grid_runner,
            live=where_now,
        ),
        host="127.0.0.1",
        port=args.port,
        log_level="warning",
    )


def dev(args: argparse.Namespace) -> None:
    from gloptem.dev import run

    run(args.port)


def main() -> None:
    parser = argparse.ArgumentParser(prog="gloptem")
    commands = parser.add_subparsers()
    from gloptem.volume.pipeline import commands as volume_commands

    volume_commands(commands)
    from gloptem.volume.twin import demo as twin_demo

    p = commands.add_parser("twin-demo", help="build a standalone synthetic specimen twin")
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(run=twin_demo)

    p = commands.add_parser("phantom-3d", help="generate multiscale synthetic MRC volumes with known poses")
    p.add_argument("out", type=Path)
    p.add_argument("--seed", type=int, default=1601)
    from gloptem.volume.phantom import generate

    p.set_defaults(run=lambda args: generate(args.out, args.seed))

    from gloptem.capture.tomogram import export_projection
    from gloptem.tomography import run as register_tomograms

    p = commands.add_parser("register-mrc", help="register central projections of higher magnification MRCs")
    p.add_argument("parent", type=Path)
    p.add_argument("children", type=Path, nargs="+")
    p.add_argument("--title", default="Multiscale registration")
    p.add_argument("--frames", type=int, default=10)
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(run=register_tomograms)

    p = commands.add_parser("project-mrc", help="average central tomogram sections into a TIFF")
    p.add_argument("source", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--frames", type=int, default=10)
    p.set_defaults(run=export_projection)

    parser.set_defaults(run=setup, sessions=Path("sessions"), port=8000, windows=True)

    p = commands.add_parser("dev", help="open a simulated map with UI hot reload (also --dev or -dev)")
    p.add_argument("--port", type=int, default=5173)
    p.set_defaults(run=dev)

    p = commands.add_parser("setup", help="choose watch folders and start or resume a session in the browser")
    p.add_argument("--sessions", type=Path, default=Path("sessions"), help="where to save sessions")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument(
        "--no-windows", dest="windows", action="store_false", help="choose files in the page, for remote use"
    )

    p = commands.add_parser("demo", help="play example records into the map")
    p.add_argument("records", type=Path, nargs="?", default=Path("examples/session/records.jsonl"))
    p.add_argument("--delay", type=float, default=1.5, help="seconds between records")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(run=demo)

    p = commands.add_parser("open", help="view a saved session, or a bundle saved with Export")
    p.add_argument("session", type=Path, help="a session folder, or a .gloptem.zip bundle")
    p.add_argument("--sessions", type=Path, default=Path("sessions"), help="where to unpack a bundle")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(run=open_session)

    p = commands.add_parser("import", help="make a session from microscope files or folders")
    p.add_argument("session", type=Path, help="new folder to create")
    p.add_argument("files", type=Path, nargs="+")
    p.add_argument("--operator", default="")
    p.add_argument("--specimen", default="")
    p.add_argument("--no-match", dest="match", action="store_false", help="place by stage and region only")
    p.add_argument("--remove-incomplete", action="store_true", help="leave out scans stopped early")
    p.add_argument("--register-again", action="store_true", help="ignore an export saved beside the files")
    p.set_defaults(run=import_files)

    p = commands.add_parser("live", help="log the microscope and place files as they are saved; read-only")
    p.add_argument("session", type=Path, help="new folder, or an earlier one to continue")
    p.add_argument("--host", help="microscope address, to log its state")
    p.add_argument("--microscope-port", type=int, default=7521)
    p.add_argument("--interval", type=float, default=1.0, help="seconds between readings")
    p.add_argument("--watch", type=Path, action="append", default=[], help="folder where files are saved")
    p.add_argument(
        "--include-existing", action="store_true", help="also read files saved before this session"
    )
    p.add_argument("--no-match", dest="match", action="store_false", help="place by stage and region only")
    p.add_argument(
        "--velox-clock", type=float, default=0.0, help="seconds to add to the microscope PC's time"
    )
    p.add_argument("--gms-clock", type=float, default=0.0, help="seconds to add to the Gatan PC's time")
    p.add_argument("--operator", default="")
    p.add_argument("--specimen", default="")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--remove-incomplete", action="store_true", help="leave out scans stopped early")
    p.set_defaults(run=live)

    p = commands.add_parser("simulate", help="save a made-up session with known true positions")
    p.add_argument("session", type=Path)
    p.add_argument("--seed", type=int, default=1)
    p.set_defaults(run=simulate)

    p = commands.add_parser("focus", help="predict the STEM focus at a new place; changes nothing")
    p.add_argument("session", type=Path)
    what = p.add_mutually_exclusive_group()
    what.add_argument("--at", type=float, nargs=2, metavar=("X", "Y"), help="stage position in um")
    what.add_argument("--check", action="store_true", help="test the predictions on this session")
    p.add_argument("--specimen", choices=("lamella", "membrane"), default="lamella")
    p.add_argument("--leave-out", action="append", default=[], metavar="IMAGE", help="was not in focus")
    p.add_argument("--confirm", action="append", default=[], metavar="IMAGE", help="was in focus")
    p.set_defaults(run=focus)

    p = commands.add_parser("stitch", help="join the cells of a session's latest grid into one TIFF")
    p.add_argument("session", type=Path)
    p.add_argument("--out", type=Path, help="the file to write; by default in the session folder")
    p.add_argument("--detector", help="as named in the map; by default the first one")
    p.add_argument("--watch", type=Path, action="append", default=[], help="where the raw files are now")
    p.set_defaults(run=stitch)

    p = commands.add_parser("check", help="read the microscope state once; read-only")
    p.add_argument("--host", required=True)
    p.add_argument("--microscope-port", type=int, default=7521)
    p.set_defaults(run=check)

    argv = sys.argv[1:]
    if argv and argv[0] in ("--dev", "-dev"):
        argv[0] = "dev"
    args = parser.parse_args(argv)
    args.run(args)


if __name__ == "__main__":
    main()
