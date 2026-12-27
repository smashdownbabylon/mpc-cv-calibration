"""Native-rendered port of the CV calibration simulator. No hardware I/O.

The layout and actions follow the existing HTML simulator. This module renders
with Pillow/FreeType, maintains a retained image and reports damaged rectangles.
The existing controller is the only source of calibration/profile behavior.
"""
import copy, json, math, os, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
ROOT=Path(__file__).resolve().parent
for path in (ROOT/'vendor',ROOT/'vendor-host'):  # bundled Pillow (device) or host test copy
 if path.exists():sys.path.insert(0,str(path))
if (ROOT.parent/'backend').is_dir():sys.path.append(str(ROOT.parent/'backend'))  # source tree: cv_active, cv_playback_map
from PIL import Image,ImageDraw,ImageFont
from controller import Controller
from profiles import Store
from pitch import note_hz
from touch import Rect
from framebuffer import Frame

W,H=1280,800
BG='#101317';PANEL='#1b2025';EDGE='#3a4348';FG='#f0f3f1';MUTED='#aab5ba';CYAN='#67d8d1';TEAL='#398b85';GOLD='#f0bc57';RED='#5c3434'
DEFAULT=dict(name='Synth 1',instrument='Analog synth (simulated)',cv_output='Sim CV 1',audio_input='Sim Input 1',gate='Sim Gate 1',reference=48,target_hz=note_hz(48),low=48,high=72,step=4,duration=.22,settle=.02,tolerance=5,stability=3,confidence=.90)

