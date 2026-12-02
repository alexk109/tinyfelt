"""Plain-text rendering of analysis results (CLI / pasting into chats) and building spots from stored hands."""
from __future__ import annotations

from typing import Any

from tinyfelt.coach.rangeview import ranges_at, truncate
from tinyfelt.engine.hand import replay
from tinyfelt.ranges.range import serialize

from .engine import MIN_W, Analysis, RunoutRow, WhatIf
from .spot import BB, Act, Player, Spot, SpotError, fmt_bb


def spot_from_history(hist: dict[str, Any], upto: int | None, hero: int | None = None) -> Spot:
    """The analysis spot after the events up to (and including) index `upto` of a stored hand: hero's cards known,
    opponents (and hero's own range, for the solver) as the tracker's estimated ranges."""
    h = truncate(hist, upto)
    eng = replay(h)
    if hero is None:
        hero = (hist.get("human_seats") or [0])[0]
    live = eng.live_seats
    if len(live) < 2 or hero not in live:
        raise SpotError("nothing to analyze at this point (hand over or hero folded)")
    street = eng.street
    bets = [eng.bet(s) for s in range(eng.n)]
    rng = ranges_at(h, None, live, live_only=True)
    players = []
    for s in live:
        r = {c: w for c, w in rng.get(s, {}).items() if w >= MIN_W}
        players.append(Player(eng.positions[s], eng.stacks[s] + bets[s],
                              "".join(eng.hole(s)) if s == hero else "", serialize(r) if r else ""))
    spot = Spot(players, "".join(eng.board), eng.pot - sum(bets), [], eng.positions[hero])
    if street != "preflop":
        spot.history = [Act(eng.positions[a.seat], a.kind, a.amount if a.kind == "raise" else 0)
                        for a in eng.action_log[street] if a.seat in live or a.kind in ("check", "fold")]
        spot.history = [a for a in spot.history if a.position in {p.position for p in players}]
    else:
        spot.pot = eng.pot
        for p, s in zip(players, live):
            p.stack = eng.stacks[s] + 0
    return spot


def _pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def format_analysis(a: Analysis) -> str:
    L: list[str] = []
    st = a.to_act or "none (betting closed)"
    L.append(f"{a.street.upper()}  hero {a.hero}  to act {st}  pot {fmt_bb(a.pot_now)}bb"
             + (f"  to call {fmt_bb(a.to_call)}bb (needs {_pct(a.required_equity)})" if a.to_call else ""))
    eq = a.equity
    L.append(f"Equity ({eq.method}, {eq.samples} {'boards' if eq.exact else 'samples'}):")
    for p, e in eq.players.items():
        ci = f" +-{e.ci * 100:.1f}" if e.ci else ""
        L.append(f"  {p:<4}{_pct(e.equity)}{ci}" + ("  <- hero" if p == a.hero else ""))
    for p, pr in a.profiles.items():
        if pr.classes:
            top = ", ".join(f"{k} {v['share'] * 100:.0f}% ({v['equity'] * 100:.0f}%)" for k, v in list(pr.classes.items())[:6])
            L.append(f"{p} hands (share, equity): {top}")
            if pr.draws:
                L.append("   draws: " + ", ".join(f"{k} {v['share'] * 100:.0f}% ({v['equity'] * 100:.0f}%)"
                                                   for k, v in pr.draws.items()))
    s = a.strategy
    if s:
        best = max(s.ev) if s.ev else 0
        L.append(f"Solver strategy for {s.actor} ({s.street}, expl {s.exploitability_pct:.1f}%"
                 f"{', cached' if s.cached else ''}):")
        for n, f, e in zip(s.actions, s.freq, s.ev):
            L.append(f"  {n:<12}{_pct(f):>7}   EV {e - best:+.0f} chips vs best")
        if s.hand:
            h = s.hand
            L.append(f"  {h.hand}: " + ", ".join(f"{n} {m * 100:.0f}%" for n, m in zip(h.actions, h.mix) if m >= 0.005)
                     + f"  best {h.best}; EV loss " + ", ".join(f"{n} {l / BB:.2f}bb" for n, l in zip(h.actions, h.loss)))
    if a.suggestion:
        L.append(f"Suggestion (approximate): {a.suggestion}")
    for n in a.notes:
        L.append(f"note: {n}")
    return "\n".join(L)


def format_what_if(w: WhatIf) -> str:
    L = ["WHAT IF " + " ".join(f"{k}={v}" for k, v in w.change.items()),
         "equity change: " + ", ".join(f"{p} {d * 100:+.1f}" for p, d in w.equity_delta.items())]
    if w.freq_delta:
        L.append("action frequency change: " + ", ".join(f"{n} {d * 100:+.1f}" for n, d in w.freq_delta.items()))
        L.append("action EV vs best (change, chips): " + ", ".join(f"{n} {d:+.0f}" for n, d in w.ev_delta.items()))
    if w.hand_ev_delta:
        L.append("your hand, EV vs best (change, chips): " + ", ".join(f"{n} {d:+.0f}" for n, d in w.hand_ev_delta.items()))
    if w.only_base or w.only_alt:
        L.append(f"actions only before: {w.only_base}; only after: {w.only_alt}")
    L.append("--- after ---")
    L.append(format_analysis(w.alt))
    return "\n".join(L)


def format_runouts(rows: list[RunoutRow], hero: str, limit: int = 12) -> str:
    L = [f"Next card ({hero} equity change, best first):"]
    for r in rows[:limit]:
        L.append(f"  {r.card}  {r.equity.get(hero, 0) * 100:5.1f}%  {r.delta * 100:+5.1f}"
                 + ("  " + " ".join(f"{n} {f * 100:.0f}%" for n, f in r.freq.items()) if r.freq else ""))
    if len(rows) > limit:
        L.append("  ...")
        for r in rows[-3:]:
            L.append(f"  {r.card}  {r.equity.get(hero, 0) * 100:5.1f}%  {r.delta * 100:+5.1f}")
    return "\n".join(L)


def drill_key(spot: Spot) -> str | None:
    """The drill ``spot_key`` (street|potType|IP/OOP|facing[|MW]) closest to this spot, or None."""
    street = spot.street
    n = len(spot.players)
    if street == "preflop" or n not in (2, 3) or spot.bet_state().folded:
        return None
    pot_bb = spot.pot / BB
    pot = "SRP" if pot_bb < 14 else "3BP" if pot_bb < 38 else "4BP"
    if n == 3 and pot != "SRP":
        return None
    hero = spot.hero_pos
    order = [p.position for p in spot.ordered()]
    ip = hero == order[-1]
    st = spot.bet_state()
    if st.to_act not in (None, hero):
        return None
    facing = "facing_bet" if st.to_call(hero) > 0 else "first_to_act" if not spot.history else "facing_check"
    return f"{street}|{pot}|{'IP' if ip else 'OOP'}|{facing}" + ("|MW" if n == 3 else "")
