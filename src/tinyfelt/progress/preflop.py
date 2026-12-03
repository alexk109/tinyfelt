"""Preflop report: how your real preflop play compares with the charts the bots use.

From the hero's stored hands, per table size (6-max / heads-up), position and situation (raise first in, limped pot,
facing an open, open got 3-bet, facing a 4-bet) it builds a 13x13 grid of what you actually did per hand class
(fold / call / raise counts) next to the chart's ideal frequencies, classifies the difference per cell (too loose,
too tight, wrong action) and lists the costliest single decisions with a link back to the hand.

Chart lookups are the same as the bots' (`ranges.charts.preflop_range`, `chart_for(table size)`, the stack-depth
factor); hands played at push/fold depth (<= 20 bb) are skipped because the charts do not apply there.
The cost per mistake is a rough estimate in bb (see ``mistake_cost``), not a solver number."""
from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, NamedTuple

from tinyfelt.bots.base import classify_preflop
from tinyfelt.bots.preflop import depth_factor, scale_range
from tinyfelt.coach.rangeview import cell_label
from tinyfelt.ranges import pushfold
from tinyfelt.ranges.charts import POSITIONS, chart_for, preflop_range
from tinyfelt.ranges.range import norm_combo, to_grid
from tinyfelt.review.core import DEVIATION_FREQ

from .stats import DAY, mode_ok

SCENARIOS = ["open", "limped", "vs_open", "vs_3bet", "vs_4bet"]
TABLES = ["6max", "5max", "4max", "3max", "hu"]
MIN_SAMPLES = 3          # a cell needs this many hands before it is judged
DIFF_LIMIT = 0.4         # how far your play must be from the chart (in frequency) to count as off
GRID = 13
_RANK_ROW = {r: i for i, r in enumerate("AKQJT98765432")}
FOLD, CALL, RAISE = 0, 1, 2
KINDS = {"fold": FOLD, "call": CALL, "raise": RAISE}


def class_cell(combo: str) -> tuple[int, int]:
    """Grid (row, col) of a 4-char combo: pairs on the diagonal, suited above, offsuit below."""
    c = norm_combo(combo)
    i, j = _RANK_ROW[c[0]], _RANK_ROW[c[2]]
    if i == j:
        return i, i
    return (i, j) if c[1] == c[3] else (j, i)


class _Act(NamedTuple):
    seat: int
    kind: str


# --------------------------------------------------------------------------- chart lookup
Grid = list[list[float]]


@lru_cache(maxsize=512)
def _ideal(table: str, pos: str, scen: str, villain: str | None, size: str | None, depth: float
           ) -> tuple[tuple[tuple[float, ...], ...], tuple[tuple[float, ...], ...]]:
    ch = "hu_100bb" if table == "hu" else f"{table}_100bb"
    if scen in ("open", "limped"):
        lookup = "BTN" if (pos == "BB" or table == "hu") else pos
        r3, rc = preflop_range(lookup, "open", chart=ch), {}
    elif scen == "vs_open":
        r3 = preflop_range(pos, "vs_open", opener=villain, action="3bet", chart=ch, size=size)
        rc = preflop_range(pos, "vs_open", opener=villain, action="call", chart=ch, size=size)
    elif scen == "vs_3bet":
        r3 = preflop_range(pos, "vs_3bet", threebettor=villain, action="4bet", chart=ch)
        rc = preflop_range(pos, "vs_3bet", threebettor=villain, action="call", chart=ch)
    else:
        r3 = preflop_range(pos, "vs_4bet", action="5bet", chart=ch)
        rc = preflop_range(pos, "vs_4bet", action="call", chart=ch)
    if depth < 1.0 and scen in ("vs_open", "vs_3bet"):
        r3 = scale_range(r3, depth)
    g3, gc = to_grid(r3), to_grid(rc)
    raise_g = [[min(1.0, g3[i][j]) for j in range(GRID)] for i in range(GRID)]
    call_g = [[min(gc[i][j], 1.0 - raise_g[i][j]) for j in range(GRID)] for i in range(GRID)]
    return tuple(map(tuple, raise_g)), tuple(map(tuple, call_g))


