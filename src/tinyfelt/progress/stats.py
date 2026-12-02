"""Hero progress aggregated across sessions from the store (hands played, bb/100, EV loss, VPIP/PFR/...)."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from tinyfelt.stats.player_stats import StatsAccumulator
from tinyfelt.store import Store

DAY = 86400.0
SPARKS = "▁▂▃▄▅▆▇█"


def sparkline(vals: list[float | None]) -> str:
    """Unicode sparkline; None -> space."""
    xs = [v for v in vals if v is not None]
    if not xs:
        return ""
    lo, hi = min(xs), max(xs)
    span = hi - lo
    return "".join(" " if v is None else SPARKS[0 if span == 0 else min(7, int((v - lo) / span * 7.999))]
                   for v in vals)


@dataclass
class Point:
    label: str
    hands: int
    net_bb: float
    reviewed: int = 0
    ev_loss_bb: float = 0.0

    @property
    def bb100(self) -> float | None:
        return self.net_bb * 100 / self.hands if self.hands else None

    @property
    def ev100(self) -> float | None:
        return self.ev_loss_bb * 100 / self.reviewed if self.reviewed else None


@dataclass
class Progress:
    hands: int = 0
    net_bb: float = 0.0
    reviewed: int = 0
    ev_loss_bb: float = 0.0
    stats: dict[str, float | None] = field(default_factory=dict)
    series: list[Point] = field(default_factory=list)
    drills: dict[str, Any] = field(default_factory=dict)

    @property
    def bb100(self) -> float | None:
        return self.net_bb * 100 / self.hands if self.hands else None

    @property
    def ev100(self) -> float | None:
        return self.ev_loss_bb * 100 / self.reviewed if self.reviewed else None


def mode_ok(n_players: int | None, mode: str | None) -> bool:
    if mode in (None, "all"):
        return True
    n = n_players or 0
    return n == 2 if mode == "hu" else n > 2


def _raw_counts(h: dict[str, Any], hero: int) -> dict[str, float]:
    acc = StatsAccumulator()
    acc.add(h)
    return dict(acc.c[hero])


def _ratios(c: dict[str, float]) -> dict[str, float | None]:
    acc = StatsAccumulator()
    acc.c[0] = dict(c)
    return acc.result()[0]  # type: ignore[return-value]


def compute_progress(store: Store, days: float | None = None, mode: str | None = None,
                     by: str = "session", bucket: int = 50, now: float | None = None) -> Progress:
    """Aggregate hero results. ``days``: only the last N days; ``mode``: 'hu' | '6max' | None;
    ``by``: 'session' or 'bucket' (every ``bucket`` hands). All-in-adjusted EV is not computed (needs equity per
    all-in; not cheap) - EV loss comes from cached reviews."""
    since = None if days is None else (now or time.time()) - days * DAY
    rows = [r for r in store.hand_rows() if r["hero_seat"] is not None and r["hero_net_chips"] is not None
            and (since is None or r["started_at"] >= since) and mode_ok(r["n_players"], mode)]
    rows.sort(key=lambda r: (r["started_at"], r["id"]))
    ids = {r["id"] for r in rows}
    ev = {r["hand_id"]: r["ev_loss_bb"] or 0.0 for r in store.review_rows() if r["hand_id"] in ids}
    p = Progress()
    tot: dict[str, float] = {}
    hero_of = {r["id"]: r["hero_seat"] for r in rows}
    for h in store.iter_hands(since=since):
        hid = h["db_id"]
        if hid in ids:
            for k, v in _raw_counts(h, hero_of[hid]).items():
                tot[k] = tot.get(k, 0.0) + v
    if tot:
        p.stats = _ratios(tot)
    groups: list[list[dict[str, Any]]] = []
    labels: list[str] = []
    if by == "session":
        cur = None
        for r in rows:
            if r["session_id"] != cur:
                cur = r["session_id"]
                groups.append([])
                labels.append(time.strftime("%m-%d", time.localtime(r["started_at"])) + f" #{cur}")
            groups[-1].append(r)
    else:
        for i in range(0, len(rows), bucket):
            groups.append(rows[i:i + bucket])
            labels.append(f"{i + 1}-{i + len(groups[-1])}")
    for lab, g in zip(labels, groups):
        net = sum(r["hero_net_chips"] / (r["bb"] or 100) for r in g)
        rv = [r for r in g if r["id"] in ev]
        p.series.append(Point(lab, len(g), net, len(rv), sum(ev[r["id"]] for r in rv)))
    p.hands = len(rows)
    p.net_bb = sum(pt.net_bb for pt in p.series)
    p.reviewed = sum(pt.reviewed for pt in p.series)
    p.ev_loss_bb = sum(pt.ev_loss_bb for pt in p.series)
    p.drills = drill_summary(store, since)
    return p


def drill_summary(store: Store, since: float | None = None) -> dict[str, Any]:
    rows = [d for d in store.drills() if since is None or d["created_at"] >= since]
    sets: dict[int, list[dict[str, Any]]] = {}
    for d in rows:
        sets.setdefault(d["set_id"], []).append(d)
    series = [{"set_id": k, "n": len(v), "avg_ev_loss_bb": sum(x["ev_loss_bb"] or 0 for x in v) / len(v),
               "pct_best": sum(x["best"] for x in v) / len(v)} for k, v in sorted(sets.items())]
    n = len(rows)
    return {"spots": n, "sets": len(sets),
            "avg_ev_loss_bb": sum(d["ev_loss_bb"] or 0 for d in rows) / n if n else None,
            "pct_best": sum(d["best"] for d in rows) / n if n else None, "series": series}


def _f(v: float | None, spec: str = ".1f") -> str:
    return "-" if v is None else format(v, spec)


def format_progress(p: Progress) -> list[str]:
    """Plain text lines (used by ``tinyfelt progress``)."""
    s = p.stats
    pct = lambda k: _f(None if s.get(k) is None else s[k] * 100, ".0f")  # noqa: E731
    out = [f"hands {p.hands}   bb/100 {_f(p.bb100)}   EV loss/100 {_f(p.ev100)} "
           f"({p.reviewed} hands reviewed)",
           f"VPIP {pct('vpip')}  PFR {pct('pfr')}  3bet {pct('3bet')}  AF {_f(s.get('af'))}  "
           f"WTSD {pct('wtsd')}"]
    if s.get("rake_paid_bb"):
        out.append(f"rake paid {_f(s['rake_paid_bb'])}bb ({_f(s.get('rake_bb_per_100'))}bb/100); bb/100 above is after rake")
    if p.series:
        out.append("bb/100   " + sparkline([pt.bb100 for pt in p.series]))
        out.append("EV loss  " + sparkline([pt.ev100 for pt in p.series]))
        for pt in p.series[-12:]:
            out.append(f"  {pt.label:<14} {pt.hands:>5} hands  bb/100 {_f(pt.bb100):>7}  "
                       f"EV loss/100 {_f(pt.ev100):>6}")
    d = p.drills
    if d.get("spots"):
        out.append(f"drills: {d['spots']} spots in {d['sets']} sets  avg loss {_f(d['avg_ev_loss_bb'], '.2f')}bb  "
                   f"best {_f(d['pct_best'] * 100, '.0f')}%  "
                   + sparkline([x["avg_ev_loss_bb"] for x in d["series"]]))
    return out


def load_review_decisions(store: Store, since: float | None = None, mode: str | None = None
                          ) -> list[dict[str, Any]]:
    """Flat list of hero decisions from cached reviews: DecisionReview fields plus hand_id and ts."""
    out: list[dict[str, Any]] = []
    for r in store.review_rows(since):
        if not mode_ok(r["n_players"], mode):
            continue
        for d in json.loads(r["review_json"])["decisions"]:
            out.append({**d, "hand_id": r["hand_id"], "ts": r["started_at"]})
    return out
