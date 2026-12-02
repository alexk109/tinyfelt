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
from .render import cards_plain, fmt_bb
from .replay import ReplayScreen


class SessionReviewScreen(Screen):
    BINDINGS = [Binding("escape", "app.pop_screen", "Back"), Binding("q", "app.pop_screen", "Back", show=False)]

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
            yield Static(Text("Biggest EV losses  (Enter to replay)", style="bold"), classes="sec")
            yield DataTable(id="sr-worst", cursor_type="row")
            yield Static(Text("Preflop deviations from chart", style="bold"), classes="sec")
            yield DataTable(id="sr-pre", cursor_type="row")
            yield Static(Text("Leaks by spot", style="bold"), classes="sec")
            yield DataTable(id="sr-leaks", cursor_type="none")
            yield Static(Text("Your stats", style="bold"), classes="sec")
            yield Static(id="sr-stats")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#sr-body").display = False
        if not self.hists:
            self.query_one("#sr-status", Static).update(
                Text("No hands this session yet. Earlier sessions: Progress, or Review on the home screen.", style=th.DIM))
            self.query_one(ProgressBar).display = False
            return
        self.query_one("#sr-status", Static).update(Text("⠶ analysing hands (turn/river solver)…", style=th.ACCENT))
        self._run()

    @work(thread=True, exclusive=True, group="session-review")
    def _run(self) -> None:
        def progress(done: int, total: int, el: float) -> None:
            if not get_current_worker().is_cancelled:
                self.app.call_from_thread(self.query_one(ProgressBar).update, progress=done)
        res = review_session(list(self.hists), hero_seat=0, client=self.app.review_client(),
                             solve_flop=False, progress=progress)
        if not get_current_worker().is_cancelled:
            self.app.call_from_thread(self._done, res)

    def _done(self, r: Any) -> None:
        self.result = r
        self.query_one(ProgressBar).display = False
        self.query_one("#sr-status", Static).display = False
        self.query_one("#sr-body").display = True
        self.query_one("#sr-totals", Static).update(Text.assemble(
            (f"{r.hands}", "bold"), " hands   ", (f"{r.decisions}", "bold"), " decisions   EV loss ",
            (f"{r.total_ev_loss_bb:.2f}bb", "bold " + th.BAD if r.total_ev_loss_bb > 0.5 else "bold " + th.GOOD),
            (f"   ({r.elapsed_s:.0f}s)", th.DIM)))
        bb = self.hists[0]["config"]["bb"]
        w = self.query_one("#sr-worst", DataTable)
        w.add_columns("Hand", "St", "Hole", "Board", "Action", "Loss")
        for i, d in enumerate(r.worst):
            self._row(w, d, f"w{i}", f"-{d.ev_loss_bb:.2f}bb", bb)
        p = self.query_one("#sr-pre", DataTable)
        p.add_columns("Hand", "St", "Hole", "Board", "Action", "Chart freq")
        for i, d in enumerate(r.worst_preflop):
            self._row(p, d, f"p{i}", f"{d.detail['freq_of_chosen'] * 100:.0f}%", bb)
        lk = self.query_one("#sr-leaks", DataTable)
        lk.add_columns("Spot", "N", "Total", "Avg")
        for l in r.leaks[:10]:
            lk.add_row(l["spot_key"], str(l["count"]), f"{l['total_ev_loss_bb']:.2f}", f"{l['avg_ev_loss_bb']:.2f}")
        st = r.stats.get(0)
        if st:
            f = lambda x: "-" if x is None else f"{x * 100:.0f}%"
            self.query_one("#sr-stats", Static).update(
                f"VPIP {f(st['vpip'])}  PFR {f(st['pfr'])}  3bet {f(st['3bet'])}  "
                f"AF {'-' if st['af'] is None else format(st['af'], '.1f')}  cbet {f(st['cbet'])}  "
                f"WTSD {f(st['wtsd'])}  bb/100 {'-' if st['bb_per_100'] is None else format(st['bb_per_100'], '+.0f')}")
        (w if r.worst else p).focus()

    def _row(self, t: DataTable, d: Any, key: str, last: str, bb: int) -> None:
        ha = d.hero_action
        act = ha["kind"] + (f" {fmt_bb(ha['amount'], bb)}" if ha["kind"] == "raise" else "")
        t.add_row(str(d.hand_no), d.street[:3], cards_plain(d.hole), cards_plain(d.board), act, last, key=key)

    def on_data_table_row_selected(self, ev: DataTable.RowSelected) -> None:
        k = ev.row_key.value or ""
        if not self.result or k[:1] not in "wp":
            return
        d = (self.result.worst if k[0] == "w" else self.result.worst_preflop)[int(k[1:])]
        self.app.push_screen(ReplayScreen(self.hists[d.hand_index], start_action=d.action_index))
