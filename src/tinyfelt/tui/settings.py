"""Settings screen: simple option rows. Up/Down moves between rows, Left/Right cycles the value,
Enter / Ctrl+S saves, Esc cancels. Applied at the next hand (speed immediately)."""
from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Static

from tinyfelt.config import CARD_BACKS, THEMES
from tinyfelt.perf import TIERS

from . import theme as th
from .driver import SPEEDS, STYLES, Settings


class SettingsScreen(ModalScreen[Settings | None]):
    BINDINGS = [
        Binding("escape", "cancel", "Cancel"), Binding("ctrl+s", "save", "Save"), Binding("enter", "save", "Save"),
        Binding("up", "move(-1)", show=False), Binding("down", "move(1)", show=False),
        Binding("left", "cycle(-1)", show=False), Binding("right", "cycle(1)", show=False),
        Binding("space", "cycle(1)", show=False),
    ]

    def __init__(self, settings: Settings, solver_ok: bool, **kw) -> None:
        super().__init__(**kw)
        self.s = settings.copy()
        self.solver_ok = solver_ok
        self.cursor = 0
        # rows: (label, options, current index)
        self.rows: list[tuple[str, list[str], int]] = []
        for i, st in enumerate(self.s.styles, 1):
            self.rows.append((f"Seat {i}", list(STYLES), STYLES.index(st) if st in STYLES else 0))
        self.rows.append(("Solver", ["on", "off"] if solver_ok else ["unavailable"],
                          0 if (self.s.solver and solver_ok) else (1 if solver_ok else 0)))
        speeds = list(SPEEDS)
        self.rows.append(("Bot speed", speeds, speeds.index(self.s.speed) if self.s.speed in speeds else 2))
        self.rows.append(("Card deck", ["4-colour", "2-colour"], 0 if self.s.four_color else 1))
        self.rows.append(("Card back", list(CARD_BACKS),
                          CARD_BACKS.index(self.s.card_back) if self.s.card_back in CARD_BACKS else 0))
        self.rows.append(("Compute", list(TIERS), TIERS.index(self.s.perf) if self.s.perf in TIERS else 0))
        self.rows.append(("Style", list(THEMES), THEMES.index(self.s.theme) if self.s.theme in THEMES else 0))

    def compose(self) -> ComposeResult:
        with Vertical(id="settings-box", classes="modal"):
            yield Static(id="settings-body")

    def on_mount(self) -> None:
        self._draw()

    def value(self, row: int) -> str:
        _, opts, i = self.rows[row]
        return opts[i]

    def _draw(self) -> None:
        out = Text()
        out.append("Settings\n", style=f"bold {th.ACCENT}")
        out.append("Bot styles and solver apply from the next hand.\n\n", style=th.DIM)
        for r, (label, opts, i) in enumerate(self.rows):
            if r == len(self.s.styles):
                out.append("\n")
            cur = r == self.cursor
            out.append("❯ " if cur else "  ", style=th.ACCENT)
            out.append(f"{label:<12}", style=f"bold {th.ACCENT}" if cur else th.TEXT)
            out.append("‹ " if cur and len(opts) > 1 else "  ", style=th.DIM)   # same column for every value
            out.append(opts[i], style=f"bold {th.ACCENT}" if cur else th.TEXT)
            if len(opts) > 1:
                out.append(" ›" if cur else "", style=th.DIM)
            out.append("\n")
        out.append("\n↑↓ move   ←→ change   enter save   esc cancel", style=th.DIM)
        self.query_one("#settings-body", Static).update(out)

    def action_move(self, d: int) -> None:
        self.cursor = max(0, min(len(self.rows) - 1, self.cursor + d))
        self._draw()

    def action_cycle(self, d: int) -> None:
        label, opts, i = self.rows[self.cursor]
        self.rows[self.cursor] = (label, opts, (i + d) % len(opts))
        self._draw()

    def action_cancel(self) -> None:
        self.dismiss(None)

    def action_save(self) -> None:
        n = len(self.s.styles)
        styles = [self.value(i) for i in range(n)]
        solver = self.solver_ok and self.value(n) == "on"
        self.dismiss(Settings(styles, solver, self.value(n + 1), self.value(n + 2) == "4-colour", self.value(n + 3),
                              perf=self.value(n + 4), theme=self.value(n + 5)))
