"""Startup splash: a small row of cards drawn in the active style + the wordmark; Enter to start.

Everything is drawn from theme tokens (no fixed-colour art), so it matches whichever style is chosen.
The old jester logo asset is no longer used here (a new logo is still to be picked: design/DECISIONS.md)."""
from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import Screen
from textual.widgets import Static

from . import theme as th
from .render import card_face

SPLASH_CARDS: list[str | None] = [None, "As", "Kh"]   # None = a back in the style's pattern


def wordmark() -> list[Text]:
    return [Text.assemble(("◆  ", th.ACCENT), ("t i n y f e l t", f"bold {th.TEXT}"))]


def splash_art(w: int = 9, h: int = 6, gap: int = 2) -> list[Text]:
    """Cards side by side, each w x h cells; rows are fixed-width and never wrap."""
    blocks = [card_face(c, w, h, back=c is None) for c in SPLASH_CARDS]
    rows = []
    for parts in zip(*blocks):
        t = Text(no_wrap=True, overflow="crop")
        for i, p in enumerate(parts):
            if i:
                t.append(" " * gap)
            t.append_text(p)
        rows.append(t)
    return rows


def fixed(lines: list[Text], id: str) -> Static:
    """A Static sized exactly to its art: with width:auto Rich would wrap art rows at their spaces."""
    st = Static(Text("\n", no_wrap=True).join(lines), id=id)
    st.styles.width = max((l.cell_len for l in lines), default=1)
    st.styles.height = len(lines)
    return st


class SplashScreen(Screen):
    BINDINGS = [Binding("enter", "start", "start"), Binding("space", "start", show=False)]

    def compose(self) -> ComposeResult:
        with Vertical(id="splash"):
            yield fixed(splash_art(), "splash-logo")
            yield fixed(wordmark(), "splash-title")
            yield fixed([Text.assemble(("❯ ", th.ACCENT), ("start", f"bold {th.ACCENT}"), ("     enter", th.DIM))],
                        "splash-go")

    def action_start(self) -> None:
        self.app.start_game()
