"""Analysis board (chess.com-style): point at a row, press Enter, pick. Cards come from a 52-card picker, ranges from
presets or by painting the 13x13 grid; results are pictures (chance-to-win bars, a coloured action grid, per-action
value bars, made/draw/air bars, a next-card heat strip). Plus what-if, save/load, play it out, drill.
Thin renderer over ``tinyfelt.analysis`` (all logic there). Plain-language labels with a terms key (tui/ui.py);
colours come from theme tokens only (`th.X`, `$t-*` in CSS)."""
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
from textual.widgets import Footer, Input, OptionList, Static
from textual.widgets.option_list import Option

from tinyfelt.analysis.engine import Analysis, RunoutRow, analyze, runouts, what_if
from tinyfelt.analysis.equity import holdings
from tinyfelt.analysis.report import drill_key, format_what_if, spot_from_history
from tinyfelt.analysis.setup import (LINES, action_options, default_positions, hand_class, heuristic_grid, line_label,
                                     new_spot, random_flop, range_label, range_presets, spot_from_line)
from tinyfelt.analysis.spot import Spot, SpotError, fmt_bb, parse_bb
from tinyfelt.bots.solver_policy import parse_action
from tinyfelt.coach.rangeview import GRID_RANKS, cell_label
from tinyfelt.ranges.range import norm_combo

from . import theme as th
from .pickers import CardPicker, ChoiceScreen, RangePainter, delta_bg
from .range_view import GridView, action_colors, blend, contrast, range_view, render_grid, strategy_view
from .render import SUIT_SYM, action_words, cards_plain
from .ui import STREETS, glossary, keys_line

DEFAULT_SPOT = "Ks7d2c pot 5.5 hero BTN | BTN AhQh chart:BTN-open @97.5 | BB chart:BTN-open,BB-call @97.5"
SUITS = "shdc"
HINT_EXAMPLE = "An example spot. Up/down picks a row, Enter changes it, t builds your own."


def bar(x: float, width: int = 16) -> str:
    n = int(round(max(0.0, min(1.0, x)) * width))
    return "█" * n + "░" * (width - n)


def _ramp(e: float) -> str:
    """bad -> neutral -> good for an equity 0..1, shaded toward the page like the range view (never a solid wall)."""
    col = blend([th.BAD, th.DIM, th.GOOD], [max(0.0, 1 - 2 * e), 1 - abs(2 * e - 1), max(0.0, 2 * e - 1)])
    return blend([th.BG, col], [0.35, 0.65])


def equity_view(title: str, class_eq: list[float], note: str = "") -> GridView:
    """Per-class equity: bad -> good ramp (empty = absent from the range)."""
    cells: list[list[tuple[str, str]]] = []
    for i in range(13):
        row = []
        for j in range(13):
            e = class_eq[i * 13 + j]
            row.append((cell_label(i, j), "" if e < 0 else _ramp(e)))
        cells.append(row)
    lg = Text()
    lg.append("chance to win  ", style=th.DIM)
    for k in range(5):
        lg.append(f" {k * 25:>3}% ", style=f"{th.TEXT} on {_ramp(k / 4)}")
    return GridView(title, cells, lg, note)


def _head(t: Text, label: str, extra: str = "") -> None:
    t.append(label, style=f"bold {th.TEXT}")
    if extra:
        t.append("   " + extra, style=th.DIM)
    t.append("\n")


def _kind_color(action: str) -> str:
    fold, passive, aggr = action_colors()
    k, _ = parse_action(action)
    return fold if k == "fold" else passive if k in ("check", "call") else aggr


def stacked(parts: list[tuple[float, str]], width: int = 24) -> Text:
    """One bar split into coloured segments (fractions that add up to ~1)."""
    out = Text()
    used = 0
    for i, (f, col) in enumerate(parts):
        n = width - used if i == len(parts) - 1 else int(round(f * width))
        n = max(0, min(n, width - used))
        out.append("█" * n, style=col)
        used += n
    return out


def heat_grid(rows: list[RunoutRow], base: dict[str, float]) -> dict[str, dict[str, float]]:
    """card -> {player: chance-to-win change} for the next-card strip and picker."""
    return {r.card: {p: e - base.get(p, e) for p, e in r.equity.items()} for r in rows}


def render_heat(heat: dict[str, dict[str, float]], who: str, dead: set[str]) -> Text:
    """Next-card strip: suits as rows, ranks as columns, each card shaded by what it does to `who`."""
    t = Text()
    t.append("      " + "".join(f" {r}  " for r in GRID_RANKS) + "\n", style=th.DIM)
    for s in SUITS:
        t.append(f"  {SUIT_SYM[s]}   ", style=th.SUIT_RED if s in "hd" else th.TEXT)
        for r in GRID_RANKS:
            card = r + s
            if card in heat:
                bg = delta_bg(heat[card].get(who, 0.0))
                t.append(f" {r}  ", style=f"{contrast(bg)} on {bg}")
            else:
                t.append("    ", style=f"on {th.GHOST}" if card in dead else "")
        t.append("\n")
    t.append("  key  ", style=th.FAINT)
    t.append(" hurts ", style=f"{th.TEXT} on {delta_bg(-0.2)}")
    t.append(" same ", style=f"{th.TEXT} on {th.BG}")
    t.append(" helps ", style=f"{th.TEXT} on {delta_bg(0.2)}")
    return t


