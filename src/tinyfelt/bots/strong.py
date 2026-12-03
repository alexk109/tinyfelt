"""Strong postflop policy: range-based mixing, texture-driven sizing, multi-street plans, MDF-aware defense."""
from __future__ import annotations

import random
import zlib
from typing import Any

from tinyfelt.engine.hand import Action
import eval7

from tinyfelt.ranges.equity import _card, equity_vs_ranges
from tinyfelt.ranges.narrow import strength_percentiles
from tinyfelt.ranges.range import Range, remove_cards

from .base import DecisionContext, Profile, clamp_raise
from .texture import (Texture, analyze, backdoor, draw_outs, hand_class, pair_kind)

SIZES = (0.25, 0.33, 0.5, 0.66, 0.8, 1.0, 1.25, 1.5)
N_SAMPLES = 16


def bluff_ratio(size: float) -> float:
    """Bluffs per value bet that make the opponent indifferent: s / (1 + s)  (= bluff share s/(1+2s))."""
    return size / (1.0 + size)


def mix_probs(weights: list[float], quality: list[float], mass: float) -> list[float]:
    """Spread `mass` (fraction of the whole range to bluff with) over candidates proportionally to quality.
    weights: range weight share of each candidate (sums with others to <= 1); returns per-candidate probability."""
    tot = sum(w * q for w, q in zip(weights, quality))
    if tot <= 0:
        return [0.0] * len(weights)
    return [min(1.0, mass * q / tot) for q in quality]


def spot_size(street: str, tex: Texture, adv: float, nut_adv: float, n_opp: int, ip: bool) -> float:
    """Pot-fraction bet size for the whole range at this spot (texture + range/nut advantage)."""
    if street == "flop":
        if tex.dry:
            s = 0.33 if adv > 0.015 else 0.5
        elif tex.wet:
            s = 0.75
        else:
            s = 0.5 if adv > 0.015 else 0.66
        if tex.paired and adv > 0.0:
            s = 0.33
        if n_opp >= 2:
            s = max(s, 0.5)
        if nut_adv > 0.15:
            s = max(s, 0.66)
    elif street == "turn":
        s = 0.75 if tex.wet else 0.66
        if tex.dry and adv > 0.04:
            s = 0.5
        if nut_adv > 0.12:
            s = 1.0
        if nut_adv > 0.3:
            s = 1.25
    else:
        s = 0.66
        if nut_adv > 0.1:
            s = 1.0
        if nut_adv > 0.25:
            s = 1.5
        if nut_adv < -0.1:
            s = 0.4
    if not ip and street == "flop":
        s = min(s, 0.66)
    return s


class _FastEq:
    """Heads-up equity of many hero combos vs one fixed range (board dead cards removed once)."""

    def __init__(self, r: Range, board: list[str]) -> None:
        self.board = [_card(c) for c in board]
        self.hands = [(c[:2], c[2:], (_card(c[:2]), _card(c[2:])), w) for c, w in r.items()
                      if c[:2] not in board and c[2:] not in board]

    def eq(self, hero: list[str], samples: int) -> float:
        hs = set(hero)
        hands = [(cc, w) for a, b, cc, w in self.hands if a not in hs and b not in hs]
        if not hands:
            return 0.5
        hr = eval7.HandRange.__new__(eval7.HandRange)
        hr.string = ""
        hr.tokens = []
        hr.hands = hands
        return float(eval7.py_hand_vs_range_monte_carlo(tuple(_card(c) for c in hero), hr, self.board, samples))


def nearest_size(x: float) -> float:
    return min(SIZES, key=lambda v: abs(v - x))


