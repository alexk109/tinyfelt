"""Play it out: build a legal HandEngine that sits at an analysis spot (given board, holes, stacks, pot, action so far).

PokerKit cannot be started mid-hand, so a scripted prefix leads there: every live player puts the same amount X in
preflop (first player raises to X, the rest call) and checks through the earlier streets; X = pot / players, so the pot
may be rounded to a multiple of the player count (``PlayoutInfo.pot_rounded``). Players are re-seated so the hero is
seat 0 and the postflop acting order is preserved; position *names* follow the engine's table size (a CO-vs-BTN spot
becomes BTN-vs-BB heads-up)."""
from __future__ import annotations

import random
from dataclasses import dataclass

from tinyfelt.engine.hand import Action, HandEngine
from tinyfelt.engine.positions import pk_to_seat
from tinyfelt.ranges.range import sample

from .equity import DECK, holdings
from .spot import BB, Spot, SpotError


@dataclass
class PlayoutInfo:
    seat_of: dict[str, int]      # spot position -> engine seat
    pot_rounded: bool
    start_pot: int


def build_engine(spot: Spot, seed: int = 0) -> tuple[HandEngine, PlayoutInfo]:
    spot.validate()
    rng = random.Random(seed)
    order = [p.position for p in spot.ordered()]
    n = len(order)
    hero = spot.hero_pos
    r = order.index(hero)
    button = (1 - r) % 2 if n == 2 else (-1 - r) % n
    seat_of = {pos: (button if n == 2 and k == 1 else (button + 1 + k) % n) for k, pos in enumerate(order)}
    board = spot.board_cards
    postflop = len(board) >= 3
    x = 0
    if postflop:
        x = int(round(spot.pot / n))
        if x < 2 * BB:
            raise SpotError(f"play-it-out needs at least {2 * n}bb in the pot for {n} players")
    # hole cards: known, else sampled from the player's range
    dead = set(board)
    holes: dict[int, list[str]] = {}
    hs = holdings(spot)
    for p in spot.players:
        if p.hole:
            holes[seat_of[p.position]] = p.hole_cards()
            dead |= set(p.hole_cards())
    for p in spot.players:
        if p.hole:
            continue
        c = sample(hs[p.position], rng, dead) or None
        if c is None:
            free = [d for d in DECK if d not in dead]
            rng.shuffle(free)
            h = free[:2]
        else:
            h = [c[:2], c[2:]]
        holes[seat_of[p.position]] = h
        dead |= set(h)
    free = [c for c in DECK if c not in dead]
    rng.shuffle(free)
    pk = pk_to_seat(n, button)
    deck = [c for i in range(n) for c in holes[pk[i]]]
    runout: list[str] = []
    for k, (a, b) in enumerate(((0, 3), (3, 4), (4, 5))):
        runout.append(free.pop())  # burn
        for i in range(a, b):
            runout.append(board[i] if i < len(board) else free.pop())
    deck += runout
    stacks = [0] * n
    names = [""] * n
    for p in spot.players:
        stacks[seat_of[p.position]] = p.stack + x
        names[seat_of[p.position]] = "You" if p.position == hero else f"bot {p.position}"
    eng = HandEngine(stacks, button, seed, 50, BB, names, deck)
    raised = False
    while not eng.is_over and len(eng.board) < len(board):
        lg = eng.legal()
        if eng.street == "preflop" and x > BB and not raised:
            eng.act(Action("raise", x))
            raised = True
        elif lg.call_amount > 0:
            eng.act(Action("call"))
        else:
            eng.act(Action("check"))
    for a in spot.history:
        seat = seat_of[a.position]
        if eng.to_act != seat:
            raise SpotError(f"could not reach the spot: expected {a.position} to act")
        eng.act(Action(a.kind, a.amount if a.kind == "raise" else 0))
    return eng, PlayoutInfo(seat_of, postflop and x * n != spot.pot, x * n if postflop else 0)
