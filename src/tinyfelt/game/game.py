"""Game loop: runs hands, rotates the button, drives bots until a human must act."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable

from tinyfelt.bots.base import build_context
from tinyfelt.bots.bot import Bot
from tinyfelt.engine.events import Event
from tinyfelt.store import Store
from tinyfelt.engine.hand import Action, HandEngine
from tinyfelt.engine.rules import TableRules

DEFAULT_STORE = "default"  # sentinel: open the store at the configured db path


class Game:
    def __init__(self, n_seats: int, seats: list[Bot | None], stack: int = 10000, seed: int = 0,
                 save_dir: str | Path | None = None, session_id: str | None = None,
                 keep_history: bool = True, bb: int = 100,
                 store: "Store | None | str" = DEFAULT_STORE, rules: TableRules | None = None,
                 bot_rebuy_pct: float = 0.0, hero_rebuy_pct: float = 0.0, hero_rebuy: str = "auto",
                 hidden: set[int] | None = None, aliases: list[str] | None = None) -> None:
        """rules: rake/ante/straddle (applied per hand, may be swapped between hands). bot_rebuy_pct / hero_rebuy_pct:
        rebuy to the starting stack when below that % of it (0 = only when below 1bb). hero_rebuy 'auto' rebuys
        silently; 'ask' makes `hero_rebuy_pending()` true so the UI can prompt, then call `rebuy(seat)`.
        store: a Store, None (no persistence) or DEFAULT_STORE (db from config). save_dir: optional jsonl export.
        hidden / aliases: seats whose skill the live UI must not reveal, and the per-session names they show instead
        (histories keep the real profile name and record both so review can reveal it)."""
        assert len(seats) == n_seats
        self.n, self.seats, self.start_stack, self.seed, self.bb = n_seats, seats, stack, seed, bb
        self.rules = rules or TableRules()
        self.bot_rebuy_pct, self.hero_rebuy_pct, self.hero_rebuy = bot_rebuy_pct, hero_rebuy_pct, hero_rebuy
        self.hidden: set[int] = set(hidden or ())
        self.aliases: list[str] = list(aliases or [])
        self.total_rake = 0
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
        self._queued_rebuys: dict[int, int] = {}
        self._recorded: HandEngine | None = None
        self.on_step: Callable[[HandEngine | None], None] | None = None  # called after every action / hand start
        self.preset: HandEngine | None = None  # engine for the next hand instead of a fresh deal (analysis board)
        for i, b in enumerate(seats):
            if b is not None and b.seed is None:
                b.reseed(seed * 1009 + i)

    @property
    def names(self) -> list[str]:
        return [b.profile.name if b else "You" for b in self.seats]

    @property
    def public_names(self) -> list[str]:
        """names with hidden seats' real profile replaced by their session alias (what the live UI may show)."""
        return [self.aliases[i] if i in self.hidden and i < len(self.aliases) else n for i, n in enumerate(self.names)]

    @property
    def hand_over(self) -> bool:
        return self.engine is None or self.engine.is_over

    def start_hand(self) -> list[Event]:
        """Rebuy busted seats, rotate the button, deal. Returns the initial events (all hole cards: UI must filter)."""
        assert self.hand_over, "previous hand still running"
        if self.preset is not None:
            eng, self.preset = self.preset, None
            return self.start_from(eng)
        for s in self.rebuy_due(auto=True):
            self.rebuy(s)
        self._hand_rebuys, self._queued_rebuys = self._queued_rebuys, {}
        if any(self.stacks[s] < self.bb for s in range(self.n)):  # declined hero rebuy: cannot play
            raise RuntimeError("a seat has no chips; rebuy first")
        self.button = (self.button + 1) % self.n
        self.engine = HandEngine(list(self.stacks), self.button, self.seed * 100003 + self.hand_no,
                                 bb=self.bb, sb=self.bb // 2, names=self.names, **self.rules.engine_kwargs(self.bb))
        self.hand_no += 1
        self.notify()
        return list(self.engine.events)

    def start_from(self, eng: HandEngine) -> list[Event]:
        """Adopt an already-built (possibly mid-hand) engine as the next hand; it must have ``n`` seats."""
        assert self.hand_over, "previous hand still running"
        if eng.n != self.n:
            raise ValueError(f"engine has {eng.n} seats, game has {self.n}")
        self._hand_rebuys, self._queued_rebuys = self._queued_rebuys, {}
        self.stacks = list(eng.start_stacks)
        self.button = eng.button
        self.engine = eng
        self.hand_no += 1
        self.notify()
        return list(eng.events)

    def notify(self) -> None:
        """Tell the observer (think-time prefetcher) that the engine state changed."""
        if self.on_step is not None:
            self.on_step(self.engine)

    def _below(self, s: int) -> bool:
        pct = self.bot_rebuy_pct if self.seats[s] is not None else self.hero_rebuy_pct
        return self.stacks[s] < self.bb or (pct > 0 and self.stacks[s] * 100 < pct * self.start_stack)

    def rebuy_due(self, auto: bool = False) -> list[int]:
        """Seats that should rebuy before the next hand. auto=True: only those rebuying without asking
        (bots, and the human with hero_rebuy='auto'); auto=False: every due seat."""
        return [s for s in range(self.n) if self._below(s) and self.stacks[s] < self.start_stack
                and (not auto or self.seats[s] is not None or self.hero_rebuy == "auto")]

    def hero_rebuy_pending(self) -> bool:
        """True when the human must decide on a rebuy ('ask' mode) before the next hand can start."""
        return self.hero_rebuy == "ask" and any(self.seats[s] is None for s in self.rebuy_due())

    def rebuy(self, seat: int) -> int:
        """Top `seat` up to the starting stack (between hands). Returns chips added."""
        add = self.start_stack - self.stacks[seat]
        if add > 0:
            self._queued_rebuys[seat] = add
            self.rebuys.append({"hand": self.hand_no, "seat": seat, "amount": add})
            self.total_rebuy += add
            self.stacks[seat] = self.start_stack
        return max(add, 0)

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
                self.notify()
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
        self.notify()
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
        self.total_rake += eng.rake
        h = eng.history()
        h.update({"session_id": self.session_id, "hand_no": self.hand_no,
                  "profiles": [b.profile.to_dict() if b else None for b in self.seats],
                  "human_seats": [i for i, b in enumerate(self.seats) if b is None],
                  "hidden": sorted(self.hidden), "aliases": list(self.aliases),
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
            db_id: int | None = self.store.save_hand(self.db_session_id, h)
        else:
            db_id = None
        if self.save_dir:
            self.save_dir.mkdir(parents=True, exist_ok=True)
            with open(self.save_dir / f"{self.session_id}.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(h) + "\n")
        if db_id is not None:   # after the exports: lets the UI load/save this hand's review in the store
            h["db_id"] = db_id

    def close(self) -> None:
        """End the db session (if any). Safe to call twice."""
        if self.store is not None and self.db_session_id is not None:
            self.store.end_session(self.db_session_id)
