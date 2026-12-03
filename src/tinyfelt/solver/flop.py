"""Heads-up flop solving helpers: suit-isomorphic canonical flops, reduced flop requests (small tree,
capped ranges) and the on-disk store of pre-solved flop bundles (``tinyfelt presolve``).

A *bundle* is the solver output of a request with ``dump_nodes``: ``{"nodes": {path: {player, actions,
hands}}}`` where ``path`` is the "/"-joined solver action names from the flop root ("" = root)."""
from __future__ import annotations

import itertools
import json
import math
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
TBP_POT = (1700, 2600)  # same for the 3-bet pot (BB 3bets ~10bb, BTN calls)
MEM_BUNDLES = 24       # parsed bundles kept in memory per store
SPOT = "srp_hu"
SPOT_3BP = "3bp_hu"
SPOT_POTS = {SPOT: SRP_POT, SPOT_3BP: TBP_POT}


SPOT_LIMP, SPOT_4BP, SPOT_SRP50, SPOT_SRP25, SPOT_3BP40 = "limp_hu", "4bp_hu", "srp_50", "srp_25", "3bp_40"
SPOT_BASE = {SPOT: (500, 9750), SPOT_3BP: (2000, 9000),   # (pot, eff stack) the bundles were solved at
             SPOT_LIMP: (200, 9900), SPOT_4BP: (4500, 7750), SPOT_SRP50: (500, 4750), SPOT_SRP25: (500, 2250),
             SPOT_3BP40: (2000, 3000)}
LINE_FAMILIES = {0: [SPOT_LIMP], 1: [SPOT, SPOT_SRP50, SPOT_SRP25], 2: [SPOT_3BP, SPOT_3BP40]}   # by preflop raises
LINE_FAMILIES_MORE = [SPOT_4BP]   # 3+ preflop raises
SPR_TOL = (0.6, 1.7)    # accepted actual-SPR / bundle-SPR ratio
POT_TOL = (0.55, 1.9)   # accepted actual-pot / bundle-pot ratio


def spot_for_pot(pot: int, eff_stack: int) -> str | None:
    """Presolved spot family matching a flop-root pot/stack (None = no family applies)."""
    for name, (lo, hi) in SPOT_POTS.items():
        if lo <= pot <= hi and eff_stack >= (8000 if name == SPOT else 6500):
            return name
    return None


def match_spot(pot: int, eff_stack: int, preflop_raises: int | None = None) -> tuple[str, float] | None:
    """Tolerant presolved-family match: (family, scale = pot / bundle pot). The family comes from the preflop line
    (1 raise = BTN open / BB call, 2 = 3-bet / call; ``None`` = any family; among those in tolerance the nearest
    stack depth wins) and must have
    pot and SPR within tolerance of what the bundle was solved at; bundle bet sizes scale with the pot."""
    if pot <= 0 or eff_stack <= 0:
        return None
    spr = eff_stack / pot
    cands = (LINE_FAMILIES.get(preflop_raises) or LINE_FAMILIES_MORE) if preflop_raises is not None \
        else list(SPOT_BASE)
    best: tuple[float, str, float] | None = None
    for name in cands:
        bpot, beff = SPOT_BASE[name]
        k, r = pot / bpot, spr / (beff / bpot)
        if POT_TOL[0] <= k <= POT_TOL[1] and SPR_TOL[0] <= r <= SPR_TOL[1]:
            d = abs(math.log(eff_stack / beff))   # nearest stack depth: preflop ranges depend on depth
            if best is None or d < best[0]:
                best = (d, name, k)
    return None if best is None else (best[1], best[2])


def scale_name(name: str, k: float) -> str:
    """'Bet(250)' -> 'Bet(…*k)' (AllIn and unsized names unchanged)."""
    a = _amt(name)
    if a is None or name.startswith("AllIn"):
        return name
    return f"{name.split('(')[0]}({max(1, round(a * k))})"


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
    flops = all_canonical_flops()
    step = len(flops) / n
    return [flops[int(i * step)] for i in range(n)]


_ALL: list[str] | None = None


def all_canonical_flops() -> list[str]:
    """All 1755 suit-isomorphic flops (canonical strings), sorted by (high, mid, low rank, string)."""
    global _ALL
    if _ALL is None:
        deck = [r + s for r in RANKS for s in SUITS]
        seen: dict[str, None] = {}
        for a, b, c in itertools.combinations(deck, 3):
            seen.setdefault(canon_flop([a, b, c])[0], None)
        _ALL = sorted(seen, key=lambda f: (-_RI[f[0]], -_RI[f[2]], -_RI[f[4]], f))
    return _ALL


