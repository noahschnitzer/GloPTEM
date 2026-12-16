"""Choosing files in the computer's own window. A small program stands in for the window, so none is shown."""

import asyncio
import sys
from urllib.error import HTTPError
from urllib.parse import quote

import pytest
from tests.test_setup import launcher

from gloptem.server import dialog, setup


def stand_in(monkeypatch, script):
    monkeypatch.setattr(dialog, "command", lambda what, start: [sys.executable, "-c", script, what, start])


def test_the_choice_comes_back_whole(tmp_path, monkeypatch):
    stand_in(
        monkeypatch, "import sys; sys.stdout.buffer.write((sys.argv[2] + '/µ 1|' + sys.argv[1]).encode())"
    )
    assert dialog.Dialog().choose("folder", str(tmp_path)) == f"{tmp_path}/µ 1|folder"
    assert dialog.Dialog().choose("any", "/not here") == "/µ 1|any"  # a start that is gone is left out


def test_cancelling_gives_nothing_and_a_failure_is_told(monkeypatch):
    stand_in(monkeypatch, "")
    assert dialog.Dialog().choose("file") == ""
    stand_in(monkeypatch, "raise SystemExit('no screen')")
    with pytest.raises(OSError, match="no screen"):
        dialog.Dialog().choose("file")


def test_which_windows_there_are(monkeypatch):
    for name in ("SSH_CONNECTION", "DISPLAY", "WAYLAND_DISPLAY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(dialog, "find_spec", lambda _: True)
    for platform, expected in (("darwin", "any"), ("win32", "separate"), ("linux", "")):
        monkeypatch.setattr(sys, "platform", platform)
        assert dialog.kind() == expected
    monkeypatch.setenv("DISPLAY", ":0")
    assert dialog.kind() == "separate"
    monkeypatch.setenv("SSH_CONNECTION", "1")
    assert dialog.kind() == ""


def test_the_launcher_opens_one_window_and_only_for_its_own_page(tmp_path, monkeypatch):
    monkeypatch.setattr(setup, "dialog_kind", lambda: "any")
    stand_in(monkeypatch, "import sys, time; time.sleep(1); print(sys.argv[2])")
    ask = "setup/choose?what=folder&start=" + quote(str(tmp_path))

    async def run():
        async with launcher(tmp_path / "sessions", windows=True) as (_, api):
            assert (await api("setup/sessions"))["dialog"] == "any"
            first = asyncio.create_task(api(ask, {}))
            await asyncio.sleep(0.3)
            for origin, code in ((None, 409), ("https://other.example", 403)):
                with pytest.raises(HTTPError) as refused:
                    await api(ask, {}, *([origin] if origin else []))
                assert refused.value.code == code
            assert (await first)["path"] == str(tmp_path)
        async with launcher(tmp_path / "sessions") as (_, api):
            assert (await api("setup/sessions"))["dialog"] == ""
            with pytest.raises(HTTPError) as refused:
                await api(ask, {})
            assert refused.value.code == 404

    asyncio.run(run())
