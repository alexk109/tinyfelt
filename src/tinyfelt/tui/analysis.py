"""Analysis board (chess.com-style): set up any spot, study equity / solver strategy, cycle next cards, what-if,
save/load spots, play it out against the bots, drill it. Thin renderer over ``tinyfelt.analysis`` (all logic there).
Colours come from theme tokens only."""
from __future__ import annotations

import random
from dataclasses import replace
from typing import Any

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Input, OptionList, Static
from textual.widgets.option_list import Option

from tinyfelt.analysis.engine import Analysis, RunoutRow, analyze, runouts, what_if
from tinyfelt.analysis.equity import holdings
from tinyfelt.analysis.report import drill_key, format_what_if, spot_from_history
from tinyfelt.analysis.spot import Spot, SpotError, fmt_bb
from tinyfelt.coach.rangeview import cell_label

from .range_view import GridView, blend, range_view, render_grid, strategy_view
from .render import cards_plain
from . import theme as th

BARS = "▁▂▃▄▅▆▇█"
# (chart line, pot bb, stack bb behind each player, players) for the "pick a line" list
LINES = [
    ("BTN-open,BB-call", 5.5, 97.5), ("CO-open,BB-call", 5.5, 97.5), ("CO-open,BTN-call", 6.5, 97.5),
    ("UTG-open,BB-call", 5.5, 97.5), ("SB-open,BB-call", 6.0, 97.0), ("BTN-open,SB-call", 6.0, 97.5),
    ("BTN-open,BB-3bet,BTN-call", 22.5, 89.0), ("CO-open,BTN-3bet,CO-call", 17.5, 92.0),
    ("BTN-open,BB-3bet,BTN-4bet,BB-call", 50.0, 76.0),
]
DEFAULT_SPOT = ("Ks7d2c pot 5.5 hero BTN | BTN AhQh chart:BTN-open @97.5 | BB chart:BTN-open,BB-call @97.5")


def bar(x: float, width: int = 16) -> str:
    n = int(round(max(0.0, min(1.0, x)) * width))
    return "█" * n + "░" * (width - n)


def spark(vals: list[float]) -> str:
    top = max(vals) or 1.0
    return "".join(BARS[min(7, int(v / top * 7.999))] for v in vals)


def equity_view(title: str, class_eq: list[float], note: str = "") -> GridView:
    """Per-class equity: bad -> good ramp (dim = absent from the range)."""
    cells: list[list[tuple[str, str]]] = []
    for i in range(13):
        row = []
        for j in range(13):
            e = class_eq[i * 13 + j]
            row.append((cell_label(i, j), "" if e < 0 else blend([th.BAD, th.DIM, th.GOOD], [max(0.0, 1 - 2 * e), 1 - abs(2 * e - 1),
                                                                                       max(0.0, 2 * e - 1)])))
        cells.append(row)
    lg = Text()
    lg.append("equity  ", style=th.DIM)
    for k in range(5):
        e = k / 4
        c = blend([th.BAD, th.DIM, th.GOOD], [max(0.0, 1 - 2 * e), 1 - abs(2 * e - 1), max(0.0, 2 * e - 1)])
        lg.append(f" {k * 25:>3}% ", style=f"{th.BG} on {c}")
    return GridView(title, cells, lg, note)


