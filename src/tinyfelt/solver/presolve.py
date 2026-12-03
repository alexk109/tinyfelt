"""``tinyfelt presolve``: pre-solve heads-up flops (BTN vs BB single-raised pots and 3-bet pots) into the on-disk
flop store so the flop bot answers instantly. Flops are processed in a stratified order (any prefix is a texture
spread), so it is safe to run in the background and to interrupt; finished flops are kept and reruns skip them."""
from __future__ import annotations

import argparse
import time

from tinyfelt.ranges.charts import HU_CHART, preflop_range
from tinyfelt.ranges.range import Range, remove_cards, serialize

from . import flop as F
from .client import SolverClient

SRP_POT_CHIPS = 500       # BTN 2.5bb open + BB call
SRP_EFF = 9750
TBP_POT_CHIPS = 2000      # BB 3bets to 10bb, BTN calls
TBP_EFF = 9000


def srp_ranges() -> tuple[Range, Range]:
    """(oop = BB calling range, ip = BTN opening range) from the HU chart."""
    btn = preflop_range("BTN", "open", chart=HU_CHART)
    r3 = preflop_range("BB", "vs_open", opener="BTN", action="3bet", chart=HU_CHART)
    call = preflop_range("BB", "vs_open", opener="BTN", action="call", chart=HU_CHART)
    bb = {c: w * (1 - min(1.0, r3.get(c, 0.0))) for c, w in call.items()}
    return {c: w for c, w in bb.items() if w > 0}, btn


def tbp_ranges() -> tuple[Range, Range]:
    """(oop = BB 3-betting range, ip = BTN calling range vs the 3-bet, excluding its 4-bets)."""
    r3 = preflop_range("BB", "vs_open", opener="BTN", action="3bet", chart=HU_CHART)
    r4 = preflop_range("BTN", "vs_3bet", threebettor="BB", action="4bet", chart=HU_CHART)
    call = preflop_range("BTN", "vs_3bet", threebettor="BB", action="call", chart=HU_CHART)
    ip = {c: w * (1 - min(1.0, r4.get(c, 0.0))) for c, w in call.items()}
    return {c: w for c, w in r3.items() if w > 0}, {c: w for c, w in ip.items() if w > 0}


def fbp_ranges() -> tuple[Range, Range]:
    """(oop = BB 3-bet range that calls the 4-bet, ip = BTN 4-betting range)."""
    r3 = preflop_range("BB", "vs_open", opener="BTN", action="3bet", chart=HU_CHART)
    r4 = preflop_range("BTN", "vs_3bet", threebettor="BB", action="4bet", chart=HU_CHART)
    cl = preflop_range("BB", "vs_4bet", opener="BTN", threebettor="BB", action="call", chart=HU_CHART)
    oop = {c: w * min(1.0, cl.get(c, 0.0)) for c, w in r3.items()}
    return {c: w for c, w in oop.items() if w > 0}, {c: w for c, w in r4.items() if w > 0}


def limp_ranges() -> tuple[Range, Range]:
    """(oop = BB checking back, ip = BTN limping): approximated as the complement of each side's raising range
    (no published limp charts in the repo), so wide and weak-heavy; capped to the strongest combos by the solver cap."""
    import itertools

    from tinyfelt.ranges.range import RANKS, SUITS, norm_combo
    deck = [r + u for r in RANKS for u in SUITS]
    all_c = [norm_combo(a + b) for a, b in itertools.combinations(deck, 2)]
    btn = preflop_range("BTN", "open", chart=HU_CHART)
    r3 = preflop_range("BB", "vs_open", opener="BTN", action="3bet", chart=HU_CHART)
    ip = {c: 1 - min(1.0, btn.get(c, 0.0)) for c in all_c}
    oop = {c: 1 - min(1.0, r3.get(c, 0.0)) for c in all_c}
    return {c: w for c, w in oop.items() if w > 0}, {c: w for c, w in ip.items() if w > 0}


