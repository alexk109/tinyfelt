"""Preflop page (key f on Progress): how your real preflop play compares with the chart.

Three 13x13 grids side by side (You | Chart | Difference) for one position and situation, one pair of bars per
position (how often you play and raise next to the chart), and your ten costliest preflop decisions
(Enter replays the hand at that decision). Plain words first; colours come from theme tokens only."""
from __future__ import annotations

from typing import Any

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import Footer, Static

from tinyfelt.coach.rangeview import cell_label
from tinyfelt.progress.preflop import (CALL, FOLD, GRID, KIND_NAMES, MIN_SAMPLES, RAISE, PreflopReport,
                                       Situation, cell_sentence, preflop_report, scenario_name)

from . import theme as th
from .range_view import _fg, blend
from .replay import ReplayScreen
from .ui import glossary

RANGES = {"1": (7, "last 7 days"), "2": (30, "last 30 days"), "3": (None, "all time")}
MODES = [None, "6max", "5max", "4max", "3max", "hu"]
MODE_NAMES = {None: "all tables", "6max": "6-max", "5max": "5-handed", "4max": "4-handed", "3max": "3-handed",
              "hu": "heads-up"}
TABLE_NAMES = {"6max": "", "5max": "5-handed ", "4max": "4-handed ", "3max": "3-handed ", "hu": "heads-up "}
GOOD_ENOUGH = 50          # decisions before the grids are steady enough to read much into
FULL_W = 3 * 39 + 2 * 3   # three full-size grids and their gaps
COMPACT_W = 26


def _fold_col() -> str:
    return blend([th.BG, th.ACCENT2], [0.6, 0.4])


def mix_colour(fold: float, call: float, raise_: float, strength: float = 1.0) -> str:
    """Blend of fold / call / raise tokens; ``strength`` < 1 fades towards the background."""
    col = blend([_fold_col(), th.GOOD, th.BAD], [max(fold, 0.0), max(call, 0.0), max(raise_, 0.0)])
    return blend([th.BG, col], [1 - strength, strength])


def you_cells(sit: Situation) -> list[list[tuple[str, str, bool]]]:
    """(label, bg, faint) per cell: your fold/call/raise mix; dimmed when fewer than MIN_SAMPLES hands."""
    out = []
    for i in range(GRID):
        row = []
        for j in range(GRID):
            c = sit.counts[i][j]
            n = sum(c)
            if not n:
                row.append((cell_label(i, j), "", True))
                continue
            strength = 0.3 if n < MIN_SAMPLES else 0.55 + 0.45 * min(1.0, n / 8)
            row.append((cell_label(i, j), mix_colour(c[FOLD], c[CALL], c[RAISE], strength), n < MIN_SAMPLES))
        out.append(row)
    return out


def chart_cells(sit: Situation) -> list[list[tuple[str, str, bool]]]:
    r, c = sit.ideal()
    return [[(cell_label(i, j), mix_colour(max(0.0, 1 - r[i][j] - c[i][j]), c[i][j], r[i][j]), False)
             for j in range(GRID)] for i in range(GRID)]


def diff_colours() -> dict[str, str]:
    return {"loose": th.BAD, "tight": th.ACCENT2, "action": th.ACCENT}


def diff_cells(sit: Situation) -> list[list[tuple[str, str, bool]]]:
    cols = diff_colours()
    out = []
    for i in range(GRID):
        for_row = []
        for j in range(GRID):
            st = sit.status(i, j)
            lab = cell_label(i, j)
            if st in cols:
                for_row.append((lab, cols[st], False))
            elif st == "ok":
                for_row.append((lab, blend([th.BG, th.GOOD], [0.8, 0.2]), False))
            else:                                   # too few hands (or none) to judge
                for_row.append((lab, "", True))
        out.append(for_row)
    return out


def grid_lines(title: str, sub: str, cells: list[list[tuple[str, str, bool]]], compact: bool) -> list[Text]:
    """A titled grid as text rows. Full size: 3 columns per cell with the hand name; compact: half blocks."""
    lines = [Text(title, style=f"bold {th.ACCENT}"), Text(sub, style=th.DIM)]
    if compact:
        def bg(i: int, j: int) -> str:
            return (cells[i][j][1] or th.GHOST) if i < GRID else th.BG
        for r in range(0, GRID, 2):
            ln = Text()
            for j in range(GRID):
                ln.append("▀▀", style=f"{bg(r, j)} on {bg(r + 1, j)}")
            lines.append(ln)
        return lines
    for row in cells:
        ln = Text()
        for label, bg, faint in row:
            if bg:
                ln.append(f"{label:<3}", style=f"{_fg(bg)} on {bg}")
            else:
                ln.append(f"{label:<3}", style=f"{th.FAINT} on {th.GHOST}")
        lines.append(ln)
    return lines


