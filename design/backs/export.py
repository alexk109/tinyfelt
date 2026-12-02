import json,html,shutil
from gen import *

def quad_rows(back):
    w,h=14,10
    c=C(w,h,'p')
    if back=='monogram':
        c.frame(0,0,w,h,'f'); ring_corners(c); c.frame(1,1,w-2,h-2,'r')
        corners4(c,2,2,w-3,h-3,'a')
        c.stamp(SPADE5,y=2)
        for yy in (4,5): c.set(4,yy,'f'); c.set(9,yy,'f')
    else:
        lattice(c,1,1,w-2,h-2,4,('r','p'))
        c.frame(0,0,w,h,'f'); ring_corners(c); c.frame(1,1,w-2,h-2,'f'); corners4(c,1,1,w-2,h-2,'a')
        c.stamp(diamond(7,'p'),y=1+1); c.stamp(diamond(7,'f',True),y=1+1)
        c.stamp(["_a_","aaa","_a_"],y=3)
    return c.rows()

OUTS={}
def save(name,sz,cells):
    d={"name":f"{name}_{sz}","width":len(cells[0]),"height":len(cells),"cells":cells}
    json.dump(d,open(f"{OUT}/{name}_{sz}.json",'w'),ensure_ascii=False)
    OUTS[(name,sz)]=cells
GRIDS={}
for b in BUILD:
    for sz in SIZES:
        rows=get(b,sz); GRIDS[(b,sz)]=rows
        save(b,sz,to_cells_half(rows))
        open(f"{OUT}/{b}_{sz}.txt",'w').write('\n'.join(rows)+'\n')
    q=None
    if q:
        save(b,'large_quad',to_cells_quad(q)); open(f"{OUT}/{b}_large_quad.txt",'w').write('\n'.join(q)+'\n')

# face-up card
def face(w,h,rank='A',suit='♠'):
    rows=[['r']*w*0 for _ in range(0)]
    c=C(w,h*2,'r'); c.frame(0,0,w,h*2,'f'); ring_corners(c)
    cells=to_cells_half(c.rows())
    tx=T['text']; rb=T['raised']
    def put(x,y,ch): 
        if 0<=y<len(cells) and 0<=x<w: cells[y][x]=[ch,tx,rb]
    if w>=7:
        put(1,1,rank); put(w//2,h//2,suit); put(w-2,h-2,rank)
    elif w>=5:
        put(1,1,rank); put(w//2,h//2+0,suit)
    else:
        put(1,0 if h<3 else 1,rank)
    return cells

def span(ch,fg,bg):
    e=html.escape(ch)
    if ch=='▀': st=f"background:linear-gradient({fg} 50%,{bg} 50%);color:{fg}"
    elif ch=='█': st=f"background:{fg};color:{fg}"
    else: st=f"background:{bg};color:{fg}"
    return f'<i style="{st}">{e}</i>'
def pre(cells):
    return '<pre>'+''.join('<div>'+''.join(span(*c) for c in row)+'</div>' for row in cells)+'</pre>'

SZ=['small','medium','large','showcase','splash']
dims={'small':'3×2 cells · 3×4 px','medium':'5×4 · 5×8 px','large':'7×5 · 7×10 px','showcase':'14×10 · 14×20 px','splash':'24×16 · 24×32 px','large_quad':'7×5 cells · quadrant blocks, 14×10 px'}
blurb={'monogram':'Monogram: opposed spades with a clear gap, plain panel ground, framed, ember corners.',
'harlequin':'Harlequin: diamond lattice, ember jewels, stepped border.',
'checker':'Checker: plain 1px (2px at showcase/splash) checkerboard in raised/panel, faint outline, ember corners.','crest':'Crest: harlequin lattice behind a diamond medallion with the spade pair.'}
H=['<!DOCTYPE html><html><head><meta charset="utf-8"><title>Poker card backs</title><style>',
f'body{{background:{T["bg"]};color:{T["text"]};font:14px/1.4 system-ui,sans-serif;margin:24px}}',
f'h1{{font-size:20px}}h2{{font-size:16px;color:{T["accent"]};margin:32px 0 4px}}p{{color:{T["dim"]};margin:2px 0 12px;max-width:70ch}}',
'.row{display:flex;gap:28px;align-items:flex-end;flex-wrap:wrap}.it{text-align:center}.it small{display:block;color:'+T["dim"]+';font-size:11px;margin-top:6px}',
'pre{margin:0;font:16px "DejaVu Sans Mono","Cascadia Mono",Consolas,monospace;display:block}',
'pre div{height:2ch;line-height:2ch;white-space:pre;overflow:hidden}',
'pre i{font-style:normal;display:inline-block;width:1ch;height:2ch;line-height:2ch;vertical-align:top;overflow:hidden}',
'.big pre{font-size:22px}',
'</style></head><body><h1>Card backs, theme B</h1>',
f'<p>Half-block pixels (fg = top pixel, bg = bottom pixel), each cell exactly 1ch wide by 2ch tall so pixels are square. Palette: bg {T["bg"]}, panel {T["panel"]}, raised {T["raised"]}, faint {T["faint"]}, accent {T["accent"]}. Face-up card shown beside each size for scale.</p>']
for b in ['monogram','harlequin','checker']:
    H.append(f'<h2>{b.capitalize()}</h2><p>{blurb[b]}</p><div class="row">')
    for sz in SZ[:3]:
        w,h=SIZES[sz]
        H.append(f'<div class="it big"><div class="row" style="gap:10px">{pre(OUTS[(b,sz)])}{pre(face(w,h))}</div><small>{sz} {dims[sz]}</small></div>')
    if (b,'large_quad') in OUTS:
        H.append(f'<div class="it big"><div class="row" style="gap:10px">{pre(OUTS[(b,"large_quad")])}</div><small>large alt {dims["large_quad"]}</small></div>')
    H.append('</div><div class="row" style="margin-top:18px">')
    for sz in SZ[3:]:
        w,h=SIZES[sz]
        H.append(f'<div class="it"><div class="row" style="gap:10px">{pre(OUTS[(b,sz)])}{pre(face(w,h)) if sz=="showcase" else ""}</div><small>{sz} {dims[sz]}</small></div>')
    H.append('</div>')
H.append('</body></html>')
open(f'{OUT}/preview.html','w').write('\n'.join(H))
shutil.copy(f'{OUT}/preview.html','/mnt/c/Users/alex4/Downloads/poker-cardbacks.html')
