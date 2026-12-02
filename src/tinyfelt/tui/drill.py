"""Drill screen: 10 reconstructed spots for one spot_key on the normal table view, instant feedback, score."""
from __future__ import annotations

import random
from typing import Any

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import Footer, Input, Static
from textual.worker import get_current_worker

from tinyfelt.engine.hand import Action
from tinyfelt.progress.drills import (DrillResult, DrillSpot, generate_spot, grade, prefetch, save_result,
                                      score)

from .render import fmt_bb, parse_bb, preset_sizes, table_state
from . import theme as th
from .ui import keys_line, spot_question
from .widgets import ActionBar, Preset, TableView

HERO = 0
SET_SIZE = 10


class DrillScreen(Screen):
    AUTO_FOCUS = ""
    DEFAULT_CSS = """
    #dr-title { padding: 1 2 0 2; height: 2; }
    #dr-table { height: 1fr; }
    #dr-actions { height: 5; padding: 1 0 0 2; }
    #dr-fb { height: auto; min-height: 5; padding: 0 2; }
    #dr-custom { margin: 0 2; border: none; border-bottom: solid $t-line; background: $t-bg; padding: 0; height: 2; }
    """
    BINDINGS = [
        Binding("escape", "back", "back"), Binding("f", "fold", "fold"), Binding("c", "call", "check/call"),
        Binding("x", "call", "check", show=False), Binding("r", "raise_", "raise"),
        *[Binding(str(i), f"preset({i})", f"{i}", show=False) for i in range(1, 6)],
        Binding("left", "nav(-1,0)", show=False), Binding("right", "nav(1,0)", show=False),
        Binding("up", "nav(0,-1)", show=False), Binding("down", "nav(0,1)", show=False),
        Binding("enter", "confirm", "confirm / next", show=False), Binding("space", "confirm", show=False),
    ]

    def __init__(self, spot_key: str, n: int = SET_SIZE, names: list[str] | None = None, seed: int | None = None,
                 **kw: Any) -> None:
        super().__init__(**kw)
        self.spot_key, self.n, self.names = spot_key, n, names
        self.rng = random.Random(seed)
        self.results: list[DrillResult] = []
        self.spot: DrillSpot | None = None
        self.waiting = False      # hero to act
        self.graded = False
        self.finished = False
        self.legal: Any = None
        self.presets_all: list[Preset] = []
        self.set_id: int | None = None
        self.error = ""

    def compose(self) -> ComposeResult:
        yield Static(id="dr-title")
        yield TableView(id="dr-table")
        yield ActionBar(id="dr-actions")
        yield Input(placeholder="amount in bb, Enter to confirm", id="dr-custom")
        yield Static(id="dr-fb")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#dr-custom").display = False
        store = self._store()
        self.set_id = store.new_drill_set_id() if store is not None else None
        self._next_spot()

    def _store(self) -> Any:
        return getattr(self.app.controller, "store", lambda: None)()

    # ---- spots
    def _next_spot(self) -> None:
        if len(self.results) >= self.n:
            return self._finish()
        try:
            self.spot = generate_spot(self.spot_key, self.rng.randrange(2**31), self.names)
        except ValueError as e:
            self.error = str(e)
            self.query_one("#dr-fb", Static).update(Text(f"Couldn't set this spot up: {e}", style=th.BAD))
            return
        self.graded = False
        self.query_one("#dr-fb", Static).update("")
        spot = self.spot
        eng = spot.engine()
        lg = eng.legal()
        self.legal = lg
        evs = spot.history["events"]
        st = table_state(evs, hero=HERO, to_act=HERO)
        self.waiting = True
        row1: list[tuple[str, str]] = []
        me = st.seats[HERO]
        if lg.can_fold:
            row1.append(("fold", "Fold"))
        row1.append(("check", "Check") if lg.can_check else ("call", f"Call {fmt_bb(min(lg.call_amount, me.stack))}bb"))
        presets: list[Preset] = []
        self.presets_all = []
        if lg.min_raise_to is not None:
            row1.append(("raise", "Bet" if lg.call_amount == 0 else "Raise"))
            for i, (lab, amt) in enumerate(preset_sizes(st, HERO, lg.call_amount, lg.min_raise_to,
                                                        lg.max_raise_to, 1), 1):
                p = Preset(str(i), lab, amt, f"{lab} {fmt_bb(amt, 100)}")
                self.presets_all.append(p)
                if all(q.amount != amt for q in presets):
                    presets.append(p)
        self.query_one("#dr-actions", ActionBar).set_options(row1, presets)
        self.query_one("#dr-table", TableView).show(st, "", None, HERO)
        self._title()
        self._prefetch(spot)

    def _title(self) -> None:
        done = len(self.results)
        t = Text.assemble(("Practise  ", f"bold {th.ACCENT}"), (spot_question(self.spot_key), th.TEXT),
                          (f"   {min(done + 1, self.n)} of {self.n}", th.DIM))
        if self.results:
            sc = score(self.results)
            t.append(f"   lost {sc['avg_ev_loss_bb']:.2f} bb a spot · best play {sc['pct_best'] * 100:.0f}%", style=th.DIM)
        self.query_one("#dr-title", Static).update(t)

    @work(thread=True, group="drill-prefetch")
    def _prefetch(self, spot: DrillSpot) -> None:
        try:
            prefetch(spot, self.app.review_client() if self.app.solver_ok else None)
        except Exception:
            pass

    # ---- acting
    def _act(self, action: Action) -> None:
        if not self.waiting or self.spot is None:
            return
        self.waiting = False
        self.query_one("#dr-actions", ActionBar).reset()
        self.query_one("#dr-custom").display = False
        self.set_focus(None)
        self.query_one("#dr-fb", Static).update(Text("⠶ checking…", style=th.ACCENT))
        self._grade(self.spot, action)

    @work(thread=True, group="drill-grade", exclusive=True)
    def _grade(self, spot: DrillSpot, action: Action) -> None:
        client = self.app.review_client() if self.app.solver_ok else None
        res = grade(spot, action, client)
        if not get_current_worker().is_cancelled:
            self.app.call_from_thread(self._graded, spot, res)

    def _graded(self, spot: DrillSpot, res: DrillResult) -> None:
        self.results.append(res)
        self.graded = True
        store = self._store()
        if store is not None and self.set_id is not None:
            save_result(store, self.set_id, spot, res)
        self.query_one("#dr-fb", Static).update(self._feedback(res, spot))
        self._title()

    def _feedback(self, r: DrillResult, spot: DrillSpot) -> Text:
        out = Text()
        a = r.action
        out.append(f"You {a['kind']}" + (f" {fmt_bb(a['amount'])} bb" if a["kind"] == "raise" else "") + "   ",
                   style=f"bold {th.TEXT}")
        out.append("best play" if r.best else f"lost {r.ev_loss_bb:.2f} bb", style=th.GOOD if r.best else f"bold {th.BAD}")
        if r.approximate:
            out.append("  (estimate)", style=th.DIM)
        out.append("\n")
        d = r.detail
        if r.method == "solver" and "actions" in d:
            mix = "  ".join(f"{n} {m * 100:.0f}%" for n, m in zip(d["actions"], d["mix"]) if m >= 0.005)
            out.append(f"The solver plays  {mix}\n", style=th.TEXT)
            out.append(f"best {d['best_action']}   yours {d['chosen_action']}\n", style=th.DIM)
        elif "equity" in d:
            out.append(f"Chance to win {d['equity'] * 100:.0f}%, a call needs {d['required_equity'] * 100:.0f}%"
                       f"  ({'3+ players, ' if not spot.hu else ''}estimate)\n", style=th.TEXT)
        out.append("\n")
        out.append_text(keys_line(("enter", "next spot" if len(self.results) < self.n else "see your score"),
                                  ("esc", "stop")))
        return out

    def _finish(self) -> None:
        self.finished = True
        sc = score(self.results)
        self.query_one("#dr-actions", ActionBar).reset()
        self.query_one("#dr-fb", Static).update(Text.assemble(
            ("Set complete\n", f"bold {th.ACCENT}"),
            (f"Lost {sc['avg_ev_loss_bb']:.2f} bb a spot on average · best play {sc['pct_best'] * 100:.0f}% of the time"
             f" · {int(sc['n'])} spots\n\n", th.TEXT)) + keys_line(("enter", "back to progress")))

    # ---- keys
    def _has(self, kind: str) -> bool:
        return self.waiting and any(k == kind for k, _ in self.query_one("#dr-actions", ActionBar).row1)

    def action_back(self) -> None:
        self.app.pop_screen()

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
        bar = self.query_one("#dr-actions", ActionBar)
        if bar.row == 1 and bar.raise_selected:
            self._open_custom()
        else:
            bar.go_raise()

    def action_preset(self, i: int) -> None:
        if self._has("raise") and i <= len(self.presets_all):
            self._act(Action("raise", self.presets_all[i - 1].amount))

    def action_nav(self, dx: int, dy: int) -> None:
        self.query_one("#dr-actions", ActionBar).nav(dx, dy)

    def _open_custom(self) -> None:
        inp = self.query_one("#dr-custom", Input)
        inp.display = True
        inp.value = ""
        inp.focus()

    def action_confirm(self) -> None:
        if self.finished:
            return self.app.pop_screen()
        if self.graded:
            return self._next_spot()
        if not self.waiting or self.query_one("#dr-custom").display:
            return
        cur = self.query_one("#dr-actions", ActionBar).current()
        if cur is None:
            return
        k, amt = cur
        if k == "enter_raise":
            self.query_one("#dr-actions", ActionBar).nav(0, 1)
        elif k == "custom":
            self._open_custom()
        elif k == "raise":
            self._act(Action("raise", amt))
        else:
            self._act(Action(k))

    def on_input_submitted(self, ev: Input.Submitted) -> None:
        chips = parse_bb(ev.value, 100)
        if chips is None or self.legal is None or not self._has("raise"):
            return
        lg = self.legal
        self._act(Action("raise", max(lg.min_raise_to, min(lg.max_raise_to, chips))))

