"""Pure layout + painting for the table screen: seat positions on an ellipse, a character canvas,
large card art, and `render_scene` which turns a TableState into rows of (char, style) cells.
Colours only via theme tokens. No Textual dependency."""
from __future__ import annotations

import math
from dataclasses import dataclass

from rich.style import Style
from rich.text import Text

from . import theme as th
from .ui import style_label
from .render import (SUIT_SYM, SeatState, TableState, _suit_color, amt, cap, card_face, pixel_lines, unit)

SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
# screen-space angles (degrees, y down) per seat: hero bottom centre, then clockwise on screen
SEAT_ANGLES = [90, 150, 210, 270, 330, 30]
Cell = tuple[str, Style | None]


# ------------------------------------------------------------------ pure geometry
def seat_angles(n: int = 6) -> list[float]:
    """n seats evenly spaced, seat 0 at the bottom, clockwise."""
    return [(90 + i * 360 / n) % 360 for i in range(n)]


def ellipse_point(cx: float, cy: float, rx: float, ry: float, deg: float) -> tuple[float, float]:
    a = math.radians(deg)
    return cx + rx * math.cos(a), cy + ry * math.sin(a)


def seat_centres(w: int, h: int, sizes: list[tuple[int, int]]) -> tuple[list[tuple[int, int]], tuple[float, float, float, float]]:
    """Centre cell of each seat block (w, h per seat) on an ellipse fitted to the w x h area so that the
    top and bottom seats touch the edges and the side seats sit 1 cell in. Returns (centres, (cx, cy, rx, ry))."""
    n = len(sizes)
    ang = seat_angles(n)
    cx = (w - 1) / 2
    top = min(range(n), key=lambda i: abs(ang[i] - 270))
    bot = 0
    yt = (sizes[top][1] - 1) / 2
    yb = h - 1 - (sizes[bot][1] - 1) / 2
    cy, ry = (yt + yb) / 2, (yb - yt) / 2
    # horizontal: widest side seat must fit inside the canvas
    rx = cx - 1
    for i in range(n):
        c = abs(math.cos(math.radians(ang[i])))
        if c > 0.3:
            rx = min(rx, (cx - (sizes[i][0] - 1) / 2 - 1) / c)
    rx = max(rx, 4.0)
    out = []
    for i in range(n):
        x, y = ellipse_point(cx, cy, rx, ry, ang[i])
        out.append((round(x), round(y)))
    return out, (cx, cy, rx, ry)


def braille_ellipse(w: int, h: int, cx: float, cy: float, rx: float, ry: float) -> dict[tuple[int, int], int]:
    """Cell -> braille dot mask for an ellipse outline (2x4 dots per cell)."""
    bits = [[0x01, 0x08], [0x02, 0x10], [0x04, 0x20], [0x40, 0x80]]
    cells: dict[tuple[int, int], int] = {}
    steps = int(4 * (rx * 2 + ry * 4)) + 8
    for k in range(steps):
        a = 2 * math.pi * k / steps
        dx = (cx + 0.5) * 2 + rx * 2 * math.cos(a) - 0.5
        dy = (cy + 0.5) * 4 + ry * 4 * math.sin(a) - 0.5
        px, py = int(round(dx)), int(round(dy))
        x, y = px // 2, py // 4
        if 0 <= x < w and 0 <= y < h:
            cells[(x, y)] = cells.get((x, y), 0) | bits[py % 4][px % 2]
    return cells


