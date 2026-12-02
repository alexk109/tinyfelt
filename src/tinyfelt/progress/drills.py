"""Drills: reconstruct a postflop spot_key (street|potType|IP/OOP|facing[|MW]) as a legal 6-max table state.

A scripted preflop (open / 3bet / 4bet + calls, everyone else folds) and scripted earlier streets lead to the
node; the hero combo is sampled from the range tracker's estimate of hero's range at that node (so it is a hand that
commonly appears there). Grading reuses ``review_hand`` (solver mix + EV loss heads-up, equity verdict multiway)."""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any

from tinyfelt.bots.base import postflop_order
from tinyfelt.bots.range_tracker import get_tracker
from tinyfelt.engine.hand import Action, HandEngine, replay
from tinyfelt.engine.positions import pk_to_seat, position_names
from tinyfelt.ranges.range import sample
from tinyfelt.review.core import DecisionReview, postflop_spot_key, review_hand
from tinyfelt.solver.client import SolverClient

HERO = 0
N = 6
STACK = 10000
BB = 100
PF_ORDER = ["UTG", "HJ", "CO", "BTN", "SB", "BB"]
STREET_LEN = {"flop": 3, "turn": 4, "river": 5}
BEST_LOSS_BB = 0.05
DEFAULT_NAMES = ["You", "reg", "pro", "gto", "rec", "fish"]
FRACS = (0.33, 0.5, 0.75, 1.0)
DECK = [r + s for r in "23456789TJQKA" for s in "shdc"]


@dataclass
class SpotKey:
    street: str
    pot: str
    ip: bool
    facing: str
    mw: bool

    @classmethod
    def parse(cls, key: str) -> "SpotKey":
        p = key.split("|")
        if len(p) < 4 or p[0] not in STREET_LEN or p[1] not in ("SRP", "3BP", "4BP") \
                or p[2] not in ("IP", "OOP") or p[3] not in ("first_to_act", "facing_check", "facing_bet"):
            raise ValueError(f"unsupported spot_key {key!r}")
        return cls(p[0], p[1], p[2] == "IP", p[3], len(p) > 4 and p[4] == "MW")


@dataclass
class DrillSpot:
    spot_key: str
    history: dict[str, Any]      # partial hand history up to hero's decision (replayable)
    hero: int
    hole: list[str]
    board: list[str]
    hu: bool

    def engine(self) -> HandEngine:
        return replay(self.history)


def _pf_roles(sk: SpotKey, rng: random.Random) -> tuple[str, str, str | None, str]:
    """(opener position, responder position, extra caller or None, hero position)."""
    cands: list[tuple[str, str, str | None, str]] = []
    for ai, a in enumerate(PF_ORDER):
        for b in PF_ORDER[ai + 1:]:
            extras: list[str | None] = [None]
            if sk.mw:
                if sk.pot != "SRP":
                    continue
                extras = [c for c in PF_ORDER[ai + 1:] if c != b]
            for c in extras:
                live = [a, b] + ([c] if c else [])
                for hp in live:
                    if all(_po(hp) > _po(o) for o in live if o != hp) == sk.ip:
                        cands.append((a, b, c, hp))
    if not cands:
        raise ValueError("no table layout for this spot")
    return rng.choice(cands)


def _po(pos: str) -> int:
    return {"SB": 0, "BB": 1, "UTG": 2, "HJ": 3, "CO": 4, "BTN": 5}[pos]


def _clamp(eng: HandEngine, to: int) -> Action:
    lg = eng.legal()
    assert lg.min_raise_to is not None and lg.max_raise_to is not None
    return Action("raise", max(lg.min_raise_to, min(lg.max_raise_to, int(to))))


