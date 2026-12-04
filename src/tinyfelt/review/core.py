"""Hand and session review: preflop chart deviations, HU solver EV loss, multiway equity verdicts."""
from __future__ import annotations

import json
import re
import time
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from tinyfelt.bots.base import build_context, classify_preflop
from tinyfelt.bots.range_tracker import get_tracker
from tinyfelt.engine.hand import Action, HandEngine
from tinyfelt.ranges.charts import chart_for, preflop_range
from tinyfelt.ranges.equity import equity_vs_ranges
from tinyfelt.ranges.range import norm_combo
from tinyfelt.solver.client import SolverClient
from tinyfelt.solver.spot import HERO_EXTRA_W, spot_with_meta  # noqa: F401
from tinyfelt.store import Store

OFF_TREE_FRAC = 0.25
DEVIATION_FREQ = 0.15
_ACT = re.compile(r"^(\w+?)(?:\((\d+)\))?$")


@dataclass
class DecisionReview:
    hand_no: int | None
    hand_index: int
    seat: int
    street: str
    action_index: int
    board: list[str]
    hole: list[str]
    pot: int
    to_call: int
    hero_action: dict[str, Any]
    spot_key: str
    method: str                      # chart | solver | equity
    ev_loss_bb: float = 0.0          # postflop only (>= 0)
    verdict: str = ""                # preflop: ok/deviation; postflop: +/-
    approximate: bool = False
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class HandReview:
    hand_no: int | None
    seat: int
    decisions: list[DecisionReview]

    @property
    def ev_loss_bb(self) -> float:
        return sum(d.ev_loss_bb for d in self.decisions)

    def to_dict(self) -> dict[str, Any]:
        return {"hand_no": self.hand_no, "seat": self.seat, "ev_loss_bb": self.ev_loss_bb,
                "decisions": [asdict(d) for d in self.decisions]}


@dataclass
class SessionReview:
    hands: int
    decisions: int
    total_ev_loss_bb: float
    worst: list[DecisionReview]
    worst_preflop: list[DecisionReview]
    leaks: list[dict[str, Any]]
    stats: dict[int, dict[str, Any]]
    elapsed_s: float = 0.0
    hand_reviews: list[HandReview] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"hands": self.hands, "decisions": self.decisions, "total_ev_loss_bb": self.total_ev_loss_bb,
                "worst": [asdict(d) for d in self.worst],
                "worst_preflop": [asdict(d) for d in self.worst_preflop],
                "leaks": self.leaks, "stats": {str(k): v for k, v in self.stats.items()},
                "elapsed_s": self.elapsed_s, "hand_reviews": [h.to_dict() for h in self.hand_reviews]}


def parse_action(s: str) -> tuple[str, int]:
    m = _ACT.match(s)
    name, amt = (m.group(1), int(m.group(2) or 0)) if m else (s, 0)
    return {"Fold": "fold", "Check": "check", "Call": "call", "Bet": "raise", "Raise": "raise",
            "AllIn": "raise"}.get(name, name.lower()), amt


def _pot_type(raises: int, limped: bool = False) -> str:
    return "limped" if raises == 0 else {1: "SRP", 2: "3BP"}.get(raises, "4BP")


# ---------------- preflop
def chart_freqs(pos: str, pf: dict[str, Any], combo: str, n_players: int) -> dict[str, float]:
    sc = pf["scenario"]
    ch = chart_for(n_players) if n_players > 2 else "6max_100bb"
    if sc == "open":
        agg = preflop_range(pos, "open", chart=ch).get(combo, 0.0)
        call = 0.0
    elif sc == "vs_open":
        agg = preflop_range(pos, "vs_open", opener=pf["opener_pos"], action="3bet", chart=ch).get(combo, 0.0)
        call = preflop_range(pos, "vs_open", opener=pf["opener_pos"], action="call", chart=ch).get(combo, 0.0)
    elif sc == "vs_3bet":
        agg = preflop_range(pos, "vs_3bet", threebettor=pf["last_raiser_pos"], action="4bet", chart=ch).get(combo, 0.0)
        call = preflop_range(pos, "vs_3bet", threebettor=pf["last_raiser_pos"], action="call", chart=ch).get(combo, 0.0)
    else:
        agg = preflop_range(pos, "vs_4bet", action="5bet", chart=ch).get(combo, 0.0)
        call = preflop_range(pos, "vs_4bet", action="call", chart=ch).get(combo, 0.0)
    tot = agg + call
    if tot > 1:
        agg, call = agg / tot, call / tot
    return {"raise": agg, "call": call, "fold": max(0.0, 1 - agg - call)}