def render_analysis(a: Analysis, sel: str) -> Text:
    t = Text()
    to_act = a.to_act or "none"
    t.append(f"{a.street.upper()}", style=f"bold {th.ACCENT}")
    t.append(f"  hero {a.hero}  to act {to_act}  pot {fmt_bb(a.pot_now)}bb", style=th.TEXT)
    if a.to_call:
        t.append(f"  call {fmt_bb(a.to_call)}bb needs {a.required_equity * 100:.0f}%", style=th.DIM)
    t.append("\n\n")
    eq = a.equity
    t.append(f"Equity  ({eq.method}, {eq.samples} {'boards' if eq.exact else 'samples'})\n", style=th.DIM)
    for p, e in eq.players.items():
        t.append(f"  {p:<4}", style=f"bold {th.ACCENT}" if p == sel else th.TEXT)
        t.append(bar(e.equity), style=th.GOOD if p == a.hero else th.DIM)
        t.append(f" {e.equity * 100:5.1f}%" + (f" ±{e.ci * 100:.1f}" if e.ci else ""), style=th.TEXT)
        t.append("  hero\n" if p == a.hero else "\n", style=th.DIM)
    pr = a.profiles.get(sel)
    if pr is not None and pr.classes:
        t.append(f"\n{sel} hands  (share · equity)", style=th.DIM)
        t.append(f"   avg {pr.mean_equity * 100:.0f}%{'  ~sampled' if pr.approx else ''}\n", style=th.FAINT)
        for k, v in list(pr.classes.items())[:7]:
            t.append(f"  {k:<14}{v['share'] * 100:4.0f}%  {v['equity'] * 100:3.0f}%\n", style=th.TEXT)
        for k, v in list(pr.draws.items())[:3]:
            t.append(f"  {k:<14}{v['share'] * 100:4.0f}%  {v['equity'] * 100:3.0f}%\n", style=th.ACCENT)
        t.append("  equity distribution  " + spark(pr.distribution) + "\n", style=th.DIM)
    s = a.strategy
    if s is not None:
        best = max(s.ev) if s.ev else 0.0
        t.append(f"\nSolver · {s.actor} to act  (expl {s.exploitability_pct:.1f}%{', cached' if s.cached else ''})\n",
                 style=f"bold {th.ACCENT}")
        for n, f, e in zip(s.actions, s.freq, s.ev):
            t.append(f"  {n:<12}", style=th.TEXT)
            t.append(bar(f, 12), style=th.ACCENT)
            t.append(f" {f * 100:4.0f}%  {(e - best) / 100:+.2f}bb\n", style=th.TEXT)
        if s.hand:
            h = s.hand
            t.append(f"\n{h.hand} mix  ", style=th.DIM)
            t.append(" ".join(f"{n} {m * 100:.0f}%" for n, m in zip(h.actions, h.mix) if m >= 0.005) + "\n", style=th.TEXT)
            t.append("  EV loss  " + "  ".join(f"{n} {l / 100:.2f}bb" for n, l in zip(h.actions, h.loss)) + "\n",
                     style=th.DIM)
            t.append(f"  best: {h.best}\n", style=th.GOOD)
        t.append("  (EVs are differences between actions)\n", style=th.FAINT)
    if a.suggestion:
        t.append(f"\n{a.suggestion}\n", style=th.TEXT)
        t.append("  approximate heuristic, not a solver result\n", style=th.FAINT)
    for n in a.notes:
        t.append(f"\n· {n}", style=th.DIM)
    return t


class LinePicker(Screen[str]):
    BINDINGS = [Binding("escape", "dismiss_none", "Back")]

    def compose(self) -> ComposeResult:
        yield Static(Text("Pick a preflop line (ranges come from the charts)", style=f"bold {th.ACCENT}"), classes="title")
        yield OptionList(*[Option(l.replace("-", " ").replace(",", ", "), id=str(i)) for i, (l, _, _) in enumerate(LINES)])
        yield Footer()

    def on_option_list_option_selected(self, ev: OptionList.OptionSelected) -> None:
        self.dismiss(LINES[int(ev.option.id)][0])

    def action_dismiss_none(self) -> None:
        self.dismiss("")


class LibraryScreen(Screen[Spot | None]):
    BINDINGS = [Binding("escape", "back", "Back"), Binding("x", "delete", "Delete"), Binding("delete", "delete", show=False)]

    def __init__(self, store: Any) -> None:
        super().__init__()
        self.store = store
        self.rows: list[dict[str, Any]] = []

    def compose(self) -> ComposeResult:
        yield Static(Text("Saved spots   enter load · x delete · esc back", style=f"bold {th.ACCENT}"), classes="title")
        yield OptionList(id="lib")
        yield Footer()

    def on_mount(self) -> None:
        self._fill()

    def _fill(self) -> None:
        ol = self.query_one("#lib", OptionList)
        ol.clear_options()
        self.rows = self.store.list_spots()
        for i, r in enumerate(self.rows):
            ol.add_option(Option(f"{r['name']:<18} {Spot.from_dict(r['spot']).to_text()[:70]}", id=str(i)))
        if not self.rows:
            ol.add_option(Option("(none yet: press s on the board to save)", disabled=True))
        ol.focus()

    def on_option_list_option_selected(self, ev: OptionList.OptionSelected) -> None:
        if self.rows:
            r = self.rows[int(ev.option.id)]
            self.dismiss(Spot.from_dict({**r["spot"], "name": r["name"]}))

    def action_delete(self) -> None:
        ol = self.query_one("#lib", OptionList)
        if self.rows and ol.highlighted is not None:
            self.store.delete_spot(self.rows[ol.highlighted]["name"])
            self._fill()

    def action_back(self) -> None:
        self.dismiss(None)


