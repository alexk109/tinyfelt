"""TableController: the only thing the UI talks to. Everything crossing it is JSON-serializable, so a
RemoteController (websocket) can later implement the same protocol.

Messages delivered to subscribers (dicts, always from the controller's own thread):
  {"type": "hand_started", "hand_no", "names", "events": [...]}   seat-filtered initial events
  {"type": "event", "event": {...}}                               one new seat-filtered event
  {"type": "thinking", "seat": int | None}                        a bot is deciding
  {"type": "turn", "seat", "legal": {...}}                        it is `seat`'s turn (human)
  {"type": "hand_over", "net": {seat: chips}}
"""
from __future__ import annotations

import secrets
import threading
import time
from dataclasses import asdict, replace
from typing import Any, Callable, Protocol

from tinyfelt.engine.hand import Action
from tinyfelt.perf import get_perf
from tinyfelt.solver.client import SolverClient

from .driver import (HERO, Settings, apply_settings, bot_step, build_game, event_dicts, human_step,
                     solver_available)

Message = dict[str, Any]


class TableController(Protocol):
    def subscribe(self, cb: Callable[[Message], None]) -> None: ...
    def view(self, seat: int) -> dict[str, Any]: ...
    def legal(self, seat: int) -> dict[str, Any] | None: ...
    def rebuy(self, accept: bool) -> None: ...
    def act(self, seat: int, action: dict[str, Any]) -> None: ...
    def next_hand(self) -> None: ...
    def histories(self) -> list[dict[str, Any]]: ...
    def settings(self) -> dict[str, Any]: ...
    def set_settings(self, s: dict[str, Any]) -> None: ...
    def capabilities(self) -> dict[str, Any]: ...
    def hint(self, seat: int, solver: bool = False) -> dict[str, Any] | None: ...
    def hud(self) -> dict[str, dict[str, Any]]: ...
    def opp_ranges(self, seat: int) -> dict[str, dict[str, float]]: ...
    def opp_range_info(self, seat: int) -> list[dict[str, Any]]: ...
    def close(self) -> None: ...




def filter_event(e: dict[str, Any], seat: int, alias: dict[int, str] | None = None) -> dict[str, Any] | None:
    """What `seat` may see: other seats' hole cards and decision info are removed; `alias` (seat -> name) replaces
    the profile name of mystery seats in the seating event so the real skill never reaches the UI."""
    if e["type"] == "HoleCardsDealt" and e["seat"] != seat:
        return None
    if e["type"] == "ActionTaken" and e["seat"] != seat and e.get("info"):
        return {**e, "info": {}}
    if alias and e["type"] == "HandStarted":
        return {**e, "seats": [{**s, "name": alias.get(s["seat"], s["name"])} for s in e["seats"]]}
    return e


def public_history(h: dict[str, Any]) -> dict[str, Any]:
    """A copy of a hand history with hidden seats' profile (names, profiles, seating event) replaced by their
    alias: what the live UI may show. Stored histories keep the real values for review."""
    hidden, aliases = h.get("hidden") or [], h.get("aliases") or []
    if not hidden:
        return h
    alias = {s: aliases[s] for s in hidden if s < len(aliases)}
    cfg = {**h["config"], "names": [alias.get(s, n) for s, n in enumerate(h["config"]["names"])]}
    profs = [None if s in alias else p for s, p in enumerate(h.get("profiles") or [])]
    evs = [filter_event(e, -1, alias) if e["type"] == "HandStarted" else e for e in h["events"]]
    return {**h, "config": cfg, "profiles": profs, "events": evs, "hidden": [], "revealed_hidden": list(hidden)}


