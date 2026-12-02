"""Hand history list, replay, and per-hand review."""
from __future__ import annotations

from typing import Any

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Static
from textual.worker import get_current_worker

from tinyfelt.review import review_hand

from .theme import ACCENT, BAD, DIM, FAINT, GOOD, TEXT
from .render import (cards_plain, describe_event, fmt_bb, hero_hole, hero_result, hist_board,
                     next_actor, table_state)
from .widgets import LogPanel, TableView


def decision_text(d: Any, bb: int = 100, current: bool = False) -> Text:
    """Format one DecisionReview (dataclass) for display."""
    out = Text()
    out.append("▶ " if current else "  ", style=ACCENT)
    ha = d.hero_action
    act = ha["kind"] + (f" {fmt_bb(ha['amount'], bb)}bb" if ha["kind"] == "raise" else "")
    out.append(f"{d.street:<8}", style="bold " + DIM)
    out.append(f"you {act}", style="bold")
    out.append("\n")
    det = d.detail
    if d.method == "solver":
        good = d.verdict == "+"
        out.append("    solver  ", style=DIM)
        out.append("good" if good else f"-{d.ev_loss_bb:.2f}bb", style=GOOD if good else "bold " + BAD)
        out.append("\n")
        if "actions" in det:
            mix = "  ".join(f"{a} {m * 100:.0f}%" for a, m in zip(det["actions"], det["mix"]) if m >= 0.005)
            out.append(f"    mix  {mix}\n", style=TEXT)
            out.append(f"    best {det['best_action']}", style=DIM)
            if d.approximate:
                out.append("   (approx)", style=DIM)
            out.append("\n")
    elif d.method == "chart":
        v = d.verdict
        out.append("    chart   ", style=DIM)
        if v == "n/a":
            out.append("free check\n", style=DIM)
        else:
            ok = v == "ok"
            out.append("in range" if ok else "deviation", style=GOOD if ok else "bold " + TEXT)
            out.append(f"  ({det['freq_of_chosen'] * 100:.0f}% of the time)\n", style=DIM)
    else:
        ok = d.verdict == "+"
        out.append("    equity  ", style=DIM)
        out.append("fine" if ok else f"-{d.ev_loss_bb:.2f}bb", style=GOOD if ok else "bold " + BAD)
        eq, req = det.get("equity"), det.get("required_equity")
        if eq is not None:
            out.append(f"   {eq * 100:.0f}% vs {req * 100:.0f}% needed", style=DIM)
        out.append("\n")
    return out


class HistoryScreen(Screen):
    BINDINGS = [Binding("escape", "app.pop_screen", "Back"), Binding("q", "app.pop_screen", "Back", show=False),
                Binding("v", "session_review", "Session review")]

    def __init__(self, histories: list[dict[str, Any]], **kw: Any) -> None:
        super().__init__(**kw)
        self.hists = histories

    def compose(self) -> ComposeResult:
        yield Static(Text("Hand history", style=f"bold {ACCENT}"), classes="title")
        yield DataTable(id="hist", cursor_type="row", zebra_stripes=False)
        yield Static(Text("Enter replay  ·  v session review  ·  esc back", style=DIM), classes="hint")

    def on_mount(self) -> None:
        t = self.query_one(DataTable)
        t.add_columns("#", "Hole", "Board", "Result")
        for i, h in enumerate(self.hists):
            r = hero_result(h)
            t.add_row(str(h.get("hand_no", i + 1)), cards_plain(hero_hole(h)), cards_plain(hist_board(h)),
                      Text(f"{fmt_bb(r, h['config']['bb'], signed=True)}bb",
                           style=GOOD if r > 0 else BAD if r < 0 else DIM),
                      key=str(i))
        if self.hists:
            t.move_cursor(row=len(self.hists) - 1)
        t.focus()

    def on_data_table_row_selected(self, ev: DataTable.RowSelected) -> None:
        self.app.push_screen(ReplayScreen(self.hists[int(ev.row_key.value)]))

    def action_session_review(self) -> None:
        self.app.open_session_review()


