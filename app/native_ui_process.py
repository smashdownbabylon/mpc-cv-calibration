#!/usr/bin/env python3
"""On-device Shadow UI coordinator for touch and the optional data wheel."""
import array,os,select,signal,socket,struct,subprocess,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))  # all app modules live in this one directory
from native_app import NativeApp
from framebuffer import Frame
from frame_ipc import send_frame
from touch_bridge import TouchBridge
from calibration_frame import logical_frame
from touch import Affine,GestureRouter

STOP=False
def stop_handler(sig,frame):
 global STOP;STOP=True
for sig in (signal.SIGTERM,signal.SIGINT):signal.signal(sig,stop_handler)

def rotate_for_display(source):
 """Rotate XRGB pixels clockwise using native slicing instead of per-pixel Python."""
 w,h=source.width,source.height;target=Frame(h,w);view=memoryview(source.data)
 for x in range(w):
  dst=x*target.pitch
  for channel in range(4):
   start=(h-1)*source.pitch+x*4+channel
   target.data[dst+channel:dst+h*4:4]=bytes(view[start::-source.pitch])
 return target

def present(sock,logical,expected):
 """Publish a new immutable frame; owner retains every FB through service stop."""
 frame=logical if (logical.width,logical.height)==(800,1280) else rotate_for_display(logical);send_frame(sock,frame);reply=sock.recv(80).decode('ascii','strict').strip().split()
 if len(reply)!=3 or reply[0]!='OK' or int(reply[1])!=expected or int(reply[2])<=0:raise RuntimeError('invalid framebuffer owner acknowledgement')
 return int(reply[2])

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


