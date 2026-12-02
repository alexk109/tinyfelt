"""Textual widgets: SeatPanel, BoardView, ActionBar, LogPanel."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from rich.style import Style
from rich.text import Text
from rich.segment import Segment
from textual.strip import Strip
from textual.widget import Widget
from textual.widgets import RichLog, Static

from . import theme as th
from .table_layout import FONT35, Canvas, _mix, render_scene
from .render import TableState, amt, pixel_lines, unit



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
            out.append(self.message, style=th.DIM)
            return out
        t = th.TOKENS
        kind = th.LOOK.buttons
        for i, (k, label) in enumerate(self.row1):
            if kind == "plain":              # minimal: a ❯ and the accent mark the choice, nothing else
                sel = i == self.sel1 and self.row == 0
                out.append("❯ " if sel else "  ", style=th.ACCENT)
                out.append(label, style=f"bold {th.ACCENT}" if sel else (th.TEXT if i == self.sel1 else th.DIM))
                out.append("     ")
                continue
            sel = i == self.sel1 and self.row == 0
            chosen = i == self.sel1
            colour = t["btn_fold"] if k == "fold" else (t["btn_raise"] if k == "raise" else t["btn_call"])
            word = f" {label.upper() if th.LOOK.upper else label.lower()} "
            if chosen:                       # the highlighted action is a solid block in every style
                out.append(("▶" if sel else " ") if kind == "pill" else " ", style=colour if kind == "pill" else "")
                out.append(word, style=Style(color=t["btn_ink"], bgcolor=colour, bold=True))
            elif kind == "pill":             # arcade: coloured words, each action its own colour
                out.append(" ")
                out.append(word, style=Style(color=colour, bold=True))
            elif kind == "seal":             # ukiyo: quiet underlined words
                out.append(" ")
                out.append(word, style=Style(color=t["text"], underline=True))
            else:                            # ledger: plain words
                out.append(" ")
                out.append(word, style=Style(color=t["text"]))
            out.append("    ")
        out.append("\n\n")
        if self.raise_selected:
            out.append("  ")
            for i, p in enumerate(self.presets):
                sel = self.row == 1 and i == self.sel2
                out.append(f"{p.key} ", style=th.DIM)
                out.append(p.text, style=f"bold {th.ACCENT} underline" if sel else th.TEXT)
                out.append("   ")
            sel = self.row == 1 and self.sel2 >= len(self.presets)
            out.append("custom", style=f"bold {th.ACCENT} underline" if sel else th.TEXT)
        return out


class LogPanel(RichLog):
    def __init__(self, **kw: Any) -> None:
        super().__init__(wrap=True, markup=False, highlight=False, **kw)

    def line(self, t: Text | str, gap: bool = False) -> None:
        if gap:
            self.write(Text(""))
        self.write(t if isinstance(t, Text) else Text(t))


class TableView(Widget):
    """The whole felt as one custom-rendered widget: oval rim, seats on an ellipse (hero bottom centre,
    clockwise), board + pot in the middle, bets between seat and centre. Layout in ``table_layout``."""

    DEFAULT_CSS = "TableView { height: 1fr; width: 1fr; }"

    def __init__(self, **kw: Any) -> None:
        super().__init__(**kw)
        self.state: TableState | None = None
        self.message = ""
        self.thinking: int | None = None
        self.acting: int | None = None
        self.hud: dict[int, str] = {}
        self.frame = 0
        self._cache: tuple[Any, ...] | None = None
        self._canvas: Canvas | None = None

    def on_mount(self) -> None:
        self.set_interval(0.12, self._tick)

    def _tick(self) -> None:
        if self.thinking is not None:
            self.frame += 1
            self.refresh()

    def show(self, st: TableState | None, message: str = "", thinking: int | None = None,
             acting: int | None = None, hud: dict[int, str] | None = None, ledger: Any = None) -> None:
        self.state, self.message, self.thinking, self.acting = st, message, thinking, acting
        self.ledger = ledger
        if hud is not None:
            self.hud = hud
        self.refresh()

    def _scene(self) -> Canvas:
        w, h = self.size.width, self.size.height
        return render_scene(self.state, w, h, self.message, self.thinking, self.acting, self.frame, self.hud,
                            getattr(self, "ledger", None))

    def render_lines(self, crop: Any) -> Any:
        self._canvas = self._scene()
        return super().render_lines(crop)

    def render_line(self, y: int) -> Strip:
        cv = self._canvas if self._canvas is not None else self._scene()
        if y >= cv.h:
            return Strip([])
        segs: list[Segment] = []
        run, style = "", None
        for ch, st in cv.rows[y]:
            if st is style:
                run += ch
            else:
                if run:
                    segs.append(Segment(run, style))
                run, style = ch, st
        if run:
            segs.append(Segment(run, style))
        return Strip(segs, cv.w)


class WinBanner(Static):
    """Big-win moment: "+122" in pixel digits counts up (ease-out), nudges 1px as it lands, holds, then
    fades into the table. A drop shadow keeps it readable on any felt. Colours/number format follow the style."""

    DEFAULT_CSS = """
    WinBanner { layer: overlay; width: 100%; height: 6; margin-top: 10; display: none;
                content-align: center middle; text-align: center; background: transparent; }
    """
    FPS = 30
    COUNT = 18                       # frames of count-up

    def flash(self, chips: int, bb: int = 100, hold: float = 0.7, fade: float = 0.3) -> None:
        if getattr(self, "_timer", None) is not None:
            self._timer.stop()
        self.chips, self.bb = chips, bb
        self.n_hold = max(1, round(hold * self.FPS))
        self.n_fade = max(1, round(fade * self.FPS))
        self.frame = 0
        self.display = True
        self._draw()
        self._timer = self.set_interval(1 / self.FPS, self._tick)

    def _tick(self) -> None:
        self.frame += 1
        if self.frame >= self.COUNT + self.n_hold + self.n_fade:
            self._timer.stop()
            self._timer = None
            self._hide()
            return
        self._draw()

    def _draw(self) -> None:
        self.update(Text("\n").join(win_frame(self.chips, self.bb, self.frame, self.COUNT, self.n_hold, self.n_fade)))

    def _hide(self) -> None:
        self.display = False


def win_frame(chips: int, bb: int, f: int, count: int, hold: int, fade: int) -> list[Text]:
    """One frame of the win count-up (pure, for tests and previews)."""
    t = min(1.0, f / count)
    val = round(chips * (1 - (1 - t) ** 3))                    # ease-out cubic
    short = lambda v: (amt(v, bb, signed=True) or "+0").removesuffix(".0")  # noqa: E731  "+122", not "+122.0"
    final = short(chips)
    text = short(val) if val else "+0"
    k = 0.0 if f < count + hold else min(1.0, (f - count - hold + 1) / fade)
    col = _mix(th.WIN, th.BG, k)
    shadow = _mix(th.TOKENS["rim_outer"] if th.LOOK.rim else th.TOKENS["panel"], th.BG, k)
    lift = 1 if count <= f < count + 3 else 0                  # the 1px pop when it lands
    chars = [c for c in text if c in FONT35]
    cols: list[str] = []
    for i, ch in enumerate(chars):
        if i:
            cols.append("00000")
        g = FONT35[ch]
        cols += ["".join(r[x] for r in g) for x in range(len(g[0]))]
    sx = 2
    w_final = (sum(len(FONT35[c][0]) + 1 for c in final if c in FONT35) - 1) * sx + sx
    on = lambda x, y: 0 <= x // sx < len(cols) and 0 <= y < 5 and cols[x // sx][y] == "1"  # noqa: E731

    def px(x: int, y: int) -> str | None:
        y0 = y - 2 + lift                                      # 2px headroom for the pop
        if on(x, y0):
            return col
        if on(x - sx, y0 - 1):
            return shadow
        return None
    rows = pixel_lines(len(cols) * sx + sx, 5, px)
    pad = max(0, (w_final - rows[0].cell_len) // 2)
    u = unit().strip()
    unit_line = Text(" " * max(0, (w_final - len(u)) // 2) + u, style=Style(color=_mix(th.DIM, th.BG, k)))
    return [Text(" " * pad) + r for r in rows] + [unit_line]