class RunoutScreen(Screen[str]):
    """Every possible next card, sorted by hero's equity change; Enter solves the highlighted card's strategy."""
    BINDINGS = [Binding("escape", "back", "Back"), Binding("u", "use", "Use card"),
                Binding("enter", "solve", "Solve strategy")]

    def __init__(self, spot: Spot, client: Any) -> None:
        super().__init__()
        self.spot, self.client = spot, client
        self.rows: list[RunoutRow] = []

    def compose(self) -> ComposeResult:
        yield Static(id="ro-title", classes="title")
        yield DataTable(id="ro", cursor_type="row")
        yield Static(id="ro-detail", classes="hint")
        yield Footer()

    def on_mount(self) -> None:
        hero = self.spot.hero_pos
        self.query_one("#ro-title", Static).update(Text.assemble(
            ("Next card", f"bold {th.ACCENT}"), (f"   {hero} equity, best first · enter solve · u use · esc back", th.DIM)))
        t = self.query_one(DataTable)
        t.add_columns("card", f"{hero} eq", "Δ", "strategy")
        t.focus()
        self._load()

    @work(thread=True, exclusive=True, group="runouts")
    def _load(self) -> None:
        rows = runouts(self.spot, self.client)
        self.app.call_from_thread(self._fill, rows)

    def _fill(self, rows: list[RunoutRow]) -> None:
        self.rows = rows
        hero = self.spot.hero_pos
        t = self.query_one(DataTable)
        for r in rows:
            t.add_row(cards_plain([r.card]), f"{r.equity.get(hero, 0) * 100:.1f}%",
                      Text(f"{r.delta * 100:+.1f}", style=th.GOOD if r.delta > 0.005 else th.BAD if r.delta < -0.005 else th.DIM),
                      "", key=r.card)

    def action_solve(self) -> None:
        t = self.query_one(DataTable)
        if not self.rows or self.client is None:
            self.query_one("#ro-detail", Static).update(Text("no solver available", style=th.DIM))
            return
        row = self.rows[t.cursor_row]
        self.query_one("#ro-detail", Static).update(Text(f"solving {row.card}…", style=th.ACCENT))
        self._solve(row.card)

    @work(thread=True, exclusive=True, group="ro-solve")
    def _solve(self, card: str) -> None:
        try:
            a = analyze(self.spot.next_street(card), self.client, samples=2000, profile=False, iterations=40, timeout=30.0)
        except SpotError as e:
            self.app.call_from_thread(self._solved, card, str(e))
            return
        s = a.strategy
        txt = " ".join(f"{n} {f * 100:.0f}%" for n, f in zip(s.actions, s.freq)) if s else (a.notes[0] if a.notes else "no solver strategy")
        self.app.call_from_thread(self._solved, card, txt)

    def _solved(self, card: str, txt: str) -> None:
        self.query_one(DataTable).update_cell(card, "strategy", txt)
        self.query_one("#ro-detail", Static).update(Text(f"{card}: {txt}", style=th.TEXT))

    def action_use(self) -> None:
        if self.rows:
            self.dismiss(self.rows[self.query_one(DataTable).cursor_row].card)

    def action_back(self) -> None:
        self.dismiss("")


