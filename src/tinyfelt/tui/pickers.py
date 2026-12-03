"""Point-and-pick screens for the analysis board: a list of choices, a 52-card picker (optionally shaded by what each
card does to the players' chances) and a 13x13 range painter. Arrows + Enter everywhere; typing "As" also picks a
card. Colours: theme tokens only."""
from __future__ import annotations

from typing import Any

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import Footer, OptionList, Static
from textual.widgets.option_list import Option

from tinyfelt.analysis.setup import grid_to_range, range_to_grid
from tinyfelt.coach.rangeview import GRID_RANKS, cell_label
from tinyfelt.ranges.range import Range, combos_count

from . import theme as th
from .range_view import blend, contrast
from .render import SUIT_SYM, cards_plain

SUITS = "shdc"


def _suit_col(s: str) -> str:
    return th.SUIT_RED if s in "hd" else th.TEXT


def delta_bg(d: float, scale: float = 0.2) -> str:
    """Equity change -> background: worse = BAD, flat = page, better = GOOD (shaded, never a solid wall)."""
    x = max(-1.0, min(1.0, d / scale))
    col = th.GOOD if x > 0 else th.BAD
    f = 0.65 * abs(x)
    return blend([th.BG, col], [1 - f, f])


# --------------------------------------------------------------------------- a list of choices
class ChoiceScreen(Screen[str]):
    """Title, a short list, Enter picks (returns the option id), Esc returns ''."""
    BINDINGS = [Binding("escape", "cancel", "back"), Binding("enter", "noop", "choose")]

    def __init__(self, title: str, options: list[tuple[str, str]], hint: str = "", start: int = 0) -> None:
        super().__init__()
        self.heading, self.options, self.hint, self.start = title, options, hint, start

    def compose(self) -> ComposeResult:
        yield Static(Text.assemble((self.heading, f"bold {th.ACCENT}"), (f"    {self.hint}" if self.hint else "", th.DIM)),
                     classes="title")
        yield OptionList(*[Option(label, id=oid) for oid, label in self.options], id="choices")
        yield Footer()

    def on_mount(self) -> None:
        ol = self.query_one(OptionList)
        ol.highlighted = min(self.start, len(self.options) - 1)
        ol.focus()

    def restyle(self) -> None:
        """Nothing here bakes colours into text."""

    def on_option_list_option_selected(self, ev: OptionList.OptionSelected) -> None:
        self.dismiss(ev.option.id or "")

    def action_cancel(self) -> None:
        self.dismiss("")

    def action_noop(self) -> None:
        """Enter is the list's own select; the binding only labels it in the footer."""


