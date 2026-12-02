"""v4: design-language sheets. One compact terminal-grid sheet per concept: palette tokens, card faces + back
at two sizes, and a slice of table (felt, rim, plate, chip, pot, buttons). Dark themes only, every text cell
contrast-checked (WCAG ratio, target >= 4.5 for text).

    uv run python design/v4/sheets.py      -> design/v4/index.html + <key>.ans (cat them in your terminal)
"""
from __future__ import annotations

import html
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "v3"))
from gen import SUIT, Grid, dither, mix, noise, pill, ramp, rgb  # noqa: E402

SW, SH = 106, 18          # sheet size in cells
VX = 70                   # table vignette starts here
Color = str
RULE_GLYPHS = set("─│║┆═━╌┊┃╭╮╰╯┌┐└┘╔╗╚╝╥╨▔▁‾")


# ------------------------------------------------------------------ contrast
def _lin(v: int) -> float:
    x = v / 255
    return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4


def lum(c: Color) -> float:
    r, g, b = rgb(c)
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def ratio(a: Color, b: Color) -> float:
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def audit(g: Grid) -> tuple[float, int, int]:
    """(min ratio, cells below 4.5, text cells) over text glyphs; rules/ornament lines excluded."""
    worst, bad, n = 99.0, 0, 0
    for (x, y), c in g.cells.items():
        if not c.ch.strip() or c.ch in RULE_GLYPHS or c.ch in "▐▌▀▄█" or not c.fg:
            continue
        _, fg, bg, *_ = g.resolve(x, y)
        r = ratio(fg, bg)
        n += 1
        worst = min(worst, r)
        bad += r < 4.5
    return worst, bad, n


# ------------------------------------------------------------------ concept spec
@dataclass
class Concept:
    key: str
    name: str
    lineage: str
    language: list[tuple[str, str]]        # (aspect, rule) bullets: the design language
    t: dict[str, Color]                    # tokens, display order = dict order
    ink: dict[str, Color]                  # suit ink on the card face
    back: Callable[[int, int, int, int], Color]
    felt: Callable[[int, int, float], Color]
    rim: list[tuple[float, Color]]         # (inset px, colour) outer -> inner, felt goes inside the last
    card_mode: str = "pixel"               # pixel | box | block | neon
    buttons: str = "pill"                  # pill | bracket | wedge | stamp | neon | fastext | rect
    upper: bool = False
    lower: bool = False
    chip: str = "●"
    ornament: str = ""
    page: Callable[[int, int], Color] | None = None
    extra: dict[str, Color] = field(default_factory=dict)
    custom: Callable[[Grid, "Concept"], None] | None = None   # repaint parts of the sheet
    back_glyph: str = ""             # block-mode backs drawn as a glyph tile (fg=t["back_fg"], bg=t["back_bg"])

    def case(self, s: str) -> str:
        return s.upper() if self.upper else s.lower() if self.lower else s


