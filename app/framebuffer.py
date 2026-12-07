"""Owned synthetic XRGB8888 framebuffer, explicit stride; no DRM access."""
import struct,zlib
FONT={
'#':[10,31,10,10,31,10,0],' ':[0,0,0,0,0,0,0],'-':[0,0,0,31,0,0,0],'.':[0,0,0,0,0,12,12],':':[0,12,12,0,12,12,0],'/':[1,2,2,4,8,8,16],'%':[17,2,4,8,16,17,0],'+':[0,4,4,31,4,4,0],
'0':[14,17,19,21,25,17,14],'1':[4,12,4,4,4,4,14],'2':[14,17,1,2,4,8,31],'3':[30,1,1,14,1,1,30],'4':[2,6,10,18,31,2,2],'5':[31,16,16,30,1,1,30],'6':[14,16,16,30,17,17,14],'7':[31,1,2,4,8,8,8],'8':[14,17,17,14,17,17,14],'9':[14,17,17,15,1,1,14],
'A':[14,17,17,31,17,17,17],'B':[30,17,17,30,17,17,30],'C':[14,17,16,16,16,17,14],'D':[30,17,17,17,17,17,30],'E':[31,16,16,30,16,16,31],'F':[31,16,16,30,16,16,16],'G':[14,17,16,23,17,17,15],'H':[17,17,17,31,17,17,17],'I':[31,4,4,4,4,4,31],'J':[7,2,2,2,18,18,12],'K':[17,18,20,24,20,18,17],'L':[16,16,16,16,16,16,31],'M':[17,27,21,21,17,17,17],'N':[17,25,25,21,19,19,17],'O':[14,17,17,17,17,17,14],'P':[30,17,17,30,16,16,16],'Q':[14,17,17,17,21,18,13],'R':[30,17,17,30,20,18,17],'S':[15,16,16,14,1,1,30],'T':[31,4,4,4,4,4,4],'U':[17,17,17,17,17,17,14],'V':[17,17,17,17,17,10,4],'W':[17,17,17,21,21,21,10],'X':[17,17,10,4,10,17,17],'Y':[17,17,10,4,4,4,4],'Z':[31,1,2,4,8,16,31]}
class Frame:
    def __init__(self,w,h,pitch=None):
        self.width=int(w);self.height=int(h);self.pitch=int(w*4 if pitch is None else pitch)
        if not 1<=self.width<=4096 or not 1<=self.height<=4096 or self.pitch<self.width*4 or self.pitch%4:raise ValueError('invalid framebuffer geometry')
        self.data=bytearray(self.pitch*self.height)
    def rect(self,x,y,w,h,color):
        x1=max(0,int(x));y1=max(0,int(y));x2=min(self.width,int(x+w));y2=min(self.height,int(y+h))
        if x1>=x2 or y1>=y2:return
        pixel=bytes((color&255,(color>>8)&255,(color>>16)&255,0));row=pixel*(x2-x1)
        for j in range(y1,y2):
            p=j*self.pitch+x1*4;self.data[p:p+len(row)]=row
    def text(self,x,y,text,scale,color):
        for c in str(text).upper():
            rows=FONT.get(c,FONT[' '])
            for yy,row in enumerate(rows):
                for xx in range(5):
                    if row&(1<<(4-xx)):self.rect(x+xx*scale,y+yy*scale,scale,scale,color)
            x+=6*scale
    def png(self):
        rows=[]
        for y in range(self.height):
            r=bytearray([0]);row=self.data[y*self.pitch:y*self.pitch+self.width*4]
            for x in range(0,len(row),4):r.extend((row[x+2],row[x+1],row[x]))
            rows.append(r)
        def chunk(name,data):return struct.pack('>I',len(data))+name+data+struct.pack('>I',zlib.crc32(name+data)&0xffffffff)
        return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',self.width,self.height,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(b''.join(rows),6))+chunk(b'IEND',b'')

def rotate(source,degrees,pitch=None):
    """Create a new XRGB8888 frame with an explicitly selected rotation.

    The caller must determine the display orientation; no device is queried.
    """
    if degrees not in (0,90,180,270):raise ValueError('rotation must be 0, 90, 180 or 270')
    w,h=source.width,source.height
    target=Frame(h if degrees in (90,270) else w,w if degrees in (90,270) else h,pitch)
    for y in range(h):
        for x in range(w):
            if degrees==0:dx,dy=x,y
            elif degrees==90:dx,dy=h-1-y,x
            elif degrees==180:dx,dy=w-1-x,h-1-y
            else:dx,dy=y,w-1-x
            a=y*source.pitch+x*4;b=dy*target.pitch+dx*4;target.data[b:b+4]=source.data[a:a+4]
    return target
