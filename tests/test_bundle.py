import csv
import json
import math
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
from tests.test_records import EXAMPLE, records  # noqa: F401  (fixture)

from gloptem.core import bundle, previews
from gloptem.core.models import Acquisition, Session, Solution
from gloptem.core.store import Store

SESSION = EXAMPLE.parent  # has previews/ beside its records


def make(tmp_path, records, **options):  # noqa: F811
    target = tmp_path / "out.gloptem.zip"
    return target, bundle.write(records, target, SESSION, **options)


def test_a_bundle_opens_as_the_same_session(tmp_path, records):  # noqa: F811
    target, manifest = make(tmp_path, records)
    opened = bundle.unpack(target, tmp_path / "again")
    assert opened == records
    store = Store(tmp_path / "again")
    try:
        assert [s.record for s in store.all()] == records
    finally:
        store.close()
    assert manifest["records"] == len(records) and manifest["latest_solution"] == 5
    assert previews.available(tmp_path / "again") == previews.available(SESSION)
    assert previews.available(SESSION)  # so the line above compares something


def test_only_the_latest_solution_can_be_kept(tmp_path, records):  # noqa: F811
    target, manifest = make(tmp_path, records, solutions="latest")
    kept = bundle.read(target)[1]
    solutions = [r for r in kept if isinstance(r, Solution)]
    assert [s.version for s in solutions] == [5] and manifest["solutions"] == "latest"
    assert [r for r in kept if not isinstance(r, Solution)] == [
        r for r in records if not isinstance(r, Solution)
    ]


def test_previews_can_be_left_out(tmp_path, records):  # noqa: F811
    target, manifest = make(tmp_path, records, previews=False)
    assert manifest["previews"] == []
    assert not [n for n in zipfile.ZipFile(target).namelist() if n.startswith("previews/")]
    bundle.unpack(target, tmp_path / "again")
    assert previews.available(tmp_path / "again") == {}


def test_the_table_agrees_with_the_latest_solution(tmp_path, records):  # noqa: F811
    target, _ = make(tmp_path, records)
    with zipfile.ZipFile(target) as z:
        rows = list(csv.DictReader(z.read(bundle.PLACEMENTS).decode().splitlines()))
    solution = max((r for r in records if isinstance(r, Solution)), key=lambda s: s.version)
    acquisitions = {r.id: r for r in records if isinstance(r, Acquisition)}
    assert [r["acquisition_id"] for r in rows] == [p.acquisition_id for p in solution.placements]
    for row, p in zip(rows, solution.placements, strict=True):
        assert (float(row["x_m"]), float(row["y_m"])) == p.position
        assert row["support"] == p.support and row["name"] == acquisitions[p.acquisition_id].name
        if p.pixel_to_specimen is None:
            continue
        # The pixel size and field of view are what the image really covers on the specimen.
        a = acquisitions[p.acquisition_id]
        (a1, b1, _), (c1, d1, _) = p.pixel_to_specimen
        assert float(row["pixel_size_m"]) == pytest.approx(math.sqrt(abs(a1 * d1 - b1 * c1)))
        assert float(row["field_of_view_x_m"]) == pytest.approx(math.hypot(a1, c1) * a.shape[0])
        assert float(row["rotation_deg"]) == pytest.approx(math.degrees(math.atan2(c1, a1)))


def test_uncertainty_columns_are_the_axes_of_the_covariance(tmp_path, records):  # noqa: F811
    solution = max((r for r in records if isinstance(r, Solution)), key=lambda s: s.version)
    for row, p in zip(bundle.placement_rows(records), solution.placements, strict=True):
        (a, b), (_, d) = p.absolute
        # For a symmetric 2 x 2 matrix, the eigenvalues add up to the trace and multiply to the determinant.
        major, minor = row["sigma_major_m"], row["sigma_minor_m"]
        assert major**2 + minor**2 == pytest.approx(a + d, abs=1e-30)
        assert major**2 * minor**2 == pytest.approx(a * d - b * b, abs=1e-30)


def test_a_session_with_no_solution_has_an_empty_table(tmp_path, records):  # noqa: F811
    target, manifest = make(tmp_path, [r for r in records if not isinstance(r, Solution)])
    assert manifest["latest_solution"] is None
    assert zipfile.ZipFile(target).read(bundle.PLACEMENTS).decode().strip() == ",".join(bundle.COLUMNS)


def test_files_that_are_not_bundles_are_refused(tmp_path, records):  # noqa: F811
    plain = tmp_path / "plain.zip"
    plain.write_text("not a zip")
    with pytest.raises(bundle.BundleError, match="not a GloPTEM bundle"):
        bundle.read(plain)

    def altered(name, **changes):
        target, manifest = make(tmp_path, records)
        out = tmp_path / name
        with zipfile.ZipFile(target) as src, zipfile.ZipFile(out, "w") as z:
            for item in src.infolist():
                data = src.read(item)
                if item.filename == bundle.MANIFEST:
                    data = json.dumps({**manifest, **changes}).encode()
                z.writestr(item, data)
        return out

    with pytest.raises(bundle.BundleError, match="not a GloPTEM bundle"):
        bundle.read(altered("a.zip", format="something else"))
    with pytest.raises(bundle.BundleError, match="newer GloPTEM"):
        bundle.read(altered("b.zip", version=bundle.VERSION + 1))
    with pytest.raises(bundle.BundleError, match="incomplete"):
        bundle.read(altered("c.zip", records=len(records) + 1))


