"""Parallel benchmark driver, result tables and JSON output."""
from __future__ import annotations

import argparse
import json
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from .core import run_chunk
from .stats import mean_ci

LEVELS = ["fish", "rec", "reg", "pro", "gto"]
_CLIENT: Any = None
_CLIENT_KEY: tuple | None = None


def _worker(task: tuple) -> tuple[int, list[float]]:
    """task = (idx, test, ref, n_seats, seed, start, stop, solver_path or None, cache_dir)."""
    global _CLIENT, _CLIENT_KEY
    idx, test, ref, n, seed, a, b, solver, cache, flop = task
    client = None
    if solver is not None:
        if _CLIENT is None or _CLIENT_KEY != (solver, cache):
            from tinyfelt.solver.client import SolverClient
            _CLIENT = SolverClient(binary=solver or None, cache_dir=cache)  # one client per worker process
            _CLIENT_KEY = (solver, cache)
        client = _CLIENT
        client.bench_flop = flop
    return idx, run_chunk(test, ref, n, seed, range(a, b), client)


def run_matches(matches: list[tuple[str, str, int]], deals: int, seed: int = 1, workers: int = 12,
                solver: str | None = None, cache_dir: str = ".solver_cache", chunk: int = 10,
                flop: tuple[int, int] | None = None) -> list[dict]:
    """matches: (test_level, ref_level, n_seats). Returns one result dict per match."""
    tasks = []
    for mi, (t, r, n) in enumerate(matches):
        for a in range(0, deals, chunk):
            tasks.append((mi, t, r, n, seed, a, min(deals, a + chunk), solver, cache_dir, flop))
    samples: list[list[float]] = [[] for _ in matches]
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for mi, vals in ex.map(_worker, tasks):
            samples[mi] += vals
    out = []
    for (t, r, n), s in zip(matches, samples):
        m, ci = mean_ci(s, per_unit_hands=n)
        out.append({"test": t, "ref": r, "seats": n, "deals": len(s), "hands": len(s) * n,
                    "bb100": round(m, 2), "ci95": round(ci, 2)})
    return out


def git_hash() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True,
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
                             "elapsed_s": round(elapsed, 1), "results": results}, indent=1) + "\n")
    return p


def main(argv: list[str] | None = None) -> None:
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
    ap.add_argument("--solver", action="store_true", help="HU turn/river solver on (flop off)")
    ap.add_argument("--flop", default=None, metavar="CAP,ITERS", help="with --solver: also solve HU flops (reduced tree), e.g. 70,30")
    ap.add_argument("--solver-path", default=None)
    ap.add_argument("--cache-dir", default=".solver_cache")
    ap.add_argument("--workers", type=int, default=12)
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
    flop = tuple(int(x) for x in a.flop.split(",")) if (a.flop and a.solver) else None
    t0 = time.time()
    res = run_matches(matches, ring_deals if a.mode == "ring" else deals, a.seed, a.workers, solver, a.cache_dir,
                      flop=flop)
    if a.mode == "ladder":
        res += run_matches([(x, a.ref, 6) for x in levels], ring_deals, a.seed, a.workers, solver, a.cache_dir, flop=flop)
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
    cfg = {k: v for k, v in vars(a).items()} | {"deals_used": deals, "solver_on": a.solver}
    p = save(a.mode, cfg, res, elapsed, a.out_dir)
    print(f"{elapsed:.0f}s; saved {p}")


if __name__ == "__main__":
    main()
