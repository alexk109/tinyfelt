"""Exercise Windows branches on any OS by patching osutil.is_windows (not os.name: pathlib depends on it)."""
import os
import sys
import tomllib
import types
from pathlib import Path

import pytest

import tinyfelt
from tinyfelt import config, osutil, setup_cmd
from tinyfelt.solver import locate


@pytest.fixture
def win(monkeypatch):
    monkeypatch.setattr(osutil, "is_windows", lambda: True)


def test_windows_kwargs(win):
    assert osutil.exe_name("solver-cli") == "solver-cli.exe"
    assert osutil.no_window_kwargs()["creationflags"] & osutil.CREATE_NO_WINDOW
    d = osutil.detached_kwargs()
    assert "start_new_session" not in d and d["creationflags"] & osutil.DETACHED_PROCESS


def test_posix_kwargs(monkeypatch):
    monkeypatch.setattr(osutil, "is_windows", lambda: False)
    assert osutil.exe_name("x") == "x" and osutil.no_window_kwargs() == {}
    assert osutil.detached_kwargs() == {"start_new_session": True}


def test_windows_lock_uses_msvcrt(win, monkeypatch, tmp_path):
    calls = []
    fake = types.SimpleNamespace(LK_NBLCK=2, locking=lambda fd, mode, n: calls.append((mode, n)))
    monkeypatch.setitem(sys.modules, "msvcrt", fake)
    with open(tmp_path / "l", "w", encoding="utf-8") as fh:
        assert osutil.try_lock(fh) and calls == [(2, 1)]

        def busy(fd, mode, n):
            raise OSError("locked")
        fake.locking = busy
        assert not osutil.try_lock(fh)


@pytest.mark.skipif(sys.platform.startswith("win"), reason="posix lock")
def test_posix_lock_exclusive(tmp_path):
    a, b = open(tmp_path / "l", "w", encoding="utf-8"), open(tmp_path / "l", "w", encoding="utf-8")
    assert osutil.try_lock(a) and not osutil.try_lock(b)
    a.close()
    b.close()


def test_lower_priority_without_nice(win, monkeypatch):
    monkeypatch.delattr("os.nice", raising=False)
    osutil.lower_priority()


def test_truecolor_on_windows_terminal(win, monkeypatch):
    monkeypatch.delenv("COLORTERM", raising=False)
    monkeypatch.setenv("WT_SESSION", "x")
    osutil.ensure_truecolor()
    assert os.environ["COLORTERM"] == "truecolor"


def test_windows_home_is_appdata(win, monkeypatch, tmp_path):
    monkeypatch.delenv("TINYFELT_HOME", raising=False)
    monkeypatch.delenv("POKER_TRAINER_HOME", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path / "AppData"))
    monkeypatch.setattr(config.Path, "home", classmethod(lambda cls: tmp_path / "home"))
    assert config.home_dir() == tmp_path / "AppData" / "tinyfelt"
    monkeypatch.setenv("TINYFELT_HOME", str(tmp_path / "x"))
    assert config.home_dir() == tmp_path / "x"


def test_find_binary_prefers_user_bin(win, monkeypatch, tmp_path):
    monkeypatch.setenv("TINYFELT_HOME", str(tmp_path))
    monkeypatch.delenv("TINYFELT_SOLVER", raising=False)
    exe = tmp_path / "bin" / "solver-cli.exe"
    exe.parent.mkdir()
    exe.write_text("x", encoding="utf-8")
    assert locate.find_binary() == exe
    assert locate.find_binary("/nope/solver-cli") == Path("/nope/solver-cli")


def test_release_asset_names(monkeypatch):
    monkeypatch.setattr(osutil, "is_windows", lambda: True)
    monkeypatch.setattr(setup_cmd.platform, "machine", lambda: "AMD64")
    assert setup_cmd.asset_name() == "solver-cli-windows-x86_64.exe"
    monkeypatch.setattr(osutil, "is_windows", lambda: False)
    monkeypatch.setattr(setup_cmd.sys, "platform", "darwin")
    monkeypatch.setattr(setup_cmd.platform, "machine", lambda: "arm64")
    assert setup_cmd.asset_name() == "solver-cli-macos-arm64"


def test_setup_without_tools_explains(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("TINYFELT_HOME", str(tmp_path))
    monkeypatch.delenv("TINYFELT_SOLVER", raising=False)
    monkeypatch.setattr(setup_cmd, "find_binary", lambda p=None: tmp_path / "missing")
    monkeypatch.setattr(setup_cmd.shutil, "which", lambda n: None)
    monkeypatch.setattr(setup_cmd, "RELEASE_URL", (tmp_path / "no-release").as_uri() + "/")  # no network in tests
    monkeypatch.setattr(setup_cmd.Path, "home", classmethod(lambda cls: tmp_path))  # no ~/.cargo here
    assert setup_cmd.main([]) == 1
    assert "without it" in capsys.readouterr().out


def test_setup_saves_found_path(monkeypatch, tmp_path):
    monkeypatch.setenv("TINYFELT_HOME", str(tmp_path))
    exe = tmp_path / "s"
    exe.write_text("x", encoding="utf-8")
    monkeypatch.setattr(setup_cmd, "find_binary", lambda p=None: exe)
    assert setup_cmd.main([]) == 0
    assert config.load_config().solver_path == str(exe)


def test_version_matches_pyproject():
    data = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
    assert data["project"]["version"] == tinyfelt.__version__