# --------------------------------------------------------------------------- 52 cards
class CardPicker(Screen[list[str]]):
    """Suits as rows, ranks as columns. Arrows move, Enter picks, Backspace takes the last one back; typing a rank
    then a suit ("A" "s") picks that card. Returns the cards (or [] on Esc).

    heat: {card: {player: equity change}} shades each card by what it does to `who` (Tab switches player)."""
    BINDINGS = [Binding("escape", "cancel", "back"), Binding("enter", "pick", "pick"),
                Binding("left", "move(0,-1)", show=False), Binding("right", "move(0,1)", show=False),
                Binding("up", "move(-1,0)", show=False), Binding("down", "move(1,0)", show=False),
                Binding("backspace", "undo", show=False), Binding("tab", "who", show=False)]

    def __init__(self, title: str, count: int, dead: set[str] | None = None, hint: str = "", skip: str = "skip",
                 heat: dict[str, dict[str, float]] | None = None, who: str = "",
                 equity: dict[str, dict[str, float]] | None = None) -> None:
        super().__init__()
        self.heading, self.count, self.dead = title, count, dead or set()
        self.hint, self.skip = hint, skip
        self.heat = heat or {}
        self.equity = equity or {}
        players = list(next(iter(self.heat.values()), {}).keys())
        self.players = players
        self.who = who if who in players else (players[0] if players else "")
        self.cards: list[str] = []
        self.r = self.c = 0
        self.pending = ""

    def compose(self) -> ComposeResult:
        yield Static(id="cp-title", classes="title")
        yield Static(id="cp-body")
        yield Footer()

    def on_mount(self) -> None:
        self._draw()

    def restyle(self) -> None:
        self._draw()

    def card_at(self, r: int, c: int) -> str:
        return GRID_RANKS[c] + SUITS[r]

    @property
    def cursor_card(self) -> str:
        return self.card_at(self.r, self.c)

    def _draw(self) -> None:
        title = Text.assemble((self.heading, f"bold {th.ACCENT}"),
                              (f"    {self.hint or 'pick ' + str(self.count) + ' card' + ('s' if self.count > 1 else '')}"
                               f"  ({len(self.cards)} of {self.count})", th.DIM))
        self.query_one("#cp-title", Static).update(title)
        t = Text()
        if self.cards:
            t.append("Picked  ", style=th.DIM)
            t.append_text(cards_plain(self.cards))
            t.append("\n\n")
        else:
            t.append("\n\n")
        t.append("      " + "".join(f" {r}  " for r in GRID_RANKS) + "\n", style=th.DIM)
        for ri, s in enumerate(SUITS):
            t.append(f"  {SUIT_SYM[s]}   ", style=_suit_col(s))
            for ci, rk in enumerate(GRID_RANKS):
                card = rk + s
                label = f" {rk}{SUIT_SYM[s]} "
                cur = (ri, ci) == (self.r, self.c)
                if card in self.dead or card in self.cards:
                    st = f"{th.FAINT} on {th.GHOST}" if card in self.dead else f"bold {th.ON_ACCENT} on {th.ACCENT}"
                elif card in self.heat and self.who:
                    bg = delta_bg(self.heat[card].get(self.who, 0.0))
                    st = f"{_suit_col(s) if _suit_col(s) != th.TEXT else contrast(bg)} on {bg}"
                else:
                    st = _suit_col(s)
                if cur:
                    st = f"bold reverse {th.ACCENT}" if card not in self.dead else f"reverse {th.FAINT}"
                t.append(label, style=st)
            t.append("\n\n" if self.heat else "\n")
        t.append("\n")
        if self.heat and self.who:
            t.append(f"shaded by what each card does to {self.who}'s chance to win   ", style=th.DIM)
            t.append("  worse ", style=f"{th.TEXT} on {delta_bg(-0.2)}")
            t.append("  same ", style=f"{th.TEXT} on {th.BG}")
            t.append("  better ", style=f"{th.TEXT} on {delta_bg(0.2)}")
            t.append("\n")
            e = self.equity.get(self.cursor_card)
            if e:
                t.append(f"\n{cards_plain([self.cursor_card]).plain}  ", style=th.TEXT)
                t.append("   ".join(f"{p} {v * 100:.0f}%" for p, v in e.items()), style=th.TEXT)
                t.append("\n")
            t.append("\ntab: another player   ", style=th.FAINT)
        t.append("arrows and enter, or type a card like As" + ("   backspace takes one back" if self.cards else ""),
                 style=th.FAINT)
        self.query_one("#cp-body", Static).update(t)

    def action_move(self, dr: int, dc: int) -> None:
        self.r, self.c = (self.r + dr) % 4, (self.c + dc) % 13
        self._draw()

    def action_who(self) -> None:
        if self.players:
            self.who = self.players[(self.players.index(self.who) + 1) % len(self.players)]
            self._draw()

    def _take(self, card: str) -> None:
        if card in self.dead or card in self.cards:
            self.notify(f"{card} is already used", severity="warning", timeout=2)
            return
        self.cards.append(card)
        if len(self.cards) >= self.count:
            self.dismiss(list(self.cards))
        else:
            self._draw()

    def action_pick(self) -> None:
        self._take(self.cursor_card)

    def action_undo(self) -> None:
        if self.cards:
            self.cards.pop()
            self._draw()

    def action_cancel(self) -> None:
        self.dismiss([])

    def on_key(self, ev: Any) -> None:
        ch = (ev.character or "").upper()
        if not ch:
            return
        if ch in GRID_RANKS:
            self.pending = ch
            self.c = GRID_RANKS.index(ch)
            ev.stop()
            self._draw()
        elif self.pending and ch in "SHDC":
            self.r, self.c = SUITS.index(ch.lower()), GRID_RANKS.index(self.pending)
            self.pending = ""
            ev.stop()
            self._take(self.cursor_card)


