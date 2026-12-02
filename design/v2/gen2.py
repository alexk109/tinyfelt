import html, json
def rgb(h): h=h.lstrip('#'); return tuple(int(h[i:i+2],16) for i in (0,2,4))
def hexc(c): return '#%02x%02x%02x'%tuple(int(round(max(0,min(255,v)))) for v in c)
def mix(a,b,t): A,B=rgb(a),rgb(b); return hexc([A[i]+(B[i]-A[i])*t for i in range(3)])
def lum(h):
    f=lambda v:(v/255/12.92) if v/255<=.03928 else (((v/255)+.055)/1.055)**2.4
    r,g,b=[f(v) for v in rgb(h)]; return .2126*r+.7152*g+.0722*b
def cr(a,b):
    x,y=lum(a),lum(b); x,y=max(x,y),min(x,y); return (x+.05)/(y+.05)

A=dict(name='A · Refined Quiet Hours',bg='#1b1a18',panel='#232120',raised='#2c2926',text='#f1eadc',dim='#a69f93',faint='#6a645c',
 accent='#f2874f',accent2='#8dbac6',good='#93c58b',bad='#f06d5d',suit_spade='#f1eadc',suit_heart='#f06d5d',suit_diamond='#f06d5d',suit_club='#f1eadc',
 selection_bg='#3b2a1f',style='soft',four=False)
B=dict(name='B · Edgier',bg='#121110',panel='#1a1918',raised='#262321',text='#f8f2e6',dim='#aaa397',faint='#5e5952',
 accent='#ff6a1f',accent2='#4fd0e0',good='#9be070',bad='#ff4a5c',suit_spade='#f8f2e6',suit_heart='#ff4a5c',suit_diamond='#5ba8ff',suit_club='#6fd69a',
 selection_bg='#3d1c0c',style='sharp',four=True)
TOK=['bg','panel','raised','text','dim','faint','accent','accent2','good','bad','suit_spade','suit_heart','suit_diamond','suit_club','selection_bg']
for T in (A,B):
    T['edge']=mix(T['dim'],T['bg'],.45)
    T['hot']=mix(T['accent'],'#ffffff',.45)
    T['shadow']=mix(T['accent'],T['bg'],.62)

def pairs(T):
    return [('text on bg','text','bg',7),('text on panel','text','panel',7),('text on raised','text','raised',7),
     ('dim on bg','dim','bg',4.5),('dim on panel','dim','panel',4.5),('dim on raised','dim','raised',4.5),
     ('accent on bg','accent','bg',4.5),('accent on selection','accent','selection_bg',4.5),('bg on accent (button)','bg','accent',4.5),
     ('accent2 on bg','accent2','bg',4.5),('good on bg','good','bg',4.5),('bad on bg','bad','bg',4.5),
     ('heart on raised','suit_heart','raised',4.5),('diamond on raised','suit_diamond','raised',4.5),('club on raised','suit_club','raised',4.5),
     ('spade on raised','suit_spade','raised',4.5),('faint on bg (decor only)','faint','bg',0)]
for T in (A,B):
    for n,f,b,t in pairs(T):
        r=cr(T[f],T[b])
        if t and r<t: print('FAIL',T['name'],n,round(r,2))

# ---------- grid ----------
CLS={}
def cls(k):
    if k not in CLS: CLS[k]='c%d'%len(CLS)
    return CLS[k]
