"""Settings screen: simple option rows. Up/Down moves between rows, Left/Right cycles the value,
Enter / Ctrl+S saves, Esc cancels. Applied at the next hand (speed immediately)."""
from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Static

from tinyfelt.config import THEMES
from tinyfelt.perf import TIERS

from dataclasses import replace

from . import theme as th
from .ui import keys_line, style_label
from .driver import RANDOM, SKILLS, SPEEDS, STYLES, Settings

STACK_OPTS = [20, 25, 30, 40, 50, 60, 75, 100, 125, 150, 200]
RAKE_OPTS = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 7.5, 10.0]
CAP_OPTS = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]
ANTE_OPTS = [0.0, 0.1, 0.25, 0.5, 1.0]
REBUY_OPTS = [0.0, 10.0, 20.0, 30.0, 50.0]
HERO_REBUY = ["auto", "ask"]


def _fmt(v: float, zero: str) -> str:
    return zero if not v else (f"{v:g}")


def _opts(vals: list[float], cur: float) -> list[float]:
    return sorted(set(vals) | {cur})


def table_rows(s: Settings) -> list[tuple[str, list[str], int]]:
    """Settings-screen rows for the Table section: (label, option strings, current index)."""
    cur_bb = s.stack // s.bb
    so = _opts([float(x) for x in STACK_OPTS], float(cur_bb))
    rk, cp, an, rb = (_opts(RAKE_OPTS, s.rake_pct), _opts(CAP_OPTS, s.rake_cap_bb), _opts(ANTE_OPTS, s.ante_bb),
                      _opts(REBUY_OPTS, s.bot_rebuy_pct))
    return [
        ("Stack (bb)", [f"{x:g}" for x in so], so.index(float(cur_bb))),
        ("Rake (%)", [_fmt(x, "off") for x in rk], rk.index(s.rake_pct)),
        ("Rake cap (bb)", [_fmt(x, "none") for x in cp], cp.index(s.rake_cap_bb)),
        ("No flop, no rake", ["off", "on"], int(s.no_flop_no_drop)),
        ("Ante (bb)", [_fmt(x, "none") for x in an], an.index(s.ante_bb)),
        ("Straddle", ["off", "on"], int(s.straddle)),
        ("Bots rebuy below (%)", [_fmt(x, "bust") for x in rb], rb.index(s.bot_rebuy_pct)),
        ("You rebuy", HERO_REBUY, HERO_REBUY.index(s.hero_rebuy) if s.hero_rebuy in HERO_REBUY else 0),
    ]


SIZES = ["6", "5", "4", "3"]
ROW_HELP = {
    "Compute": "auto picks from your CPU/RAM. low: fastest, heads-up bots use stored answers + quick turn/river solves, "
               "some spots fall back to rules of thumb. medium: heads-up bots solve live up to ~10 s, close to the solver. "
               "high: heads-up bots solve every spot and may think up to 30 s (most accurate)",
    "Training mode": "on: after every hand you acted in, its replay opens with the review running "
                     "(Enter = next hand, Esc = back to the table)",
    "Bot skill": "hidden: no difficulty word or skill-revealing name during play; review shows it afterwards",
    "Seat": "random draws a hidden difficulty for the seat each session",
    "Table size": "players at a 6-max table, you included (3-5 = short-handed); a new size starts a new table",
    "Stack (bb)": "starting chips in big blinds (next session)",
    "Rake (%)": "the house's cut of each pot",
    "Rake cap (bb)": "the most the house takes from one pot",
    "No flop, no rake": "no rake when the hand ends before the flop",
    "Ante (bb)": "everyone posts this before each hand",
    "Straddle": "the player after the big blind posts a blind of 2 bb",
    "Bots rebuy below (%)": "bots rebuy under this % of a full stack; bust = only when out",
    "You rebuy": "auto tops you up when you bust; ask checks with you first",
}


