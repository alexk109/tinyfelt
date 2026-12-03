"""Analysis-board helpers that are not UI: building spots step by step, range presets, painting a grid back into a
range, the action menu and a rule-of-thumb strategy grid. Pure core (no UI)."""
from __future__ import annotations

import random

from tinyfelt.analysis.spot import BB, Act, Player, Spot, SpotError, chart_range, fmt_bb, parse_line
from tinyfelt.coach.rangeview import GRID_RANKS, StrategyGrid
from tinyfelt.ranges.charts import POSITIONS
from tinyfelt.ranges.range import Range, class_combos, to_grid

STACK = 100 * BB
OPEN_TO = 250                                   # a standard 2.5bb open: everyone who plays has 2.5bb in
DECK_ALL = [r + s for r in "23456789TJQKA" for s in "shdc"]

# (chart line, pot bb, stack bb behind each player) for common starting points
LINES = [
    ("BTN-open,BB-call", 5.5, 97.5), ("CO-open,BB-call", 5.5, 97.5), ("CO-open,BTN-call", 6.5, 97.5),
    ("UTG-open,BB-call", 5.5, 97.5), ("SB-open,BB-call", 6.0, 97.0), ("BTN-open,SB-call", 6.0, 97.5),
    ("BTN-open,BB-3bet,BTN-call", 22.5, 89.0), ("CO-open,BTN-3bet,CO-call", 17.5, 92.0),
    ("BTN-open,BB-3bet,BTN-4bet,BB-call", 50.0, 76.0),
]
_WORDS = {"open": "opens", "call": "calls", "3bet": "3-bets", "4bet": "4-bets", "5bet": "5-bets", "limp": "limps"}


def line_label(line: str) -> str:
    """'BTN-open,BB-3bet,BTN-call' -> 'BTN opens, BB 3-bets, BTN calls'."""
    return ", ".join(" ".join(_WORDS.get(w, w) if i else w for i, w in enumerate(step.split("-", 1)))
                     for step in line.split(","))


def default_positions(n: int) -> list[str]:
    """Seats for an n-handed table (drop from the front: heads-up is BTN + BB)."""
    return ["BTN", "BB"] if n == 2 else POSITIONS[6 - n:]


def table_pot(positions: list[str]) -> int:
    """Pot (chips) after one open and everybody else in the list calling; absent blinds are dead money."""
    return OPEN_TO * len(positions) + (50 if "SB" not in positions else 0) + (BB if "BB" not in positions else 0)


def default_line(positions: list[str]) -> str:
    order = sorted(positions, key=POSITIONS.index)
    return ",".join([f"{order[0]}-open"] + [f"{p}-call" for p in order[1:]])


def new_spot(positions: list[str], hero: str, board: str = "", hole: str = "") -> Spot:
    """A single-raised pot: the earliest seat opened, the rest called; ranges from the charts."""
    line = default_line(positions)
    stack = STACK - OPEN_TO
    ps = [Player(p, stack, hole if p == hero else "", "" if p == hero and hole else f"chart:{line}") for p in positions]
    return Spot(ps, board, table_pot(positions), [], hero)


def spot_from_line(line: str, pot_bb: float, stack_bb: float, hero: str = "", board: str = "") -> Spot:
    steps = parse_line(line)
    order = list(dict.fromkeys(p for p, _ in steps))
    ps = [Player(p, int(round(stack_bb * BB)), "", f"chart:{line}") for p in order]
    return Spot(ps, board, int(round(pot_bb * BB)), [], hero or order[-1])


def random_flop(exclude: set[str]) -> str:
    return "".join(random.sample([c for c in DECK_ALL if c not in exclude], 3))


# ------------------------------------------------------------------ ranges
def range_presets(spot: Spot, pos: str) -> list[tuple[str, str]]:
    """(label, chart-line) for the position charts that make sense for `pos` (non-empty ranges only)."""
    n = len(spot.players)
    idx = POSITIONS.index(pos)
    cand: list[tuple[str, str]] = [("Opens", f"{pos}-open")]
    for o in POSITIONS[:idx]:
        cand.append((f"Calls {o}'s open", f"{o}-open,{pos}-call"))
        cand.append((f"3-bets {o}'s open", f"{o}-open,{pos}-3bet"))
    for x in POSITIONS[idx + 1:]:
        cand.append((f"Calls {x}'s 3-bet after opening", f"{pos}-open,{x}-3bet,{pos}-call"))
        cand.append((f"4-bets {x}'s 3-bet after opening", f"{pos}-open,{x}-3bet,{pos}-4bet"))
    out = []
    for label, line in cand:
        try:
            if chart_range(pos, parse_line(line), n):
                out.append((label, line))
        except SpotError:
            continue
    return out


