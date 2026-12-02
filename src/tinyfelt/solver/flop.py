"""Heads-up flop solving helpers: suit-isomorphic canonical flops, reduced flop requests (small tree,
capped ranges) and the on-disk store of pre-solved flop bundles (``tinyfelt presolve``).

A *bundle* is the solver output of a request with ``dump_nodes``: ``{"nodes": {path: {player, actions,
hands}}}`` where ``path`` is the "/"-joined solver action names from the flop root ("" = root)."""
from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Any

from tinyfelt.ranges.range import RANKS, SUITS, Range, norm_combo, serialize

# Reduced flop game: one flop bet size + 3x raise, turn/river all-in only. ~5x cheaper than the default tree.
FLOP_SIZES = {"flop": {"bet": "50%", "raise": "3x"}, "turn": {"bet": "a", "raise": "a"},
              "river": {"bet": "a", "raise": "a"}}
LIVE_CAP = 120          # max combos per range in a live solve
LIVE_MIN_W = 0.05
LIVE_ITERS = 45
LIVE_EXPL_PCT = 3.0
PRESOLVE_CAP = 220
PRESOLVE_ITERS = 100
PRESOLVE_EXPL_PCT = 1.5
DUMP_DEPTH = 4
SRP_POT = (400, 700)    # flop pot (chips, 100 = 1bb) range in which the SRP BTN-vs-BB presolve applies
SPOT = "srp_hu"


# ------------------------------------------------------------------ canonical flops
_RI = {r: i for i, r in enumerate(RANKS)}


def _apply(cards: list[str], perm: dict[str, str]) -> list[str]:
    return [c[0] + perm[c[1]] for c in cards]


def canon_flop(board: list[str]) -> tuple[str, dict[str, str]]:
    """Canonical form of a flop under suit permutation: (``"AhKd7c"``-style string, suit map).
    Cards sorted by rank descending; the suit permutation giving the smallest string wins."""
    best: tuple[str, dict[str, str]] | None = None
    for p in itertools.permutations(SUITS):
        perm = dict(zip(SUITS, p))
        cs = sorted(_apply(board, perm), key=lambda c: (-_RI[c[0]], c[1]))
        s = "".join(cs)
        if best is None or s < best[0]:
            best = (s, perm)
    assert best is not None
    return best


def map_combo(combo: str, perm: dict[str, str]) -> str:
    return norm_combo(combo[0] + perm[combo[1]] + combo[2] + perm[combo[3]])


def representative_flops(n: int = 100, seed: int = 7) -> list[str]:
    """n canonical flops spread over the 1755 strategically distinct ones (rank-high, paired, suitedness)
    by deterministic stratified sampling: sorted by (high rank, texture) then every k-th."""
    seen: dict[str, None] = {}
    deck = [r + s for r in RANKS for s in SUITS]
    for a, b, c in itertools.combinations(deck, 3):
        seen.setdefault(canon_flop([a, b, c])[0], None)
    flops = sorted(seen, key=lambda f: (-_RI[f[0]], -_RI[f[2]], -_RI[f[4]], f))
    step = len(flops) / n
    return [flops[int(i * step)] for i in range(n)]


# ------------------------------------------------------------------ request building
def cap_range(r: Range, n: int, must: list[str] | None = None, min_w: float = LIVE_MIN_W) -> Range:
    """Drop weights < min_w, keep the n highest-weight combos (ties -> stronger by Chen score).
    `must` combos (the acting bot's own hand) are always kept."""
    from tinyfelt.bots.preflop import combo_scores
    sc = combo_scores()
    keep = {c: w for c, w in r.items() if w >= min_w}
    items = sorted(keep.items(), key=lambda kv: -(kv[1] * 100 + sc.get(kv[0], 0.0)))[:n]
    out = dict(items)
    for m in must or []:
        m = norm_combo(m)
        if m not in out:
            out[m] = max(min_w, r.get(m, 0.0)) or min_w
    return out


def flop_request(req: dict[str, Any], hero_range: Range, villain_range: Range, hero_is_oop: bool,
                 hole: str | None = None, cap: int = LIVE_CAP, iters: int = LIVE_ITERS,
                 expl_pct: float = LIVE_EXPL_PCT) -> dict[str, Any]:
    """Reduced root-of-flop request with ``dump_nodes`` built from a spot request (ranges re-capped)."""
    h = cap_range(hero_range, cap, [hole] if hole else None)
    v = cap_range(villain_range, cap)
    oop, ip = (h, v) if hero_is_oop else (v, h)
    out = {"board": req["board"], "pot": req["pot"], "eff_stack": req["eff_stack"],
           "oop_range": serialize(oop), "ip_range": serialize(ip), "action_path": [],
           "sizes": FLOP_SIZES, "max_iterations": iters, "target_exploitability_pct": expl_pct,
           "dump_nodes": True, "dump_depth": DUMP_DEPTH}
    for k in ("rake_rate", "rake_cap"):
        if req.get(k):
            out[k] = req[k]
    return out


# ------------------------------------------------------------------ pre-solved store
class FlopStore:
    def __init__(self, cache_dir: str | Path | None = ".solver_cache") -> None:
        self.dir = Path(cache_dir) / "presolved" / SPOT if cache_dir else None
        self._mem: dict[str, dict[str, Any] | None] = {}

    def _file(self, canon: str) -> Path | None:
        return self.dir / f"{canon}.json" if self.dir else None

    def get(self, canon: str) -> dict[str, Any] | None:
        if canon in self._mem:
            return self._mem[canon]
        f = self._file(canon)
        val = None
        try:
            if f is not None and f.exists():
                val = json.loads(f.read_text())
        except (OSError, ValueError):
            val = None
        self._mem[canon] = val
        return val

    def has(self, canon: str) -> bool:
        f = self._file(canon)
        return canon in self._mem and self._mem[canon] is not None or bool(f and f.exists())

    def put(self, canon: str, bundle: dict[str, Any]) -> None:
        f = self._file(canon)
        if f is None:
            return
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(bundle, separators=(",", ":")))
        self._mem[canon] = bundle


# ------------------------------------------------------------------ bundle walking
def _amt(name: str) -> int | None:
    if "(" in name:
        return int(name.split("(")[1].rstrip(")"))
    return None


def walk(bundle: dict[str, Any], path: list[str]) -> dict[str, Any] | None:
    """Node reached by an engine-style action path (``check``, ``bet:275``, ``raise:825``, ``call``,
    ``allin``) in a dumped bundle; bet/raise amounts map to the nearest available size.
    None if the path leaves the dumped tree."""
    nodes = bundle.get("nodes", {})
    key = ""
    for p in path:
        node = nodes.get(key)
        if node is None:
            return None
        kind, _, a = p.partition(":")
        best, bd = None, 10**9
        for n in node["actions"]:
            nk = n.split("(")[0].lower()
            if kind in ("bet", "raise"):
                ok = nk in ("bet", "raise", "allin")
                d = abs((_amt(n) or 0) - int(a or 0))
            elif kind == "allin":
                ok, d = nk == "allin", 0
            else:
                ok, d = nk == kind, 0
            if ok and d < bd:
                best, bd = n, d
        if best is None:
            return None
        key = f"{key}/{best}" if key else best
    return nodes.get(key)
