"""Analysis of a Spot: equity, HU solver strategy + EVs, multiway heuristics, what-if diffs, next-card table.
Pure core: returns plain dataclasses (``to_dict`` gives JSON)."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Callable

from tinyfelt.coach.rangeview import StrategyGrid, grid_from_output
from tinyfelt.ranges.charts import preflop_range
from tinyfelt.ranges.range import Range, norm_combo, remove_cards, serialize
from tinyfelt.solver.client import SolverClient

from .equity import EquityResult, RangeProfile, equity, holdings, range_profile
from .spot import Spot, SpotError, full_range

HERO_EXTRA_W = 0.05
MIN_W = 0.02
DECK = [r + s for r in "23456789TJQKA" for s in "shdc"]


@dataclass
class HandStrategy:
    hand: str
    actions: list[str]
    mix: list[float]
    ev: list[float]             # chips, relative semantics (differences are meaningful)
    loss: list[float]           # best ev - ev, chips
    best: str


@dataclass
class Strategy:
    actor: str
    street: str
    actions: list[str]
    freq: list[float]           # range-wide action frequencies (reach-weighted)
    ev: list[float]             # range EV per action (chips; compare differences only)
    exploitability_pct: float
    iterations: int
    cached: bool
    hand: HandStrategy | None = None
    grid: StrategyGrid | None = None
    notes: list[str] = field(default_factory=list)


@dataclass
class Analysis:
    spot: dict[str, Any]
    street: str
    hero: str
    to_act: str | None
    equity: EquityResult
    pot_now: int
    to_call: int
    required_equity: float | None
    profiles: dict[str, RangeProfile] = field(default_factory=dict)
    strategy: Strategy | None = None
    suggestion: str = ""
    approximate: bool = False
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ------------------------------------------------------------------ solver
def _solver_range(spot: Spot, pos: str) -> Range:
    """Range the solver should use for `pos`: given range, else chart open range (known hole alone would make the
    opponent exploit it), always containing the known hole."""
    p = spot.player(pos)
    r = spot.player_range(pos)
    if r is None:
        r = preflop_range(pos, "open") if p.hole else full_range()
        r = dict(r) or full_range()
    r = {c: w for c, w in remove_cards(r, spot.board_cards).items() if w >= MIN_W}
    if p.hole:
        h = p.hole_cards()
        if not set(h) & set(spot.board_cards):
            combo = norm_combo(h[0] + h[1])
            r.setdefault(combo, HERO_EXTRA_W)
    return r


def solver_request(spot: Spot, iterations: int | None = None) -> tuple[dict[str, Any] | None, str]:
    """(request, reason-if-none) for the current node; HU postflop only."""
    if len(spot.board_cards) < 3:
        return None, "preflop spots are not solved (equity only)"
    st = spot.bet_state()
    if st.folded or len(spot.players) != 2:
        return None, "solver strategy needs a heads-up node"
    if st.over:
        return None, "betting is closed on this street (use the next-card table)"
    oop, ip = spot.ordered()
    eff = min(p.stack for p in spot.players)
    if eff <= 0 or spot.pot <= 0:
        return None, "no stack or pot"
    path: list[str] = []
    bet = False
    for a in spot.history:
        if a.kind == "raise":
            path.append(("raise:" if bet else "bet:") + str(a.amount))
            bet = True
        else:
            path.append(a.kind)
    req: dict[str, Any] = {"board": spot.board, "pot": spot.pot, "eff_stack": eff,
                           "oop_range": serialize(_solver_range(spot, oop.position)),
                           "ip_range": serialize(_solver_range(spot, ip.position)), "action_path": path}
    if spot.sizes:
        req["sizes"] = {st: dict(spot.sizes) for st in ("flop", "turn", "river")}
    if iterations:
        req["max_iterations"] = iterations
    return req, ""


def _strategy(spot: Spot, out: dict[str, Any], actor: str, cached: bool) -> Strategy:
    actions = out["actions"]
    hands = out.get("hands", {})
    tot = sum(float(r.get("weight", 1.0)) for r in hands.values()) or 1.0
    freq = [sum(float(r.get("weight", 1.0)) * float(r["strategy"][i]) for r in hands.values()) / tot
            for i in range(len(actions))]
    ev = [float(x) for x in out.get("range_ev", [0.0] * len(actions))]
    grid = grid_from_output(out, actor, spot.street, cached)
    st = Strategy(actor, spot.street, actions, freq, ev, float(out.get("exploitability_pct", 0.0)),
                  int(out.get("iterations", 0)), cached, None, grid,
                  ["EVs are only meaningful as differences between actions"])
    p = spot.player(actor)
    if p.hole:
        h = p.hole_cards()
        norm = {norm_combo(k): v for k, v in hands.items()}
        row = norm.get(norm_combo(h[0] + h[1]))
        if row:
            evs = [float(x) for x in row["ev"]]
            best = max(range(len(evs)), key=lambda i: evs[i])
            st.hand = HandStrategy("".join(h), actions, [float(x) for x in row["strategy"]], evs,
                                   [evs[best] - e for e in evs], actions[best])
    return st


def suggestion(spot: Spot, eq: float, to_call: int, pot_now: int, hero: str) -> str:
    """Heuristic advice from equity vs fair share and pot odds. Approximate (ignores implied odds, realisation)."""
    n = len(spot.players)
    fair = 1.0 / n
    if to_call > 0:
        need = to_call / (pot_now + to_call)
        if eq >= max(need, fair) * 1.5:
            return f"raise or call: you win {eq:.0%} of the time, far more than the {need:.0%} a call needs"
        if eq >= need * 1.05:
            return f"call: you win {eq:.0%} of the time, more than the {need:.0%} a call needs"
        if eq >= need * 0.85:
            return (f"close: you win {eq:.0%} and a call needs {need:.0%}, so it depends on what you can win "
                    f"on later streets")
        return f"fold: you win {eq:.0%} of the time but a call needs {need:.0%}"
    if eq >= fair * 1.6:
        return f"bet for value: you win {eq:.0%} of the time; an even share is {fair:.0%}"
    if eq >= fair * 1.05:
        return f"check or bet small: you win {eq:.0%}, a little more than an even share of {fair:.0%}"
    return f"check: you win {eq:.0%}, no more than an even share of {fair:.0%}"


# ------------------------------------------------------------------ analyze
def analyze(spot: Spot, client: SolverClient | None = None, samples: int = 30000, solve: bool = True,
            profile: bool = True, iterations: int | None = None, timeout: float | None = None,
            seed: int | None = None) -> Analysis:
    """Full analysis. `client` None = no solver (equity/heuristics only)."""
    spot.validate()
    hero = spot.hero_pos
    st = spot.bet_state()
    eq = equity(spot, samples=samples, seed=seed)
    pot_now = spot.pot_now
    to_call = st.to_call(hero) if st.to_act == hero else 0
    need = to_call / (pot_now + to_call) if to_call else None
    a = Analysis(spot.to_dict(), spot.street, hero, st.to_act, eq, pot_now, to_call, need)
    if profile:
        for p in spot.players:
            a.profiles[p.position] = range_profile(spot, p.position)
    hu = len(spot.players) == 2 and not st.folded
    actor = st.to_act
    if hu and actor and len(spot.board_cards) >= 3:
        req, why = solver_request(spot, iterations)
        if req is None:
            a.notes.append(why)
        elif client is None or not solve:
            a.notes.append("solver not run" if client is None else "solver skipped")
            cached = client.peek(req) if client is not None else None
            if cached:
                a.strategy = _strategy(spot, cached, actor, True)
        else:
            out = client.solve(req, timeout=timeout)
            if out is None:
                a.notes.append(f"solver unavailable ({client.last_fail or 'failed'}); heuristic only")
            else:
                a.strategy = _strategy(spot, out, actor, client.last_cached)
                if actor != hero:
                    a.notes.append(f"strategy shown is for {actor} (to act), not {hero}")
    if a.strategy is None:
        a.approximate = True
        if len(spot.players) > 2 or st.folded:
            a.notes.append("multiway: equity + pot odds heuristic only, approximate")
        he = eq.players[hero].equity
        a.suggestion = suggestion(spot, he, spot.to_call(hero), pot_now, hero)
    return a


# ------------------------------------------------------------------ what-if
@dataclass
class WhatIf:
    change: dict[str, str]
    base: Analysis
    alt: Analysis
    equity_delta: dict[str, float]
    freq_delta: dict[str, float]          # action name -> alt freq - base freq (range-wide), common actions
    ev_delta: dict[str, float]            # action name -> alt ev - base ev (chips)
    hand_ev_delta: dict[str, float]
    only_base: list[str]
    only_alt: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def what_if(spot: Spot, change: dict[str, str], client: SolverClient | None = None, **kw: Any) -> WhatIf:
    """Analyze `spot` and the spot with one input changed (see ``Spot.modified``), and diff the results."""
    base = analyze(spot, client, **kw)
    alt = analyze(spot.modified(change), client, **kw)
    ed = {p: alt.equity.players[p].equity - e.equity for p, e in base.equity.players.items()
          if p in alt.equity.players}
    fd: dict[str, float] = {}
    vd: dict[str, float] = {}
    hd: dict[str, float] = {}
    ob: list[str] = []
    oa: list[str] = []
    if base.strategy and alt.strategy:
        b, c = base.strategy, alt.strategy
        for i, n in enumerate(b.actions):
            if n in c.actions:
                j = c.actions.index(n)
                fd[n] = c.freq[j] - b.freq[i]
                vd[n] = (c.ev[j] - max(c.ev)) - (b.ev[i] - max(b.ev))   # relative to each solve's best action
            else:
                ob.append(n)
        oa = [n for n in c.actions if n not in b.actions]
        if b.hand and c.hand:
            for i, n in enumerate(b.hand.actions):
                if n in c.hand.actions:
                    j = c.hand.actions.index(n)
                    hd[n] = (c.hand.ev[j] - max(c.hand.ev)) - (b.hand.ev[i] - max(b.hand.ev))
    return WhatIf(change, base, alt, ed, fd, vd, hd, ob, oa)


# ------------------------------------------------------------------ next card
RUNOUT_EXACT = 150_000          # beyond this a next card is sampled: 47 cards must come back in about a second
@dataclass
class RunoutRow:
    card: str
    equity: dict[str, float]
    delta: float                  # hero equity change vs the current board
    freq: dict[str, float] = field(default_factory=dict)    # strategy shift (name -> freq), if solved
    note: str = ""


def runouts(spot: Spot, client: SolverClient | None = None, with_strategy: bool = False, samples: int = 2000,
            progress: Callable[[RunoutRow], None] | None = None, iterations: int | None = 40,
            timeout: float | None = 30.0) -> list[RunoutRow]:
    """Every possible next card (turn on a flop board, river on a turn board) with equities, sorted by hero's
    equity change (best first). `with_strategy` also solves each next node (slow on turns)."""
    spot.validate()
    hero = spot.hero_pos
    base = equity(spot, samples=samples, seed=1, exact_limit=RUNOUT_EXACT).players[hero].equity
    rows: list[RunoutRow] = []
    used = set(spot.board_cards) | {c for cs in spot.known_holes().values() for c in cs}
    for card in DECK:
        if card in used:
            continue
        nxt = spot.next_street(card)
        if hero not in nxt.positions:
            continue
        eq = equity(nxt, samples=samples, seed=1, exact_limit=RUNOUT_EXACT)
        row = RunoutRow(card, {p: e.equity for p, e in eq.players.items()}, eq.players[hero].equity - base)
        if with_strategy and client is not None:
            try:
                a = analyze(nxt, client, samples=2000, profile=False, iterations=iterations, timeout=timeout)
                if a.strategy:
                    row.freq = dict(zip(a.strategy.actions, a.strategy.freq))
            except SpotError as e:
                row.note = str(e)
        rows.append(row)
        if progress:
            progress(row)
    rows.sort(key=lambda r: -r.delta)
    return rows
