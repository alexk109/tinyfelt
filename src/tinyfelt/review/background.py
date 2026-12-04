"""Low-priority background review of stored hands (fills the review cache used by progress/leak reports).

Pass 1: every hand without a cached review gets a turn/river-solver review (flop solves skipped, ``:nf`` version).
Pass 2: ``:nf`` reviews are upgraded with the reduced live flop solve (``:rf``), only when ``flop=True``; so are
old ``:f`` reviews (full flop tree under a 20 s timeout: ~74% of their flop decisions had timed out).  Work is per hand so a stop request
is honoured between hands; the thread (and detached process) run at nice 19 and never touch the play path.
Run detached after a session: ``python -m tinyfelt.review.background`` (single instance via a lock file)."""
from __future__ import annotations

import os
import threading
from typing import Any, Callable

from tinyfelt import osutil
from tinyfelt.solver.client import SolverClient
from tinyfelt.store import Store

from .core import review_hand, review_version

VER_NF = review_version(False)
VER_F = review_version(True, reduced_flop=True)


def enabled() -> bool:
    """Background review is on unless TINYFELT_NO_BG_REVIEW is set (tests set it)."""
    return not os.environ.get("TINYFELT_NO_BG_REVIEW")


def _lower_priority() -> None:
    try:
        os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 19)  # this thread (children inherit)
    except (OSError, AttributeError):
        pass


def review_one(store: Store, hand_id: int, client: SolverClient | None, solve_flop: bool) -> bool:
    h = store.get_hand(hand_id)
    if h is None:
        return False
    hero = (h.get("human_seats") or [None])[0]
    if hero is None:
        return False
    r = review_hand(h, hero, client, solve_flop=solve_flop, timeout_s=20, reduced_flop=True)
    store.save_review(hand_id, r.to_dict(), r.ev_loss_bb, VER_F if solve_flop else VER_NF, hero)
    return True


def run_pass(store: Store, client: SolverClient | None, stop: threading.Event, flop: bool = True,
             exclude_session: int | None = None, on_progress: Callable[[int, int], None] | None = None) -> int:
    """Review everything outstanding; returns the number of hands reviewed."""
    st = store.review_status(exclude_session=exclude_session)
    jobs = [(i, False) for i in st["todo"]] + ([(i, True) for i in st["flop"]] if flop and client else [])
    done = 0
    for hid, solve_flop in jobs:
        if stop.is_set():
            break
        try:
            review_one(store, hid, client, solve_flop)
        except Exception:
            pass  # a bad hand must not stop the queue; it will be retried next run
        done += 1
        if on_progress:
            on_progress(done, len(jobs))
    return done


class BackgroundReviewer:
    """Daemon thread wrapping ``run_pass``. ``status()`` -> (done, total) while running, else None."""

    def __init__(self, store: Store, client: SolverClient | None, flop: bool = True,
                 exclude_session: Callable[[], int | None] | None = None) -> None:
        self.store, self.client, self.flop = store, client, flop
        self._exclude = exclude_session
        self.stop_event = threading.Event()
        self._prog: tuple[int, int] | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, daemon=True, name="bg-review")
            self._thread.start()

    def _run(self) -> None:
        _lower_priority()
        try:
            self._prog = (0, len(self.store.review_status(exclude_session=self._ex())["todo"]) or 1)
            run_pass(self.store, self.client, self.stop_event, self.flop, self._ex(), self._set)
        except Exception:
            pass
        finally:
            self._prog = None

    def _ex(self) -> int | None:
        return self._exclude() if self._exclude else None

    def _set(self, d: int, t: int) -> None:
        self._prog = (d, t)

    def status(self) -> tuple[int, int] | None:
        return self._prog

    def stop(self) -> None:
        self.stop_event.set()


def spawn_detached() -> None:
    """Start the background reviewer as its own low-priority process (used when the app quits)."""
    import subprocess
    import sys
    if not enabled():
        return
    try:
        subprocess.Popen([sys.executable, "-m", "tinyfelt.review.background"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=os.environ.copy(),
                         **osutil.detached_kwargs())
    except OSError:
        pass


def main() -> None:
    from tinyfelt.config import load_config
    cfg = load_config()
    lock = open(os.path.join(os.path.dirname(str(cfg.resolved_db_path)), "review.lock"), "w")
    if not osutil.try_lock(lock):
        return  # another reviewer is running
    osutil.lower_priority()
    store = Store.open(cfg.resolved_db_path)
    client = SolverClient(binary=cfg.solver_path or None, timeout_s=20)
    if not os.path.exists(client.binary):
        client = None  # type: ignore[assignment]
    run_pass(store, client, threading.Event(), flop=True)
    store.close()


if __name__ == "__main__":
    main()
