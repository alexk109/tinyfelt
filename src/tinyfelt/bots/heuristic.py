"""Equity-based postflop heuristic policy (PLAN Phase 3)."""
from __future__ import annotations

import random
from typing import Any

from tinyfelt.engine.hand import Action
from tinyfelt.ranges.equity import equity_vs_ranges
from tinyfelt.ranges.range import RANKS

from .base import DecisionContext, Profile, clamp_raise

DEFAULT_FOLD_PROB = 0.45
_RV = {r: i for i, r in enumerate(RANKS)}


def has_draw(hole: list[str], board: list[str]) -> bool:
    """Flush draw (4 to a suit incl. a hole card) or 4-of-5 straight window incl. a hole card, on flop/turn."""
    if len(board) not in (3, 4):
        return False
    cards = hole + board
    for s in "cdhs":
        if sum(1 for c in cards if c[1] == s) == 4 and any(c[1] == s for c in hole):
            return True
    ranks = {_RV[c[0]] for c in cards}
    if 12 in ranks:
        ranks.add(-1)
    hr = {_RV[c[0]] for c in hole} | ({-1} if any(c[0] == "A" for c in hole) else set())
    for lo in range(-1, 9):
        win = set(range(lo, lo + 5))
        have = win & ranks
        if len(have) == 5:
            return False  # made straight
        if len(have) == 4 and have & hr:
            return True
    return False