class ReplayScreen(Screen):
    BINDINGS = [
        Binding("left", "step(-1)", "Back"), Binding("right", "step(1)", "Forward"),
        Binding("home", "goto(0)", "Start", show=False), Binding("end", "goto(-1)", "End", show=False),
        Binding("v", "review", "Review hand"), Binding("a", "analyze", "Analyze"),
        Binding("escape", "app.pop_screen", "Back"),
        Binding("q", "app.pop_screen", "Back", show=False),
    ]

    def __init__(self, hist: dict[str, Any], start_action: int | None = None, **kw: Any) -> None:
        super().__init__(**kw)
        self.hist = hist
        self.events = hist["events"]
        self.hero = (hist.get("human_seats") or [0])[0]
        self.first = max(i for i, e in enumerate(self.events) if e["type"] == "HoleCardsDealt")
        self.idx = self.first
        self.names = hist["config"]["names"]
        self.bb = hist["config"]["bb"]
        self.review: Any = None
        self.start_action = start_action

    def compose(self) -> ComposeResult:
        with Horizontal():
            with Vertical(id="rp-left"):
                yield Static(id="rp-title", classes="title")
                yield TableView(id="rp-table")
            with Vertical(id="rp-right"):
                yield LogPanel(id="rp-log")
                yield VerticalScroll(Static(id="rp-review"), id="rp-review-box")
        yield Footer()

    def on_mount(self) -> None:
        if self.start_action is not None:
            ai = -1
            for i, e in enumerate(self.events):
                if e["type"] == "ActionTaken":
                    ai += 1
                    if ai == self.start_action:
                        self.idx = max(self.first, i - 1)
                        break
        self.query_one("#rp-review", Static).update(Text("Press v to review your decisions.", style=DIM))
        self._draw()
        # reuse an existing review (cached by the app)
        cached = self.app.review_cache.get(id(self.hist)) if hasattr(self.app, "review_cache") else None
        if cached is not None:
            self.review = cached
            self._draw_review()

    def action_step(self, d: int) -> None:
        self.idx = max(self.first, min(len(self.events) - 1, self.idx + d))
        self._draw()

    def action_goto(self, i: int) -> None:
        self.idx = self.first if i == 0 else len(self.events) - 1
        self._draw()

    def _action_index_at(self, upto: int) -> int:
        return sum(1 for e in self.events[:upto + 1] if e["type"] == "ActionTaken") - 1

    def _draw(self) -> None:
        st = table_state(self.events, self.idx, self.hero, reveal_all=True,
                         to_act=next_actor(self.events, self.idx))
        ev = self.events[self.idx]
        acting = st.to_act
        self.query_one("#rp-table", TableView).show(st, "", None, acting)
        n = len(self.events) - 1 - self.first
        hn = self.hist.get("hand_no", "")
        self.query_one("#rp-title", Static).update(
            Text.assemble((f"Replay · hand {hn}", f"bold {ACCENT}"), (f"   step {self.idx - self.first}/{n}", DIM),
                          ("   ← → step", DIM)))
        log = self.query_one("#rp-log", LogPanel)
        log.clear()
        for i, e in enumerate(self.events[:self.idx + 1]):
            t = describe_event(e, self.names, self.bb, self.hero)
            if t is not None:
                if i == self.idx:
                    t = Text.assemble(("› ", ACCENT), t)
                else:
                    t = Text.assemble("  ", t)
                log.line(t)
        if self.review is not None:
            self._draw_review()

    def _draw_review(self) -> None:
        ai = self._action_index_at(self.idx)
        cur = self.events[self.idx]
        out = Text()
        total = sum(d.ev_loss_bb for d in self.review.decisions)
        out.append(f"Review · EV loss {total:.2f}bb\n\n", style=f"bold {ACCENT}")
        if not self.review.decisions:
            out.append("No hero decisions.", style=DIM)
        for d in self.review.decisions:
            is_cur = cur["type"] == "ActionTaken" and d.action_index == ai
            out.append_text(decision_text(d, self.bb, is_cur))
            out.append("\n")
        self.query_one("#rp-review", Static).update(out)

    def action_analyze(self) -> None:
        from .analysis import open_from_replay
        open_from_replay(self.app, self.hist, self.idx, self.hero)

    def action_review(self) -> None:
        if self.review is not None:
            return
        self.query_one("#rp-review", Static).update(Text("⠶ reviewing (turn/river solver)…", style=ACCENT))
        self._run_review()

    @work(thread=True, exclusive=True, group="review")
    def _run_review(self) -> None:
        r = review_hand(self.hist, self.hero, self.app.review_client(), solve_flop=False)
        worker = get_current_worker()
        if not worker.is_cancelled:
            self.app.call_from_thread(self._review_done, r)

    def _review_done(self, r: Any) -> None:
        self.review = r
        self.app.review_cache[id(self.hist)] = r
        self._draw_review()
