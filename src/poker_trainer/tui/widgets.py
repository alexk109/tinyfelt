"""Textual widgets: SeatPanel, BoardView, ActionBar, LogPanel, StatsTable."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from rich.text import Text
from textual.containers import Grid
from textual.widgets import DataTable, RichLog, Static

from .render import ACCENT, DIM, SeatState, TableState, cards_text, fmt_bb

SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


class SeatPanel(Static):
    """One seat: name, position, stack (bb), bet, cards, status."""

    def __init__(self, seat: int, **kw: Any) -> None:
        super().__init__(**kw)
        self.seat = seat
        self.seat_state: SeatState | None = None
        self.bb = 100
        self.is_button = False
        self.thinking = False
        self.frame = 0
        self.hero = False

    def on_mount(self) -> None:
        self.set_interval(0.1, self._tick)

    def _tick(self) -> None:
        if self.thinking:
            self.frame += 1
            self.refresh()

    def set_state(self, s: SeatState | None, bb: int, button: bool, acting: bool, thinking: bool,
                  hero: bool, over: bool) -> None:
        self.seat_state, self.bb, self.is_button, self.thinking, self.hero = s, bb, button, thinking, hero
        self.set_class(acting and not thinking, "acting")
        self.set_class(thinking, "thinking")
        self.set_class(bool(s and s.folded), "folded")
        self.refresh()

    def render(self) -> Text:
        s = self.seat_state
        out = Text()
        if s is None:
            return out
        name = "You" if self.hero else s.name
        out.append(name, style="bold " + (ACCENT if self.hero else "#d6d3c8"))
        out.append(f"  {s.position}", style=DIM)
        if self.is_button:
            out.append(" ●", style="bold #e5c07b")
        out.append("\n")
        out.append(f"{fmt_bb(s.stack, self.bb)}bb", style="#c2c0b6")
        if s.bet:
            out.append(f"   bet {fmt_bb(s.bet, self.bb)}", style="#e8a35c")
        out.append("\n")
        if not s.folded:
            if s.revealed and s.hole:
                out.append_text(cards_text(s.hole))
            else:
                out.append_text(cards_text(None, back=2))
        out.append("\n")
        if self.thinking:
            out.append(f"{SPINNER[self.frame % len(SPINNER)]} thinking", style=ACCENT)
        elif s.folded:
            out.append("folded", style=DIM)
        elif s.all_in:
            out.append("all-in", style="bold #e5c07b")
        return out


class BoardView(Static):
    """Board, pot, street, plus a one-line message."""

    def __init__(self, **kw: Any) -> None:
        super().__init__(**kw)
        self.state: TableState | None = None
        self.message = ""

    def set_state(self, st: TableState | None, message: str = "") -> None:
        self.state, self.message = st, message
        self.refresh()

    def render(self) -> Text:
        st = self.state
        out = Text(justify="center")
        if st is None:
            return out
        out.append_text(cards_text(st.board, pad_to=5, sep="  "))
        out.append("\n\n")
        out.append(f"{st.street}", style="#b4a7d6")
        out.append("   pot ", style=DIM)
        out.append(f"{fmt_bb(st.pot, st.bb)}bb", style="bold #e5c07b")
        if self.message:
            out.append("\n")
            out.append(self.message, style=ACCENT)
        return out


@dataclass
class Preset:
    key: str      # hotkey digit
    label: str
    amount: int   # raise-to chips
    text: str     # label with bb amount


class ActionBar(Static):
    """Arrow-key selectable action row; the raise row expands into presets + custom."""

    def __init__(self, **kw: Any) -> None:
        super().__init__(**kw)
        self.reset()

    def reset(self, message: str = "") -> None:
        self.row1: list[tuple[str, str]] = []
        self.presets: list[Preset] = []
        self.sel1 = self.sel2 = self.row = 0
        self.message = message
        self.custom_open = False
        self.refresh()

    def set_options(self, row1: list[tuple[str, str]], presets: list[Preset]) -> None:
        self.row1, self.presets, self.row, self.message = row1, presets, 0, ""
        kinds = [k for k, _ in row1]
        self.sel1 = kinds.index("call") if "call" in kinds else (kinds.index("check") if "check" in kinds else 0)
        self.sel2 = min(1, len(presets))  # default: second preset
        self.refresh()

    @property
    def active(self) -> bool:
        return bool(self.row1)

    @property
    def raise_selected(self) -> bool:
        return bool(self.row1) and self.row1[self.sel1][0] == "raise"

    def _row2_items(self) -> list[str]:
        return [p.key for p in self.presets] + ["custom"]

    def go_raise(self) -> None:
        for i, (k, _) in enumerate(self.row1):
            if k == "raise":
                self.sel1, self.row = i, 1
        self.refresh()

    def nav(self, dx: int, dy: int) -> None:
        if not self.row1 or self.custom_open:
            return
        if self.row == 0:
            if dy > 0 and self.raise_selected:
                self.row = 1
            else:
                d = dx or dy
                self.sel1 = max(0, min(len(self.row1) - 1, self.sel1 + d))
        else:
            if dy < 0:
                self.row = 0
            elif dx:
                self.sel2 = max(0, min(len(self.presets), self.sel2 + dx))
        self.refresh()

    def current(self) -> tuple[str, int | None] | None:
        """What Enter would do: (kind, amount) or None."""
        if not self.row1:
            return None
        if self.row == 0:
            k = self.row1[self.sel1][0]
            return ("enter_raise", None) if k == "raise" else (k, None)
        if self.sel2 >= len(self.presets):
            return ("custom", None)
        return ("raise", self.presets[self.sel2].amount)

    def render(self) -> Text:
        out = Text()
        if not self.row1:
            out.append(self.message, style=DIM)
            return out
        for i, (k, label) in enumerate(self.row1):
            sel = i == self.sel1 and self.row == 0
            out.append(f" {label} ", style=f"bold #1c1b19 on {ACCENT}" if sel else
                       ("bold #e8a35c" if (i == self.sel1) else "#c2c0b6"))
            out.append("   ")
        out.append("\n\n")
        if self.raise_selected:
            for i, p in enumerate(self.presets):
                sel = self.row == 1 and i == self.sel2
                out.append(f" {p.text} ", style=f"bold #1c1b19 on {ACCENT}" if sel else "#c2c0b6")
                out.append(" ")
            sel = self.row == 1 and self.sel2 >= len(self.presets)
            out.append(" Custom ", style=f"bold #1c1b19 on {ACCENT}" if sel else "#c2c0b6")
        return out


class LogPanel(RichLog):
    def __init__(self, **kw: Any) -> None:
        super().__init__(wrap=True, markup=False, highlight=False, **kw)

    def line(self, t: Text | str, gap: bool = False) -> None:
        if gap:
            self.write(Text(""))
        self.write(t if isinstance(t, Text) else Text(t))


class StatsTable(DataTable):
    def on_mount(self) -> None:
        self.cursor_type = "none"
        self.show_header = True
        self.add_columns("", "VPIP", "PFR", "AF", "bb/100")

    def refresh_stats(self, names: list[str], stats: dict[int, dict[str, Any]], hero: int = 0) -> None:
        self.clear()
        def pct(x: float | None) -> str:
            return "-" if x is None else f"{x * 100:.0f}"
        for s, name in enumerate(names):
            d = stats.get(str(s)) or stats.get(s)
            label = Text("You" if s == hero else name, style=ACCENT if s == hero else "")
            if not d:
                self.add_row(label, "-", "-", "-", "-")
                continue
            af = "-" if d["af"] is None else f"{d['af']:.1f}"
            bph = "-" if d["bb_per_100"] is None else f"{d['bb_per_100']:+.0f}"
            self.add_row(label, pct(d["vpip"]), pct(d["pfr"]), af, bph)


class TableView(Grid):
    """6 seats around a central board. Hero (seat 0) bottom centre, seats go clockwise."""

    ORDER = [2, 3, 4, None, 1, 0, 5]

    DEFAULT_CSS = """
    TableView { grid-size: 3 3; grid-rows: 6 1fr 6; grid-gutter: 0 1; height: 1fr; }
    TableView BoardView { column-span: 3; content-align: center middle; text-align: center; }
    """

    def compose(self):
        for s in self.ORDER:
            if s is None:
                yield BoardView(id="board")
            else:
                yield SeatPanel(s, id=f"seat{s}", classes="seat")

    def show(self, st: TableState | None, message: str = "", thinking: int | None = None,
             acting: int | None = None) -> None:
        self.query_one(BoardView).set_state(st, message)
        for p in self.query(SeatPanel):
            seat = st.seats[p.seat] if st and p.seat < len(st.seats) else None
            p.set_state(seat, st.bb if st else 100, bool(st and st.button == p.seat),
                        acting == p.seat, thinking == p.seat, bool(st and st.hero == p.seat),
                        bool(st and st.over))