NOTE_WORDS = [  # engine notes -> plain words (prefix match)
    ("solver not run", "No solver on this screen (it is off in Settings or not installed): the advice is a rule of "
                       "thumb from the chance to win."),
    ("solver skipped", "The solver was skipped: the advice is a rule of thumb from the chance to win."),
    ("solver unavailable", "The solver couldn't answer this spot: the advice is a rule of thumb from the chance to win."),
    ("preflop spots are not solved", "Before the flop the solver isn't used: only the chance to win is shown."),
    ("solver strategy needs a heads-up", "The solver only works with two players left: the advice is a rule of thumb."),
    ("betting is closed", "Betting on this street is finished: press n to deal the next card."),
    ("multiway", "With three or more players only a rough rule of thumb is available."),
    ("strategy shown is for", ""),            # said in the summary already
    ("no stack or pot", "Nobody has chips left to bet: nothing to decide."),
]


def plain_note(n: str) -> str:
    for k, v in NOTE_WORDS:
        if n.startswith(k):
            return v
    return n


def _verdict_word(e: float, fair: float) -> str:
    if e >= fair + 0.25:
        return "well ahead"
    if e >= fair + 0.06:
        return "ahead"
    if e > fair - 0.06:
        return "about even"
    if e > fair - 0.25:
        return "behind"
    return "well behind"


def summary(a: Analysis, spot: Spot) -> Text:
    """'In short': the page's numbers as a few plain sentences, written for the hero."""
    t = Text()
    hero = a.hero
    eq = a.equity.players
    others = [p for p in eq if p != hero]
    p = spot.player(hero)
    t.append(f"  You are {hero}", style=th.TEXT)
    if p.hole:
        t.append(" with ", style=th.TEXT)
        t.append_text(cards_plain(p.hole_cards()))
        pr = a.profiles.get(hero)
        if pr is not None and pr.classes and spot.board_cards:
            t.append(f": {next(iter(pr.classes))}", style=th.TEXT)
            if pr.draws:
                t.append(f" + {next(iter(pr.draws))}", style=th.TEXT)
    t.append(".\n", style=th.TEXT)
    if hero in eq and others:
        e = eq[hero].equity
        fair = 1 / (len(others) + 1)
        vs = f"{others[0]}'s likely hands" if len(others) == 1 else f"the other {len(others)} players' likely hands"
        t.append(f"  Against {vs} you win about {e * 100:.0f}% of the time: ", style=th.TEXT)
        w = _verdict_word(e, fair)
        t.append(w, style=f"bold {th.GOOD if 'ahead' in w else th.BAD if 'behind' in w else th.TEXT}")
        t.append(".\n", style=th.TEXT)
    for o in others:
        b = a.profiles.get(o).buckets if a.profiles.get(o) else None
        if b:
            t.append(f"  {o} has a pair or better {b['made'] * 100:.0f}% of the time, a draw {b['draw'] * 100:.0f}%, "
                     f"nothing {b['air'] * 100:.0f}%.\n", style=th.TEXT)
    if a.to_act is None:
        t.append("  Betting on this street is over: press n to deal the next card.\n", style=th.TEXT)
    elif a.to_act == hero:
        t.append("  It's your turn.", style=f"bold {th.TEXT}")
        if a.to_call and a.required_equity is not None and hero in eq:
            e, need = eq[hero].equity, a.required_equity
            t.append(f" Calling costs {fmt_bb(a.to_call)} bb into a {fmt_bb(a.pot_now)} bb pot, so you need to win "
                     f"{need * 100:.0f}% to break even; you win {e * 100:.0f}%", style=th.TEXT)
            t.append(" (enough)" if e >= need else " (not enough, before future streets)",
                     style=th.GOOD if e >= need else th.BAD)
            t.append(".", style=th.TEXT)
        t.append("\n")
    else:
        t.append(f"  It's {a.to_act}'s turn, not yours. Enter on 'So far' sets what they do.\n", style=th.TEXT)
    s = a.strategy
    if s is not None and s.hand is not None:
        h = s.hand
        i = h.actions.index(h.best)
        t.append("  Solver: ", style=f"bold {th.ACCENT}")
        t.append(f"with this hand {s.actor} should {action_words(h.best)} ({h.mix[i] * 100:.0f}% of the time)", style=th.TEXT)
        worst = max(range(len(h.loss)), key=lambda j: h.loss[j]) if h.loss else None
        if worst is not None and h.loss[worst] >= 5:
            t.append(f"; {action_words(h.actions[worst])} would cost {h.loss[worst] / 100:.2f} bb", style=th.TEXT)
        t.append(".\n", style=th.TEXT)
    elif s is not None:
        t.append(f"  The solver chart below is how {s.actor} plays all of their possible hands here.\n", style=th.TEXT)
    elif a.suggestion:
        play, _, why = a.suggestion.partition(": ")
        t.append("  Rule of thumb for you: ", style=f"bold {th.ACCENT}")
        t.append(play, style=f"bold {th.TEXT}")
        t.append((f" ({why})" if why else "") + ".\n", style=th.TEXT)
    return t


