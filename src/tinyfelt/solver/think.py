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
REVIEW_TAG = "training-review"   # training-mode review prefetches: kept across streets and hands


class Prefetcher:
    def __init__(self, client: SolverClient, bots: Callable[[], dict[int, Any]], enabled: bool = True,
                 hero_seat: int | None = None, hints_on: Callable[[], bool] | None = None,
                 training_on: Callable[[], bool] | None = None,
                 review_client: Callable[[], SolverClient | None] | None = None) -> None:
        """bots: seat -> bot with a ``postflop_hu`` SolverPolicy (called each time: bots can be swapped).
        training_on / review_client: training mode solves the hero's review of each heads-up postflop decision
        on the review client while the hero thinks (never cancelled: the review after the hand needs it)."""
        self.client = client
        self._bots = bots
        self.enabled = enabled
        self.hero_seat = hero_seat
        self.hints_on = hints_on or (lambda: False)
        self._state: tuple | None = None
        self._tag: tuple | None = None
        self.training_on = training_on or (lambda: False)
        self._review_client = review_client or (lambda: None)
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
        self._training(eng, live)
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
            if sp is not None:   # on the client the hints solve with (the review client when there is one)
                (self._review_client() or self.client).prefetch(sp[0], tag=tag)
                self.started.append((eng.street, hero, "hint"))

    def _training(self, eng: HandEngine, live: tuple[int, ...]) -> None:
        """Training mode or hints, hero to act heads-up: start the solve the hand review will grade this decision
        with (the hints panel shows the same solve's mix)."""
        hero = self.hero_seat
        if hero is None or len(live) != 2 or eng.to_act != hero or not (self.training_on() or self.hints_on()):
            return
        rc = self._review_client()
        if rc is None:
            return
        from tinyfelt.review.core import review_request
        req = review_request(eng, hero, reduced_flop=True)
        if req is not None:
            rc.prefetch(req, tag=REVIEW_TAG)   # no-op when cached or already running (later flop decisions)
            self.started.append((eng.street, hero, "review"))
