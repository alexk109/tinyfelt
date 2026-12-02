"""``python -m poker_trainer.tui`` entry point."""
from __future__ import annotations

import argparse
import secrets

from .app import PokerApp
from .driver import DEFAULT_MIX, SPEEDS, STYLES, Settings


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="poker_trainer.tui")
    ap.add_argument("--difficulty", choices=STYLES, help="one difficulty for all bots (default: mixed)")
    ap.add_argument("--profiles", help="comma-separated styles for seats 1-5 (difficulties or TAG/LAG/...)")
    ap.add_argument("--seed", type=int, default=None, help="fixed seed to replay a deal sequence (default: random)")
    ap.add_argument("--no-solver", action="store_true")
    ap.add_argument("--speed", choices=list(SPEEDS), default="normal", help="bot speed")
    ap.add_argument("--save-dir", default="hands")
    a = ap.parse_args(argv)
    styles = list(DEFAULT_MIX)
    if a.difficulty:
        styles = [a.difficulty] * 5
    if a.profiles:
        ps = [p.strip().lower() for p in a.profiles.split(",") if p.strip()]
        bad = [p for p in ps if p not in STYLES]
        if bad or not ps:
            ap.error(f"unknown profile(s) {bad}; choose from {', '.join(STYLES)}")
        styles = [ps[i % len(ps)] for i in range(5)]
    seed = a.seed if a.seed is not None else secrets.randbelow(2**31)
    PokerApp(Settings(styles, not a.no_solver, a.speed), seed, a.save_dir, not a.no_solver, splash=True).run()


if __name__ == "__main__":
    main()