class StrongPostflop:
    def __init__(self, profile: Profile, rng: random.Random, samples: int = 1500) -> None:
        self.profile = profile
        self.rng = rng
        self.samples = samples
        self.plans: dict[tuple[int, int], dict[str, Any]] = {}
        self._ro: Any = None

    # ------------------------------------------------------------ range analysis
    def _hero_range(self, ctx: DecisionContext) -> Range:
        board = set(ctx.board)
        if ctx.engine is not None:
            try:
                from .range_tracker import get_tracker
                r = get_tracker(ctx.engine).range_for(ctx.seat)
                r = remove_cards(r, board)
                if r:
                    return r
            except Exception:
                pass
        return {ctx.hole[0] + ctx.hole[1]: 1.0}

    def _sample(self, r: Range, k: int) -> list[str]:
        combos = list(r)
        if len(combos) <= k:
            return combos
        return self.rng.choices(combos, weights=[r[c] for c in combos], k=k)

    def _analyze(self, ctx: DecisionContext, lead: int) -> dict[str, Any]:
        """Equity distribution of hero's range vs the lead opponent's range, nut advantage, per-sample classes."""
        board, hole = ctx.board, ctx.hole
        opp = remove_cards(ctx.opp_ranges[lead], hole)
        if not opp:
            opp = ctx.opp_ranges[lead]
        hero_r = self._hero_range(ctx)
        sam = self._sample(hero_r, N_SAMPLES)
        eqs, outs, kinds = [], [], []
        fe = _FastEq(opp, board)
        for c in sam:
            h = [c[:2], c[2:]]
            eqs.append(fe.eq(h, 120))
            outs.append(draw_outs(h, board))
            kinds.append(pair_kind(h, board))
        opp_sam = self._sample(opp, 8)
        fh = _FastEq(hero_r, board)
        opp_nuts = 0
        for c in opp_sam:
            e = fh.eq([c[:2], c[2:]], 80)
            opp_nuts += e >= 0.8
        hero_nuts = sum(1 for e in eqs if e >= 0.8) / max(1, len(eqs))
        adv = sum(eqs) / max(1, len(eqs)) - 0.5
        return {"opp": opp, "eqs": eqs, "outs": outs, "kinds": kinds, "sam": sam,
                "adv": adv, "nut_adv": hero_nuts - opp_nuts / max(1, len(opp_sam))}

    def _blockers(self, ctx: DecisionContext, opp: Range, s: float) -> tuple[dict[str, float], float]:
        """Per-card weight of opponent's calling combos (top 1/(1+s) of their range by strength)."""
        pct = strength_percentiles(remove_cards(opp, ctx.hole), ctx.board)
        thr = 1.0 - 1.0 / (1.0 + s)
        card_w: dict[str, float] = {}
        tot = 0.0
        for c, p in pct.items():
            if p >= thr:
                w = opp.get(c, 0.0)
                tot += w
                card_w[c[:2]] = card_w.get(c[:2], 0.0) + w
                card_w[c[2:]] = card_w.get(c[2:], 0.0) + w
        return card_w, tot

    def _block_quality(self, ctx: DecisionContext, opp: Range, s: float, combo: str,
                       cache: dict[str, Any]) -> float:
        """>1 when holding `combo` blocks the opponent's calling range more than average (good river bluff)."""
        if "bw" not in cache:
            cache["bw"] = self._blockers(ctx, remove_cards(opp, []), s)
        card_w, tot = cache["bw"]
        if tot <= 0:
            return 1.0
        blocked = (card_w.get(combo[:2], 0.0) + card_w.get(combo[2:], 0.0)) / (2 * tot)
        # average blocked share of a random 2-card hand ~ 4 cards of ~47 live -> compare
        return max(0.2, min(2.5, 0.5 + blocked * 9.0))

    def _range_rank(self, ctx: DecisionContext, outs: int) -> float:
        """Showdown-strength percentile of our hand within our own range (draws get a bonus before the river)."""
        r = dict(self._hero_range(ctx))
        mine = ctx.hole[0] + ctx.hole[1]
        if mine not in r:
            mine = ctx.hole[1] + ctx.hole[0]
        r.setdefault(mine, 1.0)
        pct = strength_percentiles(r, ctx.board).get(mine, 0.5)
        if outs >= 8 and ctx.street != "river":
            pct = min(1.0, pct + 0.25)
        elif outs >= 4 and ctx.street == "flop":
            pct = min(1.0, pct + 0.1)
        return pct

    # ------------------------------------------------------------ helpers
    def _plan(self, ctx: DecisionContext) -> dict[str, Any]:
        key = (id(ctx.engine), ctx.seat)
        pl = self.plans.get(key)
        if pl is None or pl.get("street_n", 0) > len(ctx.board):
            if len(self.plans) > 64:
                self.plans.clear()
            pl = {"street_n": len(ctx.board), "bluffed": False, "bet": False, "adv": None}
            self.plans[key] = pl
        pl["street_n"] = len(ctx.board)
        return pl

    def _bet_to(self, ctx: DecisionContext, frac: float) -> Action:
        lg = ctx.legal
        cur = max(ctx.bets)
        to = cur + int(frac * (ctx.pot + ctx.to_call))
        mine = ctx.bets[ctx.seat]
        if to - mine > 0.55 * ctx.stack or ctx.stack - (to - mine) < 0.3 * (ctx.pot + ctx.to_call):
            to = mine + ctx.stack
        return clamp_raise(lg, to) or (Action("call") if ctx.to_call else Action("check"))

    # ------------------------------------------------------------ decision
    def decide(self, ctx: DecisionContext) -> tuple[Action, dict[str, Any]]:
        action, info = self._decide_base(ctx)
        if self.profile.think_n > 0 or self.think_s > 0:
            action, info = self._refine(ctx, action, info)
        return action, info

    think_s = 0.0  # per-decision time cap (s) set from the perf tier; 0 = use profile.think_n only

    def _refine(self, ctx: DecisionContext, action: Action, info: dict[str, Any]) -> tuple[Action, dict[str, Any]]:
        """Thinking time: Monte-Carlo rollouts of each candidate action; override the heuristic only when a
        candidate beats it by `think_margin` pots (robust score over opponent continuation variants)."""
        from .rollout import Rollouts
        p, lg = self.profile, ctx.legal
        if ctx.street not in p.think_streets:
            return action, info
        cands: list[tuple[str, str, float]] = []
        if ctx.to_call > 0:
            if lg.can_fold:
                cands.append(("fold", "fold", 0.0))
            cands.append(("call", "call", 0.0))
        else:
            cands.append(("check", "check", 0.0))
        cur = max(ctx.bets)
        mine = ctx.bets[ctx.seat]
        if lg.min_raise_to is not None and lg.max_raise_to is not None:
            seen: set[int] = set()
            for frac in ((0.75, 1.25) if ctx.to_call > 0 else (0.33, 0.66, 1.0)):
                to = int(cur + frac * (ctx.pot + ctx.to_call))
                if to - mine > 0.55 * ctx.stack:
                    to = mine + ctx.stack
                to = max(lg.min_raise_to, min(lg.max_raise_to, to))
                if to not in seen:
                    seen.add(to)
                    cands.append((f"raise{to}", "raise", float(to)))
        if len(cands) < 2:
            return action, info
        if action.kind == "raise":
            hl = min((c for c in cands if c[1] == "raise"), key=lambda c: abs(c[2] - action.amount), default=None)
            hlabel = hl[0] if hl else cands[0][0]
        else:
            hlabel = action.kind if action.kind in ("fold", "call", "check") else cands[0][0]
        if self._ro is None:
            self._ro = Rollouts(random.Random(0))
        # own reproducible stream per spot: thinking never shifts the heuristic's random choices
        self._ro.rng.seed(zlib.crc32(repr((ctx.hole, ctx.board, ctx.pot, ctx.to_call)).encode()))  # not hash(): str hashes vary per process
        res = self._ro.evaluate(ctx, self._hero_range(ctx), cands, p.think_n or 60, self.think_s)
        if not res or hlabel not in res:
            return action, info
        allowed = [k for k in res if p.think_raise or not k.startswith("raise") or k == hlabel]
        if hlabel == "call" and p.think_fold_rank <= 1.0 and self._range_rank(ctx, 0) >= p.think_fold_rank:
            # the rollout's opponent model is polar (worst-case variants): do not fold hands that sit high in our
            # own range (those overrides lost ~100 bb on eq .6-.73 river hands on the mixed bank)
            allowed = [k for k in allowed if k != "fold"]
        best = max(allowed, key=lambda k: res[k]["score"])
        gain = res[best]["score"] - res[hlabel]["score"]
        info["think"] = {"h": hlabel, "best": best, "gain": round(gain / max(1, ctx.pot), 3), "n": res[hlabel]["n"],
                         "ev": {k: round(v["score"] / ctx.bb, 2) for k, v in res.items()}}
        if best != hlabel and gain > p.think_margin * ctx.pot:
            info["why"] = "think:" + best
            info["overrode"] = hlabel
            c = next(c for c in cands if c[0] == best)
            if c[1] == "raise":
                return Action("raise", int(c[2])), info
            return Action(c[1]), info
        return action, info

    def _decide_base(self, ctx: DecisionContext) -> tuple[Action, dict[str, Any]]:
        p, rng = self.profile, self.rng
        n = len(ctx.opponents)
        lg = ctx.legal
        street = ctx.street
        # lead opponent: biggest street bet, else the preflop aggressor, else first
        lead = max(ctx.opponents, key=lambda o: (ctx.bets[o], o == ctx.preflop_aggressor))
        tex = analyze(ctx.board)
        eq_true = equity_vs_ranges(ctx.hole, ctx.board, [ctx.opp_ranges[o] for o in ctx.opponents],
                                   self.samples, 0.08, rng)
        an = self._analyze(ctx, lead)
        eq_hu = eq_true if n == 1 else equity_vs_ranges(ctx.hole, ctx.board, [an["opp"]], self.samples, 0.08, rng)
        noise = rng.gauss(0, p.noise)
        eq_hu_n, eq_n = eq_hu + noise, eq_true + noise
        outs = draw_outs(ctx.hole, ctx.board)
        kind = pair_kind(ctx.hole, ctx.board)
        cls = hand_class(eq_hu_n, outs, kind, n)
        plan = self._plan(ctx)
        mw = 0.55 ** (n - 1)
        info: dict[str, Any] = {"src": "heuristic", "mode": "strong", "equity": round(eq_true, 3),
                                "eq_hu": round(eq_hu, 3), "cls": cls, "tex": tex.label, "n_opp": n,
                                "adv": round(an["adv"], 3), "nut_adv": round(an["nut_adv"], 3), "draw": outs >= 8}
        sample_cls = [hand_class(e, o, k, n) for e, o, k in zip(an["eqs"], an["outs"], an["kinds"])]
        if ctx.to_call > 0:
            return self._facing(ctx, info, tex, an, cls, eq_n, eq_hu_n, outs, sample_cls, plan, lead)
        return self._unopened(ctx, info, tex, an, cls, eq_hu_n, outs, sample_cls, plan, lead, mw)

    # ---- check or bet
    def _unopened(self, ctx, info, tex, an, cls, eq_hu, outs, sample_cls, plan, lead, mw):
        p, rng = self.profile, self.rng
        n, street, lg = len(ctx.opponents), ctx.street, ctx.legal
        if lg.min_raise_to is None:
            info["why"] = "cannot_bet"
            return Action("check"), info
        adv, nut_adv = an["adv"], an["nut_adv"]
        s0 = spot_size(street, tex, adv, nut_adv, n, ctx.in_position)
        if rng.random() < 0.15:
            s0 = nearest_size(s0 * rng.choice((0.75, 1.3)))
        agg = ctx.preflop_aggressor == ctx.seat
        vthr = 0.52 + 0.14 * min(s0, 1.5) + 0.07 * (n - 1)
        eqs = an["eqs"]
        k = max(1, len(eqs))
        vfrac = sum(1 for e in eqs if e >= vthr) / k
        info["size"] = s0
        info["vthr"] = round(vthr, 3)
        # ---- value
        if eq_hu >= vthr:
            trap = {"dry": 0.28 if not ctx.in_position else 0.18, "semi": 0.1, "wet": 0.02}[tex.label]
            if street == "river":
                trap = 0.12 if not ctx.in_position else 0.0
            if cls == "nuts" and n == 1 and rng.random() < trap:
                info["why"] = "trap_check"
                plan["bet"] = False
                return Action("check"), info
            s = s0
            if cls in ("medium", "strong") and eq_hu < vthr + 0.06:
                s = min(s0, 0.5)  # thin value: smaller
            # no thin value betting OOP into several opponents
            if cls == "medium" and (n >= 2 or (not ctx.in_position and street != "flop")) and rng.random() < 0.5:
                info["why"] = "check_medium"
                return Action("check"), info
            info["why"] = "value_bet"
            plan["bet"] = True
            return self._bet_to(ctx, s), info
        # ---- bluff candidates
        # donk bets OOP are rare for non-aggressors
        mass = vfrac * bluff_ratio(s0) * p.bluff_freq * (0.5 + 0.5 * p.aggression) * mw * p.bluff_boost
        if street == "flop" and agg and ctx.in_position and adv > 0.02:
            mass *= 1.3
        if not agg and not ctx.in_position and street == "flop":
            mass *= 0.3
        if plan.get("bluffed"):
            mass *= 1.5 if adv > 0.0 else 0.4  # barrel on good turn cards for our range
        cache: dict[str, Any] = {}
        weights, quality = [], []
        mine_q = 0.0
        for c, cl, o, e in zip(an["sam"], sample_cls, an["outs"], an["eqs"]):
            q = self._cand_quality(ctx, street, cl, o, tex, agg, an, s0, c, cache)
            weights.append(1.0 / k)
            quality.append(q)
        mine_q = self._cand_quality(ctx, street, cls, outs, tex, agg, an, s0, ctx.hole[0] + ctx.hole[1], cache)
        if mine_q > 0:
            pr = mix_probs(weights, quality + [], mass)
            # probability for me: mass * my quality / total quality
            tot = sum(w * q for w, q in zip(weights, quality))
            pb = min(1.0, mass * mine_q / tot) if tot > 0 else 0.0
            info["bluff_p"] = round(pb, 3)
            if rng.random() < pb and eq_hu < 0.62:
                info["why"] = "bluff"
                plan["bluffed"] = True
                plan["bet"] = True
                return self._bet_to(ctx, s0), info
        info["why"] = "check"
        return Action("check"), info

    def _cand_quality(self, ctx, street, cl, outs, tex, agg, an, s0, combo, cache) -> float:
        if street in ("flop", "turn"):
            q = {"strong_draw": 1.0, "draw": 0.8, "weak_draw": 0.45, "air": 0.2, "weak_sd": 0.05}.get(cl, 0.0)
            if cl == "air":
                h = [combo[:2], combo[2:]]
                if backdoor(h, ctx.board):
                    q += 0.15
                if street == "turn":
                    q *= 0.6
            return q
        # river: busted hands without showdown value; choose by blockers
        if cl in ("air", "weak_draw", "draw", "strong_draw"):
            return 0.5 * self._block_quality(ctx, an["opp"], s0, combo, cache)
        return 0.0

    # ---- facing a bet / raise
    def _facing(self, ctx, info, tex, an, cls, eq_n, eq_hu, outs, sample_cls, plan, lead):
        p, rng = self.profile, self.rng
        n, street, lg = len(ctx.opponents), ctx.street, ctx.legal
        pot_before = max(1, ctx.pot - ctx.to_call)
        s_f = ctx.to_call / pot_before
        if p.realize > 0 and street != "river":
            # hands that cannot improve realise less than their raw equity vs a betting range
            pen = {"air": 0.30, "weak_sd": 0.18, "weak_draw": 0.15, "draw": 0.08, "medium": 0.08}.get(cls, 0.0)
            eq_n *= 1.0 - p.realize * pen
            eq_hu *= 1.0 - p.realize * pen
            info["realize"] = round(1.0 - p.realize * pen, 3)
        req = ctx.to_call / (ctx.pot + ctx.to_call)
        real = 1.0 if ctx.in_position else 0.94
        if street == "river":
            real = 1.0
        thr = req / real + p.call_threshold_shift
        if s_f <= 0.4:
            thr -= 0.04  # defend wider vs small bets
        elif s_f >= 1.0:
            thr += 0.02
        if outs >= 8 and street != "river":
            thr -= 0.03
        # minimum-defense nudge: top (1/(1+s)) of our range by equity continues
        eqs = sorted(an["eqs"])
        if n == 1 and eqs:
            mdf = 1.0 / (1.0 + s_f)
            q_idx = int((1 - mdf) * len(eqs))
            mdf_eq = eqs[min(q_idx, len(eqs) - 1)]
            q_s = int((1 - min(1.0, mdf * p.mdf_scale)) * len(eqs))
            mdf_eq_s = eqs[min(q_s, len(eqs) - 1)]
            info["mdf_eq"] = round(mdf_eq, 3)
            if eq_hu >= mdf_eq and eq_n >= thr - 0.05:
                thr -= 0.03
            if p.mdf_scale > 0 and ctx.street != "flop":
                rank = self._range_rank(ctx, outs)
                info["rank"] = round(rank, 3)
                if rank >= 1.0 - min(1.0, mdf * p.mdf_scale):
                    thr = min(thr, eq_n - 1e-6)
                    info["mdf_defend"] = True
        if n >= 2 and p.mdf_scale > 0 and street != "flop":
            mdf = 1.0 / (1.0 + s_f)
            rank = self._range_rank(ctx, outs)
            info["rank"] = round(rank, 3)
            if rank >= 1.0 - min(1.0, mdf * p.mdf_scale * p.mw_defend):
                thr = min(thr, eq_n - 1e-6)
                info["mdf_defend"] = True
        if street == "flop" and p.flop_call:
            thr += p.flop_call
        info["thr"] = round(thr, 3)
        info["required"] = round(req, 3)
        can_raise = lg.min_raise_to is not None
        checked_earlier = any(a.seat == ctx.seat and a.kind == "check" for a in ctx.street_actions)
        k = max(1, len(an["eqs"]))
        nuts_frac = sum(1 for c in sample_cls if c == "nuts") / k
        raise_p = 0.0
        if can_raise:
            if cls == "nuts":
                raise_p = 0.9 if street == "river" else (0.65 if tex.dry else 0.8)
                if n > 1:
                    raise_p *= 0.9
            elif cls == "strong":
                raise_p = 0.12 + (0.12 if tex.wet else 0.0) + (0.12 if s_f <= 0.4 else 0.0)
                if street == "river":
                    raise_p *= 0.5
                if n > 1:
                    raise_p *= 0.4
            elif cls in ("strong_draw", "draw", "weak_draw") and street != "river" and n == 1:
                rs = 0.9
                mass = (nuts_frac + 0.15 * sum(1 for c in sample_cls if c == "strong") / k) \
                    * bluff_ratio(rs) * 2.0 * p.bluff_freq * (0.5 + 0.5 * p.aggression)
                if checked_earlier and not ctx.in_position:
                    mass *= 1.5  # check-raise with value + draws
                weights = [1.0 / k] * k
                quality = [{"strong_draw": 1.0, "draw": 0.7, "weak_draw": 0.2}.get(c, 0.0) for c in sample_cls]
                tot = sum(w * q for w, q in zip(weights, quality))
                mine = {"strong_draw": 1.0, "draw": 0.7, "weak_draw": 0.2}[cls]
                raise_p = min(0.85, mass * mine / tot) if tot > 0 else 0.0
            elif street == "river" and cls in ("air", "weak_sd") and n == 1 and eq_n < thr:
                cache: dict[str, Any] = {}
                bq = self._block_quality(ctx, an["opp"], 1.0, ctx.hole[0] + ctx.hole[1], cache)
                raise_p = 0.025 * bq * p.bluff_freq
        raise_p = min(0.95, raise_p * p.raise_scale)
        info["raise_p"] = round(raise_p, 3)
        if raise_p > 0 and rng.random() < raise_p:
            rf = 0.75 if (tex.dry and street != "river") else 1.0
            info["why"] = "raise_value" if cls in ("nuts", "strong") else "raise_bluff"
            return self._bet_to(ctx, rf), info
        if eq_n >= thr or (cls == "nuts"):
            info["why"] = "call"
            return Action("call"), info
        info["why"] = "fold"
        return Action("fold"), info
