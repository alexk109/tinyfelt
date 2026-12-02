"""uv run python -m tinyfelt.review hands/<file>.jsonl [--no-flop] [--json out.json]"""
from __future__ import annotations

import argparse
import json
import sys

from .core import review_session


def fmt_dec(d) -> str:
    a = d.hero_action
    act = a["kind"] + (f" {a['amount']}" if a["kind"] == "raise" else "")
    base = f"h{d.hand_no} {d.street:<7}{''.join(d.hole)} [{' '.join(d.board)}] pot {d.pot} {act:<10}"
    if d.method == "chart":
        return base + f" chart freq {d.detail['freq_of_chosen']:.0%} ({d.spot_key})"
    tag = "~" if d.approximate else ""
    extra = ""
    if d.method == "solver":
        x = d.detail
        extra = f" best {x['best_action']} chosen {x['chosen_action']}" + (" OFF-TREE" if x["off_tree"] else "")
    else:
        extra = f" eq {d.detail['equity']:.0%} need {d.detail['required_equity']:.0%} ({d.detail['reason']})"
    return base + f" loss {tag}{d.ev_loss_bb:.2f}bb [{d.method}]{extra}"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("path", nargs="?", default=None, help="jsonl file (omit to review from --db)")
    ap.add_argument("--db", default=None, help="sqlite store path (default from config)")
    ap.add_argument("--session", type=int, default=None, help="db session id")
    ap.add_argument("--no-flop", action="store_true")
    ap.add_argument("--hero", type=int, default=None)
    ap.add_argument("--json", default=None)
    ap.add_argument("--timeout", type=float, default=60)
    a = ap.parse_args(argv)

    def prog(i: int, n: int, t: float) -> None:
        print(f"\r  reviewed {i}/{n} hands ({t:.0f}s)", end="", file=sys.stderr, flush=True)

    store = None
    if a.db or not a.path:
        from tinyfelt.config import load_config
        from tinyfelt.store import Store
        store = Store.open(a.db or load_config().resolved_db_path)
    r = review_session(a.path, a.hero, solve_flop=not a.no_flop, timeout_s=a.timeout, progress=prog,
                       store=store, session_id=a.session)
    print(file=sys.stderr)
    print(f"{r.hands} hands, {r.decisions} hero decisions, total EV loss {r.total_ev_loss_bb:.1f}bb "
          f"({r.elapsed_s:.0f}s)")
    for s, st in r.stats.items():
        f = lambda v: "-" if v is None else f"{v * 100:.0f}"
        print(f"seat {s}: VPIP {f(st['vpip'])} PFR {f(st['pfr'])} 3bet {f(st['3bet'])} cbet {f(st['cbet'])} "
              f"f2cb {f(st['fold_to_cbet'])} WTSD {f(st['wtsd'])}")
    print("\nWorst postflop decisions (~ = approximate):")
    for d in r.worst:
        print("  " + fmt_dec(d))
    print("\nWorst preflop deviations:")
    for d in r.worst_preflop:
        print("  " + fmt_dec(d))
    print("\nLeaks by spot:")
    for l in r.leaks[:10]:
        print(f"  {l['spot_key']:<38} n={l['count']:<3} total {l['total_ev_loss_bb']:6.2f}bb avg {l['avg_ev_loss_bb']:.2f}bb")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(r.to_dict(), f)


if __name__ == "__main__":
    main()
