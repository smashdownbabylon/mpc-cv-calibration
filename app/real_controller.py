"""Measured CV1 calibration through the verified, bounded hardware path.

Middle-note design (2 Dec 2026): the user picks one MIDDLE note (default A4 = 440 Hz). The reference step starts the
CV at the centre of the output (2.5 V, code 8192) and tunes to the middle note's PITCH CLASS in whatever octave the
oscillator sits (octave-free, exact 12-TET). The sweep then covers 2 octaves below and above. Measured notes are
stored relative to that octave (model['octave_shift'] records it), so playback maps MPC note N to N's pitch class,
shifted by the oscillator's octave. From 2.5 V the nearest match is within +-6 semitones, so +-24 always fits."""
import copy,math,threading,time
CENTER_CODE=8192;SPAN=24;HOLD_NOTE=60
from collections import deque
from datetime import datetime,timezone
from real_audio import AudioError
from model import fit,correction
from profiles import new_id

class RealReferenceController:
 def __init__(self,hardware_factory,store=None):
  self.factory=hardware_factory;self.store=store;self.hardware=None;self.lock=threading.RLock();self.canceled=threading.Event();self.worker=None
  self.state='INACTIVE';self.config={};self.reference=None;self.reference_history=deque(maxlen=3);self.error='';self.reference_time=0;self.points=[];self.verification=[];self.model=None;self.profile=None;self.current=None;self.progress=0;self.enabled=False
 def snapshot(self):
  with self.lock:return copy.deepcopy(dict(state=self.state,config=self.config,reference=self.reference,reference_code=self.hardware.reference_code if self.hardware else None,points=self.points,verification=self.verification,model=self.model,profile=self.profile,enabled=False,progress=self.progress,error=self.error,current=self.current,simulation=False,gate=bool(self.hardware and self.hardware.running),sim_tuning_offset=0))
 def setup(self,config):
  try:
   note=int(config['reference']);low=note-SPAN;high=note+SPAN;step=int(config['step']);hz=float(config['target_hz']);duration=float(config['duration']);settle=float(config['settle']);tolerance=float(config['tolerance']);stability=float(config['stability']);confidence=float(config['confidence'])
  except (ValueError,KeyError,TypeError,OverflowError):raise ValueError('Invalid reference settings')
  if not SPAN<=note<=127-SPAN or not 1<=step<=12:raise ValueError('Use a middle note between MIDI 24 and 103')
  if not all(map(math.isfinite,(hz,duration,settle,tolerance,stability,confidence))) or not 8<=hz<=13000 or not .15<=duration<=1 or not 0<=settle<=1 or not 1<=tolerance<=20 or not .5<=stability<=20 or not .8<=confidence<=.999:raise ValueError('Reference settings outside supported range')
  if config.get('cv_output')!='CV 1' or config.get('gate')!='CV 2' or config.get('audio_input') not in ('Detected channel 1','Detected channel 2'):raise ValueError('Check the CV1, CV2, and input routing')
  for name in ('name','instrument'):
   if not isinstance(config.get(name),str) or not config[name].strip() or len(config[name])>120:raise ValueError('Enter '+name)
  self.canceled.clear();hw=self.factory(config)
  with self.lock:
   if self.worker and self.worker.is_alive():raise ValueError('Previous measurement is finishing')
   self.config=dict(config,low=low,high=high,octave=0);self.reference=None;self.reference_history.clear();self.points=[];self.verification=[];self.model=None;self.profile=None;self.progress=0;self.state='SETUP';self.error='';self.hardware=hw
   try:
    # The held MIDI note only opens the gate (CV2); CV1 pitch is driven directly, starting at the output centre.
    hw.reference_code=CENTER_CODE;hw.start(HOLD_NOTE);hw.reference_note=note
   except Exception:
    hw.close();self.hardware=None;self.state='HARDWARE_ERROR';self.error='Could not start the reference note';raise
   if self.canceled.is_set():hw.close();self.hardware=None
 @staticmethod
 def _fold(m,target,k=None):
  # Octave-free: compare with the middle note's pitch class in the octave nearest the measured pitch.
  if k is None:k=round(math.log2(m['hz']/target))
  m['octave']=k;m['target_hz']=target*2**k;m['error_cents']=1200*math.log2(m['hz']/m['target_hz']);return m
 def reference_measure(self):
  with self.lock:
   hw=self.hardware;c=dict(self.config)
   if not hw or self.canceled.is_set():return self.snapshot()
   if self.reference is None:self.state='AWAITING_AUDIO_SIGNAL'
   self.error=''
  try:m=self._fold(hw.reference_sample(c['target_hz'],c['duration'],c['confidence']),c['target_hz'])
  except (AudioError,RuntimeError,ValueError,OSError) as e:
   with self.lock:
    if not self.canceled.is_set():self.state='MANUAL_TUNING';self.reference=None;self.reference_history.clear();self.error=str(e)
   return self.snapshot()
  with self.lock:
   if not self.canceled.is_set():
    self.reference_history.append(m);hz=m['hz'];spread=2*max(abs(1200*math.log2(x['hz']/hz)) for x in self.reference_history)
    m['spread_cents']=spread if len(self.reference_history)>=3 else c['stability']+1
    self.reference=m;self.reference_time=time.monotonic();self.state='REFERENCE_STABLE' if len(self.reference_history)>=3 and spread<=c['stability'] and abs(m['error_cents'])<=c['tolerance'] else 'MANUAL_TUNING';self.error=''
  return self.snapshot()
 def confirm(self):
  with self.lock:
   if self.state!='REFERENCE_STABLE' or not self.reference or time.monotonic()-self.reference_time>5 or abs(self.reference['error_cents'])>self.config['tolerance'] or self.reference['spread_cents']>self.config['stability']:raise ValueError('Tune and stabilize the reference first')
   ref=self.config['reference'];code=self.hardware.reference_code if self.hardware else None
   if code is None:raise ValueError('Start the reference first')
   # Notes whose CV would fall outside 0..5 V are skipped, never an error (only reachable if the wheel moved far).
   self.config['low']=max(ref-SPAN,ref-code//273);self.config['high']=min(ref+SPAN,ref+(16383-code)//273)
   if (self.config['high']-self.config['low'])//self.config['step']<2:raise ValueError('Not enough CV range around this middle note')
   self.config['octave']=int(self.reference.get('octave',0))
   self.state='REFERENCE_CONFIRMED'
 def adjust_reference(self,delta):
  if not isinstance(delta,int) or not delta:raise ValueError('Invalid CV adjustment')
  with self.lock:hw=self.hardware
  if not hw or not hw.running or self.canceled.is_set():raise ValueError('Start the reference first')
  code=max(0,min(16383,hw.reference_code+delta));hw.set_reference_code(code)
  with self.lock:
   if not self.canceled.is_set():self.reference_history.clear();self.state='MANUAL_TUNING';self.error=''
  return code
 def find_reference(self):
  try:return self._find_reference()
  except Exception as e:
   with self.lock:
    if not self.canceled.is_set():self.state='MANUAL_TUNING';self.error=str(e)
   raise
 def _find_reference(self):
  with self.lock:hw=self.hardware;c=dict(self.config)
  if not hw or not hw.running or self.canceled.is_set():raise ValueError('Start the reference first')
  previous=None;target=c['target_hz'];k=None
  with self.lock:self.state='FINDING_REFERENCE';self.reference_history.clear();self.error=''
  for _ in range(16):
   if self.canceled.is_set():return
   m=self._fold(hw.reference_sample(target,c['duration'],c['confidence']),c['target_hz'],k);k=m['octave'];code=hw.reference_code;err=m['error_cents']
   with self.lock:
    if self.canceled.is_set():return
    self.reference=dict(m,spread_cents=c['stability']+1);self.reference_time=time.monotonic()
   if abs(err)<=c['tolerance']:
    samples=[m]
    for _ in range(2):
     if self.canceled.is_set():return
     samples.append(self._fold(hw.reference_sample(target,c['duration'],c['confidence']),c['target_hz'],k))
    center=samples[-1]['hz'];spread=2*max(abs(1200*math.log2(x['hz']/center)) for x in samples)
    if spread<=c['stability'] and all(abs(x['error_cents'])<=c['tolerance'] for x in samples):
     with self.lock:
      if not self.canceled.is_set():self.reference_history.clear();self.reference_history.extend(samples);self.reference=dict(samples[-1],spread_cents=spread);self.reference_time=time.monotonic();self.state='REFERENCE_STABLE';self.error=''
     return
   if previous is None:
    proposed=code+(273 if err<0 else -273)
   else:
    old_code,old_error=previous;span=code-old_code
    if not span:raise ValueError('CV reference did not move')
    slope=(err-old_error)/span
    if not .05<=slope<=1.5:raise ValueError('CV response is unstable or outside the expected range')
    step=max(-2048,min(2048,round(-err/slope)));proposed=code+step
   proposed=max(0,min(16383,proposed))
   if proposed==code:raise ValueError('Target is outside the available CV range')
   previous=(code,err);hw.set_reference_code(proposed)
   if self.canceled.wait(max(.1,c['settle'])):return
  raise ValueError('Could not find a stable reference')
 def run(self):
  with self.lock:
   if self.state!='REFERENCE_CONFIRMED' or not self.hardware or not self.hardware.running:raise ValueError('Reference note is not ready')
   if self.worker and self.worker.is_alive():raise ValueError('Calibration is already running')
   self.canceled.clear();self.state='CALIBRATION_SWEEP';self.points=[];self.verification=[];self.model=None;self.progress=0
   self.worker=threading.Thread(target=self._run,daemon=True);self.worker.start()
 def _measure_command(self,hw,command,target):
  actual=hw.set_command(command)
  if self.canceled.wait(self.config['settle']):raise RuntimeError('Canceled')
  result=hw.measure(target,self.config['duration'],self.config['confidence'],self.config['stability']);result['command']=actual;return result
 def _run(self):
  hw=self.hardware;c=dict(self.config);eff=c['target_hz']*2**c.get('octave',0)
  try:
   notes=list(range(c['low'],c['high']+1,c['step']))
   if notes[-1]!=c['high']:notes.append(c['high'])
   total=len(notes)+6
   for i,n in enumerate(notes):
    target=eff*2**((n-c['reference'])/12);m=self._measure_command(hw,n,target)
    with self.lock:
     if self.canceled.is_set():raise RuntimeError('Canceled')
     self.points.append(m);self.current=m;self.progress=(i+1)/total
   model=fit(self.points,c['low'],c['high'],reference_note=c['reference'],reference_hz=eff);model['quantum']=1/273;model['reference_code']=hw.reference_code;model['codes_per_semitone']=273
   model['octave_shift']=12*c.get('octave',0);model['middle_note']=c['reference'];model['nominal_hz']=c['target_hz']
   anchors=model['anchors'];intervals=len(anchors)-1
   pairs=[(0,1/3),(0,2/3),(1,1/2)] if intervals==2 else [(0,.5),(intervals//2,.5),(intervals-1,.5)]
   targets=[anchors[i]['measured_note']*(1-t)+anchors[i+1]['measured_note']*t for i,t in pairs]
   with self.lock:
    if self.canceled.is_set():raise RuntimeError('Canceled')
    self.model=model;self.state='VERIFICATION'
   for i,target_note in enumerate(targets):
    hz=eff*2**((target_note-c['reference'])/12)
    before=self._measure_command(hw,target_note,hz);command=correction(model,target_note);m=self._measure_command(hw,command,hz)
    m.update(requested_note=target_note,before_error_cents=before['error_cents'],before_hz=before['hz'])
    with self.lock:
     if self.canceled.is_set():raise RuntimeError('Canceled')
     self.verification.append(m);self.current=m;self.progress=(len(notes)+(i+1)*2)/total
   with self.lock:
    if self.canceled.is_set():raise RuntimeError('Canceled')
    self.state='RESULTS_REVIEW' if max(abs(m['error_cents']) for m in self.verification)<=8 else 'VERIFICATION_FAILURE'
    self.error='' if self.state=='RESULTS_REVIEW' else 'Verification exceeded ±8 cents. Retune or repeat.'
  except Exception as e:
   with self.lock:
    if not self.canceled.is_set():self.state='HARDWARE_ERROR';self.error=str(e)
  finally:
   if hw:hw.close()
 def cancel(self):
  self.canceled.set()
  with self.lock:hw=self.hardware;self.hardware=None;self.state='CANCELED';self.error=''
  if hw:hw.close()
 def retune(self):
  with self.lock:
   if self.state!='VERIFICATION_FAILURE':raise ValueError('No failed verification to retry')
   if self.worker and self.worker.is_alive():raise ValueError('Measurement is finishing')
   old=self.hardware;self.hardware=None
  if old:old.close()
  self.setup(self.config)
 def save(self):
  with self.lock:
   if self.state!='RESULTS_REVIEW' or not self.store:raise ValueError('No verified result to save')
   if self.worker and self.worker.is_alive():raise ValueError('Measurement is finishing')
   p={'schema':1,'id':new_id(),'backend':'MPC_XL_CV1','name':self.config['name'],'instrument':self.config['instrument'],'cv_output':'CV 1','gate':'CV 2','audio_input':self.config['audio_input'],'created':datetime.now(timezone.utc).isoformat(),'settings':{k:self.config[k] for k in ('tolerance','stability','confidence','duration','settle')},'reference':self.reference,'model':copy.deepcopy(self.model),'points':copy.deepcopy(self.points),'verification':copy.deepcopy(self.verification)}
   self.store.save(p);self.profile=p;self.state='PROFILE_SAVED';return p
 def load(self,ident):
  if not self.store:raise ValueError('Profile storage unavailable')
  p=self.store.load(ident)
  with self.lock:self.profile=p;self.model=copy.deepcopy(p['model']);self.state='PROFILE_SAVED'
 def delete_profile(self,ident):
  if not self.store:raise ValueError('Profile storage unavailable')
  self.store.delete(ident)
  with self.lock:
   if self.profile and self.profile['id']==ident:self.profile=None;self.model=None;self.state='INACTIVE'
 def toggle(self,on):raise ValueError('Playback correction is not connected yet')
