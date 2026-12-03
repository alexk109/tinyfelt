"""``tinyfelt bench hu-accuracy``: expected EV loss of the HU solver policy against a finer reference solve, on a
fixed set of decision nodes, for several solver configurations.

Nodes are collected once (``--nodes FILE``; played with heuristic bots on scripted HU pot types, every postflop
decision of the first player) and reused, so configurations are compared on identical spots. The loss of a
configuration at a node is the expected loss of its *mixed* strategy for the actual hand: sum_a p(a) * (EV_best -
EV_a) in the reference tree (actions mapped by nearest size), i.e. no sampling noise."""
from __future__ import annotations

import argparse
import json
import random
import time
from pathlib import Path
from typing import Any

from tinyfelt.engine.hand import Action

BB = 100
PICK = {"flop": 0.35, "turn": 0.6, "river": 0.8}


def collect_nodes(n_hands: int, seed: int, streets: tuple[str, ...] = ("flop", "turn", "river"),
                  per_hand: int = 3) -> list[dict[str, Any]]:
    """Nodes (request + ranges + hole) from scripted-pot HU hands played by heuristic bots."""
    from tinyfelt.bench.core import make_bot
    from tinyfelt.bench.hu_coverage import DEPTHS, SCRIPTS, scripted_action
    from tinyfelt.bots.base import build_context
    from tinyfelt.engine.hand import HandEngine
    from tinyfelt.ranges.range import norm_combo
    from tinyfelt.solver.spot import spot_with_meta
    nodes: list[dict[str, Any]] = []
    for h in range(n_hands):
        rng = random.Random(seed * 7919 + h)
        stack = int(rng.choice(DEPTHS) * BB)
        pt = rng.choice(list(SCRIPTS))
        script = SCRIPTS[pt]
        bots = [make_bot(rng.choice(["rec", "reg", "pro"]), seed * 31 + h * 2 + i) for i in range(2)]
        eng = HandEngine([stack] * 2, h % 2, seed * 100003 + h, bb=BB, sb=BB // 2, names=["a", "b"])
        step, taken = 0, 0
        while not eng.is_over:
            seat = eng.to_act
            if eng.street == "preflop" and step < len(script):
                k, to = script[step]
                step += 1
                eng.act(scripted_action(eng, k, to), {"src": "script"})
                continue
            ctx = build_context(eng, seat)
            if eng.street in streets and taken < per_hand and rng.random() < PICK[eng.street]:
                sp = spot_with_meta(eng, seat, None)
                if sp is not None:
                    req, meta = sp
                    nodes.append({"street": eng.street, "pot_type": pt, "stack": stack, "pot": eng.pot,
                                  "to_call": eng.legal().call_amount, "hole": norm_combo("".join(eng.hole(seat))),
                                  "req": req, "hero_range": meta["hero_range"], "villain_range": meta["villain_range"],
                                  "hero_oop": meta["hero"] == meta["oop"], "preflop_raises": sum(
                                      1 for a in eng.action_log["preflop"] if a.kind == "raise")})
                    taken += 1
            action, info = bots[seat].decide(ctx)
            eng.act(action, info)
    return nodes


def to_action(name: str, pot: int) -> Action:
    from tinyfelt.bots.solver_policy import parse_action
    kind, amt = parse_action(name)
    if kind in ("fold", "check", "call"):
        return Action(kind)
    return Action("raise", amt)


def expected_loss(names: list[str], probs: list[float], ref_names: list[str], ref_evs: list[float],
                  pot: int, to_call: int) -> float | None:
    """sum_a p(a) * (max EV - EV of the reference action nearest to a), chips."""
    from tinyfelt.review.core import _map_action
    tot = sum(probs) or 1.0
    best, loss = max(ref_evs), 0.0
    for n, p in zip(names, probs):
        m = _map_action(ref_names, to_action(n, pot), pot, to_call)
        if m is None:
            return None
        loss += (p / tot) * (best - ref_evs[m[0]])
    return max(0.0, loss)


def clean_mix(strat: list[float], evs: list[float] | None, pot: int, gap: float) -> list[float]:
    from tinyfelt.bots.solver_policy import clean_mix as cm
    return cm([max(0.0, float(p)) for p in strat], evs, pot, gap)


def solve_row(client: Any, req: dict[str, Any], hole: str) -> tuple[list[str], dict[str, Any]] | None:
    from tinyfelt.ranges.range import norm_combo
    out = client.solve(req, timeout=req.get("_timeout", 200.0)) if "_timeout" not in req else None
    if out is None:
        return None
    hands = out.get("hands", {})
    row = hands.get(hole) or next((v for k, v in hands.items() if norm_combo(k) == hole), None)
    return None if row is None else (out["actions"], row)


def run_config(client: Any, node: dict[str, Any], cfg: dict[str, Any], libclient: Any = None) -> tuple[list[str], list[float], float] | None:
    """(action names, mixed strategy, seconds) the configuration plays at `node`."""
    from tinyfelt.solver import flop as F
    req, hole = dict(node["req"]), node["hole"]
    t0 = time.perf_counter()
    if cfg.get("lib"):   # the presolved library only (None when it has no row for this hand/spot)
        if node["street"] != "flop":
            return None
        from tinyfelt.bots.solver_policy import SolverPolicy
        pol = SolverPolicy(libclient or client, flop=True, seed=1)
        pol.flop_live = cfg["lib"] == "exact"
        b = req["board"]
        nd, row, _src, _note, _miss = pol._presolved([b[0:2], b[2:4], b[4:6]], node["preflop_raises"], req, hole)
        if row is None:
            return None
        return nd["actions"], [max(0.0, float(p)) for p in row["strategy"]], time.perf_counter() - t0
    if node["street"] == "flop":
        lreq = F.flop_request(req, node["hero_range"], node["villain_range"], node["hero_oop"], hole,
                              cap=cfg["cap"], iters=cfg["iters"], expl_pct=cfg["expl"],
                              time_limit_ms=int(cfg["budget"] * 800), with_ev=cfg.get("clean", 0) > 0)
        out = client.solve(lreq, timeout=cfg["budget"] + 5)
        if out is None:
            return None
        nd = F.walk(out, req["action_path"])
        row = nd["hands"].get(hole) if nd else None
        if row is None:
            return None
        names, strat = nd["actions"], clean_mix(row["strategy"], row.get("ev"), node["pot"], cfg.get("clean", 0))
    else:
        req["max_iterations"] = cfg["turn_iters"] if node["street"] == "turn" else cfg["river_iters"]
        req["target_exploitability_pct"] = cfg["expl_tr"]
        req["time_limit_ms"] = int(cfg["budget"] * 800)
        out = client.solve(req, timeout=cfg["budget"] + 5)
        if out is None:
            return None
        row = out["hands"].get(hole)
        if row is None:
            return None
        names, strat = out["actions"], clean_mix(row["strategy"], row.get("ev"), node["pot"], cfg.get("clean", 0))
    return names, [max(0.0, float(p)) for p in strat], time.perf_counter() - t0


CONFIGS = {
    "library": dict(lib="exact"),
    "library-sub": dict(lib="sub"),
    "current": dict(cap=120, iters=45, expl=3.0, turn_iters=150, river_iters=400, expl_tr=0.5, budget=30.0),
    "flop-long": dict(cap=120, iters=400, expl=1.0, turn_iters=150, river_iters=400, expl_tr=0.5, budget=30.0),
    "flop-cap200": dict(cap=200, iters=400, expl=1.0, turn_iters=150, river_iters=400, expl_tr=0.5, budget=30.0),
    "clean": dict(cap=120, iters=45, expl=3.0, turn_iters=150, river_iters=400, expl_tr=0.5, budget=30.0, clean=3.0),
    "clean1": dict(cap=120, iters=45, expl=3.0, turn_iters=150, river_iters=400, expl_tr=0.5, budget=30.0, clean=1.0),
    "tr-long": dict(cap=120, iters=45, expl=3.0, turn_iters=600, river_iters=1000, expl_tr=0.2, budget=30.0),
    "all-long": dict(cap=200, iters=400, expl=1.0, turn_iters=600, river_iters=1000, expl_tr=0.2, budget=30.0),
}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="tinyfelt bench hu-accuracy", description=__doc__)
    ap.add_argument("--nodes", required=True, help="JSON file of nodes (created when missing)")
    ap.add_argument("--collect", type=int, default=60, help="hands to play when creating the nodes file")
    ap.add_argument("--configs", default=",".join(CONFIGS))
    ap.add_argument("--street", default="flop,turn,river")
    ap.add_argument("--limit", type=int, default=0, help="use only the first N nodes per street")
    ap.add_argument("--threads", type=int, default=0)
    ap.add_argument("--solver-path", default=None)
    ap.add_argument("--ref-cache", default=None, help="dir caching reference solves (default: none)")
    ap.add_argument("--seed", type=int, default=5)
    a = ap.parse_args(argv)
    from tinyfelt.solver.client import SolverClient
    from tinyfelt.bench.hu_coverage import FineGrader
    p = Path(a.nodes)
    if not p.exists():
        p.write_text(json.dumps(collect_nodes(a.collect, a.seed)), encoding="utf-8")
    nodes = json.loads(p.read_text(encoding="utf-8"))
    streets = a.street.split(",")
    nodes = [n for n in nodes if n["street"] in streets]
    if a.limit:
        seen: dict[str, int] = {}
        keep = []
        for n in nodes:
            seen[n["street"]] = seen.get(n["street"], 0) + 1
            if seen[n["street"]] <= a.limit:
                keep.append(n)
        nodes = keep
    ref = SolverClient(binary=a.solver_path, cache_dir=a.ref_cache, threads=a.threads, timeout_s=300)
    live = SolverClient(binary=a.solver_path, cache_dir=None, threads=a.threads)
    libc = SolverClient(binary=a.solver_path, cache_dir="<default>", threads=a.threads)
    fg = FineGrader(ref, timeout=300.0)
    names = a.configs.split(",")
    tab: dict[str, dict[str, list[float]]] = {c: {} for c in names}
    secs: dict[str, dict[str, list[float]]] = {c: {} for c in names}
    for i, nd in enumerate(nodes):
        req = nd["req"]
        fine_req = fg_request(nd, fg)
        t0 = time.time()
        out = ref.solve(fine_req, timeout=300.0)
        if out is None:
            print(f"node {i}: reference timeout")
            continue
        from tinyfelt.ranges.range import norm_combo
        row = out["hands"].get(nd["hole"]) or next((v for k, v in out["hands"].items() if norm_combo(k) == nd["hole"]), None)
        if row is None or row.get("ev") is None:
            continue
        evs = [float(e) for e in row["ev"]]
        line = f"node {i} {nd['street']} {nd['pot_type']} {nd['stack'] // BB}bb ref {time.time() - t0:.0f}s:"
        for c in names:
            r = run_config(live, nd, CONFIGS[c], libc)
            if r is None:
                line += f" {c}=FAIL"
                continue
            nms, probs, dt = r
            loss = expected_loss(nms, probs, out["actions"], evs, nd["pot"], nd["to_call"])
            if loss is None:
                line += f" {c}=unmapped"
                continue
            tab[c].setdefault(nd["street"], []).append(loss / BB)
            secs[c].setdefault(nd["street"], []).append(dt)
            line += f" {c}={loss / BB:.3f}bb/{dt:.1f}s"
        print(line, flush=True)
    print("\nmean expected loss (bb per decision) / mean seconds, by street")
    for c in names:
        parts = []
        for st in streets:
            v, t = tab[c].get(st, []), secs[c].get(st, [])
            if v:
                parts.append(f"{st} {sum(v) / len(v):.3f}bb ({sum(t) / len(t):.1f}s, n={len(v)})")
        print(f"  {c:12s} " + "  ".join(parts))


def fg_request(nd: dict[str, Any], fg: Any) -> dict[str, Any]:
    from .hu_coverage import fine_request
    return fine_request(nd["req"], nd["hero_range"], nd["villain_range"], nd["hero_oop"], nd["hole"], nd["street"])


if __name__ == "__main__":
    main()
