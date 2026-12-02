"""Textual app: table screen, action handling, bot worker."""
from __future__ import annotations

from typing import Any

from rich.text import Text
from types import SimpleNamespace
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen, Screen
from textual.widgets import Footer, Input, Static

from poker_trainer.engine.hand import Action
from poker_trainer.solver.client import SolverClient

from .controller import LocalController
from .driver import HERO, Settings
from .render import (ACCENT, DIM, cards_plain, describe_event, fmt_bb, hero_result, parse_bb, preset_sizes, table_state)
from .replay import HistoryScreen
from .session_review import SessionReviewScreen
from .settings import SettingsScreen
from .widgets import ActionBar, LogPanel, Preset, StatsTable, TableView

HELP = """\
[b #d97757]Poker Trainer[/]

[b]Acting[/]
  ← → ↑ ↓   move highlight        Enter   confirm
  f fold    c / x check or call   r raise (r again: custom amount)
  1-5       bet presets (⅓ ½ ¾ pot all-in; preflop 2.5x 3x 4x pot all-in)
  Enter / Space   next hand

[b]Screens[/]
  h  hand history → Enter to replay (← → step, v review hand)
  v  session review (EV loss, leaks)
  s  settings (bot styles, solver, delay)
  t  toggle stats panel      ?  this help      ctrl+q  quit

Amounts are in big blinds.  esc closes this screen."""


class HelpScreen(ModalScreen[None]):
    BINDINGS = [Binding("escape", "app.pop_screen", "Close"), Binding("question_mark", "app.pop_screen", "Close"),
                Binding("enter", "app.pop_screen", "Close")]

    def compose(self) -> ComposeResult:
        yield Static(HELP, id="help-box", classes="modal")


