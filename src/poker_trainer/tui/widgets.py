"""Textual widgets: SeatPanel, BoardView, ActionBar, LogPanel, StatsTable."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from rich.text import Text
from textual.containers import Grid
from textual.widgets import DataTable, RichLog, Static

from .theme import ACCENT, ACCENT2, BAD, DIM, FAINT, GOOD, SHIMMER, TEXT, WIN
from .render import (SeatState, TableState, card_lines, cards_lines, fmt_bb, hjoin)

SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


def shimmer(text: str, frame: int) -> Text:
    """Quiet moment: a soft highlight drifting across dim text."""
    out = Text()
    ramp = SHIMMER
    for i, ch in enumerate(text):
        out.append(ch, style=ramp[(i - frame) % len(ramp)])
    return out


def center_block(lines: list[Text], width: int) -> Text:
    w = max((l.cell_len for l in lines), default=0)
    pad = " " * max(0, (width - w) // 2)
    out = Text(no_wrap=True, overflow="crop")
    for i, l in enumerate(lines):
        if i:
            out.append("\n")
        out.append(pad)
        out.append_text(l)
    return out


class SeatPanel(Static):
    """One seat, almost typographic: cards (thin outline) beside three lines of text."""

    def __init__(self, seat: int, **kw: Any) -> None:
        super().__init__(**kw)
        self.seat = seat
        self.seat_state: SeatState | None = None
        self.bb = 100
        self.is_button = False
        self.thinking = False
        self.frame = 0
        self.hero = False
        self.acting = False

    def on_mount(self) -> None:
        self.set_interval(0.12, self._tick)

    def _tick(self) -> None:
        if self.thinking:
            self.frame += 1
            self.refresh()

    def set_state(self, s: SeatState | None, bb: int, button: bool, acting: bool, thinking: bool,
                  hero: bool, over: bool) -> None:
        self.seat_state, self.bb, self.is_button, self.thinking, self.hero = s, bb, button, thinking, hero
        self.acting = acting
        self.set_class(bool(s and s.folded), "folded")
        self.refresh()

    def render(self) -> Text:
        s = self.seat_state
        if s is None:
            return Text()
        folded = s.folded
        name = "You" if self.hero else s.name
        l1 = Text()
        l1.append(name, style=("bold " + ACCENT) if self.hero else (DIM if folded else "bold " + TEXT))
        l1.append(f"  {s.position}", style=DIM)
        if self.is_button:
            l1.append("  ●", style=TEXT)
        l2 = Text()
        l2.append(f"{fmt_bb(s.stack, self.bb)}", style=DIM if folded else TEXT)
        l2.append(" bb", style=DIM)
        if s.bet:
            l2.append(f"   bet {fmt_bb(s.bet, self.bb)}", style=TEXT)
        l3 = Text()
        if self.thinking:
            l3.append(SPINNER[self.frame % len(SPINNER)] + " ", style=ACCENT2)
            l3.append_text(shimmer("is thinking", self.frame))
        elif folded:
            l3.append("folded", style=FAINT)
        elif s.all_in:
            l3.append("all-in", style="bold " + TEXT)
        elif self.acting and not self.hero:
            l3.append("to act", style=DIM)
        if folded:
            cards = [Text(" " * 11) for _ in range(4)]
        elif s.revealed and s.hole:
            cards = cards_lines(s.hole)
        else:
            cards = cards_lines(None, back=2)
        text = [l1, l2, l3, Text("")]
        return center_block(hjoin([cards, [Text("  ")] * 4, text], sep=""), self.size.width or 30)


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
        if st is None:
            return Text()
        lines = cards_lines(st.board, pad_to=5, sep=" ")
        info = Text()
        info.append(f"{st.street}", style=DIM)
        info.append("   pot ", style=DIM)
        info.append(f"{fmt_bb(st.pot, st.bb)} bb", style="bold " + ACCENT)
        lines += [Text(""), info]
        if self.message:
            lines.append(Text(self.message, style=DIM))
        return center_block(lines, self.size.width or 30)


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
            out.append("❯ " if sel else "  ", style=ACCENT)
            out.append(label, style=f"bold {ACCENT}" if sel else (TEXT if i == self.sel1 else DIM))
            out.append("     ")
        out.append("\n\n")
        if self.raise_selected:
            out.append("  ")
            for i, p in enumerate(self.presets):
                sel = self.row == 1 and i == self.sel2
                out.append(f"{p.key} ", style=DIM)
                out.append(p.text, style=f"bold {ACCENT} underline" if sel else TEXT)
                out.append("   ")
            sel = self.row == 1 and self.sel2 >= len(self.presets)
            out.append("custom", style=f"bold {ACCENT} underline" if sel else TEXT)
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
            label = Text("You" if s == hero else name, style=ACCENT if s == hero else TEXT)
            if not d:
                self.add_row(label, "-", "-", "-", "-")
                continue
            af = "-" if d["af"] is None else f"{d['af']:.1f}"
            bph = "-" if d["bb_per_100"] is None else f"{d['bb_per_100']:+.0f}"
            self.add_row(label, pct(d["vpip"]), pct(d["pfr"]), af, bph)


class TableView(Grid):
    """Seats around a central board, clockwise, hero bottom centre:
         2   3   4
         1  board  5
             0
    """

    ORDER = [2, 3, 4, 1, None, 5, "", 0, ""]

    DEFAULT_CSS = """
    TableView { grid-size: 3 3; grid-rows: 4 1fr 4; grid-gutter: 0 0; height: 1fr; }
    TableView BoardView { content-align: center middle; height: 100%; }
    TableView SeatPanel { height: 4; }
    TableView .mid { height: 100%; content-align: center middle; }
    """

    def compose(self):
        for s in self.ORDER:
            if s is None:
                yield BoardView(id="board")
            elif s == "":
                yield Static()
            else:
                yield SeatPanel(s, id=f"seat{s}", classes="seat" + (" mid" if s in (1, 5) else ""))

    def show(self, st: TableState | None, message: str = "", thinking: int | None = None,
             acting: int | None = None) -> None:
        self.query_one(BoardView).set_state(st, message)
        for p in self.query(SeatPanel):
            seat = st.seats[p.seat] if st and p.seat < len(st.seats) else None
            p.set_state(seat, st.bb if st else 100, bool(st and st.button == p.seat),
                        acting == p.seat, thinking == p.seat, bool(st and st.hero == p.seat),
                        bool(st and st.over))


class WinBanner(Static):
    """Hook for a big-win moment: ``flash("+12.2bb")`` shows large text for ~1s, then fades out.
    Deliberately plain; a later design will style it."""

    DEFAULT_CSS = """
    WinBanner { layer: overlay; width: 100%; height: 5; margin-top: 10; display: none;
                content-align: center middle; text-align: center; background: transparent; }
    """

    def flash(self, text: str, hold: float = 0.7, fade: float = 0.3) -> None:
        big = "  ".join(text)
        self.update(Text(big, style="bold " + WIN, justify="center"))
        self.styles.animate("opacity", 1.0, duration=0)  # reset
        self.styles.opacity = 1.0
        self.display = True
        self.set_timer(hold, lambda: self.styles.animate("opacity", 0.0, duration=fade, on_complete=self._hide))

    def _hide(self) -> None:
        self.display = False
