"""Per-seat stats from hand histories (dict form from HandEngine.history())."""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Iterable

_KEYS = ["hands", "vpip", "pfr", "tb_opp", "tb", "bets", "calls", "cbet_opp", "cbet", "fcb_opp", "fcb",
         "saw_flop", "wtsd", "wsd", "net", "rake"]


class StatsAccumulator:
    def __init__(self) -> None:
        self.c: dict[int, dict[str, float]] = defaultdict(lambda: {k: 0.0 for k in _KEYS})

    def add(self, hist: dict[str, Any]) -> None:
        evs = hist["events"]
        cfg = hist["config"]
        n = len(cfg["stacks"])
        bb = cfg["bb"]
        c = self.c
        for s in range(n):
            c[s]["hands"] += 1
        folded: set[int] = set()
        vpip: set[int] = set()
        pfr: set[int] = set()
        tb_seen: set[int] = set()
        n_raises = 0
        aggressor: int | None = None
        flop_seen: set[int] = set()
        street = "preflop"
        bet_made = False       # a bet/raise already happened on this street
        cbet_bettor: int | None = None
        cbet_open = False
        showdown: set[int] = set()
        final = None
        for e in evs:
            t = e["type"]
            if t == "StreetDealt":
                street = e["street"]
                bet_made = False
                cbet_open = False
                if street == "flop":
                    flop_seen = {s for s in range(n) if s not in folded}
                    for s in flop_seen:
                        c[s]["saw_flop"] += 1
            elif t == "Showdown":
                showdown.add(e["seat"])
            elif t == "RakeTaken":
                tot_c = sum(e["contributions"]) or 1
                for s in range(n):  # rake attributed by share of chips put in
                    c[s]["rake"] += e["amount"] * e["contributions"][s] / tot_c / bb
            elif t == "HandEnded":
                final = e["final_stacks"]
            elif t == "ActionTaken":
                s, k = e["seat"], e["kind"]
                if street == "preflop":
                    if n_raises == 1 and s not in tb_seen:
                        tb_seen.add(s)
                        c[s]["tb_opp"] += 1
                        if k == "raise":
                            c[s]["tb"] += 1
                    if k in ("call", "raise"):
                        vpip.add(s)
                    if k == "raise":
                        pfr.add(s)
                        n_raises += 1
                        aggressor = s
                else:
                    if k == "raise":
                        c[s]["bets"] += 1
                    elif k == "call":
                        c[s]["calls"] += 1
                    if street == "flop":
                        if not bet_made and s == aggressor:
                            c[s]["cbet_opp"] += 1
                            if k == "raise":
                                c[s]["cbet"] += 1
                                cbet_bettor, cbet_open = s, True
                        elif cbet_open and cbet_bettor != s and bet_made:
                            c[s]["fcb_opp"] += 1
                            if k == "fold":
                                c[s]["fcb"] += 1
                    if k == "raise":
                        bet_made = True
                        if street == "flop" and cbet_bettor is None:
                            pass
                        if street == "flop" and s != cbet_bettor:
                            cbet_open = False
                if k == "fold":
                    folded.add(s)
        for s in vpip:
            c[s]["vpip"] += 1
        for s in pfr:
            c[s]["pfr"] += 1
        for s in showdown & flop_seen:
            c[s]["wtsd"] += 1
        if final:
            for s in range(n):
                c[s]["net"] += (final[s] - cfg["stacks"][s]) / bb
            for s in showdown & flop_seen:
                if final[s] > cfg["stacks"][s]:
                    c[s]["wsd"] += 1

    def result(self) -> dict[int, dict[str, float | None]]:
        return {s: stats_from_counts(d) for s, d in sorted(self.c.items())}


def stats_from_counts(d: dict[str, float]) -> dict[str, float | None]:
    """Ratios from raw counters (summable across hands/sessions; missing keys = 0)."""
    def r(a: float, b: float) -> float | None:
        return a / b if b else None
    g = lambda k: d.get(k, 0.0)  # noqa: E731
    return {
        "hands": int(g("hands")), "vpip": r(g("vpip"), g("hands")), "pfr": r(g("pfr"), g("hands")),
        "3bet": r(g("tb"), g("tb_opp")), "af": r(g("bets"), g("calls")),
        "cbet": r(g("cbet"), g("cbet_opp")), "fold_to_cbet": r(g("fcb"), g("fcb_opp")),
        "wtsd": r(g("wtsd"), g("saw_flop")), "wsd": r(g("wsd"), g("wtsd")),
        "bb_per_100": r(g("net") * 100, g("hands")),
        "rake_paid_bb": g("rake"), "rake_bb_per_100": r(g("rake") * 100, g("hands")),
    }


def compute_stats(histories: Iterable[dict[str, Any]]) -> dict[int, dict[str, float | None]]:
    acc = StatsAccumulator()
    for h in histories:
        acc.add(h)
    return acc.result()
