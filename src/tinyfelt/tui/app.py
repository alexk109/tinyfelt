"""Textual app: table screen, action handling, bot worker."""
from __future__ import annotations

from dataclasses import replace
from typing import Any

from rich.style import Style
from rich.text import Text
from types import SimpleNamespace
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen, Screen
from textual.widgets import Footer, Input, Static

from tinyfelt.engine.hand import Action
from tinyfelt.solver.client import SolverClient

from . import theme as th
from .controller import LocalController
from .driver import HERO, Settings
from .learn import HintPanel
from .player import PlayerScreen, SeatPicker
from .range_view import RangeScreen, live_loader, replay_loader
from .menu import MenuScreen
from .render import (amt, unit, set_deck, cards_plain, describe_event, fmt_bb, hero_result, parse_bb, preset_sizes, table_state)
from .replay import HistoryScreen, ReplayScreen
from .progress import ProgressScreen
from .review_status import ReviewStatus
from .session_review import SessionReviewScreen
from .settings import SettingsScreen
from .logos import logo_mark
from .ui import chat_line, display_name, display_names, keys_line
from .splash import SplashScreen
from .widgets import ActionBar, LogPanel, Preset, TableView, WinBanner

BIG_WIN_BB = 10  # hero net win (bb) that triggers the WinBanner

def header_text(hand_no: int, net: int) -> Text:
    """Top line: the style's logo mark, then hand number and session result in its own voice."""
    won = amt(net, 100, signed=True) + unit()
    t = logo_mark()
    if th.NAME == "arcade":
        t.append_text(Text.assemble(("  ", ""), (f" HAND {hand_no} ", Style(color=th.TOKENS["btn_ink"],
                                    bgcolor=th.TOKENS["btn_call"], bold=True)), ("   SESSION ", th.DIM),
                                    (won, f"bold {th.ACCENT}")))
    elif th.NAME == "ledger":
        t.append_text(Text.assemble((f"   the back room · hand {hand_no}", th.DIM), ("      session ", th.DIM),
                                    (won, f"bold {th.TEXT}")))
    elif th.NAME == "ukiyo":
        t.append_text(Text.assemble((f"    hand {hand_no}  ·  ", th.DIM), (won, f"bold {th.TEXT}")))
    else:
        t.append_text(Text(f"    hand {hand_no}  ·  you {won}", style=th.DIM))
    return t


class RebuyScreen(ModalScreen[bool]):
    BINDINGS = [Binding("y", "answer(True)", "Rebuy"), Binding("enter", "answer(True)", "Rebuy"),
                Binding("n", "answer(False)", "No"), Binding("escape", "answer(False)", "No")]

    def __init__(self, text: str, **kw: Any) -> None:
        super().__init__(**kw)
        self.text = text

    def _body(self) -> Text:
        return Text.assemble(("Rebuy?\n\n", f"bold {th.ACCENT}"), (self.text + "\n\n", th.TEXT)) + \
            keys_line(("enter", "rebuy"), ("n", "stay out"))

    def compose(self) -> ComposeResult:
        yield Static(self._body(), id="rebuy-box", classes="modal")

    def restyle(self) -> None:
        self.query_one("#rebuy-box", Static).update(self._body())

    def action_answer(self, ok: bool) -> None:
        self.dismiss(ok)


TRAINING_DELAY_S = 1.0    # training mode: the result stays on the table this long before the review opens
SIDEBAR_MIN_WIDTH = 112   # below this the 40-col sidebar would squeeze the table under its smallest layout


