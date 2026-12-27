"""Getting the app's picture and touches to and from the MPC's display, which is mounted turned (800 x 1280)."""
import array,socket,struct,tempfile
from framebuffer import Frame
from touch import Affine,GestureRouter

def rotate_for_display(source):
 """Rotate XRGB pixels clockwise using native slicing instead of per-pixel Python."""
 w,h=source.width,source.height;target=Frame(h,w);view=memoryview(source.data)
 for x in range(w):
  dst=x*target.pitch
  for channel in range(4):
   start=(h-1)*source.pitch+x*4+channel
   target.data[dst+channel:dst+h*4:4]=bytes(view[start::-source.pitch])
 return target

def patch_pixels(image,box):
 """Rotate a logical dirty rectangle to its physical location."""
 x1,y1,x2,y2=map(int,box)
 if not (0<=x1<x2<=1280 and 0<=y1<y2<=800):raise ValueError('invalid dirty rectangle')
 from PIL import Image
 patch=image.crop((x1,y1,x2,y2)).transpose(Image.Transpose.ROTATE_270)
 return 800-y2,x1,patch.width,patch.height,patch.tobytes('raw','BGRX')

def present_patch(sock,image,box):
 x,y,w,h,pixels=patch_pixels(image,box);pitch=w*4
 if len(pixels)!=pitch*h:raise ValueError('invalid patch pixels')
 with tempfile.TemporaryFile() as f:
  f.write(pixels);f.flush();f.seek(0)
  header=struct.pack('<4s6I',b'CVP1',x,y,w,h,pitch,len(pixels))
  if sock.sendmsg([header],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[f.fileno()]))])!=len(header):raise OSError('short patch send')
  if sock.recv(80)!=b'PATCH OK\n':raise RuntimeError('invalid patch acknowledgment')

def use_saved_touch_mapping(bridge,path):
 """Reuse a mapping verified on this same touch device and display session."""
 if not path.exists():return False
 if bridge.phase!='CALIBRATING' or not bridge.limits:raise RuntimeError('touch device not ready')
 values=path.read_text().split()
 if len(values)!=6:raise RuntimeError('invalid saved touch mapping')
 transform=Affine(tuple(float(x) for x in values),1280,800)
 bridge.router=GestureRouter(transform,bridge.adapter.regions,bridge.adapter.dispatch);bridge.phase='ACTIVE'
 return True
