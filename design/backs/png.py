import zlib,struct
def png(path,pix,scale=1):
    h=len(pix); w=len(pix[0])
    raw=b''
    for row in pix:
        line=b''.join(bytes(c)*scale for c in row)
        raw+=(b'\x00'+line)*scale
    def ch(t,d): 
        x=struct.pack('>I',len(d))+t+d; return x+struct.pack('>I',zlib.crc32(t+d)&0xffffffff)
    open(path,'wb').write(b'\x89PNG\r\n\x1a\n'+ch(b'IHDR',struct.pack('>IIBBBBB',w*scale,h*scale,8,2,0,0,0))+ch(b'IDAT',zlib.compress(raw))+ch(b'IEND',b''))
def hexrgb(h): return tuple(int(h[i:i+2],16) for i in (1,3,5))
