"""Settings screen: per-seat bot style, solver toggle, bot delay. Applied at the next hand."""
from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, Select, Static, Switch

from .driver import STYLES, Settings
from .render import ACCENT, DIM


class SettingsScreen(ModalScreen[Settings | None]):
    BINDINGS = [Binding("escape", "cancel", "Cancel"), Binding("ctrl+s", "save", "Save")]

    def __init__(self, settings: Settings, solver_ok: bool, **kw) -> None:
        super().__init__(**kw)
        self.s = settings.copy()
        self.solver_ok = solver_ok

    def compose(self) -> ComposeResult:
        with Vertical(id="settings-box", classes="modal"):
            yield Static(Text("Settings", style=f"bold {ACCENT}"))
            yield Static(Text("Applied at the next hand.", style=DIM))
            for i, st in enumerate(self.s.styles, 1):
                with Horizontal(classes="row"):
                    yield Static(f"Seat {i}", classes="lbl")
                    yield Select([(x, x) for x in STYLES], value=st, allow_blank=False, id=f"style{i}")
            with Horizontal(classes="row"):
                yield Static("Solver", classes="lbl")
                yield Switch(self.s.solver and self.solver_ok, id="solver", disabled=not self.solver_ok)
                if not self.solver_ok:
                    yield Static(Text("  binary not found", style=DIM))
            with Horizontal(classes="row"):
                yield Static("Bot delay (s)", classes="lbl")
                yield Input(f"{self.s.delay:g}", id="delay", type="number")
            yield Static(Text("ctrl+s save  ·  esc cancel", style=DIM))

    def action_cancel(self) -> None:
        self.dismiss(None)

    def action_save(self) -> None:
        styles = [self.query_one(f"#style{i}", Select).value for i in range(1, len(self.s.styles) + 1)]
        try:
            delay = max(0.0, min(5.0, float(self.query_one("#delay", Input).value)))
        except ValueError:
            delay = self.s.delay
        self.dismiss(Settings([str(x) for x in styles], self.query_one("#solver", Switch).value, delay))

    def on_input_submitted(self, ev: Input.Submitted) -> None:
        self.action_save()