def main():
 if len(sys.argv)!=5 or sys.argv[1]!='--approved-simulated-session':raise SystemExit('requires --approved-simulated-session SESSION PID HOST_FD')
 d=Path(sys.argv[2]);pid=int(sys.argv[3]);hostfd=int(sys.argv[4]);
 if not str(d).startswith('/run/cv-shadow-c2.') or not d.is_dir() or pid<=1 or hostfd<0:raise SystemExit('invalid session')
 os.environ['TMPDIR']=str(d);app=NativeApp(d/'profiles')
 if (d/'hardware.ready').is_file():
  from real_reference import HardwareReference
  from real_profiles import RealStore
  def real_factory(config):
   channel={'Detected channel 1':0,'Detected channel 2':1}[config['audio_input']]
   route=(d/'cv1.route').read_text().split()
   if len(route)!=2 or int(route[0])!=pid:raise RuntimeError('CV1 route requires verification')
   return HardwareReference(d/'audio.ring',d/'audio_control',d/'pitch_native',d/'cv_notes',channel,d/'cv1_write',pid,int(route[1]))
  app.enable_hardware_option(real_factory,RealStore(os.environ.get('MPC_CV_PROFILE_ROOT','/data/cv-calibration/profiles')))
 bridge=TouchBridge(app);owner=None;touch=None;touch_released=False;touch_resync=False;wheel=None;wheel_buffer=b'';wheel_focused=False;pressed_box=None;count=0;pending=None;calibration_shown=0;last_drag_frame=0;ready_file=d/'app.ready'
 parent,child=socket.socketpair(socket.AF_UNIX,socket.SOCK_DGRAM);parent.settimeout(10)
 log=open(d/'app.log','a',buffering=1);err=open(d/'app-errors.log','a',buffering=1)
 def logmsg(x):print(x,file=log,flush=True)
 _vis=[None,(False,False)]
 def cv_state():
  # (active, overlay) from the tile: overlay = MPC's Mode Select (Menu) open over the CV layer.
  try:
   st=os.stat('/tmp/cvmenu-tile/state');key=(st.st_mtime_ns,st.st_size)
   if key!=_vis[0]:
    kv=dict(x.split('=',1) for x in open('/tmp/cvmenu-tile/state').read().split() if '=' in x)
    _vis[0]=key;_vis[1]=(kv.get('active')=='1',kv.get('overlay')=='1')
  except (OSError,ValueError):_vis[0]=None;_vis[1]=(False,False)
  return _vis[1]
 def cv_visible():a,o=cv_state();return a and not o
 def touch_evdev_fd():
  # the touch helper's own evdev descriptor (its exclusive grab lives on that open file)
  for name in os.listdir(f'/proc/{touch.pid}/fd'):
   try:
    if os.readlink(f'/proc/{touch.pid}/fd/{name}').startswith('/dev/input/event'):return int(name)
   except OSError:pass
  raise RuntimeError('touch device not found')
 def with_touch_fd(fn):
  import ctypes
  libc=ctypes.CDLL(None,use_errno=True);pfd=os.pidfd_open(touch.pid)
  try:
   fd=libc.syscall(438,pfd,touch_evdev_fd(),0)   # pidfd_getfd: same open file as the helper's
   if fd<0:raise OSError(ctypes.get_errno(),'pidfd_getfd')
   try:return fn(fd)
   finally:os.close(fd)
  finally:os.close(pfd)
 def touch_grab(on):
  import fcntl;with_touch_fd(lambda fd:fcntl.ioctl(fd,0x40044590,1 if on else 0))   # EVIOCGRAB
 def touch_idle():
  import fcntl,struct
  n=16;buf=struct.pack('i'*(n+1),0x39,*([-1]*n))       # EVIOCGMTSLOTS(ABS_MT_TRACKING_ID)
  req=(2<<30)|(len(buf)<<16)|(ord('E')<<8)|0x0a
  vals=struct.unpack('i'*(n+1),with_touch_fd(lambda fd:fcntl.ioctl(fd,req,buf)))[1:]
  return all(v<0 for v in vals)
 def ctl(*args):return subprocess.run([str(d/'shadow_ctl'),str(d/'state'),*args],check=True,stdout=subprocess.PIPE,stderr=err,text=True)
 try:
  owner=subprocess.Popen([str(d/'dynamic_owner'),'--dynamic-shadow-experiment',str(pid),str(hostfd),str(child.fileno()),str(d/'state')],pass_fds=(child.fileno(),),stdout=subprocess.PIPE,stderr=err,text=True,bufsize=1);child.close()
  count+=1
  # Direct-to-app: when a saved touch mapping exists, make the FIRST full frame the app's setup
  # screen (still establishes shadow_fb for the owner handshake), so a menu tap lands on the CV
  # Calibration UI with no touch-test detour. Original behavior kept when there is no saved mapping.
  if (d/'touch.affine').exists():
   app.render();fb=present(parent,app.display_frame(),count)
  else:
   fb=present(parent,logical_frame(),count)
  if not select.select([owner.stdout],[],[],10)[0]:raise RuntimeError('frame owner startup timed out')
  line=owner.stdout.readline().strip();parts=dict(x.split('=',1) for x in line.split()[1:] if '=' in x)
  required=('plane','fb_property','fence_property','damage_property','shadow_fb')
  if not line.startswith('READY ') or any(not parts.get(x,'').isdigit() for x in required) or int(parts['shadow_fb'])!=fb:raise RuntimeError('invalid frame owner startup')
  # On a later session the host still owns the previous immutable buffers and
  # the interposer is already configured. Keep the shared state in place.
  state=(d/'state').read_bytes()
  if len(state)!=80:raise RuntimeError('invalid shared state')
  magic,ready,active,oldfd,plane,fbprop,oldfb,fence,damage=struct.unpack_from('<9I',state)
  if not ready:
   ctl('configure',str(hostfd),parts['plane'],parts['fb_property'],parts['shadow_fb'],parts['fence_property'],parts['damage_property'])
  else:
   if magic!=0x43325348 or active or (oldfd,plane,fbprop,fence,damage)!=(hostfd,int(parts['plane']),int(parts['fb_property']),int(parts['fence_property']),int(parts['damage_property'])):
    raise RuntimeError('attached display configuration changed')
   # A new owner publishes its second FB atomically to the existing interposer.
   count+=1
   if (d/'touch.affine').exists():
    app.render();present(parent,app.display_frame(),count)
   else:
    present(parent,logical_frame(),count)
   logmsg('ATTACHED_REARMED')
  ready_file.write_text('READY\n');logmsg('FRAME_OWNER_READY')
  while not STOP and not (d/'touch.start').exists():
   if owner.poll() is not None:raise RuntimeError('frame owner exited')
   time.sleep(.05)
  if STOP:return
  touch=subprocess.Popen([str(d/'touch_helper'),'--approved-touch-test','0'],stdout=subprocess.PIPE,stderr=err,bufsize=0)
  (d/'touch.pid').write_text(str(touch.pid)+'\n')
  if not select.select([touch.stdout],[],[],5)[0]:raise RuntimeError('touch helper did not become ready')
  buffer=b'';deadline=time.monotonic()+5
  while b'\n' not in buffer and time.monotonic()<deadline:
   chunk=os.read(touch.stdout.fileno(),256)
   if not chunk:raise RuntimeError('touch helper exited before readiness')
   buffer+=chunk
  first,sep,buffer=buffer.partition(b'\n')
  if not sep:raise RuntimeError('incomplete touch readiness')
  bridge.feed(first.decode('ascii','strict'))
  if use_saved_touch_mapping(bridge,d/'touch.affine'):
   app.render();logmsg('SAVED_TOUCH_MAPPING');logmsg('FRAME '+str(count)+' '+app.screen()+' (prewarmed; no re-present)');(d/'touch.calibrated').write_text('OK\n')
  (d/'touch.ready').write_text('READY\n');logmsg('TOUCH_READY')
  if (d/'wheel.ring').is_file() and (d/'wheel_control').is_file():
   wheel=subprocess.Popen([str(d/'wheel_control'),str(d/'wheel.ring'),'pump'],stdout=subprocess.PIPE,stderr=err,bufsize=0)
  while not STOP:
   if owner.poll() is not None:raise RuntimeError('frame owner exited')
   if touch.poll() is not None:
    if touch.returncode==0:logmsg('TOUCH_TIMEOUT');break
    raise RuntimeError('touch helper exited')
   readers=[touch.stdout]+([wheel.stdout] if wheel and wheel.poll() is None else [])
   readable=select.select(readers,[],[],0 if b'\n' in buffer else .05)[0]
   if wheel and wheel.stdout in readable:
    chunk=os.read(wheel.stdout.fileno(),1024)
    if not chunk:raise RuntimeError('data wheel listener exited')
    wheel_buffer+=chunk
    if len(wheel_buffer)>8192:raise RuntimeError('data wheel stream exceeded bounds')
    while b'\n' in wheel_buffer:
     line,wheel_buffer=wheel_buffer.split(b'\n',1)
     if wheel_focused:app.dispatch('wheel',int(line))
   if b'\n' in buffer or touch.stdout in readable:
    chunk=b'' if b'\n' in buffer else os.read(touch.stdout.fileno(),1024)
    if not chunk and b'\n' not in buffer:
     if touch.wait(timeout=2)==0:logmsg('TOUCH_TIMEOUT');break
     raise RuntimeError('touch stream closed unexpectedly')
    buffer+=chunk
    if len(buffer)>8192:raise RuntimeError('touch stream exceeded bounds')
    while b'\n' in buffer:
     line,buffer=buffer.split(b'\n',1)
     # MPC Menu open: touches belong to MPC. After taking the screen back, wait for a fresh touch-down.
     if touch_released or (touch_resync and not line.startswith(b'D ')):continue
     touch_resync=False
     before=bridge.phase;bridge.feed(line.decode('ascii','strict'))
     # Only highlight a real hit accepted by the gesture router. Restore the
     # retained image on release or cancellation, before drawing any result.
     if before=='ACTIVE' and line.startswith(b'D ') and bridge.router.active and app.image is not None:
      _,name,r=bridge.router.active
      if name!='tuning':
       from PIL import ImageDraw
       pressed_box=(max(0,r.x-3),max(0,r.y-3),min(1280,r.x+r.w+3),min(800,r.y+r.h+3))
       feedback=app.image.copy();ImageDraw.Draw(feedback).rectangle(pressed_box,outline='#67d8d1',width=4);present_patch(parent,feedback,pressed_box)
     elif pressed_box and (line.startswith(b'U ') or line==b'C'):
      present_patch(parent,app.image,pressed_box);pressed_box=None
     if before!='ACTIVE' and bridge.phase=='ACTIVE':
      t=bridge.router.transform;logmsg('TOUCH_CALIBRATED '+','.join(f'{v:.8f}' for v in (t.a,t.b,t.c,t.d,t.e,t.f)));(d/'touch.calibrated').write_text('OK\n')
   if bridge.phase=='CALIBRATING' and len(bridge.samples)>calibration_shown and bridge.contact is None:
    calibration_shown=len(bridge.samples);count+=1;present(parent,logical_frame(calibration_shown),count);logmsg('TARGET '+str(calibration_shown))
   if bridge.phase=='ACTIVE':
    cv_active,cv_menu=cv_state()
    if cv_active and cv_menu and not touch_released:
     # MPC's Menu opened over the app: stop any measurement, hand the touchscreen to MPC so its Menu works.
     try:
      st=app.controller.snapshot()['state']
      if app.hardware_mode and st not in ('INACTIVE','CANCELED','PROFILE_SAVED','CORRECTION_ENABLED','CORRECTION_BYPASSED','RESULTS_REVIEW','VERIFICATION_FAILURE','HARDWARE_ERROR'):
       app.controller.cancel();app.page='setup';app.error='Calibration stopped: the MPC Menu was opened';logmsg('MENU_STOPPED_MEASUREMENT '+st)
      if hasattr(app,'_test_note_stop'):app._test_note_stop()
     except Exception as e:logmsg('MENU_STOP_FAILED '+str(e))
     if bridge.contact is not None:bridge.feed('C')
     touch_grab(False);touch_released=True;app.invalidate();logmsg('TOUCH_RELEASED_FOR_MENU')
    elif touch_released and cv_active and not cv_menu and touch_idle():
     touch_grab(True);touch_released=False;touch_resync=True;app.invalidate();logmsg('TOUCH_REGRABBED')
    # (Cancel/Exit button removed: CANCELED is now only an internal reset, e.g. 'New calibration'; never quit on it.)
    # CV-over-Main (tile v4): MPC's Main is live underneath, so hold the data wheel whenever the CV screen is
    # visible (otherwise turns would edit Main unseen). Turns only act on Reference CV (NativeApp checks focus).
    desired=bool(wheel and wheel.poll() is None and app.hardware_mode and cv_visible())
    if desired!=wheel_focused:
     result=subprocess.run([str(d/'wheel_control'),str(d/'wheel.ring'),'focus','1' if desired else '0'],stdout=subprocess.DEVNULL,stderr=err)
     if result.returncode and desired:
      app.reference_focused=False;app.error='Data wheel unavailable';app.invalidate();logmsg('WHEEL_FOCUS_FAILED')
     else:wheel_focused=desired;logmsg('WHEEL_FOCUS '+str(int(desired)))
    app.tick(bridge.contact is not None)
    img,dirty=app.render()
    for box in dirty:
     pending=box if pending is None else (min(pending[0],box[0]),min(pending[1],box[1]),max(pending[2],box[2]),max(pending[3],box[3]))
    dragging=bridge.contact is not None
    drag_ready=dragging and time.monotonic()-last_drag_frame>=.03
    if pending is not None and (not dragging or drag_ready):
     present_patch(parent,img,pending);pending=None
     if dragging:last_drag_frame=time.monotonic()
     logmsg('FRAME PATCH '+app.screen())
 finally:
  if wheel:
   subprocess.run([str(d/'wheel_control'),str(d/'wheel.ring'),'focus','0'],stdout=subprocess.DEVNULL,stderr=err)
   if wheel.poll() is None:
    wheel.terminate()
    try:wheel.wait(timeout=3)
    except subprocess.TimeoutExpired:wheel.kill();wheel.wait(timeout=3)
  try:ctl('deactivate')
  except Exception as e:print('deactivate failed:',e,file=err,flush=True)
  bridge.shutdown();app.shutdown()
  if touch and touch.poll() is None:
   touch.terminate()
   try:touch.wait(timeout=3)
   except subprocess.TimeoutExpired:touch.kill();touch.wait(timeout=3)
  if owner and owner.poll() is None:
   owner.terminate()
   try:owner.wait(timeout=3)
   except subprocess.TimeoutExpired:owner.kill();owner.wait(timeout=3)
  child.close();parent.close();(d/'app.done').write_text('DONE\n');log.close();err.close()
if __name__=='__main__':main()
