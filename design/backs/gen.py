import json, os
T=json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','v2','theme_B.json'),encoding='utf-8'))
PAL={'.':T['bg'],'p':T['panel'],'r':T['raised'],'f':T['faint'],'a':T['accent'],'d':T['dim']}
OUT=os.path.dirname(os.path.abspath(__file__))
SIZES={'small':(3,2),'medium':(5,4),'large':(7,5),'showcase':(14,10),'splash':(24,16)}

class C:
    def __init__(s,w,h,fill='p'): s.w,s.h=w,h; s.g=[[fill]*w for _ in range(h)]
    def set(s,x,y,c):
        if 0<=x<s.w and 0<=y<s.h and c!='_': s.g[y][x]=c
    def rect(s,x,y,w,h,c):
        for j in range(h):
            for i in range(w): s.set(x+i,y+j,c)
    def frame(s,x,y,w,h,c,corner=None):
        for i in range(w): s.set(x+i,y,c); s.set(x+i,y+h-1,c)
        for j in range(h): s.set(x,y+j,c); s.set(x+w-1,y+j,c)
        if corner is not None:
            for a,b in((x,y),(x+w-1,y),(x,y+h-1),(x+w-1,y+h-1)): s.set(a,b,corner)
    def stamp(s,rows,cx=None,cy=None,x=None,y=None):
        h=len(rows); w=len(rows[0])
        x0=x if x is not None else (s.w-w)//2
        y0=y if y is not None else (s.h-h)//2
        for j,r in enumerate(rows):
            for i,ch in enumerate(r): s.set(x0+i,y0+j,ch)
    def sym(s):  # mirror top-left quadrant to all (D2)
        for y in range(s.h):
            for x in range(s.w):
                sx=min(x,s.w-1-x); sy=min(y,s.h-1-y); s.g[y][x]=s.g[sy][sx]
    def rows(s): return [''.join(r) for r in s.g]

def lattice(c,x0,y0,w,h,n,cols=('r','p'),edge=None,jewel=None):
    """diamond tiles n x n (n even); tile centre = centre of region (D2-symmetric).
    cols=(corner colour, diamond colour)"""
    m=(n-1)/2
    def incell(ix,iy):
        return abs(ix-m)+abs(iy-m)<=n/2
    for j in range(h):
        for i in range(w):
            gx=int(i-(w-1)/2+m+n*1000+0.5); gy=int(j-(h-1)/2+m+n*1000+0.5)
            tx=gx%n; ty=gy%n
            inn=incell(tx,ty)
            ch=cols[1] if inn else cols[0]
            if edge and inn:
                nb=[incell(tx+a,ty+b) for a,b in((1,0),(-1,0),(0,1),(0,-1))]
                if not all(nb): ch=edge
            if jewel and inn and abs(tx-m)<=.5 and abs(ty-m)<=.5: ch=jewel
            c.set(x0+i,y0+j,ch)

def ring_corners(c,ch='.'):
    for a,b in((0,0),(c.w-1,0),(0,c.h-1),(c.w-1,c.h-1)): c.set(a,b,ch)

SPADE5=["__a__","_aaa_","aaaaa","__a__","_aaa_"]
SPADE7=["___a___","__aaa__","_aaaaa_","aaaaaaa","aaaaaaa","_aa_aa_","___a___","__aaa__"]
SPADE9=["____a____","___aaa___","__aaaaa__","_aaaaaaa_","aaaaaaaaa","aaaaaaaaa","_aa_a_aa_","____a____","__aaaaa__"]
def flipv(r): return r[::-1]
def diamond(n,ch,hollow=False):
    n=n if n%2 else n+1
    # diamond n x n (n odd)
    m=n//2; rows=[]
    for j in range(n):
        d=abs(j-m); row=''
        for i in range(n):
            e=abs(i-m)+d
            row+= ch if (e==m if hollow else e<=m) else '_'
        rows.append(row)
    return rows