def render_analysis(a: Analysis, sel: str, heat: dict[str, dict[str, float]] | None = None,
                    dead: set[str] | None = None) -> Text:
    """The right-hand panel: a plain summary first, then the numbers behind it, each with a line saying what it is."""
    spot = Spot.from_dict(a.spot)
    t = Text()
    t.append(STREETS.get(a.street, a.street.capitalize()), style=f"bold {th.ACCENT}")
    t.append(f"   pot {fmt_bb(a.pot_now)} bb", style=th.TEXT)
    t.append("\n\n")
    _head(t, "In short")
    t.append_text(summary(a, spot))
    t.append("\n")

    def cap(text: str) -> None:
        t.append(f"  {text}\n", style=th.FAINT)

    eq = a.equity
    _head(t, "Chance to win", "if the hands were shown down now" if a.street == "river"
          else "if all the remaining cards were dealt out now")
    cap("❯ marks the player picked on the left (tab switches)" + ("" if eq.exact else
        f"; estimated from {eq.samples:,} random deals"))
    for p, e in eq.players.items():
        t.append("❯ " if p == sel else "  ", style=th.ACCENT)
        t.append(f"{p:<4}", style=f"bold {th.ACCENT}" if p == sel else th.TEXT)
        t.append(bar(e.equity, 24), style=th.GOOD if p == a.hero else th.DIM)
        t.append(f" {e.equity * 100:5.1f}%" + (f" ±{e.ci * 100:.1f}" if e.ci else ""), style=th.TEXT)
        t.append("  you\n" if p == a.hero else "\n", style=th.DIM)
    prof = {p: pr for p, pr in a.profiles.items() if pr.buckets}
    if prof:
        t.append("\n")
        _head(t, "How strong the hands are", "share of each player's possible hands")
        t.append("  key  ", style=th.FAINT)
        t.append("█ pair or better ", style=th.GOOD)
        t.append("█ draw ", style=th.ACCENT)
        t.append("█ nothing yet\n", style=th.FAINT)
        for p, pr in prof.items():
            b = pr.buckets
            t.append("❯ " if p == sel else "  ", style=th.ACCENT)
            t.append(f"{p:<4}", style=f"bold {th.ACCENT}" if p == sel else th.TEXT)
            t.append_text(stacked([(b["made"], th.GOOD), (b["draw"], th.ACCENT), (b["air"], th.FAINT)]))
            t.append(f"  pair+ {b['made'] * 100:.0f}%  draw {b['draw'] * 100:.0f}%  nothing {b['air'] * 100:.0f}%\n",
                     style=th.TEXT)
    pr = a.profiles.get(sel)
    if pr is not None and pr.classes and len(pr.classes) + len(pr.draws) > 1:
        t.append("\n")
        _head(t, f"{sel}'s possible hands, by type")
        t.append(f"  {'':<16}{'how often':>9}  {'wins':>5}\n", style=th.FAINT)
        for k, v in list(pr.classes.items())[:6]:
            t.append(f"  {k:<16}{v['share'] * 100:8.0f}%  {v['equity'] * 100:4.0f}%\n", style=th.TEXT)
        for k, v in list(pr.draws.items())[:3]:
            t.append(f"  {k:<16}{v['share'] * 100:8.0f}%  {v['equity'] * 100:4.0f}%\n", style=th.ACCENT)
        cap(f"on average {sel} wins {pr.mean_equity * 100:.0f}%" + ("  (estimated)" if pr.approx else ""))
    s = a.strategy
    if s is not None:
        best = max(s.ev) if s.ev else 0.0
        t.append("\n")
        _head(t, f"How the solver plays {s.actor}'s whole range")
        cap("how often each play is chosen · how much worse it does than the best, on average")
        for n, f, e in zip(s.actions, s.freq, s.ev):
            t.append(f"  {action_words(n):<16}", style=th.TEXT)
            t.append(bar(f, 16), style=_kind_color(n))
            t.append(f" {f * 100:4.0f}%  ", style=th.TEXT)
            t.append("best" if e >= best else f"-{(best - e) / 100:.2f} bb", style=th.GOOD if e >= best else th.DIM)
            t.append("\n")
        if s.hand:
            h = s.hand
            t.append("\n")
            _head(t, f"With {h.hand} exactly")
            cap("how often the solver picks each play with this hand · what each costs vs the best")
            for n, m, lo in zip(h.actions, h.mix, h.loss):
                t.append(f"  {action_words(n):<16}", style=th.TEXT if n == h.best else th.DIM)
                t.append(bar(m, 16), style=_kind_color(n))
                t.append(f" {m * 100:4.0f}%  ", style=th.TEXT)
                t.append("best" if n == h.best else f"-{lo / 100:.2f} bb", style=th.GOOD if n == h.best else th.BAD)
                t.append("\n")
        cap(f"solver accuracy: within {s.exploitability_pct:.1f}% of perfect play" + (" (saved result)" if s.cached else ""))
    if heat:
        who = sel if sel in next(iter(heat.values())) else a.hero
        t.append("\n")
        _head(t, f"Which {'river' if a.street == 'turn' else 'turn'} card is good for {who}")
        cap("each card coloured by how it changes their chance to win; blank = card already out")
        t.append_text(render_heat(heat, who, dead or set()))
        t.append("\n")
    notes = [w for w in (plain_note(n) for n in a.notes) if w]
    if notes:
        t.append("\n")
        _head(t, "Good to know")
        for n in notes:
            t.append(f"  · {n}\n", style=th.DIM)
    terms = ["equity", "range"] + (["needs"] if a.to_call else []) + \
        (["solver"] + (["mix", "EV loss"] if s is not None and s.hand else []) if s is not None else [])
    t.append("\n")
    _head(t, "Terms")
    t.append_text(glossary(terms))
    return t