class TableScreen(Screen):
    AUTO_FOCUS = ""

    BINDINGS = [
        Binding("f", "fold", "fold"), Binding("c", "call", "check/call"), Binding("x", "call", "check", show=False),
        Binding("r", "raise_", "raise"),
        *[Binding(str(i), f"preset({i})", f"{i}", show=False) for i in range(1, 6)],
        Binding("left", "nav(-1,0)", show=False), Binding("right", "nav(1,0)", show=False),
        Binding("up", "nav(0,-1)", show=False), Binding("down", "nav(0,1)", show=False),
        Binding("enter", "confirm", "confirm", show=False), Binding("space", "confirm", show=False),
        Binding("escape", "close_input", show=False),
        Binding("h", "history", "history"), Binding("v", "session_review", "review"),
        Binding("s", "settings", "settings"), Binding("t", "toggle_stats", "stats"),
        Binding("question_mark", "help", "help"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.events: list[dict[str, Any]] = []
        self.thinking: int | None = None
        self.hero_turn = False
        self.can_next = False
        self.presets_all: list[Preset] = []
        self.legal: Any = None

    # ---------------------------------------------------------------- layout
    def compose(self) -> ComposeResult:
        yield Static(id="header")
        with Horizontal(id="main"):
            with Vertical(id="left"):
                yield TableView(id="table")
                yield ActionBar(id="actions")
                yield Input(placeholder="amount in bb, Enter to confirm, Esc to cancel", id="custom")
            with Vertical(id="sidebar"):
                yield LogPanel(id="log")
                yield StatsTable(id="stats")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#custom").display = False
        self.names: list[str] = []
        self.hand_no = 0
        self.ctl.subscribe(lambda m: self.app.call_from_thread(self._on_msg, m))
        self.start_hand()

    def _ui(self, fn, *a) -> None:
        try:
            self.app.call_from_thread(fn, *a)
        except Exception:  # app shutting down
            pass

    # ---------------------------------------------------------------- hand lifecycle
    @property
    def ctl(self):
        return self.app.controller

    def start_hand(self) -> None:
        self.can_next = False
        self.hero_turn = False
        self.ctl.next_hand()

    def _on_msg(self, m: dict[str, Any]) -> None:
        """Controller message (marshalled onto the UI thread)."""
        t = m["type"]
        if t == "hand_started":
            self._hand_started(m)
        elif t == "event":
            self._apply(m["event"])
        elif t == "thinking":
            self.thinking = m["seat"]
            self._redraw()
        elif t == "turn":
            self._turn_ready(m["legal"])
        elif t == "hand_over":
            self._hand_over(m)

    def _hand_started(self, m: dict[str, Any]) -> None:
        self.events = list(m["events"])
        self.names = m["names"]
        self.hand_no = m["hand_no"]
        self.thinking = None
        log = self.query_one("#log", LogPanel)
        log.clear()
        log.line(Text(f"Hand {self.hand_no}", style=f"bold {ACCENT}"))
        hole = next(e["cards"] for e in self.events if e["type"] == "HoleCardsDealt" and e["seat"] == HERO)
        pos = self.events[0]["seats"][HERO]["position"]
        log.line(Text.assemble("You hold ", cards_plain(hole), (f"  ({pos})", DIM)))
        self.query_one("#actions", ActionBar).reset()
        self.query_one("#custom").display = False
        self._redraw()

    def _redraw(self, message: str = "") -> None:
        st = table_state(self.events, hero=HERO, to_act=HERO if self.hero_turn else None)
        self.query_one("#table", TableView).show(st, message, self.thinking, st.to_act)
        self._header()

    def _header(self) -> None:
        net = sum(hero_result(h) for h in self.ctl.histories())
        t = Text.assemble(("✻ ", ACCENT), ("Poker Trainer", "bold"),
                          (f"   hand {self.hand_no}  ·  you {fmt_bb(net, 100, signed=True)}bb", DIM))
        self.query_one("#header", Static).update(t)

    def _apply(self, e: dict[str, Any]) -> None:
        self.events.append(e)
        t = describe_event(e, self.names, 100, HERO)
        if t is not None:
            self.query_one("#log", LogPanel).line(t, gap=e["type"] == "StreetDealt")
        self._redraw()

    def _hand_over(self, m: dict[str, Any]) -> None:
        self.thinking = None
        self.hero_turn = False
        self.can_next = True
        r = m["net"][str(HERO)]
        self.query_one("#log", LogPanel).line(
            Text(f"You {fmt_bb(r, 100, signed=True)}bb",
                 style="bold " + ("#7fb77e" if r > 0 else "#e06c75" if r < 0 else DIM)), gap=True)
        self.query_one("#stats", StatsTable).refresh_stats(self.names, m["stats"])
        self.query_one("#actions", ActionBar).reset("Enter  next hand")
        self._redraw("Hand over")

    def _turn_ready(self, legal: dict[str, Any] | None) -> None:
        self.thinking = None
        if legal is None:
            return
        lg = SimpleNamespace(**legal)
        bar = self.query_one("#actions", ActionBar)
        self.hero_turn = True
        self.legal = lg
        st = table_state(self.events, hero=HERO, to_act=HERO)
        me = st.seats[HERO]
        row1: list[tuple[str, str]] = []
        if lg.can_fold:
            row1.append(("fold", "Fold"))
        if lg.can_check:
            row1.append(("check", "Check"))
        else:
            row1.append(("call", f"Call {fmt_bb(min(lg.call_amount, me.stack), 100)}bb"))
        presets: list[Preset] = []
        self.presets_all = []
        if lg.min_raise_to is not None:
            row1.append(("raise", "Bet" if lg.call_amount == 0 else "Raise"))
            n_raises = sum(1 for e in self.events if e["type"] == "ActionTaken" and e["street"] == "preflop"
                           and e["kind"] == "raise")
            for i, (lab, amt) in enumerate(preset_sizes(st, HERO, lg.call_amount, lg.min_raise_to,
                                                        lg.max_raise_to, n_raises), 1):
                p = Preset(str(i), lab, amt, f"{lab} {fmt_bb(amt, 100)}")
                self.presets_all.append(p)
                if lab == "All-in":
                    presets = [q for q in presets if q.amount != amt]
                    presets.append(p)
                elif all(q.amount != amt for q in presets):
                    presets.append(p)
        bar.set_options(row1, presets)
        self._redraw()

    # ---------------------------------------------------------------- acting
    def _act(self, action: Action) -> None:
        if not self.hero_turn:
            return
        self.hero_turn = False
        self.query_one("#actions", ActionBar).reset()
        self.query_one("#custom").display = False
        self.set_focus(None)
        self.ctl.act(HERO, {"kind": action.kind, "amount": action.amount})

    def _has(self, kind: str) -> bool:
        return self.hero_turn and any(k == kind for k, _ in self.query_one("#actions", ActionBar).row1)

    def action_fold(self) -> None:
        if self._has("fold"):
            self._act(Action("fold"))

    def action_call(self) -> None:
        if self._has("check"):
            self._act(Action("check"))
        elif self._has("call"):
            self._act(Action("call"))

    def action_raise_(self) -> None:
        if not self._has("raise"):
            return
        bar = self.query_one("#actions", ActionBar)
        if bar.row == 1 and bar.raise_selected:
            self._open_custom()
        else:
            bar.go_raise()

    def action_preset(self, i: int) -> None:
        if self._has("raise") and i <= len(self.presets_all):
            self._act(Action("raise", self.presets_all[i - 1].amount))

    def action_nav(self, dx: int, dy: int) -> None:
        self.query_one("#actions", ActionBar).nav(dx, dy)

    def action_confirm(self) -> None:
        if self.can_next:
            self.start_hand()
            return
        if not self.hero_turn or self.query_one("#custom").display:
            return
        cur = self.query_one("#actions", ActionBar).current()
        if cur is None:
            return
        k, amt = cur
        if k == "enter_raise":
            self.query_one("#actions", ActionBar).nav(0, 1)
        elif k == "custom":
            self._open_custom()
        elif k == "raise":
            self._act(Action("raise", amt))
        else:
            self._act(Action(k))

    def _open_custom(self) -> None:
        inp = self.query_one("#custom", Input)
        inp.display = True
        inp.value = ""
        inp.focus()

    def action_close_input(self) -> None:
        self.query_one("#custom").display = False
        self.set_focus(None)

    def on_input_submitted(self, ev: Input.Submitted) -> None:
        if not self._has("raise") or self.legal is None:
            return
        chips = parse_bb(ev.value, 100)
        if chips is None:
            self.notify("Enter an amount in bb, e.g. 3 or 7.5", severity="warning")
            return
        lg = self.legal
        self._act(Action("raise", max(lg.min_raise_to, min(lg.max_raise_to, chips))))

    # ---------------------------------------------------------------- screens
    def action_history(self) -> None:
        self.app.push_screen(HistoryScreen(self.ctl.histories()))

    def action_session_review(self) -> None:
        self.app.open_session_review()

    def action_settings(self) -> None:
        d = self.ctl.settings()

        def done(res: Settings | None) -> None:
            if res is not None:
                self.ctl.set_settings({"styles": res.styles, "solver": res.solver, "delay": res.delay})
                self.notify("Settings apply from the next hand")
        self.app.push_screen(SettingsScreen(Settings(d["styles"], d["solver"], d["delay"]),
                                            self.ctl.capabilities()["solver"]), done)

    def action_help(self) -> None:
        self.app.push_screen(HelpScreen())

    def action_toggle_stats(self) -> None:
        s = self.query_one("#stats")
        s.display = not s.display


CSS = """
Screen { background: #1f1e1d; color: #c2c0b6; }
#header { height: 1; padding: 0 2; margin-top: 1; }
#main { padding: 1 2 0 2; }
#left { width: 1fr; }
#sidebar { width: 42; margin-left: 2; }
TableView { height: 1fr; }
.seat { border: round #3a3935; padding: 0 1; height: 6; }
.seat.acting { border: round #d97757; }
.seat.thinking { border: round #6c6a60; }
.seat.folded { color: #6c6a60; border: round #2a2926; }
#actions { height: 5; padding: 1 2 0 2; }
#custom { margin: 0 2; border: tall #3a3935; background: #262523; }
#log { height: 1fr; background: #1f1e1d; scrollbar-size-vertical: 1; padding: 0 1; }
#stats { height: auto; max-height: 10; background: #1f1e1d; margin-top: 1; }
DataTable { background: #1f1e1d; }
DataTable > .datatable--header { background: #1f1e1d; color: #8a877d; text-style: none; }
DataTable > .datatable--cursor { background: #d97757 30%; color: #ece9df; }
Footer { background: #1f1e1d; }
Footer .footer-key--key { color: #d97757; background: #1f1e1d; }
Footer .footer-key--description { color: #8a877d; }
.title { padding: 1 2 0 2; height: 3; }
.hint { padding: 0 2; color: #8a877d; }
.sec { padding: 1 0 0 0; }
.modal { background: #262523; border: round #3a3935; padding: 1 2; }
HelpScreen, SettingsScreen { align: center middle; }
#help-box { width: 80; height: auto; }
#settings-box { width: 60; height: auto; }
#settings-box .row { height: 3; }
#settings-box .lbl { width: 16; padding-top: 1; }
#rp-left { width: 1fr; padding: 0 2; }
#rp-right { width: 46; padding: 1 2 0 0; }
#rp-log { height: 1fr; }
#rp-review-box { height: 1fr; margin-top: 1; border-top: solid #3a3935; }
#sr-body { padding: 0 2; }
#sr-status, #sr-progress { padding: 0 2; }
#sr-body DataTable { height: auto; max-height: 12; }
#hist { margin: 1 2; height: 1fr; }
"""


class PokerApp(App[None]):
    TITLE = "Poker Trainer"
    ENABLE_COMMAND_PALETTE = False
    CSS = CSS
    BINDINGS = [Binding("ctrl+q", "quit", "quit")]

    def __init__(self, settings: Settings | None = None, seed: int = 1, save_dir: str | None = "hands",
                 use_solver: bool = True, controller: Any = None) -> None:
        super().__init__()
        self.controller = controller or LocalController(settings or Settings(), seed, save_dir, use_solver)
        self.solver_ok = bool(self.controller.capabilities()["solver"])
        self._review_client: SolverClient | None = None
        self.review_cache: dict[int, Any] = {}

    def on_mount(self) -> None:
        self.push_screen(TableScreen())

    def on_unmount(self) -> None:
        self.controller.close()

    def review_client(self) -> SolverClient:
        if self._review_client is None:
            self._review_client = SolverClient(timeout_s=20) if self.solver_ok else \
                SolverClient(binary="/nonexistent/solver-cli", cache_dir=None)
        return self._review_client

    def open_session_review(self) -> None:
        if isinstance(self.screen, SessionReviewScreen):
            return
        self.push_screen(SessionReviewScreen(self.controller.histories()))
