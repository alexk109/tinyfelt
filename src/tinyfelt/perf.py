"""Compute tier: one place that decides how hard the solver / equity code may work.

``perf = auto | low | medium | high`` (config.toml, ``tinyfelt --perf``, settings screen). ``auto`` picks a
tier from CPU count and RAM. Consumers read a ``PerfProfile``; nothing else should hardcode budgets."""
from __future__ import annotations

import os
from dataclasses import dataclass

TIERS = ["auto", "low", "medium", "high"]

# What each tier trades, in plain words (Settings -> Compute help and `--perf` help say the same).
TIER_HELP = {
    "auto": "picks low, medium or high from this computer's CPU cores and memory",
    "low": "fastest: heads-up bots use stored solver answers on the flop and a quick approximate solve on turn/river "
           "(about 1 s); spots not stored fall back to rule-of-thumb play, so heads-up play is not solver-exact",
    "medium": "balanced: heads-up bots solve missing spots live (up to ~10 s) with a smaller, less exact model; "
              "close to the solver, not exact",
    "high": "most accurate: heads-up bots solve every spot with the solver and may think up to 30 s; "
            "stored answers are instant",
}


@dataclass(frozen=True)
class PerfProfile:
    name: str
    solver_threads: int            # RAYON_NUM_THREADS for solver-cli (0 = all cores)
    turn_iters: int
    river_iters: int
    expl_pct: float                # target exploitability (% of pot) for turn/river
    flop: bool                     # solve the flop at all
    flop_budget_s: float           # per-decision time budget; fallback to heuristic when exceeded
    flop_cap: int                  # max combos per range in a live flop solve
    flop_iters: int
    equity_samples: int            # Monte Carlo samples for postflop equity
    cache_max_mb: int              # on-disk solver cache limit
    presolve: bool                 # allow background pre-solving
    think_worlds: int = 0          # Monte-Carlo rollout worlds per bot decision (x profile.think_scale)
    think_s: float = 0.0           # hard per-decision time cap for rollouts (s)
    flop_live: bool = False        # may solve a flop live when the presolved library cannot answer (else library only)
    live_budget_s: float = 0.0     # turn/river live solve wall budget (anytime: returns the best strategy so far)
    flop_expl_pct: float = 3.0     # live flop target exploitability (% of pot)
    clean_gap_pct: float = 0.0     # drop actions this many % of pot worse (in the solve's own EVs) than the best
    exact_flop_sizes: bool = False  # solve live when the opponent's flop bet is off the library's size


_PROFILES = {
    "low": PerfProfile("low", 1, 60, 150, 1.5, True, 0.0, 0, 0, 800, 200, False, 60, 0.6,
                       flop_live=False, live_budget_s=1.0, flop_expl_pct=3.0),
    "medium": PerfProfile("medium", 4, 110, 300, 0.7, True, 10.0, 90, 35, 2000, 1000, False, 200, 2.5,
                          flop_live=True, live_budget_s=3.0, flop_expl_pct=3.0, clean_gap_pct=3.0),
    "high": PerfProfile("high", 0, 150, 400, 0.5, True, 30.0, 120, 45, 3000, 4000, True, 500, 8.0,
                        flop_live=True, live_budget_s=30.0, flop_expl_pct=3.0, clean_gap_pct=3.0,
                        exact_flop_sizes=True),
}


def _ram_gb() -> float:
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    except (ValueError, OSError, AttributeError):
        return 8.0


def detect_tier(cpus: int | None = None, ram_gb: float | None = None) -> str:
    c = cpus if cpus is not None else (os.cpu_count() or 2)
    r = ram_gb if ram_gb is not None else _ram_gb()
    if c < 4 or r < 6:
        return "low"
    if c < 8 or r < 12:
        return "medium"
    return "high"


def get_perf(tier: str = "auto", cpus: int | None = None, ram_gb: float | None = None) -> PerfProfile:
    t = tier if tier in _PROFILES else detect_tier(cpus, ram_gb)
    return _PROFILES[t]