def pushfold_freqs(pos: str, pf: dict[str, Any], combo: str, eff_bb: float, hu: bool) -> dict[str, float]:
    """Push/fold chart frequencies (stacks <= PF_MAX_BB): 'raise' = all-in, 'call' = call a shove."""
    from tinyfelt.ranges import pushfold
    if pf["scenario"] == "open":
        agg, call = pushfold.push_range(pos, eff_bb, hu).get(combo, 0.0), 0.0
    else:
        multi = pf["n_raises"] > 1 or pf["callers"] > 0
        call = pushfold.call_range(pos, pf["last_raiser_pos"], eff_bb, hu, multi).get(combo, 0.0)
        agg = pushfold.top_percent(max(4.0, 0.4 * pushfold.call_pct(pos, pf["last_raiser_pos"], eff_bb, hu))).get(combo, 0.0)
        call = max(call, 0.0)
    tot = agg + call
    if tot > 1:
        agg, call = agg / tot, call / tot
    return {"raise": agg, "call": call, "fold": max(0.0, 1 - agg - call)}


def _review_preflop(eng: HandEngine, seat: int, act: Action, base: dict[str, Any]) -> DecisionReview:
    pf = classify_preflop(eng.action_log["preflop"], seat, eng.positions)
    pos = eng.positions[seat]
    combo = norm_combo("".join(eng.hole(seat)))
    to_call = eng.legal().call_amount
    key = f"preflop|{pf['scenario']}|{pos}"
    d = DecisionReview(**base, spot_key=key, method="chart")
    if act.kind == "check" or (pf["scenario"] == "open" and to_call == 0):
        d.verdict, d.detail = "n/a", {"scenario": pf["scenario"], "note": "free check"}
        return d
    from tinyfelt.ranges import pushfold
    eff = build_context(eng, seat).eff_stack / eng.bb
    short = pushfold.is_push_fold(eff)
    fr = pushfold_freqs(pos, pf, combo, eff, eng.n == 2) if short else chart_freqs(pos, pf, combo, eng.n)
    chosen = {"raise": "raise", "call": "call", "fold": "fold"}[act.kind]
    f = fr[chosen]
    d.verdict = "ok" if f >= DEVIATION_FREQ else "deviation"
    d.detail = {"scenario": pf["scenario"], "position": pos, "combo": combo, "chart_freq": fr,
                "chosen": chosen, "freq_of_chosen": f, "severity": 1 - f, "limpers": pf["limpers"]}
    d.approximate = pf["limpers"] > 0 or short
    if short:
        d.detail["push_fold"] = True
    return d


# ---------------- postflop
def _equity_review(eng: HandEngine, seat: int, act: Action, d: DecisionReview, reason: str) -> DecisionReview:
    ctx = build_context(eng, seat)
    ranges = [ctx.opp_ranges[o] for o in ctx.opponents]
    eq = equity_vs_ranges(ctx.hole, ctx.board, ranges, samples=3000, time_cap_s=1.0)
    d.method, d.approximate = "equity", True
    d.ev_loss_bb, d.verdict, d.detail = equity_verdict(eq, ctx.pot, ctx.to_call, act.kind, eng.bb)
    d.detail.update({"reason": reason, "opponents": len(ctx.opponents)})
    return d


