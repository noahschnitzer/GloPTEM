"""Opening an earlier experiment: finding its export, and not registering again what that already holds."""

import asyncio
import os
import shutil
from urllib.error import HTTPError
from urllib.parse import quote

import h5py
import numpy as np
import pytest
from tests.test_readers import velox_image
from tests.test_setup import launcher

from gloptem.capture import past
from gloptem.capture.readers import read
from gloptem.core import bundle, previews
from gloptem.core.models import Acquisition, Match, Session, Solution
from gloptem.core.store import Store


def save(path, name, seed=0):
    with h5py.File(path, "w") as f:
        velox_image(f, name, np.random.default_rng(seed).integers(0, 999, (32, 32, 1)).astype(np.uint16))


def export(folder, *files, name="Lamella"):
    records = [Session(name=name, operator="", specimen="")]
    records += [r.acquisition for f in files for r in read(f)]
    return bundle.save_beside(records, folder)


@pytest.fixture
def raw(tmp_path):
    folder = tmp_path / "experiment"
    (folder / "day 1").mkdir(parents=True)
    save(folder / "day 1" / "a.emd", "a")
    save(folder / "day 1" / "b.emd", "b", 1)
    return folder


def test_a_folder_without_an_export(raw):
    found = past.inspect(raw)
    assert (found.name, found.watch, found.files, found.exports) == ("experiment", str(raw), 2, [])


def test_the_export_that_covers_most_files_comes_first_and_a_broken_one_is_reported(raw):
    day = raw / "day 1"
    both = export(day, day / "a.emd", day / "b.emd")
    export(raw, day / "a.emd")
    (raw / "broken.gloptem.zip").write_text("no")
    (raw / "._x.gloptem.zip").write_text("macOS keeps these on other drives")
    best, other, broken = past.inspect(raw).exports
    assert best.path == str(both) and (best.images, best.covered) == (2, 2)
    assert other.covered == 1 and "not a GloPTEM bundle" in broken.problem


def test_one_file_finds_the_export_beside_it_only_if_that_holds_it(raw):
    day = raw / "day 1"
    export(day, day / "a.emd")
    found = past.inspect(day / "a.emd")
    assert found.watch == str(day) and len(found.exports) == 1
    found = past.inspect(day / "b.emd")
    assert (found.watch, found.files, found.exports) == (str(day / "b.emd"), 1, [])


def test_an_export_alone_does_not_follow_the_folder_it_is_in(raw, tmp_path):
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    moved = shutil.move(export(raw, raw / "day 1" / "a.emd"), downloads)
    save(downloads / "other.emd", "other")
    found = past.inspect(downloads / os.path.basename(moved))
    assert found.watch == "" and found.exports[0].images == 1


def test_raw_files_are_found_after_a_move_and_from_windows_paths(raw):
    def at(path):
        return read(raw / "day 1" / "a.emd")[0].acquisition.model_copy(update={"source_path": path})

    here = [raw / "day 1" / "a.emd"]
    assert past.raw_files([at(r"D:\\Data\\day 1\\a.emd")], [raw]) == here
    assert past.raw_files([at("/gone/a.emd")], [raw]) == here
    assert past.raw_files([at("/gone/c.emd")], [raw]) == []


def test_saving_beside_the_data_never_replaces_a_file(raw):
    day = raw / "day 1"
    before = {p: p.read_bytes() for p in day.iterdir()}
    first = export(day, day / "a.emd")
    content = first.read_bytes()
    second = export(day, day / "a.emd", day / "b.emd")
    assert first != second and first.read_bytes() == content and second.name.endswith("-2.gloptem.zip")
    assert {p: p.read_bytes() for p in day.iterdir() if p in before} == before
    assert not [p for p in day.iterdir() if p.suffix == ".tmp"]
    assert bundle.read(second)[0]["previews"] == []
    (day / "plain").touch()
    assert first.stat().st_mode == (day / "plain").stat().st_mode  # so that colleagues can open it


def test_where_the_data_is(raw, tmp_path):
    def records(*files):
        return [r.acquisition for f in files for r in read(f)]

    a, other = raw / "day 1" / "a.emd", raw / "day 2" / "c.emd"
    other.parent.mkdir()
    save(other, "c")
    assert bundle.data_folder(records(a)) == a.parent
    assert bundle.data_folder(records(a, other)) == raw
    lost = [records(a)[0].model_copy(update={"source_path": "/gone/a.emd"})]
    assert bundle.data_folder(lost) is None
    assert bundle.data_folder(lost, [raw]) == raw  # exported elsewhere, and opened here
    assert bundle.data_folder(lost, [raw, tmp_path]) is None


