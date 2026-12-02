"""Chart-based preflop policy."""
from __future__ import annotations

import random
from functools import lru_cache
from typing import Any

from tinyfelt.engine.hand import Action
from tinyfelt.ranges.charts import chart_for, preflop_range
from tinyfelt.ranges.range import RANKS, Range, class_combos, combos_count

from .base import NOMINAL, DecisionContext, Profile, clamp_raise, postflop_order

_V = {r: i + 2 for i, r in enumerate(RANKS)}


def chen(hi: str, lo: str, suited: bool) -> float:
    pts = {14: 10, 13: 8, 12: 7, 11: 6}
    def p(v: int) -> float:
        return pts.get(v, v / 2)
    a, b = _V[hi], _V[lo]
    s = p(a)
    if a == b:
        return max(5.0, s * 2)
    if suited:
        s += 2
    gap = a - b - 1
    s -= {0: 0, 1: 1, 2: 2, 3: 4}.get(gap, 5)
    if gap <= 1 and a < 12:
        s += 1
    return s


@lru_cache(maxsize=1)
def combo_scores() -> dict[str, float]:
    """combo -> strength score (Chen), used to rank hands for widening/tightening."""
    out: dict[str, float] = {}
    for i, hi in enumerate(RANKS):
        for lo in RANKS[: i + 1]:
            kinds = ["p"] if hi == lo else ["s", "o"]
            for k in kinds:
                for c in class_combos(hi, lo, k):
                    out[c] = chen(hi, lo, k != "o") + 0.001 * (_V[hi] + _V[lo])  # tiebreak
    return out


def top_fraction(frac: float, exclude: set[str] | None = None) -> Range:
    """Best `frac` of all 1326 combos by score (excluding `exclude`)."""
    sc = combo_scores()
    ex = exclude or set()
    order = sorted((c for c in sc if c not in ex), key=lambda c: -sc[c])
    return {c: 1.0 for c in order[: int(1326 * frac)]}


def scale_range(r: Range, scale: float, exclude: set[str] | None = None) -> Range:
    """Widen (scale>1: add best hands not in r/exclude) or tighten (drop weakest) to ~scale x combos."""
    if not r or abs(scale - 1.0) < 0.02:
        return r
    sc = combo_scores()
    total = combos_count(r)
    target = total * max(0.0, scale)
    if scale > 1:
        out = dict(r)
        add = target - total
        for c in sorted((c for c in sc if c not in r and c not in (exclude or ())), key=lambda c: -sc[c]):
            if add <= 0:
                break
            out[c] = min(1.0, add)
            add -= 1.0
        return out
    out, cum = {}, 0.0
    for c in sorted(r, key=lambda c: -sc[c]):
        if cum >= target:
            break
        w = min(r[c], target - cum)
        out[c] = w
        cum += w
    return out


