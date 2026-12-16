"""Run an isolated specimen map with a small synthetic dataset and optional Vite hot reload."""

import asyncio
import os
import shutil
import socket
import sys
import tempfile
from contextlib import closing, suppress
from dataclasses import replace
from pathlib import Path

import numpy as np
import uvicorn

from gloptem.core import previews
from gloptem.core.models import Acquisition
from gloptem.core.store import Store
from gloptem.geometry.grid import plan_grid, progress
from gloptem.geometry.solve import match_by_hand, solve
from gloptem.pipeline import focus_view, resolve, stitch_grid
from gloptem.server.app import STATIC, create_app
from gloptem.simulate import lamella

UI = Path(__file__).resolve().parents[2] / "ui"
HOST = "127.0.0.1"


def populate(folder: Path, store: Store) -> None:
    """Use known image correspondences to skip slow image matching during UI development."""
    rng = np.random.default_rng(1)
    shots = [replace(shot, columns=256) for shot in lamella.TILT_AND_SLIP]
    sample = lamella.simulate(shots, rng)
    reference = shots[0].name
    records = []
    for record in sample.records:
        records.append(record)
        if isinstance(record, Acquisition):
            image = lamella.render(sample.transforms[record.id], 256, 1, rng)
            previews.save(folder, record.id, {"Simulated": image})
            if record.id != reference:
                records.append(lamella.true_match(sample, reference, record.id, rng))
    solution = solve(records, reference_id=reference, version=1)
    if solution is None:
        sys.exit("Could not solve the simulated session.")
    for record in [*records, solution]:
        store.add(record)


async def with_vite(server: uvicorn.Server, node: str, vite: Path, port: int) -> None:
    # Only the UI port needs forwarding. Let the OS allocate a private API port.
    with socket.socket() as api:
        api.bind((HOST, 0))
        target = f"http://{HOST}:{api.getsockname()[1]}"
        ui = await asyncio.create_subprocess_exec(
            node,
            str(vite),
            "--host",
            HOST,
            "--port",
            str(port),
            "--strictPort",
            cwd=UI,
            env={**os.environ, "GLOPTEM_API": target},
        )
        backend = asyncio.create_task(server.serve(sockets=[api]))
        frontend = asyncio.create_task(ui.wait())
        try:
            await asyncio.wait([backend, frontend], return_when=asyncio.FIRST_COMPLETED)
        finally:
            server.should_exit = True
            if ui.returncode is None:
                ui.terminate()
            await asyncio.gather(backend, frontend)
        if ui.returncode and ui.returncode > 0:
            sys.exit(ui.returncode)


def find_node() -> str | None:
    if node := shutil.which("node"):
        return node
    # An editable install may already have Node through the optional Pyright dependency.
    # Only reuse an existing binary. Never download tools when starting the app.
    try:
        from pyright.node import BINARIES_DIR
    except ImportError:
        return None
    return shutil.which("node", path=str(BINARIES_DIR))


def run(port: int) -> None:
    node = find_node()
    vite = UI / "node_modules/vite/bin/vite.js"
    reload_ui = node is not None and vite.is_file()
    if not reload_ui and not (STATIC / "index.html").is_file():
        sys.exit("Install Node 22 and run 'npm ci' in ui/ for development, or build the interface first.")
    with tempfile.TemporaryDirectory(prefix="gloptem-dev-") as directory:
        folder = Path(directory)
        with closing(Store(folder, create=True)) as store:
            populate(folder, store)
            app = create_app(
                store,
                session=folder,
                focus=focus_view,
                resolve=resolve,
                by_hand=match_by_hand,
                grid=plan_grid,
                progress=progress,
                stitched=stitch_grid,
            )
            print(f"GloPTEM · simulated data · http://{HOST}:{port}", flush=True)
            if node and reload_ui:
                server = uvicorn.Server(uvicorn.Config(app, host=HOST, log_level="warning"))
                with suppress(KeyboardInterrupt):
                    asyncio.run(with_vite(server, node, vite, port))
            else:
                print("Using the built UI. For hot reload, put Node 22 on PATH and run 'npm ci' in ui/.")
                uvicorn.run(app, host=HOST, port=port, log_level="warning")