SPOTS = {F.SPOT: (srp_ranges, SRP_POT_CHIPS, SRP_EFF), F.SPOT_3BP: (tbp_ranges, TBP_POT_CHIPS, TBP_EFF),
         F.SPOT_SRP50: (srp_ranges, *F.SPOT_BASE[F.SPOT_SRP50]), F.SPOT_SRP25: (srp_ranges, *F.SPOT_BASE[F.SPOT_SRP25]),
         F.SPOT_3BP40: (tbp_ranges, *F.SPOT_BASE[F.SPOT_3BP40]), F.SPOT_4BP: (fbp_ranges, *F.SPOT_BASE[F.SPOT_4BP]),
         F.SPOT_LIMP: (limp_ranges, *F.SPOT_BASE[F.SPOT_LIMP])}
DEFAULT_SPOTS = f"{F.SPOT},{F.SPOT_3BP}"   # the extra families are opt-in: --spots limp_hu,4bp_hu,srp_50,srp_25,3bp_40


def presolve_request(board: str, cap: int = F.PRESOLVE_CAP, iters: int = F.PRESOLVE_ITERS,
                     expl: float = F.PRESOLVE_EXPL_PCT, spot: str = F.SPOT) -> dict:
    cards = [board[i:i + 2] for i in range(0, 6, 2)]
    rng_fn, pot, eff = SPOTS[spot]
    oop, ip = rng_fn()
    oop, ip = F.cap_range(remove_cards(oop, cards), cap, min_w=0.05), F.cap_range(remove_cards(ip, cards), cap, min_w=0.05)
    return {"board": board, "pot": pot, "eff_stack": eff, "oop_range": serialize(oop),
            "ip_range": serialize(ip), "action_path": [], "sizes": F.FLOP_SIZES, "max_iterations": iters,
            "target_exploitability_pct": expl, "dump_nodes": True, "dump_depth": F.DUMP_DEPTH}


def presolve(flops: list[str], client: SolverClient, store: F.FlopStore, timeout: float = 300.0,
             log=print, spot: str | None = None) -> int:
    """Solve each canonical flop not yet stored. Returns the number newly solved."""
    done = 0
    spot = spot or store.spot
    for i, board in enumerate(flops, 1):
        if store.has(board):
            continue
        t0 = time.time()
        out = client.solve(presolve_request(board, spot=spot), timeout=timeout)
        if out is None:
            log(f"[{spot} {i}/{len(flops)}] {board}: failed/timeout")
            continue
        store.put(board, {"nodes": out["nodes"], "exploitability_pct": out.get("exploitability_pct")})
        done += 1
        log(f"[{spot} {i}/{len(flops)}] {board}: {time.time() - t0:.0f}s expl {out.get('exploitability_pct', 0):.1f}%")
    return done


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="tinyfelt presolve", description=__doc__)
    ap.add_argument("--count", type=int, default=100, help="number of flops per spot, stratified (0 = all 1755)")
    ap.add_argument("--spots", default=DEFAULT_SPOTS, help="comma list of: " + ", ".join(SPOTS))
    ap.add_argument("--cache-dir", default="<default>", help="default: <tinyfelt home>/solver_cache")
    ap.add_argument("--solver-path", default=None)
    ap.add_argument("--timeout", type=float, default=300.0)
    ap.add_argument("--threads", type=int, default=0, help="solver threads (0 = all cores)")
    ap.add_argument("--max-mb", type=float, default=0, help="evict least-recently-used cache files above this size")
    a = ap.parse_args(argv)
    from tinyfelt.config import load_config
    binary = a.solver_path or load_config().solver_path or None
    client = SolverClient(binary=binary, cache_dir=None, threads=a.threads)  # bundles go to the flop store only
    spots = [s for s in a.spots.split(",") if s]
    stores = {s: F.FlopStore(a.cache_dir, s, a.max_mb, evict_library=True) for s in spots}
    order = F.priority_order()
    flops = order[:a.count] if a.count else order
    n = 0
    for board in flops:  # interleave spots so an interrupted run covers both evenly
        for s in spots:
            if not stores[s].has(board):
                n += presolve([board], client, stores[s], a.timeout, spot=s)
    for s in spots:
        print(f"{s}: {sum(stores[s].has(f) for f in flops)}/{len(flops)} stored in {a.cache_dir}/presolved/{s}")
    print(f"presolved {n} new flops")


if __name__ == "__main__":
    main()