def side_by_side(blocks: list[list[Text]], width: int, gap: int = 3) -> Text:
    out = Text()
    for k in range(max(len(b) for b in blocks)):
        for b in blocks:
            ln = b[k] if k < len(b) else Text()
            out.append_text(ln)
            out.append(" " * (width - ln.cell_len + gap))
        out.append("\n")
    return out


def bar(frac: float, width: int = 12, colour: str | None = None) -> Text:
    n = max(0, min(width, round(frac * width)))
    return Text.assemble(("█" * n, colour or th.ACCENT), ("░" * (width - n), th.FAINT))


def pair_bars(label: str, you: float, chart: float, width: int = 12) -> Text:
    """Your rate and the chart's as two bars on one line; your bar turns red/blue when it is far off."""
    off = you - chart
    col = th.BAD if off > 0.06 else th.ACCENT2 if off < -0.06 else th.GOOD
    t = Text.assemble((f"{label:<6}", th.DIM), ("you ", th.DIM))
    t.append_text(bar(you, width, col))
    t.append(f" {you:>4.0%}", style=th.TEXT)
    t.append("   chart ", style=th.DIM)
    t.append_text(bar(chart, width, th.DIM))
    t.append(f" {chart:>4.0%}", style=th.DIM)
    return t


def legend() -> Text:
    t = Text()
    t.append("You / Chart  ", style=th.DIM)
    for name, c in (("fold", _fold_col()), ("call", th.GOOD), ("raise", th.BAD)):
        t.append("  ", style=f"on {c}")
        t.append(f" {name}  ", style=th.DIM)
    t.append("(mixes blend; faint = under 3 hands)", style=th.FAINT)
    t.append("\nDifference    ", style=th.DIM)
    for name, c in (("too loose", th.BAD), ("too tight", th.ACCENT2), ("wrong action", th.ACCENT),
                    ("close to chart", blend([th.BG, th.GOOD], [0.8, 0.2]))):
        t.append("  ", style=f"on {c}")
        t.append(f" {name}  ", style=th.DIM)
    t.append("(grey = not enough hands)", style=th.FAINT)
    return t


def headline(sit: Situation) -> str:
    """The one-sentence takeaway for a situation."""
    counts = {"loose": 0, "tight": 0, "action": 0}
    hands = {"loose": 0, "tight": 0, "action": 0}
    for i in range(GRID):
        for j in range(GRID):
            st = sit.status(i, j)
            if st in counts:
                counts[st] += 1
                hands[st] += sum(sit.counts[i][j])
    if not sum(counts.values()):
        return "Close to the chart so far." if sit.n >= MIN_SAMPLES * 3 else "Not enough hands here to judge yet."
    worst = max(counts, key=lambda k: hands[k])
    word = {"loose": "You play too many hands here", "tight": "You fold too many hands here",
            "action": "You pick the wrong action with some hands here"}[worst]
    return f"{word}: {counts[worst]} hand types are off ({hands[worst]} hands)."