async def finished(api):
    while (status := await api("registration")) is None or status["phase"] != "Up to date":
        assert status is None or status["phase"] != "Stopped", status
        await asyncio.sleep(0.05)
    return status


def test_an_experiment_is_registered_once_then_opened_with_only_its_new_images_added(raw, tmp_path):
    async def run():
        async with launcher(tmp_path / "sessions") as (_, api), asyncio.timeout(40):
            look = "setup/inspect?path=" + quote(str(raw))
            found = await api(look, {})
            assert found["files"] == 2 and not found["exports"]
            body = {"name": found["name"], "watch": [found["watch"]], "include_existing": True}
            await api("setup/start", body)
            await finished(api)
            saved = (await api("export/beside", {}))["path"]
            assert saved.startswith(str(raw / "day 1"))
            await api("setup/stop?session_key=" + (await api("setup"))["key"], {})

            moved = raw.rename(tmp_path / "moved")  # as on another drive
            save(moved / "new.emd", "new", 2)
            found = await api("setup/inspect?path=" + quote(str(moved)), {})
            (best,) = found["exports"]
            assert (found["files"], best["covered"], found["name"]) == (3, 2, "experiment-2")
            body = {**body, "name": "again", "watch": [str(moved)], "registration": best["path"]}
            opened = await api("setup/start", body)
            assert opened["active"]["registration"] == ""  # so resuming it does not ask for the export
            status = await finished(api)
            assert status["done"] == status["total"] == 1  # only the new one was read for registration
            assert set(await api("previews")) == {"velox-a", "velox-b", "velox-new"}
            await api("setup/stop?session_key=" + opened["key"], {})

            broken = moved / "broken.gloptem.zip"
            broken.write_text("no")
            with pytest.raises(HTTPError) as refused:
                await api("setup/start", {**body, "name": "broken", "registration": str(broken)})
            assert refused.value.code == 400 and not (tmp_path / "sessions" / "broken").exists()
            alone = {"name": "look", "mode": "view", "registration": best["path"]}
            assert (await api("setup/start", alone))["sessions"][0]["kind"] == "saved"

    asyncio.run(run())
    store = Store(tmp_path / "sessions" / "again")
    records = [s.record for s in store.all()]
    store.close()
    assert sorted(r.id for r in records if isinstance(r, Acquisition)) == ["velox-a", "velox-b", "velox-new"]
    assert sum(isinstance(r, Session) for r in records) == 1
    last = max((r for r in records if isinstance(r, Solution)), key=lambda s: s.version)
    assert len(last.placements) == 3


def test_import_starts_from_an_export_unless_told_not_to(raw, tmp_path, monkeypatch, capsys):
    from gloptem import cli

    export(raw, raw / "day 1" / "a.emd")

    def run(name, *more):
        monkeypatch.setattr("sys.argv", ["gloptem", "import", str(tmp_path / name), str(raw), *more])
        cli.main()
        store = Store(tmp_path / name)
        records = [s.record for s in store.all()]
        store.close()
        assert set(previews.available(tmp_path / name)) == {"velox-a", "velox-b"}
        assert not any(isinstance(r, Match) for r in records)
        return next(r.name for r in records if isinstance(r, Session)), capsys.readouterr().out

    name, text = run("one")
    assert name == "Lamella" and "1 already registered, 1 acquisitions" in text
    name, text = run("two", "--register-again")
    assert name == "two" and "2 acquisitions" in text and "already" not in text


def test_the_launcher_refuses_other_sites_and_other_files(raw, tmp_path):
    async def run():
        async with launcher(tmp_path / "sessions") as (_, api):
            (raw / "notes.txt").write_text("x")
            for path, origin, code in (
                (raw, "https://other.example", 403),
                (raw / "notes.txt", None, 400),
                (raw / "gone", None, 400),
            ):
                with pytest.raises(HTTPError) as refused:
                    await api(*["setup/inspect?path=" + quote(str(path)), {}, *([origin] if origin else [])])
                assert refused.value.code == code
            listing = await api("setup/folders?files=true&path=" + quote(str(raw / "day 1")), {})
            assert listing["files"] == ["a.emd", "b.emd"]
            assert (await api("setup/folders?files=true&path=" + quote(str(raw)), {}))["files"] == []

    asyncio.run(run())
