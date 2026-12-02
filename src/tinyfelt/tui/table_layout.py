"""Pure layout + painting for the table screen: seat positions on an ellipse, a character canvas,
large card art, and `render_scene` which turns a TableState into rows of (char, style) cells.
Colours only via theme tokens. No Textual dependency."""
from __future__ import annotations

import math
from dataclasses import dataclass

from rich.style import Style
from rich.text import Text

from . import theme as th
from .logo import card_back_art
from .render import SUIT_SYM, SeatState, TableState, _suit_color, card_face, card_lines, fmt_bb, pixel_lines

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
                if transparent_space and ch == " ":
                    continue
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
def back_art(w: int, h: int) -> list[Text] | None:
    """Pixel-art card back (current card-back setting) if an asset matches w x h."""
    return card_back_art(w, h)


def big_card(card: str | None, w: int = 7, h: int = 5, back: bool = False, ghost: bool = False) -> list[Text]:
    """Filled square card in the active look (see render.card_face); a chosen pixel-art back overrides the
    look's own back when the asset size matches."""
    if back:
        art = back_art(w, h)
        if art:
            return art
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


TIERS = [Tier((7, 5), (7, 5), True), Tier((7, 5), (6, 5), True), Tier((7, 5), (5, 4), True),
         Tier((5, 4), (5, 4), False)]


def seat_block(s: SeatState | None, seat: int, tier: Tier, hero: bool, button: bool, acting: bool,
               thinking: bool, frame: int, bb: int, hud: str = "") -> list[Text]:
    if s is None:
        return [Text("")]
    folded = s.folded
    l1 = Text()
    l1.append("You" if hero else s.name, style=("bold " + th.ACCENT) if (hero or acting) else
              (th.DIM if folded else "bold " + th.TEXT))
    l1.append(f" {s.position}", style=th.DIM)
    if button:
        l1.append(" ●", style=th.TEXT)
    l2 = Text()
    l2.append(fmt_bb(s.stack, bb), style=th.DIM if folded else th.TEXT)
    l2.append(" bb", style=th.DIM)
    l3 = Text()
    if thinking:
        l3.append(SPINNER[frame % len(SPINNER)] + " ", style=th.ACCENT2)
        l3.append_text(shimmer("thinking", frame))
    elif folded:
        l3.append("folded", style="italic " + th.DIM)   # info, so dim (>= 4.5:1), not faint
    elif s.all_in:
        l3.append("all-in", style="bold " + th.TEXT)
    elif acting:
        l3.append("your turn" if hero else "to act", style=th.ACCENT if hero else th.DIM)
    if hero or tier.bot_cards:
        cw, ch = tier.hero_card if hero else (5, 4)
        if folded:
            cards = [Text(" " * (2 * cw + 1)) for _ in range(ch)]
        elif s.revealed and s.hole:
            cards = hcat([big_card(c, cw, ch) for c in s.hole])
        else:
            cards = hcat([big_card(None, cw, ch, back=True) for _ in range(2)])
        l2.append("  ")
        l2.append_text(l3)
        lines = cards + [l1, l2]
    else:
        lines = [l1, l2, l3 if l3.plain else (Text("") if folded else inline_cards(s))]
    if hud and not hero:
        lines.append(Text(hud, style=th.FAINT if folded else th.DIM))
    w = max(max(l.cell_len for l in lines), (15 if hero else 19) if (hero or tier.bot_cards) else 11)
    return centre(lines, w)


def bet_text(s: SeatState, bb: int) -> Text:
    return Text.assemble(("● ", th.CHIP), (fmt_bb(s.bet, bb), "bold " + th.TEXT))


_FELT_CACHE: dict[tuple[object, ...], list[Text]] = {}


def paint_felt(cv: Canvas, cx: float, cy: float, rx: float, ry: float) -> None:
    """Filled table: rim layers (outermost first) then felt, drawn with half-block pixels (2 per cell
    vertically). Looks with no rim (ledger) have no table: the felt is the page."""
    layers = th.LOOK.rim
    if not layers:
        return
    key = (cv.w, cv.h, round(cx, 2), round(cy, 2), round(rx, 2), round(ry, 2), th.NAME)
    if key not in _FELT_CACHE:
        pcx, pcy, prx, pry = cx + 0.5, (cy + 0.5) * 2, rx, ry * 2
        seq = [(layers[-1][0] + 1, "felt")] + list(reversed(layers))     # innermost first

        def px(x: int, y: int) -> str | None:
            for inset, tok in seq:
                ax, ay = prx - inset, pry - inset
                if ax > 0 and ay > 0 and ((x + 0.5 - pcx) / ax) ** 2 + ((y + 0.5 - pcy) / ay) ** 2 <= 1:
                    return th.TOKENS[tok]
            return None
        if len(_FELT_CACHE) > 32:
            _FELT_CACHE.clear()
        _FELT_CACHE[key] = pixel_lines(cv.w, cv.h, px)
    cv.paint(0, 0, _FELT_CACHE[key])


