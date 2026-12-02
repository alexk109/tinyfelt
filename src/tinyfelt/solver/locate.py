"""Find the solver-cli binary: $TINYFELT_SOLVER, per-user bin dir, dev build in a checkout, then PATH."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from tinyfelt import osutil

REPO_ROOT = Path(__file__).resolve().parents[3]


def bin_dir() -> Path:
    from tinyfelt.config import home_dir
    return home_dir() / "bin"


def dev_build() -> Path:
    return REPO_ROOT / "solver-cli" / "target" / "release" / osutil.exe_name("solver-cli")


def find_binary(configured: str | Path | None = None) -> Path:
    """An explicitly configured path is used as-is; otherwise the first existing candidate, else the
    dev-build path (so callers can still test .exists())."""
    if configured:
        return Path(configured).expanduser()
    cands: list[Path] = []
    env = os.environ.get("TINYFELT_SOLVER")
    if env:
        cands.append(Path(env).expanduser())
    cands.append(bin_dir() / osutil.exe_name("solver-cli"))
    cands.append(dev_build())
    which = shutil.which("solver-cli")
    if which:
        cands.append(Path(which))
    for c in cands:
        if c.is_file():
            return c
    return dev_build()
