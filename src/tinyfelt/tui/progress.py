"""Progress (key p): result, EV loss, playing style, and the costliest leaks to practise.

Plain words first (tui/ui.py), numbers second; small samples are labelled early and trends stay hidden
until there are enough sessions. Enter practises the highlighted leak; r replays its worst hand."""
from __future__ import annotations

import time
from typing import Any

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import Footer, Static

from tinyfelt.progress.leaks import leak_report
from tinyfelt.progress.stats import DAY, compute_progress, sparkline

from . import theme as th
from .drill import DrillScreen
from .render import cards_plain
from .replay import ReplayScreen
from .ui import EARLY_HANDS, glossary, keys_line, option_rows, result_line, sample_note, spot_name

RANGES = {"1": (7, "last 7 days"), "2": (30, "last 30 days"), "3": (None, "all time")}
MODES = [None, "6max", "hu"]
MODE_NAMES = {None: "all tables", "6max": "6-max", "hu": "heads-up"}
TREND_WORDS = {"improving": "getting better", "worse": "getting worse", "flat": "steady", "n/a": ""}
MIN_TREND_POINTS = 5


def _pct(v: float | None) -> str:
    return "—" if v is None else f"{v * 100:.0f}%"


class ClearHistoryScreen(ModalScreen[bool]):
    """Confirm wiping all played hands (stats, reviews, drills, notes). Saved analysis spots stay."""
    BINDINGS = [Binding("y", "answer(True)", show=False), Binding("n", "answer(False)", show=False),
                Binding("escape", "answer(False)", show=False)]

    def __init__(self, hands: int, **kw: Any) -> None:
        super().__init__(**kw)
        self.hands = hands

    def compose(self) -> ComposeResult:
        yield Static(self._body(), id="clear-box", classes="modal")

    def _body(self) -> Text:
        return Text.assemble(
            ("Clear your history?\n\n", f"bold {th.ACCENT}"),
            (f"This deletes all {self.hands:,} played hands and everything built from them: stats, VPIP and\n"
             "the other numbers, reviews, drills, notes and tags. Saved analysis spots are kept.\n"
             "A backup copy of the database is saved first.\n\n", th.TEXT)) + \
            keys_line(("y", "clear everything"), ("n", "keep it"))

    def restyle(self) -> None:
        self.query_one("#clear-box", Static).update(self._body())

    def action_answer(self, ok: bool) -> None:
        self.dismiss(ok)


