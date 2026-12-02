"""One logo per style, drawn from the active theme's tokens (so the splash always matches the table).

``logo()`` is the splash lock-up; ``logo_mark()`` the one-line mark used in the header.
  arcade  — 7-2 offsuit as pixel cards, split apart with a little offset, over a pixel TINYFELT marquee
  ukiyo   — a small night print (bokashi sky, moon, mist) signed with a vermilion seal: ti/ny/fe/lt
  ledger  — an oxblood ▚▞ back beside the name, underlined with the bookkeeper's double rule
  minimal — a single outlined card mark (t · ◆ · f) beside the wordmark
"""
from __future__ import annotations

from typing import Callable

from rich.style import Style
from rich.text import Text

from . import theme as th
from .render import pixel_lines

Pixel = Callable[[int, int], "str | None"]

# 5x7 capitals for the marquee
F57 = {
    "T": ["11111", "00100", "00100", "00100", "00100", "00100", "00100"],
    "I": ["11111", "00100", "00100", "00100", "00100", "00100", "11111"],
    "N": ["10001", "11001", "10101", "10011", "10001", "10001", "10001"],
    "Y": ["10001", "10001", "01010", "00100", "00100", "00100", "00100"],
    "F": ["11111", "10000", "10000", "11110", "10000", "10000", "10000"],
    "E": ["11111", "10000", "10000", "11110", "10000", "10000", "11111"],
    "L": ["10000", "10000", "10000", "10000", "10000", "10000", "11111"],
    "2": ["01110", "10001", "00001", "00110", "01000", "10000", "11111"],
    "7": ["11111", "00001", "00010", "00100", "01000", "01000", "01000"],
}
# 5x5 suit pips
PIPS = {
    "h": ["01010", "11111", "11111", "01110", "00100"],
    "c": ["00100", "01110", "10101", "11111", "00100"],
    "s": ["00100", "01110", "11111", "11111", "00100"],
    "d": ["00100", "01110", "11111", "01110", "00100"],
}


def _glyph_px(rows: list[str], x: int, y: int) -> bool:
    return 0 <= y < len(rows) and 0 <= x < len(rows[0]) and rows[y][x] == "1"


# --------------------------------------------------------------------------- arcade: 7-2 offsuit
def _pixel_card(rank: str, suit: str, ink: str) -> Pixel:
    """A 13 x 18 px card: cream face, 1px shadow-side edge, rank top-left, big pip in the middle."""
    t = th.TOKENS
    W, H = 13, 18

    def px(x: int, y: int) -> str | None:
        if not (0 <= x < W and 0 <= y < H):
            return None
        if x == W - 1 or y == H - 1:
            return t["rim"]                                     # edge shading (bottom/right)
        if _glyph_px(F57[rank], x - 2, y - 2):
            return ink
        if _glyph_px(PIPS[suit], x - 6, y - 10):
            return ink
        return t["card"]
    return px


