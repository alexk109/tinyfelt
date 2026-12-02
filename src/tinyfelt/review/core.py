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
from tinyfelt.ranges.charts import preflop_range
from tinyfelt.ranges.equity import equity_vs_ranges
from tinyfelt.ranges.range import norm_combo, parse, serialize
from tinyfelt.solver.client import SolverClient
from tinyfelt.solver.spot import spot_with_meta
from tinyfelt.store import Store

OFF_TREE_FRAC = 0.25
DEVIATION_FREQ = 0.15
HERO_EXTRA_W = 0.05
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
    if sc == "open":
        agg = preflop_range(pos, "open").get(combo, 0.0)
        call = 0.0
    elif sc == "vs_open":
        agg = preflop_range(pos, "vs_open", opener=pf["opener_pos"], action="3bet").get(combo, 0.0)
        call = preflop_range(pos, "vs_open", opener=pf["opener_pos"], action="call").get(combo, 0.0)
    elif sc == "vs_3bet":
        agg = preflop_range(pos, "vs_3bet", threebettor=pf["last_raiser_pos"], action="4bet").get(combo, 0.0)
        call = preflop_range(pos, "vs_3bet", threebettor=pf["last_raiser_pos"], action="call").get(combo, 0.0)
    else:
        agg = preflop_range(pos, "vs_4bet", action="5bet").get(combo, 0.0)
        call = preflop_range(pos, "vs_4bet", action="call").get(combo, 0.0)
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
                     client: SolverClient | None, solve: bool) -> DecisionReview:
    key, hu, to_call = postflop_spot_key(eng, seat)
    d = DecisionReview(**base, spot_key=key, method="solver")
    if not hu:
        return _equity_review(eng, seat, act, d, "multiway")
    if not solve or client is None:
        return _equity_review(eng, seat, act, d, "solve_skipped")
    sp = spot_with_meta(eng, seat)
    if sp is None:
        return _equity_review(eng, seat, act, d, "no_spot")
    req, meta = sp
    combo = norm_combo("".join(eng.hole(seat)))
    hero_key = "oop_range" if meta["oop"] == seat else "ip_range"
    added = False
    rng = parse(req[hero_key])
    if combo not in rng and not set(eng.hole(seat)) & set(eng.board):
        rng[combo] = HERO_EXTRA_W
        req[hero_key] = serialize(rng)
        added = True
    out = client.solve(req)
    if out is None:
        return _equity_review(eng, seat, act, d, "solve_failed")
    hands = out.get("hands", {})
    row = hands.get(combo) or next((v for k, v in hands.items() if norm_combo(k) == combo), None)
    names = out["actions"]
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
                "exploitability_pct": out.get("exploitability_pct")}
    d.approximate = added or dist > OFF_TREE_FRAC
    return d


def _ip_rank(eng: HandEngine, seat: int) -> int:
    from tinyfelt.bots.base import postflop_order
    return postflop_order(eng.positions, seat)


# ---------------- hand / session
def review_hand(history: dict[str, Any], hero_seat: int, client: SolverClient | None = None,
                solve_flop: bool = True, timeout_s: float = 60, hand_index: int = 0,
                only_index: int | None = None) -> HandReview:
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
                decisions.append(_review_postflop(eng, hero_seat, act, base, client, solve))
        eng.act(act, e["info"])
    return HandReview(history.get("hand_no"), hero_seat, decisions)


def load_histories(path: str | Path) -> list[dict[str, Any]]:
    return [json.loads(l) for l in Path(path).read_text().splitlines() if l.strip()]


REVIEWER_VERSION = "1"


def _hand_review_from_dict(d: dict[str, Any]) -> HandReview:
    return HandReview(d["hand_no"], d["seat"], [DecisionReview(**x) for x in d["decisions"]])


def review_session(source: str | Path | Iterable[dict[str, Any]] | None = None, hero_seat: int | None = None,
                   client: SolverClient | None = None, solve_flop: bool = True, timeout_s: float = 60,
                   progress: Callable[[int, int, float], None] | None = None,
                   store: "Store | None" = None, session_id: int | None = None) -> SessionReview:
    """Review hero decisions. With ``store`` (and optionally ``session_id``) hands come from the db when
    ``source`` is None, and per-hand reviews are cached/loaded there (keyed by reviewer version + solve_flop)."""
    if source is None:
        assert store is not None, "need a source or a store"
        hists = list(store.iter_hands(session_id))
    else:
        hists = load_histories(source) if isinstance(source, (str, Path)) else list(source)
    ver = f"{REVIEWER_VERSION}:{'f' if solve_flop else 'nf'}"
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
                r = review_hand(h, s, client, solve_flop, timeout_s, hand_index=i)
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
