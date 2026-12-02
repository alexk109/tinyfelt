"""Start menu shown after the splash: 6-max / heads-up / review / settings / quit (arrows + Enter)."""
from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import Screen
from textual.widgets import Static

from .theme import ACCENT, DIM, TEXT

ITEMS = [("6max", "6-max"), ("hu", "heads-up"), ("review", "review"), ("settings", "settings"), ("quit", "quit")]


class MenuScreen(Screen):
    BINDINGS = [
        Binding("up", "move(-1)", show=False), Binding("down", "move(1)", show=False),
        Binding("k", "move(-1)", show=False), Binding("j", "move(1)", show=False),
        Binding("enter", "choose", "select"), Binding("q", "choose_quit", show=False),
        Binding("escape", "resume", show=False), Binding("m", "resume", show=False),
    ]

    def __init__(self, paused: bool = False) -> None:
        """paused: opened from a live table (adds "resume"; Esc/m return to the table)."""
        super().__init__()
        self.paused = paused
        self.items = ([("resume", "resume")] if paused else []) + ITEMS
        self.cursor = 0

    def compose(self) -> ComposeResult:
        with Vertical(id="menu"):
            yield Static(Text("t i n y f e l t", style=f"bold {TEXT}"), id="menu-title")
            yield Static(id="menu-items")

    def on_mount(self) -> None:
        self._draw()

    def _draw(self) -> None:
        out = Text()
        for i, (_, label) in enumerate(self.items):
            cur = i == self.cursor
            out.append("❯ " if cur else "  ", style=ACCENT)
            out.append(label, style=f"bold {ACCENT}" if cur else TEXT)
            out.append("\n")
        out.append("\n↑↓ move   enter select" + ("   esc resume" if self.paused else ""), style=DIM)
        self.query_one("#menu-items", Static).update(out)

    @property
    def current(self) -> str:
        return self.items[self.cursor][0]

    def action_move(self, d: int) -> None:
        self.cursor = (self.cursor + d) % len(self.items)
        self._draw()

    def action_choose_quit(self) -> None:
        self.app.exit()

    def action_resume(self) -> None:
        if self.paused:
            self.app.pop_screen()

    def action_choose(self) -> None:
        k = self.current
        if k == "resume":
            self.action_resume()
        elif k in ("6max", "hu"):
            self.app.start_mode(k)
        elif k == "review":
            self.app.open_last_review()
        elif k == "settings":
            self.app.open_settings()
        else:
            self.app.exit()