# ------------------------------------------------------------------ canvas
class Canvas:
    def __init__(self, w: int, h: int, bg: str | None = None) -> None:
        """bg: base background for every cell (the page), so nothing falls through to the terminal default."""
        self.w, self.h = w, h
        base: Style | None = Style(bgcolor=bg) if bg else None
        self.rows: list[list[Cell]] = [[(" ", base)] * w for _ in range(h)]

    def put(self, x: int, y: int, ch: str, style: Style | None) -> None:
        """A cell without its own background keeps the one underneath (felt, plate), so text and
        half-block card edges sit on the table instead of punching holes in it."""
        if 0 <= x < self.w and 0 <= y < self.h:
            if style is None or style.bgcolor is None:
                under = self.rows[y][x][1]
                if under is not None and under.bgcolor is not None:
                    style = Style(bgcolor=under.bgcolor) + (style or Style())
            self.rows[y][x] = (ch, style)

    def clear(self, x: int, y: int, w: int, h: int, bg: str | None = None) -> None:
        """Erase glyphs in a box (keeping the background), or fill it with ``bg``."""
        for yy in range(y, y + h):
            for xx in range(x, x + w):
                if 0 <= xx < self.w and 0 <= yy < self.h:
                    if bg:
                        self.rows[yy][xx] = (" ", Style(bgcolor=bg))
                    else:
                        self.put(xx, yy, " ", None)

    def paint(self, x: int, y: int, lines: list[Text], transparent_space: bool = False) -> None:
        for j, t in enumerate(lines):
            styles: list[Style | None] = [Style.parse(t.style) if isinstance(t.style, str) and t.style else
                                          (t.style or None) for _ in t.plain]
            for sp in t.spans:
                st = Style.parse(sp.style) if isinstance(sp.style, str) else sp.style
                for i in range(sp.start, min(sp.end, len(styles))):
                    styles[i] = st if styles[i] is None else styles[i] + st
            for i, ch in enumerate(t.plain):
                st = styles[i]
                if transparent_space and ch == " " and (st is None or st.bgcolor is None):
                    continue                                    # see-through: keeps the felt/sky pixels
                self.put(x + i, y + j, ch, styles[i])

    def text_rows(self) -> list[str]:
        return ["".join(c for c, _ in r) for r in self.rows]


def centre(lines: list[Text], width: int) -> list[Text]:
    out = []
    for l in lines:
        pad = max(0, width - l.cell_len)
        left = pad // 2
        t = Text(" " * left)
        t.append_text(l)
        t.append(" " * (pad - left))
        out.append(t)
    return out


def hcat(blocks: list[list[Text]], sep: int = 1) -> list[Text]:
    out = []
    for row in zip(*blocks):
        t = Text()
        for i, c in enumerate(row):
            if i:
                t.append(" " * sep)
            t.append_text(c)
        out.append(t)
    return out


# ------------------------------------------------------------------ card art
def big_card(card: str | None, w: int = 7, h: int = 5, back: bool = False, ghost: bool = False) -> list[Text]:
    """Filled square card in the active style (see render.card_face); backs are always the style's own."""
    return card_face(card, w, h, back=back, ghost=ghost)


def inline_cards(s: SeatState) -> Text:
    """Compact one-line cards for small terminals."""
    t = Text()
    if s.revealed and s.hole:
        for i, c in enumerate(s.hole):
            if i:
                t.append(" ")
            t.append(("10" if c[0] == "T" else c[0]) + SUIT_SYM[c[1]], style=f"bold {_suit_color(c[1])}")
    else:
        t.append("◆ ◆", style=th.BACK_MARK)
    return t


def shimmer(text: str, frame: int) -> Text:
    out = Text()
    for i, ch in enumerate(text):
        out.append(ch, style=th.SHIMMER[(i - frame) % len(th.SHIMMER)])
    return out


# ------------------------------------------------------------------ scene
@dataclass
class Tier:
    hero_card: tuple[int, int]
    board_card: tuple[int, int]
    bot_cards: bool        # medium cards for bots (else inline text)
    compact: bool = False  # very short terminals: no difficulty line, your cards inline too


TIERS = [Tier((7, 5), (7, 5), True), Tier((7, 5), (6, 5), True), Tier((7, 5), (5, 4), True),
         Tier((5, 4), (5, 4), False), Tier((5, 4), (5, 4), False, compact=True)]


def plate_kind(s: SeatState | None, hero: bool, acting: bool) -> str:
    """dark: default plate | hi: light plate (seat has chips in front) | actor: accent plate (you, to act)."""
    if s is None or not th.LOOK.plates:
        return "none"
    if hero and acting and not s.folded:
        return "actor"
    if s.bet and not s.folded:
        return "hi"
    return "dark"


