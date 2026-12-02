"""Your progress (key p): how you're doing, where you lose most, and what to practise next.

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
from textual.screen import Screen
from textual.widgets import Footer, Static

from tinyfelt.progress.leaks import leak_report
from tinyfelt.progress.stats import DAY, compute_progress, sparkline

from . import theme as th
from .drill import DrillScreen
from .render import cards_plain
from .replay import ReplayScreen
from .ui import EARLY_HANDS, option_rows, result_line, sample_note, spot_name

RANGES = {"1": (7, "last 7 days"), "2": (30, "last 30 days"), "3": (None, "all time")}
MODES = [None, "6max", "hu"]
MODE_NAMES = {None: "all tables", "6max": "6-max", "hu": "heads-up"}
TREND_WORDS = {"improving": "getting better", "worse": "getting worse", "flat": "steady", "n/a": ""}
MIN_TREND_POINTS = 5


def _pct(v: float | None) -> str:
    return "—" if v is None else f"{v * 100:.0f}%"


class ProgressScreen(Screen):
    BINDINGS = [
        Binding("escape", "app.pop_screen", "back"), Binding("q", "app.pop_screen", "back", show=False),
        Binding("enter", "drill", "practise"), Binding("d", "drill", "practise", show=False),
        Binding("r", "replay", "replay worst hand"),
        Binding("t", "cycle_range", "time span"), Binding("m", "mode", "table type"),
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
        with VerticalScroll(id="pg-body"):
            yield Static(id="pg-summary")
            yield Static(id="pg-leaks")
            yield Static(id="pg-next")
            yield Static(id="pg-style")
        yield Footer()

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
            ("Your progress", f"bold {th.ACCENT}"),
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
        self.query_one("#pg-style", Static).update(self._style(p))

    def _summary(self, p: Any) -> Text:
        if not p.hands:
            return Text("No hands here yet. Play a session and come back.", style=th.DIM)
        out = Text()
        out.append("Result      ", style=th.DIM)
        out.append(result_line(p.hands, p.net_bb), style=f"bold {th.GOOD if p.net_bb >= 0 else th.BAD}")
        note = sample_note(p.hands)
        if note:
            out.append(f"   ({note})", style=th.DIM)
        out.append("\n")
        out.append("Mistakes    ", style=th.DIM)
        if p.reviewed:
            lost = (f"{p.ev_loss_bb:.1f} bb lost" if p.reviewed < EARLY_HANDS        # small sample: the plain total
                    else f"{p.ev100:.1f} bb lost per 100 hands")
            out.append(lost, style=f"bold {th.TEXT}")
            out.append(f"   against the best play · {p.reviewed} of {p.hands} hands checked", style=th.DIM)
        else:
            out.append("not checked yet", style=th.TEXT)
            out.append("   hands are checked in the background after a session", style=th.DIM)
        pts = [pt for pt in p.series if pt.hands]
        if len(pts) >= MIN_TREND_POINTS and p.hands >= EARLY_HANDS:
            out.append("\nTrend       ", style=th.DIM)
            out.append(sparkline([pt.bb100 for pt in pts]), style=th.ACCENT)
            out.append(f"   result per {'session' if len(self.store.sessions()) >= 4 else '50 hands'}", style=th.DIM)
        return out

    def _draw_leaks(self) -> None:
        box = self.query_one("#pg-leaks", Static)
        nxt = self.query_one("#pg-next", Static)
        if not self.leaks:
            box.update(Text.assemble(("\n", ""), ("Where you lose most", f"bold {th.TEXT}"), ("\n", ""),
                                     ("Nothing yet: once hands are checked, your costliest spots show up here.",
                                      th.DIM)))
            nxt.update("")
            return
        items = []
        for lk in self.leaks:
            desc = f"{lk['count']} hand{'s' if lk['count'] != 1 else ''} · −{lk['total_ev_loss_bb']:.1f} bb"
            word = TREND_WORDS.get(lk["trend"], "")
            if word:
                desc += f" · {word}"
            items.append((lk["spot_key"], spot_name(lk["spot_key"]), desc))
        body = Text.assemble(("\n", ""), ("Where you lose most", f"bold {th.TEXT}"), ("\n", ""))
        body.append_text(option_rows(items, self.cursor, label_w=48))
        box.update(body)
        lk = self.leaks[self.cursor]
        ex = lk["examples"][0] if lk["examples"] else None
        t = Text.assemble(("\n", ""), ("Next   ", th.DIM))
        t.append("enter", style=f"bold {th.ACCENT}")
        t.append(" practise this spot (10 hands)", style=th.TEXT)
        if ex:
            t.append("    r", style=f"bold {th.TEXT}")
            t.append(" replay the worst one  ", style=th.DIM)
            if ex.get("hand_no") is not None:
                t.append(f"hand {ex['hand_no']} ", style=th.DIM)
            if ex.get("hole"):
                t.append_text(cards_plain(ex["hole"]))
            t.append(f"  −{ex['ev_loss_bb']:.1f} bb", style=th.DIM)
        d = self.progress.drills if self.progress else {}
        if d.get("spots"):
            t.append(f"\n       practised {d['spots']} spots so far · best play {_pct(d['pct_best'])} of the time",
                     style=th.DIM)
        nxt.update(t)

    def _style(self, p: Any) -> Text:
        s = p.stats or {}
        if not p.hands or not s:
            return Text("")
        out = Text.assemble(("\n", ""), ("How you play", f"bold {th.TEXT}"), ("\n", ""))
        rows = [("play the hand", _pct(s.get("vpip")), "of hands, you put money in before the flop"),
                ("raise first", _pct(s.get("pfr")), "of hands, you raise before the flop"),
                ("go to showdown", _pct(s.get("wtsd")), "of the flops you see")]
        for label, val, what in rows:
            out.append(f"  {label:<16}", style=th.DIM)
            out.append(f"{val:>5}", style=f"bold {th.TEXT}")
            out.append(f"   {what}\n", style=th.DIM)
        return out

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

    def action_replay(self) -> None:
        lk = self._selected()
        if lk is None or not lk["examples"]:
            return
        ex = lk["examples"][0]
        h = self.store.get_hand(ex["hand_id"])
        if h is not None:
            self.app.push_screen(ReplayScreen(h, start_action=ex["action_index"]))
