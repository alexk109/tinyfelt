"""``tinyfelt bench spots``: paired decision-quality benchmark.

Record a bank of heads-up hands (bot X vs a reference), then replay the *recorded* actions while letting any
variant bot re-decide at every postflop node of X. Each re-decision is graded against the solver (same Grader
as ``bench exploit``; solves are cached, so later variants are cheap). Because every variant faces exactly the
same nodes, differences in mean EV loss are paired and far tighter than independent graded runs."""
from __future__ import annotations

import argparse
import json
import math
import os
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from tinyfelt.bots.base import build_context
from tinyfelt.bots.range_tracker import RangeTracker, get_tracker
from tinyfelt.engine.hand import Action, HandEngine

from .core import BB, STACK, deal_seed, make_bot

_G: dict[str, Any] = {}


def _record_chunk(task: tuple) -> list[dict[str, Any]]:
    x, ref, base_seed, a, b = task
    out = []
    for d in range(a, b):
        seed = deal_seed(base_seed, d)
        for xs in (0, 1):
            bots = [None, None]
            bots[xs], bots[1 - xs] = make_bot(x, seed * 31 + xs), make_bot(ref, seed * 37 + 1 - xs)
            eng = HandEngine([STACK] * 2, 0, seed, bb=BB, sb=BB // 2, names=["x", "r"])
            acts: list[list[Any]] = []
            nodes: list[int] = []
            while not eng.is_over:
                seat = eng.to_act
                ctx = build_context(eng, seat)
                try:
                    act, info = bots[seat].decide(ctx)
                    if seat == xs and eng.street != "preflop":
                        nodes.append(len(acts))
                    eng.act(act, info)
                except ValueError:
                    act = Action("check") if ctx.legal.can_check else Action("fold")
                    eng.act(act, {"src": "fallback"})
                acts.append([act.kind, act.amount])
            if nodes:
                out.append({"seed": seed, "xs": xs, "acts": acts, "nodes": nodes})
    return out


def _grade_chunk(task: tuple) -> tuple[list[dict[str, Any]], dict[str, int], float]:
    variant, hands, solver, cache, threads, turn_iters, streets, only = task
    from collections import defaultdict as dd

    from .exploit import Grader
    if "grader" not in _G:
        from tinyfelt.solver.client import SolverClient
        client = SolverClient(binary=solver or None, cache_dir=cache, threads=threads, timeout_s=25.0)
        _G["grader"] = Grader(client, turn_iters, 25.0)
    grader = _G["grader"]
    grader.skips = dd(int)
    recs: list[dict[str, Any]] = []
    think = 0.0
    for hi, h in hands:
        eng = HandEngine([STACK] * 2, 0, h["seed"], bb=BB, sb=BB // 2, names=["x", "r"])
        bot = make_bot(variant, h["seed"] * 31 + h["xs"])
        ref_chart = os.environ.get("TINYFELT_GRADE_CHART")  # grade against ranges tracked with another chart (diagnosis)
        bot_tr = get_tracker(eng)
        ref_tr = RangeTracker(eng.positions, ref_chart) if ref_chart else bot_tr
        nodes = set(h["nodes"])
        for i, (kind, amt) in enumerate(h["acts"]):
            if i in nodes:
                seat = eng.to_act
                ctx = build_context(eng, seat)
                t0 = time.perf_counter()
                try:
                    act, info = bot.decide(ctx)
                except ValueError:
                    act, info = Action("check") if ctx.legal.can_check else Action("fold"), {}
                think += time.perf_counter() - t0
                ok = eng.street in streets and (only is None or (hi, i) in only)
                eng.range_tracker = ref_tr
                try:
                    r = grader.grade(eng, seat, act, info) if ok else None
                finally:
                    eng.range_tracker = bot_tr
                if r is not None:
                    pf = eng.action_log["preflop"]
                    r["pos"] = "BTN" if seat == 0 else "BB"
                    r["pf_raises"] = sum(1 for a in pf if a.kind == "raise")
                    r["pot_bb"] = round(eng.pot / BB, 1)
                    r["opp"] = h.get("opp", "")
                    r["_hand"] = hi
                    r["_node"] = i
                    r["think"] = bool(info.get("overrode"))
                    r["ov"] = (str(info.get("overrode")) + ">" + str(info.get("why"))) if info.get("overrode") else ""
                    r["act"] = act.kind
                    recs.append(r)
            eng.act(Action(kind, amt), {"src": "replay"})
    return recs, dict(grader.skips), think


def grade_variant(variant: str, bank: list[dict[str, Any]], workers: int, solver: str, cache: str, threads: int,
                  turn_iters: int = 120, streets: str = "flop,turn,river",
                  only: set | None = None) -> tuple[list[dict[str, Any]], float]:
    idx = list(enumerate(bank))
    chunks = [idx[i::workers * 3] for i in range(workers * 3)]
    recs: list[dict[str, Any]] = []
    think = 0.0
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for r, _sk, t in ex.map(_grade_chunk, [(variant, c, solver, cache, threads, turn_iters, streets, only) for c in chunks if c]):
            recs += r
            think += t
    return recs, think


def summarize(recs: list[dict[str, Any]], n_hands: int) -> dict[str, float]:
    from .exploit import loss_ci
    m, ci = loss_ci(recs)
    return {"decisions": len(recs), "mean": m, "ci": ci, "bb100": 100 * sum(r["loss_bb"] for r in recs) / max(1, n_hands)}


def paired(a: list[dict[str, Any]], b: list[dict[str, Any]], n_hands: int) -> tuple[float, float]:
    """bb/100 of (b - a) on common nodes with a hand-clustered 95% CI."""
    da = {(r["_hand"], r["_node"]): r["loss_bb"] for r in a}
    by: dict[int, float] = defaultdict(float)
    for r in b:
        k = (r["_hand"], r["_node"])
        if k in da:
            by[r["_hand"]] += r["loss_bb"] - da[k]
    vals = [by.get(i, 0.0) for i in range(n_hands)]
    mean = sum(vals) / n_hands
    var = sum((v - mean) ** 2 for v in vals) / max(1, n_hands - 1)
    return 100 * mean, 100 * 1.96 * math.sqrt(var / n_hands)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="tinyfelt bench spots")
    ap.add_argument("variants", nargs="*", help="bot levels to grade on the bank (first = baseline), e.g. gto gto+think60")
    ap.add_argument("--bank", default="spots_bank.json")
    ap.add_argument("--record", default=None, metavar="X", help="record a new bank from bot X first")
    ap.add_argument("--ref", default="reg")
    ap.add_argument("--deals", type=int, default=400, help="deals to record (2 hands each)")
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--solver-threads", type=int, default=1)
    ap.add_argument("--solver-path", default=None)
    ap.add_argument("--cache-dir", default="<default>")
    ap.add_argument("--limit", type=int, default=0, help="use only the first N banked hands")
    ap.add_argument("--save", default="", help="directory to dump per-node records of every variant")
    ap.add_argument("--only", default="", help="records JSON (from --save): grade only the nodes it contains")
    ap.add_argument("--streets", default="flop,turn,river", help="graded streets (flop live solves are slow)")
    ap.add_argument("--turn-iters", type=int, default=120)
    a = ap.parse_args(argv)
    bankp = Path(a.bank)
    if a.record:
        chunks = [(a.record, a.ref, a.seed, i, min(a.deals, i + 5)) for i in range(0, a.deals, 5)]
        with ProcessPoolExecutor(a.workers) as ex:
            bank = [h for part in ex.map(_record_chunk, chunks) for h in part]
        bankp.write_text(json.dumps(bank), encoding="utf-8")
        print(f"recorded {len(bank)} hands, {sum(len(h['nodes']) for h in bank)} X postflop nodes -> {bankp}")
    bank = json.loads(bankp.read_text(encoding="utf-8"))
    if a.limit:
        bank = bank[:a.limit]
    solver = a.solver_path or ""
    if not solver:
        from tinyfelt.config import load_config
        solver = load_config().solver_path or ""
    only = {(r["_hand"], r["_node"]) for r in json.loads(Path(a.only).read_text(encoding="utf-8"))} if a.only else None
    base: list[dict[str, Any]] | None = None
    for v in a.variants:
        t0 = time.time()
        recs, think = grade_variant(v, bank, a.workers, solver, a.cache_dir, a.solver_threads, a.turn_iters, a.streets, only)
        if a.save:
            Path(a.save).mkdir(parents=True, exist_ok=True)
            (Path(a.save) / (v.replace("+", "_") + ".json")).write_text(json.dumps(recs), encoding="utf-8")
        s = summarize(recs, len(bank))
        line = (f"{v:22s} loss {s['bb100']:6.1f} bb/100  ({s['mean']:.3f}+-{s['ci']:.3f} bb/dec, {s['decisions']} dec, "
                f"think {1000 * think / max(1, s['decisions']):.0f} ms/dec, {time.time() - t0:.0f}s)")
        if base is not None:
            d, ci = paired(base, recs, len(bank))
            line += f"   paired vs {a.variants[0]}: {d:+.1f} +- {ci:.1f} bb/100"
        else:
            base = recs
        print(line, flush=True)
        by_act: dict[str, float] = defaultdict(float)
        for r in recs:
            by_act[r["atype"]] += r["loss_bb"]
        print("   by action bb/100: " + "  ".join(f"{k} {100 * x / len(bank):.1f}" for k, x in sorted(by_act.items())))


if __name__ == "__main__":
    main()