def table_apply(s: Settings, vals: list[str]) -> Settings:
    """New Settings with the Table-section option strings applied."""
    num = lambda x, zero: 0.0 if x == zero else float(x)  # noqa: E731
    return replace(s, stack=int(float(vals[0])) * s.bb, rake_pct=num(vals[1], "off"), rake_cap_bb=num(vals[2], "none"),
                   no_flop_no_drop=vals[3] == "on", ante_bb=num(vals[4], "none"), straddle=vals[5] == "on",
                   bot_rebuy_pct=num(vals[6], "bust"), hero_rebuy=vals[7])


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
        self.rows.append(("Compute", list(TIERS), TIERS.index(self.s.perf) if self.s.perf in TIERS else 0))
        self.rows.append(("Style", list(THEMES), THEMES.index(self.s.theme) if self.s.theme in THEMES else 0))
        self.rows.append(("Table size", SIZES, SIZES.index(str(self.s.table_size)) if str(self.s.table_size) in SIZES else 0))
        self.rows.append(("Bot skill", list(SKILLS), SKILLS.index(self.s.skill) if self.s.skill in SKILLS else 0))
        self.rows.append(("Training mode", ["off", "on"], int(self.s.training)))
        self.table_start = len(self.rows)
        self.rows += table_rows(self.s)

    def compose(self) -> ComposeResult:
        with Vertical(id="settings-box", classes="modal"):
            yield Static(id="settings-body")

    def on_mount(self) -> None:
        self._draw()

    def seats_used(self) -> int:
        """Bot seats in play: heads-up uses one; a ring table uses (table size - 1)."""
        if self.s.mode == "hu":
            return 1
        return int(self.value(len(self.s.styles) + 5)) - 1

    def value(self, row: int) -> str:
        _, opts, i = self.rows[row]
        return opts[i]

    def _draw(self) -> None:
        out = Text()
        out.append("Settings\n", style=f"bold {th.ACCENT}")
        out.append("Changes apply from the next hand.\n\n", style=th.DIM)
        for r, (label, opts, i) in enumerate(self.rows):
            if r == 0:
                out.append("Opponents\n", style=f"bold {th.DIM}")
            if r == len(self.s.styles):
                out.append("\nGame & look\n", style=f"bold {th.DIM}")
            if r == self.table_start:
                out.append("\nTable", style=f"bold {th.DIM}")
                out.append("   stack depth: next session\n", style=th.DIM)
            cur = r == self.cursor
            out.append("❯ " if cur else "  ", style=th.ACCENT)
            out.append(f"{label:<22}", style=f"bold {th.ACCENT}" if cur else th.TEXT)
            out.append("‹ " if cur and len(opts) > 1 else "  ", style=th.DIM)   # same column for every value
            shown = style_label(opts[i]) if r < len(self.s.styles) else opts[i]   # seats: casual, not "rec"
            if r < len(self.s.styles) and opts[i] != RANDOM and self.value(len(self.s.styles) + 6) == "hidden":
                shown = "hidden"                       # Bot skill hidden: the row must not give the seat away
            if r < len(self.s.styles) and r >= self.seats_used():
                shown = "empty seat"
            out.append(shown, style=f"bold {th.ACCENT}" if cur else th.TEXT)
            if len(opts) > 1:
                out.append(" ›" if cur else "", style=th.DIM)
            out.append("\n")
        out.append("\n" + ROW_HELP.get(self.rows[self.cursor][0].split(" ")[0] if self.cursor < len(self.s.styles) else self.rows[self.cursor][0], "") + "\n\n", style=th.DIM)
        out.append_text(keys_line(("↑↓", "move"), ("←→", "change"), ("enter", "save"), ("esc", "cancel")))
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
        new = replace(self.s, styles=styles, solver=solver, speed=self.value(n + 1),
                      four_color=self.value(n + 2) == "4-colour", perf=self.value(n + 3),
                      theme=self.value(n + 4), table_size=int(self.value(n + 5)), skill=self.value(n + 6),
                      training=self.value(n + 7) == "on")
        self.dismiss(table_apply(new, [self.value(self.table_start + i) for i in range(8)]))
