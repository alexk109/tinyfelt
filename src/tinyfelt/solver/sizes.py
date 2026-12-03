"""Bet-size handling for live solves: the opponent's actual bet/raise sizes are added to the solver's action tree
so the solved node is the real one (not the nearest default size).

Defaults mirror ``solver-cli`` (flop 50%/3x, turn 66%/3x, river 75%+all-in/3x); the reduced flop game of
``solver.flop.FLOP_SIZES`` is the other base used."""
from __future__ import annotations

from typing import Any

# street -> (bet pot-% sizes, has all-in bet, raise multipliers)
DEFAULTS: dict[str, tuple[list[float], bool, list[float]]] = {
    "flop": ([50.0], False, [3.0]),
    "turn": ([66.0], False, [3.0]),
    "river": ([75.0], True, [3.0]),
}
OFF_TOL = 0.12          # a size within 12% of a tree size is "in the tree" (the solver maps it to that size)
ALLIN_FRAC = 0.95       # a bet/raise to >= this share of the effective stack is an all-in


def observed(path: list[str], pot0: int, eff: int) -> list[tuple[str, float | None]]:
    """[(kind, size)] for the bets/raises of an engine-style path: size = pot-% of the first bet, multiple of the
    previous bet for a raise, None for an all-in."""
    out: list[tuple[str, float | None]] = []
    prev = 0
    for p in path:
        kind, _, a = p.partition(":")
        if kind not in ("bet", "raise") or not a:
            continue
        amt = int(a)
        if amt >= ALLIN_FRAC * eff:
            out.append((kind, None))
        elif kind == "bet":
            out.append((kind, 100.0 * amt / max(pot0, 1)))
        else:
            out.append((kind, amt / max(prev, 1)))
        prev = amt
    return out


def _err(x: float, options: list[float]) -> float:
    if not options:
        return 1.0
    return min(abs(x - o) / max(x, 1e-9) for o in options)


def off_tree(path: list[str], pot0: int, eff: int, street: str = "flop",
             bets: list[float] | None = None, raises: list[float] | None = None) -> float:
    """Largest relative size error of the path's bets/raises against the tree sizes (0 = all in tree).
    An all-in is always in the tree when the base has one (else it counts as 1.0)."""
    db, allin, dr = DEFAULTS[street]
    bets, raises = bets or db, raises or dr
    worst = 0.0
    for kind, size in observed(path, pot0, eff):
        if size is None:
            worst = max(worst, 0.0 if allin else 1.0)
        else:
            worst = max(worst, _err(size, bets if kind == "bet" else raises))
    return worst


def extended(path: list[str], pot0: int, eff: int, street: str, base: dict[str, str] | None = None,
             tol: float = OFF_TOL) -> dict[str, str] | None:
    """``{"bet": ..., "raise": ...}`` size strings = the base sizes (default for the street) plus every observed size
    that is more than ``tol`` off all of them; None when the base tree already holds the path."""
    db, allin, dr = DEFAULTS[street]
    bet_s = (base or {}).get("bet") or ",".join(f"{x:g}%" for x in db) + (",a" if allin else "")
    raise_s = (base or {}).get("raise") or ",".join(f"{x:g}x" for x in dr)
    bets = [float(t[:-1]) for t in bet_s.split(",") if t.endswith("%")]
    raises = [float(t[:-1]) for t in raise_s.split(",") if t.endswith("x")]
    has_allin = "a" in bet_s.split(",")
    changed = False
    for kind, size in observed(path, pot0, eff):
        if size is None:
            if not has_allin:
                bet_s += ",a"
                has_allin = changed = True
        elif kind == "bet" and _err(size, bets) > tol:
            bets.append(size)
            bet_s += f",{size:.1f}%"
            changed = True
        elif kind == "raise" and _err(size, raises) > tol:
            raises.append(size)
            raise_s += f",{size:.2f}x"
            changed = True
    return {"bet": bet_s, "raise": raise_s} if changed else None


def with_sizes(req: dict[str, Any], street: str, ext: dict[str, str] | None) -> dict[str, Any]:
    """`req` with the street's extended sizes merged into ``req["sizes"]`` (unchanged when ext is None)."""
    if ext is None:
        return req
    return {**req, "sizes": {**(req.get("sizes") or {}), street: ext}}