# ------------------------------------------------------------------ painters
def card(g: Grid, x: int, y: int, w: int, h: int, c: str | None, k: Concept, back: bool = False,
         slot: bool = False) -> None:
    t = k.t
    paper, edge = t["card"], t.get("card_edge", t["ink"])
    if slot:
        col = t.get("slot", mix(t["felt"], t["text"], 0.07))
        g.pfunc(x, 2 * y + 1, w, 2 * h - 2, lambda xx, py: col)
        return
    if k.card_mode in ("box", "neon", "block", "heavy"):
        fill = paper
        for j in range(h):
            for i in range(w):
                inner = 0 < i < w - 1 and 0 < j < h - 1
                g.cfill(x + i, y + j, 1, 1, k.back(i, j, w, h) if back and (inner or k.card_mode == "block") else fill)
        if back and k.back_glyph:
            for j in range(h):
                for i in range(w):
                    g.ch(x + i, y + j, k.back_glyph[(i + j) % len(k.back_glyph)], t["back_fg"], t["back_bg"])
            return
        if k.card_mode != "block":
            e = edge
            if k.card_mode == "neon" and not back:
                e = k.ink[c[1]]
            box, hz, vt = {"neon": ("╭╮╰╯", "─", "│"), "heavy": ("┏┓┗┛", "━", "┃")}.get(k.card_mode, ("┌┐└┘", "─", "│"))
            g.text(x, y, box[0] + hz * (w - 2) + box[1], e, fill)
            g.text(x, y + h - 1, box[2] + hz * (w - 2) + box[3], e, fill)
            for j in range(1, h - 1):
                g.ch(x, y + j, vt, e, fill)
                g.ch(x + w - 1, y + j, vt, e, fill)
        if back:
            return
        r, s = ("10" if c[0] == "T" else c[0]), c[1]
        ink = k.ink[s]
        g.text(x + 1, y + 1 - (k.card_mode == "block"), r, ink, fill, bold=True)
        g.ch(x + w // 2, y + h // 2, SUIT[s], ink, fill, bold=True)
        if h >= 5:
            g.text(x + w - 1 - len(r), y + h - 2 + (k.card_mode == "block"), r, ink, fill, bold=True)
        return
    # pixel: inset half a cell top and bottom, square corners (rounded read as cheap)
    p0, p1 = 2 * y + 1, 2 * (y + h) - 1
    for py in range(p0, p1):
        for xx in range(x, x + w):
            g.pset(xx, py, k.back(xx - x, py - p0, w, p1 - p0) if back else paper)
    if back:
        return
    r, s = ("10" if c[0] == "T" else c[0]), c[1]
    ink = k.ink[s]
    if h >= 5:
        g.text(x + 1, y + 1, r, ink, paper, bold=True)
        g.ch(x + w // 2, y + 2, SUIT[s], ink, paper, bold=True)
        g.text(x + w - 1 - len(r), y + 3, r, ink, paper, bold=True)
    else:
        g.text(x + 1, y + 1, r + SUIT[s], ink, paper, bold=True)
        g.ch(x + w - 2, y + 2, SUIT[s], ink, paper, bold=True)


def buttons(g: Grid, x: int, y: int, k: Concept) -> None:
    t = k.t
    items = [k.case("Fold"), k.case("Call 4.0"), k.case("Raise")]
    xx = x
    if k.buttons == "fastext":   # teletext: the four coloured keys
        cols = [(t["fold"], "#000000"), (t["call"], "#000000"), (t["bet"], "#000000")]
        for (bg, fg), s in zip(cols, items):
            g.cfill(xx, y, len(s) + 2, 1, bg)
            g.text(xx + 1, y, s, fg, bg, bold=True)
            xx += len(s) + 3
        return
    for i, s in enumerate(items):
        sel = i == 1
        if k.buttons == "pill":
            col = (t.get(["fold", "call", "bet"][i]) or (t["accent"] if sel else t["plate"]))
            fg = t.get(["on_fold", "on_call", "on_raise"][i]) or (t["on_accent"] if sel else t.get("plate_text", t["text"]))
            pill(g, xx, y, len(s) + 4, 1, col)
            g.text(xx + 2, y, s, fg, col, bold=True)
            if sel:
                g.text(xx + 2, y + 1, "▔" * len(s), col)
            xx += len(s) + 5
        elif k.buttons == "rect":
            col = t["accent"] if sel else t["plate"]
            g.cfill(xx, y, len(s) + 2, 1, col)
            g.text(xx + 1, y, s, t["on_accent"] if sel else t.get("plate_text", t["text"]), col, bold=sel)
            xx += len(s) + 3
        elif k.buttons == "bracket":
            if sel:
                g.text(xx, y, f"[ {s} ]", t["on_accent"], t["accent"], bold=True)
            else:
                g.text(xx, y, f"[ {s} ]", t["text"])
            xx += len(s) + 5
        elif k.buttons == "wedge":
            if sel:
                g.ch(xx, y, "◢", t["accent"])
                g.text(xx + 1, y, f" {s} ", t["on_accent"], t["accent"], bold=True)
                g.ch(xx + 3 + len(s), y, "◣", t["accent"])
            else:
                g.text(xx + 2, y, s, t["text"])
            xx += len(s) + 5
        elif k.buttons == "stamp":
            if sel:
                g.text(xx, y, f" {s} ", t["on_accent"], t["accent"], bold=True)
            else:
                g.text(xx + 1, y, s, t["text"])
                g.text(xx + 1, y + 1, "‾" * len(s), t["dim"])
            xx += len(s) + 3
        elif k.buttons == "neon":
            col = t["accent"] if sel else t["dim"]
            g.text(xx, y, f"⟨ {s} ⟩", col if sel else t["text"], bold=sel)
            g.ch(xx, y, "⟨", col)
            g.ch(xx + len(s) + 3, y, "⟩", col)
            xx += len(s) + 5


def sheet(k: Concept) -> Grid:
    t = k.t
    g = Grid(SW, SH, t["page"])
    if k.page:
        for py in range(2 * SH):
            for x in range(SW):
                g.px[py][x] = k.page(x, py)
    # -- table vignette: a big ellipse whose upper arc crosses the slice
    cx, cy, rx, ry = VX + 18, 15.5, 30.0, 12.0
    pcx, pcy = cx + 0.5, (cy + 0.5) * 2
    for py in range(2 * SH):
        for x in range(VX, SW):
            for inset, col in [(k.rim[-1][0] + 1, None), *reversed(k.rim)]:
                ax, ay = rx - inset, ry * 2 - inset
                d = math.hypot((x + 0.5 - pcx) / ax, (py + 0.5 - pcy) / ay)
                if d <= 1:
                    g.pset(x, py, col or k.felt(x, py, d))
                    break
    # contents of the vignette
    g.text(VX + 1, 0, k.case("table"), t["dim"], bold=True)
    pot = "11.5"
    g.text(int(cx) - 5, 6, k.case("pot"), t["dim"])
    g.text(int(cx) - 1, 6, f"{pot} bb", t["accent"], bold=True)
    g.text(int(cx) - 5, 7, k.case("turn · 3 live"), t["dim"])
    plate_w = 19
    ptx = t.get("plate_text", t["text"])
    px0, py0 = VX + 2, 9
    pill(g, px0, py0, plate_w, 2, t["plate"])
    g.text(px0 + 2, py0, "Otto", ptx, t["plate"], bold=True)
    g.text(px0 + 7, py0, "BB", t["plate_dim"], t["plate"])
    g.text(px0 + 2, py0 + 1, "88.0", ptx, t["plate"], bold=True)
    g.text(px0 + 6, py0 + 1, " bb", t["plate_dim"], t["plate"])
    g.text(px0 + plate_w - 6, py0 + 1, k.case("bets"), t["plate_dim"], t["plate"], italic=True)
    bx = px0 + plate_w + 2
    pill(g, bx, py0 + 1, 7, 1, t["plate"])
    g.ch(bx + 1, py0 + 1, k.chip, t["chip"], t["plate"])
    g.text(bx + 3, py0 + 1, "4.0", ptx, t["plate"], bold=True)
    hx = VX + 18
    pill(g, hx, py0 + 3, plate_w - 2, 2, t["accent"])
    g.text(hx + 2, py0 + 3, k.case("You"), t["on_accent"], t["accent"], bold=True)
    g.text(hx + 6, py0 + 3, "BTN ◉", t["on_accent"], t["accent"])
    g.text(hx + 2, py0 + 4, "96.5 bb", t["on_accent"], t["accent"], bold=True)
    folded_x = px0
    g.text(folded_x + 2, py0 + 4, k.case("Pike HJ folded"), t["dim"])
    buttons(g, VX + 2, 15, k)
    g.text(VX + 2, 17, "1 ⅓ 5.1  2 ½ 7.8  3 pot 19.5", t["dim"])
    # -- palette
    g.cfill(0, 0, VX - 1, SH, t["page"])
    g.text(1, 0, k.case("palette"), t["dim"], bold=True)
    for i, (name, col) in enumerate(t.items()):
        if i >= 16:
            break
        col_x, row = (1, 1 + i) if i < 16 else (0, 0)
        g.cfill(col_x, row, 2, 1, col)
        g.text(col_x + 3, row, f"{name:<10}", t["dim"])
        g.text(col_x + 14, row, col, t["text"])
    # -- cards
    cx0 = 25
    g.text(cx0, 0, k.case("cards"), t["dim"], bold=True)
    felt_bg = t["felt"]
    g.cfill(cx0 - 1, 1, 44, 12, felt_bg)
    for i, c in enumerate(["As", "Kh", "Qd", "Tc"]):
        card(g, cx0 + i * 8, 2, 7, 5, c, k)
    card(g, cx0 + 32, 2, 7, 5, None, k, back=True)
    for i, c in enumerate(["Js", "9h"]):
        card(g, cx0 + i * 6, 8, 5, 4, c, k)
    card(g, cx0 + 12, 8, 5, 4, None, k, back=True)
    card(g, cx0 + 18, 8, 5, 4, None, k, back=True)
    card(g, cx0 + 24, 8, 7, 4, None, k, slot=True)
    g.text(cx0 + 32, 9, "on felt", t["dim"], felt_bg)
    g.text(cx0 + 32, 10, f"{ratio(t['text'], t['felt']):.1f}:1", t["text"], felt_bg)
    # log line sample with page-ink suits
    g.text(cx0, 14, k.case("log"), t["dim"], bold=True)
    x = g.text(cx0, 15, "Turn   ", t["dim"], bold=True)
    for c in ["Qd", "Jc", "4s", "9h"]:
        x = g.text(x, 15, c[0] + SUIT[c[1]], t[f"log_{c[1]}"], bold=True) + 1
    g.text(cx0, 16, "Otto   ", t["text"], bold=True)
    g.text(cx0 + 7, 16, "bets 4.0", t["dim"])
    g.text(cx0, 17, "You    ", t["accent"], bold=True)
    g.text(cx0 + 7, 17, "call 4.0", t["text"])
    if k.ornament:
        g.text(cx0 + 20, 17, k.ornament, t["accent"])
    if k.custom:
        k.custom(g, k)
    return g


# ================================================================== concepts
def flat(*cols: Color) -> Callable[[int, int, float], Color]:
    """Gentle radial ramp: centre lighter, rim darker. Two or three close values only."""
    return lambda x, y, d: ramp(list(cols), d, x, y)


def solid(c: Color) -> Callable[[int, int, float], Color]:
    return lambda x, y, d: c


def T(**kw: Color) -> dict[str, Color]:
    return dict(kw)


CONCEPTS: list[Concept] = []

# 1 ---------------------------------------------------------------- Arcade, softened
CONCEPTS.append(Concept(
    "arcade", "Arcade, softened", "Balatro, pinball back-glass, 80s arcade cabinets — with the pixels dialled down",
    [("Mood", "Toy-like, punchy, rewarding. Saturated chips on a deep, quiet felt."),
     ("Colour", "Actions are colour-coded and that code is the brand: red fold, blue call, gold raise. Everything else stays dark and calm."),
     ("Cards", "Cream rectangles (½-cell inset), fat bold ranks. Back: red with a light lattice."),
     ("Table", "Flat felt, no texture; a solid 2-px wood rim. No dithered background."),
     ("Type", "UPPERCASE labels, bold numbers."),
     ("Motion", "Where the 'juice' lives: number count-ups, the chosen button lifts, chips slide to the pot.")],
    T(page="#0b1013", felt="#15463a", felt_lo="#113a30", rim="#3a271e", plate="#0e171b", card="#f3ecdc",
      ink="#1d242c", text="#f6efe0", dim="#a9bdb7", accent="#f2b23e", on_accent="#1a1208", chip="#5aa9ff",
      fold="#b8352a", call="#1c64b0", bet="#f2b23e", on_fold="#fff6e6", on_call="#ffffff", on_raise="#1a1208",
      plate_dim="#a9bdb7", log_s="#f6efe0", log_h="#ff6b5e", log_d="#5aa9ff", log_c="#5fcf8a"),
    {"s": "#1d242c", "h": "#b8352a", "d": "#1c5fae", "c": "#1f6e44"},
    lambda x, y, w, h: "#f3ecdc" if x in (0, w - 1) or y in (0, h - 1) else (
        "#d9574a" if (x + y) % 3 == 0 or (x - y) % 3 == 0 else "#b8352a"),
    flat("#174d3e", "#15463a", "#123e33"), [(0, "#2a1c16"), (1, "#3a271e"), (3, "#0d2c24")],
    upper=True, chip="◉"))

# 2 ---------------------------------------------------------------- Deco salon
CONCEPTS.append(Concept(
    "deco", "Deco salon", "Chrysler Building, Cassandre posters, Erté, 1920s Monte Carlo",
    [("Mood", "Expensive, symmetrical, after-hours. Black lacquer, gold leaf, emerald cloth."),
     ("Colour", "Gold is the only accent and is used as line, never as a big fill except the active decision."),
     ("Cards", "Ivory rectangles. Oxblood hearts, sapphire diamonds. Back: black with stepped gold chevrons."),
     ("Table", "Triple rim — gold / black / dark gold — like a brass inlay. Emerald with a faint radial."),
     ("Type", "Letter-spaced capitals: T I N Y F E L T. Ornament ◆ ━ ◢◣."),
     ("Motion", "Slow and confident: gold line sweeps, fades. No bounce.")],
    T(page="#0b0a08", felt="#0f3b31", felt_lo="#0a2a23", rim="#d9b45e", plate="#16130f", card="#f1e9d4",
      ink="#141210", text="#f2e8cc", dim="#b9ab88", accent="#e0bd66", on_accent="#14110a", chip="#e0bd66",
      plate_dim="#b9ab88", log_s="#f2e8cc", log_h="#e86a5c", log_d="#7d9de8", log_c="#6cc29a"),
    {"s": "#141210", "h": "#8e2424", "d": "#244590", "c": "#1a5e43"},
    lambda x, y, w, h: "#c9a24a" if (y + int(abs(x - (w - 1) / 2))) % 4 == 0 else "#151310",
    flat("#114236", "#0f3b31", "#0c3129"), [(0, "#d9b45e"), (1, "#0b0a08"), (2, "#8a6f35")],
    buttons="wedge", upper=True, chip="◆", ornament="━━◆━━"))

# 3 ---------------------------------------------------------------- Marseille by candlelight
CONCEPTS.append(Concept(
    "marseille", "Marseille by candlelight", "Tarot de Marseille (Conver, 1760); French woodcut cartes à jouer",
    [("Mood", "Old, hand-made, a little occult. Ink and stencil colour on a dark oak table."),
     ("Colour", "The stencil set: vermilion, ochre, Marseille blue, leaf green. Parchment only on cards and plates."),
     ("Cards", "Woodcut: black box outline on parchment, flat ink suits. Back: vermilion/ochre stencil checks."),
     ("Table", "Ochre stencil rim between black ink lines; deep blue cloth."),
     ("Type", "Sentence case, italics for asides, roman numerals for presets (i ii iii). Ornament ✠ ☞ ❦."),
     ("Motion", "Minimal: a card 'stamps' down (appears, 1 frame flash of ochre).")],
    T(page="#14100c", felt="#1b365f", felt_lo="#152c50", rim="#d9a03a", plate="#f4e9cf", card="#f4e9cf", plate_text="#1d1915",
      ink="#1d1915", text="#f4e9cf", dim="#bfae8e", accent="#e8a53c", on_accent="#1d1915", chip="#b8301c",
      plate_dim="#5e4f3a", log_s="#f4e9cf", log_h="#f0664a", log_d="#7fa8e8", log_c="#8cc276"),
    {"s": "#1d1915", "h": "#a52a17", "d": "#1f4f8f", "c": "#2f6a2a"},
    lambda x, y, w, h: "#b8301c" if (x + y) % 2 else "#d9a03a",
    flat("#1d3a68", "#1b365f", "#162e52"), [(0, "#060504"), (1, "#d9a03a"), (3, "#060504")],
    card_mode="box", buttons="bracket", chip="⊙", ornament="✠ ☞ ❦"))

# 4 ---------------------------------------------------------------- Ukiyo-e nocturne
CONCEPTS.append(Concept(
    "ukiyoe", "Ukiyo-e nocturne", "Hiroshige's night prints (Saruwaka-machi by Night, 1856); Prussian blue",
    [("Mood", "Quiet, cool, deliberate. A lantern-lit room at night."),
     ("Colour", "Mostly Prussian blue in 3–4 steps (bokashi), washi white, one vermilion seal."),
     ("Cards", "Washi cream rectangles; sumi ink. Back: indigo kanoko (tie-dye dots)."),
     ("Table", "Single dark-indigo rim, cloth graded rim→centre like a hand-wiped print."),
     ("Type", "lower case, calm; the chosen action is stamped (vermilion block)."),
     ("Motion", "Ink-like: fades and wipes left→right, never bounces.")],
    T(page="#0c1424", felt="#163a5e", felt_lo="#0f2843", rim="#070c16", plate="#f4ecda", card="#f4ecda", plate_text="#1d1915",
      ink="#221e1a", text="#eef0f4", dim="#b6c2d4", accent="#ff7c5c", on_accent="#1a0e0a", chip="#a8301c",
      plate_dim="#6a5e4e", log_s="#eef0f4", log_h="#ff7a5c", log_d="#7fb0ec", log_c="#86c494"),
    {"s": "#221e1a", "h": "#a8301c", "d": "#1a4170", "c": "#2e5a36"},
    lambda x, y, w, h: "#e9e0c9" if (x % 2 == 1 and y % 4 == 1) or (x % 2 == 0 and y % 4 == 3) else "#1f4670",
    flat("#1d4670", "#183c61", "#133252", "#0f2843"), [(0, "#070c16")],
    buttons="stamp", lower=True, chip="◍"))

# 5 ---------------------------------------------------------------- Teletext
CONCEPTS.append(Concept(
    "teletext", "Ceefax", "BBC Ceefax / Teletext (1974–2012): 8 colours, mosaic blocks, Fastext keys",
    [("Mood", "Native to the medium — this is what terminals were born looking like. Cheerful, blunt."),
     ("Colour", "The 8 teletext colours, slightly softened. Blue felt, white text, yellow headlines."),
     ("Cards", "Solid white blocks, no outline (block mode). Back: red/white mosaic."),
     ("Table", "Flat blue, cyan rim. No gradients ever."),
     ("Type", "UPPERCASE headlines in yellow, body in white. Page number in the corner: P42."),
     ("Motion", "Hard cuts only. Maybe a 'page loading' counter between hands.")],
    T(page="#000000", felt="#0a1fb4", felt_lo="#0a1fb4", rim="#10d0d8", plate="#000000", card="#ffffff",
      ink="#000000", text="#ffffff", dim="#d8d8d8", accent="#ffe81a", on_accent="#000000", chip="#ffe81a",
      fold="#ff3b30", call="#22d24a", bet="#ffe81a", plate_dim="#d8d8d8",
      log_s="#ffffff", log_h="#ff5a50", log_d="#4fe0ff", log_c="#3ee86a"),
    {"s": "#000000", "h": "#d4140a", "d": "#0a1fb4", "c": "#087a24"},
    lambda x, y, w, h: "#ff3b30" if (x // 1 + y // 2) % 2 else "#ffffff",
    solid("#0a1fb4"), [(0, "#10d0d8")],
    card_mode="block", buttons="fastext", upper=True, chip="■"))

# 6 ---------------------------------------------------------------- Riverboat saloon
CONCEPTS.append(Concept(
    "saloon", "Riverboat saloon", "Mississippi paddle-steamer card rooms, Victorian Goodall & De La Rue card backs",
    [("Mood", "Warm, smoky, brass and mahogany. Gaslight."),
     ("Colour", "Oxblood baize, mahogany rim with a brass line, ivory cards, navy & gold card backs."),
     ("Cards", "Ivory with a thin dark-brown outline; ornate back: navy damask lattice with gold dots."),
     ("Table", "Mahogany rim + 1-px brass inlay; oxblood cloth, slight centre glow (gaslight)."),
     ("Type", "Sentence case. Ornament ❦ ✦. Amounts in brass."),
     ("Motion", "Warm flicker on the active seat (brass brightens/dims slowly).")],
    T(page="#120a07", felt="#4a141b", felt_lo="#360e14", rim="#5a2a18", plate="#1e130e", card="#f2e6cc",
      ink="#2a1810", text="#f4e8d0", dim="#c2aa8a", accent="#e0b25a", on_accent="#1e130e", chip="#e0b25a",
      plate_dim="#c2aa8a", card_edge="#6a4a30", log_s="#f4e8d0", log_h="#ff7a6a", log_d="#8fb0f0", log_c="#8ccf96"),
    {"s": "#2a1810", "h": "#a3202a", "d": "#24408a", "c": "#2c5e34"},
    lambda x, y, w, h: "#d4a64a" if (x + y) % 4 == 0 and (x - y) % 4 == 0 else (
        "#2f4a86" if (x + y) % 2 == 0 else "#1a2a52"),
    flat("#561820", "#4a141b", "#3a1016"), [(0, "#3d1c10"), (1, "#5a2a18"), (2, "#c79a45"), (3, "#2a120c")],
    card_mode="box", buttons="pill", chip="●", ornament="❦ ✦"))

# 7 ---------------------------------------------------------------- Bauhaus
CONCEPTS.append(Concept(
    "bauhaus", "Bauhaus", "Bauhaus Dessau 1923–33 (Bayer's universal lowercase, Albers), El Lissitzky",
    [("Mood", "Rational, graphic, modern-but-old. Form follows function — great for a trainer."),
     ("Colour", "Black, off-white, and the three primaries. Primaries are flat and big; never gradients."),
     ("Cards", "Off-white rectangles (no rounding). Suits in primaries. Back: a red circle on a blue square."),
     ("Table", "Charcoal, a single thick red rim. Geometry > texture."),
     ("Type", "all lowercase (bayer's 'universal' alphabet). hard rectangles for buttons."),
     ("Motion", "Mechanical: sliding panels, snap, no easing.")],
    T(page="#121212", felt="#1f1f1f", felt_lo="#1b1b1b", rim="#d4322c", plate="#ece6d8", card="#ece6d8", plate_text="#1d1915",
      ink="#121212", text="#ece6d8", dim="#aaa59a", accent="#f2c230", on_accent="#121212", chip="#1f4fb4",
      plate_dim="#55524c", log_s="#ece6d8", log_h="#ff5a4e", log_d="#6f9cff", log_c="#f2c230"),
    {"s": "#121212", "h": "#b8221a", "d": "#1f4fb4", "c": "#121212"},
    lambda x, y, w, h: "#d4322c" if math.hypot(x - (w - 1) / 2, (y - (h - 1) / 2) / 2) < 1.7 else "#1f4fb4",
    solid("#1f1f1f"), [(0, "#d4322c"), (2, "#121212")],
    card_mode="block", buttons="rect", lower=True, chip="■"))

# 8 ---------------------------------------------------------------- Neon noir
CONCEPTS.append(Concept(
    "neon", "Neon noir", "Fremont Street neon, Blade Runner (1982), Miami Vice title cards",
    [("Mood", "Late night, rain, signs humming. Darkness does most of the work."),
     ("Colour", "Near-black violet; light is only ever coloured line: pink, cyan, amber."),
     ("Cards", "Dark faces with a rounded outline glowing in the suit's colour (box-drawing = neon tube)."),
     ("Table", "No cloth colour to speak of; the rim is a pink tube with a dim outer glow."),
     ("Type", "lower case, wide gaps. Buttons are ⟨ outlined ⟩, the chosen one lit."),
     ("Motion", "Flicker on change, slow hum (glow brightness oscillates 2 steps).")],
    T(page="#07060b", felt="#120d1d", felt_lo="#0d0a16", rim="#ff4fa3", plate="#141022", card="#14101f",
      ink="#f2eaff", text="#f2eaff", dim="#b3a6d0", accent="#ff4fa3", on_accent="#07060b", chip="#3ee8ff",
      plate_dim="#b3a6d0", log_s="#f2eaff", log_h="#ff6fb4", log_d="#3ee8ff", log_c="#9dff7a"),
    {"s": "#e8e2ff", "h": "#ff5aa8", "d": "#3ee8ff", "c": "#9dff7a"},
    lambda x, y, w, h: "#3ee8ff" if (x + y) % 3 == 0 and 0 < x < w - 1 else "#14101f",
    solid("#120d1d"), [(0, "#3a1030"), (1, "#ff4fa3"), (2, "#3a1030")],
    card_mode="neon", buttons="neon", lower=True, chip="◉"))

# 9 ---------------------------------------------------------------- Roguelike / Qud
CONCEPTS.append(Concept(
    "qud", "Salt-dune roguelike", "Caves of Qud, Dwarf Fortress, Brogue — glyph-first terminal games",
    [("Mood", "Weird, earthy, readable at a glance. A game that's proud to be text."),
     ("Colour", "Desaturated teal-greens and sand with a few sharp hues (ochre, rust, viridian)."),
     ("Cards", "Single-line box outline, sand-coloured face. Back: CP437-style dither shade."),
     ("Table", "Viridian cloth, rust rim; texture from sparse glyph-like specks."),
     ("Type", "Sentence case; status words in colour (red 'folded', ochre 'all-in')."),
     ("Motion", "Turn-based feel: discrete steps, a short glyph 'sparkle' on wins.")],
    T(page="#0e1716", felt="#16403c", felt_lo="#123532", rim="#a64a2e", plate="#0b1312", card="#dccfae",
      ink="#1a1612", text="#e8e0c8", dim="#a3b8ae", accent="#e0c043", on_accent="#1a1612", chip="#e0c043",
      plate_dim="#a3b8ae", card_edge="#5a5040", log_s="#e8e0c8", log_h="#ff7055", log_d="#6fc8e8", log_c="#8fd47a"),
    {"s": "#1a1612", "h": "#9c2c18", "d": "#1d5a78", "c": "#2c6030"},
    lambda x, y, w, h: "#5a7a70" if (x + y) % 2 else "#2a3a36",
    lambda x, y, d: "#1d4c47" if noise(x, y, 4) < 0.05 else "#16403c",
    [(0, "#6a2e1c"), (1, "#a64a2e")],
    card_mode="box", buttons="bracket", chip="☼"))

# 10 --------------------------------------------------------------- Lapis & tile
CONCEPTS.append(Concept(
    "lapis", "Lapis & tile", "Iznik tilework, Isfahan mosaics, Persian miniatures (lapis, turquoise, gold)",
    [("Mood", "Jewel-toned, intricate at the edges, calm in the middle."),
     ("Colour", "Lapis cloth, turquoise rim with a gold line, coral-red and cobalt ink on ivory."),
     ("Cards", "Ivory rectangles. Back: 8-point-star tile in cobalt/turquoise."),
     ("Table", "Ornament lives on the rim and card backs only; the cloth stays plain lapis."),
     ("Type", "Sentence case; ✦ ⁘ as separators."),
     ("Motion", "Tiles 'fill in' outward from the centre on big wins.")],
    T(page="#0a0f1c", felt="#18356e", felt_lo="#132a58", rim="#2fa3a0", plate="#101833", card="#f3ead6",
      ink="#16203a", text="#f3ead6", dim="#a9b6d6", accent="#e6be5a", on_accent="#16130a", chip="#3cc8c2",
      plate_dim="#a9b6d6", log_s="#f3ead6", log_h="#ff7a62", log_d="#7fa8ff", log_c="#5fd8c8"),
    {"s": "#16203a", "h": "#b8382a", "d": "#1f48a8", "c": "#0f6a64"},
    lambda x, y, w, h: "#3cc8c2" if (abs((x % 4) - 1.5) + abs((y % 4) - 1.5)) < 1.2 else (
        "#e6be5a" if x % 4 == 0 and y % 4 == 0 else "#1a3a8a"),
    flat("#1b3a78", "#18356e", "#142d5e"), [(0, "#e6be5a"), (1, "#2fa3a0"), (3, "#0d1d40")],
    buttons="pill", chip="✦", ornament="✦ ⁘ ✦"))


# 11 --------------------------------------------------------------- Constructivist
def _soviet_back(x: int, y: int, w: int, h: int) -> Color:
    d = x - (y * 2) * 0.9
    return "#ece0c4" if abs(d - 1) < 0.8 else ("#d42a1e" if d > 1 else "#16120f")


CONCEPTS.append(Concept(
    "soviet", "Constructivist", "Rodchenko, El Lissitzky ('Beat the Whites with the Red Wedge', 1919), Stenberg brothers",
    [("Mood", "Urgent, graphic, propagandistic — every screen is a poster. Great energy for 'your decision'."),
     ("Colour", "Three colours only: red, black, cream (+ one grey for secondary text). Two-colour deck: red/black."),
     ("Cards", "Square cream blocks, no outline, heavy black ranks. Back: a red wedge cutting black with a cream diagonal."),
     ("Table", "Warm black cloth, thick red rim. Diagonals > curves: wedges ◢◣ on every label."),
     ("Type", "UPPERCASE, condensed, black-on-red for the active choice. ▲ as the chip."),
     ("Motion", "Things slam in on a diagonal; the chosen button snaps into a wedge.")],
    T(page="#16120f", felt="#211b17", felt_lo="#1a1512", rim="#d42a1e", plate="#2a221d", card="#ece0c4",
      ink="#16120f", text="#ece0c4", dim="#b0a48c", accent="#ef4a36", on_accent="#16120f", chip="#ef4a36",
      plate_dim="#b0a48c", log_s="#ece0c4", log_h="#ff5c48", log_d="#ff5c48", log_c="#ece0c4"),
    {"s": "#16120f", "h": "#b81f18", "d": "#b81f18", "c": "#16120f"},
    _soviet_back, solid("#211b17"), [(0, "#16120f"), (1, "#d42a1e"), (4, "#16120f")],
    card_mode="block", buttons="wedge", upper=True, chip="▲", ornament="◢◣ ◢◣"))


# 12 --------------------------------------------------------------- The Back Room Ledger (pasted spec)
L_FELT, L_STRIPE, L_IVORY, L_INK, L_OX, L_BRASS, L_PENCIL = (
    "#14251d", "#1b3127", "#e9e1cc", "#1c1a17", "#8c2f2b", "#c9a44c", "#7d8a7f")
STAMP_FONT = {"P": ["110", "101", "110", "100", "100"], "A": ["010", "101", "111", "101", "101"],
              "I": ["111", "010", "010", "010", "111"], "D": ["110", "101", "101", "101", "110"]}


def _ledger(g: Grid, k: Concept) -> None:
    """Follows the pasted spec literally: 6 colours, no rounding, brass only on pot + actor, bookkeeping numbers."""
    # table slice: no oval, felt is the page
    g.cfill(VX, 1, SW - VX, SH - 1, L_FELT)
    def seat(x: int, y: int, name: str, stack: str, act: str, live: bool, acting: bool, dealer: bool = False) -> None:
        if live:
            g.text(x, y, "▚▞ ▚▞", L_OX, L_INK)
        nm = name + (" ◆D" if dealer else "")
        g.text(x, y + 1, nm, L_BRASS if acting else (L_IVORY if live else L_PENCIL), bold=live)
        g.text(x + 12 - len(stack), y + 2, stack, L_IVORY if live else L_PENCIL)
        g.text(x, y + 3, act, L_PENCIL)
    seat(VX + 2, 2, "Otto", "8,800", "bet 400", True, True)
    seat(VX + 17, 2, "Mira", "9,950", "fold", False, False, dealer=True)
    seat(VX + 2 + 30 - 12, 2, "", "", "", False, False)
    g.text(VX + 2, 8, "pot " + "·" * 17 + " ", L_PENCIL)
    g.text(VX + 24, 8, "1,150", L_BRASS, bold=True)
    for i in range(SW - VX - 4):
        g.ch(VX + 2 + i, 10, "─", L_PENCIL)
    # stamp sample (full-screen at showdown in the real thing)
    sx, sy = VX + 4, 11
    g.text(sx - 1, sy, "┏" + "━" * 17 + "┓", L_OX)
    g.text(sx - 1, sy + 4, "┗" + "━" * 17 + "┛", L_OX)
    for j in (1, 2, 3):
        g.ch(sx - 1, sy + j, "┃", L_OX)
        g.ch(sx + 17, sy + j, "┃", L_OX)
    xx = sx + 1
    for ch in "PAID":
        for j, row in enumerate(STAMP_FONT[ch]):
            for i, v in enumerate(row):
                if v == "1":
                    g.pset(xx + i, 2 * (sy + 1) + j, L_OX)
        xx += 4
    g.text(sx + 20, sy + 1, "VOID", L_OX, L_IVORY, bold=True)
    g.text(sx + 20, sy + 3, "HOUSE", L_OX, L_IVORY, bold=True)
    # buttons: ivory only for the chosen one (brass is spent)
    for (x, s_, sel) in [(VX + 2, "fold", False), (VX + 9, "call 400", True), (VX + 20, "raise", False)]:
        g.text(x, 16, f" {s_} ", L_INK if sel else L_IVORY, L_IVORY if sel else None, bold=sel)
    g.text(VX + 2, 17, "1 ⅓ 510   2 ½ 780   3 pot 1,950", L_PENCIL)
    # ledger with green-bar stripes replaces the log sample
    lx, lw = 24, 45
    g.cfill(lx, 13, lw, 5, L_FELT)
    g.text(lx, 13, " HAND  WHO     ENTRY          AMOUNT       NET", L_PENCIL)
    rows = [("42", "Rook", "call", "400", "", False), ("42", "You", "call", "400", "", False),
            ("41", "You", "won at river", "2,450", "2,450", False), ("40", "You", "fold to 3bet", "300", "(300)", True)]
    for j, (h_, who, e, amt, net, loss) in enumerate(rows):
        bg = L_STRIPE if j % 2 == 0 else L_FELT
        g.cfill(lx, 14 + j, lw, 1, bg)
        g.text(lx + 1, 14 + j, f"{h_:>4}  {who:<7} {e:<13}", L_IVORY, bg)
        g.text(lx + 36 - len(amt), 14 + j, amt, L_IVORY, bg)
        g.text(lx + 45 - len(net) - (0 if loss else 1), 14 + j, net, L_OX if loss else L_IVORY, bg)


CONCEPTS.append(Concept(
    "ledger", "The Back Room Ledger", "Your pasted brief: a 1970s card room after hours, every hand logged on green-bar paper",
    [("Mood", "Smoky, procedural, a little sinister — the house is watching and writing it down."),
     ("Colour", "Strict six: felt, ivory, ink, oxblood, brass, pencil (+ felt stripe). Brass appears in ≤ 2 places: the pot and whoever acts."),
     ("Cards", "Solid ivory blocks, no outline, no rounding; red suits in oxblood. Back: oxblood ▚▞ tile on ink."),
     ("Table", "No oval and almost no borders: the felt is the page, one thin ─ rule. 3 seats top, 1 each side, you bottom."),
     ("Type", "Bookkeeping: right-aligned, comma thousands, losses as oxblood (300), leader dots: pot ····· 1,150."),
     ("Motion", "One big moment: an oxblood block-letter stamp (PAID / VOID / HOUSE) drops at showdown.")],
    T(page=L_FELT, felt=L_FELT, felt_lo=L_STRIPE, rim=L_FELT, plate=L_FELT, card=L_IVORY, ink=L_INK, text=L_IVORY,
      dim=L_PENCIL, accent=L_BRASS, on_accent=L_INK, chip=L_IVORY, oxblood=L_OX, plate_dim=L_PENCIL,
      back_fg=L_OX, back_bg=L_INK, log_s=L_IVORY, log_h=L_IVORY, log_d=L_IVORY, log_c=L_IVORY),
    {"s": L_INK, "h": L_OX, "d": L_OX, "c": L_INK},
    lambda x, y, w, h: L_OX, solid(L_FELT), [(0, L_FELT)],
    card_mode="block", buttons="rect", lower=True, back_glyph="▚▞", custom=_ledger))

# ================================================================== round 2: the rest of the list
# 13 --------------------------------------------------------------- Urushi lacquer
CONCEPTS.append(Concept(
    "lacquer", "Urushi lacquer", "Japanese lacquerware: black urushi, shu cinnabar, maki-e gold sprinkle (Edo period)",
    [("Mood", "Polished, silent, very high contrast. A lacquer box under a single lamp."),
     ("Colour", "Three materials: black lacquer, cinnabar, gold. Two-colour deck (cinnabar / black)."),
     ("Cards", "Ivory rectangles. Back: cinnabar with a scatter of gold flecks (maki-e)."),
     ("Table", "Black lacquer cloth with rare gold specks; cinnabar rim with a gold inlay line."),
     ("Type", "Sentence case, generous spacing; gold only for amounts that matter."),
     ("Motion", "Slow gleam: a single highlight sweeps along the rim when it's your turn.")],
    T(page="#0c0908", felt="#170e0b", felt_lo="#120b09", rim="#b5321f", plate="#1c1310", card="#efe6d2",
      ink="#120c0a", text="#efe6d2", dim="#b4a68c", accent="#d9b45a", on_accent="#120c0a", chip="#d9b45a",
      plate_dim="#b4a68c", log_s="#efe6d2", log_h="#f0664c", log_d="#f0664c", log_c="#efe6d2"),
    {"s": "#120c0a", "h": "#a52a1a", "d": "#a52a1a", "c": "#120c0a"},
    lambda x, y, w, h: "#d9b45a" if noise(x, y, 21) < 0.16 else "#a52a1a",
    lambda x, y, d: "#6a5424" if d > 0.8 and noise(x, y, 5) < 0.04 else "#170e0b",
    [(0, "#7a2214"), (1, "#b5321f"), (3, "#d9b45a"), (4, "#0c0908")],
    buttons="rect", chip="●"))

# 14 --------------------------------------------------------------- Googie
CONCEPTS.append(Concept(
    "googie", "Googie Vegas", "1950s Las Vegas signage (Stardust, Moulin Rouge), Googie diners, Eames-era colour",
    [("Mood", "Optimistic, atomic-age, a little kitsch. Neon starbursts over a desert night."),
     ("Colour", "Teal cloth, salmon rim, mustard accent on charcoal — the mid-century trio."),
     ("Cards", "Cream rectangles; back: mustard with a starburst."),
     ("Table", "Teal with a salmon rim and a thin mustard boomerang line."),
     ("Type", "UPPERCASE, playful; ✦ as the chip and separator."),
     ("Motion", "Sign-like chasing lights along the rim on a win.")],
    T(page="#17191b", felt="#1a4e50", felt_lo="#154244", rim="#e8836b", plate="#202427", card="#f4ead6",
      ink="#17191b", text="#f4ead6", dim="#c2cbc7", accent="#f0b545", on_accent="#17191b", chip="#f0b545",
      plate_dim="#c2cbc7", log_s="#f4ead6", log_h="#ff8a74", log_d="#6fc6d8", log_c="#9ad08a"),
    {"s": "#17191b", "h": "#b8392f", "d": "#1f6680", "c": "#2f6230"},
    lambda x, y, w, h: "#fff0c0" if (abs(x - (w - 1) / 2) < 0.6 or abs(y - (h - 1) / 2) < 0.6 or
                                     abs(abs(x - (w - 1) / 2) - abs(y - (h - 1) / 2) / 1.0) < 0.6) else "#e0a33a",
    flat("#1d5658", "#1a4e50", "#164446"), [(0, "#e8836b"), (2, "#f0b545"), (3, "#0e2c2d")],
    buttons="pill", upper=True, chip="✦", ornament="✦ · ✦"))

# 15 --------------------------------------------------------------- Illuminated manuscript
CONCEPTS.append(Concept(
    "manuscript", "Illuminated", "Book of Kells, Très Riches Heures (1416): ultramarine, gold leaf, vermilion rubrics",
    [("Mood", "Precious, scholarly — a book you study from. Suits a trainer."),
     ("Colour", "Ultramarine cloth, gold leaf, vermilion rubric red, verdigris; vellum only on cards & plates."),
     ("Cards", "Vellum rectangles with an ink outline. Back: ultramarine with a gold diaper (diamond grid)."),
     ("Table", "Gold leaf rim with a vermilion hairline, like a page border."),
     ("Type", "Rubrics: headings in vermilion, body in ink-cream. Ornament ❧ ✠."),
     ("Motion", "Gold 'illuminates' — letters fill with gold one by one on the hand result.")],
    T(page="#14110d", felt="#1c2c6e", felt_lo="#17245a", rim="#d4a640", plate="#efe3c6", card="#efe3c6",
      plate_text="#1e1812", ink="#1e1812", text="#efe3c6", dim="#bfb08e", accent="#e8b84a", on_accent="#1e1812",
      chip="#a82a18", plate_dim="#5e5038", card_edge="#1e1812",
      log_s="#efe3c6", log_h="#f06a50", log_d="#8fa4f0", log_c="#7ccaa6"),
    {"s": "#1e1812", "h": "#a82a18", "d": "#2a3f9a", "c": "#2a6248"},
    lambda x, y, w, h: "#d4a640" if (x + y) % 3 == 0 and (x - y) % 3 == 0 else "#22357e",
    flat("#1f3178", "#1c2c6e", "#182662"), [(0, "#d4a640"), (1, "#b8321f"), (2, "#d4a640"), (3, "#0e1638")],
    card_mode="box", buttons="bracket", chip="●", ornament="❧ ✠ ❧"))

# 16 --------------------------------------------------------------- Swiss
CONCEPTS.append(Concept(
    "swiss", "Swiss grid", "International Typographic Style: Müller-Brockmann, Neue Grafik (1958–65)",
    [("Mood", "Objective, precise, confident. Today's UI, taken seriously."),
     ("Colour", "Black, white, greys and one red. That's all."),
     ("Cards", "White rectangles, no outline, black/red two-colour. Back: solid red with one white bar."),
     ("Table", "No oval, no rim: a flat dark field on a strict column grid; alignment is the decoration."),
     ("Type", "lowercase labels, huge numbers (pixel numerals for the pot only), flush-left everything."),
     ("Motion", "Almost none: instant state changes, numbers tick.")],
    T(page="#111111", felt="#1b1b1b", felt_lo="#171717", rim="#1b1b1b", plate="#222222", card="#f2f2f2",
      ink="#111111", text="#f2f2f2", dim="#a8a8a8", accent="#ff4136", on_accent="#111111", chip="#ff4136",
      plate_dim="#a8a8a8", log_s="#f2f2f2", log_h="#ff5a4e", log_d="#ff5a4e", log_c="#f2f2f2"),
    {"s": "#111111", "h": "#d41f14", "d": "#d41f14", "c": "#111111"},
    lambda x, y, w, h: "#f2f2f2" if y == h // 2 else "#d41f14",
    solid("#1b1b1b"), [(0, "#1b1b1b")],
    card_mode="block", buttons="rect", lower=True, chip="■"))

# 17 --------------------------------------------------------------- Pocket handheld
CONCEPTS.append(Concept(
    "dmg", "Pocket handheld", "Nintendo Game Boy DMG-01 (1989): four shades of green, nothing else",
    [("Mood", "Nostalgic, cosy, all-in on the limit. The strictest palette there is."),
     ("Colour", "Exactly 4 shades. No red: suits are told apart by shape only (a real test of the 4-colour habit)."),
     ("Cards", "Lightest shade, rectangles; ink in the darkest. Back: checker of the two middle shades."),
     ("Table", "Text is only legible on the darkest/lightest shades, so the cloth is the darkest and the table is drawn by its rim. Everything is a pixel; it's the one place the pixel look is the point."),
     ("Type", "UPPERCASE, pixel numerals."),
     ("Motion", "Choppy 4-frame animations; screen 'flash' by inverting the palette on a big win.")],
    T(page="#0f380f", felt="#0f380f", felt_lo="#0f380f", rim="#8bac0f", plate="#0f380f", card="#9bbc0f",
      ink="#0f380f", text="#9bbc0f", dim="#8bac0f", accent="#9bbc0f", on_accent="#0f380f", chip="#9bbc0f",
      plate_dim="#8bac0f", log_s="#9bbc0f", log_h="#9bbc0f", log_d="#9bbc0f", log_c="#9bbc0f"),
    {"s": "#0f380f", "h": "#0f380f", "d": "#0f380f", "c": "#0f380f"},
    lambda x, y, w, h: "#8bac0f" if (x + y) % 2 else "#306230",
    solid("#0f380f"), [(0, "#306230"), (1, "#8bac0f"), (2, "#306230"), (3, "#0f380f")],
    buttons="rect", upper=True, chip="●"))

# 18 --------------------------------------------------------------- Rider-Waite
CONCEPTS.append(Concept(
    "rws", "Rider–Waite", "Pamela Colman Smith's tarot (1909): heavy black line, saturated yellow, art-nouveau frames",
    [("Mood", "Storybook, symbolic, bold. Every card a little stage."),
     ("Colour", "Cadmium yellow, sky-blue cloth, red, leaf green; heavy black line holds it together."),
     ("Cards", "Cream with a HEAVY black outline (┏━┓). Back: yellow sun-rays."),
     ("Table", "Deep blue cloth framed by a yellow band between black lines."),
     ("Type", "Title Case, like card captions: 'The Pot', 'The Turn'."),
     ("Motion", "Cards turn (2-frame flip) rather than appear.")],
    T(page="#14110c", felt="#1f4c8a", felt_lo="#1a4176", rim="#f0c430", plate="#f2e8cf", card="#f2e8cf",
      plate_text="#14110c", ink="#14110c", text="#f2e8cf", dim="#ddd0ac", accent="#f0c430", on_accent="#14110c",
      chip="#b8261c", plate_dim="#5e5036", card_edge="#14110c",
      log_s="#f2e8cf", log_h="#ff6a52", log_d="#7fb2ff", log_c="#8ed07c"),
    {"s": "#14110c", "h": "#b8261c", "d": "#1f4c8a", "c": "#2f6424"},
    lambda x, y, w, h: "#14110c" if int(math.degrees(math.atan2(y - h + 0.5, x - (w - 1) / 2)) / 24) % 2 else "#f0c430",
    flat("#2153950", "#1f4c8a", "#1a4176") if False else flat("#22538f", "#1f4c8a", "#1a4176"),
    [(0, "#14110c"), (1, "#f0c430"), (3, "#14110c")],
    card_mode="heavy", buttons="bracket", chip="●"))

# 19 --------------------------------------------------------------- Ledger x Constructivist
CONCEPTS.append(Concept(
    "redledger", "Red ledger", "The Back Room Ledger, with a constructivist red wedge for the decision",
    [("Mood", "The ledger's procedure + a poster's urgency: calm everywhere except your choice."),
     ("Colour", "Ledger felt/ivory/ink/pencil; brass replaced by poster red, used only as a FILL (red text on felt can't be read)."),
     ("Cards", "Ivory blocks, oxblood-red suits; back: red ▚▞ tile on ink."),
     ("Table", "No oval; felt page, one rule. Wedges ◢◣ only on the active decision."),
     ("Type", "Bookkeeping numbers; uppercase only on the wedge."),
     ("Motion", "The wedge slams in from the left when it's your turn; stamps at showdown.")],
    T(page="#14251d", felt="#14251d", felt_lo="#1b3127", rim="#14251d", plate="#1b3127", card="#e9e1cc",
      ink="#1c1a17", text="#e9e1cc", dim="#8f9c91", accent="#e9e1cc", on_accent="#1c1a17", chip="#e9e1cc",
      plate_dim="#8f9c91", back_fg="#c8321f", back_bg="#1c1a17",
      log_s="#e9e1cc", log_h="#e9e1cc", log_d="#e9e1cc", log_c="#e9e1cc"),
    {"s": "#1c1a17", "h": "#a8281b", "d": "#a8281b", "c": "#1c1a17"},
    lambda x, y, w, h: "#c8321f", solid("#14251d"), [(0, "#14251d")],
    card_mode="block", buttons="wedge", upper=True, back_glyph="▚▞", chip="●"))


# ------------------------------------------------------------------ page
PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>tinyfelt v4 — design languages</title><style>
:root{{color-scheme:dark}}
body{{margin:0;background:#09090a;color:#d9d3c7;font:15px/1.55 -apple-system,'Segoe UI',Helvetica,Arial,sans-serif}}
main{{max-width:1180px;margin:0 auto;padding:48px 24px 96px}}
h1{{font-weight:600;font-size:30px;margin:0 0 6px}} h2{{font-size:24px;margin:0}}
.lead{{color:#9a948a;max-width:800px}}
nav a{{color:#c9c2b4;margin-right:14px;text-decoration:none;border-bottom:1px solid #444}}
section{{margin-top:64px;padding-top:24px;border-top:1px solid #222}}
.tag{{color:#9a948a;font-size:14px;margin:2px 0 14px}}
.lang{{display:grid;grid-template-columns:90px 1fr;gap:2px 14px;max-width:900px;font-size:14px;margin:0 0 16px}}
.lang b{{color:#8a847a;font-weight:600;font-size:12px;text-transform:uppercase;letter-spacing:.08em;padding-top:2px}}
.term{{display:inline-block;border-radius:8px;overflow:hidden;box-shadow:0 0 0 1px #ffffff14,0 14px 40px #0008;max-width:100%}}
.scroll{{overflow-x:auto}}
pre{{margin:0;font:13px/16px 'Cascadia Mono','DejaVu Sans Mono',Menlo,Consolas,monospace;font-variant-ligatures:none;white-space:pre}}
code{{background:#1b1a18;padding:1px 6px;border-radius:4px}}
.ok{{color:#8fd48a}} .warn{{color:#f0b060}}
ul.more li{{margin:4px 0}}
</style></head><body><main>
<h1>tinyfelt v4 — design languages</h1>
<p class="lead">Nineteen concepts, each as a compact sheet: palette tokens → cards (face + back, two sizes) → a slice of
table → a log line. Dark only. Every text cell is checked against what it actually sits on; the number after
each title is the worst text contrast in the sheet (≥ 4.5 is the readable-text bar). Real terminal preview:
<code>cat design/v4/&lt;key&gt;.ans</code> (needs ~106 columns).</p>
{cascade}
<nav>{nav}</nav>
{sections}
<section><h2>More to mine (not drawn yet)</h2><ul class="more">
<li><b>Japanese lacquerware (urushi / maki-e)</b> — black & cinnabar with gold sprinkle; very high contrast, tiny gold specks as texture.</li>
<li><b>Soviet constructivist posters (Rodchenko)</b> — red/black/cream, diagonals; diagonal pill caps ◢◣ for every label.</li>
<li><b>Mid-century Vegas / Googie</b> — teal, salmon, mustard on charcoal; starbursts ✦ as the chip.</li>
<li><b>Illuminated manuscripts</b> — vellum cards, blackletter-ish drop-cap for the pot, gold + ultramarine.</li>
<li><b>Swiss / International style</b> — today's UI taken seriously: grid, one red, huge numbers (pixel font).</li>
<li><b>Game Boy / PICO-8</b> — fixed 4- or 16-colour palettes; a strict palette is a whole design language by itself.</li>
<li><b>Tarot RWS (Pamela Colman Smith, 1909)</b> — saturated yellow skies, heavy black linework, art-nouveau borders.</li>
</ul></section>
</main></body></html>"""


CASCADE = """<section><h2>How a design language fits together</h2>
<p class="lead">Each decision is made inside the limits of the one before it. Make them in this order and the result
holds together; skip ahead (choose hues before you know your value ladder, as v3 did) and you get pretty swatches with
unreadable text.</p>
<ol class="more">
<li><b>Story, in one sentence.</b> Who is at this table, where, when? <i>"A 1970s back room where the house writes
everything down."</i> Everything below is checked against it: does this choice belong in that room?</li>
<li><b>Source medium.</b> What was the real thing <i>made of</i>? Woodcut = black line + flat fill; neon = coloured line on
black; teletext = solid blocks; ledger = ruled paper and numbers. The medium hands you your
<b>primitives</b>: line or fill, rounded or square, texture or none. That's the step where the terminal becomes an advantage.</li>
<li><b>Value ladder (light/dark only, no hue yet).</b> Page → felt → plate → card, plus three text tiers
(text ≥ 7:1, dim ≥ 4.5:1, faint = decoration only). This is what makes it legible; it was v3's mistake.</li>
<li><b>Palette = neutrals from the material + one accent with a job.</b> Neutrals come from the story (baize, ivory,
ink). The accent means one thing — "a decision lives here" — and gets a <b>budget</b> (the ledger: ≤ 2 places).
Then the semantic colours that are required: suits, win / loss.</li>
<li><b>Attention hierarchy.</b> Rank what matters per moment: your decision → pot → board → your cards → opponents → log.
Contrast and the accent follow that ranking; nothing low on the list may be louder than something above it.</li>
<li><b>Components from the primitives.</b> Card face, card back, rim, seat plate, chip, button — each built only from step 2's
primitives with step 4's colours. If one needs something new, either it doesn't belong or the medium was wrong.</li>
<li><b>Voice.</b> Case, spacing, number format (bb decimals vs bookkeeping 1,150), the words themselves (fold / "VOID"),
ornaments. Cheap to change, but it's where most of the personality reads.</li>
<li><b>Texture &amp; ornament budget.</b> Where pattern is allowed (card backs, rims, splash) and where it is banned
(anything with text on it).</li>
<li><b>Motion.</b> The same story, over time: Arcade bounces, Deco sweeps, Ukiyo-e wipes, Ledger stamps.</li>
<li><b>Write it down as rules + tokens.</b> theme.py tokens, plus an audit (contrast, accent count) so the language can't drift.</li>
</ol>
<p class="tag">Taste, mostly, is <b>restraint inside a well-chosen limit</b>: few colours, one accent, one kind of edge,
one big moment. Every sheet below lists its choices in this order.</p></section>"""


def main() -> None:
    secs, nav = [], []
    for k in CONCEPTS:
        g = sheet(k)
        (ROOT / f"{k.key}.ans").write_text(g.to_ans())
        worst, bad, n = audit(g)
        cls = "ok" if worst >= 4.5 else "warn"
        lang = "".join(f"<b>{html.escape(a)}</b><span>{html.escape(r)}</span>" for a, r in k.language)
        nav.append(f'<a href="#{k.key}">{html.escape(k.name)}</a>')
        secs.append(f'<section id="{k.key}"><h2>{html.escape(k.name)} <span class="{cls}" style="font-size:14px">'
                    f'min contrast {worst:.1f}:1</span></h2><div class="tag">{html.escape(k.lineage)}</div>'
                    f'<div class="lang">{lang}</div>'
                    f'<div class="scroll"><div class="term"><pre>{g.to_html()}</pre></div></div>'
                    f'<p class="tag"><code>cat design/v4/{k.key}.ans</code></p></section>')
        print(f"{k.key:10} min {worst:4.1f}  below4.5 {bad}/{n}")
    (ROOT / "index.html").write_text(PAGE.format(cascade=CASCADE, nav="".join(nav), sections="\n".join(secs)))


if __name__ == "__main__":
    main()