def note_label(n):
 n=round(n);return ('C','C#','D','D#','E','F','F#','G','G#','A','A#','B')[n%12]+str(n//12-1)+' · MIDI '+str(n)

def saved_label(created):
 """'2026-12-02T16:48:06.58+00:00' -> '2 Dec 2026, 16:48 UTC' (profiles store UTC)."""
 from datetime import datetime,timezone
 try:
  t=datetime.fromisoformat(str(created));t=t.astimezone(timezone.utc) if t.tzinfo else t
  return f"{t.day} {t.strftime('%b %Y, %H:%M')} UTC"
 except (TypeError,ValueError):return 'date unknown'


class NativeApp:
 def __init__(self,profiles_dir,font_regular=None,font_bold=None):
  self.profiles_dir=Path(profiles_dir);self.store=Store(profiles_dir);self.controller=Controller(self.store);self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='cv-measure');self.hardware_factory=None;self.hardware_mode=False
  self.lock=threading.RLock();self.config=copy.deepcopy(DEFAULT);self.config['try_note']=60;self.page='setup';self.expanded=False;self.settings_page=0;self.profile_page=0;self.delete_pending=None;self.try_result=None;self.keyboard=None;self.keyboard_text='';self.error='';self.busy=False;self.pending_action=None;self.pending_cv_delta=0;self.reference_focused=False;self.cv_step=3;self.queued_tune=None;self.display_offset=None;self.dragging=False;self.last_reference_poll=time.monotonic();self.tuner=None;self.tuner_channel=0;self.test_note=None;self._notes=None;self.notes_factory=None
  self.view=None;self.font_regular=font_regular or self._find_font(False);self.font_bold=font_bold or self._find_font(True);self.fonts={};self.image=None;self.base=None;self.dirty=[];self._last_signature=None;self._tune_signatures={};self._regions={};self.profile_rows=[];self._redraw_all=True
  self.exit_enabled=False;self.exit_requested=False;self.outputs=None;self.out_rows=[];self.out_status={};self.out_loaded={};self.out_cfg=None
 def _find_font(self,bold):
  candidates=('/usr/share/fonts/ttf/LiberationSans-'+('Bold' if bold else 'Regular')+'.ttf','/System/Library/Fonts/Supplemental/Arial'+(' Bold' if bold else '')+'.ttf','/usr/share/fonts/truetype/liberation/LiberationSans-'+('Bold' if bold else 'Regular')+'.ttf')  # MPC, macOS, Debian/Ubuntu (fonts-liberation)
  return next((x for x in candidates if Path(x).is_file()),None)
 def font(self,size,bold=False):
  key=(size,bold)
  if key not in self.fonts:self.fonts[key]=ImageFont.truetype((self.font_bold if bold else self.font_regular) or 'DejaVuSans.ttf',size)
  return self.fonts[key]
 def screen(self):
  if self.keyboard:return 'keyboard'
  if self.view:return self.view
  if self.page=='profiles':return 'profiles'
  st=self.controller.snapshot()['state']
  if st in ('INACTIVE','CANCELED','SETUP','HARDWARE_ERROR'):return 'setup' if st!='SETUP' else 'tune'
  if st in ('AWAITING_AUDIO_SIGNAL','MANUAL_TUNING','FINDING_REFERENCE','REFERENCE_STABLE','REFERENCE_CONFIRMED'):return 'tune'
  if st in ('CALIBRATION_SWEEP','MEASUREMENT_RETRY','FITTING_CORRECTION','VERIFICATION'):return 'sweep'
  if st in ('VERIFICATION_FAILURE','RESULTS_REVIEW'):return 'results'
  return 'profiles'
 def regions(self):return dict(self._regions)
 def invalidate(self):self._redraw_all=True
 def enable_hardware_option(self,factory,real_store=None):
  from real_controller import RealReferenceController
  from real_profiles import RealStore
  self.hardware_factory=factory;self.hardware_mode=True;self.page='setup';self.expanded=False;self.display_offset=None
  self.config=copy.deepcopy(DEFAULT);self.config['try_note']=60
  self.config.update(instrument='Analog synth',cv_output='CV 1',gate='CV 2',audio_input='Detected channel 1',reference=69,target_hz=note_hz(69),low=45,high=93,step=6)
  self.controller=RealReferenceController(factory,real_store or RealStore(self.profiles_dir/'real'));self.invalidate()
 def _async(self,fn,queue=False):
  with self.lock:
   if self.busy:
    if queue:self.pending_action=fn;return True
    return False
   self.busy=True
  def run():
   try:fn();self.error=''
   except (ValueError,OSError,RuntimeError,KeyError) as e:self.error=str(e)
   finally:
    with self.lock:
     self.busy=False;cv_pending=self.pending_cv_delta!=0;pending=None if cv_pending else self.pending_action
     if not cv_pending:self.pending_action=None
    if cv_pending:self._drain_cv()
    elif pending:self._async(pending,queue=True)
    elif self.queued_tune is not None:self._drain_tune()
  self.pool.submit(run);return True
 def _drain_tune(self):
  with self.lock:
   if self.busy or self.queued_tune is None:return
   value=self.queued_tune;self.queued_tune=None
  def work():self.controller.tune_simulation(value);self.controller.reference_measure()
  self._async(work)
 def _drain_cv(self):
  with self.lock:
   if self.busy or not self.pending_cv_delta:return
   delta=self.pending_cv_delta;self.pending_cv_delta=0
  self._async(lambda:self.controller.adjust_reference(delta))
 def _start(self):
  def work():self.controller.setup(dict(self.config));self.controller.reference_measure()
  self.page='automatic';self._async(work)
 def _save_keyboard(self):
  name=self.keyboard;value=self.keyboard_text.strip()
  try:
   if name in ('name','instrument'):
    if not value:raise ValueError('Enter a value')
   else:
    value=float(value) if name in ('target_hz','duration','settle','tolerance','stability','confidence') else int(value)
   if name=='reference' and self.hardware_mode and not 24<=value<=103:raise ValueError('middle note')
   self.config[name]=value
   if name=='reference':
    self.config['target_hz']=note_hz(value)
    if self.hardware_mode:self.config['low']=value-24;self.config['high']=value+24
   self.keyboard=None;self.error=''
  except ValueError:self.error='Enter a valid value'
  self.invalidate()
 def dispatch(self,action,value=None):
  if action.startswith('test_note:') and self.hardware_mode and self.screen()=='tuner':
   n=int(action[10:])
   if n==self.test_note:self._test_note_stop()
   else:self._test_note_play(n)
   self.invalidate();return
  if action=='tuner_input':
   self.tuner_channel=1-self.tuner_channel
   if self.tuner:self.tuner.set_channel(self.tuner_channel)
   self.invalidate();return
  if action=='exit' and self.exit_enabled:self.exit_requested=True;return
  if action=='go_live' and getattr(self,'go_live_available',False):self.go_live_requested=True;self.exit_requested=True;return   # overlay tile: hide; the user taps Hooky, which restarts MPC once with the hooks
  if action.startswith('out_') and self.outputs is not None:
   k=int(action.split(':')[1]);row=self.out_rows[k];fmt=dict(self.outputs).get(row['output'])
   if action.startswith('out_toggle:'):
    if fmt is None:self.error=row['output']+': message format not confirmed yet';self.invalidate();return
    if not row['profile_id']:self.error=row['output']+': choose a profile first';self.invalidate();return
    row['enabled']=not row['enabled']
   elif action.startswith('out_profile:'):
    ids=['']+[p['id'] for p in self._out_profiles()];cur=row['profile_id'] if row['profile_id'] in ids else ''
    row['profile_id']=ids[(ids.index(cur)+1)%len(ids)]
    if not row['profile_id']:row['enabled']=False
   self._apply_outputs();return
  if action.startswith('nav:') and action[4:] in ('setup','tune','sweep','results','profiles','tuner','outputs'):
   self.view=action[4:];self.expanded=False;self.invalidate();return
  if action=='cancel':
   self.queued_tune=None;self.pending_cv_delta=0;self.pending_action=None;self.reference_focused=False;self.view=None;self.controller.cancel();self.page='setup';self.keyboard=None;self.invalidate();return
  if action=='reference_select' and self.hardware_mode and self.screen()=='tune':self.reference_focused=True;self.invalidate();return
  if action=='reference_step' and self.hardware_mode and self.screen()=='tune':self.cv_step=3 if self.cv_step==273 else 273;self.invalidate();return
  if action=='find_reference' and self.hardware_mode and self.screen()=='tune':self._async(self.controller.find_reference,queue=True);return
  if action=='wheel' and self.hardware_mode and self.reference_focused and self.screen()=='tune':
   if isinstance(value,int) and value:
    with self.lock:self.pending_cv_delta=max(-16383,min(16383,self.pending_cv_delta+value*self.cv_step))
    self._drain_cv()
   return
  if action=='tune':
   with self.lock:self.display_offset=max(-50,min(50,float(value)));self.queued_tune=self.display_offset
   self._drain_tune();return
  if action=='start':self.view=None;self._start();return
  if action=='confirm':self.view=None;self._async(lambda:(self.controller.confirm(),self.controller.run()),queue=True);return
  if action=='save':self.view=None;self._async(self.controller.save,queue=True);return
  if action=='retry':self.view=None;self._async(lambda:(self.controller.retune(),self.controller.reference_measure()),queue=True);return
  if action=='profiles':
   if self.controller.snapshot()['state'] not in ('INACTIVE','CANCELED','PROFILE_SAVED','CORRECTION_ENABLED','CORRECTION_BYPASSED'):self.controller.cancel()
   self.view=None;self.page='profiles';self.expanded=False;self.invalidate();return
  if action=='new':self.view=None;self.controller.cancel();self.page='setup';self.expanded=False;self.invalidate();return
  if action in ('enable','bypass'):
   if self.hardware_mode:
    p=self._shown_profile(self.controller.snapshot())
    if action=='enable' and not p:self.error='Select a profile first';self.invalidate();return
    cur_on,cur_pid=self._playback()
    try:self._save_playback(action=='enable',p['id'] if p else cur_pid);self.error=''
    except OSError as e:self.error='Could not save the playback setting: '+str(e)
    self.invalidate();return
   self._async(lambda:self.controller.toggle(action=='enable'));return
  if action=='details':self.expanded=not self.expanded;self.invalidate();return
  if action=='settings_page':self.settings_page=1-self.settings_page;self.invalidate();return
  if action=='profile_next':self.profile_page+=1;self.invalidate();return
  if action=='profile_prev':self.profile_page=max(0,self.profile_page-1);self.invalidate();return
  if action=='try_note':
   try:self.try_result=self.controller.apply_simulated(self.config['try_note']);self.error=''
   except ValueError as e:self.error=str(e)
   self.invalidate();return
  if action.startswith('select:'):self._async(lambda:self.controller.load(action[7:]));return
  if action.startswith('delete:'):self.delete_pending=action[7:];self.invalidate();return
  if action=='delete_cancel':self.delete_pending=None;self.invalidate();return
  if action=='delete_confirm':
   ident=self.delete_pending;self.delete_pending=None;self._async(lambda:self.controller.delete_profile(ident));self.invalidate();return
  if action.startswith('edit:'):self.keyboard=action[5:];self.keyboard_text=str(self.config[self.keyboard]);self.invalidate();return
  if action.startswith('cycle:'):
   k=action[6:];opts=({'cv_output':['CV 1'],'audio_input':['Detected channel 1','Detected channel 2'],'gate':['CV 2'],'step':[6,3,2,1]} if self.hardware_mode else {'cv_output':['Sim CV 1','Sim CV 2','Sim CV 3','Sim CV 4'],'audio_input':['Sim Input 1','Sim Input 2'],'gate':['Sim Gate 1','None'],'step':[4,2,6]})[k];self.config[k]=opts[(opts.index(self.config[k])+1)%len(opts)];self.invalidate();return
  if action=='key:ok':self._save_keyboard();return
  if action=='key:back':self.keyboard_text=self.keyboard_text[:-1];self.invalidate();return
  if action=='key:cancel':self.keyboard=None;self.invalidate();return
  if action.startswith('key:'):self.keyboard_text=(self.keyboard_text+action[4:])[:120];self.invalidate();return
 def enable_outputs(self,outputs_conf,table,ctl,data):
  """Takeover tile: the active list (one row per CV output, each with a profile and an on/off switch)."""
  import cv_active
  self.out_cfg=(Path(table),Path(ctl),Path(data));self.outputs=cv_active.read_outputs(outputs_conf);self.out_rows=cv_active.load_active(self.outputs,data);self._apply_outputs(save=False)
 def _out_profiles(self):
  from real_profiles import RealStore
  try:return sorted(RealStore(self.out_cfg[2]/'profiles').list(),key=lambda p:str(p.get('created','')),reverse=True)
  except Exception:return []
 def _apply_outputs(self,save=True):
  import cv_active
  table,ctl,data=self.out_cfg
  try:
   if save:cv_active.save_active(self.out_rows,data)
   self.out_status={n:(st,dt) for n,st,dt in cv_active.apply(table,ctl,self.outputs,self.out_rows,data,self.out_loaded)};self.error=''
  except Exception as e:self.error='Correction table not updated: '+str(e)[:80]
  self.invalidate()
 def shutdown(self):
  self.queued_tune=None
  if self.tuner:self.tuner.stop()
  self._test_note_stop()
  self.controller.cancel();self.pool.shutdown(wait=False,cancel_futures=True)
 def tick(self,dragging=False):
  """Refresh the tuning measurement without blocking touch or the UI."""
  self._tuner_manage()
  if dragging or self.busy or self.queued_tune is not None or self.screen()!='tune':return
  if self.controller.snapshot()['state'] not in ('MANUAL_TUNING','REFERENCE_STABLE'):return
  if time.monotonic()-self.last_reference_poll<(.3 if self.hardware_mode else 2):return
  self.last_reference_poll=time.monotonic();self._async(self.controller.reference_measure)
 def _text(self,d,x,y,text,size=20,color=FG,bold=False):d.text((x,y),str(text),font=self.font(size,bold),fill=color)
 def _rect(self,d,box,fill,outline=None,radius=5):d.rounded_rectangle(box,radius=radius,fill=fill,outline=outline,width=1)
 def _button(self,d,action,label,x,y,w,h=50,primary=False,danger=False,enabled=True):
  color=(TEAL if primary else RED if danger else '#364348') if enabled else '#293035';self._rect(d,(x,y,x+w,y+h),color,EDGE);self._text(d,x+14,y+13,label,17,FG if enabled else MUTED,True)
  self._regions.pop(action,None)
  if enabled:self._regions[action]=Rect(x,y,w,h)
 def _field(self,d,name,label,x,y,w,cycle=False):
  self._text(d,x,y,label,15,MUTED,True);self._rect(d,(x,y+23,x+w,y+71),'#0f1418','#536066');value=self.config[name]
  shown=note_label(value) if name=='reference' and self.hardware_mode else (f'{value:.2f}' if isinstance(value,float) else value)
  self._text(d,x+10,y+34,shown,18);self._regions[('cycle:' if cycle else 'edit:')+name]=Rect(x,y+23,w,48)
 def _shell(self,d,screen):
  d.rectangle((0,0,W,H),fill=BG);d.rectangle((0,0,W,77),fill='#252c31');d.rectangle((0,75,W,78),fill=TEAL)
  self._text(d,28,13,'CV CALIBRATION',23,FG,True);self._text(d,28,45,'Oscillator tracking and correction',15,MUTED);(self._button(d,'go_live','Go live · tap Hooky',998,14,242,h=44,primary=True) if getattr(self,'go_live_available',False) and not self.hardware_mode else (self._rect(d,(998,20,1240,52),GOLD),self._text(d,1008,27,'LIVE REFERENCE' if self.hardware_mode else 'SIMULATION · NO MPC I/O',14,'#171b1c',True)))
  tabs=(('setup','01 SETUP'),('tune','02 REFERENCE'),('sweep','03 CALIBRATE'),('results','04 RESULTS'),('profiles','05 PROFILES'))+((('tuner','06 TUNER'),) if self.hardware_mode else ())+((('outputs','%02d OUTPUTS'%(7 if self.hardware_mode else 6)),) if self.outputs is not None else ())
  step=205 if len(tabs)<=6 else 176
  for i,(name,title) in enumerate(tabs):
   x=28+i*step;d.rectangle((x,91,x+step-7,129),fill='#307d7a' if name==screen else '#252c31');self._text(d,x+15,102,title,14,FG if name==screen else MUTED,True)
   self._regions['nav:'+name]=Rect(x,91,step-7,38)
  d.rectangle((0,730,W,H),fill='#232b2e');self._text(d,28,755,'CV 1 pitch · CV 2 gate · live audio' if self.hardware_mode else 'Simulated CV and audio · no physical outputs controlled',15,MUTED)
  self._button(d,'profiles','Profiles',908,740,115)
  if self.exit_enabled:self._button(d,'exit',getattr(self,'exit_label','Exit to MPC'),1035,740,215,primary=True)   # tile: back to MPC
  self._rect(d,(28,148,982,715),PANEL,EDGE)
 def _setup(self,d):
  self._text(d,54,168,'01 / SETUP',16,CYAN,True);self._text(d,54,195,'Set up calibration',29,FG,True)
  self._text(d,54,235,'Track 2: CV 1 pitch, CV 2 gate. synth audio to MPC inputs.' if self.hardware_mode else 'Choose a name and simulated connections to get started.',17,MUTED)
  fields=[('name','Profile name',False),('instrument','Instrument',False),('cv_output','CV output',True),('audio_input','Audio input',True)]
  for i,(name,label,cycle) in enumerate(fields):self._field(d,name,label,54+(i%2)*440,275+(i//2)*87,418,cycle)
  self._button(d,'details','More settings  '+('−' if self.expanded else '+'),54,463,216)
  if self.expanded:
   fields=(([('gate','Gate',True),('reference','Middle note (MIDI)',False),('step','Spacing',True)] if self.hardware_mode else [('gate','Gate',True),('reference','Reference MIDI',False),('low','Low MIDI',False),('high','High MIDI',False),('step','Spacing',True)]) if self.settings_page==0 else [('target_hz','Target Hz',False),('duration','Window seconds',False),('settle','Settle seconds',False),('tolerance','Tolerance cents',False),('stability','Stability cents',False),('confidence','Periodicity',False)])
   width=175 if self.settings_page==0 else 145
   for i,(name,label,cycle) in enumerate(fields):self._field(d,name,label,54+i*width,525,width-13,cycle)
   self._button(d,'settings_page','More  →' if self.settings_page==0 else '←  Back',310,463,145)
  else:self._text(d,54,534,('Middle note '+note_label(self.config['reference']).split(' ·')[0]+' in any octave, then 2 octaves below and above.') if self.hardware_mode else 'This is a simulation. No MPC inputs or outputs are controlled.',16,MUTED)
  self._button(d,'start','Start reference  →' if self.hardware_mode else 'Continue  →',54,644,240 if self.hardware_mode else 200,primary=True,enabled=not self.busy)
 def _tune_base(self,d):
  self._text(d,54,168,'02 / REFERENCE',16,CYAN,True);self._text(d,54,195,'Tune the oscillator',29,FG,True)
  self._text(d,54,235,'Select Reference CV and turn the data wheel, or use Auto find.' if self.hardware_mode else 'Move the simulated tuning control until the meter is centered.',17,MUTED)
  if self.hardware_mode:self._text(d,54,271,'MIDDLE NOTE · ANY OCTAVE',14,MUTED,True);self._text(d,54,295,note_label(self.config['reference']).split(' ·')[0]+' · '+f"{self.config['target_hz']:.2f} Hz",22,FG,True)
  else:self._text(d,54,271,'REFERENCE',14,MUTED,True);self._text(d,54,295,note_label(self.config['reference'])+' · '+f"{self.config['target_hz']:.2f} Hz",22,FG,True)
  self._text(d,500,271,'MEASURED',14,MUTED,True)
  if self.hardware_mode:self._text(d,54,684,'Leave the synth tuning controls as they are.',15,MUTED)
  else:self._text(d,54,536,'Simulated tuning',16,MUTED,True);self._text(d,54,684,'The slider changes only the simulated oscillator.',15,MUTED)
 def _tune_values(self,s):
  m=s['reference'];e=m['error_cents'] if m else None;offset=self.display_offset if self.display_offset is not None else s['sim_tuning_offset']
  stable=s['state']=='REFERENCE_STABLE' and not self.pending_cv_delta and self.queued_tune is None
  return {'reading':(m['hz'] if m else None,), 'meter':(e,stable,s['error'],self.error,s['state']), 'slider':None if self.hardware_mode else (offset,), 'cv':(s.get('reference_code'),self.reference_focused,self.cv_step,self.busy) if self.hardware_mode else None, 'confirm':(stable,)}
 def _tune_dynamic(self,d,s,parts):
  m=s['reference'];e=m['error_cents'] if m else None;offset=self.display_offset if self.display_offset is not None else s['sim_tuning_offset'];stable=s['state']=='REFERENCE_STABLE' and not self.pending_cv_delta and self.queued_tune is None
  if 'reading' in parts:self._text(d,500,295,f"{m['hz']:.2f} Hz" if m else '—',22,FG,True)
  if 'meter' in parts:
   for i in range(740):
    t=i/739;col=(141,74+int(95*(1-abs(2*t-1))),67+int(90*(1-abs(2*t-1)))) if abs(t-.5)>.16 else (78,176,163)
    d.line((55+i,374,55+i,391),fill=col)
   d.rectangle((424,367,426,399),fill=FG);pos=55+int(max(0,min(1,.5+(e or 0)/100))*739);d.rectangle((pos-2,365,pos+2,402),fill=FG)
   self._text(d,55,404,'Low',14,MUTED);self._text(d,392,404,'In tune',14,MUTED);self._text(d,760,404,'High',14,MUTED)
   self._text(d,55,439,f'{e:+.1f} cents' if e is not None else '—',34,FG,True)
   message=self.error or s['error'] or ('Finding the reference CV…' if s['state']=='FINDING_REFERENCE' else ('In tune — ready to continue' if stable else ('Too low' if e is not None and e<0 else 'Too high' if e is not None else 'Waiting for a usable signal')))
   if self.hardware_mode and e is not None and not stable:message+=' · Tune within ±'+str(self.config['tolerance'])+' cents to calibrate'
   self._text(d,55,492,message[:80],17,CYAN,True)
  if 'slider' in parts and not self.hardware_mode:
   d.rounded_rectangle((56,587,796,601),radius=7,fill='#445b5d');x=56+int((offset+50)/100*740);d.rounded_rectangle((x-9,571,x+9,618),radius=5,fill=CYAN);self._regions['tuning']=Rect(56,558,740,75)
  if 'cv' in parts and self.hardware_mode:
   code=s.get('reference_code');self._rect(d,(54,540,480,627),'#0f1418',CYAN if self.reference_focused else '#536066')
   self._text(d,69,550,'REFERENCE CV  '+('SELECTED' if self.reference_focused else 'TAP TO SELECT'),15,CYAN if self.reference_focused else MUTED,True)
   self._text(d,69,579,('Setting '+f'{100*code/16383:.2f}%' if code is not None else 'Start reference first'),20,FG,True)
   self._regions.pop('reference_select',None)
   if code is not None:self._regions['reference_select']=Rect(54,540,426,87)
   self._button(d,'reference_step','Coarse' if self.cv_step==273 else 'Fine',500,559,130,enabled=code is not None)
   self._button(d,'find_reference','Auto find',650,559,170,primary=True,enabled=code is not None)
  if 'confirm' in parts:
   self._regions.pop('confirm',None)
   self._button(d,'confirm','Calibrate  →' if self.hardware_mode else 'Continue  →',680,644,200,primary=True,enabled=stable)
 def _sweep(self,d,s):
  self._text(d,54,168,'03 / CALIBRATION',16,CYAN,True);self._text(d,54,205,'Checking the result' if s['state']=='VERIFICATION' else 'Measuring tracking',29,FG,True)
  self._text(d,54,255,'Please wait while the synth is measured.' if self.hardware_mode else 'Please wait while the simulated oscillator is measured.',17,MUTED);p=max(0,min(1,s['progress']));self._rect(d,(55,315,850,330),'#0e1417');d.rectangle((55,315,55+int(795*p),330),fill=CYAN);self._text(d,55,360,str(round(p*100))+'%',50,FG,True)
  if s['current']:self._text(d,55,450,'Current note: '+note_label(s['current']['command']),18,MUTED)
 def _results(self,d,s):
  saved=s['state']=='PROFILE_SAVED';good=s['state'] in ('RESULTS_REVIEW','PROFILE_SAVED');v=s['verification'];before=sum(abs(x['before_error_cents']) for x in v)/len(v) if v else 0;after=sum(abs(x['error_cents']) for x in v)/len(v) if v else 0
  self._text(d,54,168,'04 / RESULT',16,CYAN,True);self._text(d,54,205,'Calibration complete' if good else 'Check the tuning',29,FG,True)
  self._text(d,54,260,'Verification across separate notes.' if self.hardware_mode else 'Simulated verification across separate notes.',17,MUTED);self._text(d,54,316,'BEFORE',15,MUTED,True);self._text(d,54,345,f'{before:.1f} cents average',24,FG,True);self._text(d,470,316,'AFTER',15,MUTED,True);self._text(d,470,345,f'{after:.1f} cents average',24,CYAN,True)
  if self.hardware_mode and s['model']:
   anchors=s['model']['anchors'];sh=s['model'].get('octave_shift',0);self._text(d,54,420,'Measured: '+note_label(anchors[0]['measured_note']+sh)+' to '+note_label(anchors[-1]['measured_note']+sh)+(f"  (octave {sh//12:+d})" if sh else ''),17,MUTED)
  self._button(d,'save' if good else 'retry',('Profile saved' if saved else 'Save profile  →') if good else 'Retune and retry',54,500,240,primary=True,enabled=not self.busy and not saved);self._button(d,'new','Start over',310,500,160)
  self._button(d,'details','Tracking details  '+('−' if self.expanded else '+'),54,570,240)
  if self.expanded:
   self._text(d,320,585,'Notes: '+str(len(s['points']))+' anchors / '+str(len(v))+' verification',15,MUTED)
   for i,x in enumerate(v[:3]):self._text(d,320,610+i*21,note_label(x['requested_note'])+f"  {x['before_error_cents']:+.1f} → {x['error_cents']:+.1f} cents",14,CYAN)
   left,top,right,bottom=520,165,940,275;d.rectangle((left,top,right,bottom),fill='#11181c',outline=EDGE);d.line((left+15,(top+bottom)//2,right-15,(top+bottom)//2),fill=MUTED)
   lo=s['config']['low'];hi=s['config']['high'];span=max(1,hi-lo)
   curves=[(s['points'],'#f0bc57','command','error_cents'),(v,CYAN,'requested_note','error_cents')]
   for rows,color,xkey,ykey in curves:
    points=[]
    for row in rows:
     x=left+15+(right-left-30)*(row[xkey]-lo)/span;y=(top+bottom)/2-max(-100,min(100,row[ykey]))*(bottom-top-18)/200;points.append((x,y))
    if len(points)>1:d.line(points,fill=color,width=2)
    for x,y in points:d.ellipse((x-3,y-3,x+3,y+3),fill=color)
 def _playback_path(self):
  return Path(os.environ.get('MPC_CV_PROFILE_ROOT','/data/cv-calibration/profiles')).parent/'playback.json'
 def _cv1_row(self):return next((r for r in self.out_rows if r['output']=='CV 1'),None) if self.outputs is not None else None
 def _playback(self):
  row=self._cv1_row()
  if row is not None:return bool(row['enabled']),str(row['profile_id'] or '')   # active list: this page acts on CV1
  try:
   v=json.loads(self._playback_path().read_text());return bool(v.get('enabled')),str(v.get('profile_id') or '')
  except (OSError,ValueError,AttributeError):return False,''
 def _shown_profile(self,s):
  """The profile the Profiles page is about: the one measured or selected in this session, else the one CV 1 uses."""
  if s.get('profile') or not self.hardware_mode:return s.get('profile')
  try:return self.controller.store.load(self._playback()[1])
  except (ValueError,OSError,AttributeError):return None
 def _save_playback(self,on,pid):
  row=self._cv1_row()
  if row is not None:
   row['profile_id']=pid or '';row['enabled']=bool(on and pid);self._apply_outputs()
   st,dt=self.out_status.get('CV 1',('off',''))
   if on and st!='on':
    row['enabled']=False;self._apply_outputs();raise OSError(str(dt) or self.error or st)
   if self.error:raise OSError(self.error)
   return
  path=self._playback_path();tmp=path.with_name('.playback.json.tmp')
  tmp.write_text(json.dumps({'enabled':bool(on),'profile_id':pid or ''}));os.chmod(tmp,0o600);os.replace(tmp,path)
 def _playback_service_error(self):
  try:
   st=json.loads((Path(os.environ.get('TMPDIR','/tmp'))/'playback.status').read_text())
   return st.get('error') or '' if st.get('state')=='error' else ''
  except (OSError,ValueError,AttributeError):return ''
 def _profiles(self,d,s):
  p=self._shown_profile(s);self._text(d,54,168,'05 / PROFILES',16,CYAN,True);self._text(d,54,205,p['name'] if p else 'No profile selected',29,FG,True);self._text(d,54,250,(p['instrument']+('  ·  saved '+saved_label(p.get('created')) if p.get('created') else '')) if p else 'Save or choose a profile to continue.',17,MUTED)
  if self.hardware_mode:
   on,pid=self._playback();mine=bool(p) and on and pid==p['id'];err=self._playback_service_error()
   if err and on:status,color=err.upper()[:60],'#e8a65a'
   elif mine:status,color='CORRECTION ENABLED',CYAN
   elif on:status,color='CORRECTION ENABLED WITH ANOTHER PROFILE',CYAN
   else:status,color='CORRECTION BYPASSED',MUTED
   self._text(d,54,290,status,17,color,True)
   self._button(d,'enable','Enable',54,340,140,primary=True,enabled=bool(p) and not mine);self._button(d,'bypass','Bypass',205,340,140,enabled=on)
  else:
   self._text(d,54,290,'CORRECTION ENABLED' if s['enabled'] else 'CORRECTION BYPASSED',17,CYAN,True)
   self._button(d,'enable','Enable',54,340,140,primary=True,enabled=bool(p) and not s['enabled']);self._button(d,'bypass','Bypass',205,340,140,enabled=bool(p) and s['enabled'])
  self._button(d,'new','New calibration',356,340,200)
  self._button(d,'details','Manage saved profiles  '+('−' if self.expanded else '+'),54,420,310)
  if self.expanded:
   entries=sorted(self.controller.store.list(),key=lambda e:str(e.get('created','')),reverse=True);start=self.profile_page*2
   on,pid=self._playback() if self.hardware_mode else (False,'')
   for i,item in enumerate(entries[start:start+2]):
    y=485+i*65;self._text(d,54,y+3,item['name'],17,FG,True)
    self._text(d,54,y+28,'Saved '+saved_label(item.get('created'))+('  ·  IN USE' if on and item['id']==pid else ''),14,CYAN if on and item['id']==pid else MUTED)
    self._button(d,'select:'+item['id'],'Select',590,y,100);self._button(d,'delete:'+item['id'],'Delete',705,y,100,danger=True)
   if self.profile_page:self._button(d,'profile_prev','← Back',54,625,120)
   if start+2<len(entries):self._button(d,'profile_next','More →',190,625,120)
  elif p and not self.hardware_mode:
   self._field(d,'try_note','Try a simulated MIDI note',54,495,250)
   self._button(d,'try_note','Calculate command',320,518,220)
   if self.try_result is not None:self._text(d,555,533,f'Command {self.try_result:.3f}',17,CYAN,True)
  if self.delete_pending:
   self._rect(d,(285,275,845,460),'#252c31',EDGE);self._text(d,310,300,'Delete this profile?' if self.hardware_mode else 'Delete this simulated profile?',22,FG,True)
   self._regions.clear()   # modal: buttons under the dialog (e.g. 'New calibration') must not receive the tap
   self._button(d,'delete_cancel','Cancel',310,365,150);self._button(d,'delete_confirm','Delete',475,365,150,danger=True)
 # ---- tuner (hardware mode): always available from the 06 TUNER tab ----
 def _tuner_manage(self):
  want=self.hardware_mode and self.screen()=='tuner'
  if want and not (self.tuner and self.tuner.running()):
   if self.tuner is None:
    from cv_tuner import Tuner
    self.tuner=Tuner(os.environ.get('TMPDIR','/tmp'),self.tuner_channel,ring=getattr(self,'audio_ring',None))
   if time.monotonic()-getattr(self,'_tuner_retry',0)>3:
    self._tuner_retry=time.monotonic();self.tuner.start();self.invalidate()
  elif not want and self.tuner and (self.tuner.running() or self.tuner.armed_by_me):self.tuner.stop();self._tuner_retry=0
  if not want and self._notes:self._test_note_stop()
 TEST_NOTES=((48,'C3'),(55,'G3'),(60,'C4'),(67,'G4'),(72,'C5'))
 def _measuring(self):return bool(getattr(self.controller,'hardware',None))
 def _test_note_play(self,n):
  if self._measuring():self.error='Test notes are unavailable while a calibration measurement runs';return
  try:
   if self._notes is None:
    if self.notes_factory:self._notes=self.notes_factory()
    else:
     from real_reference import CvNotes
     self._notes=CvNotes(Path(os.environ.get('TMPDIR','/tmp'))/'cv_notes')
    self._notes.start()
   self._notes.hold(n);self.test_note=n;self.error=''
  except Exception as e:
   self._test_note_stop();self.error='Test note failed: '+str(e)[:60]
 def _test_note_stop(self):
  notes,self._notes,self.test_note=self._notes,None,None
  if notes:
   try:notes.close()
   except Exception:pass
 def _tuner_reading(self):
  return self.tuner.snapshot() if self.tuner else (None,'')
 def _tuner_signature(self):
  r,e=self._tuner_reading()
  if not r:return ('none',e)
  if r['state']!='pitch':return (r['state'],min(20,int(r['rms']*1000)),e)
  return ('pitch',r['midi'],round(r['cents']*2)/2,round(r['hz'],1),min(20,int(r['rms']*1000)),e)
 def _playback_state(self):
  row=self._cv1_row()
  if row is not None:
   st=self.out_status.get('CV 1',('off',''))[0]
   if st=='on' and self._measuring():return 'calibrating',''
   return ('enabled',next((p['name'] for p in self._out_profiles() if p['id']==row['profile_id']),'')) if st=='on' else (st,'')
  try:st=json.loads((Path(os.environ.get('TMPDIR','/tmp'))/'playback.status').read_text())
  except (OSError,ValueError):return 'unknown',''
  return st.get('state','unknown'),st.get('name','')
 def _tuner_static(self):return (self.tuner_channel,self._playback_state(),(self.tuner.error if self.tuner and not self.tuner.running() else ''),self.test_note,self._measuring(),self.error)
 def _tuner_base(self,d):
  self._text(d,54,168,'06 / TUNER',16,CYAN,True);self._text(d,54,195,'Tuner',29,FG,True)
  self._text(d,54,235,'Shows the pitch on the selected input, with playback correction as set. Pads are inactive here: use Test note.',16,MUTED)
  self._button(d,'tuner_input','Input '+str(self.tuner_channel+1),54,640,150)
  self._text(d,54,592,'TEST NOTE',13,MUTED,True);busy=self._measuring()
  for i,(n,lab) in enumerate(self.TEST_NOTES):
   x=150+i*100;on=self.test_note==n
   self._button(d,'test_note:'+str(n),('■ ' if on else '')+lab,x,578,90,h=44,primary=on,enabled=not busy)
  self._text(d,660,592,'Tap to hold · tap again to stop' if not busy else 'Unavailable while measuring',14,MUTED)
  state,name=self._playback_state()
  label={'enabled':('PLAYBACK CORRECTION ON'+(' · '+name if name else ''),CYAN),'calibrating':('PLAYBACK CORRECTION PAUSED WHILE MEASURING',GOLD),'error':('PLAYBACK CORRECTION ERROR — SEE PROFILES','#f0746e')}.get(state,('PLAYBACK CORRECTION BYPASSED',MUTED))
  self._text(d,230,655,label[0],16,label[1],True)
  err=self.error or (self.tuner.error if self.tuner and not self.tuner.running() else '')
  if err:self._text(d,230,682,err[:80],15,'#f0746e')
 def _tuner_dynamic(self,d):
  r,e=self._tuner_reading()
  for i in range(740):
   t=i/739;col=(141,74+int(95*(1-abs(2*t-1))),67+int(90*(1-abs(2*t-1)))) if abs(t-.5)>.1 else (78,176,163)
   d.line((55+i,452,55+i,470),fill=col)
  d.rectangle((424,444,426,478),fill=FG)
  for c,lab in ((-50,'-50'),(-25,'-25'),(25,'+25'),(50,'+50')):self._text(d,55+int((c+50)/100*739)-14,484,lab,13,MUTED)
  if r and r['state']=='pitch':
   c=r['cents'];good=abs(c)<=3;self._text(d,54,268,r['name'],96,CYAN if good else FG,True)
   self._text(d,330,300,f"{r['hz']:.2f} Hz",28,FG,True);self._text(d,330,342,'MIDI '+str(r['midi']),18,MUTED)
   pos=55+int(max(0,min(1,.5+c/100))*739);d.rectangle((pos-3,440,pos+3,482),fill=CYAN if good else GOLD)
   self._text(d,54,512,f'{c:+.1f} cents',34,CYAN if good else FG,True)
   self._text(d,330,522,'In tune' if good else ('Flat' if c<0 else 'Sharp'),20,CYAN if good else GOLD,True)
  else:
   msg={'silent':'No signal','unclear':'Signal not clear enough'}.get(r['state'] if r else '', 'Listening…' if self.tuner and self.tuner.running() else '—')
   self._text(d,54,300,msg,40,MUTED,True)
   if r and r['state']=='silent':self._text(d,54,350,'Is a CV track selected in Main, and the instrument audible on input '+str(self.tuner_channel+1)+'?',17,MUTED)
  lvl=min(1.0,(r['rms']/0.05) if r else 0.0);self._text(d,640,392,'LEVEL',13,MUTED,True);self._rect(d,(700,390,960,406),'#0f1418','#536066')
  if lvl>0:d.rectangle((701,391,701+int(258*lvl),405),fill=TEAL)
 def _keyboard(self,d):
  self._text(d,54,168,'ENTER '+self.keyboard.upper().replace('_',' '),20,CYAN,True);self._rect(d,(54,215,925,275),'#0f1418','#536066');self._text(d,68,230,self.keyboard_text,22)
  rows=('1234567890','QWERTYUIOP','ASDFGHJKL','ZXCVBNM .-')
  for r,row in enumerate(rows):
   for i,key in enumerate(row):self._button(d,'key:'+key,key if key!=' ' else 'SPACE',54+i*84,300+r*70,77,58)
  self._button(d,'key:back','Backspace',54,610,160);self._button(d,'key:cancel','Cancel',230,610,140);self._button(d,'key:ok','Done',385,610,140,primary=True)
 def _outputs_page(self,d):
  self._text(d,54,168,'%02d / OUTPUTS'%(7 if self.hardware_mode else 6),16,CYAN,True);self._text(d,54,195,'Active correction: one profile per CV output, each switched on or off on its own.',17,MUTED)
  names={p['id']:p['name'] for p in self._out_profiles()};fmts=dict(self.outputs)
  for k,row in enumerate(self.out_rows):
   y=230+k*54;name=row['output'];fmt=fmts.get(name);st,dt=self.out_status.get(name,('off',''))
   self._rect(d,(48,y,962,y+47),'#20272c',EDGE);self._text(d,64,y+13,name,19,FG,True)
   if fmt is None:
    self._text(d,170,y+15,'Message format not confirmed yet',16,MUTED);continue
   pname=names.get(row['profile_id'],'') if row['profile_id'] else ''
   self._text(d,170,y+15,(pname or ('Missing profile' if row['profile_id'] else 'No profile'))[:34],17,FG if pname else MUTED)
   self._button(d,'out_profile:'+str(k),'Profile ›',560,y+3,130,h=41)
   self._button(d,'out_toggle:'+str(k),'On' if row['enabled'] else 'Off',705,y+3,90,h=41,primary=row['enabled'],enabled=bool(row['profile_id']))
   label={'on':'CORRECTING','off':'OFF','error':'ERROR','unsupported':'—'}.get(st,st.upper());self._text(d,810,y+15,label,15,CYAN if st=='on' else ('#f0746e' if st=='error' else MUTED),True)
   if st=='error':self.error=name+': '+dt
 def render(self):
  s=self.controller.snapshot();screen=self.screen();progress=math.floor(s['progress']*5) if screen=='sweep' else s['progress'];sig=(screen,s['state'],s['enabled'],progress,self.busy,self.queued_tune,self.display_offset,s['reference']['hz'] if s['reference'] else None,s['reference']['error_cents'] if s['reference'] else None,self.expanded,self.keyboard_text,self.error,s['error'],(self._tuner_signature(),self._tuner_static()) if screen=='tuner' else None)
  if self.image is not None and not self._redraw_all and sig==self._last_signature:return self.image,[]
  # During tuning the stable shell is retained and only the reading/control area
  # is restored and repainted. Other screens redraw when their state changes.
  if screen=='tuner' and self.image is not None and self.base is not None and self._last_signature and self._last_signature[0]=='tuner' and not self._redraw_all and self._tuner_static()==getattr(self,'_tuner_static_sig',None):
   box=(48,262,975,572);self.image.paste(self.base.crop(box),box);d=ImageDraw.Draw(self.image);self._tuner_dynamic(d);dirty=[box]
  elif screen=='tune' and self.image is not None and self.base is not None and self._last_signature and self._last_signature[0]=='tune' and not self._redraw_all:
   boxes={'reading':(495,288,800,332),'meter':(48,355,820,525),'slider':(45,558,815,635),'cv':(45,535,900,635),'confirm':(675,638,890,700)}
   current=self._tune_values(s);changed=[key for key in boxes if current[key]!=self._tune_signatures.get(key)]
   for key in changed:
    box=boxes[key];self.image.paste(self.base.crop(box),box)
   d=ImageDraw.Draw(self.image);self._tune_dynamic(d,s,changed);dirty=[boxes[key] for key in changed];self._tune_signatures=current
  else:
   self.image=Image.new('RGB',(W,H),BG);d=ImageDraw.Draw(self.image);self._regions={};self._shell(d,screen)
   allowed={'setup':('INACTIVE','CANCELED','HARDWARE_ERROR','PROFILE_SAVED','CORRECTION_ENABLED','CORRECTION_BYPASSED'), 'tune':('SETUP','AWAITING_AUDIO_SIGNAL','MANUAL_TUNING','FINDING_REFERENCE','REFERENCE_STABLE','REFERENCE_CONFIRMED'), 'sweep':('CALIBRATION_SWEEP','MEASUREMENT_RETRY','FITTING_CORRECTION','VERIFICATION'), 'results':('VERIFICATION_FAILURE','RESULTS_REVIEW','PROFILE_SAVED')}
   if screen in allowed and s['state'] not in allowed[screen]:
    self.base=None;self._text(d,54,205,{'setup':'Setup is unavailable during this calibration','tune':'No active reference','sweep':'No calibration is running','results':'No calibration results yet'}[screen],24,FG,True)
   elif screen=='setup':self._setup(d)
   elif screen=='tune':self._tune_base(d);self.base=self.image.copy();self._tune_signatures=self._tune_values(s);self._tune_dynamic(d,s,self._tune_signatures)
   elif screen=='sweep':self._sweep(d,s)
   elif screen=='results':self._results(d,s)
   elif screen=='profiles':self._profiles(d,s)
   elif screen=='outputs':self._outputs_page(d)
   elif screen=='tuner':self._tuner_base(d);self.base=self.image.copy();self._tuner_static_sig=self._tuner_static();self._tuner_dynamic(d)
   else:self._keyboard(d)
   issue=self.error or (s['error'] if screen=='setup' else '')
   # Messages go in the footer, clear of every page's buttons. Tuner and an active reference show theirs in the page.
   if issue and screen!='tuner' and not (screen=='tune' and self.base is not None):
    d.rectangle((0,730,900,H),fill='#232b2e');size=17
    while size>12 and d.textlength(issue,font=self.font(size,True))>865:size-=1
    self._text(d,28,754,issue,size,'#f0746e',True)
   dirty=[(0,0,W,H)]
  self._last_signature=sig;self._redraw_all=False;self.dirty=dirty;return self.image,dirty
 def frame(self):
  image,_=self.render();f=Frame(W,H);f.data[:]=image.tobytes('raw','BGRX');return f
 def display_frame(self):
  """Produce the physical orientation directly in the native image library."""
  image,_=self.render();rotated=image.transpose(Image.Transpose.ROTATE_270);f=Frame(H,W);f.data[:]=rotated.tobytes('raw','BGRX');return f
