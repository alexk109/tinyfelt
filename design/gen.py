import math, random, html
from collections import Counter

# ---------- dither + grid primitives ----------
def bayer(n):
    if n == 1: return [[0]]
    p = bayer(n // 2)
    return [[4*p[y % (n//2)][x % (n//2)] + [[0, 2], [3, 1]][y // (n//2)][x // (n//2)] for x in range(n)] for y in range(n)]
_B = bayer(8)
B = [[(v + .5) / 64 for v in r] for r in _B]

def rgb(h): h = h.lstrip('#'); return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))
def hexc(c): return '#%02x%02x%02x' % tuple(int(max(0, min(255, v))) for v in c)
def mix(a, b, t):
    A, Bc = rgb(a), rgb(b); return hexc([A[i] + (Bc[i] - A[i]) * t for i in range(3)])
def dist(a, b): return sum((x - y) ** 2 for x, y in zip(rgb(a), rgb(b)))

def rampc(ramp, v, x, y, ox=0, oy=0):
    v = max(0, min(1, v)); s = v * (len(ramp) - 1); i = min(int(s), len(ramp) - 2); f = s - i
    return ramp[i + 1] if f > B[(y + oy) % 8][(x + ox) % 8] else ramp[i]

BR = {(0, 0): 1, (0, 1): 2, (0, 2): 4, (1, 0): 8, (1, 1): 16, (1, 2): 32, (0, 3): 64, (1, 3): 128}

def render_img(cw, ch, field, bgc):
    W, H = cw * 2, ch * 4
    px = [[field(x, y, W, H) or bgc for x in range(W)] for y in range(H)]
    rows = []
    for cy in range(ch):
        row = []
        for cx in range(cw):
            subs = {(dx, dy): px[cy*4+dy][cx*2+dx] for dx in range(2) for dy in range(4)}
            cnt = Counter(subs.values()).most_common()
            if len(cnt) == 1: row.append((' ', cnt[0][0], cnt[0][0])); continue
            bgc_, fgc_ = cnt[0][0], cnt[1][0]
            bits = 0
            for k, s in subs.items():
                if s == fgc_ or (s != bgc_ and dist(s, fgc_) < dist(s, bgc_)): bits |= BR[k]
            row.append((chr(0x2800 + bits), fgc_, bgc_))
        rows.append(row)
    return rows

class C:
    def __init__(s, w, h, fg, bg):
        s.w, s.h, s.fg, s.bg = w, h, fg, bg
        s.g = [[[' ', fg, bg, ''] for _ in range(w)] for _ in range(h)]
    def put(s, x, y, t, fg=None, bg=None, st=''):
        for i, ch in enumerate(t):
            if 0 <= x+i < s.w and 0 <= y < s.h:
                c = s.g[y][x+i]; c[0] = ch; c[1] = fg or s.fg; c[3] = st
                if bg: c[2] = bg
    def rect(s, x, y, w, h, bg, ch=' ', fg=None):
        for j in range(h):
            for i in range(w):
                if 0 <= x+i < s.w and 0 <= y+j < s.h:
                    c = s.g[y+j][x+i]; c[2] = bg; c[0] = ch
                    if fg: c[1] = fg
    def box(s, x, y, w, h, fg, kind='round', bg=None):
        sets = {'round': '╭╮╰╯─│', 'light': '┌┐└┘─│', 'double': '╔╗╚╝═║', 'heavy': '┏┓┗┛━┃', 'dot': '┌┐└┘┈┊'}[kind]
        tl, tr, bl, br, hh, vv = sets
        for i in range(1, w-1):
            s.put(x+i, y, hh, fg, bg); s.put(x+i, y+h-1, hh, fg, bg)
        for j in range(1, h-1):
            s.put(x, y+j, vv, fg, bg); s.put(x+w-1, y+j, vv, fg, bg)
        s.put(x, y, tl, fg, bg); s.put(x+w-1, y, tr, fg, bg); s.put(x, y+h-1, bl, fg, bg); s.put(x+w-1, y+h-1, br, fg, bg)
    def blit(s, cells, x, y):
        for j, r in enumerate(cells):
            for i, (ch, f, b) in enumerate(r):
                if 0 <= x+i < s.w and 0 <= y+j < s.h:
                    c = s.g[y+j][x+i]; c[0], c[1], c[2], c[3] = ch, f, b, ''

CLS = {}
def cls(fg, bg, st):
    k = (fg, bg, st)
    if k not in CLS: CLS[k] = 'c%d' % len(CLS)
    return CLS[k]

def render(c):
    out = []
    for r in c.g:
        assert len(r) == c.w
        runs = []; cur = None
        for ch, f, b, st in r:
            k = (f, b, st)
            if cur and cur[0] == k: cur[1].append(ch)
            else: cur = [k, [ch]]; runs.append(cur)
        out.append(''.join('<i class="%s">%s</i>' % (cls(*k), html.escape(''.join(t))) for k, t in runs))
    return '<pre class="g" style="background:%s">%s</pre>' % (c.bg, '\n'.join(out))

# ---------- shape helpers ----------
def spade(u, v):  # u,v in [-1,1], y down, point up
    uu = u * 1.25; w = v * 1.25 + .1
    if (uu*uu + w*w - 1) ** 3 - uu*uu * w**3 <= 0 and v > -0.95: return True
    if 0.55 < v < .95 and abs(u) < .12 + max(0, v - .75) * 1.6: return True
    return False

def corner(x, y, W, H): return (x in (0, W-1)) and (y in (0, H-1))

# ---------- themes ----------
THEMES = {
 'ink': dict(bg='#1b1a18', panel='#24221f', fg='#e6dfd2', dim='#77716a', acc='#e0794d', acc2='#9bb0a2', red='#e0794d', blk='#e6dfd2', card='#24221f'),
 'paper': dict(bg='#e4dac5', panel='#e4dac5', fg='#2b2824', dim='#8a8272', acc='#c4432b', acc2='#3d5a80', red='#c4432b', blk='#2b2824', card='#f7f1e3'),
 'pip': dict(bg='#1f1a2e', panel='#2a2440', fg='#f3e9dc', dim='#8179a0', acc='#ffb38a', acc2='#f28fad', red='#f28fad', blk='#f3e9dc', card='#f3e9dc'),
 'riso': dict(bg='#14151c', panel='#1d1f2a', fg='#e9e3d6', dim='#6b6d80', acc='#f2643d', acc2='#5a7dfa', red='#f2643d', blk='#5a7dfa', card='#e9e3d6'),
}

# ---------- card backs ----------
def back_field(name, t):
    def ink(x, y, W, H):
        if corner(x, y, W, H): return None
        if x in (0, W-1) or y in (0, H-1): return t['dim']
        d = (abs((x+y) % 8 - 4) + abs((x-y) % 8 - 4)) / 8
        r = math.hypot((x-W/2)/(W/2), (y-H/2)/(H/2))
        v = (1 - d) * .85 * (1.15 - .55*r)
        return rampc([t['panel'], '#5b3a2b', t['acc']], v, x, y)
    def paper(x, y, W, H):
        if corner(x, y, W, H): return None
        if x in (0, W-1) or y in (0, H-1): return t['fg']
        if x in (1, W-2) or y in (1, H-2): return t['card']
        return rampc([t['card'], t['fg']], .1 + .85 * ((x/W + y/H) / 2), x, y)
    def pip(x, y, W, H):
        if corner(x, y, W, H): return None
        if x in (0, W-1) or y in (0, H-1): return t['dim']
        cx, cy = W/2, H/2; s = W/14
        ex = 3.0*s; ey = -2.0*s
        for sx in (-1, 1):
            if abs(x + .5 - cx - sx*ex) < max(1, s*.9) and abs(y + .5 - cy - ey) < max(1.2, s*1.4): return t['fg']
        m = (x + .5 - cx) / s
        if abs(m) < 4.2 and abs((y + .5 - cy)/s - (1.0 + .18*m*m)) < .7: return t['fg']
        return rampc([t['panel'], t['acc']], .36, x, y)
    def riso(x, y, W, H):
        if corner(x, y, W, H): return None
        if x in (0, W-1) or y in (0, H-1): return t['fg']
        r = math.hypot((x-W/2)/(W/2), (y-H/2)/(H/2))
        return rampc([t['acc2'], '#9a4f7f', t['acc']], 1.15 - r*1.1, x, y)
    return dict(ink=ink, paper=paper, pip=pip, riso=riso)[name]

def back_cells(name, w, h):
    t = THEMES[name]
    return render_img(w, h, back_field(name, t), t['bg'])

# ---------- face-up cards ----------
SUITC = {'♠': 'blk', '♣': 'blk', '♥': 'red', '♦': 'red'}
def card(c, name, x, y, rank, suit, mode='n'):
    t = THEMES[name]; col = t[SUITC[suit]]
    dim = mode == 'dim'; hl = mode == 'hl'
    if name == 'ink':
        bd = t['acc'] if hl else (t['dim'] if not dim else mix(t['bg'], t['dim'], .5))
        c.rect(x, y, 7, 5, t['panel']); c.box(x, y, 7, 5, bd, 'round', t['panel'])
        fg = mix(t['panel'], col, .45) if dim else col
        c.put(x+1, y+1, rank, fg, t['panel'], 'b'); c.put(x+3, y+2, suit, fg, t['panel'], 'b'); c.put(x+5-len(rank)+1, y+3, rank, fg, t['panel'], 'b')
    elif name == 'paper':
        cb = t['card'] if not dim else mix(t['card'], t['bg'], .55)
        c.rect(x, y, 7, 5, cb)
        for j in range(1, 6): c.put(x+7, y+j, '▒', t['dim'], t['bg'])
        c.put(x+1, y+5, '▒▒▒▒▒▒▒', t['dim'], t['bg'])
        fg = mix(cb, col, .45) if dim else col
        c.put(x+1, y+1, rank + suit, fg, cb, 'b'); c.put(x+3, y+2, suit, fg, cb, 'b'); c.put(x+4-len(rank), y+3, rank, fg, cb, 'b')
        if hl: c.put(x+1, y+4, '▔▔▔▔▔', t['acc'], cb)
    elif name == 'pip':
        cb = t['card'] if not dim else mix(t['card'], t['bg'], .6)
        c.rect(x, y, 7, 5, cb)
        bgp = t['bg']
        c.put(x, y, '▗', cb, bgp); c.put(x+6, y, '▖', cb, bgp); c.put(x, y+4, '▝', cb, bgp); c.put(x+6, y+4, '▘', cb, bgp)
        fg = mix(cb, '#2a2440', .0) if False else col
        if col == t['blk']: fg = '#2a2440'
        if dim: fg = mix(cb, fg, .5)
        c.put(x+1, y+1, rank, fg, cb, 'b'); c.put(x+3, y+2, suit, fg, cb, 'b'); c.put(x+5-len(rank)+1, y+3, rank, fg, cb, 'b')
        if hl: c.put(x+2, y+4, '▀▀▀', t['acc'], cb)
    else:  # riso
        cb = t['card'] if not dim else mix(t['card'], t['bg'], .6)
        c.rect(x, y, 7, 5, cb)
        fg = t['acc'] if suit in '♥♦' else t['acc2']
        if dim: fg = mix(cb, fg, .5)
        c.put(x+1, y+1, rank, fg, cb, 'b'); c.put(x+2 if len(rank) == 1 else x+3, y+1, suit, fg, cb)
        c.put(x+3, y+2, suit, fg, cb, 'b'); c.put(x+5-len(rank)+1, y+3, rank, fg, cb, 'b')
        c.put(x, y+4, '▀▀▀▀▀▀▀' if not hl else '▀▀▀▀▀▀▀', t['acc'] if hl else cb, cb if hl else cb)
        if hl: c.put(x, y+4, '▄▄▄▄▄▄▄', t['acc'], cb)

def empty_slot(c, name, x, y):
    t = THEMES[name]
    for j in range(5):
        for i in range(7):
            edge = i in (0, 6) or j in (0, 4)
            if edge and not corner(i, j, 7, 5): c.put(x+i, y+j, '·' if (i+j) % 2 == 0 else ' ', t['dim'])

# ---------- table ----------
HERO = [('Q', '♠'), ('J', '♠')]
BOARD = [('K', '♠'), ('9', '♥'), ('4', '♠'), ('2', '♦')]

def seat(c, name, x, y, nm, pos, stack, state, bet=None, stackfrac=.7):
    t = THEMES[name]; fold = state == 'fold'
    if name == 'pip': c.rect(x-1, y-1, 22, 5, t['panel']); c.put(x-1, y-1, '▗', t['panel'], t['bg']); c.put(x+20, y-1, '▖', t['panel'], t['bg']); c.put(x-1, y+3, '▝', t['panel'], t['bg']); c.put(x+20, y+3, '▘', t['panel'], t['bg'])
    if not fold:
        for k in range(2): c.blit(back_cells(name, 4, 3), x + k*5, y)
    tx = x + 10
    if name == 'ink':
        c.put(tx, y, nm, t['dim'] if fold else t['fg'], None, 'b'); c.put(tx+len(nm)+1, y, pos, t['dim'])
        c.put(tx, y+1, stack, t['dim'])
        if bet: c.put(tx, y+2, '● ' + bet, t['acc'])
        elif fold: c.put(tx, y+2, 'folded', mix(t['bg'], t['dim'], .6), None, 'i')
    elif name == 'paper':
        c.put(tx, y, ' %s ' % nm, t['bg'] if not fold else t['dim'], t['fg'] if not fold else t['panel'], 'b')
        c.put(tx+len(nm)+3, y, pos, t['dim'])
        c.put(tx, y+1, '$ ' + stack, t['fg'] if not fold else t['dim'])
        if bet: c.put(tx, y+2, '▸ bet ' + bet, t['acc'], None, 'b')
        elif fold: c.put(tx, y+2, 'folded', t['dim'], None, 'i')
    elif name == 'pip':
        c.put(tx, y, nm, t['dim'] if fold else t['fg'], t['panel'], 'b'); c.put(tx+len(nm)+1, y, pos, t['dim'], t['panel'])
        c.put(tx, y+1, '♡ ' + stack, t['dim'], t['panel'])
        if bet: c.put(tx, y+2, '◖' + bet + '◗', t['bg'], t['acc'], 'b')
        elif fold: c.put(tx, y+2, 'zzz', t['dim'], t['panel'], 'i')
    else:
        c.put(tx, y, nm, t['dim'] if fold else t['fg'], None, 'b'); c.put(tx+len(nm)+1, y, pos, t['dim'])
        n = 8; f = int(n * stackfrac)
        c.put(tx, y+1, '▓'*f, t['acc2'] if not fold else t['dim']); c.put(tx+f, y+1, '░'*(n-f), t['dim']); c.put(tx+n+1, y+1, stack, t['dim'])
        if bet: c.put(tx, y+2, '▌%s▐' % (' ' + bet + ' '), t['bg'], t['acc'], 'b')
        elif fold: c.put(tx, y+2, 'fold', t['dim'], None, 'i')

def header(c, name):
    t = THEMES[name]; W = c.w
    mid = '6-max · $1/$2 · hand 42'
    if name == 'ink':
        c.put(1, 0, '♠', t['acc']); c.put(3, 0, 'poker trainer', t['fg'], None, 'b'); c.put((W-len(mid))//2 - 8, 0, mid, t['dim']); c.put(W-24, 0, 'coach ● on   mara · hard', t['dim'])
    elif name == 'paper':
        c.rect(0, 0, W, 1, t['fg']); c.put(1, 0, 'POKER TRAINER', t['bg'], t['fg'], 'b'); c.put(16, 0, '· no. 42', t['dim'], t['fg']); c.put(W-33, 0, '6-max · $1/$2 · coach on · hard', t['bg'], t['fg'])
    elif name == 'pip':
        c.put(1, 0, '◖•ᴗ•◗', t['acc']); c.put(8, 0, "pip's table", t['fg'], None, 'b'); c.put(W-len(mid)-2, 0, mid, t['dim'])
    else:
        c.put(1, 0, '▌', t['acc']); c.put(2, 0, 'POKER TRAINER', t['fg'], None, 'b'); c.put(W-len(mid)-2, 0, mid, t['dim'])
        for i in range(W):
            d = 1 - i / W; k = ' ░▒▓█'[min(4, int((d*1.05) * 5 * (0.55 + 0.9 * B[1][i % 8]) ))] if d > .08 else ' '
            col = mix(t['acc'], t['acc2'], i / W); c.put(i, 1, k, col)

def sidebar(c, name, x0=88):
    t = THEMES[name]; W = 32
    def title(y, s):
        if name == 'ink': c.put(x0, y, s, t['dim']); c.put(x0+len(s)+1, y, '─'*(W-len(s)-2), mix(t['bg'], t['dim'], .5))
        elif name == 'paper': c.put(x0, y, ' %-*s' % (W-1, s.upper()), t['bg'], t['fg'], 'b')
        elif name == 'pip': c.put(x0, y, '♡ ' + s, t['acc'], None, 'b')
        else: c.put(x0, y, '▌', t['acc']); c.put(x0+2, y, s.upper(), t['fg'], None, 'b'); c.put(x0+3+len(s), y, '░▒', t['acc2'])
    if name == 'ink':
        for y in range(2, 33): c.put(x0-2, y, '│', mix(t['bg'], t['dim'], .35))
    if name == 'pip':
        c.rect(x0-2, 2, W+3, 31, t['panel'])
    pb = t['panel'] if name == 'pip' else None
    def line(y, a, b='', ac=None, bc=None):
        c.put(x0, y, a, ac or t['dim'], pb); c.put(x0+9, y, b, bc or t['fg'], pb)
    title(2, 'hand log')
    line(4, 'preflop', 'pot 20', t['dim'], t['dim'])
    line(5, ' Ravi', 'raise 6'); line(6, ' Mara', 'call 6'); line(7, ' you', 'call 6', t['acc'])
    line(8, ' others', 'fold', t['dim'], t['dim'])
    c.put(x0, 10, 'flop  K♠ 9♥ 4♠', t['dim'], pb); c.put(x0+23, 10, 'pot 37', t['dim'], pb)
    line(11, ' Mara', 'check'); line(12, ' you', 'check', t['acc'])
    c.put(x0, 14, 'turn  2♦', t['dim'], pb); c.put(x0+23, 14, 'pot 61', t['dim'], pb)
    line(15, ' Mara', 'bet 24', t['fg'], t['acc'] if name != 'paper' else t['acc'])
    c.put(x0, 16, ' you', t['acc'], pb); c.put(x0+9, 16, '…', t['dim'], pb)
    title(19, 'coach')
    c.put(x0, 21, '12 outs  ·  26% to hit', t['fg'], pb)
    c.put(x0, 22, 'pot odds need  28%', t['fg'], pb)
    # equity bar 28 wide
    n = 26; f = round(n * .26)
    if name == 'ink': c.put(x0, 24, '▬'*f, t['acc'], pb); c.put(x0+f, 24, '▬'*(n-f), mix(t['bg'], t['dim'], .5), pb)
    elif name == 'paper': c.put(x0, 24, '█'*f, t['fg']); c.put(x0+f, 24, '░'*(n-f), t['dim'])
    elif name == 'pip': c.put(x0, 24, '●'*(f//2), t['acc'], pb); c.put(x0+f//2, 24, '○'*((n-f)//2), t['dim'], pb)
    else: c.put(x0, 24, '▓'*f, t['acc']); c.put(x0+f, 24, '░'*(n-f), t['acc2'])
    c.put(x0, 25, 'close call — slightly under.', t['dim'], pb, 'i')
    title(28, 'session')
    c.put(x0, 30, 'hands 41   net +38bb', t['fg'], pb); c.put(x0, 31, 'vpip 24   pfr 17   ✓ 86%', t['dim'], pb)

def actionbar(c, name, sel='call', preset=None):
    t = THEMES[name]; y = 28
    info = 'pot 61   to call 24   need 28%'
    labels = [('fold', 'Fold'), ('call', 'Call 24'), ('raise', 'Raise ▸')]
    xs = [30, 44, 60]
    if name == 'ink':
        c.put(30, y, info, t['dim'])
        for (k, l), x in zip(labels, xs):
            if k == sel: c.put(x-2, y+2, '❯', t['acc'], None, 'b'); c.put(x, y+2, l, t['acc'], None, 'b'); c.put(x, y+3, '─'*len(l), t['acc'])
            else: c.put(x, y+2, l, t['fg'])
        base = 30; items = ['½ pot 30', '⅔ pot 41', 'pot 61', '2.5x 96', 'all-in 198']
        c.put(base - 8, y+4, 'raise', t['dim'])
        x = base
        for i, s in enumerate(items):
            if preset == i: c.put(x-1, y+4, ' ' + s + ' ', t['bg'], t['acc'], 'b')
            else: c.put(x, y+4, s, t['dim'])
            x += len(s) + 3
    elif name == 'paper':
        c.put(30, y, info, t['dim'])
        for (k, l), x in zip(labels, xs):
            w = len(l) + 4
            if k == sel: c.rect(x, y+1, w, 3, t['fg']); c.put(x+2, y+2, l, t['bg'], t['fg'], 'b')
            else: c.box(x, y+1, w, 3, t['fg'], 'light'); c.put(x+2, y+2, l, t['fg'])
        items = ['½ pot 30', '⅔ pot 41', 'pot 61', '2.5x 96', 'all-in 198']; x = 30
        c.put(22, y+4, 'RAISE', t['dim'], None, 'b')
        for i, s in enumerate(items):
            if preset == i: c.put(x-1, y+4, '[' + s + ']', t['acc'], None, 'b')
            else: c.put(x, y+4, s, t['dim'])
            x += len(s) + 3
    elif name == 'pip':
        c.put(30, y, info, t['dim'])
        for (k, l), x in zip(labels, xs):
            w = len(l) + 2
            bgc = t['acc'] if k == sel else t['panel']; fgc = t['bg'] if k == sel else t['fg']
            c.rect(x, y+1, w, 3, bgc)
            for yy, ch in ((y+1, '▗'), (y+3, '▝')): c.put(x, yy, ch, bgc, t['bg'])
            for yy, ch in ((y+1, '▖'), (y+3, '▘')): c.put(x+w-1, yy, ch, bgc, t['bg'])
            c.put(x+1, y+2, l, fgc, bgc, 'b')
        items = ['½ pot 30', '⅔ pot 41', 'pot 61', '2.5x 96', 'all-in 198']; x = 30
        c.put(24, y+4, 'raise', t['dim'])
        for i, s in enumerate(items):
            if preset == i: c.put(x-1, y+4, ' ' + s + ' ', t['bg'], t['acc'], 'b')
            else: c.put(x, y+4, s, t['dim'])
            x += len(s) + 3
    else:
        c.put(30, y, info, t['dim'])
        for (k, l), x in zip(labels, xs):
            w = len(l) + 4
            if k == sel: c.box(x, y+1, w, 3, t['acc'], 'double'); c.put(x+2, y+2, l, t['acc'], None, 'b'); c.put(x+w, y+3, '▀', t['acc2']); c.put(x+1, y+4, '▀'*(w-1), t['acc2'])
            else: c.box(x, y+1, w, 3, t['dim'], 'light'); c.put(x+2, y+2, l, t['fg'])
        items = ['½ pot 30', '⅔ pot 41', 'pot 61', '2.5x 96', 'all-in 198']; x = 30
        c.put(22, y+5, 'raise', t['dim'])
        for i, s in enumerate(items):
            if preset == i: c.put(x-1, y+5, ' ' + s + ' ', t['bg'], t['acc2'], 'b')
            else: c.put(x, y+5, s, t['dim'])
            x += len(s) + 3
    keys = '←→ choose    ⏎ confirm    r raise    u undo    ? help    esc menu'
    c.put(30, 35, keys, t['dim'] if name != 'paper' else t['dim'])

def table(name, sel, preset):
    t = THEMES[name]; c = C(120, 36, t['fg'], t['bg'])
    header(c, name)
    seats = [(5, 3, 'Joss', 'SB', '$ 188', 'fold', None), (33, 3, 'Ravi', 'BB', '$ 140', 'in', None), (61, 3, 'Mara', 'UTG', '$ 176', 'in', '24'),
             (2, 13, 'Kit', 'HJ', '$ 200', 'fold', None), (64, 13, 'Dee', 'CO', '$ 164', 'fold', None)]
    seats = [(x, y, n, p, s.replace('$ ', ''), st, b) for x, y, n, p, s, st, b in seats]
    for i, (x, y, n, p, s, st, b) in enumerate(seats): seat(c, name, x, y, n, p, s, st, b, .4 + .12 * i)
    # centre
    pot = 'pot  61'
    if name == 'ink': c.put(43 - 3, 8, pot, t['fg'], None, 'b'); c.put(37, 9, '●●● ○', t['acc'])
    elif name == 'paper': c.put(37, 8, '═══ POT 61 ═══', t['fg'], None, 'b')
    elif name == 'pip': c.put(39, 8, '◖ pot 61 ◗', t['bg'], t['acc'], 'b')
    else: c.put(38, 8, '▌POT 61▐', t['bg'], t['acc2'], 'b')
    bx = 24
    for i, (r, s) in enumerate(BOARD): card(c, name, bx + i*8, 10, r, s)
    empty_slot(c, name, bx + 32, 10)
    # hero
    card(c, name, 33, 21, *HERO[0]); card(c, name, 41, 21, *HERO[1])
    if name == 'ink':
        c.put(51, 22, 'you', t['acc'], None, 'b'); c.put(55, 22, 'BTN', t['dim']); c.put(51, 23, '198', t['dim']); c.put(51, 25, 'flush draw + gutshot', t['fg'])
    elif name == 'paper':
        c.put(51, 21, ' YOU ', t['bg'], t['acc'], 'b'); c.put(57, 21, 'BTN', t['dim']); c.put(51, 22, '$ 198', t['fg']); c.put(51, 24, 'flush draw + gutshot', t['fg'], None, 'i')
    elif name == 'pip':
        c.put(51, 21, 'you', t['acc'], None, 'b'); c.put(55, 21, 'BTN', t['dim']); c.put(51, 22, '♡ 198', t['dim']); c.put(51, 24, 'flush draw + gutshot', t['fg'])
    else:
        c.put(51, 21, 'YOU', t['acc'], None, 'b'); c.put(55, 21, 'BTN', t['dim']); c.put(51, 22, '▓▓▓▓▓▓▓▓░ 198', t['acc2']); c.put(51, 24, 'flush draw + gutshot', t['fg'])
    sidebar(c, name); actionbar(c, name, sel, preset)
    return c

# ---------- cards showcase ----------
def cards_fig(name):
    t = THEMES[name]; c = C(100, 15, t['fg'], t['bg'])
    c.put(2, 0, 'hero', t['dim']); c.put(20, 0, 'board', t['dim']); c.put(63, 0, 'backs  13×9 · 7×5 · 4×3', t['dim'])
    card(c, name, 2, 2, *HERO[0]); card(c, name, 10, 2, *HERO[1])
    for i, (r, s) in enumerate(BOARD): card(c, name, 20 + i*8, 2, r, s, 'hl' if i in (0, 2) else 'n')
    empty_slot(c, name, 52, 2)
    c.blit(back_cells(name, 13, 9), 63, 2); c.blit(back_cells(name, 7, 5), 78, 2); c.blit(back_cells(name, 4, 3), 78, 8); c.blit(back_cells(name, 4, 3), 83, 8)
    c.put(2, 9, 'highlighted (K♠ 4♠) = part of your draw', t['dim'], None, 'i')
    c.put(20, 9, 'face-down cards at seats are dithered 4×3 tiles;', t['dim']); c.put(20, 10, 'the empty river slot is a dotted ghost.', t['dim'])
    c.put(2, 12, {'ink': 'outlined, two-tone deck: suits in ink or ember. diamond lattice back with a warm centre glow.',
                  'paper': 'solid stock + offset hatched shadow. diagonal halftone ramp back with a double rule.',
                  'pip': 'rounded stock, ink on cream. dithered peach back with a tiny face in the middle.',
                  'riso': 'two-ink faces: ember reds, blue blacks. overprint-ramp back with a halftone dot.'}[name], t['fg'])
    return c

# ---------- mascot ----------
def mascot_field(t, look=0, mood='happy'):
    def f(x, y, W, H):
        u = (x + .5) / W * 2 - 1; v = (y + .5) / H * 2 - 1
        # feet
        for sx in (-1, 1):
            if ((u - sx*.38) / .2) ** 2 + ((v - .9) / .1) ** 2 < 1: return t['fg']
        bv = v + .08
        r = math.hypot(u / .95, bv / .84)
        er = max(.11, 2.2 / W)
        ey = -.14
        for sx in (-1, 1):
            ex = sx * .32 + look * .09
            e = ((u - ex) / er) ** 2 + ((bv - ey - .08) / (er * 1.45)) ** 2
            if mood == 'win':
                e2 = ((u - ex) / er) ** 2 + ((bv - ey - .08 - er*.9) / (er * 1.45)) ** 2
                if e < 1.1 and e2 >= 1: return '#2a2440'
            elif e < 1:
                if mood != 'win' and ((u - ex + er*.35) / (er*.4)) ** 2 + ((bv - ey - .08 + er*.5) / (er*.4)) ** 2 < 1 and W > 20: return t['fg']
                return '#2a2440'
        if r > 1: return None
        # mouth
        if mood == 'win':
            if abs(u) < .24 and bv > .16 and bv < .16 + .5 * (1 - (u/.24)**2) * .5 and True: return '#2a2440'
        elif mood == 'think':
            if abs(u - look*.08 - .1) < .1 and abs(bv - .26) < max(.035, 1.0 / H): return '#2a2440'
        else:
            if abs(u) < .22 and abs(bv - (.2 + .9 * u * u)) < max(.04, 1.1 / H): return '#2a2440'
        # blush
        for sx in (-1, 1):
            if ((u - sx*.55) / .17) ** 2 + ((bv - .16) / .1) ** 2 < 1: return rampc([t['acc'], t['acc2']], .55, x, y)
        # rim with notches
        if r > .78:
            if r > .97: return t['dim']
            ang = math.atan2(bv, u); k = int((ang + math.pi) / (2 * math.pi) * 12) % 2
            return t['fg'] if k == 0 else rampc([t['dim'], t['acc']], .55 + .0 * u - .25 * bv, x, y)
        if r > .72: return t['dim']
        lit = .62 - .42 * (u * .5 + bv * .75) - .1 * r
        return rampc([t['dim'], t['acc2'], t['acc'], t['fg']], lit * .95, x, y)
    return f

def sparkle(c, name, pts, ch='✦', cols=None):
    t = THEMES[name]; cols = cols or [t['acc'], t['fg'], t['acc2']]
    for i, (x, y) in enumerate(pts): c.put(x, y, ch if i % 3 else '·', cols[i % len(cols)])

# ---------- splash ----------
def splash(name):
    t = THEMES[name]; c = C(100, 24, t['fg'], t['bg'])
    if name == 'ink':
        def chip(x, y, W, H):
            cx = cy = 28; dx, dy = x + .5 - cx, y + .5 - cy; r = math.hypot(dx, dy)
            if r > 27.5: return None
            lit = .58 - .5 * (dx * .5 + dy * .75) / 28
            ramp = [t['panel'], '#6b3a28', t['acc'], '#f0b48a']
            if r > 27: return t['dim']
            if r > 20:
                k = int((math.atan2(dy, dx) + math.pi) / (2 * math.pi) * 16) % 2
                return t['fg'] if k == 0 else rampc(ramp, lit * .8, x, y)
            if r > 19: return t['bg']
            if r > 17.2: return t['fg'] if (r > 18.2) else rampc(ramp, lit, x, y)
            if r < 11 and spade(dx / 9.5, (dy + 1) / 9.5): return t['bg']
            return rampc(ramp, lit * 1.05, x, y)
        c.blit(render_img(28, 14, chip, t['bg']), 36, 1)
        c.put(30, 17, 'p o k e r   t r a i n e r', t['fg'], None, 'b')
        c.put(33, 19, 'a quiet table for getting better.', t['dim'], None, 'i')
        c.put(32, 22, '❯ new game', t['acc'], None, 'b'); c.put(46, 22, 'continue', t['fg']); c.put(58, 22, 'settings', t['fg'])
        sparkle(c, name, [(30, 4), (68, 3), (24, 11), (74, 12), (34, 15)], '·', [t['dim']])
    elif name == 'paper':
        def sp(x, y, W, H):
            u = (x + .5 - 30) / 28; v = (y + .5 - 28) / 26
            if spade(u, v): return rampc([t['card'], '#8b8470', t['fg']], .45 + .5 * ((x/W)*.6 + (y/H)*.6 - .6) + .25, x, y)
            u2 = (x + .5 - 30 + 4) / 28; v2 = (y + .5 - 28 - 2) / 26
            if spade(u2, v2): return rampc([t['bg'], t['acc2']], .22 + .2 * (y / H), x, y)
            return None
        c.rect(0, 0, 100, 24, t['bg'])
        c.blit(render_img(30, 14, sp, t['bg']), 6, 3)
        c.put(46, 4, 'POKER TRAINER', t['fg'], None, 'b'); c.put(46, 5, '─' * 40, t['fg'])
        c.put(46, 6, 'a field guide to better decisions.', t['dim'], None, 'i')
        c.put(46, 9, '1', t['acc'], None, 'b'); c.put(49, 9, 'New hand', t['fg'], None, 'b')
        c.put(46, 11, '2', t['acc'], None, 'b'); c.put(49, 11, 'Review last session', t['fg'])
        c.put(46, 13, '3', t['acc'], None, 'b'); c.put(49, 13, 'Replay', t['fg'])
        c.put(46, 15, '4', t['acc'], None, 'b'); c.put(49, 15, 'Settings', t['fg'])
        c.put(46, 18, '▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒', t['dim'])
        c.put(46, 19, 'vol. 1 · six-max · no-limit hold’em', t['dim'], None, 'i')
        c.put(46, 22, 'press a number, or ↑↓ and ⏎', t['fg'])
        c.put(6, 18, '♠', t['fg']); c.put(8, 18, '♥', t['red']); c.put(10, 18, '♦', t['red']); c.put(12, 18, '♣', t['fg'])
    elif name == 'pip':
        c.blit(render_img(26, 13, mascot_field(t, 0, 'happy'), t['bg']), 37, 2)
        sparkle(c, name, [(30, 3), (68, 5), (28, 10), (72, 11), (34, 14), (66, 15), (40, 1)])
        c.put(34, 16, '', t['fg'])
        c.box(60, 1, 20, 3, t['dim'], 'round'); c.put(62, 2, 'hi! deal me in?', t['fg']); c.put(61, 4, '╲', t['dim'])
        c.put(36, 17, "pip's poker school", t['fg'], None, 'b'); c.put(36, 18, "a friendly table for getting better", t['dim'], None, 'i')
        c.rect(36, 20, 14, 3, t['acc']); c.put(37, 21, ' deal me in ⏎ ', t['bg'], t['acc'], 'b')
        c.put(53, 21, 'continue', t['fg']); c.put(65, 21, 'settings', t['fg'])
    else:
        def ov(x, y, W, H):
            ax, ay, bx, by = 24, 28, 38, 28
            ra = math.hypot(x + .5 - ax, y + .5 - ay) / 24; rb = math.hypot(x + .5 - bx, y + .5 - by) / 24
            u = (x + .5 - 31) / 13; v = (y + .5 - 29) / 13
            if spade(u, v) and ra < 1 and rb < 1: return t['fg']
            a = ra < 1 and (1.0 - ra * .75) > B[y % 8][x % 8]
            b = rb < 1 and (1.0 - rb * .75) > B[(y + 4) % 8][(x + 4) % 8]
            if a and b: return '#9a4f7f'
            if a: return t['acc']
            if b: return t['acc2']
            return None
        c.blit(render_img(31, 14, ov, t['bg']), 6, 3)
        c.put(46, 5, 'POKER', t['acc'], None, 'b'); c.put(52, 5, 'TRAINER', t['acc2'], None, 'b')
        c.put(46, 6, '▀' * 5, t['acc']); c.put(52, 6, '▀' * 7, t['acc2'])
        c.put(46, 8, 'two inks. one table. no luck required.', t['dim'], None, 'i')
        for i, (s, sel) in enumerate([('new game', 1), ('continue', 0), ('review', 0), ('settings', 0)]):
            if sel: c.box(46, 11 + i*2 - 1 + 0, 16, 3, t['acc'], 'double'); c.put(48, 11 + i*2, s.upper(), t['acc'], None, 'b')
        for i, s in enumerate(['continue', 'review', 'settings']): c.put(48, 14 + i*2 - 0, s.upper(), t['fg'])
        c.put(46, 21, 'misregistered on purpose.', t['dim'], None, 'i')
    return c

# ---------- details ----------
def thinking(name):
    t = THEMES[name]; c = C(100, 6, t['fg'], t['bg'])
    c.put(2, 0, 'bot is thinking — four frames', t['dim'])
    for f in range(4):
        x = 2 + f * 24
        if name == 'ink':
            c.put(x, 2, '⠋⠙⠹⠸'[f] if False else ['⠋', '⠙', '⠸', '⠴'][f], t['acc'], None, 'b')
            word = 'Mara is thinking'
            for i, ch in enumerate(word):
                d = abs(i - f * 5 - 1); col = t['fg'] if d < 2 else (mix(t['dim'], t['fg'], .5) if d < 4 else t['dim'])
                c.put(x + 2 + i, 2, ch, col)
            c.put(x + 2 + 16, 2, '.' * (f % 4), t['dim'])
        elif name == 'paper':
            c.put(x, 2, 'Mara is thinking', t['fg'], None, 'i')
            track = '·' * 20; c.put(x, 3, track, t['dim'])
            sweep = '░▒▓█▓▒░'
            c.put(x + f * 4, 3, sweep, t['acc'])
        elif name == 'pip':
            c.blit(render_img(8, 4, mascot_field(t, [-1, 0, 1, 0][f], 'think'), t['bg']), x, 1)
            c.put(x + 9, 2, 'hmm' + '.' * (f % 4), t['fg'], None, 'i')
            c.put(x + 9, 3, ['◜ ', ' ◝', ' ◞', '◟ '][f], t['acc'])
        else:
            c.put(x, 2, 'MARA THINKS', t['fg'], None, 'b')
            for i in range(20):
                a = (i - f * 2) % 9 < 3; b = (i + f * 3) % 9 < 3
                ch = '█' if (a or b) else '░'
                col = '#9a4f7f' if (a and b) else (t['acc'] if a else (t['acc2'] if b else t['dim']))
                c.put(x + i, 3, ch if (a or b) else '·', col)
    return c

def bigdigits(c, x, y, s, fg, bg=None):
    F = {'+': ['000', '010', '111', '010', '000'], '1': ['010', '110', '010', '010', '111'], '2': ['111', '001', '111', '100', '111']}
    for k, chh in enumerate(s):
        for j, rowb in enumerate(F[chh]):
            for i, bit in enumerate(rowb):
                if bit == '1': c.put(x + k*8 + i*2, y + j, '██', fg, bg)

def win(name):
    t = THEMES[name]; c = C(100, 14, t['fg'], t['bg'])
    c.put(2, 0, 'showdown — you win with a king-high flush', t['dim'])
    river = ('10', '♠'); board = BOARD + [river]
    hlset = {0, 2, 4}
    for i, (r, s) in enumerate(board):
        lift = 0 if (i in hlset) else 1
        card(c, name, 2 + i*8, 2 + (0 if lift == 0 else 1), r, s, 'hl' if i in hlset else 'dim')
    for k, (r, s) in enumerate(HERO):
        card(c, name, 46 + k*8, 2, r, s, 'hl')
    c.put(46, 8, 'your hand', t['dim']); c.put(2, 9, 'board', t['dim'])
    if name == 'ink':
        c.put(66, 3, 'You win', t['dim']); c.put(66, 4, '+122', t['acc'], None, 'b')
        c.put(66, 5, '░▒▓█▓▒░░▒▓', t['acc'])
        c.put(66, 6, 'flush · K Q J 10 4', t['fg']); c.put(66, 7, 'Mara  two pair, kings', t['dim'])
        c.put(66, 9, '▪▪▪▪▪ → you', t['acc']); c.put(66, 11, '⏎ next hand    r review', t['dim'])
    elif name == 'paper':
        box = ['╔════════════════╗', '║   WINNER · 122  ║', '║  K-HIGH FLUSH   ║', '╚════════════════╝']
        rnd = random.Random(3)
        for j, row in enumerate(box):
            for i, ch in enumerate(row):
                if ch != ' ' and rnd.random() < .12: ch = '░' if rnd.random() < .6 else ' '
                c.put(68 + i, 3 + j, ch, t['acc'], None, 'b')
        c.put(68, 8, 'Mara: two pair, kings', t['dim'], None, 'i'); c.put(68, 10, '⏎ next hand     r review', t['dim'])
        c.put(68, 12, '▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒', t['dim'])
    elif name == 'pip':
        c.blit(render_img(12, 6, mascot_field(t, 0, 'win'), t['bg']), 66, 1)
        sparkle(c, name, [(64, 1), (79, 2), (82, 5), (65, 7), (88, 3), (92, 1), (86, 8), (75, 0)])
        c.put(80, 3, 'nice one!', t['acc'], None, 'b'); c.put(80, 4, '+122 chips', t['fg'])
        c.put(66, 8, 'flush beats two pair', t['fg'], None, 'i')
        c.rect(66, 10, 16, 1, t['acc']); c.put(67, 10, ' next hand ⏎ ', t['bg'], t['acc'], 'b'); c.put(84, 10, 'review', t['dim'])
    else:
        bigdigits(c, 69, 3, '+122', t['acc2']); bigdigits(c, 68, 2, '+122', t['acc'])
        # overprint where they intersect
        c.put(68, 8, '▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀', t['acc'])
        c.put(68, 9, 'K-HIGH FLUSH  /  MARA: TWO PAIR', t['fg'], None, 'b')
        c.put(68, 11, '░▒▓ ⏎ NEXT HAND ▓▒░', t['acc2'], None, 'b'); c.put(90, 11, 'r', t['dim'])
    return c

# ---------- assemble ----------
DIRS = [
 dict(key='ink', name='Quiet Hours', tag='ink on dark, one ember',
  why="The closest cousin to the Claude Code look: warm charcoal, bone-white text and a single terracotta accent that only appears where a decision lives (your name, the pot, the selected action). The table is almost typographic: seats are three lines of text, cards are thin outlines, nothing is boxed that doesn't need to be. All the dither is held back for card backs (a diamond lattice that glows toward the centre), the splash chip and tiny moments like a shimmering 'Mara is thinking'. It is a table you can stare at for two hours.",
  pal=[('#1b1a18', 'charcoal'), ('#24221f', 'panel'), ('#e6dfd2', 'bone'), ('#77716a', 'dim'), ('#e0794d', 'ember'), ('#9bb0a2', 'sage')], sel='call', preset=None),
 dict(key='paper', name="Printer's Proof", tag='paper, ink and halftone',
  why="A light theme that treats the terminal as a printed page: warm newsprint, near-black ink, vermilion for hearts and emphasis, one blue for secondary ink. Cards are real stock with a hatched drop shadow, labels are inverse strips like a type specimen, and dither shows up as halftone: a diagonal ramp on card backs, a misregistered blue ghost behind the splash spade, a worn rubber stamp for the win. It is the most distinctive and the most editorial, at the cost of leaving the dark-terminal comfort zone.",
  pal=[('#e4dac5', 'newsprint'), ('#f7f1e3', 'stock'), ('#2b2824', 'ink'), ('#8a8272', 'pencil'), ('#c4432b', 'vermilion'), ('#3d5a80', 'proof blue')], sel='raise', preset=1),
 dict(key='pip', name='Pip', tag='a tiny chip-shaped mascot',
  why="Poker as a friendly classroom. Pip is a poker chip with a face, drawn with the same dithered shading as everything else, and the whole UI answers to it: it sleeps on folded seats (zzz), squints sideways while a bot thinks, cheers at showdown, and sits on the splash. Plum background, cream cards, peach accent and a pink for hearts and blush. Seats and buttons use soft quadrant-block corners so everything feels like a sticker. Warmest and most characterful; the risk is tone, so Pip stays out of the way during play.",
  pal=[('#1f1a2e', 'plum'), ('#2a2440', 'berry'), ('#f3e9dc', 'cream'), ('#8179a0', 'lilac'), ('#ffb38a', 'peach'), ('#f28fad', 'blush')], sel='raise', preset=2),
 dict(key='riso', name='Two-Ink', tag='risograph overprint',
  why="Two spot inks, ember orange and cobalt blue, overprinting on near-black stock. Where they overlap you get a third plum colour for free, so the dithering is functional: stack depth bars, the header fade, the overprint-ramp card back, a splash made of two interlocking dithered discs with a cut-out spade. Uppercase section titles, double-line selection frame and offset-shadow '+122' keep it graphic and bold. Punchiest of the four, but two saturated inks need discipline to stay calm during long sessions.",
  pal=[('#14151c', 'carbon'), ('#1d1f2a', 'panel'), ('#e9e3d6', 'paper'), ('#6b6d80', 'slate'), ('#f2643d', 'orange ink'), ('#5a7dfa', 'blue ink')], sel='call', preset=None),
]

CSS = """
:root{color-scheme:dark}
body{margin:0;background:#0e0d0c;color:#d9d3c7;font:15px/1.55 -apple-system,'Segoe UI',Helvetica,Arial,sans-serif}
main{max-width:1100px;margin:0 auto;padding:48px 24px 96px}
h1{font-weight:600;font-size:30px;margin:0 0 6px;letter-spacing:-.01em}
h2{font-weight:600;font-size:24px;margin:0;letter-spacing:-.01em}
.lead{color:#9a948a;max-width:760px}
section.d{margin-top:84px;padding-top:28px;border-top:1px solid #2a2724}
.tag{color:#9a948a;font-size:14px}
.sw{display:flex;gap:10px;flex-wrap:wrap;margin:14px 0 6px}
.sw div{font:12px/1.3 ui-monospace,monospace;color:#9a948a;text-align:left}
.sw b{display:block;width:64px;height:30px;border-radius:4px;border:1px solid #ffffff1c;margin-bottom:4px}
.fig{margin:26px 0 0}
.fig h3{font-size:12px;font-weight:600;color:#8a847a;text-transform:uppercase;letter-spacing:.12em;margin:0 0 8px}
.term{display:inline-block;border-radius:8px;overflow:hidden;box-shadow:0 0 0 1px #ffffff14,0 14px 40px #0008;max-width:100%}
.scroll{overflow-x:auto;padding-bottom:6px}
pre.g{margin:0;padding:0;font:13px/17px 'DejaVu Sans Mono','Cascadia Mono','JetBrains Mono',Menlo,Consolas,monospace;font-variant-ligatures:none;letter-spacing:0;white-space:pre;tab-size:1}
pre.g i{font-style:normal}
table{border-collapse:collapse;margin-top:12px;font-size:14px;width:100%}
td,th{border-bottom:1px solid #2a2724;padding:8px 10px;text-align:left;vertical-align:top}
th{color:#8a847a;font-weight:600;font-size:12px;text-transform:uppercase;letter-spacing:.08em}
.rec{margin-top:18px;border-left:3px solid #e0794d;padding:4px 18px;color:#e6dfd2}
.note{font-size:13px;color:#8a847a;margin-top:6px}
"""

def fig(title, c):
    return '<div class="fig"><h3>%s</h3><div class="scroll"><div class="term">%s</div></div></div>' % (title, render(c))

parts = []
for d in DIRS:
    k = d['key']
    sw = ''.join('<div><b style="background:%s"></b>%s<br>%s</div>' % (h, h, n) for h, n in d['pal'])
    parts.append('<section class="d"><h2>%s</h2><div class="tag">%s</div><p class="lead">%s</p><div class="sw">%s</div>' % (d['name'], d['tag'], d['why'], sw))
    parts.append(fig('1 · Table, mid-hand (120×36) — hero to act, %s selected' % d['sel'], table(k, d['sel'], d['preset'])))
    parts.append(fig('2 · Cards: face-up, board, dithered backs', cards_fig(k)))
    parts.append(fig('3 · Splash / title', splash(k)))
    parts.append(fig('4a · Bot is thinking', thinking(k)))
    parts.append(fig('4b · Win moment', win(k)))
    parts.append('</section>')

compare = """
<section class="d"><h2>Comparison</h2>
<table><tr><th></th><th>Quiet Hours</th><th>Printer's Proof</th><th>Pip</th><th>Two-Ink</th></tr>
<tr><th>Calm during play</th><td>Highest</td><td>High (light bg)</td><td>High, panels add weight</td><td>Medium, bold</td></tr>
<tr><th>Closeness to Claude Code</th><td>Very close</td><td>Far</td><td>Medium</td><td>Far</td></tr>
<tr><th>Dither used for</th><td>card backs, chip, shimmer</td><td>halftone ramps, ghost print</td><td>shading Pip, backs</td><td>overprint, bars, header</td></tr>
<tr><th>Character</th><td>Understated</td><td>Editorial</td><td>Mascot-driven</td><td>Graphic</td></tr>
<tr><th>Build cost (Textual)</th><td>Lowest</td><td>Low; light theme only</td><td>Medium: mascot frames</td><td>Medium: overprint logic</td></tr></table>
<div class="rec"><b>Recommendation.</b> Build the table in Quiet Hours: it is the calmest, cheapest to implement, and the ember accent teaches the eye where to look. Then borrow Pip for the small moments: the splash mascot, the thinking squint, the win cheer and the zzz on folded seats, recolored with the ember and bone palette so it feels like the same app. Keep Printer's Proof as an optional light theme (the halftone card back and win stamp are worth stealing); Two-Ink is the most fun, but demands the most visual discipline.</div>
<p class="note">All art is generated by gen.py with 8×8 Bayer ordered dithering into braille cells (two colours per cell chosen by dominant-colour quantization), so it is a real truecolor character grid. Every mockup row is padded to an exact column count.</p></section>
"""

doc = '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Poker trainer — TUI design directions</title><style>%s\n%s</style></head><body><main><h1>Poker trainer: four TUI directions</h1><p class="lead">Each direction is a real character grid: 120×36 table, braille-dithered art, truecolor fg/bg per cell, block elements and box drawing only. Dither and retro are seasoning: the table stays quiet, and the art lives in card backs, the splash and small moments.</p>%s%s</main></body></html>' % (CSS, '\n'.join('.%s{%s}' % (v, ';'.join(filter(None, ['color:' + k[0], 'background:' + k[1], 'font-weight:700' if 'b' in k[2] else '', 'font-style:italic' if 'i' in k[2] else '']))) for k, v in CLS.items()), ''.join(parts), compare)
open(__import__('os').path.join(__import__('os').path.dirname(__file__), 'index.html'), 'w', encoding='utf-8').write(doc)
print(len(doc), len(CLS))