def _script(sk: SpotKey, eng: HandEngine, a_seat: int, b_seat: int, c_seat: int | None, rng: random.Random,
            cbet: bool, bet_fracs: dict[str, float]) -> bool:
    """Drive ``eng`` to hero's decision. True if reached."""
    in_pot = {a_seat, b_seat} | ({c_seat} if c_seat is not None else set())
    n_pf_raise = {"SRP": 1, "3BP": 2, "4BP": 3}[sk.pot]
    guard = 0
    while not eng.is_over and eng.street == "preflop":
        guard += 1
        if guard > 40:
            return False
        s = eng.to_act
        log = eng.action_log["preflop"]
        raises = [x for x in log if x.kind == "raise"]
        nr = len(raises)
        lg = eng.legal()
        if s not in in_pot:
            eng.act(Action("fold") if lg.can_fold else Action("check"))
        elif nr < n_pf_raise:
            if s != (a_seat if nr % 2 == 0 else b_seat):
                return False
            to = (300 if eng.positions[s] == "SB" else 250) if nr == 0 else \
                (900 if postflop_order(eng.positions, b_seat) > postflop_order(eng.positions, a_seat) else 1100) \
                if nr == 1 else 2200
            eng.act(_clamp(eng, to))
        else:
            eng.act(Action("call") if lg.call_amount > 0 else Action("check"))
    for street in ("flop", "turn", "river"):
        if eng.is_over or eng.street != street:
            return False
        order = sorted(eng.live_seats, key=lambda x: postflop_order(eng.positions, x))
        target = street == sk.street
        i_h = order.index(HERO)
        bettor = order[(i_h - 1) % len(order)] if target else None
        if not target:
            aggressor = [x for x in eng.action_log["preflop"] if x.kind == "raise"][-1].seat
        guard = 0
        hero_checked = False
        while not eng.is_over and eng.street == street:
            guard += 1
            if guard > 30:
                return False
            s = eng.to_act
            lg = eng.legal()
            bet_made = any(x.kind == "raise" for x in eng.action_log[street])
            if target:
                if s == HERO:
                    if sk.facing == "first_to_act":
                        return not bet_made and not eng.action_log[street]
                    if sk.facing == "facing_check":
                        return lg.call_amount == 0 and any(x.kind == "check" for x in eng.action_log[street])
                    if lg.call_amount > 0:
                        return True
                    if hero_checked:
                        return False
                    hero_checked = True
                    eng.act(Action("check"))
                elif not bet_made and sk.facing == "facing_bet" and s == bettor:
                    eng.act(_clamp(eng, int(eng.pot * bet_fracs[street])))
                elif lg.call_amount > 0:
                    eng.act(Action("call"))
                else:
                    eng.act(Action("check"))
            else:
                if not bet_made and s == aggressor and cbet:
                    eng.act(_clamp(eng, int(eng.pot * bet_fracs[street])))
                elif lg.call_amount > 0:
                    eng.act(Action("call"))
                else:
                    eng.act(Action("check"))
    return False


def _deck(eng_n: int, button: int, holes: dict[int, list[str]], board: list[str], rng: random.Random) -> list[str]:
    """Deal order used by HandEngine: hole cards by PokerKit index, then burn+flop, burn+turn, burn+river."""
    used = {c for h in holes.values() for c in h} | set(board)
    rest = [c for c in DECK if c not in used]
    rng.shuffle(rest)
    out: list[str] = []
    for seat in pk_to_seat(eng_n, button):
        out += holes[seat]
    idx = 0
    for k in (3, 1, 1):
        out.append(rest.pop())
        out += board[idx: idx + k]
        idx += k
    return out + rest


