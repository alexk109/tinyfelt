"""OS-portability helpers (Windows vs POSIX). Branch on `is_windows()` so tests can monkeypatch it."""
from __future__ import annotations

import os
import sys
from typing import Any

CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
IDLE_PRIORITY_CLASS = 0x00000040


def is_windows() -> bool:
    return sys.platform.startswith("win")


def exe_name(stem: str) -> str:
    return stem + ".exe" if is_windows() else stem


def no_window_kwargs() -> dict[str, Any]:
    """subprocess kwargs that stop a console window flashing up for child processes on Windows."""
    return {"creationflags": CREATE_NO_WINDOW} if is_windows() else {}


def detached_kwargs() -> dict[str, Any]:
    """subprocess kwargs for a fully detached, low-priority background process."""
    if is_windows():
        return {"creationflags": DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW | IDLE_PRIORITY_CLASS}
    return {"start_new_session": True}


def lower_priority() -> None:
    """Best-effort: make the current process low priority (`os.nice` on POSIX; no-op on Windows,
    where detached_kwargs already starts the process at idle priority)."""
    nice = getattr(os, "nice", None)
    if nice is not None and not is_windows():
        try:
            nice(19)
        except OSError:
            pass


def try_lock(fh: Any) -> bool:
    """Non-blocking exclusive lock on an open file (fcntl.flock / msvcrt.locking). False if already held."""
    try:
        if is_windows():
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)  # type: ignore[attr-defined]
        else:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def ensure_truecolor() -> None:
    """Windows Terminal supports truecolor but does not set COLORTERM; say so for Textual/Rich."""
    if is_windows() and "COLORTERM" not in os.environ and ("WT_SESSION" in os.environ or "TERM_PROGRAM" in os.environ):
        os.environ["COLORTERM"] = "truecolor"
