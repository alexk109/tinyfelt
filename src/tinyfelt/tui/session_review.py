"""Session review screen: runs review_session in a worker, shows totals, worst decisions, leaks."""
from __future__ import annotations

from typing import Any

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import DataTable, Footer, ProgressBar, Static
from textual.worker import get_current_worker

from tinyfelt.review import review_session

from . import theme as th
from .render import cards_plain, fmt_bb, hero_result
from .ui import glossary, result_line, revealed_skills, spot_name
from .replay import ReplayScreen


def bb_of(hists: list[dict[str, Any]]) -> int:
    return hists[0]["config"]["bb"] if hists else 100


class SessionReviewScreen(Screen):
    BINDINGS = [Binding("escape", "app.pop_screen", "back"), Binding("q", "app.pop_screen", "back", show=False),
                Binding("enter", "replay", "replay", priority=True)]

    def __init__(self, histories: list[dict[str, Any]], **kw: Any) -> None:
        super().__init__(**kw)
        self.hists = histories
        self.result: Any = None

    def compose(self) -> ComposeResult:
        yield Static(Text("Session review", style=f"bold {th.ACCENT}"), classes="title")
        yield Static(id="sr-status")
        yield ProgressBar(total=max(1, len(self.hists)), show_eta=False, id="sr-progress")
        with VerticalScroll(id="sr-body"):
            yield Static(id="sr-totals")
            yield Static(Text("Costliest decisions", style=f"bold {th.TEXT}"), classes="sec")
            yield DataTable(id="sr-worst", cursor_type="row")
            yield Static(Text("Preflop off the chart", style=f"bold {th.TEXT}"), classes="sec")
            yield DataTable(id="sr-pre", cursor_type="row")
            yield Static(Text("Leaks", style=f"bold {th.TEXT}"), classes="sec")
            yield DataTable(id="sr-leaks", cursor_type="none")
            yield Static(id="sr-stats")
            yield Static(id="sr-terms")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#sr-body").display = False
        if not self.hists:
            self.query_one("#sr-status", Static).update(
                Text("No hands this session yet. Earlier sessions: Progress, or Review on the home screen.", style=th.DIM))
            self.query_one(ProgressBar).display = False
            return
        self.query_one("#sr-status", Static).update(Text(f"⠶ reviewing {len(self.hists)} hands…", style=th.ACCENT))
        self._run()

    @work(thread=True, exclusive=True, group="session-review")
    def _run(self) -> None:
        def progress(done: int, total: int, el: float) -> None:
            if not get_current_worker().is_cancelled:
                self.app.call_from_thread(self.query_one(ProgressBar).update, progress=done)
        store = getattr(getattr(self.app, "controller", None), "store", lambda: None)()
        res = review_session(list(self.hists), hero_seat=0, client=self.app.review_client(),
                             solve_flop=True, reduced_flop=True, progress=progress, store=store)
        if not get_current_worker().is_cancelled:
            self.app.call_from_thread(self._done, res)

    def _done(self, r: Any) -> None:
        self.result = r
        self.query_one(ProgressBar).display = False
        self.query_one("#sr-status", Static).display = False
        self.query_one("#sr-body").display = True
        net = sum(hero_result(h) for h in self.hists) / bb_of(self.hists)
        lost = r.total_ev_loss_bb
        rev = revealed_skills(self.hists[0]) if self.hists else []   # mystery seats: shown only for stored sessions
        self.query_one("#sr-totals", Static).update(Text.assemble(
            ("Result    ", th.DIM), (result_line(r.hands, net), f"bold {th.GOOD if net >= 0 else th.BAD}"),
            ("\nEV loss   ", th.DIM), (f"−{lost:.1f} bb", f"bold {th.TEXT}"),
            (f"   {r.decisions} decisions reviewed", th.DIM),
            *(("\nRevealed  ", th.DIM), (" · ".join(f"{n} {w}" for n, w in rev), th.TEXT)) if rev else ()))
        bb = bb_of(self.hists)
        w = self.query_one("#sr-worst", DataTable)
        w.add_columns("Hand", "Street", "Cards", "Board", "You", "Cost")
        for i, d in enumerate(r.worst):
            self._row(w, d, f"w{i}", f"−{d.ev_loss_bb:.1f} bb", bb)
        p = self.query_one("#sr-pre", DataTable)
        p.add_columns("Hand", "Cards", "You", "Chart plays this")
        for i, d in enumerate(r.worst_preflop):
            ha = d.hero_action
            act = ha["kind"] + (f" {fmt_bb(ha['amount'], bb)}" if ha["kind"] == "raise" else "")
            p.add_row(str(d.hand_no), cards_plain(d.hole), act, f"{d.detail['freq_of_chosen'] * 100:.0f}% of the time",
                      key=f"p{i}")
        lk = self.query_one("#sr-leaks", DataTable)
        lk.add_columns("Spot", "Hands", "EV loss", "Per hand")
        for l in r.leaks[:10]:
            lk.add_row(spot_name(l["spot_key"]), str(l["count"]), f"−{l['total_ev_loss_bb']:.1f} bb",
                       f"−{l['avg_ev_loss_bb']:.1f} bb")
        st = r.stats.get(0)
        if st:
            f = lambda x: "—" if x is None else f"{x * 100:.0f}%"  # noqa: E731
            self.query_one("#sr-stats", Static).update(Text.assemble(
                ("\nStyle     ", th.DIM), ("VPIP ", th.DIM), (f(st["vpip"]), th.TEXT), ("   PFR ", th.DIM),
                (f(st["pfr"]), th.TEXT), ("   3-bet ", th.DIM), (f(st["3bet"]), th.TEXT), ("   AF ", th.DIM),
                ("—" if st["af"] is None else f"{st['af']:.1f}", th.TEXT), ("   c-bet ", th.DIM), (f(st["cbet"]), th.TEXT),
                ("   WTSD ", th.DIM), (f(st["wtsd"]), th.TEXT)))
        self.query_one("#sr-terms", Static).update(Text.assemble(
            ("\n", ""), ("Terms", f"bold {th.DIM}"), ("\n", "")) + glossary(
            ["EV loss", "VPIP", "PFR", "3-bet", "AF", "c-bet", "WTSD", "in position", "out of position"]))
        (w if r.worst else p).focus()

    def _row(self, t: DataTable, d: Any, key: str, last: str, bb: int) -> None:
        ha = d.hero_action
        act = ha["kind"] + (f" {fmt_bb(ha['amount'], bb)}" if ha["kind"] == "raise" else "")
        t.add_row(str(d.hand_no), d.street, cards_plain(d.hole), cards_plain(d.board), act, last, key=key)

    def action_replay(self) -> None:
        for t in self.query(DataTable):
            if t.has_focus and t.row_count:
                self.on_data_table_row_selected(DataTable.RowSelected(t, t.cursor_row,
                                                                      t.coordinate_to_cell_key((t.cursor_row, 0)).row_key))

    def on_data_table_row_selected(self, ev: DataTable.RowSelected) -> None:
        k = ev.row_key.value or ""
        if not self.result or k[:1] not in "wp":
            return
        d = (self.result.worst if k[0] == "w" else self.result.worst_preflop)[int(k[1:])]
        self.app.push_screen(ReplayScreen(self.hists[d.hand_index], start_action=d.action_index))
