"""Variance reduction for HU benchmark hands: all-in EV adjustment.

When a hand goes to showdown with all chips in before the river, the realized result depends on the runout
cards. We replace it by the expectation over runouts: ``equity * pot - contribution`` per seat. Equity is exact
enumeration of the remaining board cards (flop/turn all-ins), or a fixed-seed 20k-sample Monte Carlo for
preflop all-ins (1.7M boards). Unbiased: E[adjusted] = E[realized]."""
from __future__ import annotations

import itertools
import random
from functools import lru_cache
from typing import Any

import eval7

from tinyfelt.engine.events import ActionTaken
from tinyfelt.engine.hand import HandEngine

MC_SAMPLES = 20000
EXACT_MAX = 5000      # enumerate when the number of runouts is at most this
_DECK = [r + s for r in "23456789TJQKA" for s in "cdhs"]
_BOARD_LEN = {"preflop": 0, "flop": 3, "turn": 4, "river": 5}


@lru_cache(maxsize=None)
def _c(s: str) -> eval7.Card:
    return eval7.Card(s)


def showdown_equity(a: list[str], b: list[str], board: list[str], samples: int = MC_SAMPLES) -> float:
    """P(a wins) + P(tie)/2 against the specific hand b given the partial board (exact if few runouts)."""
    dead = set(a) | set(b) | set(board)
    deck = [c for c in _DECK if c not in dead]
    need = 5 - len(board)
    ha, hb, bd = [_c(x) for x in a], [_c(x) for x in b], [_c(x) for x in board]
    if need == 0:
        runs: Any = [()]
        n = 1
    else:
        n = 1
        for i in range(need):
            n = n * (len(deck) - i) // (i + 1)
        if n <= EXACT_MAX:
            runs = itertools.combinations(deck, need)
        else:
            rng = random.Random(0xA11)
            runs = (rng.sample(deck, need) for _ in range(samples))
            n = samples
    score = 0.0
    for r in runs:
        full = bd + [_c(x) for x in r]
        va, vb = eval7.evaluate(ha + full), eval7.evaluate(hb + full)
        score += 1.0 if va > vb else 0.5 if va == vb else 0.0
    return score / n


def allin_adjusted(eng: HandEngine) -> list[float] | None:
    """Per-seat chip result with the all-in runout replaced by its expectation; None if the hand did not end
    in an all-in runout (fold, or all betting finished by the river) -- then the realized result stands."""
    if eng.n != 2 or eng.folded:
        return None
    acts = [e for e in eng.events if isinstance(e, ActionTaken)]
    if not acts:
        return None
    last = acts[-1]
    k = _BOARD_LEN[last.street]
    board = eng.board
    if k >= 5 or len(board) <= k:
        return None
    contrib = [eng.contributed(s) for s in range(2)]
    pot = sum(contrib)
    eq0 = showdown_equity(eng.hole(0), eng.hole(1), board[:k])
    return [eq0 * pot - contrib[0], (1 - eq0) * pot - contrib[1]]