class PreflopScreen(Screen):
    BINDINGS = [
        Binding("escape", "app.pop_screen", "back"), Binding("q", "app.pop_screen", "back", show=False),
        Binding("left", "tab(-1)", "position", key_display="←→"), Binding("right", "tab(1)", show=False),
        Binding("up", "sit(-1)", "situation", key_display="↑↓"), Binding("down", "sit(1)", show=False),
        Binding("tab", "mistake(1)", "next mistake"), Binding("shift+tab", "mistake(-1)", show=False),
        Binding("enter", "replay", "replay hand"),
        Binding("t", "cycle_range", "period", show=False), Binding("m", "mode", "tables", show=False),
        Binding("1", "range('1')", show=False), Binding("2", "range('2')", show=False),
        Binding("3", "range('3')", show=False),
        Binding("pageup", "page(-1)", show=False), Binding("pagedown", "page(1)", show=False),
    ]

    def __init__(self, store: Any, mode_i: int = 0, range_key: str = "3", **kw: Any) -> None:
        super().__init__(**kw)
        self.store = store
        self.mode_i = mode_i
        self.range_key = range_key
        self.report: PreflopReport | None = None
        self.tab_i = 0
        self.sit_i = 0
        self.mis_i = 0

    def compose(self) -> ComposeResult:
        yield Static(id="pf-title", classes="title")
        with VerticalScroll(id="pf-body", can_focus=False):   # never focused: it would swallow ↑↓ (situation)
            yield Static(id="pf-main")
        yield Footer()

    def on_mount(self) -> None:
        self._title()
        self.query_one("#pf-main", Static).update(Text("Loading…", style=th.DIM))
        self.refresh_data()

    def restyle(self) -> None:
        self._title()
        self._draw()

    def on_resize(self, _ev: Any) -> None:
        self._draw()

    def _title(self) -> None:
        self.query_one("#pf-title", Static).update(Text.assemble(
            ("Preflop", f"bold {th.ACCENT}"),
            (f"    your starting-hand choices vs the chart · {RANGES[self.range_key][1]} · "
             f"{MODE_NAMES[MODES[self.mode_i]]}", th.DIM)))

    @work(thread=True, exclusive=True, group="preflop")
    def refresh_data(self) -> None:
        rep = preflop_report(self.store, RANGES[self.range_key][0], MODES[self.mode_i])
        self.app.call_from_thread(self._show, rep)

    def _show(self, rep: PreflopReport) -> None:
        self.report = rep
        tabs = rep.tabs()
        self.tab_i = min(self.tab_i, max(0, len(tabs) - 1))
        self.sit_i = 0
        self.mis_i = 0
        self._draw()

    # ------------------------------------------------------------------ drawing
    def _current(self) -> tuple[tuple[str, str] | None, list[Situation]]:
        rep = self.report
        tabs = rep.tabs() if rep else []
        if not tabs:
            return None, []
        key = tabs[self.tab_i]
        return key, rep.situations_at(*key)  # type: ignore[union-attr]

    def _draw(self) -> None:
        box = self.query_one("#pf-main", Static)
        rep = self.report
        if rep is None:
            return
        if not rep.decisions:
            box.update(Text.assemble(
                ("No preflop choices to compare yet.\n", th.TEXT),
                ("Play about 50 hands and this page fills in: a grid of every starting hand, what you did with it "
                 "and what the chart does.\n", th.DIM),
                ("Hands with a stack under 20 big blinds are left out: those are push-or-fold spots.", th.FAINT)
                if rep.skipped_short else ("", "")))
            return
        width = self.size.width or 120
        compact = width < FULL_W + 4
        t = Text()
        if rep.decisions < GOOD_ENOUGH:
            t.append(f"Early look: {rep.decisions} choices so far. Play about {GOOD_ENOUGH} hands for steadier "
                     "grids.\n\n", style=th.DIM)
        # position tabs
        key, sits = self._current()
        tabs = rep.tabs()
        for k, (tb, pos) in enumerate(tabs):
            n = sum(s.n for s in rep.situations_at(tb, pos))
            cur = k == self.tab_i
            t.append(f" {TABLE_NAMES[tb]}{pos} ",
                     style=f"bold {th.ON_ACCENT} on {th.ACCENT}" if cur else th.TEXT)
            t.append(f"{n} ", style=th.DIM)
        t.append("\n\n")
        sit = sits[min(self.sit_i, len(sits) - 1)] if sits else None
        if sit is not None:
            # situation selector
            for k, s in enumerate(sits):
                cur = s is sit
                t.append("❯ " if cur else "  ", style=th.ACCENT)
                t.append(f"{scenario_name(s.scen, s.pos)}  ", style=f"bold {th.ACCENT}" if cur else th.TEXT)
                t.append(f"{s.n}\n", style=th.DIM)
            t.append("\n")
            sub = f"{sit.n} hands" + (f" · against {self._villains(sit)}" if sit.villains else "")
            gw = COMPACT_W if compact else 39
            blocks = [grid_lines("You", sub, you_cells(sit), compact),
                      grid_lines("Chart", "what the bots play here", chart_cells(sit), compact),
                      grid_lines("Difference", headline_short(sit), diff_cells(sit), compact)]
            t.append_text(side_by_side(blocks, gw))
            t.append("\n")
            t.append_text(legend())
            t.append("\n" + headline(sit) + "\n", style=f"bold {th.TEXT}")
            worst = self._worst_cell(sit)
            if worst:
                t.append(cell_sentence(sit, *worst) + "\n", style=th.DIM)
        # per-position bars
        t.append("\nHow often you play a hand and raise it, by position\n", style=f"bold {th.TEXT}")
        for tb, pos in tabs:
            s = rep.summaries.get((tb, pos))
            if s is None or not s.n:
                continue
            v, p, cv, cp = s.rates()
            t.append_text(Text(f"{TABLE_NAMES[tb]}{pos:<4}".ljust(9), style=th.TEXT))
            t.append_text(pair_bars("play", v, cv, 10))
            t.append("    ")
            t.append_text(pair_bars("raise", p, cp, 10))
            t.append(f"   {s.n} hands\n", style=th.FAINT)
        # mistakes
        t.append("\nYour ten costliest preflop mistakes (a rough estimate)\n", style=f"bold {th.TEXT}")
        ms = rep.top_mistakes(10)
        if not ms:
            t.append("None yet: every choice was something the chart plays at least sometimes.\n", style=th.DIM)
        for k, m in enumerate(ms):
            cur = k == self.mis_i
            t.append("❯ " if cur else "  ", style=th.ACCENT)
            lab = f"{TABLE_NAMES[m.table]}{m.pos} {scenario_name(m.scen, m.pos).lower()}"
            if m.villain:
                lab += f" ({m.villain})"
            t.append(f"{lab:<44}", style=f"bold {th.ACCENT}" if cur else th.TEXT)
            t.append(f"{_hole(m.hole):<7}", style=th.TEXT)
            t.append(f"{ {'fold': 'folded', 'call': 'called', 'raise': 'raised'}[m.chosen]:<8}", style=th.TEXT)
            t.append(f"{KIND_NAMES[m.kind]:<14}", style=th.BAD if m.kind == "loose" else th.ACCENT2
                     if m.kind == "tight" else th.ACCENT)
            t.append(f"−{m.cost_bb:.1f} bb\n", style=th.TEXT if cur else th.DIM)
        t.append("\nTerms\n", style=f"bold {th.DIM}")
        t.append_text(glossary(["chart", "too loose", "too tight", "wrong action", "3-bet", "4-bet", "bb"]))
        box.update(t)

    @staticmethod
    def _villains(sit: Situation) -> str:
        return ", ".join(f"{v} ×{n}" for v, n in sit.villains.most_common(3))

    @staticmethod
    def _worst_cell(sit: Situation) -> tuple[int, int] | None:
        best, at = 0, None
        for i in range(GRID):
            for j in range(GRID):
                if sit.status(i, j) in ("loose", "tight", "action") and sum(sit.counts[i][j]) > best:
                    best, at = sum(sit.counts[i][j]), (i, j)
        return at

    # ------------------------------------------------------------------ actions
    def action_tab(self, d: int) -> None:
        if self.report and self.report.tabs():
            self.tab_i = (self.tab_i + d) % len(self.report.tabs())
            self.sit_i = 0
            self._draw()

    def action_page(self, d: int) -> None:
        body = self.query_one("#pf-body", VerticalScroll)
        (body.scroll_page_down if d > 0 else body.scroll_page_up)()

    def action_sit(self, d: int) -> None:
        _, sits = self._current()
        if sits:
            self.sit_i = (self.sit_i + d) % len(sits)
            self._draw()

    def action_mistake(self, d: int) -> None:
        if self.report and self.report.mistakes:
            self.mis_i = (self.mis_i + d) % min(10, len(self.report.mistakes))
            self._draw()

    def action_range(self, k: str) -> None:
        self.range_key = k
        self._title()
        self.refresh_data()

    def action_cycle_range(self) -> None:
        keys = list(RANGES)
        self.action_range(keys[(keys.index(self.range_key) + 1) % len(keys)])

    def action_mode(self) -> None:
        self.mode_i = (self.mode_i + 1) % len(MODES)
        self.tab_i = 0
        self._title()
        self.refresh_data()

    def action_replay(self) -> None:
        if not self.report:
            return
        ms = self.report.top_mistakes(10)
        if not ms:
            return
        m = ms[min(self.mis_i, len(ms) - 1)]
        h = self.store.get_hand(m.hand_id)
        if h is not None:
            self.app.push_screen(ReplayScreen(h, start_action=m.action_index, hand_id=m.hand_id, store=self.store))


def headline_short(sit: Situation) -> str:
    return "where you differ from the chart"


def _hole(hole: str) -> str:
    """'AsKd' -> 'AKo' style class name for the list."""
    from tinyfelt.ranges.range import norm_combo
    c = norm_combo(hole)
    return c[0] + c[2] + ("" if c[0] == c[2] else "s" if c[1] == c[3] else "o")
