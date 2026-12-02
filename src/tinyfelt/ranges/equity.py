"""Monte Carlo equity (eval7) against ranges."""
from __future__ import annotations

import random
import time
from functools import lru_cache

import eval7

from .range import Range, remove_cards


@lru_cache(maxsize=None)
def _card(s: str) -> eval7.Card:
    return eval7.Card(s)


def _fast_one(hero: list[str], board: list[str], v: Range, samples: int) -> float:
    # eval7's C-backed MC accepts weighted combos via 'w%(combo)' tokens
    # build the HandRange directly: its string parser (pyparsing) costs ~100ms per call
    hr = eval7.HandRange.__new__(eval7.HandRange)
    hr.string = ""
    hr.tokens = []
    hr.hands = [((_card(c[:2]), _card(c[2:])), w) for c, w in v.items()]
    return float(eval7.py_hand_vs_range_monte_carlo(
        tuple(_card(c) for c in hero), hr, [_card(c) for c in board], samples))


def equity_vs_ranges(hero: list[str], board: list[str], villain_ranges: list[Range], samples: int = 3000,
                     time_cap_s: float = 0.3, rng: random.Random | None = None) -> float:
    """Hero equity (win + tie share) vs each villain holding a combo drawn from its range; board runs out."""
    rng = rng or random.Random()
    dead0 = set(hero) | set(board)
    rngs = [remove_cards(v, dead0) for v in villain_ranges]
    if any(not v for v in rngs):
        return 0.5  # no valid villain holdings (or no villains)
    if len(rngs) == 1 and len(board) < 5:
        try:
            return _fast_one(hero, board, rngs[0], samples)
        except Exception:
            pass
    if len(rngs) == 1 and len(board) == 5:
        return _river_exact(hero, board, rngs[0])
    return _mc_multi(hero, board, rngs, samples, time_cap_s, rng)


def _river_exact(hero: list[str], board: list[str], v: Range) -> float:
    """Heads-up river: no sampling needed, enumerate the villain range (weighted win/tie share)."""
    b = [_card(c) for c in board]
    h = eval7.evaluate([_card(c) for c in hero] + b)
    win = tot = 0.0
    for c, w in v.items():
        s = eval7.evaluate([_card(c[:2]), _card(c[2:])] + b)
        tot += w
        win += w if h > s else (w / 2 if h == s else 0.0)
    return win / tot if tot else 0.5


_DECK = [r + s for r in "23456789TJQKA" for s in "shdc"]
_IDX = {c: i for i, c in enumerate(_DECK)}


def _mc_multi(hero: list[str], board: list[str], rngs: list[Range], samples: int, time_cap_s: float,
              rng: random.Random) -> float:
    """Monte Carlo vs several villains. Villain holdings are drawn in one batched ``choices`` call per villain
    (card collisions by bitmask, rejected jointly), the run-out from the remaining deck."""
    hero_c = [_card(c) for c in hero]
    board_c = [_card(c) for c in board]
    need = 5 - len(board_c)
    dead = 0
    for c in hero + board:
        dead |= 1 << _IDX[c]
    deck = [(1 << i, _card(c)) for i, c in enumerate(_DECK) if not dead >> i & 1]
    nd = len(deck)
    draws = []
    n = int(samples * 1.25) + 8
    for v in rngs:
        combos = list(v)
        cw, tot = [], 0.0
        for c in combos:
            tot += v[c]
            cw.append(tot)
        info = [((1 << _IDX[c[:2]]) | (1 << _IDX[c[2:]]), _card(c[:2]), _card(c[2:])) for c in combos]
        draws.append(rng.choices(info, cum_weights=cw, k=n))
    evaluate = eval7.evaluate
    score = 0.0
    done = 0
    t0 = time.perf_counter()
    for i, picks in enumerate(zip(*draws)):
        if done >= samples:
            break
        if (i & 63) == 63 and time.perf_counter() - t0 > time_cap_s:
            break
        used = 0
        for m, _, _ in picks:
            if used & m:
                used = -1
                break
            used |= m
        if used < 0:
            continue
        full = board_c
        if need:
            run = []
            while len(run) < need:
                m, c = deck[rng.randrange(nd)]
                if not used & m:
                    used |= m
                    run.append(c)
            full = board_c + run
        hs = evaluate(hero_c + full)
        ties = 1
        lose = False
        for _, a, b in picks:
            vs = evaluate([a, b] + full)
            if vs > hs:
                lose = True
                break
            if vs == hs:
                ties += 1
        if not lose:
            score += 1.0 / ties
        done += 1
    return score / done if done else 0.5


def hand_strength_percentile(combo: str, board: list[str], vs: Range) -> float:
    """Fraction of vs-range weight (excluding collisions) that hero's made hand beats (ties count half).
    Needs a board of >=3 cards; preflop falls back to heads-up equity."""
    vs = remove_cards(vs, set(board) | {combo[:2], combo[2:]})
    if not vs:
        return 0.5
    if len(board) < 3:
        return equity_vs_ranges([combo[:2], combo[2:]], board, [vs], samples=500)
    b = [_card(c) for c in board]
    h = eval7.evaluate([_card(combo[:2]), _card(combo[2:])] + b)
    win = tot = 0.0
    for c, w in vs.items():
        s = eval7.evaluate([_card(c[:2]), _card(c[2:])] + b)
        tot += w
        win += w if h > s else (w / 2 if h == s else 0.0)
    return win / tot