def ideal_freqs(table: str, pos: str, scen: str, villain: str | None = None, size: str | None = None,
                eff_bb: float = 100.0) -> tuple[Grid, Grid]:
    """Chart (raise, call) frequency grids [row][col] for one situation. ``table``: '6max' | 'hu' (the bots'
    table-size lookup); ``villain``: the opener (vs_open) or the 3-bettor (vs_3bet); ``size='big'`` picks the
    heads-up big-open variant; ``eff_bb`` applies the same stack-depth factor as the bots."""
    r, c = _ideal(table, pos, scen, villain, size, round(depth_factor(eff_bb), 2))
    return [list(x) for x in r], [list(x) for x in c]


# --------------------------------------------------------------------------- cell judgement
def classify_cell(counts: list[int] | tuple[int, ...], raise_f: float, call_f: float) -> str:
    """'few' (too few hands) | 'ok' | 'loose' (plays more often than the chart) | 'tight' (less often) |
    'action' (plays as often but calls where the chart raises or the other way round)."""
    n = sum(counts)
    if n < MIN_SAMPLES:
        return "few"
    a_play = (counts[CALL] + counts[RAISE]) / n
    a_raise = counts[RAISE] / n
    d_play = a_play - (raise_f + call_f)
    if d_play >= DIFF_LIMIT:
        return "loose"
    if d_play <= -DIFF_LIMIT:
        return "tight"
    if abs(a_raise - raise_f) >= DIFF_LIMIT and a_play > 0:
        return "action"
    return "ok"


def mistake_cost(kind: str, severity: float, put_in_bb: float) -> float:
    """Rough bb estimate of one off-chart decision: severity (1 - chart frequency of the action you chose) times a
    typical size. Playing a hand the chart folds costs a share of what you put in; folding a hand the chart plays
    gives up about half a big blind; calling instead of raising (or the reverse) is a smaller leak."""
    base = {"loose": 0.4 * max(1.0, put_in_bb), "tight": 0.6, "action": 0.3}[kind]
    return severity * base


# --------------------------------------------------------------------------- report model
@dataclass
class Situation:
    """One (table, position, situation): your counts and the chart per hand class."""
    table: str
    pos: str
    scen: str
    n: int = 0
    counts: list[list[list[int]]] = field(default_factory=lambda: [[[0, 0, 0] for _ in range(GRID)] for _ in range(GRID)])
    opp: Counter = field(default_factory=Counter)        # (villain, size, depth) -> times you faced it
    villains: Counter = field(default_factory=Counter)
    cost: float = 0.0
    off: int = 0                                          # decisions off the chart
    _ideal: tuple[Grid, Grid] | None = None

    def ideal(self) -> tuple[Grid, Grid]:
        """Chart grids pooled over the openers / sizes you actually faced (uniform over the chart if none)."""
        if self._ideal is None:
            keys = self.opp or Counter({(None, None, 1.0): 1})
            tot = sum(keys.values())
            rg: Grid = [[0.0] * GRID for _ in range(GRID)]
            cg: Grid = [[0.0] * GRID for _ in range(GRID)]
            for (v, size, depth), w in keys.items():
                r, c = _ideal(self.table, self.pos, self.scen, v, size, depth)
                for i in range(GRID):
                    for j in range(GRID):
                        rg[i][j] += r[i][j] * w / tot
                        cg[i][j] += c[i][j] * w / tot
            self._ideal = (rg, cg)
        return self._ideal

    def status(self, i: int, j: int) -> str:
        r, c = self.ideal()
        return classify_cell(self.counts[i][j], r[i][j], c[i][j])


@dataclass
class Mistake:
    hand_id: int
    action_index: int
    hand_no: int | None
    table: str
    pos: str
    scen: str
    hole: str
    chosen: str
    kind: str                 # loose | tight | action
    chart: dict[str, float]
    cost_bb: float
    villain: str | None = None


