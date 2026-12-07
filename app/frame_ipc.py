"""Bounded local descriptor/gesture protocol for disposable offline tests.

Sockets must be connected AF_UNIX datagrams supplied by the caller. Frames are
anonymous regular-file snapshots, NOT DRM framebuffers. No hardware access.
"""
import array, math, mmap, os, socket, stat, struct, tempfile
FRAME=struct.Struct('<4sIIIII') # magic, version, width, height, stride, bytes
TOUCH=struct.Struct('<4sB3xIff') # magic, kind, contact ID, raw X, raw Y
KINDS={'down':1,'move':2,'up':3,'cancel':4}

def send_frame(sock,frame):
    size=frame.pitch*frame.height
    if size!=len(frame.data) or size>64*1024*1024:raise ValueError('invalid frame')
    snapshot=bytes(frame.data)
    with tempfile.TemporaryFile() as f:
        f.write(snapshot);f.flush();f.seek(0)
        payload=FRAME.pack(b'CVF1',1,frame.width,frame.height,frame.pitch,size)
        if sock.sendmsg([payload],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[f.fileno()]))])!=len(payload):raise OSError('short frame header')

def receive_frame(sock):
    message,anc,flags,_=sock.recvmsg(FRAME.size,socket.CMSG_SPACE(array.array('i').itemsize*4));fds=[]
    try:
        for level,kind,data in anc:
            if level==socket.SOL_SOCKET and kind==socket.SCM_RIGHTS:
                values=array.array('i');values.frombytes(data[:len(data)-(len(data)%values.itemsize)]);fds.extend(values)
        if flags&(socket.MSG_TRUNC|socket.MSG_CTRUNC) or len(fds)!=1 or len(message)!=FRAME.size:raise ValueError('invalid frame message')
        magic,version,w,h,pitch,size=FRAME.unpack(message)
        if magic!=b'CVF1' or version!=1 or not (1<=w<=4096 and 1<=h<=4096 and pitch>=w*4 and pitch%4==0 and size==pitch*h and size<=64*1024*1024):raise ValueError('invalid frame geometry')
        st=os.fstat(fds[0]);
        if not stat.S_ISREG(st.st_mode) or st.st_size!=size:raise ValueError('invalid frame storage')
        with mmap.mmap(fds[0],size,access=mmap.ACCESS_READ) as pixels:return (w,h,pitch,pixels[:])
    finally:
        for fd in fds:os.close(fd)

def send_touch(sock,kind,contact,x=0.,y=0.):
    if kind not in KINDS or not isinstance(contact,int) or not 0<=contact<=65535 or not math.isfinite(x) or not math.isfinite(y):raise ValueError('invalid touch')
    sock.send(TOUCH.pack(b'CVT1',KINDS[kind],contact,x,y))

def receive_touch(sock,router):
    message,anc,flags,_=sock.recvmsg(TOUCH.size,0)
    if anc or flags&(socket.MSG_TRUNC|socket.MSG_CTRUNC) or len(message)!=TOUCH.size:raise ValueError('invalid touch message')
    magic,kind,contact,x,y=TOUCH.unpack(message)
    if magic!=b'CVT1' or kind not in KINDS.values() or contact>65535 or not math.isfinite(x) or not math.isfinite(y):raise ValueError('invalid touch fields')
    if kind==1:return router.down(contact,x,y)
    if kind==2:return router.move(contact,x,y)
    if kind==3:return router.up(contact,x,y)
    return router.cancel()
