"""Data for the range viewer: estimated ranges per seat and solver strategy grids. Pure core.

Live play: `visible_ranges` returns opponents' *estimated* ranges only (from public actions); it never
exposes hole cards. Replay: `ranges_at` returns any seat's estimate at a given step."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from tinyfelt.bots.range_tracker import RangeTracker
from tinyfelt.bots.solver_policy import parse_action
from tinyfelt.engine.hand import HandEngine, replay
from tinyfelt.ranges.range import RANKS, Range, norm_combo, remove_cards, to_grid
from tinyfelt.solver.client import SolverClient
from tinyfelt.solver.spot import spot_with_meta

GRID_RANKS = RANKS[::-1]  # row/col 0 = Ace


def cell_label(r: int, c: int) -> str:
    """Hand-class label of grid cell (row, col): pairs on the diagonal, suited above, offsuit below."""
    if r == c:
        return GRID_RANKS[r] * 2
    if r < c:
        return GRID_RANKS[r] + GRID_RANKS[c] + "s"
    return GRID_RANKS[c] + GRID_RANKS[r] + "o"


def truncate(history: dict[str, Any], upto: int | None) -> dict[str, Any]:
    """History with events[:upto+1] (None = all)."""
    if upto is None:
        return history
    return {**history, "events": history["events"][: upto + 1]}


def _engine_tracker(history: dict[str, Any]) -> tuple[HandEngine, RangeTracker]:
    eng = replay(history)
    tr = RangeTracker(eng.positions)  # private tracker: never shared with the live game
    tr.sync(eng)
    return eng, tr


def ranges_at(history: dict[str, Any], upto: int | None = None, seats: list[int] | None = None,
              live_only: bool = True) -> dict[int, Range]:
    """Estimated range per seat after the actions in events[:upto+1]."""
    eng, tr = _engine_tracker(truncate(history, upto))
    live = set(eng.live_seats)
    want = seats if seats is not None else range(eng.n)
    return {s: remove_cards(tr.range_for(s), eng.board) for s in want if not live_only or s in live}


def visible_ranges(history: dict[str, Any], hero: int) -> dict[int, Range]:
    """What the hero may see during live play: live opponents' estimated ranges minus hero's own cards."""
    eng, tr = _engine_tracker(history)
    dead = set(eng.board) | set(eng.hole(hero))
    return {s: remove_cards(tr.range_for(s), dead) for s in eng.live_seats if s != hero}


@dataclass
class SeatRange:
    seat: int
    position: str
    acted: bool                       # False: nothing yet in this hand, so the range is the position's usual opening range
    range: Range


def _opening_range(position: str, heads_up: bool) -> Range:
    from tinyfelt.ranges.charts import preflop_range
    return preflop_range("BTN" if heads_up or position == "BB" else position, "open")


def live_opponents(history: dict[str, Any], hero: int) -> list[SeatRange]:
    """Every opponent still in the hand: estimated range (hero's cards and the board removed), their position and
    whether they have acted. A seat that has not acted yet shows its position's usual opening range instead of
    "every hand". Never exposes hole cards."""
    eng, tr = _engine_tracker(history)
    dead = set(eng.board) | set(eng.hole(hero))
    acted = {a.seat for log in eng.action_log.values() for a in log}
    out = []
    for s in eng.live_seats:
        if s == hero:
            continue
        r = tr.range_for(s) if s in acted else _opening_range(eng.positions[s], eng.n == 2) or tr.range_for(s)
        out.append(SeatRange(s, eng.positions[s], s in acted, remove_cards(r, dead)))
    return out


@dataclass
class StrategyGrid:
    seat: int
    street: str
    actions: list[str]
    cats: list[list[float]]           # per cell (flattened 13*13): [fold, passive, aggressive] mix
    weights: list[float]              # per cell: class presence 0..1
    cached: bool

    def cell(self, r: int, c: int) -> tuple[list[float], float]:
        return self.cats[r * 13 + c], self.weights[r * 13 + c]


def _cat(name: str) -> int:
    k, _ = parse_action(name)
    return 0 if k == "fold" else 1 if k in ("check", "call") else 2


def strategy_grid(history: dict[str, Any], upto: int | None, client: SolverClient,
                  solve: bool = True) -> StrategyGrid | None:
    """Solver strategy for the player to act at a heads-up node (None if not a solvable node)."""
    eng = replay(truncate(history, upto))
    if eng.is_over or eng.to_act is None:
        return None
    seat = eng.to_act
    sp = spot_with_meta(eng, seat, with_hero=False)
    if sp is None:
        return None
    req, _ = sp
    out = client.peek(req)
    cached = out is not None
    if out is None and solve:
        out = client.solve(req)
        cached = client.last_cached
    if out is None:
        return None
    return grid_from_output(out, seat, eng.street, cached)


def grid_from_output(out: dict[str, Any], seat: int | str, street: str, cached: bool = False) -> StrategyGrid:
    """13x13 [fold, passive, aggressive] grid from a solver output dict (seat may be a position label)."""
    names = out["actions"]
    cat = [_cat(n) for n in names]
    # per class: reach-weighted sum of category mix
    wsum = [0.0] * 169
    csum = [[0.0] * 3 for _ in range(169)]
    wr: Range = {}
    for combo, row in out.get("hands", {}).items():
        w = float(row.get("weight", 1.0))
        k = norm_combo(combo)
        wr[k] = w
    grid_w = to_grid(wr)
    for combo, row in out.get("hands", {}).items():
        k = norm_combo(combo)
        w = float(row.get("weight", 1.0))
        i, j = 12 - RANKS.index(k[0]), 12 - RANKS.index(k[2])
        r, c = (i, j) if i == j or k[1] == k[3] else (j, i)
        idx = r * 13 + c
        wsum[idx] += w
        for p, ci in zip(row["strategy"], cat):
            csum[idx][ci] += w * float(p)
    cats = [[v / wsum[i] for v in csum[i]] if wsum[i] > 0 else [0.0, 0.0, 0.0] for i in range(169)]
    weights = [grid_w[i // 13][i % 13] for i in range(169)]
    return StrategyGrid(seat, street, names, cats, weights, cached)