def render_scene(st: TableState | None, w: int, h: int, message: str = "", thinking: int | None = None,
                 acting: int | None = None, frame: int = 0, hud: dict[int, str] | None = None) -> Canvas:
    cv = Canvas(w, h, th.BG)
    if st is None or not st.seats or w < 20 or h < 8:
        return cv
    n = len(st.seats)
    hero = st.hero
    # seat HUD line: kept through every tier; only the smallest tier may drop it when nothing else fits
    combos = [(t, bool(hud)) for t in TIERS] + ([(TIERS[-1], False)] if hud else [])
    for tier, with_hud in combos:
        blocks = [seat_block(s, i, tier, i == hero, st.button == i, acting == i, thinking == i, frame, st.bb,
                             (hud or {}).get(i, "") if with_hud else "")
                  for i, s in enumerate(st.seats)]
        sizes = [(max(l.cell_len for l in b), len(b)) for b in blocks]
        centres, (cx, cy, rx, ry) = seat_centres(w, h, sizes)
        side = [i for i in range(n) if abs(centres[i][0] - cx) > 3]
        top_i = min(range(n), key=lambda i: abs(seat_angles(n)[i] - 270))
        inner_w = int(2 * min((abs(centres[i][0] - cx) - sizes[i][0] / 2 for i in side), default=w / 2) - 2)
        gap_ok = all(abs(centres[i][1] - centres[j][1]) >= (sizes[i][1] + sizes[j][1]) / 2 + 0.5
                     for i in side for j in side if i < j and (centres[i][0] < cx) == (centres[j][0] < cx))
        room_v = (centres[0][1] - sizes[0][1] / 2) - (centres[top_i][1] + sizes[top_i][1] / 2)
        if (inner_w >= 5 * tier.board_card[0] + 4 and gap_ok and room_v >= tier.board_card[1] + 3) \
                or (tier, with_hud) == combos[-1]:
            break
    # table rim
    paint_felt(cv, cx, cy, rx * 0.94, max(2.0, ry - 2.5))
    # board + pot in the centre
    bw, bh = tier.board_card
    brow = hcat([big_card(c, bw, bh) for c in st.board] + [big_card(None, bw, bh, ghost=True)
                                                           for _ in range(5 - len(st.board))])
    info = Text()
    info.append(st.street, style=th.DIM)
    info.append("   pot ", style=th.DIM)
    info.append(f"{fmt_bb(st.pot, st.bb)} bb", style="bold " + th.POT)
    extra = [Text(message, style=th.DIM)] if message else []
    stack_h = len(brow) + 1 + 1 + len(extra)
    top = int(round(cy - stack_h / 2))
    bx = int(round(cx - brow[0].cell_len / 2))
    cv.clear(bx - 1, top, brow[0].cell_len + 2, len(brow))
    cv.paint(bx, top, brow)
    for k, line in enumerate([info] + extra):
        yy = top + len(brow) + 1 + k
        lx = int(round(cx - line.cell_len / 2))
        cv.clear(lx - 1, yy, line.cell_len + 2, 1)
        cv.paint(lx, yy, [line])
    # seats + bets
    for i, b in enumerate(blocks):
        bwid, bhei = sizes[i]
        x0, y0 = centres[i][0] - bwid // 2, centres[i][1] - bhei // 2
        x0 = max(0, min(w - bwid, x0))
        y0 = max(0, min(h - bhei, y0))
        text_rows = 2 if bhei > 3 else bhei                      # name + stack lines (cards sit above them)
        cv.clear(x0 - 1, y0, bwid + 2, bhei - text_rows)
        cv.clear(x0 - 1, y0 + bhei - text_rows, bwid + 2, text_rows, bg=th.PLATE)   # solid plate under text
        cv.paint(x0, y0, b)
        s = st.seats[i]
        if s.bet:
            t = bet_text(s, st.bb)
            dx = cx - centres[i][0]
            if abs(dx) > 0.3 * rx and tier.bot_cards:
                bxx = centres[i][0] + int(math.copysign(bwid / 2 + 2 + t.cell_len / 2, dx))
                byy = centres[i][1]
            else:
                bxx = centres[i][0]
                byy = y0 + bhei + 1 if centres[i][1] < cy else y0 - 2
            lx = int(round(bxx - t.cell_len / 2))
            cv.clear(lx - 1, byy, t.cell_len + 2, 1)
            cv.paint(lx, byy, [t])
    return cv
