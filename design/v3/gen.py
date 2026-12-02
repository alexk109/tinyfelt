"""v3 style exploration: the same table scene painted in several art-historical / game-inspired styles.

Everything is drawn on a terminal cell grid (120x36) using only what a truecolor terminal can do:
per-cell fg/bg, half-block "pixels" (2 per cell vertically), box drawing, a few safe symbols.
Outputs, per style: <name>.ans (cat it in your terminal = the honest preview), and one index.html.

    uv run python design/v3/gen.py
"""
from __future__ import annotations

import html
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1] / "src"))
from tinyfelt.tui.table_layout import seat_centres  # noqa: E402  (pure geometry, reused as-is)

W, H = 120, 36
Color = str


# ------------------------------------------------------------------ colour + dither
def rgb(h: Color) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def hexc(c: tuple[float, ...]) -> Color:
    return "#%02x%02x%02x" % tuple(int(max(0, min(255, round(v)))) for v in c)


def mix(a: Color, b: Color, t: float) -> Color:
    A, B = rgb(a), rgb(b)
    return hexc(tuple(A[i] + (B[i] - A[i]) * t for i in range(3)))


_B4 = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]


def dither(a: Color, b: Color, t: float, x: int, y: int) -> Color:
    """Ordered (Bayer 4x4) dither between two flat colours: the terminal-native gradient."""
    return b if t > (_B4[y % 4][x % 4] + 0.5) / 16 else a


def ramp(cols: list[Color], t: float, x: int, y: int) -> Color:
    t = max(0.0, min(0.999, t)) * (len(cols) - 1)
    i = int(t)
    return dither(cols[i], cols[i + 1], t - i, x, y)


def noise(x: int, y: int, seed: int = 0) -> float:
    n = (x * 374761393 + y * 668265263 + seed * 982451653) & 0xFFFFFFFF
    n = (n ^ (n >> 13)) * 1274126177 & 0xFFFFFFFF
    return (n & 0xFFFF) / 0xFFFF


# ------------------------------------------------------------------ the grid
@dataclass
class Cell:
    ch: str
    fg: Color | None
    bg: Color | None   # None = use the pixel layer underneath
    bold: bool = False
    italic: bool = False


