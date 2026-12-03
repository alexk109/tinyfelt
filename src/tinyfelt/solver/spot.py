"""Build a solver-cli request for the current heads-up postflop node of a HandEngine.

For review: replay a history with ``engine.hand.replay`` (or step through it with
``HandEngine.act``) and call ``spot_from_engine`` at the engine state just before the action of
interest; a hand-history + action-index helper is ``spot_from_history``.
"""
from __future__ import annotations

import threading
from typing import Any

from tinyfelt.bots.base import postflop_order
from tinyfelt.bots.range_tracker import get_tracker
from tinyfelt.engine.hand import Action, HandEngine, replay
from tinyfelt.ranges.range import Range, norm_combo, remove_cards, serialize

MIN_W = 0.02
HERO_EXTRA_W = 0.05  # weight given to hero's actual combo when the tracked range lost it
_diag = threading.local()


def last_none_reason() -> str:
    """Reason code of the last ``spot_with_meta`` call that returned None (thread-local)."""
    return getattr(_diag, "reason", "")


def _none(reason: str) -> None:
    _diag.reason = reason
    return None


def prune(r: Range, board: list[str]) -> Range:
    return {c: w for c, w in remove_cards(r, board).items() if w >= MIN_W}


def _path(actions: list, live: set[int], eng_stacks_ok: bool = True) -> list[str] | None:
    path: list[str] = []
    bet = False
    for a in actions:
        if a.seat not in live:
            if a.kind in ("raise", "call"):
                return None  # dead money we cannot model
            continue
        if a.kind == "check":
            path.append("check")
        elif a.kind == "call":
            path.append("call")
        elif a.kind == "fold":
            path.append("fold")
        elif a.kind == "raise":
            path.append(("raise:" if bet else "bet:") + str(a.amount))
            bet = True
    return path


def spot_from_engine(eng: HandEngine, hero_seat: int, iterations: int | None = None) -> dict[str, Any] | None:
    """Request dict for the current node, or None if not a clean heads-up postflop spot."""
    r = spot_with_meta(eng, hero_seat, iterations)
    return None if r is None else r[0]


def spot_with_meta(eng: HandEngine, hero_seat: int, iterations: int | None = None,
                   with_hero: bool = True) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """``with_hero``: make sure hero's actual combo is in hero's range (at ``HERO_EXTRA_W`` when the tracked
    range had pruned/narrowed it away); ``meta['hero_added']`` says whether that happened."""
    if eng.is_over or eng.street == "preflop":
        return _none("not_postflop")
    street = eng.street
    live_seats = eng.live_seats
    if len(live_seats) != 2 or hero_seat not in live_seats:
        return _none("not_hu")
    villain = next(s for s in live_seats if s != hero_seat)
    board = eng.board
    bets = [eng.bet(s) for s in range(eng.n)]
    pot0 = eng.pot - sum(bets)  # pot at street start
    stacks0 = {s: eng.stacks[s] + bets[s] for s in live_seats}
    eff = min(stacks0.values())
    if eff <= 0 or pot0 <= 0:
        return _none("no_stack_or_pot")
    pos = eng.positions
    oop, ip = sorted(live_seats, key=lambda s: postflop_order(pos, s))
    tr = get_tracker(eng)
    tr.sync(eng)
    rng = {s: prune(tr.range_at_street_start(s, street), board) for s in live_seats}
    hero_added = False
    if with_hero:
        hole = eng.hole(hero_seat)
        combo = norm_combo("".join(hole)) if len(hole) == 2 else None
        if combo and not set(hole) & set(board) and combo not in rng[hero_seat]:
            rng[hero_seat] = {**rng[hero_seat], combo: HERO_EXTRA_W}
            hero_added = True
    if not rng[oop] or not rng[ip]:
        return _none("empty_range")
    path = _path(eng.action_log[street], set(live_seats))
    if path is None:
        return _none("path_dead_money")
    req: dict[str, Any] = {"board": "".join(board), "pot": pot0, "eff_stack": eff,
                           "oop_range": serialize(rng[oop]), "ip_range": serialize(rng[ip]),
                           "action_path": path}
    if eng.rake_pct > 0:  # rake changes the EVs (and thus ranges); postflop-solver rakes the pot on showdown/fold
        req["rake_rate"] = eng.rake_pct / 100.0
        if eng.rake_cap > 0:
            req["rake_cap"] = eng.rake_cap
    if iterations:
        req["max_iterations"] = iterations
    from .sizes import extended, with_sizes
    req = with_sizes(req, street, extended(path, pot0, eff, street))  # actual opponent sizes join the tree
    meta = {"hero": hero_seat, "villain": villain, "oop": oop, "ip": ip, "street": street,
            "hero_added": hero_added, "hero_range": rng[hero_seat], "villain_range": rng[villain]}
    return req, meta


def spot_from_history(history: dict[str, Any], action_index: int) -> dict[str, Any] | None:
    """Request for the node facing the ``action_index``-th ActionTaken event (0-based) of a history."""
    eng = replay(_truncate(history, action_index))
    if eng.is_over:
        return None
    seat = eng.to_act
    return None if seat is None else spot_from_engine(eng, seat)


def _truncate(history: dict[str, Any], action_index: int) -> dict[str, Any]:
    n, ev = 0, []
    for e in history["events"]:
        if e["type"] == "ActionTaken":
            if n == action_index:
                break
            n += 1
        ev.append(e)
    return {**history, "events": ev}
