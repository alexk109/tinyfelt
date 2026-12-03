"""Bot = profile + preflop chart policy + postflop heuristic (solver hook for heads-up)."""
from __future__ import annotations

import random
from typing import Any

from tinyfelt.engine.hand import Action

from .base import DecisionContext, Policy, Profile
from .heuristic import HeuristicBot
from .preflop import PreflopBot


class Bot:
    def __init__(self, profile: Profile | None = None, seed: int | None = None,
                 postflop_hu: Policy | None = None) -> None:
        self.profile = profile or Profile()
        self.seed = seed
        self.postflop_hu = postflop_hu  # heads-up postflop solver policy; may return None to fall back
        self.reseed(seed)

    def apply_perf(self, perf: Any) -> None:
        """Scale equity sampling to the compute tier."""
        self.post.samples = perf.equity_samples
        self.post.hi_samples = perf.equity_samples * 2

    def reseed(self, seed: int | None) -> None:
        self.seed = seed
        self.rng = random.Random(seed)
        self.pre = PreflopBot(self.profile, self.rng)
        self.post = HeuristicBot(self.profile, self.rng)

    def decide(self, ctx: DecisionContext) -> tuple[Action, dict[str, Any]]:
        if ctx.street == "preflop":
            return self.pre.decide(ctx)
        if self.postflop_hu is not None and len(ctx.opponents) == 1:
            try:
                res = self.postflop_hu.decide(ctx)
            except Exception as e:  # solver failure -> heuristic fallback
                a, info = self.post.decide(ctx)
                info["fallback"] = f"solver_error: {e}"
                return a, info
            if res is not None:
                return res
            a, info = self.post.decide(ctx)
            info["fallback"] = "solver_none"
            info["fallback_reason"] = getattr(self.postflop_hu, "last_reason", None) or "no_spot"
            info["flop_miss"] = getattr(self.postflop_hu, "last_miss", None)
            return a, info
        return self.post.decide(ctx)
