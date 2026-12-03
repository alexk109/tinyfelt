"""Range viewer (key g): 13x13 grids of estimated ranges or a solver strategy.

During play every opponent still in the hand is shown at once as a compact grid (name, difficulty, position);
Enter / arrows focus one in full size. Only *estimated* ranges (from public actions) are shown, never hole
cards. In replay, any live seat's range at the current step plus, at heads-up solver nodes, the acting player's
solver strategy. Colours: theme tokens only."""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any, Callable

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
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


def contrast(bg: str) -> str:
    """A readable text colour on `bg`."""
    return _fg(bg)


def action_colors() -> tuple[str, str, str]:
    """fold / check-call / bet-raise colours (shared by every strategy picture)."""
    return _action_cols()


@dataclass
class GridView:
    title: str
    cells: list[list[tuple[str, str]]]   # [row][col] -> (label, bg colour or "" for empty)
    legend: Text
    note: str = ""
    short: str = ""      # one quiet line under the compact grid ("52 combos · 4%")
    tag: str = ""        # compact caption under the title ("hasn't acted yet")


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
    return GridView(title, cells, lg, note, f"{combos_count(r):.0f} combos · {combos_count(r) / 13.26:.0f}%")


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
    return GridView(title, cells, lg, note, "solver play mix")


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


# --------------------------------------------------------------------------- compact overview
GRID_W = 26                       # 13 cells x 2 columns
SLOT_W = GRID_W + 2


def compact_lines(v: GridView, selected: bool = False) -> list[Text]:
    """One 13x13 grid in 7 text rows: two columns per cell, two grid rows per text row (half blocks)."""
    def bg(i: int, j: int) -> str:
        return v.cells[i][j][1] or th.GHOST if i < 13 else th.BG
    title = Text("❯ " if selected else "  ", style=th.ACCENT)
    name = v.title if len(v.title) <= GRID_W - 2 else v.title[:GRID_W - 3] + "…"
    title.append(name, style=f"bold {th.ACCENT}" if selected else th.TEXT)
    out = [title]
    for r in range(0, 13, 2):
        line = Text()
        for j in range(13):
            line.append("▀▀", style=f"{bg(r, j)} on {bg(r + 1, j)}")
        out.append(line)
    out.append(Text(v.short, style=th.DIM))
    out.append(Text(v.tag, style=th.FAINT))
    return out