def test_unreadable_records_are_refused(tmp_path):
    target = tmp_path / "bad.zip"
    with zipfile.ZipFile(target, "w") as z:
        z.writestr(bundle.MANIFEST, json.dumps({"format": bundle.FORMAT, "version": 1, "records": 1}))
        z.writestr(bundle.RECORDS, '{"type": "nonsense"}\n')
    with pytest.raises(bundle.BundleError, match="cannot read"):
        bundle.read(target)


def test_opening_never_adds_to_an_existing_session(tmp_path, records):  # noqa: F811
    target, _ = make(tmp_path, records)
    bundle.unpack(target, tmp_path / "once")
    with pytest.raises(FileExistsError):
        bundle.unpack(target, tmp_path / "once")


def test_picture_names_cannot_escape_the_session_folder(tmp_path, records):  # noqa: F811
    target, manifest = make(tmp_path, records)
    first = manifest["previews"][0]
    out = tmp_path / "tricky.zip"
    with zipfile.ZipFile(target) as src, zipfile.ZipFile(out, "w") as z:
        for item in src.infolist():
            z.writestr(item, src.read(item))
        z.writestr(f"previews/{first}/../../escaped.txt", "x")
        z.writestr("previews/../escaped.txt", "x")
        z.writestr("previews/unlisted/00-x.png", "x")
        z.writestr("elsewhere/00-x.png", "x")
    folder = tmp_path / "session" / "inside"
    bundle.unpack(out, folder)
    assert not list(tmp_path.rglob("escaped.txt"))
    assert not (folder / "previews" / "unlisted").exists() and not (folder / "elsewhere").exists()


def test_the_file_name_is_safe_and_says_what_and_when(records):  # noqa: F811
    day = datetime(2027, 3, 4, tzinfo=UTC)
    assert bundle.file_name(records, day) == "Example_lamella_2027-03-04.gloptem.zip"
    odd = Session(name="../Lamella: 1/2", operator="o", specimen="s")
    assert bundle.file_name([odd], day) == "Lamella__1_2_2027-03-04.gloptem.zip"
    assert bundle.file_name([], day) == "session_2027-03-04.gloptem.zip"


def test_the_records_file_is_the_format_of_the_example_session(tmp_path, records):  # noqa: F811
    target, _ = make(tmp_path, records)
    text = zipfile.ZipFile(target).read(bundle.RECORDS).decode()
    saved = Path(tmp_path / "records.jsonl")
    saved.write_text(text)
    from tests.test_records import load

    assert load(saved) == records


def get(address, path):
    import urllib.error
    import urllib.request

    try:
        with urllib.request.urlopen(f"http://{address}/api/{path}") as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, {}, b""


def test_the_server_sends_the_session_as_a_bundle(tmp_path, records, monkeypatch):  # noqa: F811
    import asyncio

    from tests.test_server import running

    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(scratch))

    async def source(hub):
        for record in records:
            hub.publish(record)

    async def run():
        async with running(tmp_path / "live", source, session=SESSION) as address:
            await asyncio.sleep(0.2)
            ask = lambda path: asyncio.to_thread(get, address, path)  # noqa: E731
            status, headers, data = await ask("export")
            assert status == 200 and headers["content-type"] == "application/zip"
            assert "Example_lamella_" in headers["content-disposition"]
            (tmp_path / "got.zip").write_bytes(data)
            lighter = (await ask("export?solutions=latest&previews=false"))[2]
            (tmp_path / "light.zip").write_bytes(lighter)
            assert (await ask("export?solutions=bogus"))[0] == 422
            await asyncio.sleep(0.2)

    asyncio.run(run())
    assert bundle.read(tmp_path / "got.zip")[1] == records
    manifest, kept = bundle.read(tmp_path / "light.zip")
    assert manifest["previews"] == [] and len([r for r in kept if isinstance(r, Solution)]) == 1
    assert not list(scratch.iterdir())  # the temporary files were removed after sending


def test_opening_a_bundle_unpacks_it_once(tmp_path, records, monkeypatch, capsys):  # noqa: F811
    import argparse

    from gloptem import cli

    target, _ = make(tmp_path, records)
    opened = []
    monkeypatch.setattr(cli, "serve", lambda store, port, source=None, session=None: opened.append(session))
    args = argparse.Namespace(session=target, sessions=tmp_path / "sessions", port=8000)
    cli.open_session(args)
    assert opened == [tmp_path / "sessions" / "out"]
    assert previews.available(opened[0]) == previews.available(SESSION)
    with pytest.raises(SystemExit, match="already holds a session"):
        cli.open_session(args)
    bad = tmp_path / "bad.zip"
    bad.write_text("nope")
    with pytest.raises(SystemExit, match="not a GloPTEM bundle"):
        cli.open_session(argparse.Namespace(session=bad, sessions=tmp_path / "s2", port=8000))