def equity_verdict(eq: float, pot: int, to_call: int, kind: str, bb: int) -> tuple[float, str, dict[str, Any]]:
    """Pure math: (ev_loss_bb, verdict, detail). Compares equity with pot odds; ignores future streets."""
    req = to_call / (pot + to_call) if to_call > 0 else 0.0
    margin = eq - req
    ev_call = eq * (pot + to_call) - to_call  # chips, relative to folding
    loss = 0.0
    if to_call > 0:
        if kind == "fold" and ev_call > 0:
            loss = ev_call
        elif kind == "call" and ev_call < 0:
            loss = -ev_call
    verdict = "-" if loss > 0 else "+"
    return loss / bb, verdict, {"equity": eq, "required_equity": req, "margin": margin}


def _map_action(names: list[str], act: Action, pot: int, to_call: int) -> tuple[int, float] | None:
    """Index of solver action nearest the hero action, and size distance as pot fraction."""
    parsed = [parse_action(n) for n in names]
    if act.kind in ("fold", "check", "call"):
        for i, (k, _) in enumerate(parsed):
            if k == act.kind:
                return i, 0.0
        return None
    cands = [(i, abs(a - act.amount)) for i, (k, a) in enumerate(parsed) if k == "raise"]
    if not cands:
        return None
    i, dist = min(cands, key=lambda t: t[1])
    return i, dist / max(1, pot)


def postflop_spot_key(eng: HandEngine, seat: int) -> tuple[str, bool, int]:
    """(spot_key, heads_up, to_call) for ``seat`` to act postflop: ``street|potType|IP/OOP|facing[|MW]``."""
    pf = classify_preflop(eng.action_log["preflop"], seat, eng.positions)
    live = eng.live_seats
    hu = len(live) == 2
    ip = all(_ip_rank(eng, seat) > _ip_rank(eng, o) for o in live if o != seat)
    to_call = eng.legal().call_amount
    st_acts = eng.action_log[eng.street]
    if to_call > 0:
        facing = "facing_bet"
    elif any(a.kind == "check" for a in st_acts):
        facing = "facing_check"
    else:
        facing = "first_to_act"
    key = "|".join([eng.street, _pot_type(pf["n_raises"]), "IP" if ip else "OOP", facing]) + ("" if hu else "|MW")
    return key, hu, to_call


def _review_postflop(eng: HandEngine, seat: int, act: Action, base: dict[str, Any],
                     client: SolverClient | None, solve: bool, reduced_flop: bool = False) -> DecisionReview:
    key, hu, to_call = postflop_spot_key(eng, seat)
    d = DecisionReview(**base, spot_key=key, method="solver")
    if not hu:
        return _equity_review(eng, seat, act, d, "multiway")
    if not solve or client is None:
        return _equity_review(eng, seat, act, d, "solve_skipped")
    rs = review_spot(eng, seat, reduced_flop)
    if rs is None:
        return _equity_review(eng, seat, act, d, "no_spot")
    sreq, req, meta = rs
    combo = norm_combo("".join(eng.hole(seat)))
    added = bool(meta.get("hero_added"))
    if sreq is not req:   # reduced flop tree: one solve of the whole flop, walked to hero's node
        from tinyfelt.solver import flop as F
        out = client.solve(sreq, timeout=REDUCED_FLOP_LIMIT_S + 5.0)
        node = None if out is None else F.walk(out, req["action_path"])
    else:
        out = node = client.solve(req)
    if out is None or node is None:
        return _equity_review(eng, seat, act, d, "solve_failed")
    hands = node.get("hands", {})
    row = hands.get(combo) or next((v for k, v in hands.items() if norm_combo(k) == combo), None)
    names = node["actions"]
    mapped = _map_action(names, act, eng.pot, to_call)
    if row is None or mapped is None:
        return _equity_review(eng, seat, act, d, "combo_or_action_missing")
    i, dist = mapped
    evs = [float(x) for x in row["ev"]]
    best = max(range(len(evs)), key=lambda j: evs[j])
    d.ev_loss_bb = max(0.0, evs[best] - evs[i]) / eng.bb
    d.verdict = "+" if d.ev_loss_bb < 0.05 else "-"
    d.detail = {"actions": names, "mix": [float(x) for x in row["strategy"]], "evs": evs,
                "chosen_action": names[i], "best_action": names[best],
                "chosen_ev_bb": evs[i] / eng.bb, "best_ev_bb": evs[best] / eng.bb,
                "off_tree": dist > OFF_TREE_FRAC, "size_gap_pot_frac": dist,
                "hero_combo_added_to_range": added, "cached": client.last_cached,
                "exploitability_pct": out.get("exploitability_pct"), "reduced_flop_tree": out is not node}
    d.approximate = added or dist > OFF_TREE_FRAC
    return d


