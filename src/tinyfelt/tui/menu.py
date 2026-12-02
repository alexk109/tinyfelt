"""Start menu shown after the splash: 6-max / heads-up / review / settings / quit (arrows + Enter)."""
from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import Screen
from textual.widgets import Static

from . import theme as th

ITEMS = [("6max", "6-max"), ("hu", "heads-up"), ("review", "review"), ("settings", "settings"), ("quit", "quit")]


class MenuScreen(Screen):
    BINDINGS = [
        Binding("up", "move(-1)", show=False), Binding("down", "move(1)", show=False),
        Binding("k", "move(-1)", show=False), Binding("j", "move(1)", show=False),
        Binding("enter", "choose", "select"), Binding("q", "choose_quit", show=False),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.cursor = 0

    def compose(self) -> ComposeResult:
        with Vertical(id="menu"):
            yield Static(Text("t i n y f e l t", style=f"bold {th.TEXT}"), id="menu-title")
            yield Static(id="menu-items")

    def on_mount(self) -> None:
        self._draw()

    def restyle(self) -> None:
        self.query_one("#menu-title", Static).update(Text("t i n y f e l t", style=f"bold {th.TEXT}"))
        self._draw()

    def _draw(self) -> None:
        out = Text()
        for i, (_, label) in enumerate(ITEMS):
            cur = i == self.cursor
            out.append("❯ " if cur else "  ", style=th.ACCENT)
            out.append(label, style=f"bold {th.ACCENT}" if cur else th.TEXT)
            out.append("\n")
        out.append("\n↑↓ move   enter select", style=th.DIM)
        self.query_one("#menu-items", Static).update(out)

    @property
    def current(self) -> str:
        return ITEMS[self.cursor][0]

    def action_move(self, d: int) -> None:
        self.cursor = (self.cursor + d) % len(ITEMS)
        self._draw()

    def action_choose_quit(self) -> None:
        self.app.exit()

    def action_choose(self) -> None:
        k = self.current
        if k in ("6max", "hu"):
            self.app.start_mode(k)
        elif k == "review":
            self.app.open_last_review()
        elif k == "settings":
            self.app.open_settings()
        else:
            self.app.exit()