def texture(canon: str) -> dict[str, Any]:
    """Texture features of a canonical flop: ranks (12 = A ... 0 = 2), pairedness, suitedness, span."""
    ranks = [12 - _RI[canon[i]] for i in (0, 2, 4)]
    ns = len(set(canon[1] + canon[3] + canon[5]))
    return {"hi": ranks[0], "mid": ranks[1], "lo": ranks[2],
            "paired": "trips" if ranks[0] == ranks[2] else "pair" if len(set(ranks)) == 2 else "none",
            "suited": {3: "rainbow", 2: "twotone", 1: "mono"}[ns], "span": ranks[0] - ranks[2]}


def _shape(canon: str) -> tuple:
    """(rank-equality pattern, suit string): flops with equal shape differ only in rank values."""
    r, s = canon[0::2], canon[1::2]
    return (r[0] == r[1], r[1] == r[2], s)


def priority_order(flops: list[str] | None = None) -> list[str]:
    """Flops ordered so that any prefix is well spread over the texture-sorted list (golden-ratio sequence):
    stop presolving whenever and the finished set is still a stratified sample."""
    flops = flops or all_canonical_flops()
    n, seen, out, x = len(flops), set(), [], 0.0
    while len(out) < n:
        x = (x + 0.6180339887498949) % 1.0
        i = int(x * n)
        while i in seen:
            i = (i + 1) % n
        seen.add(i)
        out.append(flops[i])
    return out


def nearest_flop(canon: str, available: set[str] | list[str]) -> tuple[str | None, float]:
    """Closest available flop with the same shape (pairedness + suit pattern); L1 rank distance with the high
    card counted double. (None, inf) when no available flop has the shape."""
    shape = _shape(canon)
    t = texture(canon)
    best, bd = None, float("inf")
    for c in sorted(available):
        if c == canon:
            return c, 0.0
        if _shape(c) != shape:
            continue
        u = texture(c)
        d = 2 * abs(t["hi"] - u["hi"]) + abs(t["mid"] - u["mid"]) + abs(t["lo"] - u["lo"])
        if d < bd:
            best, bd = c, d
    return best, bd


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
                 expl_pct: float = LIVE_EXPL_PCT, time_limit_ms: int = 0, with_ev: bool = False) -> dict[str, Any]:
    """Reduced root-of-flop request with ``dump_nodes`` built from a spot request (ranges re-capped)."""
    h = cap_range(hero_range, cap, [hole] if hole else None)
    v = cap_range(villain_range, cap)
    oop, ip = (h, v) if hero_is_oop else (v, h)
    from .sizes import extended
    ext = extended(req.get("action_path") or [], req["pot"], req["eff_stack"], "flop", FLOP_SIZES["flop"])
    out = {"board": req["board"], "pot": req["pot"], "eff_stack": req["eff_stack"],
           "oop_range": serialize(oop), "ip_range": serialize(ip), "action_path": [],
           "sizes": {**FLOP_SIZES, "flop": ext} if ext else FLOP_SIZES, "max_iterations": iters,
           "target_exploitability_pct": expl_pct, "dump_nodes": True, "dump_depth": DUMP_DEPTH}
    if with_ev:
        out["dump_ev"] = True
    if time_limit_ms:
        out["time_limit_ms"] = time_limit_ms
    for k in ("rake_rate", "rake_cap"):
        if req.get(k):
            out[k] = req[k]
    return out