# --------------------------------------------------------------------------- paint a range
class RangePainter(Screen[str]):
    """The 13x13 grid, editable. Enter toggles the hand under the cursor, 1-9 set its weight (10-90%), 0 clears it;
    shift+arrows paint with the last weight while moving. Esc keeps what you painted (returns the range text)."""
    BINDINGS = [Binding("escape", "done", "done"), Binding("enter", "toggle", "in / out"),
                Binding("left", "move(0,-1)", show=False), Binding("right", "move(0,1)", show=False),
                Binding("up", "move(-1,0)", show=False), Binding("down", "move(1,0)", show=False),
                Binding("shift+left", "paint(0,-1)", show=False), Binding("shift+right", "paint(0,1)", show=False),
                Binding("shift+up", "paint(-1,0)", show=False), Binding("shift+down", "paint(1,0)", show=False),
                Binding("1", "set(0.1)", "weight", key_display="1-9"),
                *[Binding(str(d), f"set({d / 10})", show=False) for d in range(2, 10)],
                Binding("0", "set(0)", show=False), Binding("x", "clear", show=False), Binding("a", "fill", show=False)]

    def __init__(self, who: str, start: Range, dead: set[str] | None = None) -> None:
        super().__init__()
        self.who = who
        self.grid = [row[:] for row in range_to_grid(start)]
        self.r = self.c = 0
        self.brush = 1.0
        self.dead = dead or set()

    def compose(self) -> ComposeResult:
        yield Static(id="rp-title", classes="title")
        yield Static(id="rp-body")
        yield Footer()

    def on_mount(self) -> None:
        self._draw()

    def restyle(self) -> None:
        self._draw()

    def _range(self) -> Range:
        return grid_to_range(self.grid)

    def text(self) -> str:
        from tinyfelt.ranges.range import serialize
        return serialize(self._range())

    def _draw(self) -> None:
        n = combos_count(self._range())
        self.query_one("#rp-title", Static).update(Text.assemble(
            (f"{self.who}'s range", f"bold {th.ACCENT}"), (f"    {n:.0f} combos ({n / 13.26:.0f}% of all hands)", th.DIM)))
        t = Text("\n")
        for i in range(13):
            for j in range(13):
                w = self.grid[i][j]
                lab = cell_label(i, j)
                bg = blend([th.BG, th.ACCENT], [1 - 0.55 * min(1, w), 0.55 * min(1, w)]) if w > 0.005 else th.GHOST
                fg = contrast(bg) if w > 0.005 else th.FAINT
                if (i, j) == (self.r, self.c):
                    t.append(f"{lab:<3}", style=f"bold reverse {th.ACCENT}")
                    t.append(" ")
                else:
                    t.append(f"{lab:<3} ", style=f"{fg} on {bg}")
            t.append("\n")
        w = self.grid[self.r][self.c]
        t.append(f"\n{cell_label(self.r, self.c)}  ", style=f"bold {th.TEXT}")
        t.append(f"{w * 100:.0f}% of this hand's combos are in" if w > 0.005 else "not in the range", style=th.DIM)
        t.append("\n\nenter in/out   1-9 weight   shift+arrows paint   a all   x clear   esc done", style=th.FAINT)
        self.query_one("#rp-body", Static).update(t)

    def action_move(self, dr: int, dc: int) -> None:
        self.r, self.c = (self.r + dr) % 13, (self.c + dc) % 13
        self._draw()

    def action_paint(self, dr: int, dc: int) -> None:
        self.r, self.c = (self.r + dr) % 13, (self.c + dc) % 13
        self.grid[self.r][self.c] = self.brush
        self._draw()

    def action_toggle(self) -> None:
        g = self.grid[self.r]
        g[self.c] = 0.0 if g[self.c] > 0.005 else self.brush if self.brush > 0 else 1.0
        self._draw()

    def action_set(self, w: float) -> None:
        self.grid[self.r][self.c] = w
        if w > 0:
            self.brush = w
        self._draw()

    def action_clear(self) -> None:
        self.grid = [[0.0] * 13 for _ in range(13)]
        self._draw()

    def action_fill(self) -> None:
        self.grid = [[1.0] * 13 for _ in range(13)]
        self._draw()

    def action_done(self) -> None:
        self.dismiss(self.text())
