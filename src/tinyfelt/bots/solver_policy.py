"""Heads-up postflop policy driven by solver-cli strategies (with per-profile tilt)."""
from __future__ import annotations

import math
import random
import re
import time
from typing import Any

from tinyfelt.engine.hand import Action
from tinyfelt.ranges.range import norm_combo
from tinyfelt.solver.client import SolverClient
from tinyfelt.solver.sizes import OFF_TOL, off_tree
from tinyfelt.solver.spot import last_none_reason, spot_with_meta

from .base import DecisionContext, Profile, clamp_raise
from .bot import Bot

_ACT = re.compile(r"^(\w+?)(?:\((\d+)\))?$")


def parse_action(s: str) -> tuple[str, int]:
    m = _ACT.match(s)
    name, amt = (m.group(1), int(m.group(2) or 0)) if m else (s, 0)
    return {"Fold": "fold", "Check": "check", "Call": "call", "Bet": "bet", "Raise": "raise",
            "AllIn": "allin"}.get(name, name.lower()), amt


def clean_mix(probs: list[float], evs: list[float] | None, pot: int, gap_pct: float) -> list[float]:
    """Drop actions whose EV (in the solver's own solution, for this hand) is more than ``gap_pct`` % of the pot below
    the best action: such mass is solver noise on hands that barely reach the node, and playing it costs real EV."""
    if not evs or gap_pct <= 0 or len(evs) != len(probs) or pot <= 0:
        return list(probs)
    best = max(evs)
    out = [p if best - e <= gap_pct / 100.0 * pot else 0.0 for p, e in zip(probs, evs)]
    return out if sum(out) > 1e-9 else list(probs)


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
                 seed: int | None = None, iterations: int | None = None, perf: Any = None,
                 nearest: bool = False) -> None:
        self.client = client
        self.profile = profile or Profile()
        self.streets = tuple(streets) + (("flop",) if flop and "flop" not in streets else ())
        self.rng = random.Random(seed)
        self.iterations = iterations
        from tinyfelt.solver import flop as F
        self.nearest = nearest  # use the nearest presolved texture when the exact flop is missing (flagged approximate)
        mb = perf.cache_max_mb if perf is not None else 0
        if getattr(client, "flop_stores", None) is None:  # shared by every policy on this client (parsed-bundle LRU)
            client.flop_stores = {sp: F.FlopStore(client.cache_dir, sp, mb) for sp in F.SPOT_BASE}
        self.stores = client.flop_stores
        self.last_miss: str | None = None  # why the presolved library did not answer the last flop decision
        self.last_reason: str | None = None  # why the last decide() returned None: off | no_spot | timeout
        self.flop_cap, self.flop_iters, self.flop_timeout = F.LIVE_CAP, F.LIVE_ITERS, 8.0
        self.perf = perf
        self.flop_live, self.exact_sizes = True, False   # perf tiers override
        self.flop_expl, self.live_s = F.LIVE_EXPL_PCT, 0.0
        self.clean_pct = 0.0   # perf tiers set it (see clean_mix)
        if perf is not None:
            if not perf.flop:
                self.streets = tuple(s for s in self.streets if s != 'flop')
            else:
                self.flop_cap, self.flop_iters, self.flop_timeout = perf.flop_cap, perf.flop_iters, perf.flop_budget_s
                self.flop_live, self.flop_expl = perf.flop_live, perf.flop_expl_pct
                self.exact_sizes = perf.exact_flop_sizes
            self.live_s = perf.live_budget_s
            self.clean_pct = perf.clean_gap_pct

    def _build(self, eng: Any, seat: int, street: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
        """The (request, meta) this policy would solve for `seat` right now (shared by decide and prefetch)."""
        its = self.iterations or (None if self.perf is None else
                                 self.perf.turn_iters if street == 'turn' else self.perf.river_iters)
        sp = spot_with_meta(eng, seat, its)
        if sp is not None and self.perf is not None and street != 'flop':
            sp[0]['target_exploitability_pct'] = self.perf.expl_pct
            if self.live_s > 0:  # anytime solve: the solver stops by itself and returns its best strategy so far
                sp[0]['time_limit_ms'] = int(self.live_s * 800)
        return sp

    def _live_timeout(self) -> float | None:
        return self.live_s + 3.0 if self.live_s > 0 else None

    def prefetch(self, eng: Any, seat: int, tag: Any = None) -> bool:
        """Start the solve this bot will need on the current street in the background (think-time solving):
        the flop's live tree (unless a presolved bundle answers) or the turn/river root. True if one was started.
        Same request as ``decide`` builds, so its later ``solve`` just waits for / reuses the result."""
        street = eng.street
        if street not in self.streets or eng.is_over:
            return False
        sp = self._build(eng, seat, street)
        if sp is None:
            return False
        req, meta = sp
        if street != "flop":
            self.client.prefetch(req, tag=tag, timeout=self._live_timeout())
            return True
        from tinyfelt.solver import flop as F
        hole = norm_combo("".join(eng.hole(seat)))
        nraise = sum(1 for a in eng.action_log["preflop"] if a.kind == "raise")
        if self._presolved(eng.board, nraise, req, hole, eng.n)[1] is not None:
            return False
        if not self.flop_live:
            return False
        lreq = F.flop_request(req, meta["hero_range"], meta["villain_range"], meta["hero"] == meta["oop"], hole,
                              cap=self.flop_cap, iters=self.flop_iters, expl_pct=self.flop_expl,
                              time_limit_ms=int(self.flop_timeout * 800), with_ev=self.clean_pct > 0)
        self.client.prefetch(lreq, timeout=self.flop_timeout + 3.0, tag=tag)
        return True

    def _presolved(self, board: list[str], nraise: int, req: dict[str, Any], hole: str, n_seats: int = 2
                   ) -> tuple[Any, Any, str, dict[str, Any], str]:
        """(node, row, src, note, miss) from the presolved flop library; row None = a live solve is needed.
        The library was solved with heads-up-table ranges (BTN opens ~83%), so a heads-up pot at a ring table
        never uses it (miss ``ring_table``): its ranges are much narrower, the flop is solved live instead."""
        from tinyfelt.solver import flop as F
        if n_seats > 2:
            return None, None, "live", {}, "ring_table"
        m = F.match_spot(req["pot"], req["eff_stack"], nraise)
        node = row = None
        src, note, miss = "live", {}, "no_family"
        if m is not None:
            spot, scale = m
            miss = "no_bundle"
            hit = self.stores[spot].lookup(board, self.nearest)
            if hit is not None and self.exact_sizes and self.flop_live and \
                    off_tree(req["action_path"], req["pot"], req["eff_stack"], "flop") > OFF_TOL:
                hit, miss = None, "off_tree"   # the opponent's size is not the library's: solve it live
            if hit is not None:
                bundle, perm, bflop, approx = hit
                node = F.walk(bundle, req["action_path"], scale, req["eff_stack"])
                miss = "walk"
                mapped = F.map_combo(hole, perm)
                row = node["hands"].get(mapped) if node else None
                sub = False
                if node is not None and row is None:
                    miss = "combo"
                    if not self.flop_live:   # no live budget (low tier): the most similar hand of the stored range
                        near = F.nearest_combo([c[0] + perm[c[1]] for c in board], mapped, node["hands"])
                        row, sub = (node["hands"].get(near) if near else None), True
                if row is not None:
                    src = "presolved-approx" if approx or sub else "presolved"
                    note = {"flop_spot": spot, "approx": approx or sub, "similar_hand": sub, "bundle_flop": bflop, "scale": round(scale, 3)}
                    node = {**node, "actions": [F.scale_name(a, scale) for a in node["actions"]]}
        return node, row, src, note, miss

    def decide(self, ctx: DecisionContext) -> tuple[Action, dict[str, Any]] | None:
        self.last_reason = None
        self.last_miss = None
        if ctx.street not in self.streets or ctx.engine is None:
            self.last_reason = "off"
            return None
        sp = self._build(ctx.engine, ctx.seat, ctx.street)
        if sp is None:
            self.last_reason = "no_spot." + (last_none_reason() or "unknown")
            return None
        req, meta = sp
        if ctx.street == "flop":
            return self._decide_flop(ctx, req, meta)
        t0 = time.perf_counter()
        out = self.client.solve(req, timeout=self._live_timeout())
        ms = int((time.perf_counter() - t0) * 1000)
        if out is None:
            self.last_reason = self.client.last_fail if self.client.last_fail.startswith("error") else "timeout"
            return None
        cached = self.client.last_cached
        hands = out.get("hands", {})
        combo = norm_combo("".join(ctx.hole))
        row = hands.get(combo) or next((v for k, v in hands.items() if norm_combo(k) == combo), None)
        similar = None
        if row is None and hands:   # zero reach at this node (hero's own earlier line never takes it): play the
            from tinyfelt.solver import flop as F   # strategy of the most similar hand that does reach it
            similar = F.nearest_combo(ctx.board, combo, hands)
            row = hands.get(similar) if similar else None
        if row is None:
            self.last_reason = "no_spot.hero_combo_missing"
            return None
        names = out["actions"]
        parsed = [parse_action(n) for n in names]
        probs = [max(0.0, float(p)) for p in row["strategy"]]
        raw = probs
        probs = clean_mix(probs, row.get("ev"), ctx.pot, self.clean_pct)
        tilted = tilt_mix(probs, [k for k, _ in parsed], self.profile.tilt)
        i = self.rng.choices(range(len(names)), weights=tilted)[0]
        action = to_engine_action(parsed[i][0], parsed[i][1], ctx)
        info = {"src": "solver", "actions": names, "mix": probs, "raw_mix": raw, "tilted_mix": tilted,
                "ev": row.get("ev"), "chosen": names[i], "mapped_path": out.get("mapped_path"),
                "request_path": req["action_path"], "solve_ms": ms, "cached": cached,
                "exploitability_pct": out.get("exploitability_pct")}
        if similar:
            info["similar_hand"] = similar
        return action, info


    def _decide_flop(self, ctx: DecisionContext, req: dict[str, Any], meta: dict[str, Any]
                     ) -> tuple[Action, dict[str, Any]] | None:
        """Flop: pre-solved canonical bundle if available, else one reduced live solve whose dumped
        tree serves every decision of this flop. None (heuristic fallback) on timeout/miss."""
        from tinyfelt.solver import flop as F
        t0 = time.perf_counter()
        hole = norm_combo("".join(ctx.hole))
        nraise = sum(1 for a in ctx.engine.action_log["preflop"] if a.kind == "raise")
        node, row, src, note, miss = self._presolved(ctx.board, nraise, req, hole, ctx.engine.n)
        if row is None:
            src, note = "live", {"flop_miss": miss}
            self.last_miss = miss
            hero_oop = meta["hero"] == meta["oop"]
            vr = meta["villain_range"]
            if not self.flop_live:
                self.last_reason = "no_live_budget." + miss
                return None
            lreq = F.flop_request(req, meta["hero_range"], vr, hero_oop, hole,
                                  cap=self.flop_cap, iters=self.flop_iters, expl_pct=self.flop_expl,
                                  time_limit_ms=int(self.flop_timeout * 800), with_ev=self.clean_pct > 0)
            out = self.client.solve(lreq, timeout=self.flop_timeout + 3.0)
            if out is None:
                self.last_reason = self.client.last_fail if self.client.last_fail.startswith("error") else "timeout"
                return None
            node = F.walk(out, req["action_path"])
            row = node["hands"].get(hole) if node else None
            if row is None:
                self.last_reason = "no_spot.live_" + ("walk" if node is None else "combo_missing")
                return None
        names = node["actions"]
        parsed = [parse_action(n) for n in names]
        probs = [max(0.0, float(p)) for p in row["strategy"]]
        raw = probs
        probs = clean_mix(probs, row.get("ev"), ctx.pot, self.clean_pct)
        tilted = tilt_mix(probs, [k for k, _ in parsed], self.profile.tilt)
        i = self.rng.choices(range(len(names)), weights=tilted)[0]
        action = to_engine_action(parsed[i][0], parsed[i][1], ctx)
        info = {"src": "solver", "flop": src, "actions": names, "mix": probs, "raw_mix": raw, "tilted_mix": tilted,
                "chosen": names[i], "request_path": req["action_path"],
                "solve_ms": int((time.perf_counter() - t0) * 1000), "cached": self.client.last_cached, **note}
        return action, info


def make_solver_bot(profile: Profile, seed: int | None = None, client: SolverClient | None = None,
                    flop: bool = False, **kw: Any) -> Bot:
    client = client or SolverClient()
    pol = SolverPolicy(client, profile, flop=flop, seed=None if seed is None else seed + 7919, **kw)
    return Bot(profile, seed, postflop_hu=pol)