# ------------------------------------------------------------------ pre-solved store
class FlopStore:
    """Pre-solved flop bundles on disk: ``<cache>/presolved/<spot>/<canon>.json``. Reads touch the file's mtime
    (LRU for ``cache_max_mb`` eviction, see solver/cache.py)."""

    def __init__(self, cache_dir: str | Path | None = "<default>", spot: str = SPOT, max_mb: float = 0,
                 evict_library: bool = False) -> None:
        """evict_library: let max_mb trim the presolved library itself (only `tinyfelt presolve --max-mb`)."""
        self.spot = spot
        self.max_mb = max_mb
        self.evict_library = evict_library
        from .cache import resolve_cache_dir
        self.root = resolve_cache_dir(cache_dir)
        self.dir = self.root / "presolved" / spot if self.root else None
        self._mem: dict[str, dict[str, Any]] = {}
        self._avail: set[str] | None = None

    def _file(self, canon: str) -> Path | None:
        return self.dir / f"{canon}.json" if self.dir else None

    def get(self, canon: str) -> dict[str, Any] | None:
        if canon in self._mem:
            self._mem[canon] = self._mem.pop(canon)  # LRU order
            return self._mem[canon]
        f = self._file(canon)
        try:
            if f is not None and f.exists():
                from .cache import touch
                val = json.loads(f.read_text(encoding="utf-8"))
                touch(f)
                self._mem[canon] = val
                while len(self._mem) > MEM_BUNDLES:  # bundles are big once parsed
                    self._mem.pop(next(iter(self._mem)))
                return val
        except (OSError, ValueError):
            pass
        return None

    def has(self, canon: str) -> bool:
        f = self._file(canon)
        return canon in self._mem or bool(f and f.exists())

    def available(self, refresh: bool = False) -> set[str]:
        """Canonical flops stored on disk for this spot (listing cached per store object)."""
        if self._avail is None or refresh:
            self._avail = {f.stem for f in self.dir.glob("*.json")} if self.dir and self.dir.exists() else set()
        return self._avail

    def lookup(self, board: list[str], approx: bool = False
               ) -> tuple[dict[str, Any], dict[str, str], str, bool] | None:
        """(bundle, suit map actual->bundle suits, bundle flop, approximate?) for `board`; the nearest stored
        flop only when `approx`. None if nothing usable."""
        canon, perm = canon_flop(board)
        b = self.get(canon)
        if b is not None:
            return b, perm, canon, False
        if not approx:
            return None
        near, _ = nearest_flop(canon, self.available())
        b = self.get(near) if near else None
        return None if b is None else (b, perm, near, True)

    def put(self, canon: str, bundle: dict[str, Any]) -> None:
        f = self._file(canon)
        if f is None:
            return
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(bundle, separators=(",", ":")), encoding="utf-8")
        tmp.replace(f)  # atomic: a killed presolve never leaves a truncated bundle
        if self._avail is not None:
            self._avail.add(canon)
        if self.max_mb > 0:
            from .cache import evict_lru
            if evict_lru(self.root, self.max_mb, include_library=self.evict_library):
                self._mem.clear()
                self._avail = None


def nearest_combo(board: list[str], combo: str, hands: dict[str, Any]) -> str | None:
    """The combo of a bundle row most like `combo` on `board` (both in the bundle's suits): same made-hand shape and
    draw first, then closest ranks. Used by the library-only tier when the bundle's capped range lacks the hand."""
    from tinyfelt.bots.texture import backdoor, draw_outs, pair_kind
    from tinyfelt.ranges.range import RANKS as _R

    def feat(c: str) -> tuple[str, int, bool, int, int, bool]:
        h = [c[:2], c[2:]]
        r = sorted((len(_R) - 1 - _R.index(x[0]) for x in h), reverse=True)
        return pair_kind(h, board), draw_outs(h, board), backdoor(h, board), r[0], r[1], c[1] == c[3]

    f0 = feat(combo)
    best, bd = None, float("inf")
    for c in hands:
        f = feat(c)
        d = (0 if f[0] == f0[0] else 100) + 3 * abs(f[1] - f0[1]) + (0 if f[2] == f0[2] else 4) \
            + abs(f[3] - f0[3]) + abs(f[4] - f0[4]) + (0 if f[5] == f0[5] else 2)
        if d < bd:
            best, bd = c, d
    return best


# ------------------------------------------------------------------ bundle walking
def _amt(name: str) -> int | None:
    if "(" in name:
        return int(name.split("(")[1].rstrip(")"))
    return None


def walk(bundle: dict[str, Any], path: list[str], scale: float = 1.0, allin_at: int | None = None
         ) -> dict[str, Any] | None:
    """Node reached by an engine-style action path (``check``, ``bet:275``, ``raise:825``, ``call``,
    ``allin``) in a dumped bundle; bet/raise amounts map to the nearest available size.
    ``scale`` = actual pot / bundle pot (amounts are divided by it before matching); an amount at or above
    ``allin_at`` (actual chips) is an all-in. None if the path leaves the dumped tree."""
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
                if allin_at and int(a or 0) >= allin_at:
                    ok = nk == "allin"
                d = abs((_amt(n) or 0) - int(a or 0) / scale)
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