def hand_class(hole: str) -> str:
    """'AhKh' -> 'AKs', 'QdQc' -> 'QQ'."""
    a, b = hole[0], hole[2]
    if a == b:
        return a + a
    hi, lo = sorted((a, b), key=GRID_RANKS.index)
    return hi + lo + ("s" if hole[1] == hole[3] else "o")


def range_to_grid(r: Range) -> list[list[float]]:
    return to_grid(r)


def grid_to_range(grid: list[list[float]]) -> Range:
    """13x13 class weights (row/col 0 = Ace, pairs on the diagonal, suited above, offsuit below) -> a Range."""
    out: Range = {}
    for i in range(13):
        for j in range(13):
            w = grid[i][j]
            if w <= 0.005:
                continue
            hi, lo = GRID_RANKS[min(i, j)], GRID_RANKS[max(i, j)]
            kind = "p" if i == j else "s" if i < j else "o"
            for c in class_combos(hi, lo, kind):
                out[c] = min(1.0, round(w, 2))
    return out


def range_label(spot: Spot, pos: str) -> str:
    """One quiet phrase for a player's range."""
    p = spot.player(pos)
    if p.hole:
        return ""
    if not p.range:
        return "any two cards"
    if p.range.startswith("chart:"):
        step = next((s for s in reversed(p.range[6:].split(",")) if s.startswith(pos + "-")), "")
        return line_label(step) + " (chart)" if step else "chart"
    return p.range if len(p.range) < 26 else p.range[:25] + "…"


# ------------------------------------------------------------------ actions
def action_options(spot: Spot) -> list[tuple[str, Act]]:
    """What the player to act can do next, as (label, Act); empty when the street's betting is over."""
    st = spot.bet_state()
    if st.to_act is None:
        return []
    who = st.to_act
    pot = spot.pot_now

    def size(frac: float) -> int:
        return max(BB, int(round(pot * frac / 50)) * 50)
    if st.current == 0:
        outs = [(f"{who} checks", Act(who, "check"))]
        for name, f in (("a third of the pot", 1 / 3), ("two thirds of the pot", 2 / 3), ("the pot", 1.0)):
            outs.append((f"{who} bets {name} ({fmt_bb(size(f))} bb)", Act(who, "raise", size(f))))
    else:
        outs = [(f"{who} folds", Act(who, "fold")), (f"{who} calls {fmt_bb(st.to_call(who))} bb", Act(who, "call"))]
        to = max(st.min_raise_to, int(round(st.current * 3 / 50)) * 50)
        outs.append((f"{who} raises to {fmt_bb(to)} bb", Act(who, "raise", to)))
    return outs


# ------------------------------------------------------------------ rule-of-thumb grid
def heuristic_grid(spot: Spot, pos: str, class_equity: list[float], need: float | None) -> StrategyGrid | None:
    """A strategy grid from equity alone (fold / call / raise against the price, or check / bet): clearly a rule of
    thumb, used when there is no solver result. `class_equity` is the 169-entry list of a range profile."""
    from tinyfelt.analysis.equity import holdings
    try:
        g = to_grid(holdings(spot)[pos])
    except (SpotError, KeyError):
        return None
    cats: list[list[float]] = []
    weights: list[float] = []
    for i in range(13):
        for j in range(13):
            e = class_equity[i * 13 + j]
            weights.append(min(1.0, g[i][j]) if e >= 0 else 0.0)
            if e < 0:
                cats.append([0.0, 0.0, 0.0])
            elif need:
                if e < need - 0.03:
                    cats.append([1.0, 0.0, 0.0])
                else:
                    r = max(0.0, min(1.0, (e - (need + 0.12)) / 0.15))
                    cats.append([0.0, 1 - r, r])
            else:
                b = max(0.0, min(1.0, (e - 0.5) / 0.25))
                cats.append([0.0, 1 - b, b])
    return StrategyGrid(0, spot.street, ["fold", "call", "raise"], cats, weights, False)
