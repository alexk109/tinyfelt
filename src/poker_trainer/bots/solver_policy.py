"""Heads-up postflop policy driven by solver-cli strategies (with per-profile tilt)."""
from __future__ import annotations

import math
import random
import re
import time
from typing import Any

from poker_trainer.engine.hand import Action
from poker_trainer.ranges.range import norm_combo
from poker_trainer.solver.client import SolverClient
from poker_trainer.solver.spot import spot_with_meta

from .base import DecisionContext, Profile, clamp_raise
from .bot import Bot

_ACT = re.compile(r"^(\w+?)(?:\((\d+)\))?$")


def parse_action(s: str) -> tuple[str, int]:
    m = _ACT.match(s)
    name, amt = (m.group(1), int(m.group(2) or 0)) if m else (s, 0)
    return {"Fold": "fold", "Check": "check", "Call": "call", "Bet": "bet", "Raise": "raise",
            "AllIn": "allin"}.get(name, name.lower()), amt


def tilt_mix(probs: list[float], kinds: list[str], tilt: dict[str, float]) -> list[float]:
    w = [p * math.exp(tilt.get(k, 0.0)) for p, k in zip(probs, kinds)]
    t = sum(w)
    return [x / t for x in w] if t > 0 else list(probs)


def to_engine_action(kind: str, amt: int, ctx: DecisionContext) -> Action:
    lg = ctx.legal
    if kind == "fold":
        return Action("fold") if lg.can_fold else Action("check")
    if kind == "check":
        return Action("check") if lg.can_check else Action("call")
    if kind == "call":
        return Action("call") if lg.call_amount > 0 else Action("check")
    to = lg.max_raise_to if kind == "allin" else amt
    a = clamp_raise(lg, to or 0)
    if a is not None:
        return a
    return Action("call") if lg.call_amount > 0 else Action("check")


class SolverPolicy:
    def __init__(self, client: SolverClient, profile: Profile | None = None,
                 streets: tuple[str, ...] = ("turn", "river"), flop: bool = False,
                 seed: int | None = None, iterations: int | None = None) -> None:
        self.client = client
        self.profile = profile or Profile()
        self.streets = tuple(streets) + (("flop",) if flop and "flop" not in streets else ())
        self.rng = random.Random(seed)
        self.iterations = iterations

    def decide(self, ctx: DecisionContext) -> tuple[Action, dict[str, Any]] | None:
        if ctx.street not in self.streets or ctx.engine is None:
            return None
        sp = spot_with_meta(ctx.engine, ctx.seat, self.iterations)
        if sp is None:
            return None
        req, meta = sp
        t0 = time.perf_counter()
        out = self.client.solve(req)
        ms = int((time.perf_counter() - t0) * 1000)
        if out is None:
            return None
        cached = self.client.last_cached
        hands = out.get("hands", {})
        combo = norm_combo("".join(ctx.hole))
        row = hands.get(combo) or next((v for k, v in hands.items() if norm_combo(k) == combo), None)
        if row is None:
            return None
        names = out["actions"]
        parsed = [parse_action(n) for n in names]
        probs = [max(0.0, float(p)) for p in row["strategy"]]
        tilted = tilt_mix(probs, [k for k, _ in parsed], self.profile.tilt)
        i = self.rng.choices(range(len(names)), weights=tilted)[0]
        action = to_engine_action(parsed[i][0], parsed[i][1], ctx)
        info = {"src": "solver", "actions": names, "mix": probs, "tilted_mix": tilted,
                "ev": row.get("ev"), "chosen": names[i], "mapped_path": out.get("mapped_path"),
                "request_path": req["action_path"], "solve_ms": ms, "cached": cached,
                "exploitability_pct": out.get("exploitability_pct")}
        return action, info


def make_solver_bot(profile: Profile, seed: int | None = None, client: SolverClient | None = None,
                    flop: bool = False, **kw: Any) -> Bot:
    client = client or SolverClient()
    pol = SolverPolicy(client, profile, flop=flop, seed=None if seed is None else seed + 7919, **kw)
    return Bot(profile, seed, postflop_hu=pol)