class Grid:
    """Two layers: a pixel layer (w x 2h, rendered with half blocks) and a text overlay."""

    def __init__(self, w: int, h: int, bg: Color) -> None:
        self.w, self.h = w, h
        self.px = [[bg] * w for _ in range(2 * h)]
        self.cells: dict[tuple[int, int], Cell] = {}

    # pixels
    def pset(self, x: int, py: int, c: Color | None) -> None:
        if c and 0 <= x < self.w and 0 <= py < 2 * self.h:
            self.px[py][x] = c

    def pget(self, x: int, py: int) -> Color:
        return self.px[max(0, min(2 * self.h - 1, py))][max(0, min(self.w - 1, x))]

    def pfunc(self, x0: int, py0: int, w: int, h: int, f: Callable[[int, int], Color | None]) -> None:
        for py in range(py0, py0 + h):
            for x in range(x0, x0 + w):
                self.pset(x, py, f(x, py))

    def cfill(self, x0: int, y0: int, w: int, h: int, c: Color) -> None:
        """Fill whole cells (both pixels) and drop any text there."""
        for y in range(y0, y0 + h):
            for x in range(x0, x0 + w):
                self.pset(x, 2 * y, c)
                self.pset(x, 2 * y + 1, c)
                self.cells.pop((x, y), None)

    # text
    def ch(self, x: int, y: int, ch: str, fg: Color | None, bg: Color | None = None, bold: bool = False,
           italic: bool = False) -> None:
        if 0 <= x < self.w and 0 <= y < self.h:
            self.cells[(x, y)] = Cell(ch, fg, bg, bold, italic)

    def text(self, x: int, y: int, s: str, fg: Color | None, bg: Color | None = None, bold: bool = False,
             italic: bool = False) -> int:
        for i, c in enumerate(s):
            self.ch(x + i, y, c, fg, bg, bold, italic)
        return x + len(s)

    def ctext(self, cx: int, y: int, s: str, fg: Color, bg: Color | None = None, bold: bool = False) -> None:
        self.text(cx - len(s) // 2, y, s, fg, bg, bold)

    # resolve
    def resolve(self, x: int, y: int) -> tuple[str, Color | None, Color, bool, bool]:
        top, bot = self.px[2 * y][x], self.px[2 * y + 1][x]
        c = self.cells.get((x, y))
        if c is not None:
            return c.ch, c.fg, c.bg or (top if top == bot else bot), c.bold, c.italic
        if top == bot:
            return " ", None, top, False, False
        return "▀", top, bot, False, False

    def to_ans(self) -> str:
        out = []
        for y in range(self.h):
            row = []
            for x in range(self.w):
                ch, fg, bg, b, i = self.resolve(x, y)
                codes = ["0"]
                if b:
                    codes.append("1")
                if i:
                    codes.append("3")
                if fg:
                    codes.append("38;2;%d;%d;%d" % rgb(fg))
                codes.append("48;2;%d;%d;%d" % rgb(bg))
                row.append(f"\x1b[{';'.join(codes)}m{ch}")
            out.append("".join(row) + "\x1b[0m")
        return "\n".join(out) + "\n"

    def to_html(self) -> str:
        """Half-block pixels become CSS gradients so the browser preview has no font gaps."""
        lines = []
        for y in range(self.h):
            spans: list[tuple[str, str]] = []
            for x in range(self.w):
                ch, fg, bg, b, i = self.resolve(x, y)
                if ch == "▀":
                    css, ch = f"background:linear-gradient({fg} 50%,{bg} 50%)", " "
                elif ch == "▄":
                    css, ch = f"background:linear-gradient({bg} 50%,{fg} 50%)", " "
                elif ch == "█":
                    css, ch = f"background:{fg}", " "
                else:
                    css = f"background:{bg}" + (f";color:{fg}" if fg and ch != " " else "")
                    if b:
                        css += ";font-weight:700"
                    if i:
                        css += ";font-style:italic"
                e = html.escape(ch)
                if spans and spans[-1][0] == css:
                    spans[-1] = (css, spans[-1][1] + e)
                else:
                    spans.append((css, e))
            # inline-block + fixed height: the background fills the whole 16px row like a terminal cell does
            # (plain inline spans only paint the glyph's height, leaving 1-2px stripes between rows)
            lines.append("".join(f'<span style="display:inline-block;height:16px;vertical-align:top;{c}">{t}</span>'
                                 for c, t in spans))
        return "\n".join(lines)


# ------------------------------------------------------------------ scene data (one fixed spot)
@dataclass
class Seat:
    name: str
    pos: str
    stack: str
    cards: list[str] | None = None   # None = backs
    folded: bool = False
    bet: str = ""
    status: str = ""
    hero: bool = False
    button: bool = False


SEATS = [
    Seat("You", "BTN", "96.5", ["As", "Kh"], hero=True, button=True, status="your turn"),
    Seat("Mira", "SB", "99.5", folded=True),
    Seat("Otto", "BB", "88.0", bet="4.0", status="bets"),
    Seat("Lune", "UTG", "100", folded=True),
    Seat("Pike", "HJ", "100", folded=True),
    Seat("Rook", "CO", "84.5", bet="4.0", status="calls"),
]
BOARD = ["Qd", "Jc", "4s", "9h"]
POT = "11.5"
STREET = "turn"
LOG = [
    ("h", "Hand 42"), ("", "You hold A♠ K♥  BTN"), ("", ""),
    ("a", "Lune   folds"), ("a", "Pike   folds"), ("a", "Rook   raises to 2.5"), ("y", "You    calls 2.5"),
    ("a", "Mira   folds"), ("a", "Otto   calls 1.5"), ("", ""),
    ("s", "Flop   Q♦ J♣ 4♠"), ("a", "Otto   checks"), ("a", "Rook   checks"), ("y", "You    checks"), ("", ""),
    ("s", "Turn   9♥"), ("a", "Otto   bets 4.0"), ("a", "Rook   calls 4.0"),
]
SUIT = {"s": "♠", "h": "♥", "d": "♦", "c": "♣"}

# 3x5 pixel font for the big pot number
FONT = {
    "0": ["111", "101", "101", "101", "111"], "1": ["010", "110", "010", "010", "111"],
    "2": ["111", "001", "111", "100", "111"], "3": ["111", "001", "011", "001", "111"],
    "4": ["101", "101", "111", "001", "001"], "5": ["111", "100", "111", "001", "111"],
    "6": ["111", "100", "111", "101", "111"], "7": ["111", "001", "010", "010", "010"],
    "8": ["111", "101", "111", "101", "111"], "9": ["111", "101", "111", "001", "111"],
    ".": ["0", "0", "0", "0", "1"],
}


def big_number(g: Grid, cx: int, y: int, s: str, c: Color) -> None:
    width = sum(len(FONT[ch][0]) + 1 for ch in s) - 1
    x = cx - width // 2
    for ch in s:
        rows = FONT[ch]
        for j, r in enumerate(rows):
            for i, v in enumerate(r):
                if v == "1":
                    g.pset(x + i, 2 * y + j, c)
        x += len(rows[0]) + 1


# ------------------------------------------------------------------ style spec
@dataclass
class Style:
    key: str
    name: str
    lineage: str                     # where it comes from
    why: str                         # what translates well to a terminal
    bg: Callable[[int, int], Color]                # screen background pixel
    table: Callable[[Grid, float, float, float, float], None]
    paper: Color
    ink: dict[str, Color]            # suit -> colour (4-colour deck)
    back: Callable[[int, int, int, int], Color]   # (x, y, w, h) within card -> colour
    text: Color
    dim: Color
    faint: Color
    accent: Color
    plate: Color | None              # seat plate fill (None = text straight on table)
    plate_text: Color
    sidebar: Color | None
    rule: Color
    card_mode: str = "pixel"         # pixel (half-block inset, rounded) | box (woodcut outline)
    card_edge: Color = "#000000"
    slot: Color | None = None        # empty board slot
    buttons: Callable[[Grid, int, int, "Style"], None] | None = None
    chrome: Callable[[Grid, "Style"], None] | None = None
    chip: str = "●"
    chip_color: Color | None = None
    pot_label: str = "POT"
    upper: bool = False              # uppercase labels
    on_accent: Color = "#000000"     # text on an accent fill
    plate_folded: Color | None = None
    plate_dim: Color | None = None   # secondary text on a live plate (defaults to dim)
    big_pot: bool = True             # pixel numerals for the pot (else one bold text line)
    pot_color: Color | None = None   # defaults to accent
    log_ink: dict[str, Color] = field(default_factory=dict)  # suit colours on the dark page
    swatches: list[Color] = field(default_factory=list)


# ------------------------------------------------------------------ painters
def card(g: Grid, x: int, y: int, w: int, h: int, c: str | None, st: Style, back: bool = False,
         slot: bool = False) -> None:
    if slot:
        col = st.slot or mix(g.pget(x + w // 2, 2 * y + h), st.text, 0.08)
        for py in range(2 * y + 1, 2 * (y + h) - 1):
            for xx in range(x, x + w):
                g.pset(xx, py, col)
        return
    if st.card_mode == "box":
        e = st.card_edge
        fill = st.paper
        for j in range(h):
            for i in range(w):
                bgc = st.back(i, j, w, h) if back and 0 < i < w - 1 and 0 < j < h - 1 else fill
                g.cfill(x + i, y + j, 1, 1, bgc)
        g.text(x, y, "┌" + "─" * (w - 2) + "┐", e, fill)
        g.text(x, y + h - 1, "└" + "─" * (w - 2) + "┘", e, fill)
        for j in range(1, h - 1):
            g.ch(x, y + j, "│", e, fill)
            g.ch(x + w - 1, y + j, "│", e, fill)
        if back:
            return
        r, s = ("10" if c[0] == "T" else c[0]), c[1]
        ink = st.ink[s]
        g.text(x + 1, y + 1, r, ink, fill, bold=True)
        g.ch(x + w // 2, y + h // 2, SUIT[s], ink, fill, bold=True)
        if h >= 5:
            g.text(x + w - 1 - len(r), y + h - 2, r, ink, fill, bold=True)
        return
    # pixel mode: inset by half a cell top and bottom; square corners
    p0, p1 = 2 * y + 1, 2 * (y + h) - 1
    for py in range(p0, p1):
        for xx in range(x, x + w):
            col = st.back(xx - x, py - p0, w, p1 - p0) if back else st.paper
            g.pset(xx, py, col)
    if back:
        return
    r, s = ("10" if c[0] == "T" else c[0]), c[1]
    ink = st.ink[s]
    if h >= 5:
        g.text(x + 1, y + 1, r, ink, st.paper, bold=True)
        g.ch(x + w // 2, y + 2, SUIT[s], ink, st.paper, bold=True)
        g.text(x + w - 1 - len(r), y + 3, r, ink, st.paper, bold=True)
    else:
        g.text(x + 1, y + 1, r + SUIT[s], ink, st.paper, bold=True)
        g.ch(x + w - 2, y + 2, SUIT[s], ink, st.paper, bold=True)


def pill(g: Grid, x: int, y: int, w: int, h: int, col: Color) -> None:
    """Filled label with half-block end caps: a 'button' that isn't a box."""
    g.cfill(x + 1, y, w - 2, h, col)
    for j in range(h):
        g.ch(x, y + j, "▐", col)
        g.ch(x + w - 1, y + j, "▌", col)


def lab(st: Style, s: str) -> str:
    return s.upper() if st.upper else s


def lum(c: Color) -> float:
    r, g_, b = rgb(c)
    return 0.2126 * r + 0.7152 * g_ + 0.0722 * b


def legible(c: Color, st: Style) -> Color:
    """Suit ink on the page background: fall back to text colour when contrast is too low."""
    return c if abs(lum(c) - lum(st.sidebar or st.bg(0, 40))) > 60 else st.text


def seat_plate(g: Grid, x: int, y: int, w: int, s: Seat, st: Style) -> None:
    """Always a solid plate: text never sits on rim or texture."""
    if s.folded:
        col, fg, sub = st.plate_folded or st.plate, st.dim, st.dim
    elif s.hero:
        col, fg, sub = st.accent, st.on_accent, st.on_accent
    else:
        col, fg, sub = st.plate, st.plate_text, st.plate_dim or st.dim
    pill(g, x, y, w, 2, col)
    name = lab(st, s.name)
    g.text(x + 2, y, name, fg, col, bold=not s.folded)
    g.text(x + 3 + len(name), y, s.pos, sub, col)
    if s.button:
        g.ch(x + w - 3, y, "◉", fg, col)
    stat = "folded" if s.folded else s.status
    g.text(x + 2, y + 1, s.stack, fg, col, bold=not s.folded)
    g.text(x + 2 + len(s.stack), y + 1, " bb", sub, col)
    if stat:
        g.text(x + w - 2 - len(stat), y + 1, lab(st, stat), sub, col, italic=not s.hero)


def default_buttons(g: Grid, x: int, y: int, st: Style) -> None:
    items = [("f", "Fold"), ("c", "Call 4.0"), ("r", "Raise")]
    xx = x
    for i, (k, t) in enumerate(items):
        t = lab(st, t)
        w = len(t) + 6
        sel = i == 1
        col = st.accent if sel else (st.plate or st.rule)
        pill(g, xx, y, w, 1, col)
        g.text(xx + 2, y, k, st.paper if sel else st.dim, col)
        g.text(xx + 4, y, t, st.paper if sel else st.text, col, bold=sel)
        xx += w + 2
    sizes = "1 ⅓ 5.1   2 ½ 7.8   3 ¾ 10.6   4 pot 19.5   5 all-in 96.5"
    g.text(x + 2, y + 2, sizes, st.dim)


def scene(st: Style) -> Grid:
    g = Grid(W, H, st.bg(0, 0))
    for py in range(2 * H):
        for x in range(W):
            g.px[py][x] = st.bg(x, py)
    # regions
    TX, TY, TW, TH = 2, 3, 82, 26
    if st.sidebar:
        g.cfill(87, 2, 33, 33, st.sidebar)
    # seats on the shared ellipse geometry
    sizes = [(21, 7) if s.hero else (19, 6) for s in SEATS]
    centres, (cx, cy, rx, ry) = seat_centres(TW, TH, sizes)
    st.table(g, TX + cx, TY + cy, rx * 0.95, ry - 0.9)
    # board + pot
    bx = int(TX + cx - 39 / 2 + 0.5)
    by = int(TY + cy - 4)
    for i in range(5):
        if i < len(BOARD):
            card(g, bx + i * 8, by, 7, 5, BOARD[i], st)
        else:
            card(g, bx + i * 8, by, 7, 5, None, st, slot=True)
    if st.big_pot:
        big_number(g, int(TX + cx) + 1, by + 5, POT, st.accent)
    else:
        g.ctext(int(TX + cx), by + 6, f"{POT} bb", st.pot_color or st.accent, bold=True)
    g.ctext(int(TX + cx), by + (9 if st.big_pot else 7), lab(st, f"{st.pot_label} · {STREET}"), st.dim)
    # seats
    for i, s in enumerate(SEATS):
        sw, sh = sizes[i]
        x0, y0 = TX + centres[i][0] - sw // 2, TY + centres[i][1] - sh // 2
        if s.hero:
            card(g, x0 + 3, y0, 7, 5, s.cards[0], st)
            card(g, x0 + 11, y0, 7, 5, s.cards[1], st)
            seat_plate(g, x0, y0 + 5, sw, s, st)
        else:
            if not s.folded:
                card(g, x0 + 4, y0, 5, 4, None, st, back=True)
                card(g, x0 + 10, y0, 5, 4, None, st, back=True)
            seat_plate(g, x0, y0 + 4, sw, s, st)
        if s.bet:
            dx = cx - centres[i][0]
            t = f"{st.chip} {s.bet}"
            bxx = TX + centres[i][0] + int(math.copysign(sw / 2 + 2, dx)) - (0 if dx > 0 else len(t))
            byy = TY + centres[i][1]
            pill(g, bxx - 1, byy, len(t) + 2, 1, st.plate)
            g.ch(bxx, byy, st.chip, st.chip_color or st.accent, st.plate)
            g.text(bxx + 2, byy, s.bet, st.plate_text, st.plate, bold=True)
    # action bar
    (st.buttons or default_buttons)(g, 4, 31, st)
    # sidebar log
    lx, ly = 89, 3
    for kind, t in LOG:
        if kind == "h":
            g.text(lx, ly, lab(st, t), st.accent, bold=True)
        elif kind == "s":
            g.text(lx, ly, t[:7], st.dim, bold=True)
            x = lx + 7
            for part in t[7:].split(" "):
                if len(part) == 2 and part[1] in "♠♥♦♣":
                    sk = {"♠": "s", "♥": "h", "♦": "d", "♣": "c"}[part[1]]
                    g.text(x, ly, part, (st.log_ink or st.ink)[sk], bold=True)
                    x += 3
        elif kind == "y":
            g.text(lx, ly, t[:7], st.accent, bold=True)
            g.text(lx + 7, ly, t[7:], st.text)
        elif t:
            g.text(lx, ly, t[:7], st.text, bold=True)
            g.text(lx + 7, ly, t[7:], st.dim)
        ly += 1
    # stats strip
    g.text(lx, 28, lab(st, "        vpip pfr  af  bb/100"), st.dim)
    for j, (n, v) in enumerate([("Otto", "  31   12  1.8   -14"), ("Rook", "  22   18  2.6   +31")]):
        g.text(lx, 29 + j, n, st.text, bold=True)
        g.text(lx + 6, 29 + j, v, st.dim)
    # footer + header (style chrome may overwrite)
    g.text(2, 35, "f fold  c call  r raise  h history  v review  s settings  ? help", st.dim)
    g.text(3, 1, "tinyfelt", st.text, bold=True)
    g.text(14, 1, "hand 42  ·  you +12.5 bb", st.dim)
    if st.chrome:
        st.chrome(g, st)
    return g


def ellipse_layers(g: Grid, cx: float, cy: float, rx: float, ry: float,
                   layers: list[tuple[float, Callable[[int, int, float], Color | None]]]) -> None:
    """Paint concentric ellipses outermost first. Each layer: (inset in px, fn(x, py, d)) with d in 0..1
    the normalised radius inside that layer."""
    pcx, pcy, prx, pry = cx + 0.5, (cy + 0.5) * 2, rx, ry * 2
    for py in range(2 * H):
        for x in range(W):
            for inset, fn in reversed(layers):
                ax, ay = prx - inset, pry - inset
                if ax <= 0 or ay <= 0:
                    continue
                d = math.hypot((x + 0.5 - pcx) / ax, (py + 0.5 - pcy) / ay)
                if d <= 1:
                    col = fn(x, py, d)
                    if col:
                        g.pset(x, py, col)
                    break


# ================================================================== the styles
# Value ladder for every style (dark only): page darkest -> felt dark -> plates -> cards/text brightest.
# Text tiers: text >= 7:1, dim >= 4.5:1 on every surface it touches; faint is decoration only.

# ---------- A. Arcade felt (Balatro-ish juice: CRT-dark, saturated chips, chunky pixels)
def a_bg(x: int, py: int) -> Color:
    t = 0.5 + 0.5 * math.sin(0.07 * x + 0.11 * py + 2.2 * math.sin(0.045 * py - 0.03 * x))
    return dither("#0a0f12", "#0f191e", t * 0.55, x, py)


def a_table(g: Grid, cx: float, cy: float, rx: float, ry: float) -> None:
    ellipse_layers(g, cx, cy + 0.6, rx, ry, [(0, lambda x, y, d: "#050809")])  # drop shadow
    ellipse_layers(g, cx, cy, rx, ry, [
        (0, lambda x, y, d: "#3a271e" if y % 2 else "#2f1f18"),
        (2, lambda x, y, d: "#0b2a21"),
        (3, lambda x, y, d: ramp(["#174d3c", "#144434", "#103a2c"], d, x, y)),
    ])


def a_back(x: int, y: int, w: int, h: int) -> Color:
    if x in (0, w - 1) or y in (0, h - 1):
        return "#f3ecdc"
    return "#e2675a" if (x + y) % 3 == 0 or (x - y) % 3 == 0 else "#b8352a"


def a_buttons(g: Grid, x: int, y: int, st: Style) -> None:
    items = [("FOLD", "#b8352a", "#fff6e6", False), ("CALL 4.0", "#1c64b0", "#ffffff", True),
             ("RAISE", "#f2b23e", "#1a1208", False)]
    xx = x
    for t, col, fg, sel in items:
        w = len(t) + 6
        if sel:   # selected button 'pops': lifted one row, with a shadow under it
            g.cfill(xx + 1, y + 1, w - 2, 1, "#050809")
            pill(g, xx, y - 1, w, 2, col)
            g.text(xx + 3, y - 1, "▲", fg, col)
            g.text(xx + 3, y, t, fg, col, bold=True)
        else:
            pill(g, xx, y, w, 1, col)
            g.text(xx + 3, y, t, fg, col, bold=True)
        xx += w + 2
    g.text(x + 1, y + 2, "1 ⅓ 5.1   2 ½ 7.8   3 ¾ 10.6   4 POT 19.5   5 ALL-IN", st.dim)


def a_chrome(g: Grid, st: Style) -> None:
    g.cfill(0, 0, W, 2, "#070b0d")
    pill(g, 2, 0, 12, 2, "#b8352a")
    g.text(4, 0, "TINY", "#fff6e6", "#b8352a", bold=True)
    g.text(4, 1, "FELT", "#fff6e6", "#b8352a", bold=True)
    pill(g, 16, 0, 12, 2, "#1c64b0")
    g.text(18, 0, "HAND", "#ffffff", "#1c64b0")
    g.text(18, 1, "42", "#ffffff", "#1c64b0", bold=True)
    pill(g, 30, 0, 14, 2, "#15232a")
    g.text(32, 0, "SESSION", st.dim, "#15232a")
    g.text(32, 1, "+12.5 bb", "#f2b23e", "#15232a", bold=True)


ARCADE = Style(
    "arcade", "Arcade felt", "Balatro, pinball back-glass, CRT arcade cabinets",
    "Flat saturated fills + chunky half-block pixels + one dithered texture. Colour-coded actions "
    "(red fold, blue call, gold raise) carry meaning; 'juice' comes later from motion: counting "
    "numbers, a 1-cell button pop, card slide-ins.",
    a_bg, a_table, "#f3ecdc",
    {"s": "#1d242c", "h": "#b8352a", "d": "#1c5fae", "c": "#1f6e44"},
    a_back, "#f6efe0", "#a9bdb7", "#3c4a48", "#f2b23e",
    plate="#0c1518", plate_text="#f6efe0", sidebar="#070b0d", rule="#22343a",
    buttons=a_buttons, chrome=a_chrome, chip="◉", chip_color="#5aa9ff", upper=True,
    slot="#1a5644", on_accent="#1a1208", plate_folded="#0a1013",
    log_ink={"s": "#f6efe0", "h": "#ff6b5e", "d": "#5aa9ff", "c": "#5fcf8a"},
    swatches=["#0a0f12", "#103a2c", "#174d3c", "#3a271e", "#f3ecdc", "#b8352a", "#1c64b0", "#f2b23e"],
)


# ---------- B. Marseille, by candlelight (woodcut tarot / playing cards on a dark oak table)
def b_bg(x: int, py: int) -> Color:
    grain = 0.5 + 0.5 * math.sin(py * 0.9 + math.sin(x * 0.05) * 3)   # wood grain, horizontal
    return dither("#120e0b", "#18130f", grain * 0.5, x, py)


def b_table(g: Grid, cx: float, cy: float, rx: float, ry: float) -> None:
    def felt(x: int, y: int, d: float) -> Color:
        hatch = (x + y) % 5 == 0 and d > 0.6   # woodcut hatching toward the rim
        return "#12274a" if hatch else ramp(["#1d3a68", "#19335c", "#152c50"], d, x, y)
    ellipse_layers(g, cx, cy, rx, ry, [
        (0, lambda x, y, d: "#060504"),
        (1, lambda x, y, d: "#d9a03a" if (x // 2 + y // 2) % 2 else "#b8822a"),
        (3, lambda x, y, d: "#060504"),
        (4, felt),
    ])


def b_back(x: int, y: int, w: int, h: int) -> Color:
    return "#b8301c" if (x + y // 2) % 2 else "#d9a03a"


def b_buttons(g: Grid, x: int, y: int, st: Style) -> None:
    xx = x
    for i, t in enumerate(["Fold", "Call 4.0", "Raise"]):
        sel = i == 1
        s = f"[ {t} ]"
        if sel:
            g.text(xx, y, "☞", st.accent, bold=True)
            g.text(xx + 2, y, s, "#fbf3df", "#a52a17", bold=True)
        else:
            g.text(xx + 2, y, s, st.text)
        xx += len(s) + 6
    g.text(x + 2, y + 2, "i ⅓ 5.1 · ii ½ 7.8 · iii ¾ 10.6 · iv pot 19.5 · v all-in", st.dim, italic=True)


def b_chrome(g: Grid, st: Style) -> None:
    ink = "#b8822a"
    for x in range(1, W - 1):
        g.ch(x, 0, "═", ink)
        g.ch(x, H - 2, "─", "#4a3c2a")
    g.ch(0, 0, "╔", ink)
    g.ch(W - 1, 0, "╗", ink)
    title = "  ✠  T I N Y F E L T  ✠  "
    g.text(W // 2 - len(title) // 2, 0, title, st.accent, bold=True)
    for x in range(3, 45):
        g.cells.pop((x, 1), None)
    g.text(3, 1, "Hand XLII", st.dim, italic=True)
    g.text(14, 1, "·  up 12½ bb", st.dim, italic=True)
    for y in range(2, 34):
        g.ch(86, y, "┆", "#4a3c2a")


MARSEILLE = Style(
    "marseille", "Marseille by candlelight", "Tarot de Marseille (Conver 1760), French woodcut playing cards",
    "Woodcut = black outline + flat stencil colour, which is literally what box-drawing on a filled cell "
    "is. Here the parchment lives only on the cards and plates; the page is dark oak, the cloth is "
    "Marseille blue with hatching, the rim is the ochre stencil. Ornaments (✠ ☞) and roman numerals "
    "give the period voice.",
    b_bg, b_table, "#f4e9cf",
    {"s": "#1d1915", "h": "#a52a17", "d": "#1f4f8f", "c": "#2f6a2a"},
    b_back, "#f4e9cf", "#bfae8e", "#4a3c2a", "#e8a53c",
    plate="#f4e9cf", plate_text="#1d1915", sidebar=None, rule="#4a3c2a",
    card_mode="box", card_edge="#1d1915", slot="#203f70",
    buttons=b_buttons, chrome=b_chrome, chip="⊙", chip_color="#b8301c",
    on_accent="#1d1915", plate_folded="#221b15", plate_dim="#5e4f3a",
    log_ink={"s": "#f4e9cf", "h": "#f0664a", "d": "#7fa8e8", "c": "#8cc276"},
    swatches=["#120e0b", "#152c50", "#1d3a68", "#d9a03a", "#f4e9cf", "#1d1915", "#a52a17", "#e8a53c"],
)


# ---------- C. Ukiyo-e nocturne (Hiroshige night scenes: Prussian-blue dark, bokashi sky, vermilion seal)
def c_bg(x: int, py: int) -> Color:
    t = py / (2 * H)
    sky = ramp(["#1b2a45", "#121d33", "#0c1424"], min(1.0, t * 3.0), x, py)  # bokashi: night band at top
    star = noise(x, py, 9) < 0.006 and t < 0.25 and 4 < py and 30 < x < 84  # never behind text
    return "#c9d2e0" if star else sky


def c_table(g: Grid, cx: float, cy: float, rx: float, ry: float) -> None:
    def felt(x: int, y: int, d: float) -> Color:
        base = ramp(["#1d4670", "#183c61", "#133252", "#0f2843"], d, x, y)
        band = abs((y - 2 * cy) / 2 - (x - cx) * 0.08 - 1.5)   # one soft kasumi (mist) band
        return dither(base, "#22507d", max(0.0, 0.9 - band * 0.45), x, y) if band < 2 and d < 0.85 else base
    ellipse_layers(g, cx, cy, rx, ry, [
        (0, lambda x, y, d: "#070c16"),
        (2, felt),
    ])


def c_back(x: int, y: int, w: int, h: int) -> Color:
    """Kanoko (tie-dye dot) pattern on indigo."""
    return "#e9e0c9" if (x % 2 == 1 and y % 4 == 1) or (x % 2 == 0 and y % 4 == 3) else "#1f4670"


def c_buttons(g: Grid, x: int, y: int, st: Style) -> None:
    xx = x
    for i, t in enumerate(["fold", "call 4.0", "raise"]):
        sel = i == 1
        if sel:   # the hanko: a vermilion seal stamp
            g.cfill(xx, y - 1, len(t) + 4, 3, "#b0341f")
            g.text(xx + 2, y, t, "#fbf3e2", "#b0341f", bold=True)
            xx += len(t) + 7
        else:
            g.text(xx, y, t, st.text)
            g.text(xx, y + 1, "‾" * len(t), st.dim)
            xx += len(t) + 5
    g.text(x, y + 3, "⅓ 5.1   ½ 7.8   ¾ 10.6   pot 19.5   all-in", st.dim)


def c_chrome(g: Grid, st: Style) -> None:
    for x in range(3, 50):
        g.cells.pop((x, 1), None)
    g.cfill(3, 1, 4, 2, "#b0341f")
    g.text(4, 1, "ti", "#fbf3e2", "#b0341f", bold=True)
    g.text(4, 2, "fe", "#fbf3e2", "#b0341f", bold=True)
    g.text(9, 1, "tinyfelt", st.text, bold=True)
    g.text(19, 1, "hand 42 · +12.5 bb", st.dim)
    for y in range(3, 34):
        g.ch(86, y, "│", "#26344d")


UKIYOE = Style(
    "ukiyoe", "Ukiyo-e nocturne", "Hiroshige night prints (Saruwaka-machi, Kinryūzan), Prussian blue",
    "Woodblock printing is a flat-colour, few-block medium; gradients (bokashi) were hand-wiped onto the "
    "block — a dither ramp is the exact analogue. Night prints are mostly Prussian blue with washi-white "
    "highlights and one vermilion seal: the 'stamp' marks your decision.",
    c_bg, c_table, "#f4ecda",
    {"s": "#221e1a", "h": "#a8301c", "d": "#1a4170", "c": "#2e5a36"},
    c_back, "#eef0f4", "#a3b0c4", "#33425c", "#f06a4c",
    plate="#f4ecda", plate_text="#221e1a", sidebar=None, rule="#26344d",
    buttons=c_buttons, chrome=c_chrome, chip="◍", chip_color="#b0341f",
    on_accent="#1a0e0a", plate_folded="#141f33", slot="#16395e", plate_dim="#6a5e4e",
    log_ink={"s": "#eef0f4", "h": "#ff7a5c", "d": "#7fb0ec", "c": "#86c494"},
    swatches=["#0c1424", "#1b2a45", "#133252", "#1d4670", "#f4ecda", "#221e1a", "#b0341f", "#e0563c"],
)


# ---------- D. Deco salon (1925 Paris / 1930 Chrysler: black, gold, emerald, sunburst)
_DCX, _DCY = 2 + 41, (3 + 12) * 2


def d_bg(x: int, py: int) -> Color:
    a = math.atan2((py - _DCY) / 2, x - _DCX)
    ray = int((a + math.pi) / (2 * math.pi) * 36) % 2
    r = math.hypot(x - _DCX, (py - _DCY))
    t = min(1.0, r / 70)
    return dither("#0b0a08", "#16130e", (1 - t) * 0.8, x, py) if ray else "#0b0a08"


def d_table(g: Grid, cx: float, cy: float, rx: float, ry: float) -> None:
    ellipse_layers(g, cx, cy, rx, ry, [
        (0, lambda x, y, d: "#d9b45e"),
        (1, lambda x, y, d: "#0b0a08"),
        (2, lambda x, y, d: "#8a6f35"),
        (3, lambda x, y, d: ramp(["#103d33", "#0d342b", "#0a2a23"], d, x, y)),
    ])


def d_back(x: int, y: int, w: int, h: int) -> Color:
    mid = (w - 1) / 2
    return "#c9a24a" if (y + int(abs(x - mid))) % 4 == 0 else "#151310"


def d_buttons(g: Grid, x: int, y: int, st: Style) -> None:
    xx = x
    for i, t in enumerate(["FOLD", "CALL 4.0", "RAISE"]):
        sel = i == 1
        s = " ".join(t) if len(t) < 6 else t
        if sel:
            g.text(xx, y, "◢", st.accent)
            g.text(xx + 1, y, f" {s} ", st.on_accent, st.accent, bold=True)
            g.text(xx + 3 + len(s), y, "◣", st.accent)
        else:
            g.text(xx + 2, y, s, st.text)
        xx += len(s) + 8
    g.text(x + 2, y + 2, "⅓ 5.1   ½ 7.8   ¾ 10.6   POT 19.5   ALL-IN", st.dim)


def d_chrome(g: Grid, st: Style) -> None:
    for x in range(3, 50):
        g.cells.pop((x, 1), None)
    g.text(3, 1, "━━━━━◆ ", st.accent)
    g.text(10, 1, "T I N Y F E L T", st.accent, bold=True)
    g.text(26, 1, " ◆━━━━━", st.accent)
    g.text(36, 1, "HAND 42   +12.5 BB", st.dim)
    g.ch(86, 2, "╥", st.accent)
    for y in range(3, 34):
        g.ch(86, y, "║", "#5a4a26")
    g.ch(86, 34, "╨", st.accent)


DECO = Style(
    "deco", "Deco salon", "Art Deco: Chrysler Building, Cassandre posters, Erté, 1920s casino salons",
    "Deco is geometry + symmetry + metallic line on black: box-drawing double lines, ◢◣ wedges, stepped "
    "chevrons and a dithered sunburst are all native glyph/pixel shapes. Letter-spaced capitals do the "
    "typography that a terminal can't do with fonts.",
    d_bg, d_table, "#f1e9d4",
    {"s": "#141210", "h": "#8e2424", "d": "#244590", "c": "#1a5e43"},
    d_back, "#f2e8cc", "#b9ab88", "#4a4234", "#e0bd66",
    plate="#15130f", plate_text="#f2e8cc", sidebar=None, rule="#3a3222",
    buttons=d_buttons, chrome=d_chrome, chip="◆", chip_color="#e0bd66", upper=True, slot="#12463a",
    on_accent="#14110a", plate_folded="#100e0b",
    log_ink={"s": "#f2e8cc", "h": "#e86a5c", "d": "#7d9de8", "c": "#6cc29a"},
    swatches=["#0b0a08", "#d9b45e", "#8a6f35", "#103d33", "#0a2a23", "#f1e9d4", "#8e2424", "#244590"],
)

STYLES = [ARCADE, MARSEILLE, UKIYOE, DECO]


# ------------------------------------------------------------------ glyph toolkit sheet
def toolkit() -> str:
    rows = [
        ("Half blocks (2 px / cell) — safe everywhere", "▀ ▄ █ ▌ ▐"),
        ("Quadrants (2x2 px) — safe in modern fonts", "▖ ▗ ▘ ▝ ▙ ▛ ▜ ▟ ▚ ▞"),
        ("Sextants (2x3 px) — Unicode 13, patchy", "🬀 🬁 🬂 🬃 🬄 🬅 🬆 🬇 🬈 🬉"),
        ("Braille (2x4 dots, single colour/cell)", "⠁ ⠃ ⠇ ⡇ ⣇ ⣧ ⣷ ⣿ ⢸ ⡸"),
        ("Shades (ANSI-art / BBS)", "░ ▒ ▓ █"),
        ("Box light / heavy / double / round", "┌─┐ ┏━┓ ╔═╗ ╭─╮ ┆ ┊ ╌"),
        ("Wedges & geometry", "◢ ◣ ◤ ◥ ◆ ◇ ● ◉ ◍ ⊙ ▲ ▼"),
        ("Ornaments", "✠ ❦ ❧ ✦ ✧ ☞ ⁂ ※ ⁘"),
        ("Suits", "♠ ♥ ♦ ♣ ♤ ♡ ♢ ♧"),
    ]
    out = ["\x1b[1mGlyph check — anything that shows as ? or a box is unsupported by your font\x1b[0m", ""]
    for label, g in rows:
        out.append(f"  {label:<45} {g}")
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------ page
PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>tinyfelt v3 — style directions</title><style>
:root{{color-scheme:dark}}
body{{margin:0;background:#0b0b0a;color:#d9d3c7;font:15px/1.55 -apple-system,'Segoe UI',Helvetica,Arial,sans-serif}}
main{{max-width:1180px;margin:0 auto;padding:48px 24px 96px}}
h1{{font-weight:600;font-size:30px;margin:0 0 6px}} h2{{font-size:24px;margin:0}}
.lead{{color:#9a948a;max-width:780px}}
section{{margin-top:72px;padding-top:24px;border-top:1px solid #262422}}
.tag{{color:#9a948a;font-size:14px;margin:4px 0 10px}}
.why{{max-width:820px}}
.sw{{display:flex;gap:8px;margin:12px 0 18px}} .sw b{{width:46px;height:22px;border-radius:3px;box-shadow:0 0 0 1px #fff2}}
.term{{display:inline-block;border-radius:8px;overflow:hidden;box-shadow:0 0 0 1px #ffffff14,0 14px 40px #0008;max-width:100%}}
.scroll{{overflow-x:auto}}
pre{{margin:0;font:13px/16px 'Cascadia Mono','DejaVu Sans Mono',Menlo,Consolas,monospace;font-variant-ligatures:none;white-space:pre}}
code{{background:#1b1a18;padding:1px 6px;border-radius:4px}}
table{{border-collapse:collapse;margin-top:12px;font-size:14px;width:100%}}
td,th{{border-bottom:1px solid #262422;padding:8px 10px;text-align:left;vertical-align:top}}
th{{color:#8a847a;font-size:12px;text-transform:uppercase;letter-spacing:.08em}}
</style></head><body><main>
<h1>tinyfelt v3 — style directions</h1>
<p class="lead">Same hand, same layout skeleton as today, four visual languages. Every mock is a real
120×36 cell grid using only what a truecolor terminal can draw — to see it with <i>your</i> font, run
<code>cat design/v3/&lt;name&gt;.ans</code> in a terminal at least 120 columns wide.</p>
{translate}
{sections}
</main></body></html>"""

TRANSLATE = """<section><h2>Web → terminal: what actually maps</h2>
<table><tr><th>Web/print idea</th><th>Terminal equivalent</th><th>Notes</th></tr>
<tr><td>Fill, panel, button</td><td>Cell background colour; <code>▐label▌</code> half-block caps for pills</td><td>Fills beat outlines: a filled card reads instantly, a box-drawn one looks like a form.</td></tr>
<tr><td>Rounded corners, insets</td><td>Half blocks: a card inset by ½ cell top/bottom with corner pixels knocked off</td><td>Gives 2× vertical resolution; used for every card and the felt here.</td></tr>
<tr><td>Gradient, shading, vignette</td><td>Ordered (Bayer) dither between 2–3 flat colours</td><td>Reads as deliberate, like print halftone / woodblock bokashi. Smooth 24-bit ramps look muddy at cell size.</td></tr>
<tr><td>Texture, pattern</td><td>Pixel patterns (hatching, seigaiha, lattice) or sparse glyphs (· ┆ ░)</td><td>Keep contrast low; text must sit on it.</td></tr>
<tr><td>Typography / fonts</td><td>Case, letter-spacing, bold/italic, pixel-font numerals (3×5), ornaments ✠ ❦ ◆</td><td>The only "font size" is building glyphs from pixels — save it for the pot / big wins.</td></tr>
<tr><td>Shadow, depth</td><td>A darker offset pixel row; a lighter 'lifted' state</td><td>Balatro's whole feel is shadow + lift + wobble.</td></tr>
<tr><td>Motion / juice</td><td>Timers: count-up numbers, 1-cell pops, slide-in, shimmer, palette cycling</td><td>Textual handles ~30 fps for small regions fine.</td></tr>
<tr><td>Circles</td><td>Cells are ~1:2, so rx = 2·ry in cells; pixel layer is ~square</td><td>Already handled by table_layout.</td></tr>
</table>
<p class="tag">Rule of thumb: pick sources that were <b>already</b> made of few flat colours and hard edges —
woodcuts, stencils, posters, pixel games, teletext. Painterly sources (oil, watercolour, photo) don't survive the grid.</p></section>"""


def main() -> None:
    sections = []
    for st in STYLES:
        g = scene(st)
        (ROOT / f"{st.key}.ans").write_text(g.to_ans())
        sw = "".join(f'<b style="background:{c}" title="{c}"></b>' for c in st.swatches)
        sections.append(
            f'<section><h2>{st.name}</h2><div class="tag">{html.escape(st.lineage)}</div>'
            f'<p class="why">{html.escape(st.why)}</p><div class="sw">{sw}</div>'
            f'<div class="scroll"><div class="term"><pre>{g.to_html()}</pre></div></div>'
            f'<p class="tag"><code>cat design/v3/{st.key}.ans</code></p></section>')
    sections.append('<section><h2>Today (for comparison)</h2><div class="tag">headless Textual screenshot</div>'
                    '<img src="current.svg" style="max-width:100%"></section>')
    (ROOT / "glyphs.ans").write_text(toolkit())
    (ROOT / "index.html").write_text(PAGE.format(translate=TRANSLATE, sections="\n".join(sections)))
    print("wrote", ROOT / "index.html")


if __name__ == "__main__":
    main()
