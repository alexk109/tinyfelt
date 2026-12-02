"""LAN lobby UI: connect/host forms, the seat lobby, a one-line chat prompt, and `LanApp` (join straight into it).

Same skeleton as the home menu (style mark on top, one quiet footer); seats that are people show their own name and
no difficulty word, bots show a first name plus one. Colours come from theme tokens only (`th.X`, `$t-*` in CSS)."""
from __future__ import annotations

import threading
from typing import Any

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen, Screen
from textual.widgets import Input, Static

from .app import PokerApp, TableScreen
from .driver import STYLES
from .logos import logo_mark
from .ui import STYLE_LABELS, chat_line, display_name, keys_line, style_label
from . import theme as th


class LanForm(ModalScreen["dict[str, str] | None"]):
    """Small form: one Input per field (label, key, default). Enter on the last field submits, Esc cancels."""
    # $t-* variables come from the app, so the form follows live style switching
    DEFAULT_CSS = """
    LanForm { align: center middle; background: $t-bg 70%; }
    #lan-form { width: 56; height: auto; background: $t-panel; padding: 1 3; }
    #lan-form Input { background: $t-panel; color: $t-text; border: none; border-bottom: solid $t-line; padding: 0;
                      height: 2; }
    #lan-form Input:focus { border-bottom: solid $t-accent; }
    #lan-err { color: $t-bad; height: auto; }
    .lan-label { margin-top: 1; }
    """
    BINDINGS = [Binding("escape", "cancel", show=False)]

    def __init__(self, title: str, fields: list[tuple[str, str, str]], error: str = "") -> None:
        super().__init__()
        self.title_, self.fields, self.error = title, fields, error

    def compose(self) -> ComposeResult:
        with Vertical(id="lan-form"):
            yield Static(Text(self.title_, style=f"bold {th.ACCENT}"))
            for label, key, default in self.fields:
                yield Static(Text(label, style=th.DIM), classes="lan-label")
                yield Input(value=default, id=f"f-{key}", classes="lan-in")
            yield Static(Text(self.error, style=th.BAD), id="lan-err")
            yield Static(keys_line(("tab", "next field"), ("enter", "confirm"), ("esc", "cancel")), classes="lan-label")

    def on_mount(self) -> None:
        self.query(Input).first().focus()

    def on_input_submitted(self, ev: Input.Submitted) -> None:
        ins = list(self.query(Input))
        i = ins.index(ev.input)
        if i + 1 < len(ins):
            ins[i + 1].focus()
        else:
            self.dismiss({key: self.query_one(f"#f-{key}", Input).value.strip() for _, key, _ in self.fields})

    def action_cancel(self) -> None:
        self.dismiss(None)


class ChatPrompt(ModalScreen["str | None"]):
    DEFAULT_CSS = """
    ChatPrompt { align: center bottom; background: $t-bg 40%; }
    #chat-in { width: 70; margin-bottom: 2; background: $t-panel; color: $t-text; border: none;
               border-bottom: solid $t-accent; }
    """
    BINDINGS = [Binding("escape", "cancel", show=False)]

    def compose(self) -> ComposeResult:
        yield Input(placeholder="Say something to the table: enter sends, esc cancels", id="chat-in", max_length=200)

    def on_mount(self) -> None:
        self.query_one(Input).focus()

    def on_input_submitted(self, ev: Input.Submitted) -> None:
        self.dismiss(ev.value.strip() or None)

    def action_cancel(self) -> None:
        self.dismiss(None)


def seat_row(s: dict[str, Any], c: Any, cursor: int) -> Text:
    """One seat line: a person (own name, no difficulty word), a bot (first name + level), open or closed."""
    i = s["seat"]
    out = Text()
    out.append("❯ " if i == cursor else "  ", style=th.ACCENT)
    out.append(f"Seat {i + 1}   ", style=th.DIM)
    kind = s["kind"]
    if kind == "human":
        you = i == c.me
        out.append((s["name"] + ("  (you)" if you else "")).ljust(24), style=f"bold {th.ACCENT}" if you else th.TEXT)
        if s.get("host"):
            out.append("host  ", style=th.ACCENT2)
        if not s.get("connected", True):
            out.append("not connected", style=th.BAD)
        elif s.get("pending"):
            out.append("joins next hand", style=th.DIM)
        elif s.get("sitting_out"):
            out.append("sitting out", style=th.DIM)
        else:
            out.append("ready", style=th.GOOD)
    elif kind == "open":
        out.append("Open".ljust(24), style=th.DIM)
        out.append("waiting for a player", style=th.DIM)
    elif kind == "closed":
        out.append("Closed".ljust(24), style=th.DIM)
    else:
        raw = str(s.get("style") or s.get("name") or "")
        out.append(display_name(raw, i).ljust(24) if raw.lower() in STYLE_LABELS else raw.ljust(24), style=th.TEXT)
        out.append(f"{style_label(raw)} bot" if raw else "bot", style=th.DIM)
    return out