class AnalysisScreen(Screen):
    DEFAULT_CSS = """
    AnalysisScreen #an-main { height: 1fr; }
    AnalysisScreen #an-left { width: 62; padding: 1 2; }
    AnalysisScreen #an-right { padding: 1 2; }
    AnalysisScreen #an-input { height: 1; border: none; padding: 0 2; }
    AnalysisScreen #an-msg { height: 1; padding: 0 2; }
    """
    BINDINGS = [
        Binding("escape", "back", "Back"), Binding("e", "edit('spot')", "Edit"), Binding("a", "run", "Analyze"),
        Binding("g", "grid_mode", "Grid"), Binding("tab", "player(1)", "Player"),
        Binding("n", "next_card", "Next card"), Binding("w", "edit('whatif')", "What-if"),
        Binding("p", "play", "Play it out"), Binding("c", "line", "Chart line"), Binding("s", "edit('save')", "Save"),
        Binding("l", "library", "Load"), Binding("d", "drill", "Drill"), Binding("q", "back", show=False),
    ]
    MODES = ["strategy", "equity", "range"]

    def __init__(self, spot: Spot | None = None, **kw: Any) -> None:
        super().__init__(**kw)
        self.spot = spot or Spot.parse_text(DEFAULT_SPOT)
        self.analysis: Analysis | None = None
        self.mode = 0
        self.sel = ""
        self.input_mode = "spot"
        self._tok = 0

    def compose(self) -> ComposeResult:
        yield Static(Text("Analysis board", style=f"bold {th.ACCENT}"), classes="title")
        with Horizontal(id="an-main"):
            with Vertical(id="an-left"):
                yield Static(id="an-spot")
                yield Static(id="an-grid")
            with VerticalScroll(id="an-right"):
                yield Static(id="an-res")
        yield Static(id="an-msg")
        yield Input(id="an-input")
        yield Footer()

    @property
    def client(self) -> Any:
        return self.app.review_client() if getattr(self.app, "solver_ok", False) else None

    def on_mount(self) -> None:
        inp = self.query_one("#an-input", Input)
        inp.styles.background = th.BG
        inp.styles.color = th.TEXT
        inp.display = False
        self._summary()
        self.action_run()

    # ---------------------------------------------------------------- state
    def _msg(self, text: str, bad: bool = False) -> None:
        self.query_one("#an-msg", Static).update(Text(text, style=th.BAD if bad else th.DIM))

    def _summary(self) -> None:
        s = self.spot
        t = Text()
        t.append("board  ", style=th.DIM)
        t.append_text(cards_plain(s.board_cards) if s.board_cards else Text("(preflop)", style=th.DIM))
        t.append(f"   pot {fmt_bb(s.pot)}bb\n", style=th.TEXT)
        for p in s.ordered():
            t.append(f"{p.position:<4}", style=f"bold {th.ACCENT}" if p.position == self.sel else th.TEXT)
            t.append_text(cards_plain(p.hole_cards()) if p.hole else Text("  --  ", style=th.FAINT))
            t.append(f"  {fmt_bb(p.stack)}bb", style=th.DIM)
            if p.range:
                t.append("  " + (p.range if len(p.range) < 26 else p.range[:25] + "…"), style=th.DIM)
            t.append("  hero" if p.position == s.hero_pos else "", style=th.GOOD)
            t.append("\n")
        if s.history:
            t.append("action  " + " ".join(f"{a.position}:{a.kind}" + (f" {fmt_bb(a.amount)}" if a.kind == "raise" else "")
                                            for a in s.history) + "\n", style=th.DIM)
        else:
            t.append("action  start of street\n", style=th.DIM)
        self.query_one("#an-spot", Static).update(t)

    def set_spot(self, spot: Spot) -> None:
        self.spot = spot
        if self.sel not in spot.positions:
            self.sel = spot.hero_pos
        self._summary()
        self.action_run()

    # ---------------------------------------------------------------- analysis
    def action_run(self) -> None:
        probs = self.spot.problems()
        if probs:
            self._msg("; ".join(probs), bad=True)
            return
        self._msg("analyzing…")
        self._tok += 1
        self._analyze(self.spot, self._tok)

    @work(thread=True, exclusive=True, group="analysis")
    def _analyze(self, spot: Spot, tok: int) -> None:
        try:
            a = analyze(spot, self.client, samples=20000)
        except Exception as e:  # never kill the UI over an analysis error
            self.app.call_from_thread(self._msg, f"analysis failed: {e}", True)
            return
        self.app.call_from_thread(self._done, a, tok)

    def _done(self, a: Analysis, tok: int) -> None:
        if tok != self._tok:
            return
        self.analysis = a
        if self.sel not in a.profiles and self.sel not in a.equity.players:
            self.sel = a.hero
        self._msg("")
        self._draw()

    def _draw(self) -> None:
        a = self.analysis
        if a is None:
            return
        if not self.sel:
            self.sel = a.hero
        self._summary()
        self.query_one("#an-res", Static).update(render_analysis(a, self.sel))
        mode = self.MODES[self.mode]
        view: GridView | None = None
        pr = a.profiles.get(self.sel)
        if mode == "strategy" and a.strategy is not None:
            view = strategy_view(f"{a.strategy.actor} strategy", a.strategy.grid)
        elif mode == "equity" and pr is not None and any(e >= 0 for e in pr.class_equity):
            view = equity_view(f"{self.sel} equity by hand class", pr.class_equity,
                               f"vs the other player(s)  avg {pr.mean_equity * 100:.0f}%")
        else:
            try:
                view = range_view(f"{self.sel} range", holdings(self.spot)[self.sel])
            except (SpotError, KeyError):
                view = None
        t = Text()
        if view is not None:
            t.append(f"grid: {mode}   (g to switch, tab = player)\n", style=th.FAINT)
            t.append_text(render_grid(view))
        self.query_one("#an-grid", Static).update(t)

    def action_grid_mode(self) -> None:
        self.mode = (self.mode + 1) % len(self.MODES)
        self._draw()

    def action_player(self, d: int) -> None:
        pos = self.spot.positions
        if pos:
            self.sel = pos[(pos.index(self.sel) + d) % len(pos)] if self.sel in pos else pos[0]
            self._draw()

    # ---------------------------------------------------------------- input line
    def action_edit(self, mode: str) -> None:
        self.input_mode = mode
        inp = self.query_one("#an-input", Input)
        inp.display = True
        inp.placeholder = {"spot": "spot text (see CLI docs) · enter applies · esc cancels",
                           "whatif": "what-if: board=Ks7d2c3h  or  sizes=bet=33%  range:BB=22+ …",
                           "save": "name to save this spot as"}[mode]
        inp.value = self.spot.to_text() if mode == "spot" else self.spot.name if mode == "save" else ""
        inp.focus()

    def on_input_submitted(self, ev: Input.Submitted) -> None:
        text = ev.value.strip()
        self._close_input()
        try:
            if self.input_mode == "spot":
                self.set_spot(Spot.parse_text(text).validate())
            elif self.input_mode == "save" and text:
                self.spot.name = text
                self._store().save_spot(text, self.spot.to_dict())
                self._msg(f"saved {text!r}")
            elif self.input_mode == "whatif" and text:
                ch = {}
                for tok in text.split():
                    k, _, v = tok.partition("=")
                    ch[k] = v
                self._msg("what-if…")
                self._what_if(self.spot, ch)
        except SpotError as e:
            self._msg(str(e), bad=True)

    def _close_input(self) -> None:
        inp = self.query_one("#an-input", Input)
        inp.display = False
        self.set_focus(None)

    @work(thread=True, exclusive=True, group="whatif")
    def _what_if(self, spot: Spot, ch: dict[str, str]) -> None:
        try:
            w = what_if(spot, ch, self.client, samples=15000, profile=False)
            txt = Text(format_what_if(w), style=th.TEXT)
        except (SpotError, KeyError, ValueError) as e:
            self.app.call_from_thread(self._msg, f"what-if: {e}", True)
            return
        self.app.call_from_thread(self._what_if_done, txt)

    def _what_if_done(self, txt: Text) -> None:
        self._msg("what-if shown on the right (a to return to the normal analysis)")
        self.query_one("#an-res", Static).update(txt)

    def _store(self) -> Any:
        from tinyfelt.config import load_config
        from tinyfelt.store import Store
        return Store.open(load_config().resolved_db_path)

    # ---------------------------------------------------------------- actions
    def action_back(self) -> None:
        inp = self.query_one("#an-input", Input)
        if inp.display:
            self._close_input()
        else:
            self.app.pop_screen()

    def action_line(self) -> None:
        def picked(line: str | None) -> None:
            if not line:
                return
            _, pot, stack = next(x for x in LINES if x[0] == line)
            from tinyfelt.analysis.spot import parse_line
            ps = []
            for pos in dict.fromkeys(p for p, _ in parse_line(line)):
                ps.append(f"{pos} chart:{line} @{stack}")
            rng = random.Random()
            deck = [r + s for r in "23456789TJQKA" for s in "shdc"]
            board = "".join(rng.sample(deck, 3))
            text = f"{board} pot {pot} hero {parse_line(line)[-1][0]} | " + " | ".join(ps)
            try:
                self.set_spot(Spot.parse_text(text).validate())
            except SpotError as e:
                self._msg(str(e), bad=True)
        self.app.push_screen(LinePicker(), picked)

    def action_library(self) -> None:
        def loaded(sp: Spot | None) -> None:
            if sp is not None:
                self.set_spot(sp)
        self.app.push_screen(LibraryScreen(self._store()), loaded)

    def action_next_card(self) -> None:
        if len(self.spot.board_cards) not in (3, 4):
            self._msg("next card needs a flop or turn board", bad=True)
            return
        try:
            self.spot.next_street("2s" if "2s" not in self.spot.board_cards else "3s")  # validates the betting state
        except SpotError as e:
            if "already in use" not in str(e):
                self._msg(str(e), bad=True)
                return

        def picked(card: str | None) -> None:
            if card:
                try:
                    self.set_spot(self.spot.next_street(card))
                except SpotError as e:
                    self._msg(str(e), bad=True)
        self.app.push_screen(RunoutScreen(self.spot, self.client), picked)

    def action_play(self) -> None:
        play_spot(self.app, self.spot)

    def action_drill(self) -> None:
        key = drill_key(self.spot)
        if key is None:
            self._msg("no matching drill for this spot (needs a flop/turn/river single-raised, 3bet or 4bet pot)", bad=True)
            return
        from .drill import DrillScreen
        self.app.push_screen(DrillScreen(key))


