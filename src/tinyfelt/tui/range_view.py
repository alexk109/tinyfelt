"""Range viewer (key g): 13x13 grid of an estimated range or a solver strategy.

During play only opponents' *estimated* ranges are shown (from public actions); in replay any seat's range at
the current step plus, at heads-up solver nodes, the acting player's solver strategy. Colours: theme tokens."""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any, Callable

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import Footer, Static

from tinyfelt.coach.rangeview import StrategyGrid, cell_label
from tinyfelt.ranges.range import Range, combos_count, to_grid

from . import theme as th

def _action_cols() -> tuple[str, str, str]:
    """fold / check-call / bet-raise colours (read at draw time: the theme can change)."""
    return th.ACCENT2, th.GOOD, th.BAD


def _rgb(h: str) -> tuple[float, float, float]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def blend(colors: list[str], weights: list[float]) -> str:
    tot = sum(weights) or 1.0
    ch = [sum(_rgb(c)[i] * w for c, w in zip(colors, weights)) / tot for i in range(3)]
    return "#%02x%02x%02x" % tuple(int(round(x)) for x in ch)


def _fg(bg: str) -> str:
    r, g, b = _rgb(bg)
    return th.BG if 0.3 * r + 0.59 * g + 0.11 * b > 120 else th.TEXT


@dataclass
class GridView:
    title: str
    cells: list[list[tuple[str, str]]]   # [row][col] -> (label, bg colour or "" for empty)
    legend: Text
    note: str = ""


def range_view(title: str, r: Range, note: str = "") -> GridView:
    """Range membership: cell background goes from empty to the accent with the class weight."""
    g = to_grid(r)
    # weight as a shade, capped well short of the solid accent so a wide range doesn't become a wall of colour
    cap = 0.55
    cells = [[(cell_label(i, j), blend([th.BG, th.ACCENT], [1 - cap * min(1.0, g[i][j]), cap * min(1.0, g[i][j])])
               if g[i][j] > 0.005 else "") for j in range(13)] for i in range(13)]
    lg = Text()
    lg.append("weight  ", style=th.DIM)
    for k in range(5):
        w = (k + 1) / 5
        lg.append("  ", style=f"on {blend([th.BG, th.ACCENT], [1 - 0.55 * w, 0.55 * w])}")
    lg.append(f"   {combos_count(r):.0f} combos ({combos_count(r) / 13.26:.0f}%)", style=th.DIM)
    return GridView(title, cells, lg, note)


def strategy_view(title: str, sg: StrategyGrid, note: str = "") -> GridView:
    """Per-class action mix: colour = blend of fold / check-call / bet-raise tokens; dimmer = rarer class."""
    cells: list[list[tuple[str, str]]] = []
    for i in range(13):
        row = []
        for j in range(13):
            mix, w = sg.cell(i, j)
            if w <= 0.005 or sum(mix) <= 0:
                row.append((cell_label(i, j), ""))
                continue
            col = blend(list(_action_cols()), mix)
            f = 0.35 + 0.65 * min(1.0, w)
            row.append((cell_label(i, j), blend([th.BG, col], [1 - f, f])))
        cells.append(row)
    lg = Text()
    for name, c in zip(("fold", "check/call", "bet/raise"), _action_cols()):
        lg.append("  ", style=f"on {c}")
        lg.append(f" {name}   ", style=th.DIM)
    lg.append("(mixes blend)" + ("  cached" if sg.cached else ""), style=th.FAINT)
    return GridView(title, cells, lg, note)


def render_grid(v: GridView) -> Text:
    t = Text()
    t.append(v.title + "\n", style=f"bold {th.ACCENT}")
    if v.note:
        t.append(v.note + "\n", style=th.DIM)
    t.append("\n")
    for row in v.cells:
        for label, bg in row:
            if bg:
                t.append(f"{label:<3} ", style=f"{_fg(bg)} on {bg}")
            else:
                t.append(f"{label:<3} ", style=f"{th.FAINT} on {th.GHOST}")
        t.append("\n")
    t.append("\n")
    t.append_text(v.legend)
    return t


Loader = Callable[[Callable[[list[GridView]], None]], None]


class RangeScreen(Screen):
    """loader(emit) runs in a worker thread and calls emit(views) one or more times."""

    DEFAULT_CSS = "RangeScreen #rv-body { padding: 1 2; height: 1fr; }"
    BINDINGS = [Binding("escape", "app.pop_screen", "Back"), Binding("g", "app.pop_screen", "Back", show=False),
                Binding("q", "app.pop_screen", "Back", show=False),
                Binding("left", "cycle(-1)", "prev"), Binding("right", "cycle(1)", "next"),
                Binding("tab", "cycle(1)", show=False)]

    def __init__(self, loader: Loader, heading: str = "Ranges", **kw: Any) -> None:
        super().__init__(**kw)
        self.loader = loader
        self.heading = heading
        self.views: list[GridView] = []
        self.cur = 0
        self.done = False
        self._lock = threading.Lock()

    def compose(self) -> ComposeResult:
        yield Static(id="rv-body")
        yield Footer()

    def on_mount(self) -> None:
        self._draw()
        self._load()

    @work(thread=True, exclusive=True, group="rangeview")
    def _load(self) -> None:
        def emit(vs: list[GridView]) -> None:
            self.app.call_from_thread(self._add, vs)
        try:
            self.loader(emit)
        finally:
            try:
                self.app.call_from_thread(self._finish)
            except Exception:
                pass

    def _add(self, vs: list[GridView]) -> None:
        self.views += vs
        self._draw()

    def _finish(self) -> None:
        self.done = True
        self._draw()

    def action_cycle(self, d: int) -> None:
        if self.views:
            self.cur = (self.cur + d) % len(self.views)
            self._draw()

    def _draw(self) -> None:
        t = Text()
        t.append(self.heading, style=f"bold {th.ACCENT}")
        if self.views:
            t.append(f"   {self.cur + 1}/{len(self.views)}   ← → switch   g/esc back\n\n", style=th.DIM)
            t.append_text(render_grid(self.views[self.cur]))
        elif self.done:
            t.append("\n\nNothing to show here.", style=th.DIM)
        else:
            t.append("\n\ncomputing…", style=th.DIM)
        if self.views and not self.done:
            t.append("\n\nsolver…", style=th.FAINT)
        self.query_one("#rv-body", Static).update(t)


def live_loader(ctl: Any, names: list[str], hero: int = 0) -> Loader:
    """Live play: opponents' estimated ranges only (controller never returns hole cards)."""
    def load(emit: Callable[[list[GridView]], None]) -> None:
        rs = ctl.opp_ranges(hero)
        emit([range_view(f"{names[int(s)]} (seat {s}) - estimated range", r,
                         "estimate from betting so far; not their cards") for s, r in rs.items()])
    return load


def replay_loader(hist: dict[str, Any], upto: int, client: Any, names: list[str]) -> Loader:
    """Replay: every live seat's range after this step, then the solver strategy at heads-up nodes."""
    from tinyfelt.coach.rangeview import ranges_at, strategy_grid

    def load(emit: Callable[[list[GridView]], None]) -> None:
        rs = ranges_at(hist, upto)
        emit([range_view(f"{names[s]} (seat {s}) - estimated range", r, "after the actions up to this step")
              for s, r in rs.items()])
        if client is not None:
            sg = strategy_grid(hist, upto, client)
            if sg is not None:
                emit([strategy_view(f"{names[sg.seat]} (seat {sg.seat}) - solver strategy ({sg.street})", sg,
                                    "next decision after this step")])
    return load
