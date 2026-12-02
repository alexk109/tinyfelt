"""v5: the finalists (Deco salon, Arcade softened, Ukiyo-e nocturne, Back Room Ledger) as full screens + briefs,
Ukiyo-e card-back options, and logo concepts.

    uv run python design/v5/finalists.py   -> design/v5/index.html + *.ans
"""
from __future__ import annotations

import html
import math
import sys
from dataclasses import replace
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "v3"))
import gen  # noqa: E402
from gen import SUIT, Grid, dither, pill, ramp  # noqa: E402

Color = str
W, H = 120, 36


def audit(g: Grid) -> float:
    sys.path.insert(0, str(ROOT.parent / "v4"))
    from sheets import RULE_GLYPHS, ratio
    worst = 99.0
    for (x, y), c in g.cells.items():
        if not c.ch.strip() or c.ch in RULE_GLYPHS or c.ch in "▐▌▀▄█▚▞" or not c.fg:
            continue
        _, fg, bg, *_ = g.resolve(x, y)
        worst = min(worst, ratio(fg, bg))
    return worst


# ================================================================== Ukiyo-e card backs
INDIGO, INDIGO_DK, INDIGO_LT, WASHI, VERM = "#1f4670", "#122c4a", "#2f6596", "#ece3cc", "#c8402a"


def back_seal(x: int, y: int, w: int, h: int) -> Color:
    if x in (0, w - 1) or y in (0, h - 1):
        return WASHI
    if abs(x - (w - 1) / 2) < 0.6 and abs(y - (h - 1) / 2) < 1.1:
        return VERM
    return INDIGO


def back_moon(x: int, y: int, w: int, h: int) -> Color:
    if math.hypot(x - (w - 1) * 0.68, (y - h * 0.3) * 1.0) < 1.25:
        return WASHI
    return ramp([INDIGO_DK, INDIGO, INDIGO_LT], y / max(1, h - 1), x, y)


def back_bokashi(x: int, y: int, w: int, h: int) -> Color:
    if y == 0 or y == h - 1:
        return WASHI
    return ramp([INDIGO_DK, INDIGO, INDIGO_LT], (y - 1) / max(1, h - 3), x, y)


def back_kasumi(x: int, y: int, w: int, h: int) -> Color:
    b1 = y == round(h * 0.35) and 0 < x < w - 2
    b2 = y == round(h * 0.7) and 1 < x < w
    return "#5a86b4" if (b1 or b2) else INDIGO


