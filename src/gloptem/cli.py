"""The `gloptem` command."""

import argparse
import asyncio
import sys
import tempfile
from pathlib import Path

from gloptem.core.models import GloptemRecord
from gloptem.core.store import Store


def serve(store: Store, port: int, source=None, previews: Path | None = None) -> None:
    import uvicorn

    from gloptem.server.app import STATIC, create_app

    if not STATIC.is_dir():
        print("The interface is not built. Run `npm install && npm run build` in ui/.", file=sys.stderr)
    print(f"GloPTEM: http://127.0.0.1:{port}")
    uvicorn.run(create_app(store, source, previews), host="127.0.0.1", port=port, log_level="warning")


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
            serve(store, args.port, source, args.records.parent / "previews")
        finally:
            store.close()


def open_session(args: argparse.Namespace) -> None:
    store = Store(args.session)
    try:
        serve(store, args.port, previews=args.session / "previews")
    finally:
        store.close()


def import_files(args: argparse.Namespace) -> None:
    """Read saved Velox files into a new session, placed by stage readings."""
    from gloptem.capture.importer import import_velox

    files = sorted(f for f in args.files if f.suffix == ".emd")
    for f in import_velox(files, args.session):
        print(f"{f.acquisition.name}: {', '.join(f.signals)}")
    print(f"Session written to {args.session}. View it with: gloptem open {args.session}")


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

    p = commands.add_parser("import", help="read saved Velox .emd files into a new session")
    p.add_argument("files", type=Path, nargs="+")
    p.add_argument("--session", type=Path, required=True, help="folder for the new session")
    p.set_defaults(run=import_files)

    p = commands.add_parser("check", help="read the microscope state once; read-only")
    p.add_argument("--host", required=True)
    p.add_argument("--microscope-port", type=int, default=7521)
    p.set_defaults(run=check)

    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
