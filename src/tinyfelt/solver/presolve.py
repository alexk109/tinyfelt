"""``tinyfelt presolve``: pre-solve representative heads-up flops (single-raised pot, BTN open vs BB call)
into the on-disk flop store so the flop bot answers instantly. Safe to run in the background and to
interrupt (finished flops are kept; reruns skip them)."""
from __future__ import annotations

import argparse
import time

from tinyfelt.ranges.charts import HU_CHART, preflop_range
from tinyfelt.ranges.range import Range, remove_cards, serialize

from . import flop as F
from .client import SolverClient

SRP_POT_CHIPS = 500       # BTN 2.5bb open + BB call
SRP_EFF = 9750


def srp_ranges() -> tuple[Range, Range]:
    """(oop = BB calling range, ip = BTN opening range) from the HU chart."""
    btn = preflop_range("BTN", "open", chart=HU_CHART)
    r3 = preflop_range("BB", "vs_open", opener="BTN", action="3bet", chart=HU_CHART)
    call = preflop_range("BB", "vs_open", opener="BTN", action="call", chart=HU_CHART)
    bb = {c: w * (1 - min(1.0, r3.get(c, 0.0))) for c, w in call.items()}
    return {c: w for c, w in bb.items() if w > 0}, btn


def presolve_request(board: str, cap: int = F.PRESOLVE_CAP, iters: int = F.PRESOLVE_ITERS,
                     expl: float = F.PRESOLVE_EXPL_PCT) -> dict:
    cards = [board[i:i + 2] for i in range(0, 6, 2)]
    oop, ip = srp_ranges()
    oop, ip = F.cap_range(remove_cards(oop, cards), cap, min_w=0.05), F.cap_range(remove_cards(ip, cards), cap, min_w=0.05)
    return {"board": board, "pot": SRP_POT_CHIPS, "eff_stack": SRP_EFF, "oop_range": serialize(oop),
            "ip_range": serialize(ip), "action_path": [], "sizes": F.FLOP_SIZES, "max_iterations": iters,
            "target_exploitability_pct": expl, "dump_nodes": True, "dump_depth": F.DUMP_DEPTH}


def presolve(flops: list[str], client: SolverClient, store: F.FlopStore, timeout: float = 300.0,
             log=print) -> int:
    """Solve each canonical flop not yet stored. Returns the number newly solved."""
    done = 0
    for i, board in enumerate(flops, 1):
        if store.has(board):
            continue
        t0 = time.time()
        out = client.solve(presolve_request(board), timeout=timeout)
        if out is None:
            log(f"[{i}/{len(flops)}] {board}: failed/timeout")
            continue
        store.put(board, {"nodes": out["nodes"], "exploitability_pct": out.get("exploitability_pct")})
        done += 1
        log(f"[{i}/{len(flops)}] {board}: {time.time() - t0:.0f}s expl {out.get('exploitability_pct', 0):.1f}%")
    return done


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="tinyfelt presolve", description=__doc__)
    ap.add_argument("--count", type=int, default=100, help="number of representative flops")
    ap.add_argument("--cache-dir", default=".solver_cache")
    ap.add_argument("--solver-path", default=None)
    ap.add_argument("--timeout", type=float, default=300.0)
    ap.add_argument("--threads", type=int, default=0, help="solver threads (0 = all cores)")
    a = ap.parse_args(argv)
    from tinyfelt.config import load_config
    binary = a.solver_path or load_config().solver_path or None
    client = SolverClient(binary=binary, cache_dir=None, threads=a.threads)  # bundles go to the flop store only
    store = F.FlopStore(a.cache_dir)
    flops = F.representative_flops(a.count)
    n = presolve(flops, client, store, a.timeout)
    print(f"presolved {n} new flops ({sum(store.has(f) for f in flops)}/{len(flops)} stored) in {a.cache_dir}/presolved")


if __name__ == "__main__":
    main()