class TableScreen(Screen):
    AUTO_FOCUS = ""
    DEFAULT_CSS = "TableScreen { layers: base overlay; }"

    BINDINGS = [
        Binding("f", "fold", "fold"), Binding("c", "call", "check/call"), Binding("x", "call", "check", show=False),
        Binding("r", "raise_", "raise"),
        *[Binding(str(i), f"preset({i})", f"{i}", show=False) for i in range(1, 6)],
        Binding("left", "nav(-1,0)", show=False), Binding("right", "nav(1,0)", show=False),
        Binding("up", "nav(0,-1)", show=False), Binding("down", "nav(0,1)", show=False),
        Binding("enter", "confirm", "confirm", show=False), Binding("space", "confirm", show=False),
        Binding("escape", "close_input", show=False),
        # shortcuts stay live but out of the footer; the pause menu (m) and help (?) list them
        Binding("h", "history", "history", show=False), Binding("v", "session_review", "review", show=False),
        Binding("l", "last_hand", "last hand", show=False),
        Binding("s", "settings", "settings", show=False),
        Binding("w", "who", "who", show=False), Binding("p", "progress", "progress", show=False),
        # on-table toggles live in the footer; screens (history, players, progress, settings) live in the menu
        Binding("i", "app.toggle_hints", "hints"),
        Binding("g", "app.range_view", "ranges"), Binding("t", "toggle_sidebar", "log"),
        Binding("m", "menu", "menu"),
        Binding("slash", "chat", show=False), Binding("z", "sit_out", show=False),  # LAN tables only
        Binding("o", "table_setup", show=False),  # LAN host only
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
        with Horizontal(id="head"):
            yield Static(id="header")
        with Horizontal(id="main"):
            with Vertical(id="left"):
                yield TableView(id="table")
                yield ActionBar(id="actions")
                yield Input(placeholder="amount in bb, Enter to confirm, Esc to cancel", id="custom")
                yield HintPanel(id="hint")
            with Vertical(id="sidebar"):
                yield Static(id="hero")
                yield Static(id="stats")
                yield LogPanel(id="log")
        yield WinBanner(id="win")
        yield ReviewStatus()
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#custom").display = False
        self.show_sidebar()
        self.names: list[str] = []
        self.hud_data: dict[str, dict[str, Any]] = {}
        self.stats_plain = ""
        self._hud_tok = 0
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
        if t == "rebuy_prompt":
            self._ask_rebuy(m)
            return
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
        elif t == "chat":  # LAN chat / server notices
            self.query_one("#log", LogPanel).line(chat_line(m["name"], m["text"]))

    def _hand_started(self, m: dict[str, Any]) -> None:
        self.events = list(m["events"])
        self.names = display_names(m["names"])
        self.hand_no = m["hand_no"]
        self.thinking = None
        log = self.query_one("#log", LogPanel)
        log.clear()
        log.line(Text(f"Hand {self.hand_no}", style=f"bold {th.ACCENT}"))
        hole = next(e["cards"] for e in self.events if e["type"] == "HoleCardsDealt" and e["seat"] == HERO)
        pos = self.events[0]["seats"][HERO]["position"]
        log.line(Text.assemble("You hold ", cards_plain(hole), (f"  ({pos})", th.DIM)))
        self.query_one("#actions", ActionBar).reset()
        self.query_one("#custom").display = False
        self.query_one("#hint", HintPanel).clear()
        self.refresh_hud()
        self._redraw()

    def refresh_hud(self) -> None:
        """Recompute sidebar stats table + detail-screen data off the UI thread (store scan)."""
        self._hud_tok += 1
        tok = self._hud_tok
        if self.names:
            self.run_worker(lambda: self._hud_work(tok), thread=True, exclusive=True, group="hud")

    def _hud_work(self, tok: int) -> None:
        try:
            data = self.ctl.hud()
            self.app.call_from_thread(self._hud_done, tok, data)
        except Exception:  # app shutting down
            pass

    def _hud_done(self, tok: int, data: dict[str, dict[str, Any]]) -> None:
        if tok == self._hud_tok:
            self.hud_data = data
            self._hero_line()
            self._stats_table()

    def _stats_table(self) -> None:
        """Sidebar table: one row per player, aligned columns. All-time numbers; '~' = session only (< 20 hands)."""
        from rich.table import Table
        from tinyfelt.stats.hud import MIN_ALL_TIME
        t = Table(box=None, padding=(0, 1, 0, 0), pad_edge=False, show_edge=False, expand=False,
                  header_style=th.DIM)
        t.add_column("", style=th.TEXT, no_wrap=True, max_width=8, overflow="crop")
        t.add_column("", no_wrap=True, min_width=3)             # position: tells two "rec"s apart
        for col in ("vpip", "pfr", "3b", "af", "hands"):
            t.add_column(col, justify="right", no_wrap=True, min_width=len(col))
        pct = lambda x: "-" if x is None else f"{x * 100:.0f}"  # noqa: E731
        any_session = False
        st = table_state(self.events, hero=HERO) if self.events else None
        seats = {s.seat: s for s in st.seats} if st else {}
        acting = self.thinking if self.thinking is not None else (HERO if self.hero_turn else None)
        for seat in sorted(self.hud_data, key=int):
            e = self.hud_data[seat]
            i = int(seat)
            d, mark = (e["all"], "") if e["all"]["hands"] >= MIN_ALL_TIME else (e["session"], "~")
            any_session |= bool(mark)
            ss = seats.get(i)
            pos = ss.position if ss else ""
            folded = bool(ss and ss.folded)
            if i == acting:                                     # the player deciding: their row lights up
                row_style = f"bold {th.ACCENT}"
            elif folded:
                row_style = th.FAINT
            else:
                row_style = th.ACCENT if i == HERO else th.TEXT
            name = "you" if i == HERO else display_name(e["name"], i)
            cells = ([pct(d.get("vpip")), pct(d.get("pfr")), pct(d.get("3bet")),
                      "-" if d.get("af") is None else f"{d['af']:.1f}", f"{mark}{d['hands']}"]
                     if d["hands"] else ["-", "-", "-", "-", "0"])
            t.add_row(Text(name, style=row_style), Text(pos, style=th.FAINT if folded else th.DIM),
                      *[Text(c, style=row_style if i == acting else (th.FAINT if folded else th.TEXT))
                        for c in cells])
        foot = Text("all-time · ~ this session only", style=th.DIM) if any_session else \
            Text("all-time", style=th.DIM)
        from rich.console import Group
        self.query_one("#stats", Static).update(Group(t, foot, Text("")))
        from rich.console import Console
        con = Console(width=40)
        with con.capture() as cap:
            con.print(t)
        self.stats_plain = cap.get()  # plain text of the table (tests, accessibility)

    def _hero_line(self) -> None:
        hs = self.ctl.histories()
        net = sum(hero_result(h) for h in hs)
        amt = f"{fmt_bb(net, 100, signed=True)} bb"
        t = Text.assemble(("session ", th.DIM), (amt, f"bold {th.TEXT}"), (f" · {len(hs)} hands", th.DIM),
                          (f" · {net / len(hs):+.1f} bb/100" if hs else "", th.DIM))
        self.query_one("#hero", Static).update(t)

    def refresh_hint(self) -> None:
        self.query_one("#hint", HintPanel).turn(self.ctl, HERO, self.app.hints_on and self.hero_turn and self.app.coach)

    def _redraw(self, message: str = "") -> None:
        st = table_state(self.events, hero=HERO, to_act=HERO if self.hero_turn else None)
        self.query_one("#table", TableView).show(st, message, self.thinking, st.to_act)
        self._header()
        if self.hud_data:
            self._stats_table()                                 # acting row + folds follow the hand

    def restyle(self) -> None:
        self._redraw()

    def _header(self) -> None:
        net = sum(hero_result(h) for h in self.ctl.histories())
        t = header_text(self.hand_no, net)
        self.query_one("#header", Static).update(t)

    def _apply(self, e: dict[str, Any]) -> None:
        self.events.append(e)
        t = describe_event(e, self.names, 100, HERO)
        if t is not None:
            self.query_one("#log", LogPanel).line(t, gap=e["type"] == "StreetDealt")
        self._redraw()

    def _ask_rebuy(self, m: dict[str, Any]) -> None:
        self.can_next = True
        amt = fmt_bb(m["amount"], 100)

        def done(ok: bool | None) -> None:
            if ok:
                self.can_next = False
                self.ctl.rebuy(True)
        self.app.push_screen(RebuyScreen(f"Rebuy {amt} bb to get back to the starting stack?"), done)

    def _hand_over(self, m: dict[str, Any]) -> None:
        self.thinking = None
        self.hero_turn = False
        self.can_next = True
        r = m["net"][str(HERO)]
        self.query_one("#log", LogPanel).line(
            Text(f"You {fmt_bb(r, 100, signed=True)}bb",
                 style="bold " + (th.ACCENT2 if r > 0 else th.BAD if r < 0 else th.DIM)), gap=True)
        if r >= BIG_WIN_BB * 100:
            self.query_one("#win", WinBanner).flash(r, 100)
        self._hero_line()
        self.query_one("#hint", HintPanel).clear()
        self.refresh_hud()
        self.query_one("#actions", ActionBar).reset("Enter  next hand     l  review this hand")
        self._redraw("Hand over")
        if self.training_review_due():
            self.set_timer(TRAINING_DELAY_S, self._training_review)

    def training_review_due(self) -> bool:
        """Training mode: review every finished hand hero made at least one decision in."""
        on = getattr(getattr(self.app, "settings", None), "training", False)
        return bool(on) and any(e["type"] == "ActionTaken" and e["seat"] == HERO for e in self.events)

    def _training_review(self) -> None:
        if self.can_next and self.app.screen is self:   # not if the next hand was dealt or another screen is open
            self.action_last_hand(training=True)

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
            row1.append(("call", f"Call {amt(min(lg.call_amount, me.stack), 100)}{unit().strip()}"))
        presets: list[Preset] = []
        self.presets_all = []
        if lg.min_raise_to is not None:
            row1.append(("raise", "Bet" if lg.call_amount == 0 else "Raise"))
            n_raises = sum(1 for e in self.events if e["type"] == "ActionTaken" and e["street"] == "preflop"
                           and e["kind"] == "raise")
            for i, (lab, size) in enumerate(preset_sizes(st, HERO, lg.call_amount, lg.min_raise_to,
                                                         lg.max_raise_to, n_raises), 1):
                p = Preset(str(i), lab, size, f"{lab} {amt(size, 100)}")
                self.presets_all.append(p)
                if lab == "All-in":
                    presets = [q for q in presets if q.amount != size]
                    presets.append(p)
                elif all(q.amount != size for q in presets):
                    presets.append(p)
        bar.set_options(row1, presets)
        self._redraw()
        self.refresh_hint()

    # ---------------------------------------------------------------- acting
    def _act(self, action: Action) -> None:
        if not self.hero_turn:
            return
        self.hero_turn = False
        self.query_one("#hint", HintPanel).clear()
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
        store = getattr(self.ctl, "store", lambda: None)()
        sid = getattr(self.ctl, "session_id", lambda: None)()
        self.app.push_screen(HistoryScreen(self.ctl.histories(), store=store, session_id=sid))

    def action_last_hand(self, training: bool = False) -> None:
        """Replay the most recent finished hand with its review already running (training: Enter deals on)."""
        hists = self.ctl.histories()
        if not hists:
            self.notify("No finished hand yet", timeout=2)
            return
        store = getattr(self.ctl, "store", lambda: None)()
        self.app.push_screen(ReplayScreen(hists[-1], store=store, auto_review=True, training=training))

    def action_session_review(self) -> None:
        self.app.open_session_review()

    def action_settings(self) -> None:
        d = self.ctl.settings()

        def done(res: Settings | None) -> None:
            if res is not None:
                self.ctl.set_settings({"styles": res.styles, "solver": res.solver, "speed": res.speed,
                                       "training": res.training, **res.table_values})
                self.app.settings = res
                set_deck(res.four_color)
                if res.theme != self.app.theme_choice:
                    self.app.set_look(res.theme)
                self.app.four_color = res.four_color
                self.app.perf = res.perf
                self.app.persist_settings(res)
                self._redraw()
                self.notify("Settings apply from the next hand")
        self.app.push_screen(SettingsScreen(self.app.current_settings(d), self.ctl.capabilities()["solver"]), done)

    def action_menu(self) -> None:
        """Pause to the top-level menu; the hand stays where it is until resumed."""
        self.app.push_screen(MenuScreen(paused=True))

    def action_chat(self) -> None:
        if hasattr(self.ctl, "chat"):
            from .lobby import ask_chat
            ask_chat(self.app)

    def action_table_setup(self) -> None:
        if getattr(self.ctl, "is_host", False) and hasattr(self.ctl, "set_seat"):
            from .lobby import SeatsScreen
            self.app.push_screen(SeatsScreen())

    def action_sit_out(self) -> None:
        if hasattr(self.ctl, "sit_out"):
            self.sitting_out = not getattr(self, "sitting_out", False)
            self.ctl.sit_out(self.sitting_out)
            self.app.notify("You're sitting out: you are skipped from the next hand. Press z to deal back in."
                            if self.sitting_out else "You're back in: you'll be dealt in from the next hand.", timeout=4)
            self.query_one("#log", LogPanel).line(Text("You're sitting out." if self.sitting_out else "You're back in.",
                                                       style=th.DIM))

    def action_progress(self) -> None:
        self.app.open_progress()

    def action_review_queue(self) -> None:
        self.app.open_review_queue()

    def action_toggle_sidebar(self) -> None:
        self.app.sidebar_on = not self.app.sidebar_on
        self.app.save_flag("sidebar", self.app.sidebar_on)
        self.show_sidebar()
        if self.app.sidebar_on and not self.query_one("#sidebar").display:
            self.notify("Not enough room for the log at this window size", timeout=2)

    def show_sidebar(self) -> None:
        """The log/stats sidebar, when it's switched on and the window leaves the table enough room."""
        self.query_one("#sidebar").display = self.app.sidebar_on and self.app.size.width >= SIDEBAR_MIN_WIDTH

    def on_resize(self, _ev: Any) -> None:
        self.show_sidebar()

    def action_who(self) -> None:
        if not self.names:
            return

        def picked(seat: int | None) -> None:
            if seat is None:
                return
            e = self.hud_data.get(str(seat))
            if e is None:
                self.notify("Stats still loading", timeout=1.5)
            else:
                self.app.push_screen(PlayerScreen({**e, "name": self.names[seat]}, seat == HERO))
        self.app.push_screen(SeatPicker(self.names, HERO), picked)


CSS = """
Screen { background: $t-bg; color: $t-text; }
* { scrollbar-color: $t-line; scrollbar-color-hover: $t-dim; scrollbar-color-active: $t-accent;
    scrollbar-background: $t-bg; scrollbar-background-hover: $t-bg; scrollbar-background-active: $t-bg;
    scrollbar-corner-color: $t-bg; }
RichLog { background: $t-bg; }
#head { height: auto; padding: 1 2 0 2; }
#header { height: 1; width: 1fr; margin-top: 0; }
#main { padding: 1 2 0 2; }
#left { width: 1fr; }
#sidebar { width: 40; margin-left: 2; padding-left: 2; border-left: solid $t-rule; }
TableView { height: 1fr; }
#actions { height: 5; padding: 1 0 0 2; }
#custom { margin: 0 2; border: none; border-bottom: solid $t-line; background: $t-bg; padding: 0; height: 2; }
#custom:focus { border-bottom: solid $t-accent; }
#stats { height: auto; }
#log { height: 1fr; background: $t-bg; scrollbar-size-vertical: 1; scrollbar-color: $t-line; scrollbar-background: $t-bg; }
#hero { height: auto; margin-bottom: 1; }
DataTable { background: $t-bg; color: $t-text; scrollbar-size-vertical: 1; }
DataTable > .datatable--header { background: $t-bg; color: $t-dim; text-style: none; }
DataTable > .datatable--cursor { background: $t-panel; color: $t-accent; text-style: bold; }
DataTable > .datatable--hover { background: $t-bg; }
DataTable:focus { background-tint: $t-bg 0%; }
DataTable > .datatable--even-row, DataTable > .datatable--odd-row { background: $t-bg; }
OptionList { background: $t-bg; color: $t-text; border: none; padding: 0 2; }
OptionList:focus { border: none; background-tint: $t-bg 0%; }
OptionList > .option-list--option-highlighted { background: $t-panel; color: $t-accent; text-style: bold; }
OptionList > .option-list--option-hover { background: $t-bg; }
Footer { background: $t-bg; }
Footer FooterKey { background: $t-bg; }
Footer .footer-key--key { color: $t-dim; background: $t-bg; text-style: none; }
Footer .footer-key--description { color: $t-dim; background: $t-bg; }
.title { padding: 1 2 0 2; height: 3; }
#pg-body { padding: 0 2; }
.hint { padding: 0 2; color: $t-dim; }
.sec { padding: 1 0 0 0; color: $t-dim; }
.modal { background: $t-panel; border: none; padding: 1 3; }
SettingsScreen, RebuyScreen, SeatPicker { align: center middle; background: $t-bg 70%; }
#rebuy-box { width: 52; height: auto; }
Toast { background: $t-panel; color: $t-text; border-left: tall $t-accent; border-right: none; }
Toast.-warning { border-left: tall $t-accent; }
Toast.-error { border-left: tall $t-bad; }
Toast .toast--title { color: $t-text; }
Input { background: $t-bg; color: $t-text; }
Input > .input--placeholder { color: $t-dim; }
Input > .input--cursor { background: $t-accent; color: $t-on-accent; }
#settings-box { width: 70; height: auto; }
#menu { align: center middle; width: 100%; height: 100%; }
#menu > Static { width: auto; height: auto; }
#menu-title { margin-bottom: 2; }
#menu-keys { margin-top: 1; }
#splash { align: center middle; width: 100%; height: 100%; }
#splash > Static { width: auto; height: auto; content-align: center middle; }
#splash-art { width: auto; height: auto; align: center middle; }
#splash-back { margin-left: 2; }
#splash-title { margin-top: 1; }
#splash-tag { margin-top: 1; }
#splash-go { margin-top: 2; }
#rp-left { width: 1fr; padding: 0 2; }
#rp-right { width: 46; padding: 1 2 0 2; border-left: solid $t-rule; }
#rp-log { height: 1fr; }
#rp-review-box { height: 1fr; margin-top: 1; border-top: solid $t-rule; }
#sr-body { padding: 0 2; }
#sr-status, #sr-progress { padding: 0 2; }
#sr-progress Bar { color: $t-accent; }
#sr-body DataTable { height: auto; max-height: 12; }
#hist { margin: 1 2; height: 1fr; }
"""


class PokerApp(App[None]):
    TITLE = "tinyfelt"
    ENABLE_COMMAND_PALETTE = False
    CSS = CSS
    BINDINGS = [Binding("ctrl+q", "quit", "quit", show=False), Binding("i", "toggle_hints", "hints", show=False),
                Binding("g", "range_view", "ranges", show=False)]

    def __init__(self, settings: Settings | None = None, seed: int | None = None, save_dir: str | None = None,
                 use_solver: bool = True, controller: Any = None, splash: bool = False,
                 persist: bool = True, hints: bool = False, sidebar: bool = True, menu: bool = False) -> None:
        """seed None = random. save_dir = optional jsonl export. persist: write settings-screen changes to config.toml."""
        settings = settings or Settings()
        look = th.set_theme(th.resolve(settings.theme))   # before super().__init__: Textual reads CSS vars there
        super().__init__()
        self.look = look                   # the theme on screen
        self.theme_choice = settings.theme  # what the Style setting says (may be "random")
        self.splash = splash
        self.menu = menu
        self.persist = persist
        self.hints_on = hints
        self.sidebar_on = sidebar
        self.four_color = settings.four_color
        set_deck(self.four_color)
        self.settings = settings
        self.perf = settings.perf
        self._ctl_args = (seed, save_dir, use_solver)
        self._own_ctl = controller is None
        self.controller = controller or LocalController(settings, seed, save_dir, use_solver)
        self.solver_ok = bool(self.controller.capabilities()["solver"])
        self._review_client: SolverClient | None = None
        self.review_cache: dict[tuple[Any, ...], Any] = {}   # ReplayScreen.review_key -> HandReview
        self.reviewer: Any = None

    def get_css_variables(self) -> dict[str, str]:
        return {**super().get_css_variables(), **th.css_variables()}

    def set_look(self, name: str) -> None:
        """Switch theme live: tokens for Rich rendering + CSS variables, then repaint."""
        self.theme_choice = name
        self.look = th.set_theme(th.resolve(name))
        self.refresh_css(animate=False)
        for scr in self.screen_stack:          # screens that bake colours into their text redraw it
            restyle = getattr(scr, "restyle", None)
            if callable(restyle):
                restyle()
        self.screen.refresh(layout=True)
        for w in self.screen.query("*"):
            w.refresh()

    def on_mount(self) -> None:
        import threading
        from tinyfelt.engine.hand import load_pokerkit
        threading.Thread(target=load_pokerkit, daemon=True).start()  # overlap the 0.2s import with the splash
        getattr(self.controller, "set_hints", lambda on: None)(self.hints_on)
        self.push_screen(self.first_screen())
        self._start_reviewer()

    def first_screen(self) -> Screen:
        """The home menu is the start screen (logo on top); the splash only fronts a direct-to-table start."""
        return MenuScreen() if self.menu else (SplashScreen() if self.splash else TableScreen())

    def _start_reviewer(self) -> None:
        """Review earlier sessions' hands in a low-priority thread (never the live session)."""
        store = getattr(self.controller, "store", lambda: None)()
        if store is None or not self.persist:
            return
        from tinyfelt.review.background import BackgroundReviewer, enabled
        if not enabled():
            return
        # its own client: its niced solver processes never hold a server the replay / training mode waits for
        client = SolverClient(binary=getattr(self.controller, "solver_path", None), timeout_s=20) \
            if self.solver_ok else None
        self.reviewer = BackgroundReviewer(store, client, flop=True,
                                           exclude_session=lambda: self.controller.session_id())
        self.reviewer.start()

    def open_progress(self) -> None:
        store = getattr(self.controller, "store", lambda: None)()
        if store is None or isinstance(self.screen, ProgressScreen):
            return
        self.push_screen(ProgressScreen(store, getattr(self.controller, "game", None) and self.controller.game.public_names))

    def open_review_queue(self) -> None:
        from .queue import ReviewQueueScreen
        store = getattr(self.controller, "store", lambda: None)()
        if store is None:
            self.notify("Nothing is saved yet")
        elif not isinstance(self.screen, ReviewQueueScreen):
            self.push_screen(ReviewQueueScreen(store))

    def start_game(self) -> None:
        """After the splash: the start menu when enabled, else straight to the table."""
        self.switch_screen(MenuScreen() if self.menu else TableScreen())

    def start_mode(self, mode: str) -> None:
        """Start a table in `mode` ("6max" | "hu"), rebuilding the controller if the mode changed.
        From the pause menu, the same mode just resumes the live table."""
        live = any(isinstance(sc, TableScreen) for sc in self.screen_stack)
        if live and mode == self.settings.mode:
            while not isinstance(self.screen, TableScreen):
                self.pop_screen()
            return
        if live:  # leaving a live table for another mode: drop it (and its subscription) entirely
            while len(self.screen_stack) > 2:
                self.pop_screen()
        if self._own_ctl and mode != self.settings.mode:
            self.controller.close()
            self.settings = replace(self.settings, mode=mode)
            self.controller = LocalController(self.settings, *self._ctl_args)
            self.solver_ok = bool(self.controller.capabilities()["solver"])
        self.switch_screen(TableScreen())

    def restart_table(self) -> None:
        """Rebuild the local table with the current settings (e.g. a new table size); the old session ends."""
        live = any(isinstance(sc, TableScreen) for sc in self.screen_stack)
        while len(self.screen_stack) > 2:
            self.pop_screen()
        self.controller.close()
        self.controller = LocalController(self.settings, *self._ctl_args)
        self.solver_ok = bool(self.controller.capabilities()["solver"])
        if live:
            self.switch_screen(TableScreen())
            self.notify(f"New table: {self.settings.table_size} players", timeout=3)

    def go_home(self) -> None:
        """Leave the table for the home menu: the session ends (hands are already saved; a LAN table is left)
        and the next Play starts a fresh local session."""
        while len(self.screen_stack) > 2:
            self.pop_screen()
        try:
            self.controller.close()
        except Exception:
            pass
        self.controller = LocalController(self.settings, *self._ctl_args)
        self._own_ctl = True
        self.solver_ok = bool(self.controller.capabilities()["solver"])
        self.switch_screen(MenuScreen())

    def open_analysis(self) -> None:
        from .analysis import AnalysisScreen
        self.push_screen(AnalysisScreen())

    def open_last_review(self) -> None:
        """Session review of the most recent stored session that has hands."""
        from tinyfelt.config import load_config
        from tinyfelt.store import Store
        hists: list[dict[str, Any]] = []
        try:
            with Store.open(load_config().resolved_db_path) as st:
                done = [s for s in st.sessions() if s["n_hands"]]
                if done:
                    hists = list(st.iter_hands(done[-1]["id"]))
        except Exception:
            hists = []
        if not hists:
            self.notify("No stored sessions yet")
            return
        self.push_screen(SessionReviewScreen(hists))

    def open_settings(self) -> None:
        d = self.controller.settings()

        def done(res: Settings | None) -> None:
            if res is not None:
                resize = res.table_size != self.settings.table_size and self.settings.mode != "hu"
                self.controller.set_settings({"styles": res.styles, "solver": res.solver, "speed": res.speed,
                                              "training": res.training, **res.table_values})
                self.settings = res
                set_deck(res.four_color)
                self.four_color, self.perf = res.four_color, res.perf
                if res.theme != self.theme_choice:
                    self.set_look(res.theme)
                self.persist_settings(res)
                if resize and self._own_ctl:   # a new table size needs a new table: restart this session
                    self.restart_table()
        self.push_screen(SettingsScreen(self.current_settings(d), self.controller.capabilities()["solver"]), done)

    def current_settings(self, d: dict[str, Any]) -> Settings:
        """App settings overlaid with the controller's live values (styles/solver/speed/table rules)."""
        from dataclasses import replace
        keys = ("rake_pct", "rake_cap_bb", "no_flop_no_drop", "ante_bb", "straddle", "bot_rebuy_pct",
                "hero_rebuy_pct", "hero_rebuy")
        return replace(self.settings, styles=list(d["styles"]), solver=d["solver"], speed=d["speed"],
                       four_color=self.four_color, perf=self.perf, theme=self.theme_choice,
                       **{k: d[k] for k in keys if k in d})

    def on_unmount(self) -> None:
        if self.reviewer is not None:
            self.reviewer.stop()
            if self.reviewer.client is not None:
                self.reviewer.client.close()
        self.controller.close()
        if self.reviewer is not None:
            from tinyfelt.review.background import spawn_detached
            spawn_detached()  # session ended: finish outstanding reviews in a niced process

    def persist_settings(self, s: Settings) -> None:
        """Write the keys the settings screen owns back to config.toml."""
        if not self.persist:
            return
        from tinyfelt.config import save_config_values
        save_config_values({"difficulty": "mixed", "mix": list(s.styles), "solver": s.solver, "speed": s.speed,
                            "four_color": s.four_color, "perf": s.perf, "table_size": s.table_size, "bot_skill": s.skill,
                            "theme": s.theme, "training_mode": s.training, **s.table_values})

    # ---- learning aids (keys i / u / g)
    def save_flag(self, key: str, val: bool) -> None:
        if self.persist:
            from tinyfelt.config import save_config_values
            save_config_values({key: val})

    @property
    def coach(self) -> bool:
        """Live hints and opponent ranges; off at LAN tables (fair play: review still works)."""
        return bool(self.controller.capabilities().get("coach", True))

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action in ("toggle_hints", "range_view") and isinstance(self.screen, TableScreen) and not self.coach:
            return False
        return True

    def action_toggle_hints(self) -> None:
        if not isinstance(self.screen, TableScreen) or not self.coach:
            return
        self.hints_on = not self.hints_on
        getattr(self.controller, "set_hints", lambda on: None)(self.hints_on)
        self.save_flag("hints", self.hints_on)
        self.screen.refresh_hint()
        self.notify(f"Hints {'on' if self.hints_on else 'off'}", timeout=1.5)

    def action_range_view(self) -> None:
        scr = self.screen
        if isinstance(scr, TableScreen) and self.coach:
            styles = getattr(self.controller, "visible_styles", lambda: {})()   # no word for hidden or LAN seats
            self.push_screen(RangeScreen(live_loader(self.controller, scr.names, HERO, styles), "Opponent ranges"))
        elif isinstance(scr, ReplayScreen):
            client = self.review_client() if self.solver_ok else None
            self.push_screen(RangeScreen(replay_loader(scr.hist, scr.idx, client, scr.names), "Replay ranges", "every player still in the hand, after this step"))

    def review_client(self) -> SolverClient:
        shared = getattr(self.controller, "review_client", lambda: None)()
        if shared is not None:   # the controller's: training mode may already be solving this hand's spots
            return shared
        if self._review_client is None:
            self._review_client = SolverClient(binary=getattr(self.controller, "solver_path", None), timeout_s=20) if self.solver_ok else \
                SolverClient(binary="/nonexistent/solver-cli", cache_dir=None)
        return self._review_client

    def open_session_review(self) -> None:
        if isinstance(self.screen, SessionReviewScreen):
            return
        self.push_screen(SessionReviewScreen(self.controller.histories()))
