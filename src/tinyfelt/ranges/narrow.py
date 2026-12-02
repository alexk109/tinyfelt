"""Range narrowing: Bayesian-style update with a per-combo likelihood, plus an equity-percentile proxy."""
from __future__ import annotations

from functools import lru_cache
from typing import Callable

import eval7

from .equity import _card
from .range import Range

FLOOR = 0.02


def narrow(r: Range, likelihood: Callable[[str], float], floor: float = FLOOR) -> Range:
    """Multiply weights by likelihood(combo), rescale so the max weight equals the prior max, drop weights
    below `floor`. Never returns empty: falls back to the prior (copy)."""
    new = {c: w * max(0.0, float(likelihood(c))) for c, w in r.items()}
    top = max(new.values(), default=0.0)
    if top <= 0.0:
        return dict(r)
    pmax = max(r.values())
    out = {c: min(1.0, w / top * pmax) for c, w in new.items()}
    out = {c: w for c, w in out.items() if w >= floor}
    return out or dict(r)


@lru_cache(maxsize=64)
def _board_scores(board: tuple[str, ...]) -> dict[str, int]:
    """combo -> eval7 score on this board (filled lazily; shared by every seat/action on the same board)."""
    return {}


def strength_percentiles(r: Range, board: list[str]) -> dict[str, float]:
    """Each combo's weighted percentile (0 weakest .. 1 strongest, ties mid-ranked) within r on this board."""
    b = [_card(c) for c in board]
    cache = _board_scores(tuple(board))
    ev = eval7.evaluate
    scored = []
    for c in r:
        sc = cache.get(c)
        if sc is None:
            sc = cache[c] = ev([_card(c[:2]), _card(c[2:])] + b)
        scored.append((sc, c))
    scored.sort()
    total = sum(r.values()) or 1.0
    out: dict[str, float] = {}
    cum = 0.0
    i = 0
    while i < len(scored):
        j = i
        while j < len(scored) and scored[j][0] == scored[i][0]:
            j += 1
        grp = sum(r[c] for _, c in scored[i:j])
        for _, c in scored[i:j]:
            out[c] = (cum + grp / 2) / total
        cum += grp
        i = j
    return out


def _ramp(x: float, edge: float, width: float = 0.05) -> float:
    """0 below edge-width, 1 above edge."""
    return min(1.0, max(0.0, (x - (edge - width)) / width))


def equity_proxy_likelihood(action_kind: str, board: list[str], opp_range: Range,
                            bet_frac: float = 0.66) -> Callable[[str], float]:
    """P(action | combo) proxy from hand-strength percentile within the opponent's own range.

    bet/raise: keep top x% (x shrinks with bet size) plus a bluff slice at the bottom.
    call: middle band (lower edge rises with bet size, top slightly discounted: would raise).
    check: caps the very top lightly. fold: favors the bottom.
    Preflop (board < 3 cards): uninformative (1.0).
    """
    if len(board) < 3 or not opp_range:
        return lambda c: 1.0
    pct = strength_percentiles(opp_range, board)
    bf = max(0.0, bet_frac)
    kind = action_kind.lower()
    if kind in ("bet", "raise"):
        x = min(0.55, max(0.2, 0.6 - 0.25 * bf))
        bluff = 0.35 * min(1.0, 0.5 + 0.3 * bf) * 0.5  # slice size grows a bit with sizing
        def f(c: str) -> float:
            p = pct.get(c, 0.5)
            v = _ramp(p, 1 - x)
            b = 0.4 if p <= bluff else 0.0
            return max(v, b, 0.04)
    elif kind == "call":
        lo = 0.15 + 0.15 * min(bf, 1.5)
        def f(c: str) -> float:
            p = pct.get(c, 0.5)
            base = _ramp(p, lo)
            top = 0.3 if p > 0.88 else 1.0
            return max(base * top, 0.04)
    elif kind == "check":
        def f(c: str) -> float:
            p = pct.get(c, 0.5)
            return 0.3 if p > 0.95 else (0.6 if p > 0.85 else 1.0)
    elif kind == "fold":
        lo = 0.15 + 0.15 * min(bf, 1.5)
        def f(c: str) -> float:
            return 1.0 if pct.get(c, 0.5) < lo else 0.1
    else:
        raise ValueError(f"unknown action kind {action_kind!r}")
    return f
