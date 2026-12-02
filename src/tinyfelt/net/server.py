"""LAN table server: one NLHE table over websockets. The server is the only authority.

Humans join by name and pick a seat. A table has 2-6 seats; each seat is open (for a person), a bot (with a
difficulty) or closed, and the host can change that at any time (applied from the next hand). A hand is dealt only
to occupied seats (people + bots), at least 2. Bots may use the solver (one shared SolverClient, decisions run in a
worker thread so the event loop never blocks). Clients send intents (`act`, `sit`, ...);
every action is validated against the engine. Each seat only ever receives `filter_event`-filtered events
(no other hole cards, no bot decision info, no deck seed). Per-seat action timer with auto check/fold, sitting
out, leaving, and rejoin by name+token while the seat is held. Wire format: see PROTOCOL.md.

Headless: no printing here; callers pass `log=` for diagnostics."""
from __future__ import annotations

import asyncio
import hmac
import secrets
import socket
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

from tinyfelt.bots.bot import Bot
from tinyfelt.engine.hand import Action, Legal
from tinyfelt.game.game import Game
from tinyfelt.tui.controller import filter_event
from tinyfelt.tui.driver import (HU_SEATS, N_SEATS, STYLES, Settings, bot_step, event_dicts, human_step, make_bot,
                                 solver_available)

from .protocol import (CODE_ALPHABET, PROTO, ProtocolError, clean_name, clean_text, decode, encode,
                       parse_action, scrub_event)

DEFAULT_PORT = 7777


