"""Startup splash: logo (assets/logo_large.json) or a text wordmark; Enter to start."""
from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import Static

from . import theme as th
from .logo import load_art, load_logo
from .render import cards_lines


def wordmark() -> list[Text]:
    return [Text.assemble(("◆  ", th.ACCENT), ("t i n y f e l t", f"bold {th.TEXT}"))]


class SplashScreen(Screen):
    BINDINGS = [Binding("enter", "start", "start"), Binding("space", "start", show=False)]

    def compose(self) -> ComposeResult:
        logo = load_logo("large")
        with Vertical(id="splash"):
            back = load_art("cardback_splash")
            w, h = self.app.size
            if logo and back and w >= 92 and h >= 36:   # joker + card back side by side only when it fits
                with Horizontal(id="splash-art"):
                    yield Static(Text("\n").join(logo), id="splash-logo")
                    yield Static(Text("\n").join(back), id="splash-back")
            elif logo:
                yield Static(Text("\n").join(logo), id="splash-logo")
            else:
                yield Static(Text("\n").join(cards_lines(None, back=3, sep="  ")), id="splash-logo")
            yield Static(Text("\n").join(wordmark()), id="splash-title")
            yield Static(Text.assemble(("❯ ", th.ACCENT), ("start", f"bold {th.ACCENT}"), ("     enter", th.DIM)),
                         id="splash-go")

    def action_start(self) -> None:
        self.app.start_game()
