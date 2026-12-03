"""Bot building blocks: Profile, DecisionContext, Policy protocol, preflop classification."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Protocol

from tinyfelt.engine.events import ActionTaken
from tinyfelt.engine.hand import Action, HandEngine, Legal
from tinyfelt.ranges.range import Range


@dataclass
class Profile:
    """Style parameters (PLAN Phase 5). Defaults are TAG-ish. Multipliers are 1.0 = neutral."""
    name: str = "TAG"
    # preflop (targets are nominal; the chart bot scales chart ranges by target/nominal)
    vpip_target: float = 0.24
    pfr_target: float = 0.18
    threebet_target: float = 0.08
    limp_freq: float = 0.0          # prob. of limping a hand it would otherwise fold (when unopened)
    cold_call_widen: float = 1.0    # multiplier on calling ranges facing a raise
    range_scale: float = 1.0        # global widen (>1) / tighten (<1) of all chart ranges
    # postflop
    aggression: float = 1.0         # multiplier: lowers bet/raise thresholds, raises bluff/raise freq
    cbet_freq: float = 0.65
    fold_to_cbet: float = 0.45      # 0.45 = neutral; higher folds more to c-bets
    bluff_freq: float = 0.5
    call_threshold_shift: float = 0.0   # added to required equity (+ = tighter calls)
    value_threshold_shift: float = 0.0  # added to value-bet threshold (+ = fewer value bets)
    sizing_set: tuple[float, ...] = (0.33, 0.66, 1.0)  # pot fractions
    noise: float = 0.02             # stdev of Gaussian noise added to equity
    tilt: dict[str, float] = field(default_factory=dict)  # theta per action for solver distortion
    mdf_scale: float = 0.0          # >0: defend this fraction of MDF by range rank (strong policy)
    bluff_boost: float = 1.0        # multiplier on the strong policy's bet-bluff mass
    mw_defend: float = 1.0          # multiway scale on mdf_scale (less defence with several opponents)
    strong: bool = False            # use the range-based strong postflop logic (reg/pro/gto)
    realize: float = 0.0            # equity-realisation haircut on calls for hands without showdown value/draws
    flop_call: float = 0.0          # extra required-equity margin when calling flop bets
    think_n: int = 0                # >0: Monte-Carlo rollout worlds per decision (strong policy)
    think_streets: str = "river"    # streets where rollouts may override the heuristic (letters f/t/r)
    think_raise: bool = False       # allow rollouts to override into a bet/raise
    think_scale: float = 0.0        # share of the perf tier's rollout budget this level uses (gto 1, pro less)
    think_margin: float = 0.05      # override the heuristic only if a candidate wins by this many pots
    sloppy: float = 0.0             # per-decision prob. of falling back to the legacy honest logic
    think_fold_rank: float = 1.01   # rollouts may turn a call into a fold only when our hand's rank in our own range is below this
    raise_scale: float = 1.0        # multiplier on the strong policy's raise-when-facing-a-bet probabilities
    trk_chart: str = ""             # experiments: track opponent ranges with this chart instead of chart_for(n)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


NOMINAL = {"pfr": 0.18, "vpip": 0.24, "threebet": 0.10}


@dataclass
class DecisionContext:
    seat: int
    position: str
    hole: list[str]
    board: list[str]
    street: str
    pot: int
    to_call: int
    legal: Legal
    stacks: list[int]            # current stacks by seat
    bets: list[int]              # current street bets by seat
    n_active: int                # players still in hand (incl. hero)
    opponents: list[int]         # active opponent seats
    positions: list[str]         # position by seat
    button: int
    bb: int
    preflop: dict[str, Any]      # classify_preflop() result (as of now)
    street_actions: list[ActionTaken]
    preflop_aggressor: int | None
    opp_ranges: dict[int, Range]  # postflop only (empty preflop)
    in_position: bool
    engine: Any = None           # live engine (read-only use; for solver spot building)

    @property
    def stack(self) -> int:
        return self.stacks[self.seat]

    @property
    def eff_stack(self) -> int:
        """Hero stack+bet vs the largest live opponent stack+bet, minus nothing (chips behind + street bet)."""
        opp = max((self.stacks[o] + self.bets[o] for o in self.opponents), default=0)
        return min(self.stack + self.bets[self.seat], opp)


class Policy(Protocol):
    def decide(self, ctx: DecisionContext) -> tuple[Action, dict[str, Any]]: ...


_ORDER = {"SB": 0, "BB": 1, "UTG": 2, "HJ": 3, "CO": 4, "BTN": 5}


def postflop_order(positions: list[str], seat: int) -> int:
    """Higher = acts later postflop."""
    if len(positions) == 2:
        return 1 if positions[seat] == "BTN" else 0
    return _ORDER[positions[seat]]


def classify_preflop(actions: list[ActionTaken], seat: int, positions: list[str]) -> dict[str, Any]:
    """Describe the preflop situation facing `seat` from the preflop action list.

    scenario: open (no raise yet; `limpers` counts limps) | vs_open (1 raise) | vs_3bet (2 raises)
    | vs_4bet (3+ raises). `hero_is_opener` is True if seat made the first raise.
    """
    raises = [a for a in actions if a.kind == "raise"]
    n = len(raises)
    limpers = sum(1 for a in actions if a.kind == "call") if n == 0 else 0
    callers = 0
    if n:
        idx = actions.index(raises[-1])
        callers = sum(1 for a in actions[idx + 1:] if a.kind == "call")
    opener = raises[0].seat if raises else None
    last = raises[-1].seat if raises else None
    scenario = ["open", "vs_open", "vs_3bet"][n] if n < 3 else "vs_4bet"
    return {
        "scenario": scenario, "n_raises": n, "limpers": limpers, "callers": callers,
        "opener": opener, "opener_pos": positions[opener] if opener is not None else None,
        "last_raiser": last, "last_raiser_pos": positions[last] if last is not None else None,
        "hero_is_opener": opener == seat, "hero_raised": any(a.seat == seat for a in raises),
    }


def build_context(eng: HandEngine, seat: int, tracker: Any = None) -> DecisionContext:
    from .range_tracker import get_tracker
    active = eng.live_seats
    pre = eng.action_log["preflop"]
    pf = classify_preflop(pre, seat, eng.positions)
    raises = [a for a in pre if a.kind == "raise"]
    street = eng.street
    opp = [s for s in active if s != seat]
    ranges: dict[int, Range] = {}
    if street != "preflop":
        tr = tracker or get_tracker(eng)
        tr.sync(eng)
        ranges = {s: tr.range_for(s) for s in opp}
    pos = eng.positions
    ip = all(postflop_order(pos, seat) > postflop_order(pos, o) for o in opp) if opp else True
    return DecisionContext(
        seat=seat, position=pos[seat], hole=eng.hole(seat), board=eng.board, street=street,
        pot=eng.pot, to_call=eng.legal().call_amount, legal=eng.legal(), stacks=eng.stacks,
        bets=[eng.bet(s) for s in range(eng.n)], n_active=len(active), opponents=opp,
        positions=pos, button=eng.button, bb=eng.bb, preflop=pf,
        street_actions=list(eng.action_log[street]),
        preflop_aggressor=raises[-1].seat if raises else None, opp_ranges=ranges, in_position=ip, engine=eng)


def clamp_raise(lg: Legal, to: int) -> Action | None:
    if lg.min_raise_to is None or lg.max_raise_to is None:
        return None
    return Action("raise", max(lg.min_raise_to, min(lg.max_raise_to, int(to))))
