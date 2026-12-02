"""Procedural dithered JOKER logos for a terminal poker trainer.
Run: uv run --no-project --with pillow --with numpy python -I gen.py
Outputs variant_{1,2,3}.json, png/*.png (debug), preview.html in this directory.
"""
import numpy as np, math, json, os, html
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
import sys
# Palette is parametric: pass a JSON file path or inline JSON as argv[1] to override any key.
PALETTE = dict(charcoal='#1b1a18', panel='#24221f', bone='#e6dfd2', dim='#77716a', ember='#e0794d', sage='#9bb0a2', page='#141311', edge='#2c2a26')
if len(sys.argv) > 1:
    a = sys.argv[1]
    PALETTE.update(json.load(open(a)) if os.path.exists(a) else json.loads(a))
CHAR, PANEL, BONE, DIM, EMBER, SAGE = (PALETTE[k] for k in ('charcoal', 'panel', 'bone', 'dim', 'ember', 'sage'))

def rgb(h): return tuple(int(h[i:i+2], 16) for i in (1, 3, 5))
def hexc(c): return '#%02x%02x%02x' % tuple(int(round(v)) for v in c)

# ---------------------------------------------------------------- canvas
class Cv:
    def __init__(s, W, H, SS=4):
        s.W, s.H, s.SS = W, H, SS
        s.w, s.h = W * SS, H * SS
        z = lambda: np.zeros((s.h, s.w))
        s.L, s.A, s.D, s.S, s.Pn = z(), z(), z(), z(), z()   # lum, ember, dim/sage, silhouette, panel
    def m(s, fn):
        im = Image.new('L', (s.w, s.h), 0); fn(ImageDraw.Draw(im))
        return np.asarray(im, dtype=float) / 255
    def paint(s, m, val, ember=False, dim=False, sil=False):
        s.L = s.L * (1 - m) + val * m
        s.A = s.A * (1 - m) + (1.0 if ember else 0.0) * m
        s.D = s.D * (1 - m) + (1.0 if dim else 0.0) * m
        if sil: s.S = np.maximum(s.S, m)
    def down(s, a):
        im = Image.fromarray(np.clip(a * 255, 0, 255).astype(np.uint8))
        return np.asarray(im.resize((s.W, s.H), Image.BOX), dtype=float) / 255

def bez(p0, p1, p2, p3, t):
    mt = 1 - t
    return tuple(mt**3*a + 3*mt*mt*t*b + 3*mt*t*t*c + t**3*d for a, b, c, d in zip(p0, p1, p2, p3))

def ribbon(p, w0, w1, n=30):
    L, R = [], []
    for i in range(n + 1):
        t = i / n
        x, y = bez(*p, t)
        x2, y2 = bez(*p, min(1, t + 0.01)); x1, y1 = bez(*p, max(0, t - 0.01))
        dx, dy = x2 - x1, y2 - y1; l = math.hypot(dx, dy) or 1
        nx, ny = -dy / l, dx / l; w = w0 + (w1 - w0) * t
        L.append((x + nx * w, y + ny * w)); R.append((x - nx * w, y - ny * w))
    return L + R[::-1]

