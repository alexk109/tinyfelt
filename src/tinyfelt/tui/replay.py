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

from . import theme as th
from .ui import display_names
from .render import (cards_plain, describe_event, fmt_bb, hero_hole, hero_result, hist_board,
                     next_actor, table_state)
from .widgets import LogPanel, TableView


def decision_text(d: Any, bb: int = 100, current: bool = False) -> Text:
    """Format one DecisionReview (dataclass) for display."""
    out = Text()
    out.append("▶ " if current else "  ", style=th.ACCENT)
    ha = d.hero_action
    act = ha["kind"] + (f" {fmt_bb(ha['amount'], bb)}bb" if ha["kind"] == "raise" else "")
    out.append(f"{d.street:<8}", style="bold " + th.DIM)
    out.append(f"you {act}", style="bold")
    out.append("\n")
    det = d.detail
    if d.method == "solver":
        good = d.verdict == "+"
        out.append("    solver  ", style=th.DIM)
        out.append("good" if good else f"-{d.ev_loss_bb:.2f}bb", style=th.GOOD if good else "bold " + th.BAD)
        out.append("\n")
        if "actions" in det:
            mix = "  ".join(f"{a} {m * 100:.0f}%" for a, m in zip(det["actions"], det["mix"]) if m >= 0.005)
            out.append(f"    mix  {mix}\n", style=th.TEXT)
            out.append(f"    best {det['best_action']}", style=th.DIM)
            if d.approximate:
                out.append("   (approx)", style=th.DIM)
            out.append("\n")
    elif d.method == "chart":
        v = d.verdict
        out.append("    chart   ", style=th.DIM)
        if v == "n/a":
            out.append("free check\n", style=th.DIM)
        else:
            ok = v == "ok"
            out.append("in range" if ok else "deviation", style=th.GOOD if ok else "bold " + th.TEXT)
            out.append(f"  ({det['freq_of_chosen'] * 100:.0f}% of the time)\n", style=th.DIM)
    else:
        ok = d.verdict == "+"
        out.append("    equity  ", style=th.DIM)
        out.append("fine" if ok else f"-{d.ev_loss_bb:.2f}bb", style=th.GOOD if ok else "bold " + th.BAD)
        eq, req = det.get("equity"), det.get("required_equity")
        if eq is not None:
            out.append(f"   {eq * 100:.0f}% vs {req * 100:.0f}% needed", style=th.DIM)
        out.append("\n")
    return out


class HistoryScreen(Screen):
    BINDINGS = [Binding("escape", "app.pop_screen", "back"), Binding("q", "app.pop_screen", "back", show=False),
                Binding("enter", "noop", "replay"), Binding("v", "session_review", "review session")]

    def __init__(self, histories: list[dict[str, Any]], **kw: Any) -> None:
        super().__init__(**kw)
        self.hists = histories

    def compose(self) -> ComposeResult:
        yield Static(Text("Hands", style=f"bold {th.ACCENT}"), classes="title")
        yield DataTable(id="hist", cursor_type="row", zebra_stripes=False)
        yield Static("", classes="hint")
        yield Footer()

    def on_mount(self) -> None:
        t = self.query_one(DataTable)
        t.add_columns("#", "Hole", "Board", "Result")
        for i, h in enumerate(self.hists):
            r = hero_result(h)
            t.add_row(str(h.get("hand_no", i + 1)), cards_plain(hero_hole(h)), cards_plain(hist_board(h)),
                      Text(f"{fmt_bb(r, h['config']['bb'], signed=True)}bb",
                           style=th.GOOD if r > 0 else th.BAD if r < 0 else th.DIM),
                      key=str(i))
        if self.hists:
            t.move_cursor(row=len(self.hists) - 1)
            t.focus()
        else:
            t.display = False
            self.query_one(".hint", Static).update(Text(
                "No hands this session yet. Earlier sessions: Progress, or Review on the home screen.", style=th.DIM))

    def on_data_table_row_selected(self, ev: DataTable.RowSelected) -> None:
        self.app.push_screen(ReplayScreen(self.hists[int(ev.row_key.value)]))

    def action_session_review(self) -> None:
        self.app.open_session_review()

    def action_noop(self) -> None:
        """Enter is handled by the table (row selected); the binding only labels it in the footer."""


class ReplayScreen(Screen):
    AUTO_FOCUS = ""                    # nothing grabs ← → (the review panel would scroll instead of stepping)
    BINDINGS = [
        Binding("left", "step(-1)", "prev", priority=True), Binding("right", "step(1)", "next", priority=True),
        Binding("home", "goto(0)", "Start", show=False), Binding("end", "goto(-1)", "End", show=False),
        Binding("v", "review", "review hand"), Binding("a", "analyze", "analyze"),
        Binding("escape", "app.pop_screen", "back"),
        Binding("q", "app.pop_screen", "back", show=False),
    ]

    def __init__(self, hist: dict[str, Any], start_action: int | None = None, **kw: Any) -> None:
        super().__init__(**kw)
        self.hist = hist
        self.events = hist["events"]
        self.hero = (hist.get("human_seats") or [0])[0]
        self.first = max(i for i, e in enumerate(self.events) if e["type"] == "HoleCardsDealt")
        self.idx = self.first
        self.names = display_names(hist["config"]["names"])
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
        self.query_one("#rp-review-box").can_focus = False      # keep ← → for stepping, not scrolling
        if self.start_action is not None:
            ai = -1
            for i, e in enumerate(self.events):
                if e["type"] == "ActionTaken":
                    ai += 1
                    if ai == self.start_action:
                        self.idx = max(self.first, i - 1)
                        break
        self.query_one("#rp-review", Static).update(Text("not reviewed yet", style=th.DIM))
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
            Text.assemble((f"Replay · hand {hn}", f"bold {th.ACCENT}"), (f"   step {self.idx - self.first}/{n}", th.DIM),
                          ))
        log = self.query_one("#rp-log", LogPanel)
        log.clear()
        for i, e in enumerate(self.events[:self.idx + 1]):
            t = describe_event(e, self.names, self.bb, self.hero)
            if t is not None:
                if i == self.idx:
                    t = Text.assemble(("› ", th.ACCENT), t)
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
        out.append(f"Review · EV loss −{total:.1f} bb\n\n", style=f"bold {th.ACCENT}")
        if not self.review.decisions:
            out.append("No hero decisions.", style=th.DIM)
        for d in self.review.decisions:
            is_cur = cur["type"] == "ActionTaken" and d.action_index == ai
            out.append_text(decision_text(d, self.bb, is_cur))
            out.append("\n")
        self.query_one("#rp-review", Static).update(out)

    def action_analyze(self) -> None:
        """Open the analysis board on this exact moment (hero's cards known, opponents as ranges)."""
        from .analysis import open_from_replay
        open_from_replay(self.app, self.hist, self.idx, self.hero)

    def action_review(self) -> None:
        if self.review is not None:
            return
        self.query_one("#rp-review", Static).update(Text("⠶ reviewing…", style=th.ACCENT))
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
