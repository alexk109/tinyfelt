"""Duplicate dealing + match runners (single process; the parallel driver is in runner.py)."""
from __future__ import annotations

from dataclasses import replace
from typing import Any

from tinyfelt.bots.base import Profile, build_context
from tinyfelt.bots.bot import Bot
from tinyfelt.bots.profiles import DIFFICULTY, PRESETS, get_difficulty, get_profile
from tinyfelt.engine.hand import Action, HandEngine

BB = 100
STACK = 10000


def level_profile(name: str) -> Profile:
    """Difficulty preset (fish..gto) or style preset (TAG, LAG, ...)."""
    if name.lower() in DIFFICULTY:
        return get_difficulty(name)
    if name.upper() in PRESETS:
        return replace(get_profile(name), name=name.upper())
    raise KeyError(f"unknown level {name!r}")


def make_bot(level: str, seed: int, solver_client: Any = None) -> Bot:
    prof = level_profile(level)
    if solver_client is not None:
        from tinyfelt.bots.solver_policy import make_solver_bot
        flop = getattr(solver_client, "bench_flop", None)  # None = off, else (cap, iters)
        bot = make_solver_bot(prof, seed, client=solver_client, flop=flop is not None)
        if flop is not None:
            bot.postflop_hu.flop_cap, bot.postflop_hu.flop_iters = flop
        return bot
    return Bot(prof, seed)


def deal_seed(base_seed: int, deal: int) -> int:
    return base_seed * 1_000_003 + deal


def play_hand(bots: list[Bot], seed: int, button: int = 0) -> list[int]:
    """One hand from fresh stacks. Cards depend only on `seed` and `button`, not on which bot sits where.
    Returns the chip result per seat."""
    n = len(bots)
    eng = HandEngine([STACK] * n, button, seed, bb=BB, sb=BB // 2, names=[b.profile.name for b in bots])
    while not eng.is_over:
        seat = eng.to_act
        ctx = build_context(eng, seat)
        try:
            action, info = bots[seat].decide(ctx)
            eng.act(action, info)
        except ValueError:
            lg = ctx.legal
            eng.act(Action("check") if lg.can_check else Action("fold"), {"src": "fallback"})
    return [eng.stacks[i] - STACK for i in range(n)]


def duplicate_group(level_test: str, level_ref: str, n_seats: int, seed: int, client: Any = None) -> float:
    """Net bb won by the tested bot over one duplicated deal: it sits in every seat once (HU: 2 hands;
    6-max: 6 hands) with identical hole cards/board per seat; the other seats are reference bots."""
    total = 0
    for k in range(n_seats):
        bots = [make_bot(level_test if s == k else level_ref, seed * 31 + s * 7 + (s == k), client)
                for s in range(n_seats)]
        total += play_hand(bots, seed)[k]
    return total / BB


def run_chunk(level_test: str, level_ref: str, n_seats: int, base_seed: int, deals: range,
              client: Any = None) -> list[float]:
    return [duplicate_group(level_test, level_ref, n_seats, deal_seed(base_seed, d), client) for d in deals]