def arcade_logo() -> list[Text]:
    t = th.TOKENS
    seven = _pixel_card("7", "h", t["ink_h"])
    two = _pixel_card("2", "c", t["ink_c"])
    W, H = 31, 22                                              # pixel canvas: 31 cells x 11 rows
    ox2, oy2 = 16, 4                                            # the 2 sits split off to the right, dropped 4px

    def cards(x: int, y: int) -> str | None:
        c = two(x - ox2, y - oy2)
        if c is not None:
            return c
        c = seven(x - 1, y)
        if c is not None:
            return c
        if seven(x - 2, y - 1) is not None or two(x - ox2 - 1, y - oy2 - 1) is not None:
            return t["rim_outer"]                               # drop shadow
        return None
    art = pixel_lines(W, H // 2, cards)
    word = "TINYFELT"
    ww = len(word) * 6 - 1

    def marquee(x: int, y: int) -> str | None:
        i, gx = divmod(x, 6)
        if i < len(word) and gx < 5 and _glyph_px(F57[word[i]], gx, y):
            return t["text"]
        i, gx = divmod(x - 1, 6)
        if y >= 1 and i < len(word) and 0 <= gx < 5 and _glyph_px(F57[word[i]], gx, y - 1):
            return t["btn_fold"]                                 # fold-red drop shadow
        return None
    mq = pixel_lines(ww + 1, 4, marquee)
    pad = max(0, (ww + 1 - W) // 2)
    return [Text(" " * pad) + l for l in art] + [Text("")] + mq


# --------------------------------------------------------------------------- ukiyo: a small night print
_BAY = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]


def _ramp(cols: list[str], v: float, x: int, y: int) -> str:
    v = max(0.0, min(0.999, v)) * (len(cols) - 1)
    i = int(v)
    return cols[i + 1] if v - i > (_BAY[y % 4][x % 4] + 0.5) / 16 else cols[i]


def ukiyo_logo() -> list[Text]:
    """A woodblock night: ichimonji bokashi (dark band fading down), a washi moon with a soft halo, two
    bands of kasumi mist, and the vermilion seal reading tiny/felt down the side, like a signature."""
    t = th.TOKENS
    W, H = 26, 18                                              # cells x pixel rows (9 text rows)
    deep, mid, low = "#0a1830", t["back_a"], t["felt"]
    halo, mist, moon = "#3a6a9a", "#456f99", t["back_c"]
    mcx, mcy = 17.5, 6.5

    def px(x: int, y: int) -> str | None:
        r = ((x + 0.5 - mcx) ** 2 + ((y + 0.5 - mcy) * 1.0) ** 2) ** 0.5
        if r < 4.2:
            return moon
        for (y0, x0, x1) in ((11, 1, 15), (14, 9, 25)):          # kasumi: soft-ended horizontal bands
            if y in (y0, y0 + 1) and x0 <= x <= x1 and not (y == y0 and x in (x0, x1)):
                return mist if (y == y0 + 1 or x0 < x < x1) else None
        if r < 6.0:
            return _ramp([halo, mid], (r - 4.2) / 1.8, x, y)
        if (x * 7 + y * 13) % 89 == 0 and y < 9:
            return t["star"]
        return _ramp([deep, mid, low], y / (H - 1), x, y)
    art = pixel_lines(W, H // 2, px)
    seal_st = Style(color=t["card"], bgcolor=th.ACCENT, bold=True)
    seal = {3: "ti", 4: "ny", 5: "fe", 6: "lt"}                # read top to bottom
    rows = []
    for j, line in enumerate(art):
        r = line.copy()
        r.append(" ")
        if j in seal:
            r.append(f" {seal[j]} ", style=seal_st)
        elif j == 2:
            r.append("▄▄▄▄", style=Style(color=th.ACCENT))
        elif j == 7:
            r.append("▀▀▀▀", style=Style(color=th.ACCENT))
        rows.append(r)
    return rows


# --------------------------------------------------------------------------- ledger: a balanced total
def ledger_logo() -> list[Text]:
    """An oxblood ▚▞ back beside the name, closed off with the bookkeeper's double rule (a settled total)."""
    t = th.TOKENS
    back = Style(color=t["back_b"], bgcolor=t["back_a"])
    card = [Text("".join("▚▞"[(i + j) % 2] for i in range(5)), style=back) for j in range(4)]
    name = Text("tinyfelt", style=Style(color=th.TEXT, bold=True))
    side = [Text(""), name, Text("════════", style=Style(color=th.POT)), Text("")]
    return [Text.assemble(c, "  ", s) for c, s in zip(card, side)]


# --------------------------------------------------------------------------- minimal: card mark
def minimal_logo() -> list[Text]:
    o = Style(color=th.OUTLINE)
    ink = Style(color=th.TEXT, bold=True)
    acc = Style(color=th.ACCENT, bold=True)
    card = [Text("╭─────╮", style=o), Text.assemble(("│", o), ("t    ", ink), ("│", o)),
            Text.assemble(("│", o), ("  ", ""), ("◆", acc), ("  ", ""), ("│", o)),
            Text.assemble(("│", o), ("    f", ink), ("│", o)), Text("╰─────╯", style=o)]
    side = [Text(""), Text(""), Text("tinyfelt", style=f"bold {th.TEXT}"), Text(""), Text("")]
    return [Text.assemble(c, "   ", s) for c, s in zip(card, side)]


LOGOS: dict[str, Callable[[], list[Text]]] = {
    "arcade": arcade_logo, "ukiyo": ukiyo_logo, "ledger": ledger_logo, "minimal": minimal_logo,
}


def logo() -> list[Text]:
    """The splash lock-up for the active style; rows padded to one width (never wraps)."""
    rows = LOGOS.get(th.NAME, minimal_logo)()
    w = max(r.cell_len for r in rows)
    out = []
    for r in rows:
        r = r.copy()
        r.no_wrap = True
        r.append(" " * (w - r.cell_len))
        out.append(r)
    return out


def logo_mark() -> Text:
    """One-line mark for the header."""
    t = th.TOKENS
    name = th.NAME
    if name == "arcade":
        return Text.assemble((" 7", Style(color=t["ink_h"], bgcolor=t["card"], bold=True)),
                             ("2 ", Style(color=t["ink_c"], bgcolor=t["card"], bold=True)), (" ", ""),
                             (" TINY FELT ", Style(color=t["btn_ink"], bgcolor=t["btn_fold"], bold=True)))
    if name == "ukiyo":
        return Text.assemble((" tf ", Style(color=t["card"], bgcolor=th.ACCENT, bold=True)), ("  ", ""),
                             ("tinyfelt", f"bold {th.TEXT}"))
    if name == "ledger":
        return Text.assemble((" TF ", Style(color=t["ink_h"], bgcolor=t["card"], bold=True)), ("  ", ""),
                             ("tinyfelt", f"bold {th.TEXT}"))
    return Text.assemble(("◆ ", th.ACCENT), ("tinyfelt", f"bold {th.TEXT}"))