def solver_line(lobby: dict[str, Any]) -> Text:
    if not lobby.get("solver_available"):
        return Text("Bots play by feel (the solver is not installed on the host).", style=th.DIM)
    on = lobby.get("solver")
    return Text("Bots use the solver heads-up on the flop, turn and river." if on
                else "Bots play by feel (solver off).", style=th.DIM)


class SeatControls:
    """Host seat actions shared by the lobby and the in-game table setup. Everything applies from the next hand."""
    cursor: int

    @property
    def ctl(self) -> Any:
        return self.app.controller  # type: ignore[attr-defined]

    def _seat(self) -> dict[str, Any] | None:
        seats = self.ctl.lobby.get("seats", [])
        return seats[self.cursor] if 0 <= self.cursor < len(seats) else None

    def action_move(self, d: int) -> None:
        self.cursor = (self.cursor + d) % max(1, len(self.ctl.lobby.get("seats", [])) or 1)
        self._draw()  # type: ignore[attr-defined]

    def action_bot_toggle(self) -> None:
        s = self._seat()
        if self.ctl.is_host and s and s["kind"] != "human":
            self.ctl.set_seat(self.cursor, "open" if s["kind"] == "bot" else "bot")

    def action_close(self) -> None:
        s = self._seat()
        if self.ctl.is_host and s and s["kind"] in ("open", "closed", "bot"):
            self.ctl.set_seat(self.cursor, "open" if s["kind"] == "closed" else "closed")

    def action_bot(self) -> None:
        s = self._seat()
        if self.ctl.is_host and s and s["kind"] == "bot":
            cur = s.get("style")
            nxt = STYLES[(STYLES.index(cur) + 1) % len(STYLES)] if cur in STYLES else STYLES[0]
            self.ctl.set_bot_style(self.cursor, nxt)

    def action_kick(self) -> None:
        s = self._seat()
        if self.ctl.is_host and s and s["kind"] == "human" and self.cursor != self.ctl.me:
            self.ctl.kick(s["name"])

    def action_solver(self) -> None:
        lb = self.ctl.lobby
        if self.ctl.is_host and lb.get("solver_available"):
            self.ctl.set_solver(not lb.get("solver"))


