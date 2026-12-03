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


KNOBS = {"real": "realize", "mdf": "mdf_scale", "bb": "bluff_boost", "sloppy": "sloppy", "noise": "noise",
         "fcall": "flop_call", "agg": "aggression", "cts": "call_threshold_shift",
         "ftc": "fold_to_cbet", "vpip": "vpip_target", "tb": "threebet_target", "pfr": "pfr_target", "bf": "bluff_freq", "cbet": "cbet_freq", "vthr": "value_threshold_shift",
         "tfr": "think_fold_rank", "rsc": "raise_scale", "rbf": "river_bluff", "rmdf": "river_mdf"}


def level_profile(name: str) -> Profile:
    """Difficulty preset (fish..gto) or style preset (TAG, LAG, ...). ``name`` may carry rollout settings,
    e.g. ``gto+think60`` or ``gto+think60m0.1`` (rollout worlds, override margin in pots)."""
    if "+" in name:
        import re
        base, *toks = name.split("+")
        p = get_difficulty(base)
        kw: dict = {}
        for t in toks:
            if t == "trk6":
                kw["trk_chart"] = "6max_100bb"
            elif t.startswith("think"):
                m = re.fullmatch(r"think(\d*)(?:m([\d.]+))?(?:s([ftr]+))?(R?)", t)
                if not m:
                    raise KeyError(f"bad think spec {t!r}")
                kw.update(think_n=int(m.group(1) or 60), think_raise=bool(m.group(4)))
                if m.group(2):
                    kw["think_margin"] = float(m.group(2))
                if m.group(3):
                    kw["think_streets"] = ",".join({"f": "flop", "t": "turn", "r": "river"}[c] for c in m.group(3))
            else:  # knob override, e.g. real0.3, mdf0.2 (name prefix + float)
                m = re.fullmatch(r"([a-z_]+?)(-?[\d.]+)", t)
                if not m or m.group(1) not in KNOBS:
                    raise KeyError(f"bad level token {t!r}")
                kw[KNOBS[m.group(1)]] = float(m.group(2))
        return replace(p, name=name, **kw)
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
            pol = bot.postflop_hu
            pol.flop_cap, pol.flop_iters = flop
            pol.flop_timeout = getattr(solver_client, "bench_flop_timeout", pol.flop_timeout)
            pol.nearest = getattr(solver_client, "bench_nearest", False)
        return bot
    return Bot(prof, seed)


def deal_seed(base_seed: int, deal: int) -> int:
    return base_seed * 1_000_003 + deal


def tally_decisions(eng: HandEngine, into: dict[str, int]) -> None:
    """Count bot decisions per street by source: solver (and presolved/live/approx for the flop), fallback
    (solver was asked and failed; timeouts counted separately) and heur (heuristic by design)."""
    for e in eng.events:
        if getattr(e, "type", "") != "ActionTaken" or e.street == "preflop":
            continue
        info, st = e.info or {}, e.street
        if info.get("src") == "solver":
            into[f"{st}.solver"] = into.get(f"{st}.solver", 0) + 1
            if st == "flop":
                sub = str(info.get("flop", "live"))
                into[f"flop.{sub}"] = into.get(f"flop.{sub}", 0) + 1
            if info.get("solve_ms") and not info.get("cached"):
                into[f"{st}.solve_ms"] = into.get(f"{st}.solve_ms", 0) + int(info["solve_ms"])
                into[f"{st}.solves"] = into.get(f"{st}.solves", 0) + 1
        elif info.get("fallback") and info.get("fallback_reason", "no_spot") != "off":
            into[f"{st}.fallback"] = into.get(f"{st}.fallback", 0) + 1
            rk = f"{st}.fb_{info.get('fallback_reason', 'no_spot')}"
            into[rk] = into.get(rk, 0) + 1
            if info.get("fallback_reason") == "timeout":
                into[f"{st}.timeout"] = into.get(f"{st}.timeout", 0) + 1
        else:
            into[f"{st}.heur"] = into.get(f"{st}.heur", 0) + 1


def play_hand(bots: list[Bot], seed: int, button: int = 0, detail: dict[str, Any] | None = None) -> list[int]:
    """One hand from fresh stacks. Cards depend only on `seed` and `button`, not on which bot sits where.
    Returns the chip result per seat. `detail` (optional dict) receives ``adj`` (all-in-adjusted chips per seat,
    HU only) and decision counts under ``tally``."""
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
    res = [eng.stacks[i] - STACK for i in range(n)]
    if detail is not None:
        from .adjust import allin_adjusted
        adj = allin_adjusted(eng)
        detail["adj"] = adj if adj is not None else [float(x) for x in res]
        detail["allin"] = adj is not None
        tally_decisions(eng, detail.setdefault("tally", {}))
    return res


def duplicate_group(level_test: str, level_ref: str, n_seats: int, seed: int, client: Any = None,
                    detail: dict[str, Any] | None = None) -> float:
    """Net bb won by the tested bot over one duplicated deal: it sits in every seat once (HU: 2 hands;
    6-max: 6 hands) with identical hole cards/board per seat; the other seats are reference bots.
    `detail` receives ``adj_bb`` (all-in-adjusted net bb, HU), ``allins`` and decision ``tally``."""
    total, adj, allins = 0, 0.0, 0
    for k in range(n_seats):
        bots = [make_bot(level_test if s == k else level_ref, seed * 31 + s * 7 + (s == k), client)
                for s in range(n_seats)]
        d: dict[str, Any] | None = {} if detail is not None else None
        total += play_hand(bots, seed, detail=d)[k]
        if d is not None:
            adj += d["adj"][k]
            allins += d["allin"]
            t = detail.setdefault("tally", {})
            for key, v in d["tally"].items():
                t[key] = t.get(key, 0) + v
    if detail is not None:
        detail["adj_bb"], detail["allins"] = adj / BB, allins
    return total / BB


def run_chunk(level_test: str, level_ref: str, n_seats: int, base_seed: int, deals: range,
              client: Any = None) -> tuple[list[float], list[float], dict[str, int]]:
    """(raw bb per deal, all-in-adjusted bb per deal, decision tally)."""
    raw, adj, tally = [], [], {}
    for d in deals:
        det: dict[str, Any] = {}
        raw.append(duplicate_group(level_test, level_ref, n_seats, deal_seed(base_seed, d), client, det))
        adj.append(det["adj_bb"])
        for k, v in det["tally"].items():
            tally[k] = tally.get(k, 0) + v
    return raw, adj, tally
