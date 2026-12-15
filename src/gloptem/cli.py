"""The `gloptem` command."""

import argparse
import asyncio
import sys
import tempfile
from pathlib import Path

from gloptem.core.models import GloptemRecord
from gloptem.core.store import Store


def serve(store: Store, port: int, source=None, session: Path | None = None) -> None:
    import uvicorn

    from gloptem.server.app import STATIC, create_app

    if not STATIC.is_dir():
        print("The interface is not built. Run `npm install && npm run build` in ui/.", file=sys.stderr)
    print(f"GloPTEM: http://127.0.0.1:{port}")
    uvicorn.run(create_app(store, source, session), host="127.0.0.1", port=port, log_level="warning")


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
            serve(store, args.port, source)
        finally:
            store.close()


def open_session(args: argparse.Namespace) -> None:
    store = Store(args.session)
    try:
        serve(store, args.port, session=args.session)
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
    import numpy as np

    from gloptem.capture.readers import ReadError, find_files, link, read
    from gloptem.core import previews
    from gloptem.core.models import Match, Session
    from gloptem.geometry.solve import predicted_match, solve
    from gloptem.matching.choose import search_area
    from gloptem.matching.match import match, to_record

    if (args.session / "session.sqlite").exists():
        sys.exit(f"{args.session} already holds a session")
    recordings = {}
    for path in find_files(args.files):
        try:
            recordings |= {r.acquisition.id: r for r in read(path)}  # copies of a file count once
        except ReadError as e:
            print(f"Skipped {e}", file=sys.stderr)
    linked, regions = link(list(recordings.values()))
    linked.sort(key=lambda r: r.acquisition.time_start)
    if not linked:
        sys.exit("Nothing to import")
    session = Session(name=args.session.name, operator=args.operator, specimen=args.specimen)
    acquisitions = [r.acquisition for r in linked]
    records = [session, *acquisitions, *regions]

    def field(a) -> float:
        return a.shape[0] * a.pixel_size[0] if a.shape and a.pixel_size else 0.0

    solution = solve(records)
    placed_by_region = {m.child_id for m in regions}
    images = [r for r in linked if r.images and field(r.acquisition)]
    images.sort(key=lambda r: -field(r.acquisition))
    for n, child in enumerate(images if args.match and solution else []):
        a = child.acquisition
        wider = [r for r in images[:n] if field(r.acquisition) > 1.5 * field(a)]
        if a.id in placed_by_region or not wider:
            continue
        for parent in reversed(wider[-3:]):  # the closest in size first
            p = parent.acquisition
            assert solution and p.shape and a.shape
            expected = predicted_match(solution, p.id, a.id)
            area = search_area(p.shape, a.shape, *expected) if expected else None
            if area is None:
                continue
            shared = next((d for d in child.images if d in parent.images), None)
            close = child.images[shared or next(iter(child.images))]()
            wide = parent.images[shared or next(iter(parent.images))]()
            contrast = "same" if shared else "either"
            found = to_record(match(wide, close, *area, np.radians(1), 0.03, contrast), p.id, a.id)
            if found is not None:
                records.append(found)
                solution = solve(records, reference_id=solution.reference_id)
                break

    store = Store(args.session, create=True)
    try:
        for record in [*records, *([solution] if solution else [])]:
            store.add(record)
        for r in linked:
            if r.images:
                previews.save(args.session, r.acquisition.id, {d: load() for d, load in r.images.items()})
    finally:
        store.close()

    placed = {p.acquisition_id: p for p in solution.placements} if solution else {}
    for r in linked:
        p = placed.get(r.acquisition.id)
        where = (
            f"{p.support} +-{1e9 * max(p.absolute[0][0], p.absolute[1][1]) ** 0.5:.3g} nm"
            if p
            else "not placed"
        )
        a = r.acquisition
        print(f"{a.time_start:%Y-%m-%d %H:%M}  {a.modality:11} {a.name:40.40} {where}")
        for warning in r.warnings:
            print(f"{'':20}- {warning}")
    count = sum(isinstance(r, Match) for r in records)
    print(f"{len(linked)} acquisitions, {count} matches. View it with: gloptem open {args.session}")


def check(args: argparse.Namespace) -> None:
    """Connect, read the state once and print it. Changes nothing and takes no images."""
    from gloptem.microscope.autoscript import connect, read_state

    with connect(args.host, args.microscope_port) as microscope:
        print(read_state(microscope).model_dump_json(indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(prog="gloptem")
    commands = parser.add_subparsers(required=True)

    p = commands.add_parser("demo", help="play example records into the map")
    p.add_argument("records", type=Path, nargs="?", default=Path("examples/session/records.jsonl"))
    p.add_argument("--delay", type=float, default=1.5, help="seconds between records")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(run=demo)

    p = commands.add_parser("open", help="view a saved session")
    p.add_argument("session", type=Path)
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(run=open_session)

    p = commands.add_parser("import", help="make a session from microscope files or folders")
    p.add_argument("session", type=Path, help="new folder to create")
    p.add_argument("files", type=Path, nargs="+")
    p.add_argument("--operator", default="")
    p.add_argument("--specimen", default="")
    p.add_argument("--no-match", dest="match", action="store_false", help="place by stage and region only")
    p.set_defaults(run=import_files)

    p = commands.add_parser("simulate", help="save a made-up session with known true positions")
    p.add_argument("session", type=Path)
    p.add_argument("--seed", type=int, default=1)
    p.set_defaults(run=simulate)

    p = commands.add_parser("check", help="read the microscope state once; read-only")
    p.add_argument("--host", required=True)
    p.add_argument("--microscope-port", type=int, default=7521)
    p.set_defaults(run=check)

    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