class LobbyScreen(SeatControls, Screen):
    """Seats, who is connected, bots; host presses `s` to start. Enter on a seat sits there."""
    AUTO_FOCUS = ""
    BINDINGS = [
        Binding("up", "move(-1)", show=False), Binding("down", "move(1)", show=False),
        Binding("k", "move(-1)", show=False), Binding("j", "move(1)", show=False),
        Binding("enter", "sit", "sit here"), Binding("s", "start", "start"),
        Binding("a", "bot_toggle", "bot on/off"), Binding("b", "bot", "bot level"),
        Binding("c", "close", "open/close"), Binding("x", "kick", "kick", show=False),
        Binding("v", "solver", "solver", show=False),
        Binding("plus", "seats(1)", show=False), Binding("equals_sign", "seats(1)", show=False),
        Binding("minus", "seats(-1)", show=False),
        Binding("slash", "chat", show=False), Binding("escape", "leave", show=False),
    ]
    HOST_ONLY = ("start", "bot", "bot_toggle", "close", "kick", "solver", "seats")
    DEFAULT_CSS = """
    LobbyScreen { align: center middle; }
    #lobby { width: 64; height: auto; }
    #lobby > Static { width: auto; height: auto; }
    #lobby-title { margin-bottom: 1; }
    """

    def __init__(self) -> None:
        super().__init__()
        self.cursor = 0
        self.chat_lines: list[Text] = []
        self.status = ""

    def compose(self) -> ComposeResult:
        from textual.widgets import Footer
        with Vertical(id="lobby"):
            yield Static(id="lobby-title")
            yield Static(id="lobby-join")
            yield Static(id="lobby-seats")
            yield Static(id="lobby-chat")
        yield Footer()

    def on_mount(self) -> None:
        self._cb = lambda m: self.app.call_from_thread(self._on_msg, m)
        self.ctl.subscribe(self._cb)
        self.cursor = self.ctl.me
        if self.ctl.phase != "lobby":
            self.app.switch_screen(TableScreen())
            return
        self._draw()

    def on_unmount(self) -> None:
        unsub = getattr(self.ctl, "unsubscribe", None)
        if unsub:
            unsub(self._cb)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Host-only keys disappear from the footer (and do nothing) for guests."""
        if action in self.HOST_ONLY and not getattr(self.ctl, "is_host", False):
            return False
        return True

    def restyle(self) -> None:
        self._draw()

    def _on_msg(self, m: dict[str, Any]) -> None:
        t = m["type"]
        if t == "started":
            self.app.switch_screen(TableScreen())
            return
        if t == "chat":
            self.chat_lines = (self.chat_lines + [chat_line(m["name"], m["text"])])[-6:]
        elif t in ("bye", "disconnected"):
            self.status = f"Disconnected: {m.get('reason', '') or 'the host closed the table'}"
        self._draw()

    def _draw(self) -> None:
        c = self.ctl
        self.query_one("#lobby-title", Static).update(
            logo_mark() + Text("   LAN table", style=f"bold {th.TEXT}"))
        info = getattr(c, "join_info", "") or f"{c.host}:{c.port}"
        self.query_one("#lobby-join", Static).update(Text.assemble(
            ("Friends join with\n", th.DIM), (info + "\n", th.ACCENT)))
        out = Text("\n")
        for s in c.lobby.get("seats", []):
            out.append_text(seat_row(s, c, self.cursor))
            out.append("\n")
        out.append("\n")
        out.append_text(solver_line(c.lobby))
        out.append("\n")
        if c.is_host:
            out.append_text(keys_line(("+ -", "seats"), ("v", "solver bots"), ("x", "kick"), ("/", "chat"),
                                      ("esc", "leave")))
            out.append("\n")
            out.append("During the game, press o for table setup.\n", style=th.DIM)
        else:
            out.append("Waiting for the host to start.\n", style=th.DIM)
        if self.status:
            out.append(f"{self.status}\n", style=th.BAD)
        self.query_one("#lobby-seats", Static).update(out)
        chat = Text()
        if self.chat_lines:
            chat.append("Chat\n", style=f"bold {th.DIM}")
        for ln in self.chat_lines:
            chat.append_text(ln)
            chat.append("\n")
        self.query_one("#lobby-chat", Static).update(chat)

    def action_sit(self) -> None:
        self.ctl.sit(self.cursor)

    def action_start(self) -> None:
        if self.ctl.is_host:
            self.ctl.start()

    def action_seats(self, d: int) -> None:
        if self.ctl.is_host:
            self.ctl.set_seat_count(self.ctl.lobby.get("n", 6) + d)

    def action_chat(self) -> None:
        ask_chat(self.app)

    def action_leave(self) -> None:
        leave_lan(self.app)


class SeatsScreen(SeatControls, ModalScreen[None]):
    """Host-only table setup during a game: bots on/off, levels, open/close seats, kick. Applies from the next hand."""
    BINDINGS = [
        Binding("up", "move(-1)", show=False), Binding("down", "move(1)", show=False),
        Binding("k", "move(-1)", show=False), Binding("j", "move(1)", show=False),
        Binding("a", "bot_toggle", "bot on/off"), Binding("b", "bot", "bot level"),
        Binding("c", "close", "open/close"), Binding("v", "solver", "solver", show=False),
        Binding("x", "kick", "kick", show=False), Binding("escape", "done", "back"),
    ]
    DEFAULT_CSS = """
    SeatsScreen { align: center middle; background: $t-bg 70%; }
    #seats-box { width: 64; height: auto; background: $t-panel; padding: 1 3; }
    """

    def __init__(self) -> None:
        super().__init__()
        self.cursor = 0

    def compose(self) -> ComposeResult:
        from textual.widgets import Footer
        with Vertical(id="seats-box"):
            yield Static(id="seats-body")
        yield Footer()

    def on_mount(self) -> None:
        self._cb = lambda m: self.app.call_from_thread(self._draw) if m["type"] == "lobby" else None
        self.ctl.subscribe(self._cb)
        self.cursor = self.ctl.me
        self._draw()

    def on_unmount(self) -> None:
        unsub = getattr(self.ctl, "unsubscribe", None)
        if unsub:
            unsub(self._cb)

    def _draw(self) -> None:
        c = self.ctl
        out = Text("Table setup\n", style=f"bold {th.ACCENT}")
        out.append("Changes apply from the next hand.\n\n", style=th.DIM)
        for s in c.lobby.get("seats", []):
            out.append_text(seat_row(s, c, self.cursor))
            out.append("\n")
        out.append("\n")
        out.append_text(solver_line(c.lobby))
        out.append("\n")
        out.append_text(keys_line(("v", "solver bots"), ("x", "kick"), ("esc", "back")))
        self.query_one("#seats-body", Static).update(out)

    def restyle(self) -> None:
        self._draw()

    def action_done(self) -> None:
        self.dismiss(None)


def ask_chat(app: Any) -> None:
    def done(text: str | None) -> None:
        if text and hasattr(app.controller, "chat"):
            app.controller.chat(text)
    app.push_screen(ChatPrompt(), done)


def leave_lan(app: Any) -> None:
    """Drop the LAN connection; restore a local table controller (menu flow) or exit (`tinyfelt join`)."""
    app.controller.close()
    if isinstance(app, LanApp):
        app.exit()
        return
    from .controller import LocalController
    app.controller = LocalController(app.settings, *app._ctl_args)
    app.solver_ok = bool(app.controller.capabilities()["solver"])
    app.pop_screen()


class LanApp(PokerApp):
    """`tinyfelt join` / `tinyfelt host --play`: start in the lobby with an already-connected RemoteController."""

    def first_screen(self) -> Screen:
        self.controller.subscribe(lambda m: self.call_from_thread(self._lan_event, m)
                                  if m["type"] == "disconnected" else None)
        return LobbyScreen()

    def _lan_event(self, m: dict[str, Any]) -> None:
        self.notify(f"LAN: {m.get('reason') or 'disconnected'}", severity="error", timeout=8)


# ---------------------------------------------------------------- menu entry points
def open_lan(app: PokerApp, kind: str) -> None:
    """Menu hook: "host" or "join" -> form -> connect -> lobby."""
    from tinyfelt.config import load_config
    cfg = load_config(create=False)
    name0 = cfg.lan_name or "player"
    if kind == "host":
        from tinyfelt.net.server import new_code
        fields = [("Your name", "name", name0), ("Seats (2-6)", "seats", "2" if app.settings.mode == "hu" else "6"),
                  ("Join code (friends type this)", "code", new_code()), ("Port", "port", str(cfg.lan_port))]
        title = "Host a LAN game"
    else:
        fields = [("Host address (ip, or ip:port)", "addr", ""), ("Your name", "name", name0),
                  ("Join code (from the host)", "code", "")]
        title = "Join a LAN game"

    def ask(err: str = "") -> None:
        def done(res: dict[str, str] | None) -> None:
            if res is None:
                return
            threading.Thread(target=_connect, args=(app, kind, res, ask), daemon=True).start()
        app.push_screen(LanForm(title, fields, err), done)
    ask()


def _connect(app: PokerApp, kind: str, res: dict[str, str], retry: Any) -> None:
    from tinyfelt.config import load_config, save_config_values, home_dir
    from tinyfelt.net.client import ConnectError, RemoteController
    from tinyfelt.net.server import NetServer, ServerConfig, lan_ip
    srv = None
    try:
        name = res["name"] or "player"
        if kind == "host":
            from dataclasses import replace
            seats = int(res["seats"] or 6)
            if not 2 <= seats <= 6:
                raise ValueError("Seats must be between 2 and 6")
            s = replace(app.settings, mode="hu" if seats == 2 else "6max")
            srv = NetServer(ServerConfig(settings=s, seats=seats, port=int(res["port"] or 7777), code=res["code"],
                                         timer_s=float(load_config(create=False).lan_timer_s),
                                         hold_s=60.0 * load_config(create=False).lan_hold_min))
            srv.start()
            ctl = RemoteController("127.0.0.1", srv.port, name, res["code"], host_secret=srv.host_secret)
            ctl.join_info = f"tinyfelt join {lan_ip()}:{srv.port} --code {res['code']}"  # type: ignore[attr-defined]
            ctl.on_close = srv.stop  # type: ignore[attr-defined]
        else:
            from tinyfelt.net.protocol import parse_host_port
            host, port = parse_host_port(res["addr"], load_config(create=False).lan_port)
            ctl = RemoteController(host, port, name, res["code"], token_file=home_dir() / "lan_tokens.json")
        ctl.connect()
    except (ConnectError, ValueError, RuntimeError, OSError) as e:
        if srv is not None:
            srv.stop()
        app.call_from_thread(retry, str(e))
        return
    save_config_values({"lan_name": name}) if app.persist else None
    app.call_from_thread(_enter_lobby, app, ctl)


def _enter_lobby(app: PokerApp, ctl: Any) -> None:
    old = app.controller
    app.controller = ctl
    app.solver_ok = bool(ctl.capabilities()["solver"])
    if app._own_ctl:
        old.close()
    app.push_screen(LobbyScreen())