@dataclass
class PosSummary:
    """Your VPIP / PFR over first decisions at this position next to what the chart plays."""
    table: str
    pos: str
    n: int = 0
    vpip: int = 0
    pfr: int = 0
    chart_vpip: float = 0.0     # sums of chart frequencies (divide by n)
    chart_pfr: float = 0.0

    def rates(self) -> tuple[float, float, float, float]:
        n = max(1, self.n)
        return self.vpip / n, self.pfr / n, self.chart_vpip / n, self.chart_pfr / n


@dataclass
class PreflopReport:
    hands: int = 0                  # hero hands considered (after filters)
    decisions: int = 0              # preflop decisions judged against a chart
    skipped_short: int = 0          # decisions at push/fold depth, not judged
    situations: dict[tuple[str, str, str], Situation] = field(default_factory=dict)
    summaries: dict[tuple[str, str], PosSummary] = field(default_factory=dict)
    mistakes: list[Mistake] = field(default_factory=list)

    def tabs(self) -> list[tuple[str, str]]:
        """(table, position) pairs with data, in table order."""
        keys = {(t, p) for t, p, _ in self.situations}
        return sorted(keys, key=lambda k: (TABLES.index(k[0]), POSITIONS.index(k[1]) if k[1] in POSITIONS else 9))

    def situations_at(self, table: str, pos: str) -> list[Situation]:
        return [self.situations[(table, pos, s)] for s in SCENARIOS if (table, pos, s) in self.situations]

    def top_mistakes(self, k: int = 10) -> list[Mistake]:
        return sorted(self.mistakes, key=lambda m: -m.cost_bb)[:k]


def _hero_hand(h: dict[str, Any]) -> tuple[int, dict[int, str], str | None] | None:
    humans = h.get("human_seats") or []
    if not humans:
        return None
    hero = humans[0]
    pos: dict[int, str] = {}
    hole = None
    for e in h["events"]:
        if e["type"] == "HandStarted":
            pos = {s["seat"]: s["position"] for s in e["seats"]}
        elif e["type"] == "HoleCardsDealt" and e["seat"] == hero:
            hole = "".join(e["cards"])
        if hole and pos:
            break
    return (hero, pos, hole) if hole and pos else None


def scenario_of(pf: dict[str, Any]) -> str:
    sc = pf["scenario"]
    if sc == "open":
        return "limped" if pf["limpers"] > 0 else "open"
    if sc == "vs_3bet" and not pf["hero_is_opener"]:
        return "vs_4bet"          # the bots treat a cold 3-bet like a 4-bet spot
    return sc


def analyse_hand(rep: PreflopReport, h: dict[str, Any], hand_id: int) -> None:
    """Add one hand history's hero preflop decisions to the report."""
    info = _hero_hand(h)
    if info is None:
        return
    hero, positions, hole = info
    cfg = h["config"]
    n = len(cfg["stacks"])
    table = "hu" if n == 2 else f"{min(n, 6)}max"
    bb = cfg.get("bb") or 100
    others = [s for i, s in enumerate(cfg["stacks"]) if i != hero]
    eff = min(cfg["stacks"][hero], max(others)) / bb
    depth = round(depth_factor(eff), 2)
    rep.hands += 1
    acts: list[_Act] = []
    first = True
    ai = -1
    for e in h["events"]:
        if e["type"] != "ActionTaken":
            continue
        ai += 1
        if e["street"] != "preflop":
            break
        if e["seat"] != hero:
            acts.append(_Act(e["seat"], e["kind"]))
            continue
        kind = e["kind"]
        if kind != "check":
            pf = classify_preflop(acts, hero, pos_list_by_seat(positions, n))  # type: ignore[arg-type]
            _judge(rep, hand_id, h.get("hand_no"), ai, table, positions[hero], hole, e, pf, eff, depth, bb, first)
            first = False
        acts.append(_Act(hero, kind))


def pos_list_by_seat(positions: dict[int, str], n: int) -> list[str]:
    return [positions.get(s, "?") for s in range(n)]