# ---------------------------------------------------------------- the joker
def joker(cv, cx, cy, S, st):
    SS = cv.SS
    P = lambda x, y: ((cx + x * S) * SS, (cy + y * S) * SS)
    PL = lambda pts: [P(*p) for p in pts]
    rimv, rw = st['rimv'], st['rim']
    k, hx = st.get('k', 1.0), st.get('hx', 1.0)
    hy = lambda y: y if y > -0.62 else -0.62 + (y + 0.62) * k
    LIGHT, MID, DARK, EM = st['light'], st['mid'], 0.02, st['ember_val']
    fine = S >= 14
    mw = st.get('mw', 0.47)

    def shape(pts, fill, ember=False, stripe=None, rimw=None):
        pp = PL(pts); r = rw if rimw is None else rimw
        outer = cv.m(lambda d: (d.polygon(pp, fill=255), d.line(pp + [pp[0]], fill=255, width=max(1, int(r * 2 * SS)), joint='curve')))
        inner = cv.m(lambda d: d.polygon(pp, fill=255))
        cv.paint(outer, rimv, sil=True)
        cv.paint(inner, fill, ember=ember)
        if stripe is not None:
            stp = 0.2 * S * SS
            sm = cv.m(lambda d: [d.line([(i * stp - cv.h, 0), (i * stp, cv.h)], fill=255, width=max(1, int(0.07 * S * SS))) for i in range(-2, int(cv.w / stp) + cv.h // int(stp) + 4)])
            cv.paint(sm * inner, stripe)
        return inner

    def circle(x, y, r, fill, ember=False, rim=True):
        a, b = P(x - r, y - r), P(x + r, y + r)
        if rim:
            m0 = cv.m(lambda d: d.ellipse([a[0] - rw*SS, a[1] - rw*SS, b[0] + rw*SS, b[1] + rw*SS], fill=255))
            cv.paint(m0, rimv, sil=True)
        m1 = cv.m(lambda d: d.ellipse([*a, *b], fill=255))
        cv.paint(m1, fill, ember=ember)

    # collar
    if st.get('collar', True):
        n = 7; w = 1.9 / n
        for i in range(n):
            x0 = -0.95 + i * w
            shape([(x0, 0.52), (x0 + w, 0.52), (x0 + w / 2, 0.98)], LIGHT if i % 2 == 0 else MID)

    # horns
    horns = [
        (-1, [(-0.42, -0.60), (-0.62, -1.30), (-1.05, -1.15), (-1.15, -0.72)], LIGHT, None),
        (+1, [(0.42, -0.60), (0.62, -1.30), (1.05, -1.15), (1.15, -0.72)], MID, None),
        (+1, [(0.0, -0.68), (-0.10, -1.10), (0.10, -1.30), (0.0, -1.58)], LIGHT, st['stripe']),
    ]
    tips = []
    for sx, p, fill, stripe in horns:
        pts = [((q[0] * hx if abs(q[0]) > 0.05 else q[0]), hy(q[1])) for q in p]
        shape(ribbon(pts, 0.17, 0.035), fill, stripe=stripe)
        tips.append(pts[3])
    # face
    yy, xx = np.mgrid[0:cv.h, 0:cv.w]
    fx = (xx / SS - cx) / S; fy = (yy / SS - cy) / S
    rr = np.sqrt((fx / 0.52) ** 2 + ((fy - 0.10) / 0.62) ** 2)
    shade = LIGHT - st.get('shade', 0.30) * np.clip(rr, 0, 1.1) ** 3 - 0.10 * np.clip(fx / 0.52, 0, 1)
    a, b = P(-0.52, -0.52), P(0.52, 0.72)
    ob = cv.m(lambda d: d.ellipse([a[0] - rw*SS, a[1] - rw*SS, b[0] + rw*SS, b[1] + rw*SS], fill=255))
    cv.paint(ob, rimv, sil=True)
    cv.paint(cv.m(lambda d: d.ellipse([*a, *b], fill=255)), shade)
    # hat band with diamonds
    xs = np.linspace(-0.62, 0.62, 30)
    top = [(x, -0.68 + 0.09 * (1 - (x / 0.62) ** 2)) for x in xs]
    bot = [(x, y + 0.19) for x, y in top]
    shape(top + bot[::-1], LIGHT)
    if fine:
        for i in range(-4, 5):
            x = i * 0.135; y = -0.68 + 0.09 * (1 - (x / 0.62) ** 2) + 0.095
            cv.paint(cv.m(lambda d: d.polygon(PL([(x - .06, y), (x, y - .075), (x + .06, y), (x, y + .075)]), fill=255)), DARK if i % 2 == 0 else MID)
    else:
        for i in (-2, 0, 2):
            x = i * 0.2; y = -0.68 + 0.09 * (1 - (x / 0.62) ** 2) + 0.095
            cv.paint(cv.m(lambda d: d.polygon(PL([(x - .1, y), (x, y - .09), (x + .1, y), (x, y + .09)]), fill=255)), DARK)
    # eyes: dark slanted patches, ember pupils
    sl = st.get('slant', 0.0)
    for sx in (-1, 1):
        pts = [(sx * 0.07, 0.0 + sl), (sx * 0.26, -0.21 - sl), (sx * 0.50, -0.17 - sl * 0.5), (sx * 0.41, -0.02), (sx * 0.22, 0.07)]
        cv.paint(cv.m(lambda d: d.polygon(PL(pts), fill=255)), DARK)
        pr = 0.075
        a, b = P(sx * 0.29 - pr, -0.09 - pr * 1.3), P(sx * 0.29 + pr, -0.09 + pr * 1.3)
        cv.paint(cv.m(lambda d: d.ellipse([*a, *b], fill=255)), EM, ember=True)
        if fine:  # glint
            a, b = P(sx * 0.31 - .02, -0.13 - .02), P(sx * 0.31 + .02, -0.13 + .02)
            cv.paint(cv.m(lambda d: d.ellipse([*a, *b], fill=255)), LIGHT)
        # brow
        bw = max(1, int((0.075 if fine else 0.11) * S * SS))
        cv.paint(cv.m(lambda d: d.line([P(sx * 0.05, -0.30 - sl), P(sx * 0.28, -0.40 - sl), P(sx * 0.52, -0.32 - sl)], fill=255, width=bw)), DARK)
    if fine:  # nose + cheeks
        cv.paint(cv.m(lambda d: d.line([P(-.07, .16), P(0, .21), P(.07, .16)], fill=255, width=max(1, int(.03 * S * SS)))), DARK)
        for sx in (-1, 1):
            cv.paint(cv.m(lambda d: d.line([P(sx * mw, .26), P(sx * (mw + .07), .19), P(sx * (mw + .09), .11)], fill=255, width=max(1, int(.035 * S * SS)))), DARK)
    # grin
    xs = np.linspace(-mw, mw, 48)
    yu = [(x, .26 + .10 * (1 - (x / mw) ** 2)) for x in xs]
    yl = [(x, .26 + .37 * (1 - (x / mw) ** 2) ** .8) for x in xs]
    mpts = PL(yu + yl[::-1])
    mm = cv.m(lambda d: d.polygon(mpts, fill=255))
    mo = cv.m(lambda d: (d.polygon(mpts, fill=255), d.line(mpts + [mpts[0]], fill=255, width=max(1, int(rw * 2 * SS)), joint='curve')))
    cv.paint(mo, DARK)
    # tongue / glow
    a, b = P(-.26 * mw / .44, .57 - .11), P(.26 * mw / .44, .57 + .11)
    cv.paint(cv.m(lambda d: d.ellipse([*a, *b], fill=255)) * mm, EM, ember=True)
    # teeth
    td = 0.12 if fine else 0.14
    tpoly = PL(yu + [(x, y + td) for x, y in yu][::-1])
    tm = cv.m(lambda d: d.polygon(tpoly, fill=255)) * mm
    cv.paint(tm, LIGHT)
    if fine:
        for i in range(-3, 4):
            x = i * mw / 3.6 * 0.82
            cv.paint(cv.m(lambda d: d.line([P(x, .25), P(x, .55)], fill=255, width=max(1, int(.016 * S * SS)))) * tm, DARK)
    # bells (on top of all)
    br = 0.15 if fine else 0.2
    for (x, y) in tips:
        circle(x, y, br, EM, ember=True)
        if fine:
            circle(x - .05, y - .05, .035, st['hi'], rim=False)
            cv.paint(cv.m(lambda d: d.line([P(x - .09, y + .05), P(x + .09, y + .05)], fill=255, width=max(1, int(.02 * S * SS)))), DARK)


def icon(cv, st):
    """Bold simplified mark drawn in a 24x16 design grid, scaled to canvas."""
    sc = cv.W / 24.0; SS = cv.SS
    P = lambda x, y: (x * sc * SS, y * sc * SS)
    rimv, LIGHT, MID, DARK, EM = st['rimv'], st['light'], st['mid'], 0.02, st['ember_val']
    def line(pts, w, val, ember=False):
        pp = [P(*p) for p in pts]; wd = max(1, int(w * sc * SS))
        m = cv.m(lambda d: [d.line(pp, fill=255, width=wd, joint='curve')] + [d.ellipse([q[0]-wd/2, q[1]-wd/2, q[0]+wd/2, q[1]+wd/2], fill=255) for q in pp])
        cv.paint(m, val, ember=ember)
    def poly(pts, val, ember=False):
        pp = [P(*p) for p in pts]; cv.paint(cv.m(lambda d: d.polygon(pp, fill=255)), val, ember=ember)
    def ell(cx, cy, rx, ry, val, ember=False):
        a, b = P(cx - rx, cy - ry), P(cx + rx, cy + ry); cv.paint(cv.m(lambda d: d.ellipse([*a, *b], fill=255)), val, ember=ember)
    # horns: rim pass (thicker) then fill
    for sx in (-1, 1):
        pts = [(12 + sx * 3.2, 6.6), (12 + sx * 6.2, 2.4), (12 + sx * 8.6, 2.6), (12 + sx * 10.2, 5.0)]
        line(pts, 3.7, rimv); line(pts, 2.5, LIGHT if sx < 0 else MID)
    line([(12, 6.6), (12, 2.2)], 3.4, rimv); line([(12, 6.6), (12, 2.2)], 2.3, LIGHT)
    # face
    ell(12, 11.2, 5.4, 4.7, rimv); ell(12, 11.2, 4.6, 3.9, LIGHT)
    # band
    poly([(5.2, 6.0), (18.8, 6.0), (18.0, 8.2), (6.0, 8.2)], rimv); poly([(5.9, 6.5), (18.1, 6.5), (17.6, 7.7), (6.4, 7.7)], LIGHT)
    for x in (8, 12, 16): poly([(x - .8, 7.1), (x, 6.4), (x + .8, 7.1), (x, 7.8)], DARK)
    # bells
    for (x, y, r) in [(12, 1.7, 1.6), (1.8 if False else 12 - 10.2, 5.6, 1.7), (12 + 10.2, 5.6, 1.7)]:
        ell(x, y, r + .35, r + .35, rimv); ell(x, y, r, r, EM, ember=True)
    # eyes
    for sx in (-1, 1):
        poly([(12 + sx * 1.3, 9.9), (12 + sx * 4.0, 9.0), (12 + sx * 4.1, 10.7), (12 + sx * 2.0, 11.0)], DARK)
        ell(12 + sx * 2.9, 10.1, .6, .6, EM, ember=True)
    # grin
    poly([(8.0, 12.7), (16.0, 12.7), (14.9, 14.5), (12, 15.2), (9.1, 14.5)], DARK)
    poly([(9.0, 12.7), (15.0, 12.7), (14.7, 13.3), (9.3, 13.3)], LIGHT)

# ---------------------------------------------------------------- dithering
def levels(L, lo, hi, g=1.0): return np.clip((L - lo) / (hi - lo), 0, 1) ** g

def error_diffuse(d, kind='atkinson'):
    h, w = d.shape; a = d.copy().tolist(); out = np.zeros((h, w), bool)
    if kind == 'atkinson':
        taps = [(1, 0), (2, 0), (-1, 1), (0, 1), (1, 1), (0, 2)]; wt = [1 / 8] * 6
    else:
        taps = [(1, 0), (-1, 1), (0, 1), (1, 1)]; wt = [7 / 16, 3 / 16, 5 / 16, 1 / 16]
    for y in range(h):
        for x in range(w):
            o = a[y][x]; n = 1.0 if o >= 0.5 else 0.0
            out[y, x] = n > 0; e = o - n
            for (dx, dy), ww in zip(taps, wt):
                xx, yy = x + dx, y + dy
                if 0 <= xx < w and 0 <= yy < h: a[yy][xx] += e * ww
    return out

def bayer(n):
    m = np.array([[0]])
    while m.shape[0] < n:
        m = np.block([[4 * m, 4 * m + 2], [4 * m + 3, 4 * m + 1]])
    return (m + 0.5) / (n * n)

BITS = {(0, 0): 1, (0, 1): 2, (0, 2): 4, (1, 0): 8, (1, 1): 16, (1, 2): 32, (0, 3): 64, (1, 3): 128}

def to_braille(on, A, D, panel, cols, rows, fg_base, dim_col, bg_in, bg_out):
    cells = []
    for r in range(rows):
        row = []
        for c in range(cols):
            bits = 0; ne = nd = ns = 0
            for (dx, dy), b in BITS.items():
                y, x = r * 4 + dy, c * 2 + dx
                if on[y, x]:
                    bits |= b; ns += 1; ne += A[y, x] > .5; nd += D[y, x] > .5
            pm = panel[r*4:r*4+4, c*2:c*2+2].mean() > .5
            bg = bg_in if pm else bg_out
            fg = EMBER if ns and ne / ns > .5 else (dim_col if ns and nd / ns > .5 else fg_base)
            row.append([chr(0x2800 + bits) if bits else ' ', fg, bg])
        cells.append(row)
    return cells

def to_halfblock(L, A, cols, rows, ramp, bay):
    stops = [s for s, _ in ramp]; cols_rgb = [rgb(c) for _, c in ramp]
    def pix(x, y):
        v = L[y, x]; t = bay[y % bay.shape[0], x % bay.shape[1]]
        if A[y, x] > .5:
            return EMBER if (v < .97 and (v > .5 or t < v * 1.6)) else BONE
        i = max(0, min(len(stops) - 2, np.searchsorted(stops, v) - 1))
        f = (v - stops[i]) / (stops[i + 1] - stops[i])
        return ramp[i + 1][1] if f > t else ramp[i][1]
    cells = []
    for r in range(rows):
        row = []
        for c in range(cols):
            top, bot = pix(c, 2 * r), pix(c, 2 * r + 1)
            row.append(['▀' if top != bot else ' ', top, bot] if top != bot else [' ', top, bot])
        cells.append(row)
    return cells

# ---------------------------------------------------------------- variants
def v1(large):
    # braille + Atkinson, bone on charcoal, card frame
    if large:
        W, H, cols, rows = 120, 112, 60, 28
        cv = Cv(W, H); cx, cy, S = 60, 63, 31
        rr = lambda d, box, rad, col, w: d.rounded_rectangle(box, radius=rad, outline=255, width=w)
        x0, x1, y0, y1 = 20, 99, 1, 110
        S_ = cv.SS
        card = cv.m(lambda d: d.rounded_rectangle([x0*S_, y0*S_, x1*S_, y1*S_], radius=9*S_, fill=255))
        cv.Pn = card
        # outside texture: dim gradient
        xs = np.arange(cv.w) / S_
        grad = np.clip(1 - np.abs(xs - 60) / 60, 0, 1)[None, :] * np.ones((cv.h, 1))
        cv.L = (0.30 * (1 - grad) ** 2) * (1 - card)
        cv.D = (1 - card)
        cv.paint(card, 0.0, dim=False)
        cv.paint(cv.m(lambda d: d.rounded_rectangle([x0*S_, y0*S_, x1*S_, y1*S_], radius=9*S_, outline=255, width=int(1.6*S_))), 1.0)
        inner = cv.m(lambda d: d.rounded_rectangle([(x0+4)*S_, (y0+4)*S_, (x1-4)*S_, (y1-4)*S_], radius=6*S_, outline=255, width=int(.9*S_)))
        cv.paint(inner, 0.8, dim=True)
        st = dict(rimv=1.0, rim=0.9, light=0.93, mid=0.36, stripe=0.4, ember_val=0.85, hi=1.0, k=0.92, hx=0.84, shade=0.32)
        joker(cv, cx, cy, S, st)
        # corner diamonds + bottom pip row
        for (px, py) in [(30, 13), (89, 13), (30, 98), (89, 98)]:
            cv.paint(cv.m(lambda d: d.polygon([((px-3)*S_, py*S_), (px*S_, (py-4)*S_), ((px+3)*S_, py*S_), (px*S_, (py+4)*S_)], fill=255)), 0.9)
        cv.paint(cv.m(lambda d: d.polygon([(57*S_, 103*S_), (60*S_, 99*S_), (63*S_, 103*S_), (60*S_, 107*S_)], fill=255)), 0.9, ember=True)
        L = cv.down(cv.L)
    else:
        W, H, cols, rows = 24, 16, 12, 4
        cv = Cv(W, H, 8); st = dict(rimv=0.0, light=0.95, mid=0.7, ember_val=0.9)
        icon(cv, st); L = cv.down(cv.L)
    A, D, Pn = cv.down(cv.A), cv.down(cv.D), cv.down(cv.Pn)
    dens = levels(L, 0.06, 0.95, 1.0)
    on = error_diffuse(dens, 'atkinson') if large else dens > 0.45
    if not large: Pn = np.zeros_like(Pn)
    return to_braille(on, A, D, Pn, cols, rows, BONE, DIM, PANEL, CHAR)

def v2(large):
    # half-block truecolor + Bayer 8x8, poster close-up with sunburst
    bay = bayer(8)
    ramp = [(0.0, CHAR), (0.22, PANEL), (0.5, DIM), (1.0, BONE)]
    if large:
        W, H, cols, rows = 60, 56, 60, 28
        cv = Cv(W, H, 6); S_ = cv.SS
        cx, cy, S = 30, 33, 24
        yy, xx = np.mgrid[0:cv.h, 0:cv.w]
        fx = xx / S_ - cx; fy = yy / S_ - (cy - 6)
        ang = np.arctan2(fy, fx); rad = np.hypot(fx, fy)
        rays = (np.sin(ang * 12) > 0).astype(float)
        cv.L = (0.07 + 0.19 * rays) * np.clip(1.25 - rad / 42, 0.1, 1) + 0.0
        # dim ring / vignette frame
        fr = cv.m(lambda d: d.rectangle([1*S_, 1*S_, (W-2)*S_, (H-2)*S_], outline=255, width=int(.8*S_)))
        cv.paint(fr, 0.5)
        st = dict(rimv=1.0, rim=0.7, light=0.95, mid=0.34, stripe=0.38, ember_val=0.85, hi=1.0, k=0.6, hx=0.82, shade=0.12, slant=0.03)
        joker(cv, cx, cy, S, st)
    else:
        W, H, cols, rows = 12, 8, 12, 4
        cv = Cv(W, H, 12)
        st = dict(rimv=0.0, light=0.95, mid=0.7, ember_val=0.9)
        icon(cv, st)
    L = cv.down(cv.L); A = cv.down(cv.A)
    L = levels(L, 0.0, 1.0, 1.0)
    return to_halfblock(L, A, cols, rows, ramp, bay)

def v3(large):
    # inverse: ink on bone card, Floyd-Steinberg braille, sage pips
    if large:
        W, H, cols, rows = 120, 112, 60, 28
        cv = Cv(W, H); S_ = cv.SS
        x0, x1, y0, y1 = 22, 97, 1, 110
        card = cv.m(lambda d: d.rounded_rectangle([x0*S_, y0*S_, x1*S_, y1*S_], radius=8*S_, fill=255))
        cv.Pn = card
        cv.L = np.ones((cv.h, cv.w))
        # harlequin lattice
        lat = cv.m(lambda d: [d.line([(i*14*S_, 0), (i*14*S_ + cv.h, cv.h)], fill=255, width=int(.8*S_)) or d.line([(i*14*S_, 0), (i*14*S_ - cv.h, cv.h)], fill=255, width=int(.8*S_)) for i in range(-10, 20)])
        cv.L = 1 - 0.30 * lat
        cv.paint(cv.m(lambda d: d.rounded_rectangle([x0*S_, y0*S_, x1*S_, y1*S_], radius=8*S_, outline=255, width=int(2*S_))), 0.0)
        cv.paint(cv.m(lambda d: d.rounded_rectangle([(x0+5)*S_, (y0+5)*S_, (x1-5)*S_, (y1-5)*S_], radius=4*S_, outline=255, width=int(.9*S_))), 0.0)
        st = dict(rimv=0.0, rim=1.0, light=0.80, mid=0.30, stripe=0.15, ember_val=0.12, hi=1.0, k=0.92, hx=0.86, shade=0.40, slant=0.04, mw=0.49)
        joker(cv, 60, 60, 29, st)
        for (px, py) in [(34, 14), (85, 14), (34, 98), (85, 98)]:
            cv.paint(cv.m(lambda d: d.polygon([((px-3)*S_, py*S_), (px*S_, (py-4)*S_), ((px+3)*S_, py*S_), (px*S_, (py+4)*S_)], fill=255)), 0.3, dim=True)
        for px, em in [(52, False), (60, True), (68, False)]:
            cv.paint(cv.m(lambda d: d.polygon([((px-3)*S_, 100*S_), (px*S_, 96*S_), ((px+3)*S_, 100*S_), (px*S_, 104*S_)], fill=255)), 0.12 if em else 0.2, ember=em, dim=not em)
    else:
        W, H, cols, rows = 24, 16, 12, 4
        cv = Cv(W, H, 8); cv.L = np.ones((cv.h, cv.w)); cv.Pn = np.ones((cv.h, cv.w))
        st = dict(rimv=1.0, light=0.78, mid=0.30, ember_val=0.12)
        icon(cv, st)
    L, A, D, Pn = cv.down(cv.L), cv.down(cv.A), cv.down(cv.D), cv.down(cv.Pn)
    dens = levels(1 - L, 0.03, 0.95, 1.0)
    on = error_diffuse(dens, 'fs') if large else dens > 0.45
    return to_braille(on, A, D, Pn, cols, rows, CHAR, SAGE, BONE, CHAR)

VARIANTS = [
    dict(name='Court Card', fn=v1, tech='braille 2x4, Atkinson diffusion, bone on charcoal, ember bells/eyes/tongue', note='Framed playing card: Atkinson-dithered braille, bone on panel, ember only in bells, eyes and tongue.'),
    dict(name='Sunburst Grin', fn=v2, tech='half-block truecolor, 8x8 Bayer ordered dither to palette ramp', note='Close-up poster: truecolor half-blocks, Bayer-dithered into charcoal/panel/dim/bone with a sunburst behind the grin.'),
    dict(name='Ink on Bone', fn=v3, tech='braille 2x4, Floyd-Steinberg, charcoal ink on bone card, sage pips', note='Inverted printed card: Floyd-Steinberg braille, charcoal ink on a bone card, like an old engraving.'),
]

# ---------------------------------------------------------------- output
def check(cells, w, h):
    assert len(cells) == h and all(len(r) == w for r in cells), (len(cells), w, h)

def runs(cells):
    out = []
    for row in cells:
        s = ''; cur = None; buf = ''
        for ch, fg, bg in row:
            key = (fg, bg)
            if key != cur:
                if buf: s += '<span style="color:%s;background:%s">%s</span>' % (cur[0], cur[1], html.escape(buf))
                cur = key; buf = ''
            buf += ch
        s += '<span style="color:%s;background:%s">%s</span>' % (cur[0], cur[1], html.escape(buf))
        out.append(s)
    return '\n'.join(out)

def png(cells, path):
    f = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf', 16)
    cw = int(round(f.getlength('M'))); ch = 20
    im = Image.new('RGB', (cw * len(cells[0]), ch * len(cells)), rgb(CHAR)); d = ImageDraw.Draw(im)
    for r, row in enumerate(cells):
        for c, (g, fg, bg) in enumerate(row):
            d.rectangle([c*cw, r*ch, (c+1)*cw-1, (r+1)*ch-1], fill=rgb(bg))
            if g == '▀': d.rectangle([c*cw, r*ch, (c+1)*cw-1, r*ch + ch//2 - 1], fill=rgb(fg))
            elif '\u2800' <= g <= '\u28ff':
                b = ord(g) - 0x2800
                for (dx, dy), bit in BITS.items():
                    if b & bit:
                        px, py = c*cw + (dx*2+1)*cw/4, r*ch + (dy*2+1)*ch/8
                        d.ellipse([px-2.2, py-2.2, px+2.2, py+2.2], fill=rgb(fg))
            elif g != ' ': d.text((c*cw, r*ch), g, font=f, fill=rgb(fg))
    im.save(path)

def main():
    os.makedirs(os.path.join(HERE, 'png'), exist_ok=True)
    res = []
    for i, v in enumerate(VARIANTS, 1):
        big, small = v['fn'](True), v['fn'](False)
        check(big, 60, 28); check(small, 12, 4)
        json.dump(dict(name=v['name'], technique=v['tech'], note=v['note'],
                       large=dict(width=60, height=28, cells=big), small=dict(width=12, height=4, cells=small)),
                  open(os.path.join(HERE, 'variant_%d.json' % i), 'w'), ensure_ascii=False)
        png(big, os.path.join(HERE, 'png', 'v%d_large.png' % i)); png(small, os.path.join(HERE, 'png', 'v%d_small.png' % i))
        res.append((v, big, small))
    css = """body{background:#141311;color:#e6dfd2;font-family:'DejaVu Sans Mono',Menlo,Consolas,monospace;margin:0;padding:32px}
h1{font-weight:400;letter-spacing:.2em;font-size:18px;color:#e6dfd2}h2{font-size:15px;margin:0 0 4px;color:#e0794d;font-weight:400}
.n{color:#77716a;font-size:12px;margin:0 0 14px;max-width:62ch}.card{background:#1b1a18;border:1px solid #2c2a26;padding:24px;margin:0 0 28px}
pre{font-family:'DejaVu Sans Mono',Menlo,Consolas,monospace;font-size:14px;line-height:1;margin:0;white-space:pre;letter-spacing:0}
.row{display:flex;gap:40px;align-items:flex-end;flex-wrap:wrap}.lbl{color:#77716a;font-size:11px;margin-top:8px}
.splash{display:flex;gap:28px;align-items:center;background:#1b1a18;padding:24px;border:1px solid #2c2a26;flex-wrap:wrap}
.wm{font-size:15px;line-height:1.5}.wm .t{font-size:30px;letter-spacing:.35em;color:#e6dfd2}.wm .u{font-size:30px;letter-spacing:.35em;color:#77716a}
.wm .r{color:#e0794d;letter-spacing:.1em}.wm .e{color:#77716a;margin-top:28px}.wm .e b{color:#9bb0a2;font-weight:400}"""
    for old, key in [('#141311', 'page'), ('#e6dfd2', 'bone'), ('#e0794d', 'ember'), ('#77716a', 'dim'), ('#1b1a18', 'charcoal'), ('#2c2a26', 'edge'), ('#9bb0a2', 'sage')]:
        css = css.replace(old, PALETTE[key])
    h = ['<!DOCTYPE html><html><head><meta charset="utf-8"><title>poker joker logos</title><style>%s</style></head><body>' % css,
         '<h1>JOKER / QUIET HOURS</h1>']
    for i, (v, big, small) in enumerate(res, 1):
        h.append('<div class="card"><h2>%d. %s</h2><p class="n">%s</p><div class="row"><div><pre>%s</pre><div class="lbl">large 60x28 &middot; %s</div></div><div><pre>%s</pre><div class="lbl">small 12x4</div></div></div></div>'
                 % (i, v['name'], html.escape(v['note']), runs(big), html.escape(v['tech']), runs(small)))
    best = res[0]
    h.append('<h2>splash mock (variant 1)</h2><div class="splash"><pre>%s</pre><div class="wm"><div class="t">P O K E R</div><div class="u">T R A I N E R</div><div class="r">&#9473;&#9473;&#9473;&#9473;&#9473; &#9670; &#9473;&#9473;&#9473;&#9473;&#9473;</div><div>drill the odds. keep your cool.</div><div class="e">press <b>enter</b> to deal &#9166;</div></div></div>' % runs(best[1]))
    h.append('<br><h2>header mark mock</h2><div class="splash"><pre>%s</pre><div class="wm"><div class="t" style="font-size:18px">POKER TRAINER</div><div class="e" style="margin-top:4px">session 0 &middot; ready</div></div></div>' % runs(best[2]))
    h.append('</body></html>')
    open(os.path.join(HERE, 'preview.html'), 'w').write('\n'.join(h))

if __name__ == '__main__':
    main()