def plate_inks(kind: str) -> tuple[str, str, str]:
    """(main, dim, accent) text colours that read on a plate kind."""
    t = th.TOKENS
    if kind == "hi":
        return t["plate_ink"], t["plate_ink_dim"], t["plate_ink"]
    if kind == "actor":
        return t["on_accent"], t["on_accent"], t["on_accent"]
    return t["text"], t["dim"], t["accent"]


def plate_bg(kind: str) -> str | None:
    return {"hi": th.TOKENS["plate_hi"], "actor": th.ACCENT, "dark": th.PLATE}.get(kind)


def seat_block(s: SeatState | None, seat: int, tier: Tier, hero: bool, button: bool, acting: bool,
               thinking: bool, frame: int, bb: int) -> list[Text]:
    if s is None:
        return [Text("")]
    folded = s.folded
    main, dim, acc = plate_inks(plate_kind(s, hero, acting))
    l1 = Text()
    l1.append(cap("You" if hero else s.name), style=("bold " + acc) if (hero or acting) else
              (dim if folded else "bold " + main))
    l1.append(f" {s.position}", style=dim)
    if button:
        l1.append(" ◆D" if th.LOOK.chips else " ●", style=acc if th.LOOK.chips else main)
    l2 = Text()
    l2.append(amt(s.stack, bb), style=dim if folded else "bold " + main)
    l2.append(unit(), style=dim)
    l3 = Text()
    if thinking:
        l3.append(SPINNER[frame % len(SPINNER)] + " ", style=th.ACCENT2)
        l3.append_text(shimmer(cap("thinking"), frame))
    elif folded:
        l3.append(cap("folded"), style="italic " + dim)   # info, so dim (>= 4.5:1), not faint
    elif s.all_in:
        l3.append(cap("all-in"), style="bold " + main)
    elif acting:
        l3.append(cap("your turn" if hero else "to act"), style=("bold " + acc) if hero else dim)
    diff = Text(style_label(s.style), style=dim) if (s.style and not hero and not tier.compact) else None
    if (hero and not tier.compact) or tier.bot_cards:
        cw, ch = tier.hero_card if hero else (5, 4)
        if folded:                       # folded hands stay put, just go dark (no gaps around the table)
            faces = [big_card(c, cw, ch) for c in s.hole] if (s.revealed and s.hole) else \
                [big_card(None, cw, ch, back=True) for _ in range(2)]
            cards = darken(hcat(faces))
        elif s.revealed and s.hole:
            cards = hcat([big_card(c, cw, ch) for c in s.hole])
        else:
            cards = hcat([big_card(None, cw, ch, back=True) for _ in range(2)])
        l2.append("  ")
        l2.append_text(l3)
        lines = cards + [l1] + ([diff] if diff else []) + [l2]
    elif hero:                                       # compact: your cards always show, status joins the stack line
        if l3.plain:
            l2.append("  ")
            l2.append_text(l3)
        lines = [l1, l2, inline_cards(s)]
    else:
        lines = [l1] + ([diff] if diff else []) + [l2, l3 if l3.plain else (Text("") if folded else inline_cards(s))]
    w = max(max(l.cell_len for l in lines), (15 if hero else 19) if (hero or tier.bot_cards) else 11)
    return centre(lines, w)