def _judge(rep: PreflopReport, hand_id: int, hand_no: int | None, ai: int, table: str, pos: str, hole: str,
           e: dict[str, Any], pf: dict[str, Any], eff: float, depth: float, bb: int, first: bool) -> None:
    if pushfold.is_push_fold(eff):
        rep.skipped_short += 1
        return
    scen = scenario_of(pf)
    villain = pf["opener_pos"] if scen == "vs_open" else pf["last_raiser_pos"] if scen == "vs_3bet" else None
    size = None
    if table == "hu" and scen == "vs_open":
        size = "big" if e["to_call_before"] >= 2.4 * bb else None   # facing >= 3.4bb total
    key = (table, pos, scen)
    sit = rep.situations.get(key)
    if sit is None:
        sit = rep.situations[key] = Situation(table, pos, scen)
    rg, cg = _ideal(table, pos, scen, villain, size, depth)
    i, j = class_cell(hole)
    kind = e["kind"]
    sit.counts[i][j][KINDS[kind]] += 1
    sit.n += 1
    sit.opp[(villain, size, depth)] += 1
    if villain:
        sit.villains[villain] += 1
    sit._ideal = None
    rep.decisions += 1
    r_f, c_f = rg[i][j], cg[i][j]
    fr = {"raise": r_f, "call": c_f, "fold": max(0.0, 1.0 - r_f - c_f)}
    if first:
        s = rep.summaries.setdefault((table, pos), PosSummary(table, pos))
        s.n += 1
        s.vpip += kind != "fold"
        s.pfr += kind == "raise"
        s.chart_vpip += r_f + c_f
        s.chart_pfr += r_f
    f = fr[kind]
    if f >= DEVIATION_FREQ:
        return
    sev = 1.0 - f
    if kind == "fold":
        mk = "tight"
    elif fr["fold"] > max(r_f, c_f):
        mk = "loose"
    else:
        mk = "action"
    put_in = (e["amount"] if kind == "raise" else e["to_call_before"]) / bb
    cost = mistake_cost(mk, sev, put_in)
    sit.cost += cost
    sit.off += 1
    rep.mistakes.append(Mistake(hand_id, ai, hand_no, table, pos, scen, hole, kind, mk, fr, cost, villain))


def preflop_report(store: Any, days: float | None = None, mode: str | None = None,
                   now: float | None = None) -> PreflopReport:
    """Aggregate the hero's preflop decisions. ``days`` and ``mode`` ('hu' | '6max' | None) filter like Progress."""
    since = None if days is None else (now or time.time()) - days * DAY
    ids = {r["id"] for r in store.hand_rows() if r["hero_seat"] is not None
           and (since is None or r["started_at"] >= since) and mode_ok(r["n_players"], mode)}
    rep = PreflopReport()
    for h in store.iter_hands(since=since):
        if h["db_id"] in ids:
            analyse_hand(rep, h, h["db_id"])
    return rep


# --------------------------------------------------------------------------- plain words
SCENARIO_NAMES = {"open": "Raise first in", "limped": "After limpers", "vs_open": "Facing an open",
                  "vs_3bet": "Your open got 3-bet", "vs_4bet": "Facing a 4-bet"}
BB_NAMES = {"vs_open": "Defending the big blind"}
KIND_NAMES = {"loose": "too loose", "tight": "too tight", "action": "wrong action"}


def scenario_name(scen: str, pos: str = "") -> str:
    return (BB_NAMES.get(scen) if pos == "BB" else None) or SCENARIO_NAMES[scen]


def cell_sentence(sit: Situation, i: int, j: int) -> str:
    """One plain line about a cell, e.g. 'A5s: you raised 2 of 5; chart raises 60%, calls 0%'."""
    c = sit.counts[i][j]
    r, cl = sit.ideal()
    n = sum(c)
    if not n:
        return f"{cell_label(i, j)}: not dealt here yet. Chart: raise {r[i][j]:.0%}, call {cl[i][j]:.0%}"
    return (f"{cell_label(i, j)}: you folded {c[FOLD]}, called {c[CALL]}, raised {c[RAISE]} of {n}. "
            f"Chart: raise {r[i][j]:.0%}, call {cl[i][j]:.0%}")