# ---------------- hand-authored small / medium ----------------
HAND={
 ('monogram','small'):[".f.","faf","faf",".f."],
 ('harlequin','small'):[".f.","fpf","frf",".f."],
 ('crest','small'):[".f.","fap","paf",".f."],
 ('monogram','medium'):[
  ".fff.",
  "fpapf",
  "faaaf",
  "fpapf",
  "fpapf",
  "faaaf",
  "fpapf",
  ".fff."],
 ('harlequin','medium'):[
  ".fff.",
  "frpaf",
  "fprpf",
  "frprf",
  "fprpf",
  "frprf",
  "fprpf",
  ".fff."],
}
# fix crest small to be consistent / harlequin medium: lattice + accent
HAND[('crest','small')]=[".f.","fpf","faf",".f."]
HAND[('crest','medium')]=[
  ".fff.",
  "frprf",
  "fpapf",
  "faaaf",
  "fpapf",
  "fpapf",
  "frprf",
  ".fff."]
HAND[('harlequin','medium')]=[
  ".fff.",
  "frprf",
  "fprpf",
  "frarf",
  "frarf",
  "fprpf",
  "frprf",
  ".fff."]

def base_frame(w,h,inner='p'):
    c=C(w,h,inner); c.frame(0,0,w,h,'f'); ring_corners(c); return c


def corners4(c,x0,y0,x1,y1,ch):
    for a,b in((x0,y0),(x1,y0),(x0,y1),(x1,y1)): c.set(a,b,ch)

def monogram(w,h):
    c=base_frame(w,h)
    if w==14:
        c.frame(2,2,w-4,h-4,'f'); c.rect(3,3,w-6,h-6,'p')
        corners4(c,2,2,w-3,h-3,'a')
        c.stamp(SPADE5,y=5); c.stamp(flipv(SPADE5),y=10)
    elif w==24:
        c.frame(2,2,w-4,h-4,'f'); c.rect(3,3,w-6,h-6,'p')
        corners4(c,2,2,w-3,h-3,'a')
        c.frame(4,4,w-8,h-8,'f'); c.rect(5,5,w-10,h-10,'p'); corners4(c,4,4,w-5,h-5,'a')
        c.stamp(SPADE9,y=7); c.stamp(flipv(SPADE9),y=16)
    return c