class LocalController:
    """Wraps Game; runs bots (with a delay) in a background thread and publishes events."""

    def __init__(self, settings: Settings, seed: int | None = None, save_dir: str | None = None,
                 use_solver: bool = True, game_factory: Callable[[Settings, int, Any], Any] | None = None) -> None:
        """game_factory(settings, seed, client) builds the Game instead of the default (analysis play-it-out).
        seed None = random deal sequence. save_dir: optional jsonl export (the db store is always used)."""
        self.solver_path = settings.solver_path or None
        self.solver_ok = use_solver and solver_available(self.solver_path)
        if seed is None:
            seed = secrets.randbelow(2**31)
        self._settings = settings.copy()
        self._settings.solver = self._settings.solver and self.solver_ok
        self._pending: Settings | None = None
        self.seed = seed
        self._client = SolverClient(binary=self.solver_path, threads=get_perf(settings.perf).solver_threads,
                                    max_mb=get_perf(settings.perf).cache_max_mb) if self._settings.solver else None
        self.game = (game_factory(self._settings, seed, self._client) if game_factory
                     else build_game(self._settings, seed, save_dir, self._client))
        self._hints_on = False
        self._training_on = bool(getattr(settings, "training", False))
        self._review_client: SolverClient | None = None
        self._hud_counts: Any = None   # stats.hud.AllTimeCounts: incremental all-time sidebar stats
        self._prefetch = None
        if self._client is not None and get_perf(settings.perf).name != "low":
            from tinyfelt.solver.think import Prefetcher  # think-time solving (tier low: off)
            self._prefetch = Prefetcher(self._client, lambda: {s: b for s, b in enumerate(self.game.seats) if b},
                                        hero_seat=HERO, hints_on=lambda: self._hints_on,
                                        training_on=lambda: self._training_on, review_client=self.review_client)
            self.game.on_step = self._prefetch.on_step
        self._subs: list[Callable[[Message], None]] = []
        self._events: list[dict[str, Any]] = []   # unfiltered
        self._busy = False
        self._thinking: int | None = None
        self._closed = False

    # ---- protocol
    def subscribe(self, cb: Callable[[Message], None]) -> None:
        self._subs.append(cb)

    def capabilities(self) -> dict[str, Any]:
        return {"solver": self.solver_ok, "coach": True}

    def settings(self) -> dict[str, Any]:
        s = self._pending or self._settings
        return {"styles": list(s.styles), "solver": s.solver, "speed": s.speed, "skill": s.skill, **s.table_values}

    def set_settings(self, s: dict[str, Any]) -> None:
        """Bot styles/solver apply at the next hand; speed immediately."""
        table = {k: s[k] for k in ("rake_pct", "rake_cap_bb", "no_flop_no_drop", "ante_bb", "straddle",
                                   "bot_rebuy_pct", "hero_rebuy_pct", "hero_rebuy") if k in s}
        if "training" in s:
            self._training_on = bool(s["training"])   # applies straight away (the next hero decision)
        new = replace(self._pending or self._settings, styles=list(s["styles"]),
                      solver=bool(s["solver"]) and self.solver_ok, speed=str(s["speed"]),
                      skill=str(s.get("skill", (self._pending or self._settings).skill)), **table)
        self._pending = new
        self._settings.speed = new.speed

    def histories(self) -> list[dict[str, Any]]:
        """This session's hands, with mystery seats shown under their session alias (no profile)."""
        return [public_history(h) for h in self.game.histories]

    def _alias(self) -> dict[int, str]:
        g = self.game
        return {s: g.aliases[s] for s in g.hidden if s < len(g.aliases)}

    def visible_styles(self) -> dict[int, str]:
        """Seat -> raw bot style for the seats whose difficulty may be shown (none of the hidden ones)."""
        g = self.game
        return {s: b.profile.name for s, b in enumerate(g.seats) if b is not None and s not in g.hidden}

    def store(self) -> Any:
        """The db Store (None when persistence is off); used by progress/drill screens and the background reviewer."""
        return self.game.store

    def session_id(self) -> int | None:
        return self.game.db_session_id

    # ---- learning aids (blocking; call from a worker). Return only derived, seat-safe data.
    def _snapshot(self) -> dict[str, Any] | None:
        eng = self.game.engine
        return None if eng is None else eng.history()

    def hint(self, seat: int, solver: bool = False) -> dict[str, Any] | None:
        from tinyfelt.coach.hints import add_solver, compute_hint
        h = self._snapshot()
        if h is None or seat != HERO:
            return None
        # the review client: training mode / hints prefetch the hero's spots there while the hero thinks
        client = self.review_client() or self._client
        try:
            hint = compute_hint(h, seat)
            if hint is not None and solver and client is not None:
                add_solver(hint, h, seat, client)
        except Exception:
            return None
        return None if hint is None else hint.to_dict()

    def hud(self) -> dict[str, dict[str, Any]]:
        """Per seat (hero included): name, all-time + session stats and the bot's profile (sidebar table, `w`)."""
        from tinyfelt.stats.hud import seat_hud
        g = self.game
        if self._hud_counts is None:
            from tinyfelt.stats.hud import AllTimeCounts
            self._hud_counts = AllTimeCounts()
        out = seat_hud(g.store, list(g.histories), g.names, g.hidden, self._hud_counts)
        pub = g.public_names
        return {str(s): {**v, "name": pub[s], "hidden": s in g.hidden,
                         "profile": g.seats[s].profile.to_dict() if g.seats[s] and s not in g.hidden else None}
                for s, v in out.items()}

    def opp_ranges(self, seat: int) -> dict[str, dict[str, float]]:
        from tinyfelt.coach.rangeview import visible_ranges
        h = self._snapshot()
        return {} if h is None else {str(s): r for s, r in visible_ranges(h, seat).items()}

    def opp_range_info(self, seat: int) -> list[dict[str, Any]]:
        """Every opponent still in the hand: {seat, position, acted, range} (estimates only, never hole cards)."""
        from tinyfelt.coach.rangeview import live_opponents
        h = self._snapshot()
        return [] if h is None else [{"seat": o.seat, "position": o.position, "acted": o.acted, "range": o.range}
                                     for o in live_opponents(h, seat)]

    def view(self, seat: int) -> dict[str, Any]:
        g = self.game
        al = self._alias()
        evs = [f for e in self._events if (f := filter_event(e, seat, al)) is not None]
        eng = g.engine
        over = eng is None or eng.is_over
        return {"hand_no": g.hand_no, "names": g.public_names, "seat": seat, "events": evs, "over": over,
                "busy": self._busy, "thinking": self._thinking,
                "to_act": None if over or self._busy else eng.to_act,
                "legal": self.legal(seat)}

    def legal(self, seat: int) -> dict[str, Any] | None:
        eng = self.game.engine
        if self._busy or eng is None or eng.is_over or eng.to_act != seat or self.game.seats[seat] is not None:
            return None
        return asdict(eng.legal())

    def next_hand(self) -> None:
        if self._busy or not self.game.hand_over:
            return
        if self._pending is not None:  # table rules/rebuy settings take effect before the rebuy check
            self.game.hero_rebuy = self._pending.hero_rebuy
            self.game.hero_rebuy_pct = self._pending.hero_rebuy_pct
        if self.game.hero_rebuy_pending():
            hero = next(s for s in range(self.game.n) if self.game.seats[s] is None)
            self._emit({"type": "rebuy_prompt", "seat": hero, "stack": self.game.stacks[hero],
                        "amount": self.game.start_stack - self.game.stacks[hero]})
            return
        self._busy = True
        threading.Thread(target=self._run, args=(None,), daemon=True).start()

    def act(self, seat: int, action: dict[str, Any]) -> None:
        if self.legal(seat) is None:
            return
        self._busy = True
        threading.Thread(target=self._run, args=(Action(action["kind"], int(action.get("amount", 0))),),
                         daemon=True).start()

    def rebuy(self, accept: bool) -> None:
        """Answer a rebuy_prompt: accept tops the hero up and deals the next hand; decline does nothing."""
        g = self.game
        if accept and g.hand_over and not self._busy:
            for s in g.rebuy_due():
                if g.seats[s] is None:
                    g.rebuy(s)
            self.next_hand()


    def set_hints(self, on: bool) -> None:
        """Tell the controller whether hints are shown (then the hero's solver mix is solved ahead of time)."""
        self._hints_on = on
        if on and self._prefetch is not None and not self._busy and not self.game.hand_over:
            self._prefetch.cancel()  # re-trigger the current street with hints now on
            self._prefetch.on_step(self.game.engine)

    def review_client(self) -> SolverClient | None:
        """The solver client hand reviews use (None without the solver). Shared by the replay's review and the
        training-mode prefetches, so a review waits for / reuses a solve started while the hero was thinking."""
        if self._review_client is None and self.solver_ok:
            self._review_client = SolverClient(binary=self.solver_path, timeout_s=20)
        return self._review_client

    def close(self) -> None:
        self._closed = True
        if self._prefetch is not None:
            self._prefetch.cancel()
        if self._client is not None:
            self._client.close()
        if self._review_client is not None:
            self._review_client.close()
        self.game.close()

    # ---- internals
    def _emit(self, m: Message) -> None:
        for cb in self._subs:
            try:
                cb(m)
            except Exception:
                pass

    def _run(self, hero_action: Action | None) -> None:
        g = self.game
        try:
            if hero_action is None:
                if self._pending is not None:
                    apply_settings(g, self._settings, self._pending, self.seed, self._client)
                    self._settings, self._pending = self._pending, None
                evs = event_dicts(g.start_hand())
                self._events = list(evs)
                al = self._alias()
                self._emit({"type": "hand_started", "hand_no": g.hand_no, "names": g.public_names,
                            "events": [f for e in evs if (f := filter_event(e, HERO, al)) is not None]})
            else:
                self._publish(event_dicts(human_step(g, hero_action)))
            self._bots()
        finally:
            self._busy = False
        if not self._closed:
            self._finish_turn()

    def _hero_folded(self) -> bool:
        return any(e["type"] == "ActionTaken" and e["seat"] == HERO and e["kind"] == "fold" for e in self._events)

    def _pause(self, factor: float, spent: float = 0.0) -> None:
        """Bot pacing; none once the hero has folded (fast-forward to the result). ``spent``: seconds already
        taken (a bot's own thinking counts towards its delay instead of adding to it)."""
        d = 0.0 if self._hero_folded() else self._settings.delay * factor - spent
        if d > 0:
            time.sleep(d)

    def _publish(self, evs: list[dict[str, Any]]) -> None:
        for i, e in enumerate(evs):
            if self._closed:
                return
            if i and e["type"] in ("StreetDealt", "Showdown"):
                self._pause(0.8)
            self._events.append(e)
            f = filter_event(e, HERO, self._alias())
            if f is not None:
                self._emit({"type": "event", "event": f})

    def _bots(self) -> None:
        g = self.game
        eng = g.engine
        while not eng.is_over and not self._closed:
            seat = eng.to_act
            if g.seats[seat] is None:
                break
            self._thinking = seat
            self._emit({"type": "thinking", "seat": seat})
            t0 = time.monotonic()
            evs = event_dicts(bot_step(g))
            self._pause(1.0, time.monotonic() - t0)   # solve time overlaps the pacing delay
            self._thinking = None
            self._emit({"type": "thinking", "seat": None})
            self._publish(evs)

    def _finish_turn(self) -> None:
        g = self.game
        if g.hand_over:
            h = g.last_history
            end = next(e for e in reversed(h["events"]) if e["type"] == "HandEnded")
            net = {str(s): end["final_stacks"][s] - h["config"]["stacks"][s] for s in range(g.n)}
            self._emit({"type": "hand_over", "net": net})
        else:
            seat = g.engine.to_act
            self._emit({"type": "turn", "seat": seat, "legal": self.legal(seat)})
