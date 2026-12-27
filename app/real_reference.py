"""Real-reference adapter, separate from simulated sweep/correction.

This module uses a separately verified PCM channel and an explicitly prepared
MPC CV track. It is inert until start() is called by its owner.
"""
import time,math,os,selectors,subprocess,threading
from statistics import median
from real_audio import AudioInput,AudioError

class NoteError(RuntimeError):pass

class CvNotes:
 def __init__(self,executable):
  self.executable=str(executable);self.proc=None;self.lock=threading.Lock();self.stop_event=threading.Event();self.heartbeat=None;self.held=False
 def _line(self,timeout=3):
  with selectors.DefaultSelector() as sel:
   sel.register(self.proc.stdout,selectors.EVENT_READ)
   if not sel.select(timeout):raise NoteError('note sender did not respond')
  line=self.proc.stdout.readline()
  if not line:raise NoteError('note sender stopped')
  return line.strip()
 def start(self):
  if self.proc is not None:raise NoteError('note sender already started')
  self.proc=subprocess.Popen([self.executable,'--cv1-track-ready'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,bufsize=1)
  try:
   if not self._line().startswith('READY target='):raise NoteError('invalid note sender readiness')
  except Exception:self.close();raise
  self.heartbeat=threading.Thread(target=self._heartbeat,daemon=True);self.heartbeat.start()
 def _request(self,command):
  with self.lock:
   if self.proc is None or self.proc.poll() is not None:raise NoteError('note sender is not running')
   try:self.proc.stdin.write(command+'\n');self.proc.stdin.flush()
   except (OSError,ValueError) as e:raise NoteError('note sender pipe failed') from e
   if self._line()!='OK':raise NoteError('unexpected note sender response')
 def hold(self,note):
  if isinstance(note,bool) or not isinstance(note,int) or not 48<=note<=72:raise ValueError('reference must be MIDI 48–72')
  self._request('HOLD '+str(note));self.held=True
 def bend(self,value):
  if isinstance(value,bool) or not isinstance(value,int) or not -8192<=value<=8191:raise ValueError('pitch bend must be -8192–8191')
  if not self.held:raise NoteError('reference note is not held')
  self._request('BEND '+str(value))
 def _heartbeat(self):
  while not self.stop_event.wait(2):
   if self.held:
    try:self._request('KEEP')
    except (NoteError,OSError):self.stop_event.set()
 def close(self):
  self.stop_event.set();self.held=False
  if self.heartbeat and self.heartbeat is not threading.current_thread():self.heartbeat.join(timeout=4)
  with self.lock:
   p=self.proc;self.proc=None
   if not p:return
   try:
    if p.poll() is None:p.stdin.write('QUIT\n');p.stdin.flush();p.wait(timeout=3)
   except (OSError,ValueError,subprocess.TimeoutExpired):
    p.terminate()
    try:p.wait(timeout=3)
    except subprocess.TimeoutExpired:p.kill();p.wait(timeout=3)
   finally:
    if p.stdin:p.stdin.close()
    if p.stdout:p.stdout.close()

class HardwareReference:
 def __init__(self,ring,control,pitch,notes,channel,cv_writer=None,pid=None,raw_fd=None):
  self.control=str(control);self.ring=str(ring);self.audio=AudioInput(ring,control,pitch,channel);self.notes=CvNotes(notes);self.running=False
  self.cv_writer=str(cv_writer) if cv_writer else None;self.pid=pid;self.raw_fd=raw_fd;self.last_code=6553;self.reference_code=6553;self.reference_note=60;self.output_lock=threading.Lock()
 def start(self,note):
  if self.running:raise RuntimeError('reference already running')
  state=subprocess.run([self.control,self.ring,'status'],capture_output=True,text=True,check=True,timeout=3).stdout
  fields=dict(part.split('=',1) for part in state.split() if '=' in part)
  if fields.get('configured')!='1' or fields.get('enabled')!='0':raise AudioError('MPC audio input is unavailable or already in use')
  self._mark_calibrating(True)
  try:subprocess.run([self.control,self.ring,'arm'],capture_output=True,check=True,timeout=3)
  except Exception:self._mark_calibrating(False);raise
  try:
   self.notes.start();self.notes.hold(note);self.reference_note=note;self.running=True
   if self.cv_writer is not None:self.set_code(self.reference_code)
   self._require_signal()
  except Exception:self.close();raise
 SIGNAL_RMS=.003;SIGNAL_WAIT=2.5
 def _mark_calibrating(self,on):
  # Marks a running measurement for other programs. The measurement notes never pass the correction hook (cv1_write).
  path=os.path.join(os.path.dirname(self.ring),'calibrating')
  try:
   if on:
    tmp=path+'.tmp'
    with open(tmp,'w') as f:f.write(str(os.getpid())+'\n')
    os.replace(tmp,path)
   elif os.path.exists(path):os.unlink(path)
  except OSError:pass
 def _require_signal(self):
  # The reference note is played through MPC's MIDI input, so it only reaches the instrument when a CV track
  # is selected in Main. Fail fast with a clear message instead of waiting on silence.
  deadline=time.monotonic()+self.SIGNAL_WAIT;level=0.0
  while True:
   try:level=float(self.audio.meters(.15)[self.audio.channel]['rms'])
   except (AudioError,LookupError,TypeError,ValueError):level=0.0
   if level>=self.SIGNAL_RMS:return level
   if time.monotonic()>=deadline:break
   time.sleep(.2)
  raise AudioError(f'No signal on input {self.audio.channel+1}. Select the CV track in Main and check the instrument is audible.')
 def set_code(self,code):
  if isinstance(code,bool) or not isinstance(code,int) or not 0<=code<=16383:raise ValueError('CV setting outside the available range')
  with self.output_lock:
   if not self.running or not self.cv_writer or not isinstance(self.pid,int) or not isinstance(self.raw_fd,int):raise RuntimeError('CV output is not available')
   try:subprocess.run([self.cv_writer,str(self.pid),str(self.raw_fd),str(code)],capture_output=True,check=True,timeout=3)
   except (OSError,subprocess.SubprocessError) as e:raise RuntimeError('CV pitch output failed') from e
   self.last_code=code;return code
 def set_reference_code(self,code):self.set_code(code);self.reference_code=code;return code
 def set_command(self,note):
  if not math.isfinite(note) or not 0<=note<=127:raise ValueError('CV sweep note outside MIDI range')
  code=round(self.reference_code+(note-self.reference_note)*273)
  if not 0<=code<=16383:raise ValueError('Selected range exceeds the CV output')
  self.set_code(code);return self.reference_note+(code-self.reference_code)/273
 def measure(self,target_hz,duration=.22,minimum_confidence=.9,max_spread=3):
  if not self.running or self.notes.stop_event.is_set() or not self.notes.held:raise RuntimeError('reference note is not running')
  if not math.isfinite(target_hz) or target_hz<=0:raise ValueError('invalid target frequency')
  readings=[self.audio.measure(duration) for _ in range(3)]
  if any(r['hz'] is None or r['confidence']<minimum_confidence for r in readings):raise AudioError('no stable periodic input')
  hz=median(r['hz'] for r in readings);spread=2*max(abs(1200*math.log2(r['hz']/hz)) for r in readings)
  if spread>max_spread:raise AudioError('input pitch is not stable')
  return dict(hz=hz,target_hz=target_hz,error_cents=1200*math.log2(hz/target_hz),spread_cents=spread,confidence=min(r['confidence'] for r in readings),rms=median(r['rms'] for r in readings))
 def reference_sample(self,target_hz,duration=.22,minimum_confidence=.9):
  if not self.running or self.notes.stop_event.is_set() or not self.notes.held:raise RuntimeError('reference note is not running')
  if not math.isfinite(target_hz) or target_hz<=0:raise ValueError('invalid target frequency')
  r=self.audio.measure(duration)
  if r['hz'] is None or r['confidence']<minimum_confidence:raise AudioError(r.get('reason') or 'no stable periodic input')
  return dict(hz=r['hz'],target_hz=target_hz,error_cents=1200*math.log2(r['hz']/target_hz),confidence=r['confidence'],rms=r['rms'])
 def close(self):
  with self.output_lock:self.running=False
  self.notes.close()
  if self.cv_writer and self.pid is not None and self.raw_fd is not None and self.last_code!=6553:
   try:subprocess.run([self.cv_writer,str(self.pid),str(self.raw_fd),'6553'],capture_output=True,timeout=3,check=True);self.last_code=6553
   except (OSError,subprocess.SubprocessError):pass
  try:subprocess.run([self.control,self.ring,'disarm'],capture_output=True,timeout=3,check=True)
  except (OSError,subprocess.SubprocessError):pass
  self._mark_calibrating(False)