REDUCED_FLOP_LIMIT_S = 8.0   # backstop for the reduced flop solve (it normally converges in 2-4 s)


def review_spot(eng: HandEngine, seat: int, reduced_flop: bool = False
                ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]] | None:
    """(solve request, spot request, meta) the review grades ``seat``'s decision at this node with; None if
    it is not a heads-up postflop spot. On the flop with ``reduced_flop`` the solve request is the bots' quick
    live flop solve (ranges capped, one default bet size plus the sizes actually used, EVs dumped for the first
    few actions; the same request for every decision on that flop). A full flop tree takes ~15-45 s; stopped
    early it is far from converged (exploitability ~300% of the pot), so its EVs could not grade."""
    sp = spot_with_meta(eng, seat)
    if sp is None:
        return None
    req, meta = sp
    if not (reduced_flop and eng.street == "flop"):
        return req, req, meta
    from tinyfelt.solver import flop as F
    combo = norm_combo("".join(eng.hole(seat)))
    lreq = F.flop_request(req, meta["hero_range"], meta["villain_range"], meta["hero"] == meta["oop"], combo,
                          time_limit_ms=int(REDUCED_FLOP_LIMIT_S * 1000), with_ev=True)
    return lreq, req, meta


def review_request(eng: HandEngine, seat: int, reduced_flop: bool = False) -> dict[str, Any] | None:
    """The solve request the review will send for ``seat``'s decision at this node (training mode prefetches
    it while the player thinks, so the review after the hand is a cache hit)."""
    rs = review_spot(eng, seat, reduced_flop)
    return None if rs is None else rs[0]


def _ip_rank(eng: HandEngine, seat: int) -> int:
    from tinyfelt.bots.base import postflop_order
    return postflop_order(eng.positions, seat)


# ---------------- hand / session
def review_hand(history: dict[str, Any], hero_seat: int, client: SolverClient | None = None,
                solve_flop: bool = True, timeout_s: float = 60, hand_index: int = 0,
                only_index: int | None = None, reduced_flop: bool = False) -> HandReview:
    """``reduced_flop``: grade flop decisions with the bots' quick reduced flop solve (a few seconds) instead of
    the full flop tree (~15-45 s), for interactive reviews."""
    c = history["config"]
    eng = HandEngine(c["stacks"], c["button"], history["seed"], c["sb"], c["bb"], c["names"], c.get("deck"))
    if client is not None:
        client.timeout_s = timeout_s
    decisions: list[DecisionReview] = []
    ai = -1
    for e in history["events"]:
        if e["type"] != "ActionTaken":
            continue
        ai += 1
        act = Action(e["kind"], e["amount"] if e["kind"] == "raise" else 0)
        if e["seat"] == hero_seat and not eng.is_over and (only_index is None or ai == only_index):
            lg = eng.legal()
            base = {"hand_no": history.get("hand_no"), "hand_index": hand_index, "seat": hero_seat,
                    "street": eng.street, "action_index": ai, "board": eng.board, "hole": eng.hole(hero_seat),
                    "pot": eng.pot, "to_call": lg.call_amount,
                    "hero_action": {"kind": e["kind"], "amount": e["amount"]}}
            if eng.street == "preflop":
                decisions.append(_review_preflop(eng, hero_seat, act, base))
            else:
                solve = solve_flop or eng.street != "flop"
                decisions.append(_review_postflop(eng, hero_seat, act, base, client, solve, reduced_flop))
        eng.act(act, e["info"])
    return HandReview(history.get("hand_no"), hero_seat, decisions)


