"""Game loop: runs hands, rotates the button, drives bots until a human must act."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from tinyfelt.bots.base import build_context
from tinyfelt.bots.bot import Bot
from tinyfelt.engine.events import Event
from tinyfelt.store import Store
from tinyfelt.engine.hand import Action, HandEngine

DEFAULT_STORE = "default"  # sentinel: open the store at the configured db path


class Game:
    def __init__(self, n_seats: int, seats: list[Bot | None], stack: int = 10000, seed: int = 0,
                 save_dir: str | Path | None = None, session_id: str | None = None,
                 keep_history: bool = True, bb: int = 100,
                 store: "Store | None | str" = DEFAULT_STORE) -> None:
        """store: a Store, None (no persistence) or DEFAULT_STORE (db from config). save_dir: optional jsonl export."""
        assert len(seats) == n_seats
        self.n, self.seats, self.start_stack, self.seed, self.bb = n_seats, seats, stack, seed, bb
        self.stacks = [stack] * n_seats
        self.button = n_seats - 1  # first hand: button moves to seat 0
        self.hand_no = 0
        self.session_id = session_id or time.strftime("%Y%m%d-%H%M%S") + f"-{seed}"
        self.save_dir = Path(save_dir) if save_dir else None
        self.keep_history = keep_history
        if store == DEFAULT_STORE and all(b is not None for b in seats):
            store = None  # bot-only games (sims, benchmarks, smoke tests) never pollute the player's history
        if store == DEFAULT_STORE:
            from tinyfelt.config import load_config
            from tinyfelt.store import Store
            store = Store.open(load_config().resolved_db_path)
        self.store: Store | None = store  # type: ignore[assignment]
        self.db_session_id: int | None = None
        self.histories: list[dict[str, Any]] = []
        self.last_history: dict[str, Any] | None = None
        self.rebuys: list[dict[str, int]] = []
        self.total_rebuy = 0
        self.engine: HandEngine | None = None
        self._hand_rebuys: dict[int, int] = {}
        self._recorded: HandEngine | None = None
        for i, b in enumerate(seats):
            if b is not None and b.seed is None:
                b.reseed(seed * 1009 + i)

    @property
    def names(self) -> list[str]:
        return [b.profile.name if b else "You" for b in self.seats]

    @property
    def hand_over(self) -> bool:
        return self.engine is None or self.engine.is_over

    def start_hand(self) -> list[Event]:
        """Rebuy busted seats, rotate the button, deal. Returns the initial events (all hole cards: UI must filter)."""
        assert self.hand_over, "previous hand still running"
        self._hand_rebuys = {}
        for s in range(self.n):
            if self.stacks[s] < self.bb:  # cannot even post a blind meaningfully
                add = self.start_stack - self.stacks[s]
                self._hand_rebuys[s] = add
                self.rebuys.append({"hand": self.hand_no, "seat": s, "amount": add})
                self.total_rebuy += add
                self.stacks[s] = self.start_stack
        self.button = (self.button + 1) % self.n
        self.engine = HandEngine(list(self.stacks), self.button, self.seed * 100003 + self.hand_no,
                                 bb=self.bb, sb=self.bb // 2, names=self.names)
        self.hand_no += 1
        return list(self.engine.events)

    def advance(self) -> list[Event]:
        """Run bots until a human must act or the hand ends. Returns the new events."""
        eng = self.engine
        assert eng is not None
        out: list[Event] = []
        while not eng.is_over:
            seat = eng.to_act
            bot = self.seats[seat]
            if bot is None:
                break
            ctx = build_context(eng, seat)
            try:
                action, info = bot.decide(ctx)
                new = eng.act(action, info)
            except ValueError as e:  # bot produced an illegal action: safest legal fallback
                lg = ctx.legal
                action = Action("check") if lg.can_check else Action("fold")
                new = eng.act(action, {"src": "fallback", "error": str(e)})
            out += new
        if eng.is_over:
            self.finish_hand()
        return out

    def human_act(self, action: Action) -> list[Event]:
        eng = self.engine
        assert eng is not None and not eng.is_over and self.seats[eng.to_act] is None
        new = eng.act(action)
        if eng.is_over:
            self.finish_hand()
            return new
        return new + self.advance()

    def finish_hand(self) -> None:
        """Record the finished hand (history, store, export). Idempotent per hand."""
        eng = self.engine
        assert eng is not None
        if self._recorded is eng:
            return
        self._recorded = eng
        self.stacks = list(eng.stacks)
        h = eng.history()
        h.update({"session_id": self.session_id, "hand_no": self.hand_no,
                  "profiles": [b.profile.to_dict() if b else None for b in self.seats],
                  "human_seats": [i for i, b in enumerate(self.seats) if b is None],
                  "rebuys": dict(self._hand_rebuys)})
        self.last_history = h
        if self.keep_history:
            self.histories.append(h)
        if self.store is not None:
            if self.db_session_id is None:
                human = [i for i, b in enumerate(self.seats) if b is None]
                self.db_session_id = self.store.start_session(
                    {"n_seats": self.n, "stack": self.start_stack, "bb": self.bb, "seed": self.seed,
                     "profiles": h["profiles"]}, human[0] if human else None, self.session_id)
            self.store.save_hand(self.db_session_id, h)
        if self.save_dir:
            self.save_dir.mkdir(parents=True, exist_ok=True)
            with open(self.save_dir / f"{self.session_id}.jsonl", "a") as f:
                f.write(json.dumps(h) + "\n")

    def close(self) -> None:
        """End the db session (if any). Safe to call twice."""
        if self.store is not None and self.db_session_id is not None:
            self.store.end_session(self.db_session_id)