class HeuristicBot:
    def __init__(self, profile: Profile | None = None, rng: random.Random | None = None,
                 samples: int = 2000, hi_samples: int = 5000, time_cap_s: float = 0.08) -> None:
        self.profile = profile or Profile()
        self.rng = rng or random.Random()
        self.samples, self.hi_samples, self.cap = samples, hi_samples, time_cap_s
        self._strong = None
        self.think_s = 0.0

    def decide(self, ctx: DecisionContext) -> tuple[Action, dict[str, Any]]:
        if self.profile.strong and ctx.opponents and ctx.opp_ranges and self.rng.random() >= self.profile.sloppy:
            if self._strong is None:
                from .strong import StrongPostflop
                self._strong = StrongPostflop(self.profile, self.rng, self.samples)
            self._strong.samples = self.samples
            self._strong.think_s = self.think_s
            return self._strong.decide(ctx)
        return self.decide_legacy(ctx)

    def _equity(self, ctx: DecisionContext, thresholds: list[float]) -> float:
        rngs = [ctx.opp_ranges[o] for o in ctx.opponents]
        eq = equity_vs_ranges(ctx.hole, ctx.board, rngs, self.samples, self.cap, self.rng)
        if any(abs(eq - t) <= 0.03 for t in thresholds):
            eq = equity_vs_ranges(ctx.hole, ctx.board, rngs, self.hi_samples, self.cap * 3, self.rng)
        return eq

    def _size_frac(self, eq: float, thr: float, bluff: bool) -> float:
        ss = sorted(self.profile.sizing_set)
        k = len(ss)
        if bluff:  # polarized: pure bluffs use big-ish sizes
            return ss[self.rng.randrange(max(0, k - 2), k)]
        t = max(0.0, min(1.0, (eq - thr) / max(1e-6, 1 - thr)))
        return ss[min(k - 1, int(t * k * 1.05))]

    def _bet_to(self, ctx: DecisionContext, frac: float) -> Action:
        lg = ctx.legal
        cur = max(ctx.bets)
        to = cur + int(frac * (ctx.pot + ctx.to_call))
        mine = ctx.bets[ctx.seat]
        if to - mine > 0.6 * ctx.stack or ctx.stack - (to - mine) < 0.25 * (ctx.pot + ctx.to_call):
            to = mine + ctx.stack
        return clamp_raise(lg, to) or (Action("call") if ctx.to_call else Action("check"))

    def decide_legacy(self, ctx: DecisionContext) -> tuple[Action, dict[str, Any]]:
        p, rng = self.profile, self.rng
        n = len(ctx.opponents)
        lg = ctx.legal
        agg_adj = 0.05 * (p.aggression - 1.0)
        value_thr = min(0.85, 0.5 + 0.1 * (n - 1)) + p.value_threshold_shift - agg_adj
        raise_thr = min(0.97, value_thr + 0.15 / max(0.3, p.aggression))
        draw = has_draw(ctx.hole, ctx.board)
        if ctx.to_call > 0:
            required = ctx.to_call / (ctx.pot + ctx.to_call)
            spr = ctx.eff_stack / max(1, ctx.pot)
            bonus = 0.06 * min(1.0, spr / 4) if draw else 0.0
            call_thr = required - bonus + p.call_threshold_shift
            eq = self._equity(ctx, [call_thr, raise_thr])
            eqn = eq + rng.gauss(0, p.noise)
            info: dict[str, Any] = {"src": "heuristic", "equity": round(eq, 3), "required": round(required, 3),
                                    "thresholds": {"call": round(call_thr, 3), "raise": round(raise_thr, 3)},
                                    "draw": draw, "n_opp": n}
            if eqn >= raise_thr and lg.min_raise_to is not None:
                a = self._bet_to(ctx, self._size_frac(eqn, raise_thr - 0.15, False))
                info["why"] = "value_raise"
                return a, info
            if eqn >= call_thr:
                # fold_to_cbet adjustment vs a flop continuation bet
                if (ctx.street == "flop" and ctx.preflop_aggressor in ctx.opponents
                        and len(ctx.street_actions) <= 2 and eqn < raise_thr):
                    if rng.random() < max(0.0, p.fold_to_cbet - DEFAULT_FOLD_PROB) and lg.can_fold:
                        info["why"] = "fold_to_cbet"
                        return Action("fold"), info
                if (draw and lg.min_raise_to is not None and eqn < raise_thr
                        and rng.random() < 0.12 * p.aggression * p.bluff_freq):
                    info["why"] = "semi_bluff_raise"
                    return self._bet_to(ctx, self._size_frac(eqn, 0.0, True)), info
                info["why"] = "call"
                return Action("call"), info
            if (ctx.street == "flop" and ctx.preflop_aggressor in ctx.opponents and len(ctx.street_actions) <= 2
                    and rng.random() < max(0.0, DEFAULT_FOLD_PROB - p.fold_to_cbet)):
                info["why"] = "stubborn_call"
                return Action("call"), info
            info["why"] = "fold"
            return Action("fold"), info
        # ---- unopened (check or bet)
        eq = self._equity(ctx, [value_thr])
        eqn = eq + rng.gauss(0, p.noise)
        fold_prob = 1.0
        for _ in ctx.opponents:
            fold_prob *= DEFAULT_FOLD_PROB
        fold_prob = min(1.0, fold_prob)
        info = {"src": "heuristic", "equity": round(eq, 3), "thresholds": {"value": round(value_thr, 3)},
                "draw": draw, "n_opp": n, "bluff_p": round(p.bluff_freq * fold_prob * p.aggression, 3)}
        if lg.min_raise_to is None:
            info["why"] = "cannot_bet"
            return Action("check"), info
        if eqn >= value_thr:
            info["why"] = "value_bet"
            return self._bet_to(ctx, self._size_frac(eqn, value_thr, False)), info
        if ctx.street == "flop" and ctx.preflop_aggressor == ctx.seat:
            if rng.random() < p.cbet_freq * (0.85 ** (n - 1)) and eqn > 0.3:
                info["why"] = "cbet"
                return self._bet_to(ctx, self._size_frac(max(eqn, value_thr), value_thr, eqn < 0.4)), info
        if rng.random() < p.bluff_freq * fold_prob * p.aggression and eqn < 0.4:
            info["why"] = "bluff"
            return self._bet_to(ctx, self._size_frac(eqn, value_thr, True)), info
        info["why"] = "check"
        return Action("check"), info