def checker(w,h):
    k=2 if w>=14 else 1
    c=C(w,h,'p')
    for y in range(h):
        for x in range(w):
            gx=min(x,w-1-x); gy=min(y,h-1-y)
            c.set(x,y,'r' if ((gx//k)+(gy//k))%2 else 'p')
    c.frame(0,0,w,h,'f'); ring_corners(c)
    if w>=7: corners4(c,1,1,w-2,h-2,'a')
    return c

def harlequin(w,h):
    c=C(w,h,'p')
    lattice(c,1,1,w-2,h-2,6,('r','p'),edge='f',jewel='a')
    c.frame(0,0,w,h,'f'); ring_corners(c)
    corners4(c,1,1,w-2,h-2,'f')
    return c

def crest(w,h):
    c=C(w,h,'p')
    if w==14:
        lattice(c,1,1,w-2,h-2,6,('r','p'),edge='f')
        c.frame(0,0,w,h,'f'); ring_corners(c)
        c.frame(1,1,w-2,h-2,'f'); corners4(c,1,1,w-2,h-2,'a')
        c.stamp(diamond(9,'p'),y=5); c.stamp(diamond(9,'f',True),y=5)
        c.stamp(["__a__","_aaa_","_aaa_","__a__"],y=8)
    elif w==24:
        lattice(c,1,1,w-2,h-2,6,('r','p'),edge='f')
        c.frame(0,0,w,h,'f'); ring_corners(c)
        c.frame(1,1,w-2,h-2,'f'); corners4(c,1,1,w-2,h-2,'a')
        c.frame(2,2,w-4,h-4,'r'); c.frame(3,3,w-6,h-6,'f'); corners4(c,3,3,w-4,h-4,'a')
        c.stamp(diamond(17,'p'),y=7); c.stamp(diamond(17,'f',True),y=7)
        c.stamp(diamond(15,'r',True),y=8)
        c.stamp(SPADE7,y=8); c.stamp(flipv(SPADE7),y=16)
    return c

BUILD={'monogram':monogram,'harlequin':harlequin,'crest':crest,'checker':checker}

def px_size(sz): w,h=SIZES[sz]; return w,h*2

def to_cells_half(rows):
    h=len(rows); out=[]
    for y in range(0,h,2):
        row=[]
        for x in range(len(rows[0])):
            t=PAL[rows[y][x]]; b=PAL[rows[y+1][x]]
            row.append(['█',t,t] if t==b else ['▀',t,b])
        out.append(row)
    return out

QUAD={0:' ',1:'▘',2:'▝',3:'▀',4:'▖',5:'▌',6:'▞',7:'▛',8:'▗',9:'▚',10:'▐',11:'▜',12:'▄',13:'▙',14:'▟',15:'█'}
def to_cells_quad(rows):
    out=[]
    for y in range(0,len(rows),2):
        row=[]
        for x in range(0,len(rows[0]),2):
            px=[rows[y][x],rows[y][x+1],rows[y+1][x],rows[y+1][x+1]]
            cols=sorted(set(px),key=lambda k:-px.count(k))
            # reduce to 2 colours: map extras to nearest by priority (accent wins as fg)
            fgc=cols[0]; bgc=cols[0]
            if len(cols)>1:
                bgc=cols[0]; fgc=cols[1]
                if 'a' in cols: fgc='a'; bgc=[k for k in cols if k!='a'][0]
                elif 'f' in cols and len(cols)>2: fgc='f'; bgc=[k for k in cols if k!='f'][0]
            m=sum((1<<i) for i,k in enumerate(px) if k==fgc)
            if fgc==bgc: row.append(['█',PAL[fgc],PAL[fgc]])
            else: row.append([QUAD[m],PAL[fgc],PAL[bgc]])
        out.append(row)
    return out

def get(back,sz):
    w,h=SIZES[sz]; pw,ph=w,h*2
    if (back,sz) in HAND:
        rows=HAND[(back,sz)]
    else:
        c=BUILD[back](pw,ph)
        if sz=='large': c=build_large(back,pw,ph)
        rows=c.rows()
    assert len(rows)==ph and all(len(r)==pw for r in rows),(back,sz,len(rows),len(rows[0]))
    return rows

def build_large(back,w,h):
    c=BUILD[back](w,h); return c

HAND[('monogram','large')]=[
 ".fffff.","frrrrrf","fra a rf".replace(' ',''),
 "fraaarf","frpapff"[:0] or "frpaprf","frpaprf","fraaarf","frpaprf","frrrrrf",".fffff."]
HAND[('monogram','large')]=[
 ".fffff.",
 "frpappf"[:0] or "frpaprf",
 "fpaaapf",
 "faaaaaf",
 "fppappf",
 "fppappf",
 "faaaaaf",
 "fpaaapf",
 "frpaprf",
 ".fffff."]
HAND[('harlequin','large')]=[
 ".fffff.",
 "frprprf",
 "fprapff"[:0] or "fprpprf"[:0] or "fpraprf",
 "frprprf",
 "fprarpf",
 "fprarpf",
 "frprprf",
 "fpraprf",
 "frprprf",
 ".fffff."]
HAND[('crest','large')]=[
 ".fffff.",
 "farprpf"[:0] or "frprprf",
 "fprpprf"[:0] or "fpraprf",
 "frpaprf",
 "fpaaapf",
 "fpaaapf",
 "frpaprf",
 "fpraprf",
 "frprprf",
 ".fffff."]

HAND[('monogram','medium')]=[".fff.","fpapf","faaaf","fpppf","fpppf","faaaf","fpapf",".fff."]
HAND[('monogram','large')]=[".fffff.","fppappf","fpaaapf","faaaaaf","fpppppf","fpppppf","faaaaaf","fpaaapf","fppappf",".fffff."]
HAND[('checker','small')]=[".f.","frf","fpf",".f."]
if __name__=='__main__':
    for b in BUILD:
        for sz in SIZES:
            print(b,sz)
            print('\n'.join(get(b,sz))); print()
