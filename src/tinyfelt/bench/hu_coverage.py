"""``tinyfelt bench hu-coverage``: how often does the solver-ON bot answer a heads-up postflop decision with a real
solve (presolved library / cache / live) rather than a heuristic fallback, how long does it take, and (optionally)
how much EV does it lose against a finer reference solve.

Decisions are the solver-ON bot's own postflop decisions in pots that are heads-up at that point: HU mode and 2-way
pots at 6-max. Opponents are non-solver bots of mixed levels, so bet sizes are the realistic off-tree ones."""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import statistics
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from tinyfelt.bots.base import build_context
from tinyfelt.engine.hand import Action, HandEngine

BB = 100
DEPTHS = [20, 30, 40, 60, 80, 100, 100, 100, 125, 150]   # bb, weighted to 100
OPP_LEVELS = ["fish", "rec", "reg", "reg", "pro"]


def pot_type(preflop_raises: int) -> str:
    return {0: "limped", 1: "srp", 2: "3bet"}.get(preflop_raises, "4bet+")


def depth_bucket(bb: float) -> str:
    return "<=25bb" if bb <= 25 else "26-50bb" if bb <= 50 else "51-90bb" if bb <= 90 else "91-110bb" if bb <= 110 else ">110bb"


def classify(info: dict[str, Any] | None) -> tuple[str, str]:
    """(status, detail): status solved | fallback | heur; detail = source (library/cache/live/approx) or reason."""
    info = info or {}
    if info.get("src") == "solver":
        if "flop" in info:
            f = str(info["flop"])
            return "solved", {"presolved": "library", "presolved-approx": "approx"}.get(f, "live")
        return "solved", "cache" if info.get("cached") else "live"
    if info.get("fallback"):
        return "fallback", str(info.get("fallback_reason") or info["fallback"]).split(":")[0]
    return "heur", "heur"


def off_tree_frac(info: dict[str, Any] | None) -> float | None:
    """Relative size error of the last opponent bet/raise vs the tree size it was mapped to (None = no bet)."""
    if not info:
        return None
    if "off_tree" in info:
        return info["off_tree"]
    req, mp = info.get("request_path") or [], info.get("mapped_path") or []
    for r, m in zip(reversed(req), reversed(mp)):
        if ":" in r and "(" in m:
            a, b = int(r.split(":")[1]), int(m.split("(")[1].rstrip(")"))
            return abs(a - b) / max(a, 1)
    return None


SCRIPTS: dict[str, list[tuple[str, int]]] = {   # forced HU preflop lines: (kind, raise-to chips)
    "limped": [("call", 0), ("check", 0)],
    "srp": [("raise", 250), ("call", 0)],
    "3bet": [("raise", 250), ("raise", 900), ("call", 0)],
    "4bet+": [("raise", 250), ("raise", 900), ("raise", 2200), ("call", 0)],
}


def scripted_action(eng: HandEngine, kind: str, to: int) -> Action:
    from tinyfelt.bots.base import clamp_raise
    lg = eng.legal()
    if kind == "raise":
        a = clamp_raise(lg, to)
        if a is not None:
            return a
    if kind == "check" and lg.can_check:
        return Action("check")
    return Action("call") if lg.call_amount > 0 else Action("check")


