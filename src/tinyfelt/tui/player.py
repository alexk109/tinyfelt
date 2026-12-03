"""Seat picker (key w) and the player detail screen: session vs all-time stats, style/difficulty."""
from __future__ import annotations

from typing import Any

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import ModalScreen, Screen
from textual.widgets import Footer, OptionList, Static

from . import theme as th
from .ui import glossary, style_label

ROWS: list[tuple[str, str, str]] = [   # (label, stats key, kind)
    ("VPIP", "vpip", "pct"), ("PFR", "pfr", "pct"), ("3bet", "3bet", "pct"), ("AF", "af", "num"),
    ("c-bet", "cbet", "pct"), ("fold to c-bet", "fold_to_cbet", "pct"), ("WTSD", "wtsd", "pct"),
    ("W$SD", "wsd", "pct"), ("bb/100", "bb_per_100", "bb"), ("hands", "hands", "int"),
]


def fmt_stat(v: float | None, kind: str) -> str:
    if v is None:
        return "-"
    return {"pct": f"{v * 100:.0f}%", "num": f"{v:.1f}", "bb": f"{v:+.1f}", "int": f"{int(v)}"}[kind]


def render_player(entry: dict[str, Any], hero: bool) -> Text:
    t = Text()
    t.append("You" if hero else entry["name"], style=f"bold {th.ACCENT}")
    prof = entry.get("profile")
    if entry.get("hidden") and not hero:
        t.append("   skill hidden", style=th.DIM)
    elif prof and not hero:
        t.append(f"   {style_label(prof['name'])}", style=th.TEXT)
        t.append(f"   target VPIP/PFR {prof['vpip_target'] * 100:.0f}/{prof['pfr_target'] * 100:.0f}"
                 f" · aggression {prof['aggression']:.1f} · c-bet {prof['cbet_freq'] * 100:.0f}%", style=th.DIM)
    t.append("\n\n")
    hid = bool(entry.get("hidden")) and not hero      # mystery seat: this session only (no all-time identity)
    t.append(f"{'':<16}{'session':>10}{'' if hid else 'all-time':>10}\n", style=th.DIM)
    for label, key, kind in ROWS:
        t.append(f"{label:<16}", style=th.DIM)
        t.append(f"{fmt_stat(entry['session'].get(key), kind):>10}", style=th.TEXT)
        t.append(("" if hid else f"{fmt_stat(entry['all'].get(key), kind):>10}") + "\n", style=th.TEXT)
    t.append("\n")
    t.append_text(glossary(["VPIP", "PFR", "3-bet", "AF", "c-bet", "WTSD", "W$SD", "bb/100"]))
    return t


class SeatPicker(ModalScreen[int | None]):
    BINDINGS = [Binding("escape", "dismiss_none", "close"), Binding("w", "dismiss_none", "close", show=False)]

    def __init__(self, names: list[str], hero: int = 0) -> None:
        super().__init__()
        self.names = names
        self.hero = hero

    def compose(self) -> ComposeResult:
        yield Static(Text("Who?", style=th.DIM), classes="modal")
        yield OptionList(*[("You" if s == self.hero else n) for s, n in enumerate(self.names)], id="seat-list")

    def on_mount(self) -> None:
        self.query_one(OptionList).focus()

    def on_option_list_option_selected(self, ev: OptionList.OptionSelected) -> None:
        self.dismiss(ev.option_index)

    def action_dismiss_none(self) -> None:
        self.dismiss(None)


class PlayerScreen(Screen):
    BINDINGS = [Binding("escape", "app.pop_screen", "back"), Binding("q", "app.pop_screen", "back", show=False),
                Binding("p", "progress", "progress")]

    def __init__(self, entry: dict[str, Any], hero: bool) -> None:
        super().__init__()
        self.entry = entry
        self.is_hero = hero

    def compose(self) -> ComposeResult:
        yield Static(render_player(self.entry, self.is_hero), id="player-body", classes="title")
        yield Footer()

    def action_progress(self) -> None:
        if self.is_hero:
            self.app.open_progress()
