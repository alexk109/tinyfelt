"""`tinyfelt setup`: find or obtain solver-cli and record its path in the config.

Order: (a) already configured/discoverable, (b) download the prebuilt binary from GitHub Releases (plain
HTTPS; `gh` as a fallback for a private fork), (c) build from source with cargo, (d) explain how to run
without the solver."""
from __future__ import annotations

import argparse
import platform
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from tinyfelt import osutil
from tinyfelt.config import config_path, home_dir, load_config, save_config_values
from tinyfelt.solver.locate import REPO_ROOT, bin_dir, find_binary

REPO = "alexk109/tinyfelt"
CLONE_URL = f"https://github.com/{REPO}.git"
RELEASE_URL = f"https://github.com/{REPO}/releases/latest/download/"


def release_target() -> str:
    """Asset suffix matching the release workflow: linux-x86_64, windows-x86_64, macos-arm64, macos-x86_64."""
    m = platform.machine().lower()
    arch = "arm64" if m in ("arm64", "aarch64") else "x86_64"
    sysname = "windows" if osutil.is_windows() else "macos" if sys.platform == "darwin" else "linux"
    return f"{sysname}-{arch}"


def asset_name() -> str:
    return f"solver-cli-{release_target()}" + (".exe" if osutil.is_windows() else "")


def _run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", **osutil.no_window_kwargs(), **kw)


def _runs(path: Path) -> bool:
    return path.is_file()


def _install(got: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(got), str(dest))
    if not osutil.is_windows():
        dest.chmod(dest.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def try_download(dest: Path) -> tuple[bool, str]:
    import urllib.request
    try:
        with tempfile.TemporaryDirectory() as td:
            got = Path(td) / asset_name()
            with urllib.request.urlopen(RELEASE_URL + asset_name(), timeout=60) as r, open(got, "wb") as f:
                shutil.copyfileobj(r, f)
            if got.stat().st_size < 100_000:
                raise OSError("download too small")
            _install(got, dest)
        return True, "downloaded " + asset_name()
    except Exception as e:  # noqa: BLE001  (offline, or a private repo: try gh)
        why = f"download failed ({e})"
    return _download_gh(dest, why)


def _download_gh(dest: Path, why: str) -> tuple[bool, str]:
    if not shutil.which("gh"):
        return False, why
    if _run(["gh", "auth", "status"]).returncode != 0:
        return False, why + "; gh is not logged in"
    with tempfile.TemporaryDirectory() as td:
        r = _run(["gh", "release", "download", "--repo", REPO, "--pattern", asset_name(), "--dir", td])
        got = Path(td) / asset_name()
        if r.returncode != 0 or not got.is_file():
            return False, "no release asset " + asset_name() + (": " + r.stderr.strip()[:200] if r.stderr else "")
        _install(got, dest)
    return True, "downloaded " + asset_name()


def try_build(dest: Path) -> tuple[bool, str]:
    cargo = shutil.which("cargo")
    if cargo is None:  # rustup installs here but a fresh shell may not have it on PATH yet
        cand = Path.home() / ".cargo" / "bin" / ("cargo.exe" if os.name == "nt" else "cargo")
        cargo = str(cand) if cand.exists() else None
    if not cargo:
        return False, "cargo (Rust) not installed"
    src = REPO_ROOT / "solver-cli"
    if not (src / "Cargo.toml").is_file():  # installed package: fetch sources into the cache dir
        if not shutil.which("git"):
            return False, "no solver-cli sources and git not installed"
        checkout = home_dir() / "cache" / "src"
        if not (checkout / ".git").is_dir():
            checkout.parent.mkdir(parents=True, exist_ok=True)
            r = _run(["git", "clone", "--depth", "1", CLONE_URL, str(checkout)])
            if r.returncode != 0:
                return False, "git clone failed: " + r.stderr.strip()[:200]
        src = checkout / "solver-cli"
    r = _run([cargo, "build", "--release", "--manifest-path", str(src / "Cargo.toml"),
              "--target-dir", str(home_dir() / "cache" / "target")])
    built = home_dir() / "cache" / "target" / "release" / osutil.exe_name("solver-cli")
    if r.returncode != 0 or not built.is_file():
        return False, "cargo build failed: " + r.stderr.strip()[-300:]
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(built, dest)
    return True, "built from source"


NO_SOLVER_HELP = """\
No solver binary available. tinyfelt still runs without it: bots use heuristics and review is
equity-only (--no-solver, or solver = false in {cfg}). To enable the solver later, do one of:
  - check your internet connection, then   tinyfelt setup   (downloads the prebuilt binary)
  - install Rust (https://rustup.rs) then  tinyfelt setup   (builds it from source)
  - put a solver-cli binary at {dest} or set solver_path in {cfg}
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tinyfelt setup", description="find/obtain the solver and save its path")
    ap.add_argument("--check", action="store_true", help="only report the current solver status")
    ap.add_argument("--source", action="store_true", help="skip the download, build from source")
    ap.add_argument("--force", action="store_true", help="re-obtain even if a solver is already found")
    a = ap.parse_args(argv)
    cfg = load_config()
    dest = bin_dir() / osutil.exe_name("solver-cli")
    cur = find_binary(cfg.solver_path or None)
    if _runs(cur) and not a.force:
        print(f"solver: found {cur}")
        if str(cur) != cfg.solver_path and not a.check:
            save_config_values({"solver_path": str(cur)})
            print(f"saved solver_path in {config_path()}")
        return 0
    if a.check:
        print(NO_SOLVER_HELP.format(cfg=config_path(), dest=dest))
        return 1
    notes = []
    if not a.source:
        ok, msg = try_download(dest)
        print(("solver: " if ok else "download skipped: ") + msg)
        notes.append(msg)
        if ok:
            save_config_values({"solver_path": str(dest)})
            print(f"saved solver_path = {dest}")
            return 0
    ok, msg = try_build(dest)
    print(("solver: " if ok else "build skipped: ") + msg)
    if ok:
        save_config_values({"solver_path": str(dest)})
        print(f"saved solver_path = {dest}")
        return 0
    print()
    print(NO_SOLVER_HELP.format(cfg=config_path(), dest=dest))
    return 1


if __name__ == "__main__":
    sys.exit(main())
