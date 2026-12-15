"""The `gloptem` command."""

import argparse
import asyncio
import sys
import tempfile
from pathlib import Path

from gloptem.core.models import GloptemRecord
from gloptem.core.store import Store


def serve(store: Store, port: int, source=None) -> None:
    import uvicorn

    from gloptem.server.app import STATIC, create_app

    if not STATIC.is_dir():
        print("The interface is not built. Run `npm install && npm run build` in ui/.", file=sys.stderr)
    print(f"GloPTEM: http://127.0.0.1:{port}")
    uvicorn.run(create_app(store, source), host="127.0.0.1", port=port, log_level="warning")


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
        serve(store, args.port)
    finally:
        store.close()


def simulate(args: argparse.Namespace) -> None:
    """Save a made-up session with a tilt and a slip, matched and solved one image at a time."""
    import numpy as np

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
