"""RemoteController: a TableController over websockets, so the existing table screen works unchanged.

The table UI assumes "you are seat 0", so this client rotates all seat numbers by its own seat; its own hand
histories (stored in its own db, hero = seat 0) are built from that rotated, seat-filtered view. Hints and
range views run on a history rebuilt from visible information only (see protocol.synth_deck)."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Callable

from .protocol import (PROTO, build_history, decode, encode, rotate_event, rotate_names, rot_seat,
                       parse_host_port)

Message = dict[str, Any]


class ConnectError(Exception):
    pass


def _token_key(host: str, port: int, name: str) -> str:
    return f"{host}:{port}|{name.lower()}"


def load_token(path: Path | None, host: str, port: int, name: str) -> str | None:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8")).get(_token_key(host, port, name)) if path else None
    except (OSError, ValueError, AttributeError):
        return None


def save_token(path: Path | None, host: str, port: int, name: str, token: str | None) -> None:
    if not path:
        return
    try:
        p = Path(path)
        d = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        if token:
            d[_token_key(host, port, name)] = token
        else:
            d.pop(_token_key(host, port, name), None)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d), encoding="utf-8")
    except (OSError, ValueError):
        pass


class RemoteController:
    def __init__(self, host: str, port: int, name: str, code: str = "", *, host_secret: str | None = None,
                 want_seat: int | None = None, store: Any = "default", token_file: Path | None = None,
                 token: str | None = None, reconnect_s: float = 60.0) -> None:
        """store: a Store, None (do not persist) or "default" (the configured db, opened on connect)."""
        self.host, self.port, self.name, self.code = host, port, name, code
        self.host_secret, self.want_seat, self.token_file = host_secret, want_seat, token_file
        self.token = token
        self.reconnect_s = reconnect_s
        self._store_arg = store
        self._store: Any = None
        self._db_session: int | None = None
        self._label = f"lan-{time.strftime('%Y%m%d-%H%M%S')}"
        from tinyfelt.config import load_config
        from tinyfelt.tui.driver import solver_available
        cfg = load_config(create=False)
        self.solver_path = cfg.solver_path or None
        self._solver_ok = solver_available(self.solver_path)
        self._client: Any = None
        self._subs: list[Callable[[Message], None]] = []
        self._ws: Any = None
        self._lock = threading.RLock()
        self._closed = False
        self._bye, self._bye_reason = False, ""
        self.leave_on_close = True
        self.join_info = ""                 # shown in the lobby (set by whoever hosts)
        self.on_close: Callable[[], None] | None = None   # e.g. stop an in-process server
        # server state
        self.me = 0                 # lobby (table) seat
        self.n = 6                  # table seats
        self.hand_me = 0            # engine seat in the current hand (seats in a hand are compact: only dealt seats)
        self.hand_n = 6
        self.is_host = False
        self.table: dict[str, Any] = {}
        self.lobby: dict[str, Any] = {}
        self.phase = "lobby"
        self.pending = False
        self.connected = False
        # current hand (rotated view)
        self._cur: dict[str, Any] | None = None
        self._legal: dict[str, Any] | None = None
        self._turn_id = 0
        self._histories: list[dict[str, Any]] = []
        self._saved_hand_nos: set[int] = set()
        self._hints_on = False

    # ------------------------------------------------------------------ connection
    def connect(self) -> dict[str, Any]:
        """Connect + handshake. Returns the welcome message. Raises ConnectError with a readable reason."""
        tok = self.token or load_token(self.token_file, self.host, self.port, self.name)
        try:
            w = self._handshake(tok)
        except ConnectError as e:
            if tok and "token" in str(e):
                save_token(self.token_file, self.host, self.port, self.name, None)
                w = self._handshake(None)
            else:
                raise
        self.token = w["token"]
        save_token(self.token_file, self.host, self.port, self.name, self.token)
        if self._store_arg == "default":
            from tinyfelt.config import load_config
            from tinyfelt.store import Store
            self._store = Store.open(load_config().resolved_db_path)
        elif self._store_arg is not None:
            self._store = self._store_arg
        threading.Thread(target=self._read_loop, daemon=True, name="tinyfelt-client").start()
        return w

    def _handshake(self, token: str | None) -> dict[str, Any]:
        from websockets.exceptions import WebSocketException
        from websockets.sync.client import connect
        try:
            ws = connect(f"ws://{self.host}:{self.port}", max_size=1 << 20, open_timeout=8, proxy=None, legacy=True)
        except (OSError, WebSocketException, TimeoutError) as e:
            raise ConnectError(f"cannot reach {self.host}:{self.port}: {e}") from None
        hello: dict[str, Any] = {"type": "hello", "proto": PROTO, "name": self.name, "code": self.code}
        if token:
            hello["token"] = token
        if self.host_secret:
            hello["host_secret"] = self.host_secret
        if self.want_seat is not None:
            hello["seat"] = self.want_seat
        try:
            ws.send(encode(hello))
            m = decode(ws.recv(timeout=10))
        except Exception as e:  # noqa: BLE001
            ws.close()
            raise ConnectError(f"handshake failed: {e}") from None
        if m["type"] != "welcome":
            ws.close()
            raise ConnectError(m.get("msg") or m.get("reason") or "refused")
        self._ws = ws
        self.me, self.is_host, self.phase = m["you"], m["host"], m["phase"]
        self.table, self.lobby, self.pending = m["table"], m["lobby"], m.get("pending", False)
        self.n = self.hand_n = self.table["n"]
        self.connected = True
        self._emit(m)
        return m

    def _read_loop(self) -> None:
        while not self._closed:
            try:
                for raw in self._ws:
                    self._on(decode(raw))
            except Exception:  # noqa: BLE001 - connection lost
                pass
            self.connected = False
            if self._closed or self._bye:
                break
            self._emit({"type": "notice", "text": "connection lost, reconnecting..."})
            if not self._try_reconnect():
                self._emit({"type": "disconnected", "reason": "connection lost"})
                return
        if self._bye:
            self._emit({"type": "disconnected", "reason": self._bye_reason})

    def _try_reconnect(self) -> bool:
        t0, delay = time.monotonic(), 0.5
        while not self._closed and time.monotonic() - t0 < self.reconnect_s:
            time.sleep(delay)
            delay = min(delay * 2, 5.0)
            try:
                self._handshake(self.token)
                self._emit({"type": "notice", "text": "reconnected"})
                return True
            except ConnectError as e:
                if "token" in str(e) or "code" in str(e):
                    return False
        return False

    def _send(self, msg: dict[str, Any]) -> None:
        with self._lock:
            try:
                if self._ws is not None:
                    self._ws.send(encode(msg))
            except Exception:  # noqa: BLE001 - reader loop handles the reconnect
                pass

    def _emit(self, m: Message) -> None:
        for cb in list(self._subs):
            try:
                cb(m)
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------------ server -> UI
    def _on(self, m: dict[str, Any]) -> None:
        t = m["type"]
        if t == "hand_started":
            if m.get("you") is not None:
                self.hand_me, self.hand_n = m["you"], m.get("n", len(m["names"]))
        me, n = self.hand_me, self.hand_n
        if t == "hand_started":
            evs = [rotate_event(e, me, n) for e in m["events"]]
            names = rotate_names(m["names"], me, n)
            self._cur = {"hand_no": m["hand_no"], "events": evs, "names": names, "over": False}
            self._legal = None
            self._emit({"type": "hand_started", "hand_no": m["hand_no"], "names": names, "events": list(evs)})
        elif t == "event":
            e = rotate_event(m["event"], me, n)
            if self._cur is not None:
                self._cur["events"].append(e)
            self._emit({"type": "event", "event": e})
        elif t == "thinking":
            s = m["seat"]
            self._emit({"type": "thinking", "seat": None if s is None else rot_seat(s, me, n)})
        elif t == "turn":
            self._legal = m["legal"]
            self._turn_id += 1
            self._emit({"type": "turn", "seat": 0, "legal": m["legal"], "timer": m.get("timer")})
            self._arm_warning(m.get("timer") or 0)
        elif t == "hand_over":
            self._legal = None
            net = {str(rot_seat(int(s), me, n)): v for s, v in m["net"].items()}
            if self._cur is not None:
                self._cur["over"] = True
                self._record(self._cur)
            self._emit({"type": "hand_over", "net": net})
        elif t == "timer":
            self._emit({"type": "timer", "seat": rot_seat(m["seat"], me, n), "seconds": m["seconds"]})
        elif t == "notice":
            self._emit({"type": "chat", "name": "", "text": m["text"]})
        elif t == "chat":
            self._emit(m)
        elif t == "lobby":
            self.lobby = m
            self.phase = m["phase"]
            self.n = m.get("n", self.n)
            for s in m.get("seats", []):  # `sit` / seat changes: find our own seat by name
                if s.get("kind") == "human" and s.get("name") == self.name:
                    self.me = s["seat"]
            self._emit(m)
        elif t == "started":
            self.phase = "playing"
            self._emit(m)
        elif t == "bye":
            self._bye, self._bye_reason = True, m.get("reason", "")
            self._emit(m)
        elif t == "error":
            self._emit({"type": "chat", "name": "", "text": f"error: {m.get('msg', '')}"})
        # pong and unknown types: ignored

    def _arm_warning(self, timer: float) -> None:
        if timer <= 12:
            return
        tid = self._turn_id

        def warn() -> None:
            if tid == self._turn_id and self._legal is not None and not self._closed:
                self._emit({"type": "chat", "name": "", "text": "10s left to act"})
        t = threading.Timer(timer - 10, warn)
        t.daemon = True
        t.start()

    # ------------------------------------------------------------------ own history (own seat's view)
    def _history_of(self, cur: dict[str, Any]) -> dict[str, Any]:
        evs = cur["events"]
        hs = evs[0]
        stacks = [s["stack"] for s in hs["seats"]]
        rules = {k: v for k, v in self.table.get("rules", {}).items() if v}
        extra = {"session_id": self._label, "hand_no": cur["hand_no"], "profiles": [None] * len(cur["names"]),
                 "human_seats": [0], "rebuys": {}}
        return build_history(evs, cur["names"], stacks, hs["button"], self.table["bb"], extra, rules)

    def _record(self, cur: dict[str, Any]) -> None:
        if cur["hand_no"] in self._saved_hand_nos or not cur["events"]:
            return
        self._saved_hand_nos.add(cur["hand_no"])
        h = self._history_of(cur)
        self._histories.append(h)
        if self._store is not None:
            try:
                if self._db_session is None:
                    self._db_session = self._store.start_session(
                        {"n_seats": self.n, "stack": self.table["stack"], "bb": self.table["bb"], "seed": 0,
                         "profiles": [None] * self.n, "lan": f"{self.host}:{self.port}"}, 0, self._label)
                self._store.save_hand(self._db_session, h)
            except Exception:  # noqa: BLE001 - never let persistence break play
                pass

    def current_history(self) -> dict[str, Any] | None:
        return None if not self._cur or not self._cur["events"] else self._history_of(self._cur)

    # ------------------------------------------------------------------ TableController protocol
    def subscribe(self, cb: Callable[[Message], None]) -> None:
        self._subs.append(cb)

    def unsubscribe(self, cb: Callable[[Message], None]) -> None:
        if cb in self._subs:
            self._subs.remove(cb)

    def view(self, seat: int) -> dict[str, Any]:
        c = self._cur
        return {"hand_no": c["hand_no"] if c else 0, "names": c["names"] if c else [], "seat": seat,
                "events": list(c["events"]) if c else [], "over": c is None or c["over"], "busy": False,
                "thinking": None, "to_act": 0 if self._legal else None, "legal": self.legal(seat)}

    def legal(self, seat: int) -> dict[str, Any] | None:
        return self._legal if seat == 0 else None

    def act(self, seat: int, action: dict[str, Any]) -> None:
        if seat != 0 or self._legal is None:
            return
        self._legal = None
        self._send({"type": "act", "action": {"kind": action["kind"], "amount": int(action.get("amount", 0))}})

    def next_hand(self) -> None:
        self._send({"type": "next_hand"})

    def rebuy(self, accept: bool) -> None:
        """Humans rebuy automatically on the server."""

    def histories(self) -> list[dict[str, Any]]:
        return list(self._histories)

    def settings(self) -> dict[str, Any]:
        r = self.table.get("rules", {})
        bb = self.table.get("bb", 100) or 100
        return {"styles": list(self.table.get("styles", [])), "solver": False, "speed": self.table.get("speed", "normal"),
                "stack_bb": self.table.get("stack", 10000) // bb, "rake_pct": r.get("rake_pct", 0.0),
                "rake_cap_bb": r.get("rake_cap", 0) / bb, "no_flop_no_drop": r.get("no_flop_no_drop", False),
                "ante_bb": r.get("ante", 0) / bb, "straddle": r.get("straddle", False)}

    def set_settings(self, s: dict[str, Any]) -> None:
        """Table settings belong to the host; nothing to do."""

    def capabilities(self) -> dict[str, Any]:
        return {"solver": self._solver_ok}

    def set_hints(self, on: bool) -> None:
        self._hints_on = on

    def store(self) -> Any:
        return self._store

    def session_id(self) -> int | None:
        return self._db_session

    def _solver_client(self) -> Any:
        if self._client is None and self._solver_ok:
            from tinyfelt.solver.client import SolverClient
            self._client = SolverClient(binary=self.solver_path)
        return self._client

    def hint(self, seat: int, solver: bool = False) -> dict[str, Any] | None:
        from tinyfelt.coach.hints import add_solver, compute_hint
        h = self.current_history()
        if h is None or seat != 0:
            return None
        try:
            hint = compute_hint(h, 0)
            client = self._solver_client() if solver else None
            if hint is not None and client is not None:
                add_solver(hint, h, 0, client)
        except Exception:  # noqa: BLE001
            return None
        return None if hint is None else hint.to_dict()

    def hud(self) -> dict[str, dict[str, Any]]:
        from tinyfelt.stats.hud import seat_hud
        names = self._cur["names"] if self._cur else rotate_names(
            [s.get("name", "?") for s in self.lobby.get("seats", [])] or ["?"] * self.n, self.me, self.n)
        out = seat_hud(self._store, list(self._histories), names)
        return {str(s): {**v, "profile": None} for s, v in out.items()}

    def opp_ranges(self, seat: int) -> dict[str, dict[str, float]]:
        from tinyfelt.coach.rangeview import visible_ranges
        h = self.current_history()
        return {} if h is None else {str(s): r for s, r in visible_ranges(h, seat).items()}

    def opp_range_info(self, seat: int) -> list[dict[str, Any]]:
        from tinyfelt.coach.rangeview import live_opponents
        h = self.current_history()
        return [] if h is None else [{"seat": o.seat, "position": o.position, "acted": o.acted, "range": o.range}
                                     for o in live_opponents(h, seat)]

    # ------------------------------------------------------------------ lobby / extras
    def sit(self, seat: int) -> None:
        self._send({"type": "sit", "seat": seat})

    def start(self) -> None:
        self._send({"type": "start"})

    def set_bot_style(self, seat: int, style: str) -> None:
        self._send({"type": "bot_style", "seat": seat, "style": style})

    def set_seat(self, seat: int, kind: str, style: str | None = None) -> None:
        """Host: seat becomes open / bot / closed (applies from the next hand)."""
        msg: dict[str, Any] = {"type": "seat_config", "seat": seat, "kind": kind}
        if style:
            msg["style"] = style
        self._send(msg)

    def set_seat_count(self, n: int) -> None:
        self._send({"type": "seat_count", "n": n})

    def set_solver(self, on: bool) -> None:
        self._send({"type": "solver", "on": on})

    def sit_out(self, out: bool = True) -> None:
        self._send({"type": "sit_out" if out else "sit_in"})

    def chat(self, text: str) -> None:
        self._send({"type": "chat", "text": text})

    def kick(self, name: str) -> None:
        self._send({"type": "kick", "name": name})

    def leave(self) -> None:
        self._send({"type": "leave"})

    def close(self) -> None:
        if self._closed:
            return
        if self.leave_on_close and self.connected:
            self.leave()
            save_token(self.token_file, self.host, self.port, self.name, None)
        self._closed = True
        try:
            if self._ws is not None:
                self._ws.close()
        except Exception:  # noqa: BLE001
            pass
        if self._client is not None:
            self._client.close()
        if self._store is not None and self._db_session is not None:
            try:
                self._store.end_session(self._db_session)
            except Exception:  # noqa: BLE001
                pass
        if self._store is not None and self._store_arg == "default":
            try:
                self._store.close()
            except Exception:  # noqa: BLE001
                pass
        if self.on_close is not None:
            self.on_close()


def connect_to(addr: str, name: str, code: str = "", **kw: Any) -> RemoteController:
    host, port = parse_host_port(addr)
    c = RemoteController(host, port, name, code, **kw)
    c.connect()
    return c