def _mix(c: str, to: str, k: float) -> str:
    a = [int(c[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(to[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * k):02x}" for x, y in zip(a, b))


def darken(lines: list[Text], k: float = 0.72) -> list[Text]:
    """The same art pushed k of the way to the page colour (folded cards)."""
    out = []
    for t in lines:
        d = Text(t.plain, no_wrap=True)
        for sp in t.spans:
            st = Style.parse(sp.style) if isinstance(sp.style, str) else sp.style
            fg = _mix(st.color.triplet.hex, th.BG, k) if st.color and st.color.triplet else None
            bg = _mix(st.bgcolor.triplet.hex, th.BG, k) if st.bgcolor and st.bgcolor.triplet else None
            d.stylize(Style(color=fg, bgcolor=bg), sp.start, sp.end)
        base = t.style if isinstance(t.style, Style) else (Style.parse(t.style) if t.style else None)
        if base and (base.color or base.bgcolor):
            fg = _mix(base.color.triplet.hex, th.BG, k) if base.color and base.color.triplet else None
            bg = _mix(base.bgcolor.triplet.hex, th.BG, k) if base.bgcolor and base.bgcolor.triplet else None
            d.style = Style(color=fg, bgcolor=bg)
        out.append(d)
    return out


def bet_text(s: SeatState, bb: int) -> Text:
    """Chips in front of a seat: a small token plate (arcade/ukiyo) or a bookkeeping 'bet 400' (ledger)."""
    st = Style(color=th.TOKENS["chip_ink"], bgcolor=th.TOKENS["chip_bg"])
    if th.LOOK.chips:
        return Text.assemble(("bet ", Style(color=th.DIM)), (amt(s.bet, bb), Style(color=th.TEXT, bold=True)))
    if th.LOOK.pot == "plain":
        return Text.assemble(("● ", th.CHIP), (amt(s.bet, bb), "bold " + th.TEXT))
    return Text.assemble((" ", st), (th.LOOK.chip_glyph + " ", Style(color=th.CHIP, bgcolor=th.TOKENS["chip_bg"])),
                         (amt(s.bet, bb) + " ", st + Style(bold=True)))


# 3x5 pixel digits for the big pot (arcade)
FONT35 = {
    "0": ["111", "101", "101", "101", "111"], "1": ["010", "110", "010", "010", "111"],
    "2": ["111", "001", "111", "100", "111"], "3": ["111", "001", "011", "001", "111"],
    "4": ["101", "101", "111", "001", "001"], "5": ["111", "100", "111", "001", "111"],
    "6": ["111", "100", "111", "101", "111"], "7": ["111", "001", "010", "010", "010"],
    "8": ["111", "101", "111", "101", "111"], "9": ["111", "101", "111", "001", "111"],
    ".": ["0", "0", "0", "0", "1"], ",": ["0", "0", "0", "1", "1"], "-": ["000", "000", "111", "000", "000"],
    "+": ["000", "010", "111", "010", "000"],
}


def big_digits(text: str, color: str, sx: int = 2) -> list[Text] | None:
    """Text in 3x5 pixel digits, each pixel sx cells wide and half a cell tall (3 rows). None if unsupported."""
    if not text or any(ch not in FONT35 for ch in text):
        return None
    cols: list[str] = []
    for i, ch in enumerate(text):
        if i:
            cols.append("00000")
        g = FONT35[ch]
        cols += ["".join(row[x] for row in g) for x in range(len(g[0]))]
    w = len(cols) * sx
    return pixel_lines(w, 3, lambda x, y: color if y < 5 and cols[x // sx][y] == "1" else None)


def pot_lines(st: TableState, width: int) -> list[Text]:
    """The pot, written the active style's way."""
    street = cap(st.street)
    pot = amt(st.pot, st.bb)
    kind = th.LOOK.pot
    if kind == "big":
        big = big_digits(pot, th.POT)
        if big:
            return big + [Text.assemble((cap("pot") + " · ", th.DIM), (street, th.DIM))]
    if kind == "leader":
        dots = max(6, min(26, width - 16))
        return [Text.assemble(("pot ", th.DIM), ("·" * dots, th.DIM), ("  " + pot, "bold " + th.POT))]
    if kind == "plain":
        return [Text.assemble((street, th.DIM), ("   pot ", th.DIM), (pot + unit(), "bold " + th.POT))]
    return [Text(pot + unit(), style="bold " + th.POT), Text.assemble((cap("pot") + " · ", th.DIM), (street, th.DIM))]


_FELT_CACHE: dict[tuple[object, ...], list[Text]] = {}
_BAYER = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]


def _dither(a: str, b: str, t: float, x: int, y: int) -> str:
    return b if t > (_BAYER[y % 4][x % 4] + 0.5) / 16 else a


def _star(x: int, y: int) -> bool:
    return ((x * 73856093) ^ (y * 19349663)) % 997 < 2


def paint_felt(cv: Canvas, cx: float, cy: float, rx: float, ry: float) -> None:
    """Page sky (ukiyo), rim layers (outermost first) and textured felt, as half-block pixels (2 per cell
    vertically). Looks with no rim (ledger) have no table: the felt is the page. Minimal: a hairline oval."""
    if th.LOOK.table == "line":
        for (x, y), mask in braille_ellipse(cv.w, cv.h, cx, cy, rx, ry).items():
            cv.put(x, y, chr(0x2800 + mask), Style(color=th.LINE))
        return
    layers = th.LOOK.rim
    if not layers and not th.LOOK.sky:
        return
    key = (cv.w, cv.h, round(cx, 2), round(cy, 2), round(rx, 2), round(ry, 2), th.NAME)
    if key not in _FELT_CACHE:
        t = th.TOKENS
        pcx, pcy, prx, pry = cx + 0.5, (cy + 0.5) * 2, rx, ry * 2
        seq = ([(layers[-1][0] + 1, "felt")] + list(reversed(layers))) if layers else []   # innermost first
        sky_h = max(1.0, (pcy - pry) + pry * 0.35)                       # sky fades out by the table's upper third
        tex = th.LOOK.texture

        def px(x: int, y: int) -> str | None:
            for k, (inset, tok) in enumerate(seq):
                ax, ay = prx - inset, pry - inset
                if ax <= 0 or ay <= 0:
                    continue
                d = ((x + 0.5 - pcx) / ax) ** 2 + ((y + 0.5 - pcy) / ay) ** 2
                if d <= 1:
                    if tok != "felt":
                        return t[tok]
                    if tex == "checker":
                        return t["felt_hi"] if (x // 4 + y // 4) % 2 else t["felt"]
                    if tex == "bokashi":                                   # lighter in the middle, like a print
                        return _dither(t["felt"], t["felt_hi"], (1 - d) * 0.9, x, y)
                    return t["felt"]
            if th.LOOK.sky and y < sky_h:
                if _star(x, y) and y < sky_h * 0.8:
                    return t["star"]
                return _dither(t["bg"], t["sky"], 1 - y / sky_h, x, y)
            return None
        if len(_FELT_CACHE) > 32:
            _FELT_CACHE.clear()
        _FELT_CACHE[key] = pixel_lines(cv.w, cv.h, px)
    cv.paint(0, 0, _FELT_CACHE[key])


def tiers() -> list[Tier]:
    return ([Tier((9, 7), (9, 7), True)] if th.LOOK.big_cards else []) + TIERS


def render_scene(st: TableState | None, w: int, h: int, message: str = "", thinking: int | None = None,
                 acting: int | None = None, frame: int = 0) -> Canvas:
    cv = Canvas(w, h, th.BG)
    if st is None or not st.seats or w < 20 or h < 8:
        return cv
    n = len(st.seats)
    hero = st.hero
    pot = pot_lines(st, 40)
    for tier in tiers():
        blocks = [seat_block(s, i, tier, i == hero, st.button == i, acting == i, thinking == i, frame, st.bb)
                  for i, s in enumerate(st.seats)]
        sizes = [(max(l.cell_len for l in b), len(b)) for b in blocks]
        centres, (cx, cy, rx, ry) = seat_centres(w, h, sizes)
        side = [i for i in range(n) if abs(centres[i][0] - cx) > 3]
        top_i = min(range(n), key=lambda i: abs(seat_angles(n)[i] - 270))
        inner_w = int(2 * min((abs(centres[i][0] - cx) - sizes[i][0] / 2 for i in side), default=w / 2) - 2)
        gap_ok = all(abs(centres[i][1] - centres[j][1]) >= (sizes[i][1] + sizes[j][1]) / 2 + 0.5
                     for i in side for j in side if i < j and (centres[i][0] < cx) == (centres[j][0] < cx))
        room_v = (centres[0][1] - sizes[0][1] / 2) - (centres[top_i][1] + sizes[top_i][1] / 2)
        if (inner_w >= 5 * tier.board_card[0] + 4 and gap_ok and room_v >= tier.board_card[1] + 1 + len(pot)) \
                or tier == TIERS[-1]:
            break
    # table rim
    paint_felt(cv, cx, cy, rx * 0.94, max(2.0, ry - 2.5))
    # board + pot in the centre
    bw, bh = tier.board_card
    brow = hcat([big_card(c, bw, bh) for c in st.board] + [big_card(None, bw, bh, ghost=True)
                                                           for _ in range(5 - len(st.board))])
    pot = pot_lines(st, brow[0].cell_len)
    extra = [Text(message, style=th.DIM)] if message else []
    stack_h = len(brow) + 1 + len(pot) + len(extra)
    top = int(round(cy - stack_h / 2))
    bx = int(round(cx - brow[0].cell_len / 2))
    cv.paint(bx, top, brow, transparent_space=True)
    for k, line in enumerate(pot + extra):
        yy = top + len(brow) + 1 + k
        lx = int(round(cx - line.cell_len / 2))
        cv.clear(lx - 1, yy, line.cell_len + 2, 1)
        cv.paint(lx, yy, [line])
    # seats, then bets (chips go where they cover nothing)
    rects: list[tuple[int, int, int, int]] = [(bx - 1, top, bx + brow[0].cell_len + 1, top + stack_h)]  # board + pot
    placed: list[tuple[int, int, int, int, int]] = []
    for i, b in enumerate(blocks):
        bwid, bhei = sizes[i]
        x0, y0 = centres[i][0] - bwid // 2, centres[i][1] - bhei // 2
        x0 = max(0, min(w - bwid, x0))
        y0 = max(0, min(h - bhei, y0))
        s = st.seats[i]
        card_h = (tier.hero_card[1] if i == hero else 4) if ((i == hero and not tier.compact) or tier.bot_cards) else 0
        text_rows = bhei - card_h                                # name, stack, HUD: all on the plate
        bg = plate_bg(plate_kind(s, i == hero, acting == i))
        cv.paint(x0, y0, b[:card_h], transparent_space=True)   # cards over the felt, nothing erased
        if bg:
            cv.clear(x0 - 1, y0 + bhei - text_rows, bwid + 2, text_rows, bg=bg)   # solid plate under text
        else:
            cv.clear(x0 - 1, y0 + bhei - text_rows, bwid + 2, text_rows, bg=th.BG)
        cv.paint(x0, y0 + card_h, b[card_h:])
        rects.append((x0 - 1, y0, x0 + bwid + 1, y0 + bhei))
        placed.append((i, x0, y0, bwid, bhei))
    for i, x0, y0, bwid, bhei in placed:
        s = st.seats[i]
        if not s.bet:
            continue
        t = bet_text(s, st.bb)
        tw = t.cell_len
        dx = cx - centres[i][0]
        toward = 1 if dx >= 0 else -1
        cands = []
        if abs(dx) > 0.3 * rx and tier.bot_cards:                # side seats: toward the middle first
            cands.append((centres[i][0] + int(math.copysign(bwid / 2 + 2 + tw / 2, dx)) - tw // 2, centres[i][1]))
        cands.append((centres[i][0] - tw // 2, y0 + bhei + 1 if centres[i][1] < cy else y0 - 2))
        cands.append((x0 + bwid + 2 if toward > 0 else x0 - tw - 2, y0 + bhei - 1))
        cands.append((x0 - tw - 2 if toward > 0 else x0 + bwid + 2, y0 + bhei - 1))
        cands.append((x0 + bwid + 2 if toward > 0 else x0 - tw - 2, y0))

        def free(lx: int, ly: int) -> bool:
            return 0 <= lx and lx + tw <= w and 0 <= ly < h and not any(
                a <= lx + tw and lx <= c and b2 <= ly < d for a, b2, c, d in rects)
        lx, ly = next((c for c in cands if free(*c)), cands[0])
        rects.append((lx - 1, ly, lx + tw + 1, ly + 1))
        cv.clear(lx - 1, ly, tw + 2, 1)
        cv.paint(lx, ly, [t])
    return cv