def back_ichimatsu(x: int, y: int, w: int, h: int) -> Color:
    return INDIGO if (x + y // 2) % 2 else INDIGO_DK


def back_washi_seal(x: int, y: int, w: int, h: int) -> Color:
    """Inverse: plain washi back with an indigo frame and a vermilion seal — reads as 'paper', not 'pattern'."""
    if x in (0, w - 1) or y in (0, h - 1):
        return INDIGO
    if abs(x - (w - 1) / 2) < 0.6 and abs(y - (h - 1) / 2) < 1.1:
        return VERM
    return "#d9ceb2"


BACKS: list[tuple[str, str, Callable[[int, int, int, int], Color]]] = [
    ("seal", "indigo field, washi frame, one vermilion seal", back_seal),
    ("moon", "night sky graded down, a washi moon (Hiroshige)", back_moon),
    ("bokashi", "just the hand-wiped gradient between two washi rules", back_bokashi),
    ("kasumi", "two offset mist bands on plain indigo", back_kasumi),
    ("ichimatsu", "two-indigo checker (the classic textile check)", back_ichimatsu),
    ("washi", "inverse: paper back, indigo frame, seal", back_washi_seal),
]


def backs_strip() -> Grid:
    st = replace(gen.UKIYOE)
    g = Grid(118, 9, "#0c1424")
    g.cfill(0, 0, 118, 9, "#133252")
    for i, (name, _, fn) in enumerate(BACKS):
        x = 2 + i * 19
        s2 = replace(st, back=fn)
        gen.card(g, x, 1, 7, 5, None, s2, back=True)
        gen.card(g, x + 8, 2, 5, 4, None, s2, back=True)
        g.text(x, 7, f"{i + 1} {name}", "#eef0f4", "#133252", bold=True)
    return g


# ================================================================== finalists (shared layout via v3 scene)
DECO = replace(gen.DECO, big_pot=False)
ARCADE = replace(gen.ARCADE, big_pot=True,
                 bg=lambda x, py: "#0b1013")          # softened: no swirl texture behind anything
UKIYO = replace(gen.UKIYOE, big_pot=False, back=back_moon, pot_color="#eef0f4")  # vermilion is for the seal only


# ================================================================== the Back Room Ledger, in its own layout
L_FELT, L_STRIPE, L_IVORY, L_INK, L_OX, L_BRASS = "#14251d", "#1b3127", "#e9e1cc", "#1c1a17", "#8c2f2b", "#c9a44c"
L_PENCIL = "#8f9c91"     # brief said #7d8a7f (4.4:1 on felt); lifted one step to clear 4.5
LEDGER_TOKENS = {"felt": L_FELT, "stripe": L_STRIPE, "ivory": L_IVORY, "ink": L_INK, "oxblood": L_OX,
                 "brass": L_BRASS, "pencil": L_PENCIL}
STAMP_FONT = {"P": ["111", "101", "111", "100", "100"], "A": ["111", "101", "111", "101", "101"],
              "I": ["111", "010", "010", "010", "111"], "D": ["110", "101", "101", "101", "110"]}
LEDGER_STYLE = replace(gen.ARCADE, paper=L_IVORY, ink={"s": L_INK, "h": L_OX, "d": L_OX, "c": L_INK},
                       card_mode="box", card_edge=L_IVORY)


def block_card(g: Grid, x: int, y: int, c: str | None, w: int = 7, h: int = 5) -> None:
    """Solid ivory block, no outline, square."""
    g.cfill(x, y, w, h, L_IVORY)
    if c is None:
        return
    r, s = ("10" if c[0] == "T" else c[0]), c[1]
    ink = L_OX if s in "hd" else L_INK
    g.text(x + 1, y, r, ink, L_IVORY, bold=True)
    g.ch(x + w // 2, y + h // 2, SUIT[s], ink, L_IVORY, bold=True)
    g.text(x + w - 1 - len(r), y + h - 1, r, ink, L_IVORY, bold=True)


def ledger_scene(stamp: bool = False) -> Grid:
    g = Grid(W, H, L_FELT)
    # header
    g.text(3, 0, "tinyfelt", L_IVORY, bold=True)
    g.text(13, 0, "the back room · hand 42", L_PENCIL)
    g.text(W - 22, 0, "session", L_PENCIL)
    g.text(W - 3 - len("1,250"), 0, "1,250", L_IVORY, bold=True)

    def seat(x: int, y: int, name: str, stack: str, act: str, live: bool, acting: bool = False,
             dealer: bool = False) -> None:
        if live:
            g.text(x, y, "▚▞▚▞", L_OX, L_INK)
            g.text(x + 5, y, "▚▞▚▞", L_OX, L_INK)
        nm = name + ("  ◆D" if dealer else "")
        g.text(x, y + 1, nm, L_BRASS if acting else (L_IVORY if live else L_PENCIL), bold=live)
        g.text(x + 12 - len(stack), y + 2, stack, L_IVORY if live else L_PENCIL)
        g.text(x, y + 3, act, L_PENCIL)

    seat(24, 2, "Otto", "8,950", "bet 400", True)
    seat(54, 2, "Lune", "10,000", "fold", False)
    seat(84, 2, "Pike", "10,000", "fold", False)
    seat(5, 10, "Mira", "9,950", "fold", False)
    seat(W - 17, 10, "Rook", "8,950", "call 400", True)
    # board
    bx = 38
    for i, c in enumerate(["Qd", "Jc", "4s", "9h", None]):
        if c:
            block_card(g, bx + i * 9, 8, c)
        else:
            for j in range(5):
                g.text(bx + i * 9, 8 + j, "·" if j in (0, 4) else " ", L_PENCIL)
                g.text(bx + i * 9 + 6, 8 + j, "·" if j in (0, 4) else " ", L_PENCIL)
    pot = "pot " + "·" * 22 + " "
    g.text(41, 14, pot, L_PENCIL)
    g.text(41 + len(pot), 14, "1,600", L_BRASS, bold=True)
    # hero
    block_card(g, 47, 17, "As")
    block_card(g, 55, 17, "Kh")
    g.text(64, 17, "You  ◆D", L_BRASS, bold=True)
    g.text(64, 18, "9,650", L_IVORY)
    g.text(64, 19, "to call 400", L_PENCIL)
    # actions
    x = 38
    for s, sel in [("fold", False), ("call 400", True), ("raise", False)]:
        g.text(x, 23, f" {s} ", L_INK if sel else L_IVORY, L_IVORY if sel else None, bold=sel)
        x += len(s) + 5
    g.text(38, 24, "1 ⅓ 930   2 ½ 1,400   3 pot 2,400", L_PENCIL)
    # the one rule
    for i in range(3, W - 3):
        g.ch(i, 25, "─", L_PENCIL)
    # the ledger
    hdr = f"{'HAND':>5}  {'STREET':<7} {'WHO':<6} {'ENTRY':<18} {'AMOUNT':>8}  {'POT':>7}  {'NET':>8}"
    g.text(3, 26, hdr, L_PENCIL)
    rows = [            ("42", "pre", "Rook", "raise to", "250", "400", "", False),
            ("42", "pre", "You", "call", "250", "650", "", False),
            ("42", "pre", "Otto", "call", "150", "800", "", False),
            ("42", "flop", "—", "checked through", "", "800", "", False),
            ("42", "turn", "Otto", "bet", "400", "1,200", "", False),
            ("42", "turn", "Rook", "call", "400", "1,600", "", False),
            ("41", "", "You", "won at showdown", "", "4,900", "2,450", False),
            ("40", "", "You", "fold to 3-bet", "", "1,150", "(300)", True)]
    for j, (hn, street, who, entry, amt, potv, net, loss) in enumerate(rows):
        y = 27 + j
        bg = L_STRIPE if j % 2 == 0 else L_FELT
        g.cfill(2, y, W - 4, 1, bg)
        line = f"{hn:>5}  {street:<7} {who:<6} {entry:<18} {amt:>8}  {potv:>7}  "
        g.text(3, y, line, L_IVORY if who == "You" else L_IVORY, bg)
        if loss:   # oxblood only ever sits on ivory
            g.text(3 + len(line) + 8 - len(net) - 1, y, f" {net}", L_OX, L_IVORY, bold=True)
        elif net:
            g.text(3 + len(line) + 8 - len(net), y, net, L_IVORY, bg, bold=True)
    g.text(3, 35, "f fold  c call  r raise  ↑↓ scroll ledger  h history  ? help", L_PENCIL)
    if stamp:
        sx, sy, sw, sh = 34, 7, 53, 15
        g.cfill(sx, sy, sw, sh, L_IVORY)
        g.text(sx, sy, "┏" + "━" * (sw - 2) + "┓", L_OX, L_IVORY)
        g.text(sx, sy + sh - 1, "┗" + "━" * (sw - 2) + "┛", L_OX, L_IVORY)
        for j in range(1, sh - 1):
            g.ch(sx, sy + j, "┃", L_OX, L_IVORY)
            g.ch(sx + sw - 1, sy + j, "┃", L_OX, L_IVORY)
        xx = sx + 4
        for ch in "PAID":
            for j, row in enumerate(STAMP_FONT[ch]):
                for i, v in enumerate(row):
                    if v == "1":
                        g.cfill(xx + i * 3, sy + 4 + j, 3, 1, L_OX)
            xx += 12
        cap = "hand 42 · you take 1,600 · river 2♣"
        g.text(sx + (sw - len(cap)) // 2, sy + 11, cap, L_INK, L_IVORY)
    return g


# ================================================================== briefs (the 10-step cascade, filled in)
STEPS = ["Story", "Medium", "Values", "Palette", "Hierarchy", "Components", "Voice", "Texture", "Motion", "Rules"]
BRIEFS: dict[str, list[str]] = {
    "deco": [
        "Monte Carlo, 1928, the private salon upstairs. Quiet money.",
        "Brass inlay on black lacquer; gilt lettering on glass. → primitives: thin metallic LINE, symmetric geometry, flat fills.",
        "page #0b0a08 < plate #15130f < felt #0e342c…#175246 < gold line < ivory cards / cream text.",
        "Neutrals: black, emerald, ivory. Accent: gold = 'decision / money'. Budget: rim line, pot, your plate, chosen button.",
        "Decision (gold fill) → pot (gold text) → board (ivory) → your cards → seats (cream on black plates) → log.",
        "Cards: ivory rectangles. Back: black + gold chevrons. Rim: gold/black/dark-gold triple line. Buttons: ◢ WEDGE ◣. Chip ◆.",
        "Letter-spaced CAPITALS for labels (T I N Y F E L T), amounts in bb with one decimal. Ornament ━◆━.",
        "Sunburst only on the page around the table; never under text. Card backs patterned; faces plain.",
        "Slow, symmetric: a gold line sweeps to the actor; fades, no bounce.",
        "One gold. No rounded corners. Every label either letter-spaced caps or numbers.",
    ],
    "arcade": [
        "A cabinet in the corner of a bar: chunky, honest, rewarding to press buttons on.",
        "Back-glass print + arcade buttons. → primitives: big flat FILLS, colour-coded controls, pixel numerals.",
        "page #0b1013 < plate #0c1518 < felt #103a2c…#174d3c < wood rim < cream cards/text.",
        "Neutrals: near-black, deep felt, cream. Action colours ARE the accent: red fold / blue call / gold raise.",
        "Your decision (coloured buttons, lifted) → pot (big gold pixel numerals) → board → you → seats → log.",
        "Cards: cream rectangles, fat ranks. Back: red with a light lattice. Buttons: filled pills, the chosen one lifts a row.",
        "UPPERCASE labels, bold numbers. Pixel numerals ONLY for the pot and big wins.",
        "No background texture (softened). Pattern lives on card backs only.",
        "The juice: count-ups, button lift, chips slide to the pot, a shake on big wins.",
        "Red/blue/gold mean fold/call/raise everywhere (log too). Pixels only at display size.",
    ],
    "ukiyoe": [
        "A lantern-lit room in Edo at night; playing hanafuda by the window.",
        "Woodblock print: a few carved colour blocks, hand-wiped gradients (bokashi). → primitives: flat fills, dither ramps, one stamp.",
        "page #0c1424 (night sky band) < felt #0f2843…#1d4670 < washi plates & cards.",
        "Neutrals: Prussian blues, washi. Accent: vermilion = the seal; budget: your plate, chosen action, chip.",
        "Stamped decision → pot → board → you → seats (washi plates) → log.",
        "Cards: washi rectangles, sumi ink. Back: pick from the six below. Rim: single dark-indigo line. Buttons: stamp + underlines.",
        "lowercase, calm, few words. 'your turn' not 'YOUR TURN'.",
        "Only the bokashi (felt + sky) and one kasumi band; nothing under text.",
        "Ink-like wipes left→right; the seal stamps (1-frame squash).",
        "Vermilion appears at most 3 times on screen. No pure white.",
    ],
    "ledger": [
        "1970s card room after hours; the house writes every hand on green-bar paper.",
        "Ledger paper and rubber stamps. → primitives: rules, columns, right-aligned numbers, solid ivory blocks.",
        "felt #14251d = page; stripe #1b3127; ivory cards/text; ink for backs. No oval, no plates.",
        "Strict six. Brass in ≤ 2 places (pot, actor). Oxblood only on ivory (it's 2:1 on felt — unreadable there).",
        "Your decision (ivory block) → pot (brass) → board → you → actor (brass name) → ledger → others.",
        "Cards: ivory blocks. Backs: oxblood ▚▞ on ink. Seats: 12×4 text blocks. Buttons: plain text, chosen one inverted.",
        "Bookkeeping: chips not bb, 1,600, losses (300), leader dots pot ···· 1,600.",
        "Green-bar stripes in the ledger only. Nothing else textured.",
        "One moment: the stamp (PAID / VOID / HOUSE) drops at showdown.",
        "6 colours, no rounding, no emoji, one ─ rule. Pencil lifted to #8f9c91 for contrast.",
    ],
}


# ================================================================== logos
F57 = {  # 5x7 pixel capitals for the wordmark
    "T": ["11111", "00100", "00100", "00100", "00100", "00100", "00100"],
    "I": ["111", "010", "010", "010", "010", "010", "111"],
    "N": ["10001", "11001", "10101", "10011", "10001", "10001", "10001"],
    "Y": ["10001", "10001", "01010", "00100", "00100", "00100", "00100"],
    "F": ["11111", "10000", "10000", "11110", "10000", "10000", "10000"],
    "E": ["11111", "10000", "10000", "11110", "10000", "10000", "11111"],
    "L": ["10000", "10000", "10000", "10000", "10000", "10000", "11111"],
}


def pixel_word(g: Grid, x: int, py: int, word: str, col: Color, shadow: Color | None = None, gap: int = 1) -> int:
    for dx, dy, c in ([(1, 1, shadow)] if shadow else []) + [(0, 0, col)]:
        xx = x + dx
        for ch in word:
            rows = F57[ch]
            for j, r in enumerate(rows):
                for i, v in enumerate(r):
                    if v == "1":
                        g.pset(xx + i, py + dy + j, c)
            xx += len(rows[0]) + gap
    return xx


def logo_card_mark() -> Grid:
    g = Grid(60, 10, "#0b0a08")
    g.cfill(3, 2, 7, 5, "#f1e9d4")
    g.text(4, 2, "t", "#141210", "#f1e9d4", bold=True)
    g.ch(6, 4, "♠", "#141210", "#f1e9d4", bold=True)
    g.text(8, 6, "f", "#141210", "#f1e9d4", bold=True)
    g.text(13, 3, "tinyfelt", "#f2e8cc", bold=True)
    g.text(13, 5, "a pocket poker trainer", "#b9ab88")
    # small header version
    g.text(40, 3, "small:", "#8b7f66")
    g.text(40, 5, " t♠ ", "#141210", "#f1e9d4", bold=True)
    g.text(45, 5, "tinyfelt", "#f2e8cc", bold=True)
    return g


def logo_tiny_felt() -> Grid:
    g = Grid(60, 10, "#0b1013")
    cx, cy, rx, ry = 10.0, 4.5, 8.0, 3.6
    for py in range(20):
        for x in range(60):
            d = math.hypot((x + 0.5 - cx - 0.5) / rx, (py + 0.5 - (cy + 0.5) * 2) / (ry * 2))
            if d <= 1:
                g.pset(x, py, "#3a271e" if d > 0.82 else "#174d3e")
    g.cfill(8, 3, 4, 3, "#f3ecdc")
    g.ch(9, 3, "A", "#1d242c", "#f3ecdc", bold=True)
    g.ch(10, 4, "♠", "#1d242c", "#f3ecdc", bold=True)
    g.text(22, 3, "tinyfelt", "#f6efe0", bold=True)
    g.text(22, 5, "the whole name, drawn: a very small table", "#a9bdb7")
    g.text(22, 7, "small: ", "#a9bdb7")
    g.text(29, 7, "▐", "#174d3e")
    g.text(30, 7, "A♠", "#1d242c", "#f3ecdc", bold=True)
    g.text(32, 7, "▌", "#174d3e")
    g.text(34, 7, "tinyfelt", "#f6efe0", bold=True)
    return g


def logo_deco_fan() -> Grid:
    g = Grid(60, 12, "#0b0a08")
    cx, cy = 29.5, 10.0
    for py in range(24):
        for x in range(60):
            dy = (cy * 2 - py)
            r = math.hypot(x - cx, dy)
            if 0 < dy and 6 < r < 15:
                a = math.degrees(math.atan2(dy, x - cx))
                if int(a / 12) % 2 == 0 and 15 < a < 165:
                    g.pset(x, py, "#d9b45e" if r > 8 else "#8a6f35")
    g.text(19, 10, "T I N Y F E L T", "#e0bd66", bold=True)
    g.text(14, 11, "━━━━━━◆━━━━━━━━━━━━◆━━━━━━", "#8a6f35")
    return g


def logo_stamp() -> Grid:
    g = Grid(60, 10, L_FELT)
    g.cfill(3, 1, 30, 7, L_IVORY)
    g.text(3, 1, "┏" + "━" * 28 + "┓", L_OX, L_IVORY)
    g.text(3, 7, "┗" + "━" * 28 + "┛", L_OX, L_IVORY)
    for j in range(2, 7):
        g.ch(3, j, "┃", L_OX, L_IVORY)
        g.ch(32, j, "┃", L_OX, L_IVORY)
    g.text(6, 2, "·  THE  BACK  ROOM  ·", L_OX, L_IVORY)
    g.text(9, 4, "T I N Y F E L T", L_OX, L_IVORY, bold=True)
    g.text(7, 6, "HOUSE LEDGER  No. 42", L_OX, L_IVORY)
    g.text(37, 3, "small:", L_PENCIL)
    g.text(37, 5, " TF ", L_OX, L_IVORY, bold=True)
    g.text(42, 5, "tinyfelt", L_IVORY, bold=True)
    return g


def logo_hanko() -> Grid:
    g = Grid(60, 10, "#0c1424")
    g.cfill(3, 1, 8, 4, VERM)
    g.text(4, 1, "▛▀▀▀▀▜", "#f4ecda", VERM)
    g.text(4, 2, "▌tiny▐", "#f4ecda", VERM)
    g.text(4, 3, "▌felt▐", "#f4ecda", VERM)
    g.text(4, 4, "▙▄▄▄▄▟", "#f4ecda", VERM)
    g.text(14, 2, "tinyfelt", "#eef0f4", bold=True)
    g.text(14, 3, "a quiet game of cards", "#a3b0c4")
    g.text(40, 2, "small:", "#a3b0c4")
    g.text(40, 4, "tf", "#f4ecda", VERM, bold=True)
    g.text(43, 4, "tinyfelt", "#eef0f4", bold=True)
    return g


def logo_pixel() -> Grid:
    g = Grid(60, 8, "#0b1013")
    pixel_word(g, 3, 3, "TINYFELT", "#f3ecdc", shadow="#b8352a")
    g.text(3, 7, "pixel only at display size · shadow in fold-red", "#a9bdb7")
    return g


def logo_suits() -> Grid:
    g = Grid(60, 8, "#111111")
    g.text(3, 2, "♠ ♥", "#f2f2f2", bold=True)
    g.text(3, 3, "♣ ♦", "#f2f2f2", bold=True)
    g.ch(5, 2, "♥", "#ff4136", bold=True)
    g.ch(5, 3, "♦", "#ff4136", bold=True)
    g.text(9, 2, "tinyfelt", "#f2f2f2", bold=True)
    g.text(9, 3, "poker trainer", "#a8a8a8")
    g.text(3, 6, "the four suits as a 2×2 square: no illustration, works at 3×2 cells", "#a8a8a8")
    return g


LOGOS: list[tuple[str, str, Callable[[], Grid]]] = [
    ("Card mark", "A single ivory card whose 'rank' is t…f. Recolours into any palette; the most portable.", logo_card_mark),
    ("A tiny felt", "Literal: a small oval table with one card on it. Friendly, ownable, says the name.", logo_tiny_felt),
    ("Deco fan", "Gold sunburst fan over letter-spaced caps. For Deco salon.", logo_deco_fan),
    ("House stamp", "Rubber-stamp lock-up; 'TF' tab when small. For the Ledger.", logo_stamp),
    ("Hanko", "A vermilion seal with the name carved in. For Ukiyo-e.", logo_hanko),
    ("Pixel marquee", "5×7 pixel capitals with a fold-red drop shadow. For Arcade.", logo_pixel),
    ("Suit square", "The four suits as a typographic mark. Swiss-plain, works tiny.", logo_suits),
]


# ================================================================== page
CSS = """
:root{color-scheme:dark}
body{margin:0;background:#09090a;color:#d9d3c7;font:15px/1.55 -apple-system,'Segoe UI',Helvetica,Arial,sans-serif}
main{max-width:1200px;margin:0 auto;padding:48px 24px 96px}
h1{font-weight:600;font-size:30px;margin:0 0 6px} h2{font-size:24px;margin:0} h3{font-size:16px;margin:28px 0 6px}
.lead{color:#9a948a;max-width:820px}
section{margin-top:64px;padding-top:24px;border-top:1px solid #222}
.tag{color:#9a948a;font-size:14px;margin:2px 0 14px}
.brief{display:grid;grid-template-columns:110px 1fr;gap:3px 14px;max-width:980px;font-size:14px;margin:8px 0 18px}
.brief b{color:#8a847a;font-weight:600;font-size:12px;text-transform:uppercase;letter-spacing:.08em;padding-top:2px}
.term{display:inline-block;border-radius:8px;overflow:hidden;box-shadow:0 0 0 1px #ffffff14,0 14px 40px #0008;max-width:100%;margin:6px 0}
.scroll{overflow-x:auto}
pre{margin:0;font:13px/16px 'Cascadia Mono','DejaVu Sans Mono',Menlo,Consolas,monospace;font-variant-ligatures:none;white-space:pre}
code{background:#1b1a18;padding:1px 6px;border-radius:4px}
ol li{margin:3px 0}
"""


def term(g: Grid) -> str:
    return f'<div class="scroll"><div class="term"><pre>{g.to_html()}</pre></div></div>'


def main() -> None:
    parts = [f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>tinyfelt v5 — finalists</title>"
             f"<style>{CSS}</style></head><body><main>",
             "<h1>tinyfelt v5 — finalists</h1>",
             "<p class='lead'>Deco salon, Arcade (softened), Ukiyo-e nocturne and the Back Room Ledger, each as a full "
             "120×36 screen with its brief written as the 10-step cascade. Square cards throughout. Then six Ukiyo-e "
             "card backs and seven logo directions. Terminal previews: <code>cat design/v5/&lt;name&gt;.ans</code>.</p>"]
    screens = [("deco", "Deco salon", gen.scene(DECO)), ("arcade", "Arcade, softened", gen.scene(ARCADE)),
               ("ukiyoe", "Ukiyo-e nocturne", gen.scene(UKIYO)), ("ledger", "The Back Room Ledger", ledger_scene())]
    for key, name, g in screens:
        (ROOT / f"{key}.ans").write_text(g.to_ans())
        brief = "".join(f"<b>{i + 1}. {s}</b><span>{html.escape(t)}</span>" for i, (s, t) in enumerate(zip(STEPS, BRIEFS[key])))
        parts.append(f"<section><h2>{name}</h2><div class='tag'>min text contrast {audit(g):.1f}:1 · "
                     f"<code>cat design/v5/{key}.ans</code></div><div class='brief'>{brief}</div>{term(g)}")
        if key == "ledger":
            gs = ledger_scene(stamp=True)
            (ROOT / "ledger_stamp.ans").write_text(gs.to_ans())
            parts.append("<h3>…and its one big moment: the stamp at showdown</h3>" + term(gs))
        if key == "ukiyoe":
            parts.append("<h3>Card backs — six options (the mock above uses 2, moon)</h3>")
            parts.append("<ol>" + "".join(f"<li><b>{n}</b> — {html.escape(d)}</li>" for n, d, _ in BACKS) + "</ol>")
            gb = backs_strip()
            (ROOT / "ukiyoe_backs.ans").write_text(gb.to_ans())
            parts.append(term(gb))
        parts.append("</section>")
    parts.append("<section><h2>Logo directions</h2><p class='lead'>The current jester reads as Balatro because it's a "
                 "character mascot in their idiom. These are all marks + wordmarks instead: built from the same "
                 "primitives as the UI, each shown large and at header size (1–2 rows).</p>")
    for name, why, fn in LOGOS:
        g = fn()
        key = "logo_" + name.lower().replace(" ", "_")
        (ROOT / f"{key}.ans").write_text(g.to_ans())
        parts.append(f"<h3>{name}</h3><div class='tag'>{html.escape(why)}</div>{term(g)}")
    parts.append("</section></main></body></html>")
    (ROOT / "index.html").write_text("\n".join(parts))
    for key, _, g in screens:
        print(f"{key:8} min contrast {audit(g):.1f}")


if __name__ == "__main__":
    main()
