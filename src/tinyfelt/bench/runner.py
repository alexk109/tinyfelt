"""Parallel benchmark driver, result tables and JSON output."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from pathlib import Path
from typing import Any

from .core import run_chunk
from .stats import mean_ci

LEVELS = ["fish", "rec", "reg", "pro", "gto"]
_CLIENT: Any = None
_CLIENT_KEY: tuple | None = None
CONTAMINATED_PCT = 5.0   # flop fallback share above which a solver-on run is flagged


def _worker(task: tuple) -> tuple[int, list[float], list[float], dict[str, int]]:
    """task = (idx, test, ref, n_seats, seed, start, stop, solver or None, cache_dir, flop, threads, flop_timeout,
    nearest)."""
    global _CLIENT, _CLIENT_KEY
    idx, test, ref, n, seed, a, b, solver, cache, flop, threads, ftimeout, nearest = task
    client = None
    if solver is not None:
        key = (solver, cache, threads)
        if _CLIENT is None or _CLIENT_KEY != key:
            from tinyfelt.solver.client import SolverClient
            # one client per worker process; `threads` = RAYON_NUM_THREADS of each solve (budgeted by the pool)
            _CLIENT = SolverClient(binary=solver or None, cache_dir=cache, threads=threads)
            _CLIENT_KEY = key
        client = _CLIENT
        client.bench_flop = flop
        client.bench_flop_timeout, client.bench_nearest = ftimeout, nearest
    raw, adj, tally = run_chunk(test, ref, n, seed, range(a, b), client)
    return idx, raw, adj, tally


def thread_budget(workers: int, threads: int, cores: int | None = None, reserve: int = 2) -> int:
    """Max solver threads allowed in total: cores - reserve. Raises if workers*threads exceeds it."""
    cap = max(1, (cores or os.cpu_count() or 2) - reserve)
    if workers * threads > cap:
        raise ValueError(f"{workers} workers x {threads} solver threads = {workers * threads} > budget {cap}")
    return cap


def summarize_tally(t: dict[str, int]) -> dict[str, Any]:
    """Per-street % solver / fallback / heuristic-by-design, flop source split, timeouts, mean live solve ms,
    and the contamination flag (flop fallbacks > 5% of flop decisions where the solver was meant to answer)."""
    out: dict[str, Any] = {"counts": dict(t), "streets": {}}
    for st in ("flop", "turn", "river"):
        sv, fb, he = t.get(f"{st}.solver", 0), t.get(f"{st}.fallback", 0), t.get(f"{st}.heur", 0)
        tot = sv + fb + he
        row = {"decisions": tot, "solver_pct": round(100 * sv / tot, 1) if tot else 0.0,
               "fallback_pct": round(100 * fb / tot, 1) if tot else 0.0,
               "heur_pct": round(100 * he / tot, 1) if tot else 0.0, "timeouts": t.get(f"{st}.timeout", 0)}
        if t.get(f"{st}.solves"):
            row["mean_solve_ms"] = round(t[f"{st}.solve_ms"] / t[f"{st}.solves"])
        out["streets"][st] = row
    fl = out["streets"]["flop"]
    asked = t.get("flop.solver", 0) + t.get("flop.fallback", 0)
    out["flop_fallback_pct"] = round(100 * t.get("flop.fallback", 0) / asked, 1) if asked else 0.0
    out["contaminated"] = out["flop_fallback_pct"] > CONTAMINATED_PCT
    return out


def run_matches(matches: list[tuple[str, str, int]], deals: int, seed: int = 1, workers: int = 12,
                solver: str | None = None, cache_dir: str = "<default>", chunk: int = 10,
                flop: tuple[int, int] | None = None, threads: int = 0, flop_timeout: float = 8.0,
                nearest: bool = False, time_budget: float = 0.0, log: Any = None) -> list[dict]:
    """matches: (test_level, ref_level, n_seats). Returns one result dict per match. Chunks are interleaved
    across matches so every match gets about the same number of deals; with `time_budget` (seconds) no new
    chunk starts after the deadline. With a solver, workers*threads is capped at cores-2."""
    if solver is not None and threads > 0:
        thread_budget(workers, threads)
    tasks = []
    for a in range(0, deals, chunk):
        for mi, (t, r, n) in enumerate(matches):
            tasks.append((mi, t, r, n, seed, a, min(deals, a + chunk), solver, cache_dir, flop, threads,
                          flop_timeout, nearest))
    raw: list[list[float]] = [[] for _ in matches]
    adj: list[list[float]] = [[] for _ in matches]
    tal: list[dict[str, int]] = [{} for _ in matches]
    deadline = time.time() + time_budget if time_budget else None
    it = iter(tasks)
    pending: set = set()
    done_n = 0
    with ProcessPoolExecutor(max_workers=workers) as ex:
        def submit() -> None:
            while len(pending) < workers * 2:
                if deadline and time.time() > deadline:
                    return
                task = next(it, None)
                if task is None:
                    return
                pending.add(ex.submit(_worker, task))
        submit()
        while pending:
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for f in done:
                pending.discard(f)
                mi, r_, a_, t_ = f.result()
                raw[mi] += r_
                adj[mi] += a_
                for k, v in t_.items():
                    tal[mi][k] = tal[mi].get(k, 0) + v
                done_n += 1
                if log and done_n % 20 == 0:
                    log(f"  {done_n}/{len(tasks)} chunks, {sum(len(x) for x in raw)} deals")
            submit()
    out = []
    for (t, r, n), s, ad, ta in zip(matches, raw, adj, tal):
        m, ci = mean_ci(s, per_unit_hands=n)
        am, aci = mean_ci(ad, per_unit_hands=n)
        res = {"test": t, "ref": r, "seats": n, "deals": len(s), "hands": len(s) * n,
               "bb100_raw": round(m, 2), "ci95_raw": round(ci, 2), "bb100": round(am, 2), "ci95": round(aci, 2)}
        if solver is not None:
            res["decisions"] = summarize_tally(ta)
        out.append(res)
    return out


def git_hash() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True, encoding="utf-8",
                                       stderr=subprocess.DEVNULL, cwd=Path(__file__).parent).strip()
    except Exception:
        return "unknown"


def format_matrix(res: list[dict], levels: list[str]) -> str:
    cell = {(r["test"], r["ref"]): r for r in res}
    w = 15
    lines = ["row vs col (bb/100 +- 95% CI)".ljust(12) + "".join(l.rjust(w) for l in levels) + "    avg"]
    for a in levels:
        row, vals = a.ljust(12), []
        for b in levels:
            r = cell.get((a, b))
            if r is None:
                row += "-".rjust(w)
                continue
            vals.append(r["bb100"])
            row += f"{r['bb100']:+7.1f}+-{r['ci95']:<5.1f}".rjust(w)
        lines.append(row + (f"  {sum(vals) / len(vals):+7.1f}" if vals else ""))
    return "\n".join(lines)


def format_decisions(res: list[dict]) -> str:
    lines = ["decisions per match (flop/turn/river solver% | fallback% | timeouts); flop src presolved/live/approx"]
    for r in res:
        d = r.get("decisions")
        if not d:
            continue
        c = d["counts"]
        cells = "  ".join(f"{st}: {v['solver_pct']:.0f}% | {v['fallback_pct']:.1f}% | {v['timeouts']}"
                          for st, v in d["streets"].items())
        src = "/".join(str(c.get(f"flop.{k}", 0)) for k in ("presolved", "live", "presolved-approx"))
        flag = "  ** CONTAMINATED (flop fallback %.1f%% > %.0f%%) **" % (d["flop_fallback_pct"], CONTAMINATED_PCT) if d["contaminated"] else ""
        lines.append(f"  {r['test']} v {r['ref']} ({r['deals']} deals): {cells}; flop src {src}{flag}")
    return "\n".join(lines)


def ordering(avg: dict[str, float], levels: list[str]) -> str:
    gaps = [avg[b] - avg[a] for a, b in zip(levels, levels[1:])]
    ok = all(g > 0 for g in gaps)
    return (f"ordering {' < '.join(levels)}: {'HOLDS' if ok else 'BROKEN'}; adjacent gaps: "
            + ", ".join(f"{a}->{b} {g:+.1f}" for (a, b), g in zip(zip(levels, levels[1:]), gaps)))


def save(kind: str, config: dict, results: list[dict], elapsed: float, out_dir: str = "bench_results") -> Path:
    d = Path(out_dir)
    d.mkdir(exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    p = d / f"{stamp}-{kind}-{git_hash()}.json"
    p.write_text(json.dumps({"kind": kind, "commit": git_hash(), "timestamp": stamp, "config": config,
                             "elapsed_s": round(elapsed, 1), "results": results}, indent=1) + "\n", encoding="utf-8")
    return p


def main(argv: list[str] | None = None) -> None:
    if argv is None:
        argv = sys.argv[1:]
    if argv and argv[0] == "exploit":
        from .exploit import main as emain
        return emain(argv[1:])
    if argv and argv[0] == "spots":
        from .spots import main as spots_main
        return spots_main(argv[1:])
    if argv and argv[0] == "bands":
        from .bands import main as bands_main
        return bands_main(argv[1:])
    if argv and argv[0] == "hu-coverage":
        from .hu_coverage import main as cmain
        return cmain(argv[1:])
    if argv and argv[0] == "hu-accuracy":
        from .hu_accuracy import main as amain
        return amain(argv[1:])
    ap = argparse.ArgumentParser(prog="tinyfelt bench", description="bot strength benchmark (duplicate poker)")
    ap.add_argument("mode", choices=["hu", "ring", "rr", "ladder"],
                    help="hu: --a vs --b; ring: --a vs 5x --b (6-max); rr: HU round-robin of --levels; "
                         "ladder: rr + ring of each level vs a --ref field")
    ap.add_argument("--a", default="pro")
    ap.add_argument("--b", default="reg")
    ap.add_argument("--levels", default=",".join(LEVELS))
    ap.add_argument("--ref", default="reg", help="reference level for ring games")
    ap.add_argument("--deals", type=int, default=None, help="duplicated deals per match")
    ap.add_argument("--quick", action="store_true", help="small regression run (a few minutes)")
    ap.add_argument("--solver", action="store_true", help="HU turn/river + flop solver on (flop: presolved bundle, else live)")
    ap.add_argument("--flop", default=None, metavar="CAP,ITERS", help="live flop solve size (default 120,45); 'off' disables the flop solver")
    ap.add_argument("--solver-threads", type=int, default=0,
                    help="threads per solve (RAYON_NUM_THREADS); workers*threads must be <= cores-2. Default: (cores-2)//workers")
    ap.add_argument("--flop-timeout", type=float, default=8.0, help="per live flop solve timeout (s)")
    ap.add_argument("--flop-approx", action="store_true", help="use the nearest presolved flop texture when the exact one is missing")
    ap.add_argument("--time-budget", type=float, default=0, help="stop starting new chunks after this many minutes")
    ap.add_argument("--solver-path", default=None)
    ap.add_argument("--cache-dir", default="<default>", help="default: <tinyfelt home>/solver_cache")
    ap.add_argument("--workers", type=int, default=None, help="processes (default 12 solver-off; 2 with --solver)")
    ap.add_argument("--chunk", type=int, default=10, help="deals per task")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out-dir", default="bench_results")
    a = ap.parse_args(argv)

    levels = a.levels.split(",")
    solver = None
    if a.solver:
        from tinyfelt.config import load_config
        solver = a.solver_path or load_config().solver_path or ""
    deals = a.deals or ((300 if a.solver else 1500) if a.quick else (1000 if a.solver else 6000))
    ring_deals = max(1, deals // 3)
    matches: list[tuple[str, str, int]] = []
    if a.mode == "hu":
        matches = [(a.a, a.b, 2)]
    elif a.mode == "ring":
        matches = [(a.a, a.b, 6)]
    else:
        matches = [(x, y, 2) for i, x in enumerate(levels) for y in levels[i + 1:]]
    flop = None
    if a.solver and a.flop != "off":
        flop = tuple(int(x) for x in a.flop.split(",")) if a.flop else (120, 45)
    workers = a.workers or (2 if a.solver else 12)
    threads = (a.solver_threads or max(1, ((os.cpu_count() or 4) - 2) // workers)) if a.solver else 0
    kw = dict(chunk=a.chunk, flop=flop, threads=threads, flop_timeout=a.flop_timeout, nearest=a.flop_approx,
              time_budget=a.time_budget * 60, log=print)
    t0 = time.time()
    res = run_matches(matches, ring_deals if a.mode == "ring" else deals, a.seed, workers, solver, a.cache_dir, **kw)
    if a.mode == "ladder":
        res += run_matches([(x, a.ref, 6) for x in levels], ring_deals, a.seed, workers, solver, a.cache_dir, **kw)
    elapsed = time.time() - t0

    if a.mode in ("rr", "ladder"):
        full = res[:len(matches)]
        full += [{**r, "test": r["ref"], "ref": r["test"], "bb100": -r["bb100"]} for r in res[:len(matches)]]
        print(format_matrix(full, levels))
        avg = {l: sum(r["bb100"] for r in full if r["test"] == l) / (len(levels) - 1) for l in levels}
        print(ordering(avg, levels))
        if a.mode == "ladder":
            ring = {r["test"]: r for r in res[len(matches):]}
            print(f"6-max vs 5x {a.ref}: " + "  ".join(f"{l} {ring[l]['bb100']:+.1f}+-{ring[l]['ci95']:.1f}" for l in levels))
            print(ordering({l: ring[l]["bb100"] for l in levels}, levels))
    else:
        for r in res:
            print(f"{r['test']} vs {r['ref']} ({r['seats']}-handed): {r['bb100']:+.1f} +- {r['ci95']:.1f} bb/100 "
                  f"({r['deals']} duplicated deals, {r['hands']} hands)")
    print("variance reduction (bb/100 +- 95% CI): realized -> all-in adjusted")
    for r in res:
        print(f"  {r['test']} v {r['ref']} ({r['seats']}-handed, {r['deals']} deals): {r['bb100_raw']:+.1f}+-{r['ci95_raw']:.1f}"
              f" -> {r['bb100']:+.1f}+-{r['ci95']:.1f}")
    if a.solver:
        print(format_decisions(res))
    cfg = {k: v for k, v in vars(a).items()} | {"deals_used": deals, "solver_on": a.solver, "workers_used": workers,
                                                  "solver_threads_used": threads, "flop_live": flop}
    p = save(a.mode, cfg, res, elapsed, a.out_dir)
    print(f"{elapsed:.0f}s; saved {p}")


if __name__ == "__main__":
    main()
