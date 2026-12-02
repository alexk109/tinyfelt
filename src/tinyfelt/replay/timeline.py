"""Timeline model for the replay scrubber: streets, one tick per action, hero decisions and review severity.

Everything is derived from the history's event list (``idx`` is an index into ``events``), so replays of LAN hands
(own-seat view only) work the same as local ones."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

MINOR, MAJOR, BLUNDER = 0.3, 1.0, 3.0      # bb of EV lost
SEVERITIES = ["minor", "major", "blunder"]


def severity(ev_loss_bb: float, method: str = "solver", verdict: str = "") -> str | None:
    """Mistake size of one reviewed decision (None = fine). Chart deviations are always 'minor'."""
    if method == "chart":
        return "minor" if verdict == "deviation" else None
    if ev_loss_bb >= BLUNDER:
        return "blunder"
    if ev_loss_bb >= MAJOR:
        return "major"
    if ev_loss_bb >= MINOR:
        return "minor"
    return None


def _get(d: Any, k: str, default: Any = None) -> Any:
    return d.get(k, default) if isinstance(d, dict) else getattr(d, k, default)


def decision_severities(review: Any) -> dict[int, str]:
    """action_index -> severity for the mistakes in a HandReview (object or dict)."""
    out: dict[int, str] = {}
    if review is None:
        return out
    for d in _get(review, "decisions", []) or []:
        s = severity(float(_get(d, "ev_loss_bb", 0.0) or 0.0), _get(d, "method", ""), _get(d, "verdict", ""))
        if s:
            out[int(_get(d, "action_index"))] = s
    return out


@dataclass
class Tick:
    idx: int                 # event index
    kind: str                # action | street | reveal | award
    street: str
    seat: int | None = None
    hero: bool = False
    severity: str | None = None
    action_index: int | None = None


@dataclass
class Timeline:
    first: int                                   # event index of the last HoleCardsDealt (step 0)
    last: int                                    # last event index
    ticks: list[Tick] = field(default_factory=list)
    street_starts: dict[str, int] = field(default_factory=dict)   # street -> event idx where it begins

    @property
    def streets(self) -> list[str]:
        return list(self.street_starts)

    def street_at(self, idx: int) -> str:
        cur = self.streets[0] if self.street_starts else "preflop"
        for s, i in self.street_starts.items():
            if i <= idx:
                cur = s
        return cur

    def tick_at(self, idx: int) -> Tick | None:
        """The tick at exactly `idx` (None between ticks)."""
        return next((t for t in self.ticks if t.idx == idx), None)

    def prev_street(self, idx: int) -> int:
        """Start of this street if we're past it, else the start of the street before."""
        before = [i for i in self.street_starts.values() if i < idx]
        return max(before) if before else self.first

    def next_street(self, idx: int) -> int:
        after = [i for i in self.street_starts.values() if i > idx]
        return min(after) if after else self.last

    def street_number(self, n: int) -> int | None:
        """Event index where the n-th street (1 = preflop) begins; None if the hand never got there."""
        vals = list(self.street_starts.values())
        return vals[n - 1] if 1 <= n <= len(vals) else None

    def step(self, idx: int, d: int) -> int:
        return max(self.first, min(self.last, idx + d))


def build_timeline(hist: dict[str, Any], hero: int | None = None, review: Any = None) -> Timeline:
    events = hist["events"]
    if hero is None:
        hero = (hist.get("human_seats") or [None])[0]
    first = max((i for i, e in enumerate(events) if e["type"] == "HoleCardsDealt"), default=0)
    tl = Timeline(first=first, last=len(events) - 1)
    tl.street_starts["preflop"] = first
    sev = decision_severities(review)
    street, ai = "preflop", -1
    for i, e in enumerate(events):
        t = e["type"]
        if t == "StreetDealt":
            street = e["street"]
            tl.street_starts[street] = i
            if i > first:
                tl.ticks.append(Tick(i, "street", street))
        elif t == "ActionTaken":
            ai += 1
            if i > first:
                is_hero = e["seat"] == hero
                tl.ticks.append(Tick(i, "action", street, e["seat"], is_hero,
                                     sev.get(ai) if is_hero else None, ai))
        elif t == "Showdown" and i > first:
            tl.ticks.append(Tick(i, "reveal", street, e["seat"], e["seat"] == hero))
        elif t == "PotAwarded" and i > first:
            tl.ticks.append(Tick(i, "award", street, e["seat"], e["seat"] == hero))
    return tl


def showdown_steps(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The showdown as steps: each shown hand in the order it was turned, then the pot awards.
    Entries: {idx, kind: 'reveal'|'award', seat, cards|amount}. Empty when nobody showed (everyone folded)."""
    reveals = [{"idx": i, "kind": "reveal", "seat": e["seat"], "cards": list(e["cards"]), "desc": e.get("hand_desc", "")}
               for i, e in enumerate(events) if e["type"] == "Showdown"]
    awards = [{"idx": i, "kind": "award", "seat": e["seat"], "amount": e["amount"]}
              for i, e in enumerate(events) if e["type"] == "PotAwarded"]
    return reveals + awards if reveals else []