class _ListScreen(Screen[Any]):
    """Shared skeleton: title line, an OptionList, a footer. Enter is the list's own select."""

    def action_noop(self) -> None:
        """Enter is handled by the list; the binding only labels it in the footer."""


class LibraryScreen(_ListScreen):
    BINDINGS = [Binding("escape", "back", "back"), Binding("enter", "noop", "load"), Binding("x", "delete", "delete"),
                Binding("delete", "delete", show=False)]

    def __init__(self, store: Any) -> None:
        super().__init__()
        self.store = store
        self.rows: list[dict[str, Any]] = []

    def compose(self) -> ComposeResult:
        yield Static(Text.assemble(("Saved spots", f"bold {th.ACCENT}"), ("    your own library", th.DIM)), classes="title")
        yield OptionList(id="lib")
        yield Footer()

    def on_mount(self) -> None:
        self._fill()

    def _fill(self) -> None:
        ol = self.query_one("#lib", OptionList)
        ol.clear_options()
        self.rows = self.store.list_spots()
        for i, r in enumerate(self.rows):
            ol.add_option(Option(Text.assemble((f"{r['name']:<18} ", th.TEXT),
                                               (Spot.from_dict(r["spot"]).to_text()[:70], th.DIM)), id=str(i)))
        if not self.rows:
            ol.add_option(Option(Text("No saved spots yet. On the board, press s to save the one you are looking at.",
                                      style=th.DIM), disabled=True))
        ol.focus()

    def restyle(self) -> None:
        self._fill()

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


