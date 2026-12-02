"""Think-time solving: start the solves a heads-up decision will need as soon as a street is dealt.

``Prefetcher.on_step(engine)`` is called after every action (and at hand start). When a new street (or a
new set of live seats) shows up it cancels the previous street's prefetches and starts, in background
threads of the SolverClient, the bot's flop/turn/river solve and (hints on) the hero's turn/river mix.
When the hand ends everything is cancelled. Never blocks: only request building happens on the caller."""
from __future__ import annotations

import logging
from typing import Any, Callable

from tinyfelt.engine.hand import HandEngine
from tinyfelt.solver.client import SolverClient

log = logging.getLogger(__name__)


class Prefetcher:
    def __init__(self, client: SolverClient, bots: Callable[[], dict[int, Any]], enabled: bool = True,
                 hero_seat: int | None = None, hints_on: Callable[[], bool] | None = None) -> None:
        """bots: seat -> bot with a ``postflop_hu`` SolverPolicy (called each time: bots can be swapped)."""
        self.client = client
        self._bots = bots
        self.enabled = enabled
        self.hero_seat = hero_seat
        self.hints_on = hints_on or (lambda: False)
        self._state: tuple | None = None
        self._tag: tuple | None = None
        self.started: list[tuple] = []   # (tag, seat, kind) log of prefetches started (tests, diagnostics)

    def cancel(self) -> None:
        if self._tag is not None:
            self.client.cancel_prefetch(self._tag)
        self._tag = self._state = None

    def on_step(self, eng: HandEngine | None) -> None:
        try:
            self._on_step(eng)
        except Exception:  # prefetching is an optimisation; never break the game
            log.exception("prefetch failed")

    def _on_step(self, eng: HandEngine | None) -> None:
        if eng is None or eng.is_over:
            self.cancel()
            return
        if not self.enabled or eng.street == "preflop":
            return
        live = tuple(eng.live_seats)
        state = (id(eng), eng.street, live)
        if state == self._state:
            return
        self.cancel()
        self._state = state
        if len(live) != 2:
            return
        tag = self._tag = state
        for seat, bot in self._bots().items():
            pol = getattr(bot, "postflop_hu", None)
            if seat in live and pol is not None and hasattr(pol, "prefetch") and pol.prefetch(eng, seat, tag):
                self.started.append((eng.street, seat, "bot"))
        hero = self.hero_seat
        if hero is not None and hero in live and eng.street in ("turn", "river") and self.hints_on():
            from tinyfelt.solver.spot import spot_with_meta
            sp = spot_with_meta(eng, hero)
            if sp is not None:
                self.client.prefetch(sp[0], tag=tag)
                self.started.append((eng.street, hero, "hint"))
