"""In-hand hints for the hero: equity vs estimated ranges, pot odds, SPR, solver mix (when available) or an
approximate heuristic suggestion. Pure core: takes a hand-history snapshot, returns a dataclass.

Only information the hero legitimately has is used: own hole cards, the board, public actions and the
range tracker's estimates (which never look at opponents' cards)."""
from __future__ import annotations

import random
from dataclasses import asdict, dataclass, field
from typing import Any

from tinyfelt.bots.range_tracker import get_tracker
from tinyfelt.bots.solver_policy import parse_action
from tinyfelt.engine.hand import HandEngine, replay
from tinyfelt.ranges.equity import equity_vs_ranges
from tinyfelt.ranges.range import Range, norm_combo
from tinyfelt.solver.client import SolverClient


@dataclass
class SolverMix:
    actions: list[str]
    mix: list[float]
    ev: list[float] | None
    cached: bool
    exploitability_pct: float | None = None


@dataclass
class Hint:
    street: str
    combo: str
    pot: int
    to_call: int
    n_opps: int
    equity: float | None
    required_equity: float | None     # None when there is nothing to call
    spr: float | None
    solver: SolverMix | None = None
    suggested: str | None = None
    approximate: bool = True          # heuristic suggestion (True) vs solver-backed (False)
    source: str = "heuristic"         # "solver" | "heuristic"
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def heuristic_suggestion(equity: float, to_call: int, required: float | None, n_opps: int) -> str:
    """Equity-vs-price rule of thumb. Approximate: ignores position, implied odds and stack depth."""
    fair = 1.0 / (n_opps + 1)
    if to_call > 0:
        assert required is not None
        if equity < required - 0.02:
            return "Fold"
        if equity > max(required + 0.2, fair + 0.2):
            return "Raise"
        return "Call"
    return "Bet" if equity > fair + 0.15 else "Check"


def _opp_ranges(eng: HandEngine, hero: int) -> dict[int, Range]:
    tr = get_tracker(eng)
    tr.sync(eng)
    return {s: tr.range_for(s) for s in eng.live_seats if s != hero}


def compute_hint(history: dict[str, Any], hero: int, client: SolverClient | None = None, solver: str = "off",
                 samples: int = 1500, rng: random.Random | None = None) -> Hint | None:
    """Hint for `hero` at the end of `history` (None unless hero is to act).
    solver: "off" (fast: equity/odds/heuristic) or "auto" (also the solver mix; see `add_solver`)."""
    eng = replay(history)
    if eng.is_over or eng.to_act != hero:
        return None
    lg = eng.legal()
    opps = _opp_ranges(eng, hero)
    hole, board = eng.hole(hero), eng.board
    pot, to_call = eng.pot, lg.call_amount
    eq = (equity_vs_ranges(hole, board, list(opps.values()), samples=samples, rng=rng or random.Random(0))
          if opps else None)
    req = to_call / (pot + to_call) if to_call > 0 else None
    behind = max((eng.stacks[s] + eng.bet(s) for s in opps), default=0)
    mine = eng.stacks[hero] + eng.bet(hero)
    spr = min(mine, behind) / pot if pot > 0 and opps else None
    h = Hint(street=eng.street, combo=norm_combo("".join(hole)), pot=pot, to_call=to_call, n_opps=len(opps),
             equity=eq, required_equity=req, spr=spr)
    if eq is not None:
        h.suggested = heuristic_suggestion(eq, to_call, req, len(opps))
        if len(opps) > 1:
            h.notes.append("multiway: approximate")
    if solver != "off" and client is not None:
        add_solver(h, history, hero, client)
    return h


def add_solver(h: Hint, history: dict[str, Any], hero: int, client: SolverClient) -> Hint:
    """Attach the solver mix for hero's combo, heads-up: turn/river from the full street solve, the flop from the
    reduced live flop solve the hand review uses (same request: training mode / hints prefetch it while the
    hero thinks, so it is usually ready)."""
    eng = replay(history)
    if eng.is_over or eng.to_act != hero:
        return h
    from tinyfelt.review.core import REDUCED_FLOP_LIMIT_S, review_spot
    rs = review_spot(eng, hero, reduced_flop=True)
    if rs is None:
        return h
    sreq, req, _ = rs
    out = client.peek(sreq)
    cached = out is not None
    if out is None:
        out = client.solve(sreq, timeout=REDUCED_FLOP_LIMIT_S + 5.0 if sreq is not req else None)
        cached = client.last_cached
    if out is not None and sreq is not req:   # flop: the dumped tree, walked to hero's node
        from tinyfelt.solver import flop as F
        out = F.walk(out, req["action_path"])
    if out is None:
        return h
    hands = out.get("hands", {})
    combo = norm_combo("".join(eng.hole(hero)))
    row = hands.get(combo) or next((v for k, v in hands.items() if norm_combo(k) == combo), None)
    if row is None:
        return h
    probs = [max(0.0, float(p)) for p in row["strategy"]]
    h.solver = SolverMix(list(out["actions"]), probs, row.get("ev"), cached, out.get("exploitability_pct"))   # flop node: no expl
    best = max(range(len(probs)), key=probs.__getitem__)
    h.suggested, h.approximate, h.source = out["actions"][best], False, "solver"
    return h


def action_label(name: str, bb: int = 100) -> str:
    """'Bet(330)' -> 'Bet 3.3bb'."""
    kind, amt = parse_action(name)
    base = {"allin": "All-in"}.get(kind, kind.capitalize())
    return f"{base} {amt / bb:.1f}bb" if amt else base