class PreflopBot:
    def __init__(self, profile: Profile | None = None, rng: random.Random | None = None) -> None:
        self.profile = profile or Profile()
        self.rng = rng or random.Random()

    # ---- ranges
    def ranges_for(self, ctx: DecisionContext) -> tuple[str, Range, Range]:
        """(scenario_key, raise_range, call_range) after profile adjustments."""
        p, pf = self.profile, ctx.preflop
        sc, pos = pf["scenario"], ctx.position
        rs = p.range_scale
        ch = chart_for(len(ctx.positions))
        hu = len(ctx.positions) == 2
        if sc == "open":
            lookup = "BTN" if (pos == "BB" or (len(ctx.positions) == 2)) else pos
            raise_r = preflop_range(lookup, "open", chart=ch)
            raise_r = scale_range(raise_r, rs if hu else rs * p.pfr_target / NOMINAL["pfr"])  # HU chart is already ~83%
            call_r: Range = {}
            if pf["limpers"] and pos != "BB":
                key = "iso"
            else:
                key = "open"
            return key, raise_r, call_r
        if sc == "vs_open" or (sc == "vs_3bet" and not pf["hero_is_opener"]):
            opener = pf["opener_pos"] if sc == "vs_open" else pf["opener_pos"]
            if sc == "vs_open":
                size = "big" if hu and ctx.bets[pf["last_raiser"]] >= 3.4 * ctx.bb else None
                r3 = preflop_range(pos, "vs_open", opener=opener, action="3bet", chart=ch, size=size)
                rc = preflop_range(pos, "vs_open", opener=opener, action="call", chart=ch, size=size)
            else:  # we called/limped and now face a 3bet from someone else: tight
                r3 = preflop_range(pos, "vs_4bet", action="5bet", chart=ch)
                rc = preflop_range(pos, "vs_4bet", action="call", chart=ch)
            r3 = scale_range(r3, rs * p.threebet_target / NOMINAL["threebet"])
            cw = rs * p.cold_call_widen * (1.0 if hu else max(0.2, (p.vpip_target - p.pfr_target) / (NOMINAL["vpip"] - NOMINAL["pfr"])))
            rc = scale_range(rc, cw, exclude=set(r3))
            return sc, r3, rc
        if sc == "vs_3bet":  # hero opened
            r4 = preflop_range(pos, "vs_3bet", threebettor=pf["last_raiser_pos"], action="4bet", chart=ch)
            rc = preflop_range(pos, "vs_3bet", threebettor=pf["last_raiser_pos"], action="call", chart=ch)
            r4 = scale_range(r4, rs)
            rc = scale_range(rc, rs * p.cold_call_widen, exclude=set(r4))
            return sc, r4, rc
        r5 = preflop_range(pos, "vs_4bet", action="5bet", chart=ch)
        rc = preflop_range(pos, "vs_4bet", action="call", chart=ch)
        return "vs_4bet", scale_range(r5, rs), scale_range(rc, rs, exclude=set(r5))

    # ---- sizing
    def raise_to(self, ctx: DecisionContext, key: str) -> int:
        bb = ctx.bb
        cur = max(ctx.bets)
        if key == "open":
            to = 3 * bb if ctx.position == "SB" and len(ctx.positions) > 2 else int(2.5 * bb)
        elif key == "iso":
            to = int(3.5 * bb) + bb * ctx.preflop["limpers"]
        elif key == "vs_open":
            ip = postflop_order(ctx.positions, ctx.seat) > postflop_order(ctx.positions, ctx.preflop["last_raiser"])
            to = int((3 if ip else 4) * cur) + (cur if ctx.preflop["callers"] else 0)
        elif key == "vs_3bet":
            to = int(2.3 * cur)
        else:
            to = ctx.legal.max_raise_to or cur
        total = ctx.bets[ctx.seat] + ctx.stack
        if to >= 0.75 * total or total - to < 0.25 * total:
            to = total
        return to

    def decide(self, ctx: DecisionContext) -> tuple[Action, dict[str, Any]]:
        lg, pf = ctx.legal, ctx.preflop
        key, rr, cr = self.ranges_for(ctx)
        combo = ctx.hole[0] + ctx.hole[1]
        from tinyfelt.ranges.range import norm_combo
        combo = norm_combo(combo)
        wr, wc = rr.get(combo, 0.0), cr.get(combo, 0.0)
        # BB facing only limps: check, but raise strong hands
        pr = min(1.0, wr)
        pc = min(1.0 - pr, wc)
        info: dict[str, Any] = {"src": "chart", "scenario": key, "position": ctx.position,
                                "freq": {"raise": round(pr, 3), "call": round(pc, 3)}}
        u = self.rng.random()
        if pf["scenario"] == "open" and ctx.position == "BB" and lg.can_check:
            # facing limps only: raise with premium-ish hands
            top = preflop_range("BTN", "open", chart=chart_for(len(ctx.positions)))
            act = "raise" if u < 0.35 * min(1.0, top.get(combo, 0.0)) and pf["limpers"] else "check"
            info["scenario"] = "bb_vs_limps"
            if act == "raise":
                a = clamp_raise(lg, int(3.5 * ctx.bb) + ctx.bb * pf["limpers"])
                if a:
                    info["sampled"] = "raise"
                    return a, info
            info["sampled"] = "check"
            return Action("check"), info
        if u < pr:
            a = clamp_raise(lg, self.raise_to(ctx, key))
            if a is not None:
                info["sampled"] = "raise"
                return a, info
            pc = 1.0  # cannot raise (e.g. already all-in effectively): call
        elif u < pr + pc:
            pass
        else:
            # fold / check / maybe limp
            if lg.can_check:
                info["sampled"] = "check"
                return Action("check"), info
            if (key == "open" and self.profile.limp_freq > 0 and lg.call_amount <= ctx.bb
                    and self.rng.random() < self.profile.limp_freq
                    and combo_scores()[combo] >= 3.0):
                info["sampled"] = "limp"
                return Action("call"), info
            info["sampled"] = "fold"
            return Action("fold"), info
        info["sampled"] = "call"
        if lg.call_amount <= 0:
            return Action("check"), info
        return Action("call"), info