def play_hand(bot: Any, opps: list[Any], seed: int, n: int, x_seat: int, stack: int, recs: list[dict[str, Any]],
              tier: str, grader: Any = None, script: list[tuple[str, int]] | None = None) -> None:
    bots: list[Any] = [None] * n
    bots[x_seat] = bot
    it = iter(opps)
    for s in range(n):
        if s != x_seat:
            bots[s] = next(it)
    eng = HandEngine([stack] * n, seed % n, seed, bb=BB, sb=BB // 2, names=[b.profile.name for b in bots])
    step = 0
    while not eng.is_over:
        seat = eng.to_act
        if script and eng.street == "preflop" and step < len(script):
            kind, to = script[step]
            step += 1
            eng.act(scripted_action(eng, kind, to), {"src": "script"})
            continue
        ctx = build_context(eng, seat)
        try:
            t0 = time.perf_counter()
            action, info = bots[seat].decide(ctx)
            dt = time.perf_counter() - t0
            if seat == x_seat and eng.street != "preflop" and len(ctx.opponents) == 1:
                status, detail = classify(info)
                nr = sum(1 for a in eng.action_log["preflop"] if a.kind == "raise")
                r = {"street": eng.street, "pot": pot_type(nr), "depth": depth_bucket(stack / BB),
                     "mode": "hu" if n == 2 else "6max", "tier": tier, "ms": dt * 1000, "status": status,
                     "detail": detail, "off": off_tree_frac(info), "facing": ctx.to_call > 0,
                     "miss": (info or {}).get("flop_miss"), "pot_chips": eng.pot, "stack": stack,
                     "hand": seed, "act": action.kind}
                if grader is not None and status == "solved":
                    g = grader.grade(eng, seat, action, info)
                    if g is not None:
                        r["loss_bb"], r["pot_bb"] = g["loss_bb"], eng.pot / BB
                recs.append(r)
            eng.act(action, info)
        except ValueError:
            lg = ctx.legal
            eng.act(Action("check") if lg.can_check else Action("fold"), {"src": "fallback"})


_W: dict[str, Any] = {}


def _chunk(task: tuple) -> list[dict[str, Any]]:
    tier, base_seed, a, b, mode, threads, cache, solver, graded, level, forced = task
    from tinyfelt.bench.core import level_profile
    from tinyfelt.bots.bot import Bot
    from tinyfelt.bots.solver_policy import make_solver_bot
    from tinyfelt.perf import get_perf
    from tinyfelt.solver.client import SolverClient
    if "client" not in _W:
        _W["client"] = SolverClient(binary=solver or None, cache_dir=cache, threads=threads)
    client = _W["client"]
    if graded and "grader" not in _W:
        _W["grader"] = FineGrader(SolverClient(binary=solver or None, cache_dir=None, threads=threads))
    pf = get_perf(tier)
    out: list[dict[str, Any]] = []
    for d in range(a, b):
        seed = base_seed * 1_000_003 + d
        rng = random.Random(seed)
        n = 2 if mode == "hu" else rng.choice([3, 4, 5, 6, 6, 6])
        stack = int(rng.choice(DEPTHS) * BB)
        x = make_solver_bot(level_profile(level), seed, client=client, flop=True, perf=pf)
        x.apply_perf(pf)
        opps = [Bot(level_profile(rng.choice(OPP_LEVELS)), seed * 31 + k) for k in range(n - 1)]
        script = SCRIPTS[rng.choice(list(SCRIPTS))] if n == 2 and rng.random() < forced else None
        play_hand(x, opps, seed, n, rng.randrange(n), stack, out, tier, _W.get("grader") if graded else None, script)
    return out


FINE_FLOP = {"flop": {"bet": "33%,75%", "raise": "3x"}, "turn": {"bet": "66%", "raise": "a"},
             "river": {"bet": "75%", "raise": "a"}}
FINE_TR = {"turn": {"turn": {"bet": "33%,66%,100%", "raise": "2.5x,a"}, "river": {"bet": "50%,100%,a", "raise": "2.5x,a"}},
           "river": {"river": {"bet": "33%,66%,100%,a", "raise": "2.5x,a"}}}


def fine_flop_sizes(req: dict[str, Any]) -> dict[str, Any]:
    from tinyfelt.solver.sizes import extended
    ext = extended(req.get("action_path") or [], req["pot"], req["eff_stack"], "flop", FINE_FLOP["flop"])
    return {**FINE_FLOP, "flop": ext or FINE_FLOP["flop"]}


def fine_tr_sizes(req: dict[str, Any], street: str) -> dict[str, Any]:
    from tinyfelt.solver.sizes import extended
    sz = {k: dict(v) for k, v in FINE_TR[street].items()}
    ext = extended(req.get("action_path") or [], req["pot"], req["eff_stack"], street, sz[street])
    if ext:
        sz[street] = ext
    return sz


def fine_request(req: dict[str, Any], hero_range: dict[str, float], villain_range: dict[str, float], hero_oop: bool,
                 hole: str, street: str) -> dict[str, Any]:
    """Reference request: more iterations, a tighter target, more bet sizes (plus the opponent's actual sizes);
    flop ranges capped at 160 combos (uncapped on turn/river)."""
    from tinyfelt.ranges.range import serialize
    from tinyfelt.solver import flop as F
    if street == "flop":
        h = F.cap_range(hero_range, 160, [hole], 0.03)
        v = F.cap_range(villain_range, 160, None, 0.03)
        oop, ip = (h, v) if hero_oop else (v, h)
        return {**req, "oop_range": serialize(oop), "ip_range": serialize(ip), "max_iterations": 100,
                "target_exploitability_pct": 1.0, "sizes": fine_flop_sizes(req)}
    return {**req, "max_iterations": 600 if street == "turn" else 1000, "target_exploitability_pct": 0.2,
            "sizes": fine_tr_sizes(req, street)}


class FineGrader:
    """EV loss of the bot's action vs a finer reference solve of the same node (turn/river: more iterations,
    uncapped ranges, 3+ bet sizes; flop: capped 250 combos, 2 sizes, more iterations)."""

    def __init__(self, client: Any, timeout: float = 150.0) -> None:
        self.client, self.timeout = client, timeout

    def fine_request(self, eng: HandEngine, seat: int) -> tuple[dict[str, Any], str] | None:
        from tinyfelt.ranges.range import norm_combo
        from tinyfelt.solver.spot import spot_with_meta
        sp = spot_with_meta(eng, seat, None)
        if sp is None:
            return None
        req, meta = sp
        hole = norm_combo("".join(eng.hole(seat)))
        return fine_request(req, meta["hero_range"], meta["villain_range"], meta["hero"] == meta["oop"], hole,
                            eng.street), hole

    def grade(self, eng: HandEngine, seat: int, act: Action, info: dict[str, Any]) -> dict[str, Any] | None:
        from tinyfelt.bench.exploit import ev_loss_chips
        from tinyfelt.ranges.range import norm_combo
        fr = self.fine_request(eng, seat)
        if fr is None:
            return None
        fine, hole = fr
        out = self.client.solve(fine, timeout=self.timeout)
        if out is None:
            return None
        hands = out.get("hands", {})
        row = hands.get(hole) or next((x for k, x in hands.items() if norm_combo(k) == hole), None)
        if row is None or row.get("ev") is None:
            return None
        res = ev_loss_chips(out["actions"], [float(e) for e in row["ev"]], act, eng.pot, eng.legal().call_amount)
        return None if res is None else {"loss_bb": res[0] / eng.bb}


# ------------------------------------------------------------------ aggregation (pure)
def pct(a: int, b: int) -> float:
    return round(100.0 * a / b, 1) if b else 0.0


def quantile(xs: list[float], q: float) -> float:
    if not xs:
        return 0.0
    s = sorted(xs)
    return s[min(len(s) - 1, int(q * len(s)))]


def summarize(recs: list[dict[str, Any]], hands: dict[str, int] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"n": len(recs)}
    solved = [r for r in recs if r["status"] == "solved"]
    out["solved_pct"] = pct(len(solved), len(recs))
    out["sources"] = {k: pct(sum(1 for r in solved if r["detail"] == k), len(recs))
                      for k in ("library", "cache", "live", "approx")}
    reasons: dict[str, int] = {}
    for r in recs:
        if r["status"] != "solved":
            reasons[r["detail"]] = reasons.get(r["detail"], 0) + 1
    out["fallback_reasons"] = {k: pct(v, len(recs)) for k, v in sorted(reasons.items(), key=lambda kv: -kv[1])}
    for dim in ("street", "pot", "depth", "mode"):
        g: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in recs:
            g[r[dim]].append(r)
        out[f"by_{dim}"] = {k: {"n": len(v), "solved_pct": pct(sum(1 for r in v if r["status"] == "solved"), len(v))}
                            for k, v in sorted(g.items())}
    fl = [r for r in recs if r["street"] == "flop"]
    miss: dict[str, int] = {}
    for r in fl:
        if r["detail"] != "library":
            miss[r.get("miss") or r["detail"]] = miss.get(r.get("miss") or r["detail"], 0) + 1
    out["flop_library_miss"] = {k: pct(v, len(fl)) for k, v in sorted(miss.items(), key=lambda kv: -kv[1])}
    ms = [r["ms"] for r in recs]
    out["ms"] = {"p50": round(quantile(ms, .5)), "p95": round(quantile(ms, .95)), "max": round(max(ms, default=0))}
    offs = [r["off"] for r in recs if r.get("off") is not None]
    out["off_tree_gt25pct"] = pct(sum(1 for o in offs if o > 0.25), len(recs))
    gr = [r for r in recs if "loss_bb" in r]
    if gr:
        out["graded_n"] = len(gr)
        out["loss_bb_per_dec"] = round(statistics.fmean(r["loss_bb"] for r in gr), 3)
        out["graded_pct"] = pct(len(gr), len([r for r in recs if r["status"] == "solved"]))
        for mode, h in (hands or {}).items():   # EV given away per 100 hands dealt (graded decisions only)
            out[f"loss_bb100_{mode}"] = round(100 * sum(r["loss_bb"] for r in gr if r["mode"] == mode) / max(h, 1), 2)
            per: dict[Any, float] = defaultdict(float)   # per-hand totals (hands without a graded decision count 0)
            for r in gr:
                if r["mode"] == mode:
                    per[r.get("hand", id(r))] += r["loss_bb"]
            xs = list(per.values()) + [0.0] * max(0, h - len(per))
            if len(xs) > 1:
                se = statistics.stdev(xs) / math.sqrt(len(xs))
                out[f"loss_bb100_{mode}_ci95"] = round(196 * se, 2)
        for dim in ("street", "pot", "depth", "act"):   # where the EV goes: bb lost per 100 hands (all modes)
            g2: dict[str, list[float]] = defaultdict(list)
            for r in gr:
                g2[r.get(dim, "?")].append(r["loss_bb"])
            nh = max(sum((hands or {}).values()), 1)
            out[f"loss_by_{dim}"] = {k: {"n": len(v), "per_dec": round(statistics.fmean(v), 3),
                                         "bb100": round(100 * sum(v) / nh, 2)} for k, v in sorted(g2.items())}
    return out


def format_summary(tier: str, s: dict[str, Any], hands: int) -> str:
    L = [f"== tier {tier}: {s['n']} HU postflop decisions in {hands} hands; real solve {s['solved_pct']}% "
         f"(library {s['sources']['library']}, cache {s['sources']['cache']}, live {s['sources']['live']}, "
         f"approx {s['sources']['approx']})",
         f"   time/decision ms p50 {s['ms']['p50']} p95 {s['ms']['p95']} max {s['ms']['max']}; "
         f"opponent bet mapped >25% off-tree: {s['off_tree_gt25pct']}% of decisions",
         "   fallback reasons (% of decisions): " + (", ".join(f"{k} {v}" for k, v in s["fallback_reasons"].items()) or "none")]
    L.append("   flop decisions not answered by the library (% of flop decisions, by library miss): "
             + (", ".join(f"{k} {v}" for k, v in s["flop_library_miss"].items()) or "none"))
    for dim in ("street", "pot", "depth", "mode"):
        L.append(f"   by {dim}: " + "  ".join(f"{k} {v['solved_pct']}% (n={v['n']})" for k, v in s[f"by_{dim}"].items()))
    if "graded_n" in s:
        L.append(f"   graded vs fine reference: {s['graded_n']} decisions ({s['graded_pct']}% of solved), mean loss "
                 f"{s['loss_bb_per_dec']} bb/decision; " + ", ".join(
                     f"{k[8:]} {v} bb/100 hands" for k, v in s.items() if k.startswith("loss_bb100_")))
        for dim in ("street", "pot", "depth", "act"):
            L.append(f"   loss by {dim} (n, bb/dec, bb/100 hands): " + "  ".join(
                f"{k} ({v['n']}, {v['per_dec']}, {v['bb100']})" for k, v in s[f"loss_by_{dim}"].items()))
    return "\n".join(L)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="tinyfelt bench hu-coverage", description=__doc__)
    ap.add_argument("--tiers", default="low,medium,high")
    ap.add_argument("--mode", choices=["hu", "6max", "both"], default="both")
    ap.add_argument("--hands", type=int, default=400, help="hands per tier per mode")
    ap.add_argument("--level", default="gto", help="level of the solver-ON bot")
    ap.add_argument("--forced", type=float, default=0.5,
                    help="share of HU hands whose preflop line is scripted (limped/srp/3bet/4bet pots evenly)")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--threads", type=int, default=0, help="solver threads per worker (0 = cores // workers)")
    ap.add_argument("--graded", action="store_true", help="grade solved decisions against a finer reference solve (slow)")
    ap.add_argument("--solver-path", default=None)
    ap.add_argument("--cache-dir", default="<default>")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--chunk", type=int, default=5)
    ap.add_argument("--out", default=None, help="write the raw records + summaries as JSON")
    a = ap.parse_args(argv)
    from tinyfelt.perf import get_perf
    modes = ["hu", "6max"] if a.mode == "both" else [a.mode]
    allres: dict[str, Any] = {}
    for tier in a.tiers.split(","):
        pf = get_perf(tier)
        threads = a.threads or (pf.solver_threads or max(1, (os.cpu_count() or 4) // a.workers))
        recs: list[dict[str, Any]] = []
        t0 = time.time()
        for mode in modes:
            tasks = [(tier, a.seed, i, min(a.hands, i + a.chunk), mode, threads, a.cache_dir, a.solver_path or "",
                      a.graded, a.level, a.forced) for i in range(0, a.hands, a.chunk)]
            with ProcessPoolExecutor(max_workers=a.workers) as ex:
                for r in ex.map(_chunk, tasks):
                    recs += r
        s = summarize(recs, {m: a.hands for m in modes})
        print(format_summary(tier, s, a.hands * len(modes))
              + f"\n   ({time.time() - t0:.0f}s wall, {a.workers} workers x {threads} threads)", flush=True)
        allres[tier] = {"summary": s, "records": recs}
    if a.out:
        Path(a.out).write_text(json.dumps(allres), encoding="utf-8")


if __name__ == "__main__":
    main()