class C:
    def __init__(s,w,h,T,bg=None):
        s.w,s.h,s.T=w,h,T; s.bg=bg or T['bg']
        s.g=[[[' ',T['text'],s.bg,''] for _ in range(w)] for _ in range(h)]
    def put(s,x,y,t,fg=None,bg=None,st=''):
        for i,ch in enumerate(t):
            if 0<=x+i<s.w and 0<=y<s.h:
                c=s.g[y][x+i]; c[0]=ch; c[1]=fg or s.T['text']; c[3]=st
                if bg: c[2]=bg
    def cen(s,y,t,fg=None,bg=None,st='',x0=0,w=None):
        w=w or s.w; s.put(x0+(w-len(t))//2,y,t,fg,bg,st)
    def rect(s,x,y,w,h,bg):
        for j in range(h):
            for i in range(w):
                if 0<=x+i<s.w and 0<=y+j<s.h: s.g[y+j][x+i][2]=bg; s.g[y+j][x+i][0]=' '
    def box(s,x,y,w,h,fg,kind='round',bg=None):
        tl,tr,bl,br,hh,vv={'round':'╭╮╰╯─│','light':'┌┐└┘─│','dash':'┌┐└┘┈┊','double':'╔╗╚╝═║'}[kind]
        for i in range(1,w-1): s.put(x+i,y,hh,fg,bg); s.put(x+i,y+h-1,hh,fg,bg)
        for j in range(1,h-1): s.put(x,y+j,vv,fg,bg); s.put(x+w-1,y+j,vv,fg,bg)
        s.put(x,y,tl,fg,bg); s.put(x+w-1,y,tr,fg,bg); s.put(x,y+h-1,bl,fg,bg); s.put(x+w-1,y+h-1,br,fg,bg)
    def bgat(s,x,y): return s.g[y][x][2]
def render(c,cap=None):
    out=[]
    for r in c.g:
        runs=[];cur=None
        for ch,f,b,st in r:
            k=(f,b,st)
            if cur and cur[0]==k: cur[1].append(ch)
            else: cur=[k,[ch]]; runs.append(cur)
        out.append(''.join('<i class="%s">%s</i>'%(cls(k),html.escape(''.join(t))) for k,t in runs))
    h='<pre class="g" style="background:%s">%s</pre>'%(c.bg,'\n'.join(out))
    return '<figure>%s%s</figure>'%(h,'<figcaption>%s</figcaption>'%cap if cap else '')

# ---------- cards ----------
SUITS={'S':'♠','H':'♥','D':'♦','C':'♣'}
def suitcol(T,s,four=None):
    four=T['four'] if four is None else four
    if four: return T['suit_'+{'S':'spade','H':'heart','D':'diamond','C':'club'}[s]]
    return T['suit_heart'] if s in 'HD' else T['suit_spade']
def kind(T): return 'round' if T['style']=='soft' else 'light'
def front(c,x,y,r,s,four=None,dim=False):
    T=c.T; sc=suitcol(T,s,four); rr='10' if r=='T' else r
    if dim: sc=mix(sc,T['raised'],.55)
    c.rect(x,y,7,5,T['raised']); c.box(x,y,7,5,T['edge'],kind(T),T['raised'])
    c.put(x+1,y+1,rr,sc,None,'b'); c.put(x+3,y+2,SUITS[s],sc,None,'b'); c.put(x+6-len(rr),y+3,rr,sc,None,'b')
def back(c,x,y,opt):
    T=c.T; R=T['raised']; c.rect(x,y,7,5,R)
    if opt==1:
        c.box(x,y,7,5,T['edge'],kind(T),R)
        for j,t in enumerate([' ◢█◣ ',' ███ ',' ◥█◤ ']): c.put(x+1,y+1+j,t,T['accent'],R)
    elif opt==2:
        tint=mix(T['accent'],T['bg'],.80); c.rect(x,y,7,5,tint)
        c.box(x,y,7,5,mix(T['accent'],T['bg'],.45),kind(T),tint)
        c.put(x+3,y+2,'♠',T['accent'],tint,'b')
        for a,b in((1,1),(5,1),(1,3),(5,3)): c.put(x+a,y+b,'·',mix(T['accent'],T['bg'],.45),tint)
    else:
        alt=mix(R,T['text'],.075)
        for j in range(3):
            for i in range(5): c.g[y+1+j][x+1+i][2]=alt if ((i+1)//2+j)%2 else R
        c.box(x,y,7,5,T['edge'],kind(T))
        for j in range(5):
            for i in range(7):
                if j in(0,4) or i in(0,6): c.g[y+j][x+i][2]=R
        c.put(x+2,y+2,' ◆ ',T['accent'],T['panel'],'b')
def sback(c,x,y,opt):
    T=c.T; R=T['raised']; c.rect(x,y,5,3,R)
    if opt==1: c.box(x,y,5,3,T['edge'],kind(T),R); c.put(x+1,y+1,'▐█▌',T['accent'],R)
    elif opt==2:
        t=mix(T['accent'],T['bg'],.80); c.rect(x,y,5,3,t); c.box(x,y,5,3,mix(T['accent'],T['bg'],.45),kind(T),t); c.put(x+2,y+1,'♠',T['accent'],t,'b')
    else:
        alt=mix(R,T['text'],.075); c.box(x,y,5,3,T['edge'],kind(T),R)
        c.put(x+1,y+1,' ◆ ',T['accent'],T['panel'],'b')
def slot(c,x,y): c.box(x,y,7,5,T_f(c),'dash')
def T_f(c): return c.T['faint']

# ---------- big pixel numerals ----------
G={}
def defg(ch,rows): G[ch]=rows.split()
defg('0','.###. #...# #..## #.#.# ##..# #...# .###.');defg('1','..#.. .##.. ..#.. ..#.. ..#.. ..#.. .###.')
defg('2','.###. #...# ....# ...#. ..#.. .#... #####');defg('3','.###. #...# ....# ..##. ....# #...# .###.')
defg('4','...#. ..##. .#.#. #..#. ##### ...#. ...#.');defg('5','##### #.... ####. ....# ....# #...# .###.')
defg('6','..##. .#... #.... ####. #...# #...# .###.');defg('7','##### ....# ...#. ..#.. .#... .#... .#...')
defg('8','.###. #...# #...# .###. #...# #...# .###.');defg('9','.###. #...# #...# .#### ....# ...#. .##..')
defg('+','..... ..#.. ..#.. ##### ..#.. ..#.. .....');defg('−','..... ..... ..... ##### ..... ..... .....')
defg('.','.. .. .. .. .. ## ##');defg('b','#.... #.... ####. #...# #...# #...# ####.')
def gw(t,s): return sum(len(G[ch][0]) for ch in t)*s+(len(t)-1)*s
class PX:
    def __init__(s,w,h): s.w,s.h=w,h*2; s.p=[[None]*w for _ in range(s.h)]
    def text(s,t,x,y,sc,col):  # x in cols, y in half rows; pixel = sc cols x sc half-rows
        for ch in t:
            g=G[ch]
            for j,row in enumerate(g):
                for i,v in enumerate(row):
                    if v=='#':
                        for dy in range(sc):
                            for dx in range(sc):
                                X,Y=x+i*sc+dx,y+j*sc+dy
                                if 0<=X<s.w and 0<=Y<s.h: s.p[Y][X]=col
            x+=(len(g[0])+1)*sc
    def blit(s,c,x0,y0):
        for cy in range(s.h//2):
            for cx in range(s.w):
                t,b=s.p[cy*2][cx],s.p[cy*2+1][cx]
                if t is None and b is None: continue
                X,Y=x0+cx,y0+cy
                if not(0<=X<c.w and 0<=Y<c.h): continue
                cell=c.g[Y][X]; cell[3]=''
                if t and b:
                    if t==b: cell[0]='█';cell[1]=t
                    else: cell[0]='▀';cell[1]=t;cell[2]=b
                elif t: cell[0]='▀';cell[1]=t
                else: cell[0]='▄';cell[1]=b
def bignum(c,t,cx,y,sc,fill,shadow=None,off=None,glow=None):
    w=gw(t,sc); off=off or (sc,sc)
    px=PX(w+off[0]+2,(7*sc+off[1]+1)//2+1)
    if shadow: px.text(t,off[0],off[1],sc,shadow)
    px.text(t,0,0,sc,fill)
    px.blit(c,cx-w//2,y)
    return w

# ---------- table ----------
def seat(c,x,y,name,stack,act=None,folded=False,dealer=False,opt=1,thinking=False):
    T=c.T; col=T['faint'] if folded else T['text']
    if thinking: c.put(x,y,'▸ '+name,T['accent'],None,'b')
    else: c.put(x,y,name,col,None,'b')
    if dealer: c.put(x+len(name)+(2 if thinking else 1)+0,y,' D ' if T['style']=='sharp' else ' D ',T['bg'],T['dim'],'b')
    c.put(x,y+1,stack,T['faint'] if folded else T['dim'])
    if folded: 
        c.put(x,y+2,'╌╌╌╌╌',T['faint']); c.put(x+7,y+2,'fold',T['faint'])
    else:
        sback(c,x,y+2,opt); sback(c,x+6,y+2,opt)
        if act: c.put(x+13,y+3,act,T['text'] if not thinking else T['accent'],None,'b' if not thinking else '')
def table(T,opt=1):
    c=C(120,36,T); S=T['style']=='sharp'; U=(lambda s:s.upper()) if S else (lambda s:s)
    c.put(2,0,U("Hold'em")+'  ·  '+U('no limit')+'  ·  blinds 5/10',T['dim']); c.put(94,0,'hand 42  ·  '+U('turn'),T['dim'])
    c.put(2,1,('─' if S else '╌')*116,T['faint'])
    seat(c,8,3,'Mara','1,120','call 40',opt=opt)
    seat(c,88,3,'Dex','860','raise 40',dealer=True,opt=opt)
    seat(c,3,13,'Iris','2,010',folded=True)
    seat(c,94,13,'Bo','440','call 40',opt=opt)
    c.box(35,7,50,13,T['faint'],kind(T))
    c.put(56,8,U('pot'),T['dim']); c.put(60,8,'184',T['accent'],None,'b')
    bx=40
    for i,(r,s) in enumerate([('K','H'),('7','S'),('2','C'),('9','D')]): front(c,bx+i*8,10,r,s)
    slot(c,bx+32,10)
    c.cen(16,'40 to call  ·  pot odds 4.6 to 1',T['dim'],x0=35,w=50)
    # hero
    c.put(54,22,'▸ You',T['accent'],None,'b'); c.put(61,22,'1,240',T['dim'])
    front(c,52,23,'A','S'); front(c,60,23,'K','D')
    c.put(69,25,'pair of kings',T['dim']); c.put(69,26,'ace kicker',T['faint'])
    # action bar
    btns=[('Fold','f'),('Call 40','c'),('Raise','r')]
    x=40;y=30
    for i,(t,k) in enumerate(btns):
        sel=(i==2); lab=U(t)
        if sel:
            if S: c.put(x,y,'▌',T['accent']);c.put(x+1,y,' %s  %s '%(lab,k),T['bg'],T['accent'],'b');c.put(x+len(lab)+6,y,'▐',T['accent']); w=len(lab)+7
            else: c.put(x,y,' %s  %s '%(lab,k),T['bg'],T['accent'],'b'); w=len(lab)+6
        else:
            c.put(x,y,(' ' if not S else '▌')+lab+'  ',T['text'],T['raised'],'b'); c.put(x+len(lab)+3,y,k,T['dim'],T['raised']); c.put(x+len(lab)+4,y,' '+('▐' if S else ''),T['dim'],T['raised'])
            w=len(lab)+6
        x+=w+3
    # presets
    c.put(30,32,U('raise to'),T['dim'])
    ps=[('½ pot','92'),('¾ pot','138'),('pot','184'),('2×','368'),('all-in','1,240')]
    x=40
    for i,(a,b) in enumerate(ps):
        t=' %s %s '%(a,b)
        if i==1: c.put(x,32,t,T['accent'],T['selection_bg'],'b')
        else: c.put(x,32,t,T['dim'])
        x+=len(t)+1
    c.put(2,35,'← → choose  ·  ↑ ↓ size  ·  ⏎ confirm  ·  f fold  c call  r raise  ·  ? help',T['faint'])
    c.put(103,35,'esc  menu',T['faint'])
    return c

# ---------- pieces ----------
def cards_showcase(T,four):
    c=C(76,6,T)
    for i,(r,s) in enumerate([('A','S'),('K','H'),('Q','D'),('J','C'),('T','S'),('9','H'),('5','D'),('2','C')]): front(c,i*9,0,r,s,four)
    return c
def backs_showcase(T):
    c=C(112,9,T)
    for o in (1,2,3):
        x=(o-1)*36
        back(c,x,0,o); sback(c,x+10,0,o); sback(c,x+16,0,o)
        front(c,x+24,0,'A','S')
        sback(c,x+10,4,o) if False else None
        c.put(x,6,['1  Lozenge','2  Monogram','3  Harlequin'][o-1],T['text'],None,'b')
        c.put(x,7,['ember diamond on charcoal','tinted ember slab, spade mark','two-tone tiles, ember centre'][o-1],T['dim'])
    return c
def win_frame(T,t,mode,label):
    c=C(56,12,T); y=2; cx=28
    if mode=='count': bignum(c,t,cx,y,2,mix(T['accent'],T['bg'],label))
    elif mode=='pop':
        bignum(c,t,cx-1,y,2,T['hot'],T['shadow'],(4,2))
        for (x,yy,ch,cc) in [(3,1,'✦',T['accent']),(52,2,'·',T['accent']),(6,10,'·',T['dim']),(50,10,'✦',T['accent']),(1,6,'+',T['dim']),(54,7,'·',T['accent'])]: c.put(x,yy,ch,cc)
    elif mode=='over':
        bignum(c,t,cx,y,2,mix(T['accent'],T['hot'],.4),T['shadow'],(3,2)); 
        for (x,yy,ch,cc) in [(4,1,'·',T['accent']),(52,9,'·',T['dim'])]: c.put(x,yy,ch,cc)
    else: bignum(c,t,cx,y,2,T['accent'],T['shadow'],(2,2))
    return c
def win_rest(T):
    c=C(76,20,T)
    c.cen(0,'pot 244  →  you',T['dim'])
    bignum(c,'+122',38,2,2,T['accent'],T['shadow'],(2,2))
    c.cen(10,'Pair of kings beats two pair',T['text'],None,'b')
    c.cen(11,'stack  1,242  →  1,364',T['dim'])
    for i,(r,s) in enumerate([('K','H'),('7','S'),('2','C'),('9','D'),('Q','H')]): front(c,18+i*8,13,r,s,dim=True)
    c.cen(19,'⏎ next hand',T['faint'])
    return c
def win_small(T):
    c=C(76,13,T)
    c.put(2,0,'small pot  (< 5 bb)   scale 1, no pop, no shadow',T['dim'])
    x=2
    for t in('+34','+2.5b'): 
        w=bignum(c,t,x+gw(t,1)//2,2,1,T['accent']); x+=w+10
    c.put(40,2,'',T['dim'])
    c.put(2,7,'medium pot (5-20 bb)  scale 1 and hot flash for one frame',T['dim'])
    bignum(c,'+86',2+gw('+86',1)//2,9,1,T['hot']); bignum(c,'+86',28+gw('+86',1)//2,9,1,T['accent'])
    c.put(50,10,'← flash   → rest',T['faint'])
    return c
def loss(T):
    c=C(76,16,T)
    mt=mix(T['bad'],T['bg'],.45); ms=mix(T['bad'],T['bg'],.78)
    c.put(2,0,'loss  (no pop, no shadow, drops one row, quiet)',T['dim'])
    bignum(c,'−60',20,1,2,mix(T['bad'],T['bg'],.7)); bignum(c,'−60',58,2,2,mt,ms,(2,2))
    c.put(2,10,'frame 1: fade in        frame 2: settle one row lower',T['faint'])
    c.put(2,12,'small:',T['dim']); bignum(c,'−12',2+gw('−12',1)//2+14,12,1,mt)
    return c
def thinking(T):
    c=C(60,9,T)
    spin='⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏'; txt='Mara is thinking'
    for f in range(6):
        pos=f*3; y=f
        c.put(1,y,spin[f],T['accent'])
        for i,ch in enumerate(txt):
            d=abs(i-pos); col=mix(T['text'],T['dim'],min(1,d/4.0)) if d<=4 else T['dim']
            c.put(3+i,y,ch,col)
        c.put(21,y,'·'*(f%3+1)+' '*2,T['dim'])
        c.put(40,y,'t = %d ms'%(f*120),T['faint'])
    return c
def thinking_seat(T):
    c=C(40,6,T); seat(c,2,0,'Mara','1,120','thinking ···',thinking=True); 
    c.put(30,0,'⠹',T['accent']); return c
def settings(T):
    c=C(120,34,T)
    c.put(14,2,'Settings',T['text'],None,'b'); c.put(14,3,'tune the table. changes apply at once.',T['dim'])
    rows=[('Theme','Quiet Hours A'),('Deck','Four-color'),('Card back','Lozenge'),('Win moment','Full'),('Bot speed','Normal'),('Blinds','5 / 10'),('Starting stack','100 bb'),('Pot odds hint','On')]
    sel=2
    for i,(l,v) in enumerate(rows):
        y=6+i*2
        if i==sel:
            c.rect(12,y,96,1,T['selection_bg']); c.put(12,y,'▌',T['accent'],T['selection_bg']); c.put(16,y,l,T['accent'],T['selection_bg'],'b')
            c.put(60,y,'‹',T['accent'],T['selection_bg'],'b'); c.cen(y,v,T['text'],T['selection_bg'],'b',x0=62,w=16); c.put(78,y,'›',T['accent'],T['selection_bg'],'b')
        else:
            c.put(16,y,l,T['text']); c.put(60,y,'‹',T['faint']); c.cen(y,v,T['dim'],x0=62,w=16); c.put(78,y,'›',T['faint'])
    c.put(14,24,'preview',T['dim'])
    back(c,14,25,1); front(c,22,25,'A','S'); front(c,30,25,'K','D'); front(c,38,25,'Q','H'); front(c,46,25,'J','C')
    c.put(14,32,'← → change  ·  ↑ ↓ move  ·  esc back',T['faint'])
    return c
def splash(T):
    c=C(120,36,T)
    c.box(38,4,44,17,T['faint'],'dash')
    c.cen(11,'[ joker logo goes here ]',T['dim'],x0=38,w=44); c.cen(12,'44 × 17 cells · half-blocks + braille · truecolor',T['faint'],x0=38,w=44)
    c.cen(24,'p o k e r   t r a i n e r',T['text'],st='b'); c.cen(26,'learn the odds. keep the calm.',T['dim'])
    c.cen(30,'▸ press enter to deal',T['accent'],st='b'); c.cen(31,'s  settings    q  quit',T['faint'])
    c.put(2,35,'v0.1',T['faint']); c.put(100,35,'ctrl+c to quit',T['faint'])
    return c

# ---------- html ----------
def swatches(T):
    h='<div class="sw">'
    for k in TOK:
        v=T[k]; fg='#000' if lum(v)>.3 else '#fff'
        h+='<div class="s" style="background:%s;color:%s"><b>%s</b><span>%s</span></div>'%(v,fg,k,v)
    h+='</div><table class="cr"><tr><th>pair</th><th>ratio</th><th>target</th><th>sample</th></tr>'
    for n,f,b,t in pairs(T):
        r=cr(T[f],T[b]); ok=(not t) or r>=t
        h+='<tr><td>%s</td><td class="%s">%.2f : 1</td><td>%s</td><td><span style="color:%s;background:%s;padding:1px 8px;font-family:monospace">Hold\'em 184 ♥♠</span></td></tr>'%(n,'ok' if ok else 'no',r,('≥ %s'%t) if t else '—',T[f],T[b])
    return h+'</table>'
def frames(cs,labels):
    return '<div class="fr">'+''.join(render(c,l) for c,l in zip(cs,labels))+'</div>'

CSS="""
:root{color-scheme:dark}
body{margin:0;background:#0d0c0b;color:#d8d2c6;font:15px/1.6 -apple-system,'Segoe UI',Helvetica,Arial,sans-serif}
main{max-width:1120px;margin:0 auto;padding:48px 24px 110px}
h1{font-size:30px;margin:0 0 6px}h2{font-size:23px;margin:70px 0 6px;padding-top:26px;border-top:1px solid #2a2724}h3{font-size:16px;margin:30px 0 8px;color:#e8e1d3}
p,.lead{color:#a39d92;max-width:780px}
pre.g{margin:0;padding:0;font:14px/16px 'DejaVu Sans Mono','Cascadia Mono','JetBrains Mono',Menlo,Consolas,monospace;font-variant-ligatures:none;white-space:pre;display:inline-block;border-radius:2px}
pre.g i{font-style:normal}
figure{margin:0 0 14px;display:inline-block;vertical-align:top}
figcaption{font:12px/1.4 monospace;color:#8a847a;margin-top:6px}
.fr{display:flex;flex-wrap:wrap;gap:6px 22px}
.sw{display:grid;grid-template-columns:repeat(5,1fr);gap:6px;margin:12px 0}
.s{padding:10px;font:12px/1.4 monospace;display:flex;flex-direction:column;border-radius:3px}.s b{font-size:12px}
table.cr{border-collapse:collapse;font:12.5px/1.5 monospace;margin:8px 0 22px;color:#bdb7ab}
table.cr td,table.cr th{padding:3px 14px 3px 0;text-align:left;border-bottom:1px solid #26231f}
.ok{color:#93c58b}.no{color:#f06d5d}
.rec{margin-top:40px;padding:22px 26px;border:1px solid #3a2a1f;background:#17130f;border-radius:4px;color:#d8d2c6;max-width:900px}
code{font-family:monospace;color:#e8b08a}
"""
def build():
    body=[]
    body.append("<h1>Poker TUI · design v2</h1><p class='lead'>Quiet Hours, revised: new palette (contrast computed, not eyeballed), three flat card backs with no dither, a block-numeral win moment, and the supporting screens. Every mockup is an exact character grid: monospace cells, truecolor fg/bg, box drawing, block elements, braille. Table grids are 120×36.</p>")
    body.append("<h2>1 · Palettes</h2><p>Both keep one ember accent; B pushes it hotter, darkens the ground, squares the corners, uses caps for labels, and turns on the four-colour deck. A and B also show a pale cool secondary (<code>accent2</code>) that is reserved for one job: the thinking shimmer / hints, never for suits or buttons.</p>")
    for T in (A,B): body.append('<h3>%s</h3>'%T['name']+swatches(T))
    body.append("<h2>2 · The table, mid-hand</h2><p>Hero to act; action bar with Raise selected, presets row under it. Accent is only used on: your name, the pot figure, the selected button, the selected preset. Everything else is bone, dim or faint.</p>")
    body.append('<h3>A · refined, soft corners, two-colour deck, card back 1</h3>'+render(table(A,1)))
    body.append('<h3>B · edgier, square corners, caps, four-colour deck, card back 3</h3>'+render(table(B,3)))
    body.append("<h2>3 · Cards</h2><h3>Fronts · A, two-colour deck</h3>"+render(cards_showcase(A,False))+"<h3>Fronts · A palette, four-colour deck</h3>"+render(cards_showcase(A,True)))
    A4=dict(A); A4['four']=True; A4['suit_diamond']='#6aa6dd'; A4['suit_club']='#86bf8f'
    body[-1]=body[-1].replace('','')
    body.append("<h3>Fronts · B, four-colour deck</h3>"+render(cards_showcase(B,True)))
    body.append("<p>Four-colour is muted so the table stays calm: blue diamonds and green clubs both clear 4.5:1 on the card face. Rank and suit share a colour, so ♥/♦ read in one glance even at 7×5.</p>")
    body.append("<h3>Card backs · full size (7×5) and seat size (5×3 ×2), shown on palette A; then B</h3>"+render(backs_showcase(A))+render(backs_showcase(B)))
    body.append("<p>No dither anywhere. 1 Lozenge is the quietest (outline + one ember mark). 2 Monogram is the boldest (a tinted slab you can spot across the room). 3 Harlequin has the most texture but uses only flat background-colour cells, so it stays clean and cheap to render.</p>")
    body.append("<h2>4 · Win moment</h2><p>Block numerals: 5×7 pixel font, drawn with half-blocks (<code>▀ ▄ █</code>, fg=top pixel, bg=bottom pixel) so each pixel is square. Glyphs 0–9 + − . b. Big = 2 cols × 1 row per pixel (46 cols for +122). Total animation ~420 ms at 6 frames; counts up with ease-out, pops one frame with hot colour and a deep shadow (4,2), overshoots, then settles on a (2,2) offset shadow.</p>")
    ws=[('+18','count',.3),('+67','count',.55),('+122','count',.8),('+122','pop',0),('+122','over',0),('+122','rest',0)]
    for T in (A,B):
        body.append('<h3>%s: frames (0, 60, 120, 180, 240, 420 ms)</h3>'%T['name']); 
        body.append(frames([win_frame(T,t,m,l) for t,m,l in ws],['1 · count %d ms'%i for i in (0,60)]+['3 · count 120 ms','4 · pop 180 ms','5 · overshoot 240 ms','6 · rest (held)']))
    body.append('<h3>Resting state in context (A)</h3>'+render(win_rest(A))+'<h3>Small / medium pots (A)</h3>'+render(win_small(A))+'<h3>Loss, muted (A)</h3>'+render(loss(A)))
    body.append('<h3>Loss + small, B</h3>'+render(loss(B))+render(win_small(B)))
    body.append("<h2>5 · Thinking indicator</h2><p>Braille spinner plus a bone highlight that sweeps across dim text; dots cycle. Accent only marks whose turn it is.</p>")
    body.append(frames([thinking(A),thinking_seat(A)],['A · sweep frames','A · on the seat'])+frames([thinking(B),thinking_seat(B)],['B','B']))
    body.append("<h2>6 · Settings</h2>"+render(settings(A),'A · selected row in accent on selection_bg, ‹ › arrows')+render(settings(B),'B'))
    body.append("<h2>7 · Splash</h2>"+render(splash(A),'A · dashed box reserves the joker logo (44×17)')+render(splash(B),'B'))
    body.append("""<div class="rec"><b>Recommendation.</b> Ship <b>palette B's ground and accent with A's softness</b>: B's #ff6a1f ember and darker charcoal give the contrast you asked for, but square corners and caps start to feel shouty in a two-hour session, so keep A's rounded boxes and sentence case. Make the <b>four-colour deck the default</b> (muted, all suits ≥ 4.5:1) with two-colour as a setting. Pick card back <b>1 Lozenge</b> for play and offer 2 and 3 in settings. Use the full win moment for pots over 20 bb, the small one below, and the muted drop for losses; the win animation should be skippable with any key. Theme tokens are in <code>theme_A.json</code> and <code>theme_B.json</code>.</div>""")
    css=CSS+''.join('.%s{color:%s;background:%s%s}'%(n,f,b,(';font-weight:700' if 'b' in st else '')) for (f,b,st),n in CLS.items())
    return '<!DOCTYPE html><html><head><meta charset="utf-8"><title>Poker TUI design v2</title><style>%s</style></head><body><main>%s</main></body></html>'%(css,''.join(body))
open('index.html','w').write(build())
for T,n in((A,'A'),(B,'B')):
    d={k:T[k] for k in TOK}; d['suit_diamond_2c']=T['suit_heart']; d['suit_club_2c']=T['suit_spade']
    d['note']='suit_diamond/suit_club are the four-color values; *_2c are the two-color deck values'
    json.dump(d,open('theme_%s.json'%n,'w'),indent=2)
for T in (A,B):
    print(T['name'],{n:round(cr(T[f],T[b]),2) for n,f,b,t in pairs(T) if n in('text on bg','dim on bg','dim on raised','accent on bg','bg on accent (button)')})