class AnalysisScreen(Screen):
    DEFAULT_CSS = """
    AnalysisScreen #an-main { height: 1fr; }
    AnalysisScreen #an-left { width: 62; padding: 1 2; }
    AnalysisScreen #an-right { padding: 1 2; border-left: solid $t-rule; }
    AnalysisScreen #an-keys { height: auto; margin-top: 1; }
    AnalysisScreen #an-input { height: 2; margin: 0 2; border: none; border-bottom: solid $t-line; padding: 0;
                               background: $t-bg; color: $t-text; }
    AnalysisScreen #an-input:focus { border-bottom: solid $t-accent; }
    AnalysisScreen #an-msg { height: 1; padding: 0 2; }
    """
    AUTO_FOCUS = ""
    # the footer keeps to five; the rest are listed under the board
    BINDINGS = [
        Binding("escape", "back", "back"), Binding("enter", "edit_row", "change"),
        Binding("up", "row(-1)", show=False), Binding("down", "row(1)", show=False),
        Binding("t", "wizard", "new spot"), Binding("n", "next_card", "next card"),
        Binding("p", "play", "play it out"),
        Binding("tab", "player(1)", show=False), Binding("pagedown", "scroll(1)", show=False),
        Binding("pageup", "scroll(-1)", show=False),
        Binding("a", "run", "analyse", show=False), Binding("g", "grid_mode", "grid", show=False),
        Binding("w", "edit('whatif')", "what-if", show=False), Binding("e", "edit('spot')", "spot text", show=False),
        Binding("s", "edit('save')", "save", show=False), Binding("l", "library", "load", show=False),
        Binding("d", "drill", "drill", show=False), Binding("q", "back", show=False),
    ]

    def __init__(self, spot: Spot | None = None, hint: str = "", **kw: Any) -> None:
        super().__init__(**kw)
        self.spot = spot or Spot.parse_text(DEFAULT_SPOT)
        self.hint = hint or (HINT_EXAMPLE if spot is None else "")
        self.analysis: Analysis | None = None
        self.heat: dict[str, dict[str, float]] = {}
        self.runout_rows: list[RunoutRow] = []
        self.mode = 0
        self.sel = self.spot.hero_pos
        self.row = 0
        self.input_mode = "spot"
        self.edit_pos = ""
        self._tok = 0

    def compose(self) -> ComposeResult:
        yield Static(classes="title", id="an-title")
        with Horizontal(id="an-main"):
            with Vertical(id="an-left"):
                yield Static(id="an-spot")
                yield Static(id="an-grid")
                yield Static(id="an-keys")
            with VerticalScroll(id="an-right", can_focus=False):
                yield Static(id="an-res")
        yield Static(id="an-msg")
        yield Input(id="an-input")
        yield Footer()

    @property
    def client(self) -> Any:
        return self.app.review_client() if getattr(self.app, "solver_ok", False) else None

    def on_mount(self) -> None:
        self.query_one("#an-input", Input).display = False
        self._keys()
        self._summary()
        self._msg(self.hint)
        self.action_run()

    def restyle(self) -> None:
        """The style changed: redraw everything that bakes colours into its text."""
        self._keys()
        self._summary()
        self._draw()

    # ---------------------------------------------------------------- state
    def _msg(self, text: str, bad: bool = False) -> None:
        self.query_one("#an-msg", Static).update(Text(text, style=th.BAD if bad else th.DIM))

    def _keys(self) -> None:
        self.query_one("#an-keys", Static).update(
            keys_line(("g", "grid"), ("w", "what-if"), ("s", "save"), ("l", "load"), ("d", "drill")) +
            Text("\n") + keys_line(("e", "spot as text"), ("a", "analyse again"), ("tab", "next player")))

    def _rows(self) -> list[str]:
        return ["board", "pot"] + [f"p:{p.position}" for p in self.spot.ordered()] + ["act"]

    def _summary(self) -> None:
        s = self.spot
        rows = self._rows()
        self.row = min(self.row, len(rows) - 1)
        street = STREETS.get(s.street, s.street.capitalize())
        self.query_one("#an-title", Static).update(Text.assemble(
            ("Analysis board", f"bold {th.ACCENT}"),
            (f"    {street} · pot {fmt_bb(s.pot)} bb · you are {s.hero_pos}", th.DIM)))
        t = Text()

        def line(i: int, label: str) -> None:
            cur = rows[i] == rows[self.row]
            t.append("❯ " if cur else "  ", style=th.ACCENT)
            t.append(f"{label:<7}", style=f"bold {th.ACCENT}" if cur else th.TEXT)
        for i, r in enumerate(rows):
            if r == "board":
                line(i, "Board")
                t.append_text(cards_plain(s.board_cards) if s.board_cards else Text("(before the flop)", style=th.DIM))
            elif r == "pot":
                line(i, "Pot")
                t.append(f"{fmt_bb(s.pot)} bb", style=th.TEXT)
            elif r == "act":
                line(i, "So far")
                if s.history:
                    t.append(" ".join(f"{a.position} {a.kind}" + (f" {fmt_bb(a.amount)}" if a.kind == "raise" else "")
                                      for a in s.history), style=th.TEXT)
                else:
                    t.append("nothing yet on this street", style=th.DIM)
            else:
                p = s.player(r[2:])
                line(i, p.position)
                t.append_text(cards_plain(p.hole_cards()) if p.hole else Text("      ", style=th.FAINT))
                t.append(f"  {fmt_bb(p.stack):>5} bb", style=th.DIM)
                lab = range_label(s, p.position)
                if lab:
                    t.append("  " + lab, style=th.DIM)
                t.append("  you" if p.position == s.hero_pos else "", style=th.GOOD)
            t.append("\n")
            if r == "pot":
                t.append("\n")
            if r.startswith("p:") and (i + 1 < len(rows) and rows[i + 1] == "act"):
                t.append("\n")
        self.query_one("#an-spot", Static).update(t)

    def set_spot(self, spot: Spot, hint: str = "") -> None:
        self.spot = spot
        if self.sel not in spot.positions:
            self.sel = spot.hero_pos
        self.heat, self.runout_rows = {}, []
        self._summary()
        self.action_run()
        if hint:
            self._msg(hint)

    def _dead(self) -> set[str]:
        return set(self.spot.board_cards) | {c for cs in self.spot.known_holes().values() for c in cs}

    # ---------------------------------------------------------------- analysis
    def action_run(self) -> None:
        probs = self.spot.problems()
        if probs:
            self._msg("; ".join(probs), bad=True)
            return
        self._msg("Working it out…")
        self._tok += 1
        self._analyze(self.spot, self._tok)
        if len(self.spot.board_cards) in (3, 4):
            self._runouts(self.spot, self._tok)

    @work(thread=True, exclusive=True, group="analysis")
    def _analyze(self, spot: Spot, tok: int) -> None:
        try:
            a = analyze(spot, self.client, samples=20000)
        except Exception as e:  # never kill the UI over an analysis error
            self.app.call_from_thread(self._msg, f"Couldn't analyse this spot: {e}", True)
            return
        self.app.call_from_thread(self._done, a, tok)

    @work(thread=True, exclusive=True, group="runouts")
    def _runouts(self, spot: Spot, tok: int) -> None:
        try:
            rows = runouts(spot, None, samples=1000)
        except Exception:                      # e.g. the betting isn't finished: no next-card picture
            return
        self.app.call_from_thread(self._runouts_done, rows, tok)

    def _runouts_done(self, rows: list[RunoutRow], tok: int) -> None:
        if tok == self._tok:
            self.runout_rows = rows
            self._draw()

    def _done(self, a: Analysis, tok: int) -> None:
        if tok != self._tok:
            return
        self.analysis = a
        if self.sel not in a.profiles and self.sel not in a.equity.players:
            self.sel = a.hero
        self._msg(self.hint)
        self._draw()

    def _heat(self) -> dict[str, dict[str, float]]:
        a = self.analysis
        if not self.runout_rows or a is None:
            return {}
        return heat_grid(self.runout_rows, {p: e.equity for p, e in a.equity.players.items()})

    def _grids(self, a: Analysis) -> list[tuple[str, GridView]]:
        """The pictures the grid can show for the selected player."""
        out: list[tuple[str, GridView]] = []
        pr = a.profiles.get(self.sel)
        if a.strategy is not None and a.strategy.grid is not None and self.sel == a.strategy.actor:
            out.append(("what the solver plays",
                        strategy_view(f"{a.strategy.actor}: what the solver plays", a.strategy.grid)))
        elif a.strategy is None and pr is not None and pr.classes and len(pr.classes) > 1 and self.sel in self.spot.positions:
            need = None
            to_call = self.spot.to_call(self.sel)
            if to_call:
                need = to_call / (self.spot.pot_now + to_call)
            hg = heuristic_grid(self.spot, self.sel, pr.class_equity, need)
            if hg is not None:
                out.append(("rule of thumb", strategy_view(f"{self.sel}: rule of thumb, not a solver result", hg,
                                                          "fold / call / raise judged from chance to win and price")))
        known = self.sel in self.spot.positions and bool(self.spot.player(self.sel).hole)
        if known:                            # one known hand: a 169-cell grid would show a single lit cell
            return out
        if pr is not None and any(e >= 0 for e in pr.class_equity):
            out.append(("chance to win", equity_view(f"{self.sel}: chance to win by hand", pr.class_equity,
                                                      f"against the other player(s), average {pr.mean_equity * 100:.0f}%")))
        try:
            out.append(("range", range_view(f"{self.sel}: range", holdings(self.spot)[self.sel])))
        except (SpotError, KeyError):
            pass
        return out

    def _draw(self) -> None:
        a = self.analysis
        if a is None:
            return
        if not self.sel:
            self.sel = a.hero
        self._summary()
        self.query_one("#an-res", Static).update(render_analysis(a, self.sel, self._heat(), self._dead()))
        grids = self._grids(a)
        t = Text()
        if grids:
            self.mode %= len(grids)
            t.append("Grid  ", style=th.DIM)
            for i, (name, _) in enumerate(grids):
                t.append(name, style=f"bold {th.ACCENT}" if i == self.mode else th.DIM)
                t.append("   " if i < len(grids) - 1 else "", style=th.DIM)
            t.append("\n\n")
            t.append_text(render_grid(grids[self.mode][1]))
        elif self.sel in self.spot.positions and self.spot.player(self.sel).hole:
            t.append(f"Grid  {self.sel}'s cards are known, so there is no range to draw.\n"
                     "      Press tab to look at another player's hands.", style=th.DIM)
        self.query_one("#an-grid", Static).update(t)

    def action_grid_mode(self) -> None:
        self.mode += 1
        self._draw()

    def action_player(self, d: int) -> None:
        pos = self.spot.positions
        if pos:
            self.sel = pos[(pos.index(self.sel) + d) % len(pos)] if self.sel in pos else pos[0]
            rows = self._rows()
            self.row = rows.index(f"p:{self.sel}") if f"p:{self.sel}" in rows else self.row
            self._draw()

    def action_row(self, d: int) -> None:
        rows = self._rows()
        self.row = (self.row + d) % len(rows)
        if rows[self.row].startswith("p:"):
            self.sel = rows[self.row][2:]
        self._draw() if self.analysis else self._summary()

    def action_scroll(self, d: int) -> None:
        box = self.query_one("#an-right", VerticalScroll)
        box.scroll_to(y=max(0, box.scroll_y + d * (box.size.height - 2)), animate=False)

    # ---------------------------------------------------------------- change things (Enter on a row)
    def _apply(self, spot: Spot, hint: str = "") -> None:
        """Take an edited spot if it is valid, else say why not and keep the current one."""
        probs = spot.problems()
        if probs:
            self._msg("; ".join(probs), bad=True)
            return
        self.hint = ""
        self.set_spot(spot, hint)

    def action_edit_row(self) -> None:
        if self.query_one("#an-input", Input).display:
            return
        r = self._rows()[self.row]
        if r == "board":
            self._board_menu()
        elif r == "pot":
            self.action_edit("pot")
        elif r == "act":
            self._action_menu()
        else:
            self._player_menu(r[2:])

    def _modified(self) -> Spot:
        return Spot.from_dict(self.spot.to_dict())

    # board ------------------------------------------------------------
    def _board_menu(self) -> None:
        n = len(self.spot.board_cards)
        opts = {0: [("flop", "Pick the flop"), ("random", "Deal a random flop")],
                3: [("turn", "Add the turn card"), ("flop", "Change the flop"), ("none", "Back to before the flop")],
                4: [("river", "Add the river card"), ("flop", "Change the flop"), ("undo", "Take the turn card back")],
                5: [("flop", "Change the flop"), ("undo", "Take the river card back")]}[n]

        def chosen(c: str | None) -> None:
            if c == "flop":
                self._pick_cards("Flop", 3, self._dead() - set(self.spot.board_cards), self._set_flop)
            elif c == "random":
                self._set_flop([random_flop(self._dead())[i:i + 2] for i in (0, 2, 4)])
            elif c in ("turn", "river"):
                self.action_next_card()
            elif c == "none":
                s = self._modified()
                s.board, s.history = "", []
                self._apply(s)
            elif c == "undo":
                s = self._modified()
                s.board, s.history = s.board[:-2], []
                self._apply(s)
        self.app.push_screen(ChoiceScreen("Board", opts, "what do you want to do?"), chosen)

    def _set_flop(self, cards: list[str]) -> None:
        s = self._modified()
        s.board, s.history = "".join(cards), []
        self._apply(s)

    def _pick_cards(self, title: str, count: int, dead: set[str], done: Any, **kw: Any) -> None:
        def got(cards: list[str] | None) -> None:
            if cards:
                done(cards)
        self.app.push_screen(CardPicker(title, count, dead, **kw), got)

    def action_next_card(self) -> None:
        if len(self.spot.board_cards) not in (3, 4):
            self._msg("Next card needs a flop or turn on the board.", bad=True)
            return
        try:
            self.spot.next_street("2s" if "2s" not in self._dead() else "3s")  # is the betting finished?
        except SpotError as e:
            if "already in use" not in str(e):
                self._msg(str(e), bad=True)
                return
        heat = self._heat()
        name = "Turn" if len(self.spot.board_cards) == 3 else "River"

        def got(cards: list[str]) -> None:
            try:
                self._apply(self.spot.next_street(cards[0]))
            except SpotError as e:
                self._msg(str(e), bad=True)
        eq = {r.card: r.equity for r in self.runout_rows}
        self._pick_cards(name, 1, self._dead(), got, heat=heat, who=self.sel, equity=eq,
                         hint="shaded by what each card does to the players" if heat else "pick the card")

    # players ----------------------------------------------------------
    def _player_menu(self, pos: str) -> None:
        p = self.spot.player(pos)
        opts = [("cards", f"Cards  {p.hole}" if p.hole else "Give this player cards"),
                ("range", "Range: pick a preset or paint it")]
        if p.hole:
            opts.append(("hide", "Hide the cards (use a range instead)"))
        opts.append(("stack", f"Stack  {fmt_bb(p.stack)} bb"))
        if pos != self.spot.hero_pos:
            opts.append(("hero", "Make this player you"))

        def chosen(c: str | None) -> None:
            if c == "cards":
                self._pick_cards(f"{pos}'s cards", 2, self._dead() - set(p.hole_cards()),
                                 lambda cs: self._set_hole(pos, cs))
            elif c == "range":
                self._range_menu(pos)
            elif c == "hide":
                s = self._modified()
                s.player(pos).hole = ""
                self._apply(s)
            elif c == "stack":
                self.edit_pos = pos
                self.action_edit("stack")
            elif c == "hero":
                s = self._modified()
                s.hero = pos
                self._apply(s)
        self.app.push_screen(ChoiceScreen(pos, opts, "you point, you pick"), chosen)

    def _set_hole(self, pos: str, cards: list[str]) -> None:
        s = self._modified()
        pl = s.player(pos)
        pl.hole = norm_combo(cards[0] + cards[1])
        self._apply(s)

    def _range_menu(self, pos: str) -> None:
        p = self.spot.player(pos)
        opts = [(f"chart:{line}", f"{label}  (from the chart)") for label, line in range_presets(self.spot, pos)]
        opts += [("paint", "Paint it on the grid"), ("any", "Any two cards")]
        if p.hole:
            opts.append(("class", f"Hands like this ({hand_class(p.hole)})"))

        def chosen(c: str | None) -> None:
            if not c:
                return
            s = self._modified()
            pl = s.player(pos)
            if c == "paint":
                try:
                    start = self.spot.player_range(pos) or holdings(Spot.from_dict({**self.spot.to_dict(), "board": ""}))[pos]
                except SpotError:
                    start = {}
                if p.hole:
                    from tinyfelt.ranges.range import parse
                    start = parse(hand_class(p.hole))

                def painted(text: str | None) -> None:
                    if text:
                        s2 = self._modified()
                        s2.player(pos).range, s2.player(pos).hole = text, ""
                        self._apply(s2)
                    else:
                        self._msg("Nothing was painted, so the range is unchanged.")
                self.app.push_screen(RangePainter(pos, start), painted)
                return
            pl.hole = ""
            pl.range = "" if c == "any" else hand_class(p.hole) if c == "class" else c
            self._apply(s)
        self.app.push_screen(ChoiceScreen(f"{pos}'s range", opts, "what hands could they have?"), chosen)

    # betting ----------------------------------------------------------
    def _action_menu(self) -> None:
        if not self.spot.board_cards:
            self._msg("Betting is only set up from the flop on.", bad=True)
            return
        try:
            outs = action_options(self.spot)
        except SpotError as e:
            self._msg(str(e), bad=True)
            return
        opts = [(str(i), label) for i, (label, _) in enumerate(outs)]
        if self.spot.history:
            opts += [("undo", "Take the last action back"), ("clear", "Start the street again")]
        if not opts:
            self._msg("The betting is done. Press n for the next card.")
            return

        def chosen(c: str | None) -> None:
            s = self._modified()
            if c == "undo":
                s.history.pop()
            elif c == "clear":
                s.history = []
            elif c:
                s.history.append(outs[int(c)][1])
            else:
                return
            self._apply(s)
        self.app.push_screen(ChoiceScreen("Betting so far", opts, "what happens next?"), chosen)

    # ---------------------------------------------------------------- new spot, step by step
    def action_wizard(self) -> None:
        opts = [("custom", "Choose the table size and seats")] + \
               [(f"{i}", f"{line_label(l)}  (pot {p:g} bb)") for i, (l, p, _) in enumerate(LINES)]

        def start(c: str | None) -> None:
            if not c:
                return
            if c == "custom":
                sizes = [(str(n), "heads-up" if n == 2 else f"{n} players") for n in range(2, 7)]
                self.app.push_screen(ChoiceScreen("Table size", sizes, "who is in the hand?", start=4),
                                     lambda n: self._wizard_hero(default_positions(int(n)), "") if n else None)
            else:
                line, pot, stack = LINES[int(c)]
                base = spot_from_line(line, pot, stack)
                self._wizard_hero(base.positions, line, (pot, stack))
        self.app.push_screen(ChoiceScreen("New spot", opts, "start from a common situation"), start)

    def _wizard_hero(self, positions: list[str], line: str, pot_stack: tuple[float, float] | None = None) -> None:
        opts = [(p, p) for p in positions]

        def hero(p: str | None) -> None:
            if not p:
                return

            def build(hole: str, board: str) -> None:
                if pot_stack:
                    s = spot_from_line(line, pot_stack[0], pot_stack[1], p, board)
                    if hole:
                        pl = s.player(p)
                        pl.hole, pl.range = hole, ""
                else:
                    s = new_spot(positions, p, board, hole)
                self._wizard_board(s)
            self.app.push_screen(CardPicker("Your cards", 2, set(), hint="pick your 2 cards (Esc: use a range)"),
                                 lambda cs: build(norm_combo(cs[0] + cs[1]) if cs else "", ""))
        self.app.push_screen(ChoiceScreen("You are", opts, "which seat is yours?", start=len(opts) - 1), hero)

    def _wizard_board(self, s: Spot) -> None:
        def got(cards: list[str]) -> None:
            s.board = "".join(cards)
            self._apply(s, "Spot ready. Enter on any row changes it; n deals the next card.")
        if s.board:
            self._apply(s)
            return
        dead = set(c for cs in s.known_holes().values() for c in cs)

        def flop(cards: list[str] | None) -> None:
            if cards:
                got(cards)
            else:
                self._apply(s, "Before the flop. Enter on Board picks a flop.")
        self.app.push_screen(CardPicker("The flop", 3, dead, hint="pick 3 cards (Esc: stay before the flop)"), flop)

    # ---------------------------------------------------------------- input line (numbers, text, what-if, save)
    def action_edit(self, mode: str) -> None:
        self.input_mode = mode
        inp = self.query_one("#an-input", Input)
        inp.display = True
        inp.placeholder = {"spot": "the whole spot as text (to copy or share): enter applies, esc cancels",
                           "whatif": "change something: board=Ks7d2c3h  or  sizes=bet=33%  or  range:BB=22+",
                           "save": "a name to save this spot under",
                           "pot": "the pot in big blinds, like 12 (enter applies, esc cancels)",
                           "stack": f"{self.edit_pos}'s stack in big blinds, like 80 (enter applies, esc cancels)"}[mode]
        inp.value = {"spot": self.spot.to_text(), "save": self.spot.name, "pot": fmt_bb(self.spot.pot),
                     "stack": fmt_bb(self.spot.player(self.edit_pos).stack) if mode == "stack" else ""}.get(mode, "")
        inp.focus()

    def on_input_submitted(self, ev: Input.Submitted) -> None:
        text = ev.value.strip()
        self._close_input()
        try:
            if self.input_mode == "spot":
                self._apply(Spot.parse_text(text))
            elif self.input_mode == "pot" and text:
                s = self._modified()
                s.pot = parse_bb(text)
                self._apply(s)
            elif self.input_mode == "stack" and text:
                s = self._modified()
                s.player(self.edit_pos).stack = parse_bb(text)
                self._apply(s)
            elif self.input_mode == "save" and text:
                self.spot.name = text
                self._store().save_spot(text, self.spot.to_dict())
                self._msg(f"Saved as {text!r}. Load it with l.")
            elif self.input_mode == "whatif" and text:
                ch = {}
                for tok in text.split():
                    k, _, v = tok.partition("=")
                    ch[k] = v
                self._msg("Trying that…")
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
            self.app.call_from_thread(self._msg, f"Couldn't try that: {e}", True)
            return
        self.app.call_from_thread(self._what_if_done, txt)

    def _what_if_done(self, txt: Text) -> None:
        self._msg("The what-if is on the right. Press a to go back to the normal analysis.")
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

    def action_library(self) -> None:
        def loaded(sp: Spot | None) -> None:
            if sp is not None:
                self._apply(sp)
        self.app.push_screen(LibraryScreen(self._store()), loaded)

    def action_play(self) -> None:
        play_spot(self.app, self.spot)

    def action_drill(self) -> None:
        key = drill_key(self.spot)
        if key is None:
            self._msg("No drill matches this spot (it needs a flop, turn or river in a raised, 3-bet or 4-bet pot).", bad=True)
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
    app.push_screen(AnalysisScreen(sp, "From the replay: your cards are known, the others are the ranges tracked from their betting. "
                                       "Enter on a row changes it."))