def lan_ip() -> str:
    """Best-effort LAN address of this machine (no packets are sent)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return "127.0.0.1"


def new_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))


@dataclass
class ServerConfig:
    settings: Settings = field(default_factory=Settings)   # mode/stack/bb/rules/bot styles/speed/solver
    host: str = "0.0.0.0"
    port: int = DEFAULT_PORT
    code: str = field(default_factory=new_code)           # shared secret; "" = no code
    timer_s: float = 30.0          # per-decision action timer
    dc_timer_s: float = 10.0       # shorter clock for a disconnected seat
    hold_s: float = 300.0          # seat held for a disconnected player this long
    next_hand_s: float = 20.0      # wait this long for everyone to press "next hand"
    max_timeouts: int = 2          # consecutive timeouts before auto sit-out
    seed: int | None = None
    save_dir: str | None = None    # optional full (unfiltered) jsonl histories for the host
    seats: int = 0                 # table size 2-6 (0 = from settings.mode: heads-up or 6)
    bots: bool = True              # False: every seat starts open (humans only)

    @property
    def n(self) -> int:
        if 2 <= self.seats <= N_SEATS:
            return self.seats
        return HU_SEATS if self.settings.mode == "hu" else N_SEATS


@dataclass(eq=False)
class Player:
    name: str
    token: str
    seat: int
    is_host: bool = False
    out: "asyncio.Queue[str | None] | None" = None   # outbound queue of the live connection (None = offline)
    ws: Any = None
    sitting_out: bool = False
    left: bool = False
    pending: bool = False          # joined mid-game: seated at the next hand boundary
    ready: bool = False
    timeouts: int = 0
    disc_at: float | None = None
    fut: "asyncio.Future[Action] | None" = None
    deadline: float = 0.0

    @property
    def connected(self) -> bool:
        return self.out is not None


class NetGame(Game):
    """Game with several human seats (seat is human iff `seats[i] is None`)."""

    def __init__(self, *a: Any, **kw: Any) -> None:
        self.human_names: dict[int, str] = {}
        super().__init__(*a, **kw)

    # The server re-points n / seats / stacks at the occupied seats before every hand (see NetServer._prepare_hand):
    # engine seats are therefore compact (0..m-1); the server keeps the engine-seat -> table-seat map.

    @property
    def names(self) -> list[str]:
        return [b.profile.name if b else self.human_names.get(i, f"P{i}") for i, b in enumerate(self.seats)]


def is_legal(lg: Legal, a: dict[str, Any]) -> bool:
    k = a["kind"]
    if k == "fold":
        return lg.can_fold
    if k == "check":
        return lg.can_check
    if k == "call":
        return lg.call_amount > 0
    return lg.min_raise_to is not None and lg.max_raise_to is not None and lg.min_raise_to <= a["amount"] <= lg.max_raise_to


class NetServer:
    def __init__(self, cfg: ServerConfig, log: Callable[[str], None] | None = None) -> None:
        self.cfg = cfg
        self.log = log or (lambda s: None)
        self.n = cfg.n
        self.host_secret = secrets.token_urlsafe(12)
        self.players: dict[str, Player] = {}          # lower-case name -> Player
        self.styles = [cfg.settings.styles[i % len(cfg.settings.styles)] for i in range(self.n)]
        self.kinds = ["bot" if cfg.bots else "open"] * self.n      # seat config when no person sits there
        self.tstacks = [cfg.settings.stack] * self.n               # chips per table seat (persist across hands)
        self.tbutton = -1                                           # table seat of the last button
        self.active: list[int] = []                                 # engine seat -> table seat for the current hand
        self._occ: dict[int, str] = {}                              # seat -> occupant key at the last deal
        self.bots: dict[int, tuple[tuple[Any, ...], Bot]] = {}      # table seat -> (build key, bot)
        self._bot_gen = 0
        self._solver_wanted = bool(cfg.settings.solver)
        self._client: Any = None                                    # shared SolverClient for every server bot
        self._prefetch: Any = None
        self._waiting_said = False
        self.phase = "lobby"
        self.game: NetGame | None = None
        self.seed = cfg.seed if cfg.seed is not None else secrets.randbelow(2**31)
        self.hands_played = 0
        self._events: list[dict[str, Any]] = []        # unfiltered log of the current hand
        self._last_net: dict[str, int] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready_evt = threading.Event()
        self._start_evt: asyncio.Event | None = None
        self._wake: asyncio.Event | None = None
        self._stop = False
        self._srv: Any = None
        self._error: BaseException | None = None
        self.port = cfg.port
        self.addr_seen: list[str] = []

    # ------------------------------------------------------------------ lifecycle (thread-safe API)
    def start(self, timeout: float = 10.0) -> None:
        """Serve in a background thread; returns once listening (self.port holds the bound port)."""
        self._thread = threading.Thread(target=self._thread_main, daemon=True, name="tinyfelt-server")
        self._thread.start()
        if not self._ready_evt.wait(timeout) or self._error is not None:
            raise RuntimeError(f"server failed to start: {self._error}")

    def stop(self) -> None:
        if self._loop is not None and not self._stop:
            self._stop = True
            self._loop.call_soon_threadsafe(self._poke)
        if self._thread is not None:
            self._thread.join(5)

    def start_game(self) -> bool:
        """Host action: deal the table. Returns False if fewer than 2 seats are occupied (people or bots)."""
        if self.phase != "lobby" or len(self._dealable()) < 2:
            return False
        assert self._loop is not None
        self._loop.call_soon_threadsafe(self._begin)
        return True

    def kick(self, name: str) -> None:
        assert self._loop is not None
        self._loop.call_soon_threadsafe(self._kick, name)

    def set_bot_style(self, seat: int, style: str) -> None:
        self._call(self._cfg_seat, seat, None, style)

    def configure_seat(self, seat: int, kind: str, style: str | None = None) -> None:
        """Host: make `seat` open / bot / closed (and set a bot's difficulty). Applied from the next hand."""
        self._call(self._cfg_seat, seat, kind, style)

    def set_seat_count(self, n: int) -> None:
        self._call(self._set_count, n)

    def set_solver(self, on: bool) -> None:
        self._call(self._set_solver, on)

    def bots_off(self) -> None:
        """Host: remove every bot (their seats become open)."""
        self._call(self._all_bots_off)

    def _call(self, fn: Callable[..., None], *a: Any) -> None:
        assert self._loop is not None

        def run() -> None:
            try:
                fn(*a)
            except ProtocolError as e:
                self.log(f"refused: {e}")
        self._loop.call_soon_threadsafe(run)

    @property
    def solver_on(self) -> bool:
        return self._solver_wanted and solver_available(self.cfg.settings.solver_path or None)

    def _held(self, seat: int) -> Player | None:
        return next((p for p in self.players.values() if p.seat == seat and not p.left), None)

    def _cfg_seat(self, seat: int, kind: str | None, style: str | None) -> None:
        if not isinstance(seat, int) or not 0 <= seat < self.n:
            raise ProtocolError("bad seat")
        if kind is not None and kind not in ("open", "bot", "closed"):
            raise ProtocolError("bad seat kind")
        if style is not None and style not in STYLES:
            raise ProtocolError("bad bot style")
        if kind == "closed" and self._held(seat) is not None:
            raise ProtocolError("a player is sitting there; kick them first")
        if kind is not None:
            self.kinds[seat] = kind
        if style is not None:
            self.styles[seat] = style
        self._broadcast_lobby()
        self._wake_table()

    def _set_count(self, n: int) -> None:
        if self.phase != "lobby":
            raise ProtocolError("table size is fixed once started; close seats instead")
        if not isinstance(n, int) or not 2 <= n <= N_SEATS:
            raise ProtocolError("table size must be 2-6")
        if any(p.seat >= n and not p.left for p in self.players.values()):
            raise ProtocolError("a player is sitting beyond that size")
        st = self.cfg.settings
        while len(self.kinds) < n:
            i = len(self.kinds)
            self.kinds.append("bot" if self.cfg.bots else "open")
            self.styles.append(st.styles[i % len(st.styles)])
            self.tstacks.append(st.stack)
        del self.kinds[n:], self.styles[n:], self.tstacks[n:]
        self.n = n
        self._broadcast_lobby()

    def _set_solver(self, on: bool) -> None:
        self._solver_wanted = bool(on)
        self._broadcast_lobby()

    def _all_bots_off(self) -> None:
        self.kinds = ["open" if k == "bot" else k for k in self.kinds]
        self._broadcast_lobby()
        self._wake_table()

    def _dealable(self) -> list[int]:
        """Table seats that get cards next hand: seated people, and bot seats nobody sits at."""
        humans = {p.seat for p in self.players.values() if not p.pending and not p.left}
        return [s for s in range(self.n) if s in humans or self.kinds[s] == "bot"]

    def snapshot(self) -> dict[str, Any]:
        return self._lobby()

    def _poke(self) -> None:
        if self._wake is not None:
            self._wake.set()
        if self._start_evt is not None:
            self._start_evt.set()

    def _thread_main(self) -> None:
        try:
            asyncio.run(self._main())
        except BaseException as e:  # noqa: BLE001
            self._error = e
            self._ready_evt.set()

    async def _main(self) -> None:
        from websockets.asyncio.server import serve
        self._loop = asyncio.get_running_loop()
        self._start_evt, self._wake = asyncio.Event(), asyncio.Event()
        async with serve(self._handler, self.cfg.host, self.cfg.port, max_size=65536, ping_interval=20,
                         ping_timeout=30) as srv:
            self._srv = srv
            self.port = srv.sockets[0].getsockname()[1]
            self._ready_evt.set()
            table = asyncio.create_task(self._table_task())
            while not self._stop:
                await asyncio.sleep(0.1)
            table.cancel()
            for p in list(self.players.values()):
                self._send(p, {"type": "bye", "reason": "server closed"})
            await asyncio.sleep(0.05)
        if self._prefetch is not None:
            self._prefetch.cancel()
        if self._client is not None:
            self._client.close()
        if self.game is not None:
            self.game.close()

    # ------------------------------------------------------------------ connections
    async def _handler(self, ws: Any) -> None:
        from websockets.exceptions import ConnectionClosed
        player: Player | None = None
        writer: asyncio.Task[None] | None = None
        out: asyncio.Queue[str | None] = asyncio.Queue()
        try:
            try:
                m = decode(await asyncio.wait_for(ws.recv(), 10))
                if m["type"] != "hello":
                    raise ProtocolError("first message must be hello")
                player = self._hello(m, ws, out)
            except ProtocolError as e:
                await ws.send(encode({"type": "error", "code": "refused", "msg": str(e)}))
                await ws.close(1008, str(e)[:100])
                return
            except (asyncio.TimeoutError, ConnectionClosed):
                return
            writer = asyncio.create_task(self._writer(ws, out))
            self._after_hello(player)
            async for raw in ws:
                try:
                    self._dispatch(player, decode(raw))
                except ProtocolError as e:
                    self._send(player, {"type": "error", "code": "bad_request", "msg": str(e)})
        except ConnectionClosed:
            pass
        finally:
            if player is not None and player.out is out:
                self._disconnected(player)
            if writer is not None:
                out.put_nowait(None)
                try:
                    await asyncio.wait_for(writer, 2)
                except (asyncio.TimeoutError, asyncio.CancelledError, Exception):  # noqa: BLE001
                    writer.cancel()

    @staticmethod
    async def _writer(ws: Any, out: "asyncio.Queue[str | None]") -> None:
        try:
            while (s := await out.get()) is not None:
                await ws.send(s)
        except Exception:  # noqa: BLE001 - connection gone
            pass
        finally:
            try:
                await ws.close()
            except Exception:  # noqa: BLE001
                pass

    def _hello(self, m: dict[str, Any], ws: Any, out: "asyncio.Queue[str | None]") -> Player:
        if m.get("proto") != PROTO:
            raise ProtocolError(f"protocol mismatch: server speaks proto {PROTO}")
        if self.cfg.code and not hmac.compare_digest(str(m.get("code", "")).upper().encode(),
                                                     self.cfg.code.upper().encode()):
            raise ProtocolError("wrong join code")
        name = clean_name(m.get("name"))
        key = name.lower()
        is_host = bool(m.get("host_secret")) and hmac.compare_digest(str(m["host_secret"]), self.host_secret)
        old = self.players.get(key)
        if old is not None:
            if not (m.get("token") and hmac.compare_digest(str(m["token"]), old.token)):
                raise ProtocolError("name already taken (rejoin needs your token)")
            if old.out is not None:  # take over a stale connection
                old.out.put_nowait(None)
            old.out, old.ws, old.disc_at = out, ws, None
            old.ready = False
            old.is_host = old.is_host or is_host
            return old
        if m.get("token"):
            raise ProtocolError("unknown token (seat released)")
        if key in {x.lower() for x in (self.game.names if self.game else [])}:
            raise ProtocolError("name collides with a bot")
        seat = self._pick_seat(m.get("seat"))
        p = Player(name=name, token=secrets.token_urlsafe(16), seat=seat, is_host=is_host, out=out, ws=ws,
                   pending=self.phase != "lobby")
        self.players[key] = p
        return p

    def _pick_seat(self, want: Any) -> int:
        taken = {p.seat for p in self.players.values()}
        # open seats first, then bot seats (a person displaces the bot); closed seats are never offered
        free = [s for s in range(self.n) if s not in taken and self.kinds[s] != "closed"]
        free.sort(key=lambda s: self.kinds[s] != "open")
        if isinstance(want, int) and want in free:
            return want
        if not free:
            raise ProtocolError("table is full")
        return free[0]

    def _after_hello(self, p: Player) -> None:
        self.log(f"{p.name} joined seat {p.seat + 1}{' (host)' if p.is_host else ''}")
        self._send(p, {"type": "welcome", "proto": PROTO, "you": p.seat, "name": p.name, "token": p.token,
                       "host": p.is_host, "phase": self.phase, "table": self.table_info(),
                       "lobby": self._lobby(), "pending": p.pending})
        self._broadcast_lobby()
        if self.phase != "lobby":
            self._send(p, {"type": "started"})
            self._resync(p)
        self._wake_table()

    def table_info(self) -> dict[str, Any]:
        s = self.cfg.settings
        return {"mode": "hu" if self.n == 2 else "6max", "n": self.n, "stack": s.stack, "bb": s.bb, "speed": s.speed,
                "timer_s": self.cfg.timer_s, "rules": s.rules.engine_kwargs(s.bb),
                "styles": list(self.styles), "solver": self.solver_on}

    def _disconnected(self, p: Player) -> None:
        p.out = p.ws = None
        p.disc_at = time.monotonic()
        if self.players.get(p.name.lower()) is p and not p.left:
            self._broadcast_lobby()
            self._notice(f"{p.name} disconnected")
        self._wake_table()

    # ------------------------------------------------------------------ sending
    def _send(self, p: Player, msg: dict[str, Any]) -> None:
        if p.out is not None:
            p.out.put_nowait(encode(msg))

    def _seated(self) -> list[Player]:
        return [p for p in self.players.values() if not p.pending and not p.left]

    def _broadcast(self, msg: dict[str, Any], include_pending: bool = False) -> None:
        for p in self.players.values():
            if include_pending or not p.pending:
                self._send(p, msg)

    def _notice(self, text: str) -> None:
        self._broadcast({"type": "notice", "text": text}, include_pending=True)

    def _lobby(self) -> dict[str, Any]:
        by_seat = {p.seat: p for p in self.players.values() if not p.left}
        seats = []
        for i in range(self.n):
            p = by_seat.get(i)
            if p is not None:
                seats.append({"seat": i, "kind": "human", "name": p.name, "connected": p.connected,
                              "sitting_out": p.sitting_out, "host": p.is_host, "pending": p.pending,
                              "config": self.kinds[i]})
            elif self.kinds[i] == "bot":
                held = self.bots.get(i)
                seats.append({"seat": i, "kind": "bot", "name": held[1].profile.name if held else self.styles[i],
                              "style": self.styles[i]})
            else:
                seats.append({"seat": i, "kind": self.kinds[i], "name": "", "style": self.styles[i]})
        return {"phase": self.phase, "n": self.n, "seats": seats, "code_required": bool(self.cfg.code),
                "solver": self.solver_on, "solver_available": solver_available(self.cfg.settings.solver_path or None),
                "perf": self.cfg.settings.perf}

    def _broadcast_lobby(self) -> None:
        self._broadcast({"type": "lobby", **self._lobby()}, include_pending=True)

    def _wake_table(self) -> None:
        if self._wake is not None:
            self._wake.set()

    # ------------------------------------------------------------------ client messages
    def _dispatch(self, p: Player, m: dict[str, Any]) -> None:
        t = m["type"]
        if t == "ping":
            self._send(p, {"type": "pong"})
        elif t == "chat":
            text = clean_text(m.get("text"))
            if text:
                self._broadcast({"type": "chat", "name": p.name, "text": text}, include_pending=True)
        elif t == "sit":
            self._sit(p, m.get("seat"))
        elif t == "start":
            if not p.is_host:
                raise ProtocolError("only the host can start")
            if not self.start_game():
                raise ProtocolError("cannot start")
        elif t == "bot_style":
            self._host_only(p)
            self._cfg_seat(m.get("seat"), None, m.get("style") if isinstance(m.get("style"), str) else "")  # type: ignore[arg-type]
        elif t == "seat_config":
            self._host_only(p)
            st = m.get("style")
            self._cfg_seat(m.get("seat"), m.get("kind") if isinstance(m.get("kind"), str) else "",  # type: ignore[arg-type]
                           st if isinstance(st, str) else None)
        elif t == "seat_count":
            self._host_only(p)
            self._set_count(m.get("n"))  # type: ignore[arg-type]
        elif t == "solver":
            self._host_only(p)
            self._set_solver(bool(m.get("on")))
        elif t == "kick":
            if not p.is_host:
                raise ProtocolError("only the host can kick")
            self._kick(str(m.get("name", "")))
        elif t == "sit_out":
            p.sitting_out = True
            self._resolve_auto(p)
            self._broadcast_lobby()
        elif t == "sit_in":
            p.sitting_out, p.timeouts = False, 0
            self._broadcast_lobby()
            self._wake_table()
        elif t == "leave":
            self._leave(p)
        elif t == "next_hand":
            p.ready = True
            self._wake_table()
        elif t == "act":
            self._act(p, parse_action(m.get("action")))
        else:
            raise ProtocolError(f"unknown message type {t!r}")

    def _sit(self, p: Player, seat: Any) -> None:
        if self.phase != "lobby":
            raise ProtocolError("seats are fixed once the game has started")
        if not isinstance(seat, int) or not 0 <= seat < self.n:
            raise ProtocolError("bad seat")
        if any(q.seat == seat and q is not p for q in self.players.values()):
            raise ProtocolError("seat taken")
        if self.kinds[seat] == "closed":
            raise ProtocolError("seat closed")
        p.seat = seat
        self._broadcast_lobby()

    @staticmethod
    def _host_only(p: Player) -> None:
        if not p.is_host:
            raise ProtocolError("only the host can change the table")

    def _kick(self, name: str) -> None:
        p = self.players.get(name.lower())
        if p is not None:
            self._send(p, {"type": "bye", "reason": "kicked by host"})
            self._leave(p)

    def _leave(self, p: Player) -> None:
        if self.phase == "lobby":
            self.players.pop(p.name.lower(), None)
        else:
            p.left = True
            self._resolve_auto(p)
        self._send(p, {"type": "bye", "reason": "left"})
        if p.out is not None:
            p.out.put_nowait(None)
        self._broadcast_lobby()
        self._wake_table()

    def _act(self, p: Player, a: dict[str, Any]) -> None:
        g = self.game
        if g is None or p.fut is None or p.fut.done() or g.engine is None or g.engine.to_act != self._eseat(p):
            raise ProtocolError("not your turn")
        if not is_legal(g.engine.legal(), a):
            self._send(p, {"type": "error", "code": "illegal", "msg": "illegal action"})
            self._send_turn(p)
            return
        p.fut.set_result(Action(a["kind"], a["amount"]))

    def _resolve_auto(self, p: Player) -> None:
        """Player is out/left while on the clock: act for them now."""
        if p.fut is not None and not p.fut.done() and self.game and self.game.engine:
            p.fut.set_result(self._auto_action(self.game.engine.legal()))

    @staticmethod
    def _auto_action(lg: Legal) -> Action:
        return Action("check") if lg.can_check else Action("fold")

    # ------------------------------------------------------------------ table loop
    def _begin(self) -> None:
        if self.phase != "lobby":
            return
        if len(self._dealable()) < 2:
            self._notice("need at least 2 players or bots to start")
            return
        s = self.cfg.settings
        self.game = NetGame(2, [None, None], stack=s.stack, seed=self.seed, save_dir=self.cfg.save_dir, bb=s.bb,
                            store=None, rules=s.rules, bot_rebuy_pct=s.bot_rebuy_pct,
                            hero_rebuy_pct=s.hero_rebuy_pct, hero_rebuy="auto")
        self.phase = "playing"
        self.log("game started")
        self._broadcast({"type": "started"})
        self._broadcast_lobby()
        assert self._start_evt is not None
        self._start_evt.set()

    def _shared_client(self) -> Any:
        """One SolverClient for every server bot (created on first use)."""
        if self._client is None:
            from tinyfelt.perf import get_perf
            from tinyfelt.solver.client import SolverClient
            s = self.cfg.settings
            pf = get_perf(s.perf)
            self._client = SolverClient(binary=s.solver_path or None, threads=pf.solver_threads,
                                        max_mb=pf.cache_max_mb)
        return self._client

    def _sync_bots(self, hu: bool) -> None:
        """Build / rebuild the bot of every bot seat (new seat, new difficulty, solver toggled, heads-up changed)."""
        s = self.cfg.settings
        solver = self.solver_on
        client = self._shared_client() if solver else None
        humans = {p.seat for p in self.players.values() if not p.pending and not p.left}
        for seat in list(self.bots):
            if seat >= self.n or seat in humans or self.kinds[seat] != "bot":
                del self.bots[seat]
        for seat in range(self.n):
            if seat in humans or self.kinds[seat] != "bot":
                continue
            key = (self.styles[seat], solver, hu)
            if seat in self.bots and self.bots[seat][0] == key:
                continue
            self._bot_gen += 1
            b = make_bot(self.styles[seat], self.seed * 31 + seat + self._bot_gen, solver, client, s.perf, flop=hu)
            b.reseed(self.seed * 1009 + seat + self._bot_gen)
            self.bots[seat] = (key, b)
        g = self.game
        assert g is not None
        if self._prefetch is not None:
            self._prefetch.cancel()
        self._prefetch = None
        g.on_step = None
        if client is not None:
            from tinyfelt.perf import get_perf
            if get_perf(s.perf).name != "low":  # think-time solving, as in local play
                from tinyfelt.solver.think import Prefetcher
                self._prefetch = Prefetcher(client, lambda: {k: b for k, b in enumerate(g.seats) if b})
                g.on_step = self._prefetch.on_step

    def _prepare_hand(self) -> bool:
        """Between hands: seat everyone, build the bots, point the game at the occupied seats. False = <2 seated."""
        g = self.game
        assert g is not None
        self._housekeeping()
        act = self._dealable()
        if len(act) < 2:
            return False
        self._sync_bots(len(act) == 2)
        by_seat = {p.seat: p for p in self.players.values() if not p.pending and not p.left}
        occ = {s: (f"h:{by_seat[s].name}" if s in by_seat else "b") for s in act}
        for s in range(self.n):
            if s not in occ:
                self._occ.pop(s, None)
        for s, o in occ.items():  # a new occupant starts with a full stack
            if self._occ.get(s) != o:
                self.tstacks[s] = self.cfg.settings.stack
            self._occ[s] = o
        g.n = len(act)
        g.seats = [None if s in by_seat else self.bots[s][1] for s in act]
        g.stacks = [self.tstacks[s] for s in act]
        g.human_names = {k: by_seat[s].name for k, s in enumerate(act) if s in by_seat}
        nxt = next((s for s in act if s > self.tbutton), act[0])   # button moves to the next occupied seat
        g.button = (act.index(nxt) - 1) % len(act)
        self.active = act
        return True

    def _deal(self) -> list[dict[str, Any]]:
        g = self.game
        assert g is not None
        evs = event_dicts(g.start_hand())
        for k, s in enumerate(self.active):  # rebuys happen inside start_hand
            self.tstacks[s] = g.stacks[k]
        self.tbutton = self.active[g.button]
        return evs

    def _eseat(self, p: Player) -> int | None:
        """The engine seat a person plays this hand (None: not dealt in)."""
        return self.active.index(p.seat) if p.seat in self.active else None

    async def _table_task(self) -> None:
        assert self._start_evt is not None
        await self._start_evt.wait()
        while not self._stop:
            self._housekeeping()
            if len(self._dealable()) < 2:
                if not self._waiting_said:
                    self._waiting_said = True
                    self._notice("waiting for more players (at least 2 seats are needed)")
                await self._sleep_wake(0.5)
                continue
            self._waiting_said = False
            await self._wait_ready()
            if self._stop:
                return
            await self._play_hand()

    async def _sleep_wake(self, t: float) -> None:
        assert self._wake is not None
        self._wake.clear()
        try:
            await asyncio.wait_for(self._wake.wait(), t)
        except asyncio.TimeoutError:
            pass

    async def _wait_ready(self) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.cfg.next_hand_s
        while not self._stop:
            self._housekeeping()
            active = [p for p in self._seated() if p.connected and not p.sitting_out]
            if not active:  # nobody to deal to: idle (held seats expire in housekeeping)
                deadline = loop.time() + self.cfg.next_hand_s
            elif all(p.ready for p in active) or loop.time() >= deadline:
                break
            await self._sleep_wake(0.25)
        for p in self.players.values():
            p.ready = False

    def _housekeeping(self) -> None:
        """Between hands: release expired/left seats (back to their configured kind), seat mid-game joiners."""
        g = self.game
        assert g is not None
        now = time.monotonic()
        changed = False
        for key, p in list(self.players.items()):
            expired = not p.connected and p.disc_at is not None and now - p.disc_at > self.cfg.hold_s
            if (p.left or expired) and not p.pending:
                del self.players[key]
                changed = True
                self._notice(f"{p.name} left the table" if p.left else f"{p.name}'s seat was released")
            elif p.pending and not (p.left or expired):
                p.pending = False
                changed = True
                self._notice(f"{p.name} joined")
                self._send(p, {"type": "notice", "text": "you are seated from the next hand"})
            elif p.pending:
                del self.players[key]
        if changed:
            self._broadcast_lobby()

    def _delay(self, factor: float) -> float:
        g = self.game
        assert g is not None and g.engine is not None
        if not any(g.seats[s] is None and s not in g.engine.folded for s in range(g.n)):
            return 0.0  # every human is out of the hand: fast-forward
        return self.cfg.settings.delay * factor

    async def _play_hand(self) -> None:
        g = self.game
        assert g is not None
        loop = asyncio.get_running_loop()
        if not self._prepare_hand():
            return
        evs = self._deal()
        self._events = list(evs)
        self._last_net = None
        for p in self._seated():
            self._send(p, self._hand_msg(p, evs))
        eng = g.engine
        assert eng is not None
        while not eng.is_over and not self._stop:
            seat = eng.to_act
            if g.seats[seat] is not None:
                self._broadcast({"type": "thinking", "seat": seat})
                if (d := self._delay(1.0)) > 0:
                    await asyncio.sleep(d)
                new = await loop.run_in_executor(None, bot_step, g)  # solver bots may think for seconds
                self._broadcast({"type": "thinking", "seat": None})
                await self._publish(event_dicts(new))
            else:
                p = next(q for q in self.players.values() if q.seat == self.active[seat] and not q.pending)
                act = await self._human_decision(p)
                await self._publish(event_dicts(human_step(g, act)))
        if self._stop:
            return
        h = g.last_history
        assert h is not None
        end = next(e for e in reversed(h["events"]) if e["type"] == "HandEnded")
        self._last_net = {str(s): end["final_stacks"][s] - h["config"]["stacks"][s] for s in range(g.n)}
        self.hands_played += 1
        self._broadcast({"type": "hand_over", "net": self._last_net,
                         "stacks": [int(x) for x in end["final_stacks"]]})

    def _filtered(self, evs: list[dict[str, Any]], seat: int | None) -> list[dict[str, Any]]:
        hn = self.game.hand_no if self.game else 0
        return [scrub_event(f, hn) for e in evs if (f := filter_event(e, -1 if seat is None else seat)) is not None]

    def _hand_msg(self, p: Player, evs: list[dict[str, Any]], resync: bool = False) -> dict[str, Any]:
        """hand_started for one person. Seats inside a hand are engine seats (0..m-1, only occupied seats are
        dealt); `you` is this person's, `seat_map` maps them to lobby (table) seats."""
        g = self.game
        assert g is not None
        es = self._eseat(p)
        m: dict[str, Any] = {"type": "hand_started", "hand_no": g.hand_no, "names": g.names, "you": es,
                             "n": len(self.active), "seat_map": list(self.active),
                             "events": self._filtered(evs, es)}
        if resync:
            m["resync"] = True
        return m

    async def _publish(self, evs: list[dict[str, Any]]) -> None:
        for i, e in enumerate(evs):
            if i and e["type"] in ("StreetDealt", "Showdown") and (d := self._delay(0.8)) > 0:
                await asyncio.sleep(d)
            self._events.append(e)
            for p in self._seated():
                es = self._eseat(p)
                f = filter_event(e, -1 if es is None else es)
                if f is not None:
                    self._send(p, {"type": "event", "event": f})

    def _send_turn(self, p: Player) -> None:
        g = self.game
        assert g is not None and g.engine is not None
        remaining = max(0.0, p.deadline - asyncio.get_running_loop().time())
        self._send(p, {"type": "turn", "seat": self._eseat(p), "legal": asdict(g.engine.legal()),
                       "timer": round(remaining, 1)})

    async def _human_decision(self, p: Player) -> Action:
        g = self.game
        assert g is not None and g.engine is not None
        loop = asyncio.get_running_loop()
        lg = g.engine.legal()
        if p.sitting_out or p.left:
            return self._auto_action(lg)
        secs = self.cfg.timer_s if p.connected else min(self.cfg.timer_s, self.cfg.dc_timer_s)
        p.deadline = loop.time() + secs
        p.fut = loop.create_future()
        self._send_turn(p)
        self._broadcast({"type": "timer", "seat": self._eseat(p), "seconds": round(secs, 1)})
        try:
            while not p.fut.done():
                if p.sitting_out or p.left:
                    break
                if not p.connected:
                    p.deadline = min(p.deadline, loop.time() + self.cfg.dc_timer_s)
                if loop.time() >= p.deadline:
                    break
                await asyncio.wait({p.fut}, timeout=min(0.2, max(0.01, p.deadline - loop.time())))
            if p.fut.done():
                act = p.fut.result()
                p.timeouts = 0
                return act
            p.timeouts += 1
            self._notice(f"{p.name} timed out")
            if p.timeouts >= self.cfg.max_timeouts:
                p.sitting_out = True
                self._broadcast_lobby()
            return self._auto_action(lg)
        finally:
            p.fut = None

    def _resync(self, p: Player) -> None:
        """Bring a (re)connected player up to date: hand so far + whose turn it is."""
        g = self.game
        if g is None or g.engine is None or not self._events or p.pending:
            return
        self._send(p, self._hand_msg(p, self._events, resync=True))
        if g.engine.is_over:
            if self._last_net is not None:
                self._send(p, {"type": "hand_over", "net": self._last_net})
        elif p.fut is not None and not p.fut.done():
            self._send_turn(p)
