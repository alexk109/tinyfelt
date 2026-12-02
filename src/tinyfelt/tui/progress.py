"""Progress screen (key p): results over time, top leaks (Enter = replay worst example, d = drill), drills."""
from __future__ import annotations

import time
from typing import Any

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Static

from tinyfelt.progress.leaks import leak_report
from tinyfelt.progress.stats import DAY, compute_progress, format_progress, sparkline

from .drill import DrillScreen
from .replay import ReplayScreen
from . import theme as th

RANGES = {"1": (7, "7 days"), "2": (30, "30 days"), "3": (None, "all time")}
MODES = [None, "6max", "hu"]
TREND_STYLE = {"improving": th.GOOD, "worse": th.BAD, "flat": th.DIM, "n/a": th.DIM}


class ProgressScreen(Screen):
    BINDINGS = [
        Binding("escape", "app.pop_screen", "back"), Binding("q", "app.pop_screen", "back", show=False),
        Binding("1", "range('1')", "7d"), Binding("2", "range('2')", "30d"), Binding("3", "range('3')", "all"),
        Binding("m", "mode", "6max/HU"), Binding("d", "drill", "drill leak"),
        Binding("enter", "replay", "replay example"),
    ]

    def __init__(self, store: Any, names: list[str] | None = None, **kw: Any) -> None:
        super().__init__(**kw)
        self.store = store
        self.names = names
        self.range_key = "3"
        self.mode_i = 0
        self.leaks: list[dict[str, Any]] = []
        self.progress: Any = None

    def compose(self) -> ComposeResult:
        yield Static(id="pg-title", classes="title")
        with VerticalScroll(id="pg-body"):
            yield Static(id="pg-summary")
            yield Static(Text("Costliest leaks  (Enter replay worst example, d drill)", style="bold"), classes="sec")
            yield DataTable(id="pg-leaks", cursor_type="row")
            yield Static(id="pg-drills")
        yield Footer()

    def on_mount(self) -> None:
        t = self.query_one("#pg-leaks", DataTable)
        t.add_columns("spot", "n", "avg loss", "total", "trend")
        self._title()
        self.refresh_data()

    def _title(self) -> None:
        mode = MODES[self.mode_i] or "all tables"
        self.query_one("#pg-title", Static).update(Text.assemble(
            ("Progress", f"bold {th.ACCENT}"), (f"   {RANGES[self.range_key][1]} · {mode}   (1/2/3 range, m mode)", th.DIM)))

    @work(thread=True, exclusive=True, group="progress")
    def refresh_data(self) -> None:
        days = RANGES[self.range_key][0]
        mode = MODES[self.mode_i]
        since = None if days is None else time.time() - days * DAY
        p = compute_progress(self.store, days, mode, by="session" if self._many_sessions() else "bucket")
        leaks = leak_report(self.store, since, mode, top=3)
        self.app.call_from_thread(self._show, p, leaks)

    def _many_sessions(self) -> bool:
        return len(self.store.sessions()) >= 4

    def _show(self, p: Any, leaks: list[dict[str, Any]]) -> None:
        self.progress, self.leaks = p, leaks
        lines = format_progress(p)
        txt = Text("\n".join(lines) if p.hands else "No hands played yet.", style=th.TEXT)
        self.query_one("#pg-summary", Static).update(txt)
        t = self.query_one("#pg-leaks", DataTable)
        t.clear()
        for lk in leaks:
            t.add_row(lk["spot_key"], str(lk["count"]), f"{lk['avg_ev_loss_bb']:.2f}bb",
                      f"{lk['total_ev_loss_bb']:.1f}bb", Text(lk["trend"], style=TREND_STYLE[lk["trend"]]),
                      key=lk["spot_key"])
        d = p.drills
        self.query_one("#pg-drills", Static).update(
            Text(f"Drills: {d['spots']} spots, avg loss {d['avg_ev_loss_bb']:.2f}bb, best {d['pct_best'] * 100:.0f}%  "
                 + sparkline([x["avg_ev_loss_bb"] for x in d["series"]]), style=th.DIM)
            if d.get("spots") else Text("No drills yet: select a leak and press d.", style=th.DIM))
        if not leaks:
            self.query_one("#pg-drills", Static).update(Text(
                "No reviewed hands yet: reviews run in the background after a session.", style=th.DIM))

    def _selected(self) -> dict[str, Any] | None:
        t = self.query_one("#pg-leaks", DataTable)
        if not self.leaks or t.cursor_row >= len(self.leaks):
            return None
        return self.leaks[t.cursor_row]

    def action_range(self, k: str) -> None:
        self.range_key = k
        self._title()
        self.refresh_data()

    def action_mode(self) -> None:
        self.mode_i = (self.mode_i + 1) % len(MODES)
        self._title()
        self.refresh_data()

    def action_drill(self) -> None:
        lk = self._selected()
        if lk is not None:
            self.app.push_screen(DrillScreen(lk["spot_key"], names=self.names))

    def action_replay(self) -> None:
        lk = self._selected()
        if lk is None or not lk["examples"]:
            return
        ex = lk["examples"][0]
        h = self.store.get_hand(ex["hand_id"])
        if h is not None:
            self.app.push_screen(ReplayScreen(h, start_action=ex["action_index"]))
