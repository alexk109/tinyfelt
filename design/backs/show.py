import png
from gen import *
def blit(rows,x,y,S):
    for j,r in enumerate(rows):
        for i,ch in enumerate(r): S[y+j][x+i]=png.hexrgb(PAL[ch])
S=[[png.hexrgb(T['bg'])]*88 for _ in range(40)]
for k,b in enumerate(['monogram','harlequin','crest']):
    blit(get(b,'splash'),2+k*29,2,S)
    blit(get(b,'showcase'),2+k*29,2,S) if False else None
S2=[[png.hexrgb(T['bg'])]*88 for _ in range(30)]
for k,b in enumerate(['monogram','harlequin','crest']):
    blit(get(b,'showcase'),2+k*29,2,S2)
    blit(get(b,'large'),18+k*29,2,S2); blit(get(b,'medium'),18+k*29,14,S2); blit(get(b,'small'),26+k*29,14,S2)
png.png('splash.png',S,10); png.png('mid.png',S2,10)