class ProgressScreen(Screen):
    BINDINGS = [
        Binding("escape", "app.pop_screen", "back"), Binding("q", "app.pop_screen", "back", show=False),
        Binding("enter", "drill", "practise"), Binding("d", "drill", "practise", show=False),
        Binding("r", "replay", "replay worst"), Binding("f", "preflop", "preflop"), Binding("v", "queue", "to review", show=False),
        Binding("t", "cycle_range", "period"), Binding("m", "mode", "tables", show=False),
        Binding("x", "clear_history", "clear history", show=False),
        Binding("1", "range('1')", show=False), Binding("2", "range('2')", show=False),
        Binding("3", "range('3')", show=False),
        Binding("up", "move(-1)", show=False), Binding("down", "move(1)", show=False),
    ]

    def __init__(self, store: Any, names: list[str] | None = None, **kw: Any) -> None:
        super().__init__(**kw)
        self.store = store
        self.names = names
        self.range_key = "3"
        self.mode_i = 0
        self.leaks: list[dict[str, Any]] = []
        self.progress: Any = None
        self.cursor = 0

    def compose(self) -> ComposeResult:
        yield Static(id="pg-title", classes="title")
        with VerticalScroll(id="pg-body", can_focus=False):   # never focused: it would swallow ↑↓
            yield Static(id="pg-summary")
            yield Static(id="pg-leaks")
            yield Static(id="pg-terms")
        yield Footer()

    def action_clear_history(self) -> None:
        if self.store is None:
            return
        n = self.store.conn.execute("SELECT COUNT(*) FROM hands").fetchone()[0]

        def done(ok: bool | None) -> None:
            if not ok:
                return
            ctl = getattr(self.app, "controller", None)
            live = getattr(ctl, "session_id", lambda: None)() if ctl is not None else None
            res = self.store.clear_history(keep_session=live)
            self.app.notify(f"Cleared {res['hands']:,} hands" + (" · backup saved" if res["backup"] else ""),
                            timeout=4)
            self.cursor = 0
            self.refresh_data()
        self.app.push_screen(ClearHistoryScreen(n), done)

    def on_mount(self) -> None:
        self._title()
        self.query_one("#pg-summary", Static).update(Text("Loading…", style=th.DIM))
        self.refresh_data()

    def restyle(self) -> None:
        self._title()
        if self.progress is not None:
            self._show(self.progress, self.leaks)

    def _title(self) -> None:
        self.query_one("#pg-title", Static).update(Text.assemble(
            ("Progress", f"bold {th.ACCENT}"),
            (f"    {RANGES[self.range_key][1]} · {MODE_NAMES[MODES[self.mode_i]]}", th.DIM)))

    @work(thread=True, exclusive=True, group="progress")
    def refresh_data(self) -> None:
        days = RANGES[self.range_key][0]
        mode = MODES[self.mode_i]
        since = None if days is None else time.time() - days * DAY
        p = compute_progress(self.store, days, mode, by="session" if len(self.store.sessions()) >= 4 else "bucket")
        leaks = leak_report(self.store, since, mode, top=3)
        self.app.call_from_thread(self._show, p, leaks)

    # ------------------------------------------------------------------ drawing
    def _show(self, p: Any, leaks: list[dict[str, Any]]) -> None:
        self.progress, self.leaks = p, leaks
        self.cursor = min(self.cursor, max(0, len(leaks) - 1))
        self.query_one("#pg-summary", Static).update(self._summary(p))
        self._draw_leaks()
        terms = ["bb", "EV loss", "VPIP", "PFR", "3-bet", "AF", "WTSD"] if p.hands else []
        if leaks:
            terms += ["in position", "out of position"]
        body = Text.assemble(("\n", ""), ("Terms", f"bold {th.DIM}"), ("\n", "")) + glossary(terms) if terms else Text()
        if p.hands:
            body += Text("\n\n") + keys_line(("x", "clear history and start fresh"))
        self.query_one("#pg-terms", Static).update(body)

    def _summary(self, p: Any) -> Text:
        if not p.hands:
            return Text("No hands yet.", style=th.DIM)
        rows: list[tuple[str, Text]] = []
        res = Text.assemble((result_line(p.hands, p.net_bb), f"bold {th.GOOD if p.net_bb >= 0 else th.BAD}"))
        if sample_note(p.hands):
            res.append(f"   {sample_note(p.hands)}", style=th.DIM)
        rows.append(("Result", res))
        if p.reviewed:
            lost = (f"−{p.ev_loss_bb:.1f} bb" if p.reviewed < EARLY_HANDS else f"−{p.ev100:.1f} bb/100")
            rows.append(("EV loss", Text.assemble((lost, f"bold {th.TEXT}"),
                                                  (f"   {p.reviewed}/{p.hands} reviewed", th.DIM))))
        else:
            rows.append(("EV loss", Text("not reviewed yet", style=th.DIM)))
        s = p.stats or {}
        if s:
            rows.append(("Style", Text.assemble(
                ("VPIP ", th.DIM), (_pct(s.get("vpip")), th.TEXT), ("   PFR ", th.DIM), (_pct(s.get("pfr")), th.TEXT),
                ("   3-bet ", th.DIM), (_pct(s.get("3bet")), th.TEXT), ("   AF ", th.DIM),
                ("—" if s.get("af") is None else f"{s['af']:.1f}", th.TEXT),
                ("   WTSD ", th.DIM), (_pct(s.get("wtsd")), th.TEXT))))
        d = p.drills or {}
        if d.get("spots"):
            rows.append(("Drills", Text.assemble((f"{d['spots']} spots", th.TEXT),
                                                 (f"   best play {_pct(d['pct_best'])}", th.DIM))))
        pts = [pt for pt in p.series if pt.hands]
        if len(pts) >= MIN_TREND_POINTS and p.hands >= EARLY_HANDS:
            rows.append(("Trend", Text(sparkline([pt.bb100 for pt in pts]), style=th.ACCENT)))
        out = Text()
        for i, (label, val) in enumerate(rows):
            if i:
                out.append("\n")
            out.append(f"{label:<10}", style=th.DIM)
            out.append_text(val)
        return out

    def _draw_leaks(self) -> None:
        box = self.query_one("#pg-leaks", Static)
        head = Text.assemble(("\n", ""), ("Leaks", f"bold {th.TEXT}"), ("\n", ""))
        if not self.leaks:
            head.append("none yet", style=th.DIM)
            box.update(head)
            return
        items = []
        for lk in self.leaks:
            desc = f"−{lk['total_ev_loss_bb']:.1f} bb · {lk['count']} hand{'s' if lk['count'] != 1 else ''}"
            word = TREND_WORDS.get(lk["trend"], "")
            if word:
                desc += f" · {word}"
            items.append((lk["spot_key"], spot_name(lk["spot_key"]), desc))
        head.append_text(option_rows(items, self.cursor, label_w=48))
        ex = self.leaks[self.cursor]["examples"][0] if self.leaks[self.cursor]["examples"] else None
        if ex:                                       # detail for the highlighted leak only
            head.append("\n  worst   ", style=th.DIM)
            if ex.get("hand_no") is not None:
                head.append(f"hand {ex['hand_no']}  ", style=th.DIM)
            if ex.get("hole"):
                head.append_text(cards_plain(ex["hole"]))
            if ex.get("board"):
                head.append("  on ", style=th.DIM)
                head.append_text(cards_plain(ex["board"]))
            head.append(f"   −{ex['ev_loss_bb']:.1f} bb", style=th.TEXT)
        box.update(head)

    # ------------------------------------------------------------------ actions
    def action_move(self, d: int) -> None:
        if self.leaks:
            self.cursor = max(0, min(len(self.leaks) - 1, self.cursor + d))
            self._draw_leaks()

    def action_range(self, k: str) -> None:
        self.range_key = k
        self._title()
        self.refresh_data()

    def action_cycle_range(self) -> None:
        keys = list(RANGES)
        self.action_range(keys[(keys.index(self.range_key) + 1) % len(keys)])

    def action_mode(self) -> None:
        self.mode_i = (self.mode_i + 1) % len(MODES)
        self._title()
        self.refresh_data()

    def _selected(self) -> dict[str, Any] | None:
        return self.leaks[self.cursor] if self.leaks else None

    def action_drill(self) -> None:
        lk = self._selected()
        if lk is not None:
            self.app.push_screen(DrillScreen(lk["spot_key"], names=self.names))

    def action_preflop(self) -> None:
        from .preflop import PreflopScreen
        self.app.push_screen(PreflopScreen(self.store, self.mode_i, self.range_key))

    def action_queue(self) -> None:
        from .queue import ReviewQueueScreen
        self.app.push_screen(ReviewQueueScreen(self.store))

    def action_replay(self) -> None:
        lk = self._selected()
        if lk is None or not lk["examples"]:
            return
        ex = lk["examples"][0]
        h = self.store.get_hand(ex["hand_id"])
        if h is not None:
            self.app.push_screen(ReplayScreen(h, start_action=ex["action_index"], hand_id=ex["hand_id"], store=self.store))