def overview(views: list[GridView], cur: int, width: int) -> tuple[Text, int]:
    """All grids side by side, wrapping to the window width. Returns (text, columns)."""
    cols = max(1, min(len(views), (width - 4) // SLOT_W))
    out = Text()
    for start in range(0, len(views), cols):
        blocks = [compact_lines(v, start + k == cur) for k, v in enumerate(views[start:start + cols])]
        for ln in range(len(blocks[0])):
            for b in blocks:
                out.append_text(b[ln])
                out.append(" " * (SLOT_W - b[ln].cell_len))
            out.append("\n")
        out.append("\n")
    return out, cols


Loader = Callable[[Callable[[list[GridView]], None]], None]


class RangeScreen(Screen):
    """loader(emit) runs in a worker thread and calls emit(views) one or more times.

    Several views: an overview of all of them at once (←→↑↓ move, enter focuses one); one view: full size."""

    DEFAULT_CSS = "RangeScreen #rv-body { padding: 1 2; height: 1fr; }"
    BINDINGS = [Binding("escape", "back", "back"), Binding("g", "leave", show=False),
                Binding("q", "leave", show=False),
                Binding("left", "cycle(-1)", "choose"), Binding("right", "cycle(1)", show=False),
                Binding("up", "cycle(-1, True)", show=False), Binding("down", "cycle(1, True)", show=False),
                Binding("tab", "cycle(1)", show=False), Binding("enter", "toggle", "focus / all")]

    def __init__(self, loader: Loader, heading: str = "Ranges", context: str = "", **kw: Any) -> None:
        super().__init__(**kw)
        self.loader = loader
        self.heading = heading
        self.context = context or "estimated from their betting, never their cards"
        self.views: list[GridView] = []
        self.cur = 0
        self.detail = False
        self.cols = 1
        self.done = False
        self._lock = threading.Lock()

    def compose(self) -> ComposeResult:
        yield Static(id="rv-title", classes="title")
        with VerticalScroll(id="rv-body", can_focus=False):
            yield Static(id="rv-grid")
        yield Footer()

    def on_mount(self) -> None:
        self._draw()
        self._load()

    def restyle(self) -> None:
        self._draw()

    def on_resize(self, _ev: Any) -> None:
        self._draw()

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

    @property
    def showing_detail(self) -> bool:
        return self.detail or len(self.views) == 1

    def action_cycle(self, d: int, vertical: bool = False) -> None:
        if self.views:
            step = d * (self.cols if vertical and not self.showing_detail else 1)
            self.cur = (self.cur + step) % len(self.views)
            self._draw()

    def action_toggle(self) -> None:
        if len(self.views) > 1:
            self.detail = not self.detail
            self._draw()

    def action_back(self) -> None:
        if self.detail and len(self.views) > 1:
            self.detail = False
            self._draw()
        else:
            self.app.pop_screen()

    def action_leave(self) -> None:
        self.app.pop_screen()

    def _draw(self) -> None:
        title = Text.assemble((self.heading, f"bold {th.ACCENT}"), (f"    {self.context}", th.DIM))
        if self.views and self.showing_detail and len(self.views) > 1:
            title.append(f"    {self.cur + 1} of {len(self.views)}", style=th.DIM)
        self.query_one("#rv-title", Static).update(title)
        t = Text()
        if self.views:
            if self.showing_detail:
                t.append_text(render_grid(self.views[self.cur]))
            else:
                body, self.cols = overview(self.views, self.cur, self.size.width or 120)
                t.append_text(body)
                t.append_text(self.views[self.cur].legend)
        elif self.done:
            t.append("Nothing to show here: every opponent has folded.", style=th.DIM)
        else:
            t.append("Working it out…", style=th.DIM)
        if self.views and not self.done:
            t.append("\n\nsolver…", style=th.FAINT)
        self.query_one("#rv-grid", Static).update(t)


def _opp_views(ctl: Any, names: list[str], hero: int, styles: dict[int, str]) -> list[GridView]:
    from .ui import style_label
    info = getattr(ctl, "opp_range_info", None)
    if info is None:                       # a controller without positions: seat order only
        rows = [{"seat": int(s), "position": "", "acted": True, "range": r} for s, r in ctl.opp_ranges(hero).items()]
    else:
        rows = info(hero)
    out = []
    for o in rows:
        seat = int(o["seat"])
        who = [names[seat]] + ([style_label(styles[seat])] if styles.get(seat) else []) + ([o["position"]] if o["position"] else [])
        note = ("estimate from betting so far; not their cards" if o["acted"] else
                "hasn't acted yet: this is the usual opening range for the position")
        v = range_view(" · ".join(who), o["range"], note)
        v.tag = "" if o["acted"] else "hasn't acted yet"
        out.append(v)
    return out


def live_loader(ctl: Any, names: list[str], hero: int = 0, styles: dict[int, str] | None = None) -> Loader:
    """Live play: every opponent still in the hand (estimated ranges only; the controller never returns hole cards).
    styles: seat -> raw bot style ("rec"), shown as a difficulty word; people at LAN tables have none."""
    def load(emit: Callable[[list[GridView]], None]) -> None:
        emit(_opp_views(ctl, names, hero, styles or {}))
    return load


def replay_loader(hist: dict[str, Any], upto: int, client: Any, names: list[str]) -> Loader:
    """Replay: every live seat's range after this step, then the solver strategy at heads-up nodes."""
    from tinyfelt.coach.rangeview import ranges_at, strategy_grid

    def load(emit: Callable[[list[GridView]], None]) -> None:
        seats = hist["events"][0].get("seats", [])
        pos = {i: s.get("position", "") for i, s in enumerate(seats)}
        rs = ranges_at(hist, upto)
        emit([range_view(" · ".join([names[s]] + ([pos[s]] if pos.get(s) else [])), r, "after the actions up to this step")
              for s, r in rs.items()])
        if client is not None:
            sg = strategy_grid(hist, upto, client)
            if sg is not None:
                v = strategy_view(f"{names[sg.seat]} · solver play ({sg.street})", sg, "next decision after this step")
                v.tag = "solver"
                emit([v])
    return load
