"""``tinyfelt progress``: text report of results over time, leaks and drills."""
from __future__ import annotations

import argparse
import os
import time

from tinyfelt.config import load_config
from tinyfelt.store import Store

from .leaks import leak_report
from .stats import DAY, compute_progress, format_progress


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="tinyfelt progress")
    ap.add_argument("--db", default=None)
    ap.add_argument("--days", type=float, default=None, help="only the last N days")
    ap.add_argument("--mode", choices=["6max", "hu"], default=None)
    ap.add_argument("--by", choices=["session", "bucket"], default="session")
    ap.add_argument("--bucket", type=int, default=50, help="hands per point with --by bucket")
    ap.add_argument("--review", action="store_true", help="first review outstanding hands (turn/river solves)")
    a = ap.parse_args(argv)
    cfg = load_config()
    with Store.open(a.db or cfg.resolved_db_path) as st:
        if a.review:
            import threading

            from tinyfelt.review.background import run_pass
            from tinyfelt.solver.client import SolverClient
            cl = SolverClient(binary=cfg.solver_path or None, timeout_s=20)
            n = run_pass(st, cl if os.path.exists(cl.binary) else None, threading.Event(), flop=False)
            print(f"reviewed {n} hands")
        p = compute_progress(st, a.days, a.mode, a.by, a.bucket)
        print("\n".join(format_progress(p)))
        since = None if a.days is None else time.time() - a.days * DAY
        leaks = leak_report(st, since, a.mode)
        print("\nCostliest leaks:" if leaks else "\nNo reviewed hands yet (run with --review).")
        for lk in leaks:
            print(f"  {lk['spot_key']:<36} n={lk['count']:<3} avg {lk['avg_ev_loss_bb']:.2f}bb  "
                  f"total {lk['total_ev_loss_bb']:.1f}bb  {lk['trend']}")
            for ex in lk["examples"]:
                print(f"      hand {ex['hand_no']} {''.join(ex['hole'])} [{' '.join(ex['board'])}] "
                      f"-{ex['ev_loss_bb']:.2f}bb")


if __name__ == "__main__":
    main()