def generate_spot(spot_key: str, seed: int, names: list[str] | None = None, attempts: int = 30) -> DrillSpot:
    """A legal drill state whose recomputed spot_key equals ``spot_key`` (ValueError if not constructible)."""
    sk = SpotKey.parse(spot_key)
    if sk.facing == "first_to_act" and sk.ip and not sk.mw:
        raise ValueError("IP cannot be first to act heads-up")
    if sk.facing == "facing_check" and not sk.ip and not sk.mw:
        raise ValueError("OOP cannot face a check heads-up")
    rng = random.Random(seed)
    names = names or DEFAULT_NAMES
    for _ in range(attempts):
        a_pos, b_pos, c_pos, hero_pos = _pf_roles(sk, rng)
        button = next(b for b in range(N) if position_names(N, b)[HERO] == hero_pos)
        pos = position_names(N, button)
        seat_of = {p: i for i, p in enumerate(pos)}
        a, b = seat_of[a_pos], seat_of[b_pos]
        c = seat_of[c_pos] if c_pos else None
        cards = rng.sample(DECK, 5 + 2 * N)
        board = cards[:5]
        holes = {s: cards[5 + 2 * s: 7 + 2 * s] for s in range(N)}
        cbet = rng.random() < 0.75
        fr = {st: rng.choice(FRACS) for st in STREET_LEN}

        def build(h: dict[int, list[str]]) -> tuple[HandEngine, bool]:
            eng = HandEngine([STACK] * N, button, rng.randrange(2**31), BB // 2, BB, names,
                             _deck(N, button, h, board, random.Random(seed)))
            return eng, _script(sk, eng, a, b, c, rng, cbet, fr)

        state = rng.getstate()
        eng, ok = build(holes)
        if not ok:
            continue
        tr = get_tracker(eng)
        tr.sync(eng)
        hero_combo = sample(tr.range_for(HERO), rng, dead=board)
        if hero_combo is None:
            continue
        hero_hole = [hero_combo[:2], hero_combo[2:]]
        holes = dict(holes)
        holes[HERO] = hero_hole
        taken = set(hero_hole) | set(board)
        for s in range(N):
            if s != HERO:
                combo = sample(tr.range_for(s), rng, dead=list(taken)) if s in eng.live_seats else None
                holes[s] = [combo[:2], combo[2:]] if combo else \
                    [x for x in rng.sample([d for d in DECK if d not in taken], 2)]
                taken |= set(holes[s])
        rng.setstate(state)
        eng, ok = build(holes)
        if not ok or eng.is_over or eng.to_act != HERO:
            continue
        key, hu, _ = postflop_spot_key(eng, HERO)
        if key != spot_key:
            continue
        return DrillSpot(spot_key, eng.history(), HERO, eng.hole(HERO), eng.board, hu)
    raise ValueError(f"could not construct spot {spot_key!r}")


@dataclass
class DrillResult:
    spot_key: str
    action: dict[str, Any]
    ev_loss_bb: float
    best: bool
    method: str
    detail: dict[str, Any]
    approximate: bool

    def label(self) -> str:
        return f"{self.action['kind']}" + (f" {self.action['amount']}" if self.action["kind"] == "raise" else "")


def prefetch(spot: DrillSpot, client: SolverClient | None) -> None:
    """Warm the solver cache for this node so grading is instant."""
    if client is None or not spot.hu:
        return
    from tinyfelt.solver.spot import spot_with_meta
    eng = spot.engine()
    sp = spot_with_meta(eng, spot.hero)
    if sp is not None:
        client.solve(sp[0])


def grade(spot: DrillSpot, action: Action, client: SolverClient | None) -> DrillResult:
    """Apply hero's action and review it: solver mix + EV loss (HU) or equity/pot-odds verdict (multiway)."""
    eng = spot.engine()
    n_before = sum(1 for e in spot.history["events"] if e["type"] == "ActionTaken")
    eng.act(action)
    hist = eng.history()
    r = review_hand(hist, spot.hero, client, solve_flop=True, only_index=n_before)
    d: DecisionReview = r.decisions[0]
    best = d.ev_loss_bb < BEST_LOSS_BB
    return DrillResult(spot.spot_key, {"kind": action.kind, "amount": action.amount}, d.ev_loss_bb, best,
                       d.method, d.detail, d.approximate)


def save_result(store: Any, set_id: int, spot: DrillSpot, res: DrillResult) -> None:
    store.save_drill(set_id, spot.spot_key, 3 if not spot.hu else 2, "".join(spot.hole), "".join(spot.board),
                     res.label(), res.ev_loss_bb, res.best, res.method, res.detail)


def score(results: list[DrillResult]) -> dict[str, float]:
    n = len(results)
    return {"n": n, "avg_ev_loss_bb": sum(r.ev_loss_bb for r in results) / n if n else 0.0,
            "pct_best": sum(r.best for r in results) / n if n else 0.0}
