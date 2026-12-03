"""Per-hand, per-seat opponent range tracking (chart-based preflop, proxy-likelihood narrowing postflop)."""
from __future__ import annotations

from functools import lru_cache

from tinyfelt.engine.events import ActionTaken
from tinyfelt.engine.hand import HandEngine
from tinyfelt.ranges.charts import chart_for, preflop_range
from tinyfelt.ranges.narrow import equity_proxy_likelihood, narrow
from tinyfelt.ranges.range import Range, remove_cards

from .preflop import combo_scores, top_fraction

_BOARD_LEN = {"preflop": 0, "flop": 3, "turn": 4, "river": 5}
_ALL: Range = {c: 1.0 for c in combo_scores()}


@lru_cache(maxsize=None)
def _chart(pos: str, scenario: str, opener: str | None, threebettor: str | None, action: str | None,
           chart: str = "6max_100bb") -> Range:
    return preflop_range(pos, scenario, opener=opener, threebettor=threebettor, action=action, chart=chart)


def _mul(prior: Range, act: Range, fallback: Range) -> Range:
    out = {c: w * act[c] for c, w in prior.items() if c in act}
    out = {c: w for c, w in out.items() if w >= 0.02}
    if out:
        return out
    out = {c: w for c, w in fallback.items() if c in prior}
    return out or dict(prior)


class RangeTracker:
    def __init__(self, positions: list[str], chart: str | None = None) -> None:
        self.positions = positions
        self._chart_name = chart or chart_for(len(positions))  # HU uses the heads-up chart the bots actually play
        self.ranges: dict[int, Range] = {s: _ALL for s in range(len(positions))}
        self._done = {"preflop": 0, "flop": 0, "turn": 0, "river": 0}
        self._raises = 0
        self._opener: int | None = None
        self._last_raiser: int | None = None
        self._pot_start: dict[str, int] = {}
        self._street_start: dict[str, dict[int, Range]] = {}

    def range_at_street_start(self, seat: int, street: str) -> Range:
        """Range before any action on `street` (what the solver needs when it replays the street's path)."""
        snap = self._street_start.get(street)
        return snap[seat] if snap is not None else self.ranges[seat]

    def range_for(self, seat: int) -> Range:
        return self.ranges[seat]

    def sync(self, eng: HandEngine) -> None:
        for street in ("preflop", "flop", "turn", "river"):
            log = eng.action_log[street]
            if street != "preflop" and street not in self._street_start and len(eng.board) >= _BOARD_LEN[street]:
                self._street_start[street] = dict(self.ranges)
            bets: dict[int, int] = {}
            for a in log[: self._done[street]]:
                bets[a.seat] = a.amount if a.kind != "fold" else bets.get(a.seat, 0)
            for a in log[self._done[street]:]:
                if street == "preflop":
                    self._preflop(a)
                else:
                    prev = bets.get(a.seat, 0)
                    self._postflop(a, eng.board[: _BOARD_LEN[street]], prev)
                if a.kind in ("raise", "call"):
                    bets[a.seat] = a.amount
            self._done[street] = len(log)

    # ---- preflop
    def _preflop(self, a: ActionTaken) -> None:
        pos = self.positions[a.seat]
        prior = self.ranges[a.seat]
        n = self._raises
        opp = self.positions[self._opener] if self._opener is not None else None
        lr = self.positions[self._last_raiser] if self._last_raiser is not None else None
        if a.kind == "fold" or a.kind == "check":
            return
        if a.kind == "raise":
            if n == 0:
                act = _chart("BTN" if pos == "BB" or len(self.positions) == 2 else pos, "open", None, None, None, self._chart_name)
            elif n == 1:
                act = _chart(pos, "vs_open", opp, None, "3bet", self._chart_name)
            elif n == 2 and a.seat == self._opener:
                act = _chart(pos, "vs_3bet", None, lr, "4bet", self._chart_name)
            else:
                act = _chart(pos, "vs_4bet", None, None, "5bet", self._chart_name)
            fb = top_fraction(0.08 if n else 0.2)
            self.ranges[a.seat] = _mul(prior, act, fb)
            self._raises += 1
            self._last_raiser = a.seat
            if n == 0:
                self._opener = a.seat
        elif a.kind == "call":
            if n == 0:  # limp / complete: wide
                act = top_fraction(0.5)
            elif n == 1:
                act = _chart(pos, "vs_open", opp, None, "call", self._chart_name)
            elif n == 2 and a.seat == self._opener:
                act = _chart(pos, "vs_3bet", None, lr, "call", self._chart_name)
            else:
                act = _chart(pos, "vs_4bet", None, None, "call", self._chart_name)
            self.ranges[a.seat] = _mul(prior, act, top_fraction(0.1 if n > 1 else 0.3))

    # ---- postflop
    def _postflop(self, a: ActionTaken, board: list[str], prev_bet: int) -> None:
        r = remove_cards(self.ranges[a.seat], board)
        if a.kind == "fold" or not r:
            self.ranges[a.seat] = r or self.ranges[a.seat]
            return
        delta = a.amount - prev_bet if a.kind in ("raise", "call") else 0
        pot_before = max(1, a.pot_after - delta)
        if a.kind == "raise":
            frac = max(0.1, (delta - a.to_call_before) / max(1, pot_before))
        elif a.kind == "call":
            frac = a.to_call_before / max(1, pot_before - a.to_call_before)
        else:
            frac = 0.0
        like = equity_proxy_likelihood(a.kind, board, r, frac)
        self.ranges[a.seat] = narrow(r, like)


def get_tracker(eng: HandEngine) -> RangeTracker:
    tr = eng.range_tracker
    if tr is None:
        tr = RangeTracker(eng.positions)
        eng.range_tracker = tr  # cached on the engine instance
    return tr
