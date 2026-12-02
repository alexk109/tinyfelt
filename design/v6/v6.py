"""v6: Ledger v2 (bigger cards, folded seats keep their shape), a quick look at the seven newer concepts,
and two playable win moments.

    uv run python design/v6/v6.py              -> design/v6/index.html + *.ans
    uv run python design/v6/v6.py play vegas   -> plays the +122 count-up in this terminal
    uv run python design/v6/v6.py play stamp   -> plays the PAID stamp
"""
from __future__ import annotations

import html
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "v3"))
sys.path.insert(0, str(ROOT.parent / "v4"))
from gen import SUIT, Grid, mix  # noqa: E402
import sheets  # noqa: E402

W, H = 120, 36
FELT, STRIPE, IVORY, INK, OX, BRASS, PENCIL = "#14251d", "#1b3127", "#e9e1cc", "#1c1a17", "#8c2f2b", "#c9a44c", "#8f9c91"


# ================================================================== Ledger v2
def big_card(g: Grid, x: int, y: int, c: str, w: int = 9, h: int = 7) -> None:
    g.cfill(x, y, w, h, IVORY)
    r, s = ("10" if c[0] == "T" else c[0]), c[1]
    ink = OX if s in "hd" else INK
    g.text(x + 1, y, r + SUIT[s], ink, IVORY, bold=True)
    g.ch(x + w // 2, y + h // 2, SUIT[s], ink, IVORY, bold=True)
    g.text(x + w - 1 - len(r) - 1, y + h - 1, r + SUIT[s], ink, IVORY, bold=True)


def mini_back(g: Grid, x: int, y: int, live: bool) -> None:
    """4x3 face-down card. Folded seats keep their cards as 'mucked' ghosts in the stripe colour."""
    for j in range(3):
        for i in range(4):
            if live:
                g.ch(x + i, y + j, "▚▞"[(i + j) % 2], OX, INK)
            else:
                g.cfill(x + i, y + j, 1, 1, STRIPE)


def seat(g: Grid, x: int, y: int, name: str, stack: str, act: str, live: bool, acting: bool = False) -> None:
    mini_back(g, x, y, live)
    mini_back(g, x + 5, y, live)
    g.text(x, y + 3, name, BRASS if acting else (IVORY if live else PENCIL), bold=live)
    g.text(x + 14 - len(stack), y + 4, stack, IVORY if live else PENCIL)
    g.text(x, y + 5, act, PENCIL, italic=not live)


def ledger_v2() -> Grid:
    g = Grid(W, H, FELT)
    g.text(3, 0, "tinyfelt", IVORY, bold=True)
    g.text(13, 0, "the back room · hand 42", PENCIL)
    g.text(W - 22, 0, "session", PENCIL)
    g.text(W - 8, 0, "1,250", IVORY, bold=True)
    seat(g, 22, 2, "Otto  BB", "8,950", "bet 400", True)
    seat(g, 53, 2, "Lune  UTG", "10,000", "folded", False)
    seat(g, 84, 2, "Pike  HJ", "10,000", "folded", False)
    seat(g, 4, 10, "Mira  SB", "9,950", "folded", False)
    seat(g, W - 18, 10, "Rook  CO", "8,950", "call 400", True)
    bx = 33
    for i, c in enumerate(["Qd", "Jc", "4s", "9h", None]):
        if c:
            big_card(g, bx + i * 11, 9, c)
        else:   # empty river: a stripe-coloured slot, same size, so the row never 'jumps'
            g.cfill(bx + i * 11, 9, 9, 7, STRIPE)
    pot = "pot " + "·" * 26 + " "
    g.text(39, 17, pot, PENCIL)
    g.text(39 + len(pot), 17, "1,600", BRASS, bold=True)
    big_card(g, 49, 19, "As")
    big_card(g, 60, 19, "Kh")
    g.text(71, 19, "You  BTN ◆D", BRASS, bold=True)
    g.text(71, 20, "9,650", IVORY)
    g.text(71, 21, "to call 400", PENCIL)
    x = 40
    for s, sel in [("fold", False), ("call 400", True), ("raise", False)]:
        g.text(x, 27, f" {s} ", INK if sel else IVORY, IVORY if sel else None, bold=sel)
        x += len(s) + 5
    g.text(40, 28, "1 ⅓ 930   2 ½ 1,400   3 pot 2,400   4 all-in 9,650", PENCIL)
    for i in range(3, W - 3):
        g.ch(i, 29, "─", PENCIL)
    g.text(3, 30, f"{'HAND':>5}  {'STREET':<7} {'WHO':<6} {'ENTRY':<18} {'AMOUNT':>8}  {'POT':>7}  {'NET':>8}", PENCIL)
    rows = [("42", "flop", "—", "checked through", "", "800", ""), ("42", "turn", "Otto", "bet", "400", "1,200", ""),
            ("42", "turn", "Rook", "call", "400", "1,600", ""), ("41", "", "You", "won at showdown", "", "4,900", "2,450")]
    for j, (hn, st, who, e, a, p, n) in enumerate(rows):
        bg = STRIPE if j % 2 == 0 else FELT
        g.cfill(2, 31 + j, W - 4, 1, bg)
        g.text(3, 31 + j, f"{hn:>5}  {st:<7} {who:<6} {e:<18} {a:>8}  {p:>7}  {n:>8}", IVORY, bg)
    g.text(3, 35, "f fold  c call  r raise  ↑↓ ledger  h history  ? help", PENCIL)
    return g


# ================================================================== quick look at the seven newer concepts
QUICK = ["lacquer", "googie", "manuscript", "swiss", "dmg", "rws", "redledger"]
MOOD = {"lacquer": "black lacquer, cinnabar, gold flecks — silent & polished",
        "googie": "50s Vegas: teal, salmon, mustard, starbursts",
        "manuscript": "ultramarine + gold leaf + vermilion rubrics",
        "swiss": "black/white/one red, grid, huge numbers",
        "dmg": "4 shades of green, nothing else",
        "rws": "1909 tarot: heavy black line, yellow, sky blue",
        "redledger": "the Ledger, with a red wedge for your decision"}


def thumb(k: sheets.Concept) -> Grid:
    t = k.t
    g = Grid(110, 7, t["page"])
    g.text(1, 1, k.name, t["text"], bold=True)
    import textwrap
    for j, line in enumerate(textwrap.wrap(MOOD[k.key], 30)[:2]):
        g.text(1, 2 + j, line, t["dim"])
    for i, (_, c) in enumerate(list(t.items())[:9]):   # palette dots
        g.cfill(1 + i * 3, 5, 2, 1, c)
    g.cfill(32, 0, 34, 7, t["felt"])
    sheets.card(g, 33, 1, 7, 5, "As", k)
    sheets.card(g, 41, 1, 7, 5, "Kh", k)
    sheets.card(g, 49, 1, 7, 5, "Qd", k)
    sheets.card(g, 57, 1, 7, 5, None, k, back=True)
    g.text(68, 1, k.case("pot"), t["dim"])
    g.text(72, 1, "11.5 bb", t["accent"] if sheets.ratio(t["accent"], t["page"]) >= 4.5 else t["text"], bold=True)
    sheets.buttons(g, 68, 3, k)
    return g


# ================================================================== win moments
F57 = {
    "0": ["01110", "10001", "10001", "10001", "10001", "10001", "01110"],
    "1": ["00100", "01100", "00100", "00100", "00100", "00100", "01110"],
    "2": ["01110", "10001", "00001", "00110", "01000", "10000", "11111"],
    "3": ["11110", "00001", "00001", "01110", "00001", "00001", "11110"],
    "4": ["00010", "00110", "01010", "10010", "11111", "00010", "00010"],
    "5": ["11111", "10000", "11110", "00001", "00001", "10001", "01110"],
    "6": ["00110", "01000", "10000", "11110", "10001", "10001", "01110"],
    "7": ["11111", "00001", "00010", "00100", "01000", "01000", "01000"],
    "8": ["01110", "10001", "10001", "01110", "10001", "10001", "01110"],
    "9": ["01110", "10001", "10001", "01111", "00001", "00010", "01100"],
    "+": ["00000", "00100", "00100", "11111", "00100", "00100", "00000"],
    "P": ["11110", "10001", "10001", "11110", "10000", "10000", "10000"],
    "A": ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
    "I": ["11111", "00100", "00100", "00100", "00100", "00100", "11111"],
    "D": ["11110", "10001", "10001", "10001", "10001", "10001", "11110"],
}
AW, AH = 64, 15


def big_text(g: Grid, cx: int, py: int, s: str, col: str, scale_x: int = 1, scale_y: int = 1) -> None:
    w = sum(5 * scale_x + scale_x for _ in s) - scale_x
    x = cx - w // 2
    for ch in s:
        for j, row in enumerate(F57[ch]):
            for i, v in enumerate(row):
                if v == "1":
                    for k in range(scale_x):
                        for m in range(scale_y):
                            g.pset(x + i * scale_x + k, py + j * scale_y + m, col)
        x += 6 * scale_x


def vegas_frame(f: int, n_frames: int, amount: int = 122) -> Grid:
    """Marquee of chasing bulbs + a count-up with ease-out, a 1-px pop when it lands, then 'settles'."""
    g = Grid(AW, AH, FELT)
    x0, y0, x1, y1 = 4, 1, AW - 5, AH - 2
    ring = [(x, y0) for x in range(x0, x1 + 1, 2)] + [(x1, y) for y in range(y0 + 1, y1)] + \
           [(x, y1) for x in range(x1, x0 - 1, -2)] + [(x0, y) for y in range(y1 - 1, y0, -1)]
    g.cfill(x0 + 1, y0 + 1, x1 - x0 - 1, y1 - y0 - 1, INK)
    count_end = int(n_frames * 0.6)
    landed = f >= count_end
    for i, (x, y) in enumerate(ring):
        lit = ((i - f) % 3 == 0) if not landed else (f // 3) % 2 == 0 or i % 2 == 0
        g.ch(x, y, "●", BRASS if lit else STRIPE)
    t = min(1.0, f / count_end)
    val = round(amount * (1 - (1 - t) ** 3))
    pop = 1 if count_end <= f < count_end + 3 else 0
    big_text(g, AW // 2, 8 - pop, f"+{val}", BRASS if landed else IVORY, scale_x=1)
    cap = "you win the pot" if landed else "counting…"
    g.text(AW // 2 - len(cap) // 2, AH - 4, cap, IVORY if landed else PENCIL, INK)
    if landed:
        g.text(AW // 2 - 8, 2, "◆  W I N N E R  ◆", BRASS, INK, bold=True)
    return g


SIMPLE_FRAMES = 54   # ~1.8 s at 30 fps


def simple_frame(f: int, amount: int = 122, fg: str = IVORY, shadow: str = INK, bg: str = FELT) -> Grid:
    """The quiet one: count up with ease-out (0.6 s), one 1-px pop when it lands, hold, fade into the felt.
    Big 5x7 numerals at 2x, with a hard 1-px drop shadow down-right. Nothing else on screen changes."""
    g = Grid(AW, AH, bg)
    count, pop, hold = 18, 3, 36
    t = min(1.0, f / count)
    val = round(amount * (1 - (1 - t) ** 3))
    lift = 1 if count <= f < count + pop else 0
    fade = max(0.0, (f - hold) / (SIMPLE_FRAMES - hold))
    col, sh = mix(fg, bg, fade), mix(shadow, bg, fade)
    py = AH - 7 - lift          # pixel row (2 per cell): vertically centred
    big_text(g, AW // 2 + 1, py + 1, f"+{val}", sh, scale_x=2, scale_y=2)   # shadow first, offset 1 px
    big_text(g, AW // 2, py, f"+{val}", col, scale_x=2, scale_y=2)
    return g


def stamp_frame(f: int) -> Grid:
    """PAID: slams in oversized, overshoots, 1-frame shake, settles; ink 'bleeds' slightly darker after."""
    g = Grid(AW, AH, FELT)
    for j in range(2, AH - 2, 3):
        g.text(6, j, "─" * (AW - 12), STRIPE)
    sizes = [(AW - 2, AH), (AW - 4, AH - 1), (56, 11), (54, 10), (54, 10)]
    sw, sh = sizes[min(f, len(sizes) - 1)]
    dx = [0, 0, 0, 1, -1][f] if f < 5 else 0
    sx, sy = (AW - sw) // 2 + dx, (AH - sh) // 2
    if f >= 2:
        g.cfill(sx, sy, sw, sh, IVORY)
    col = OX if f < 8 else "#7a2723"
    bg = IVORY if f >= 2 else None
    g.text(sx, sy, "┏" + "━" * (sw - 2) + "┓", col, bg)
    g.text(sx, sy + sh - 1, "┗" + "━" * (sw - 2) + "┛", col, bg)
    for j in range(1, sh - 1):
        g.ch(sx, sy + j, "┃", col, bg)
        g.ch(sx + sw - 1, sy + j, "┃", col, bg)
    if f >= 2:
        big_text(g, AW // 2 + dx, 2 * sy + 4, "PAID", col, scale_x=2)
        cap = "hand 42 · +1,600 · river 2♣"
        g.text(AW // 2 - len(cap) // 2, sy + sh - 3, cap, INK, IVORY)
    return g


def play(kind: str) -> None:
    if kind == "simple":
        frames, fps = [simple_frame(i) for i in range(SIMPLE_FRAMES)], 30
    elif kind == "vegas":
        frames, fps = [vegas_frame(i, 48) for i in range(60)], 30
    else:
        frames, fps = [stamp_frame(i) for i in range(24)], 18
    out = sys.stdout
    out.write("\x1b[?25l\x1b[2J")
    try:
        for _ in range(2):
            for g in frames:
                out.write("\x1b[H" + g.to_ans())
                out.flush()
                time.sleep(1 / fps)
            time.sleep(0.8)
    finally:
        out.write("\x1b[0m\x1b[?25h\n")


# ================================================================== page
CSS = sheets.PAGE.split("<style>")[1].split("</style>")[0].replace("{{", "{").replace("}}", "}")


def term(g: Grid) -> str:
    return f'<div class="scroll"><div class="term"><pre>{g.to_html()}</pre></div></div>'


def main() -> None:
    by_key = {k.key: k for k in sheets.CONCEPTS}
    p = [f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>tinyfelt v6</title><style>{CSS}"
         ".row{display:flex;gap:14px;flex-wrap:wrap;align-items:flex-start}</style></head><body><main>",
         "<h1>tinyfelt v6</h1><p class='lead'>Ledger v2 · a quick look at the seven newer ideas · two win moments "
         "you can play. Still live: Arcade, Ukiyo-e (moon back), Ledger. Deco retired.</p>"]
    g = ledger_v2()
    (ROOT / "ledger.ans").write_text(g.to_ans())
    p.append("<section><h2>Ledger v2</h2><p class='tag'>Board & hole cards 9×7 (were 7×5); opponents' cards 4×3. "
             "Folded seats keep their two cards as stripe-coloured 'mucked' ghosts, and the empty river is a "
             "stripe slot — nothing disappears, so the table keeps its shape. <code>cat design/v6/ledger.ans</code></p>"
             + term(g) + "</section>")
    p.append("<section><h2>Quick look: the seven newer ideas</h2><p class='tag'>One strip each: mood, palette, cards + back, "
             "pot, buttons. Full sheets in v4.</p>")
    for key in QUICK:
        p.append(term(thumb(by_key[key])))
    p.append("</section>")
    p.append("<section><h2>Win moments</h2><p class='tag'>Motion can't be judged from stills — play them: "
             "<code>uv run python design/v6/v6.py play simple</code> · <code>… play stamp</code></p>"
             "<h3>+122, simple: counts up (ease-out, 0.6 s) → 1-px pop on landing → hold → fades into the felt. "
             "Hard 1-px drop shadow.</h3>"
             "<div class='row'>" + "".join(term(simple_frame(f)) for f in (6, 19, 30, 48)) + "</div>"
             "<h3>PAID stamp: oversized → slams → overshoot shake → settles</h3>"
             "<div class='row'>" + "".join(term(stamp_frame(f)) for f in (0, 2, 3, 9)) + "</div></section>")
    p.append("</main></body></html>")
    (ROOT / "index.html").write_text("\n".join(p))
    print("wrote", ROOT / "index.html")


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "play":
        play(sys.argv[2])
    else:
        main()