def load_histories(path: str | Path) -> list[dict[str, Any]]:
    return [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]


REVIEWER_VERSION = "1"


def review_version(solve_flop: bool, reduced_flop: bool = False) -> str:
    """Store tag of a hand review: ``:nf`` flops not solved, ``:f`` full flop tree, ``:rf`` reduced flop solve."""
    return f"{REVIEWER_VERSION}:{('rf' if reduced_flop else 'f') if solve_flop else 'nf'}"


def _hand_review_from_dict(d: dict[str, Any]) -> HandReview:
    return HandReview(d["hand_no"], d["seat"], [DecisionReview(**x) for x in d["decisions"]])


def review_session(source: str | Path | Iterable[dict[str, Any]] | None = None, hero_seat: int | None = None,
                   client: SolverClient | None = None, solve_flop: bool = True, timeout_s: float = 60,
                   progress: Callable[[int, int, float], None] | None = None,
                   store: "Store | None" = None, session_id: int | None = None,
                   reduced_flop: bool = False) -> SessionReview:
    """Review hero decisions. With ``store`` (and optionally ``session_id``) hands come from the db when
    ``source`` is None, and per-hand reviews are cached/loaded there (keyed by reviewer version + solve_flop)."""
    if source is None:
        assert store is not None, "need a source or a store"
        hists = list(store.iter_hands(session_id))
    else:
        hists = load_histories(source) if isinstance(source, (str, Path)) else list(source)
    ver = review_version(solve_flop, reduced_flop)
    from tinyfelt.stats.player_stats import compute_stats
    t0 = time.perf_counter()
    client = client or SolverClient(timeout_s=timeout_s)
    reviews: list[HandReview] = []
    heroes: set[int] = set()
    for i, h in enumerate(hists):
        seats = [hero_seat] if hero_seat is not None else h.get("human_seats", [])
        for s in seats:
            heroes.add(s)
            hid = h.get("db_id")
            cached = store.get_review(hid, ver, s) if store is not None and hid else None
            if cached is not None:
                r = _hand_review_from_dict(cached)
                for d in r.decisions:
                    d.hand_index = i
            else:
                r = review_hand(h, s, client, solve_flop, timeout_s, hand_index=i, reduced_flop=reduced_flop)
                if store is not None and hid:
                    store.save_review(hid, r.to_dict(), r.ev_loss_bb, ver, s)
            reviews.append(r)
        if progress:
            progress(i + 1, len(hists), time.perf_counter() - t0)
    decs = [d for r in reviews for d in r.decisions]
    worst = sorted((d for d in decs if d.ev_loss_bb > 0), key=lambda d: -d.ev_loss_bb)[:10]
    pre = sorted((d for d in decs if d.method == "chart" and d.verdict == "deviation"),
                 key=lambda d: -d.detail["severity"])[:10]
    agg: dict[str, list[float]] = defaultdict(list)
    for d in decs:
        if d.method != "chart":
            agg[d.spot_key].append(d.ev_loss_bb)
    leaks = sorted(({"spot_key": k, "count": len(v), "total_ev_loss_bb": sum(v), "avg_ev_loss_bb": sum(v) / len(v)}
                    for k, v in agg.items()), key=lambda x: -x["total_ev_loss_bb"])
    pre_dev: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for d in decs:
        if d.method == "chart" and d.verdict != "n/a":
            pre_dev[d.spot_key][0] += 1
            pre_dev[d.spot_key][1] += d.verdict == "deviation"
    stats = {s: v for s, v in compute_stats(hists).items() if s in heroes}
    return SessionReview(
        hands=len(hists), decisions=len(decs), total_ev_loss_bb=sum(d.ev_loss_bb for d in decs),
        worst=worst, worst_preflop=pre, leaks=leaks, stats=stats, elapsed_s=time.perf_counter() - t0,
        hand_reviews=reviews)