def play_spot(app: Any, spot: Spot) -> None:
    """Start a table at this spot: hero (seat 0) vs bots playing the other positions."""
    from tinyfelt.analysis.playout import build_engine
    from tinyfelt.game.game import Game

    from .app import TableScreen
    from .controller import LocalController
    from .driver import make_bot

    try:
        eng, info = build_engine(spot, seed=random.randrange(1 << 30))
    except SpotError as e:
        app.notify(str(e), severity="error")
        return
    if info.pot_rounded:
        app.notify(f"pot rounded to {fmt_bb(info.start_pot)}bb (equal contributions)")
    settings = replace(app.settings, mode="hu" if eng.n == 2 else "6max")
    n = eng.n

    def factory(s: Any, seed: int, client: Any) -> Game:
        seats = [None] + [make_bot(s.styles[(i - 1) % len(s.styles)], seed * 31 + i, s.solver, client, s.perf,
                                   flop=n == 2) for i in range(1, n)]
        g = Game(n, seats, stack=max(eng.start_stacks), seed=seed, bb=s.bb, store=None)
        g.preset = eng
        return g

    if getattr(app, "_own_ctl", True):
        app.controller.close()
    app.settings = settings
    app.controller = LocalController(settings, None, None, app._ctl_args[2], game_factory=factory)
    app.solver_ok = bool(app.controller.capabilities()["solver"])
    while len(app.screen_stack) > 2:
        app.pop_screen()
    app.switch_screen(TableScreen())


def open_from_replay(app: Any, hist: dict[str, Any], idx: int, hero: int) -> None:
    """Replay key: analyze the moment after event `idx` (hero's cards known, opponents as tracked ranges)."""
    try:
        sp = spot_from_history(hist, idx, hero).validate()
    except SpotError as e:
        app.notify(str(e), severity="warning")
        return
    app.push_screen(AnalysisScreen(sp))
