"""Simulator state machine. No physical I/O; output always released on cancel/failure."""
import copy, math, threading, time
from datetime import datetime, timezone
from statistics import median
from backend import SimulatedBackend
from pitch import estimate, cents, note_hz
from model import fit, correction, CalibrationError
from profiles import new_id

class StateError(ValueError): pass

class Controller:
    def __init__(self,store,backend=None):
        self.store=store; self.backend=backend or SimulatedBackend(); self.lock=threading.RLock(); self.cancel_event=threading.Event(); self.worker=None
        self.state='INACTIVE'; self.config={}; self.reference=None; self.points=[]; self.verification=[]; self.model=None; self.profile=None; self.enabled=False; self.progress=0; self.error='';self.current=None;self.reference_time=0.
    def snapshot(self):
        with self.lock:
            return copy.deepcopy(dict(state=self.state,config=self.config,reference=self.reference,points=self.points,verification=self.verification,model=self.model,profile=self.profile,enabled=self.enabled,progress=self.progress,error=self.error,current=self.current,simulation=True,gate=self.backend.gate,sim_tuning_offset=self.backend.offset_cents))
    def require(self,*states):
        if self.state not in states: raise StateError('action not allowed in '+self.state)
    def setup(self,c):
        with self.lock:
            if self.worker and self.worker.is_alive(): raise StateError('measurement already running')
            self.require('INACTIVE','CANCELED','SETUP','HARDWARE_ERROR','PROFILE_SAVED','CORRECTION_BYPASSED','CORRECTION_ENABLED')
            for k in ('name','instrument','cv_output','audio_input'):
                if not isinstance(c.get(k),str) or not c[k].strip() or len(c[k])>120: raise StateError('enter '+k)
            try:
                lo,hi,ref,step=int(c['low']),int(c['high']),int(c['reference']),int(c['step'])
                target=float(c.get('target_hz',note_hz(ref))); duration=float(c.get('duration',.22)); settle=float(c.get('settle',.02)); tolerance=float(c.get('tolerance',5)); stability=float(c.get('stability',3)); confidence=float(c.get('confidence',.90))
            except (KeyError,TypeError,ValueError,OverflowError): raise StateError('invalid numeric setting')
            if not 36<=lo<hi<=84 or not lo<=ref<=hi or step<1 or step>12 or (hi-lo)//step<2: raise StateError('invalid simulated range or density')
            if not math.isfinite(target) or not 45<=target<=1500 or not .15<=duration<=.6 or not 0<=settle<=1: raise StateError('invalid target or measurement timing')
            if not all(math.isfinite(v) for v in (tolerance,stability,confidence)) or not 1<=tolerance<=20 or not .5<=stability<=20 or not .8<=confidence<=.999: raise StateError('invalid quality limits')
            if target*2**((lo-ref)/12)<60 or target*2**((hi-ref)/12)>550: raise StateError('selected range exceeds the simulator’s tested 60–550 Hz measurement band')
            self.backend.release(); self.backend.reference=ref; self.cancel_event.clear(); self.config={**c,'low':lo,'high':hi,'reference':ref,'step':step,'target_hz':target,'duration':duration,'settle':settle,'tolerance':tolerance,'stability':stability,'confidence':confidence};self.reference=None;self.points=[];self.verification=[];self.model=None;self.profile=None;self.enabled=False;self.error='';self.progress=0;self.state='SETUP'
    def send(self,n):
        with self.lock:
            if self.cancel_event.is_set(): raise StateError('canceled')
            return self.backend.send_pitch(n,gate=self.config.get('gate','None')!='None')
    def measure(self,n,reference_hz=None):
        actual=self.send(n)
        if self.cancel_event.wait(self.config['settle']): raise StateError('canceled')
        readings=[]
        for _ in range(3):
            if self.cancel_event.is_set(): raise StateError('canceled')
            m=estimate(self.backend.read_audio(self.config['duration']),self.backend.sample_rate)
            if m.hz is None or m.confidence<self.config['confidence']: raise StateError(m.reason or 'low measurement confidence')
            readings.append(m)
        hz=median(m.hz for m in readings); spread=max(abs(cents(m.hz,hz)) for m in readings)*2
        if spread>self.config['stability']: raise StateError(f"unstable oscillator: pitch spread exceeds {self.config['stability']:.1f} cents")
        target=reference_hz or note_hz(n)
        return {'command':actual,'hz':hz,'target_hz':target,'error_cents':cents(hz,target),'confidence':min(m.confidence for m in readings),'spread_cents':spread,'rms':median(m.rms for m in readings)}
    def reference_measure(self):
        with self.lock:
            self.require('SETUP','MANUAL_TUNING','REFERENCE_STABLE'); self.state='AWAITING_AUDIO_SIGNAL';self.error=''
        try: m=self.measure(self.config['reference'],self.config['target_hz'])
        except Exception as e:
            with self.lock:
                if self.cancel_event.is_set(): self.backend.release();return self.snapshot()
                self.state='MANUAL_TUNING';self.error=str(e);self.reference=None
            return self.snapshot()
        with self.lock:
            if self.cancel_event.is_set(): self.backend.release();return self.snapshot()
            self.reference=m;self.reference_time=time.monotonic();self.state='REFERENCE_STABLE' if abs(m['error_cents'])<=self.config['tolerance'] else 'MANUAL_TUNING';self.error='' if self.state=='REFERENCE_STABLE' else f"Adjust the oscillator’s physical tuning control to within ±{self.config['tolerance']:.1f} cents."
        return self.snapshot()
    def tune_simulation(self,offset):
        with self.lock:
            self.require('SETUP','MANUAL_TUNING','REFERENCE_STABLE')
            x=float(offset)
            if not math.isfinite(x) or abs(x)>100: raise StateError('invalid simulated tuning')
            self.backend.offset_cents=x; self.state='MANUAL_TUNING';self.reference=None
    def confirm(self):
        with self.lock:
            self.require('REFERENCE_STABLE')
            if not self.reference or time.monotonic()-self.reference_time>5 or abs(self.reference['error_cents'])>self.config['tolerance'] or self.reference['spread_cents']>self.config['stability']: raise StateError('reference is not tuned and stable')
            self.state='REFERENCE_CONFIRMED'
    def cancel(self):
        with self.lock:
            self.cancel_event.set();self.backend.release();self.state='CANCELED';self.error='Canceled; simulated gate released.';self.enabled=False
    def retune(self):
        with self.lock:
            self.require('VERIFICATION_FAILURE')
            if self.worker and self.worker.is_alive(): raise StateError('measurement is finishing')
            self.backend.release();self.reference=None;self.state='MANUAL_TUNING';self.error='Retune and confirm the reference before repeating.'
    def run(self):
        with self.lock:
            self.require('REFERENCE_CONFIRMED')
            if self.worker and self.worker.is_alive(): raise StateError('measurement already running')
            self.cancel_event.clear();self.state='CALIBRATION_SWEEP';self.points=[];self.verification=[];self.error='';self.worker=threading.Thread(target=self._run,daemon=True);self.worker.start()
    def _run(self):
        try:
            lo,hi,step=self.config['low'],self.config['high'],self.config['step']
            notes=list(range(lo,hi+1,step))
            if notes[-1]!=hi: notes.append(hi)
            for i,n in enumerate(notes):
                last=None
                for attempt in range(3):
                    try: m=self.measure(n,self.config['target_hz']*2**((n-self.config['reference'])/12));break
                    except StateError as e:
                        if self.cancel_event.is_set(): raise
                        last=e
                        with self.lock: self.state='MEASUREMENT_RETRY';self.error=f'Note {n}: {e}; retry {attempt+1}/2'
                        if attempt==2: raise last
                with self.lock:
                    if self.cancel_event.is_set(): raise StateError('canceled')
                    self.state='CALIBRATION_SWEEP';self.error='';self.points.append(m);self.current=m;self.progress=(i+1)/(len(notes)+3)
            with self.lock:
                if self.cancel_event.is_set(): raise StateError('canceled')
                self.state='FITTING_CORRECTION';self.model=fit(self.points,*self.backend.limit,reference_note=self.config['reference'],reference_hz=self.config['target_hz'])
                # Verification targets are held-out notes, not fitted anchors.
                a=self.model['anchors']; intervals=len(a)-1
                if intervals==2:
                    pairs=[(0,1/3),(0,2/3),(1,1/2)]
                else: pairs=[(0,1/2),(intervals//2,1/2),(intervals-1,1/2)]
                targets=[a[i]['measured_note']*(1-t)+a[i+1]['measured_note']*t for i,t in pairs]
                self.state='VERIFICATION'
            for i,target in enumerate(targets):
                target_hz=self.config['target_hz']*2**((target-self.config['reference'])/12)
                before=self.measure(target,target_hz)
                command=correction(self.model,target); m=self.measure(command,target_hz);m['requested_note']=target;m['before_error_cents']=before['error_cents'];m['before_hz']=before['hz']
                with self.lock:
                    if self.cancel_event.is_set(): raise StateError('canceled')
                    self.verification.append(m);self.current=m;self.progress=(len(notes)+i+1)/(len(notes)+3)
            with self.lock:
                if self.cancel_event.is_set(): raise StateError('canceled')
                self.state='RESULTS_REVIEW' if max(abs(m['error_cents']) for m in self.verification)<=8 else 'VERIFICATION_FAILURE'
                if self.state=='VERIFICATION_FAILURE': self.error='Measured verification exceeds ±8 cents. Retune, narrow the range, or repeat the sweep.'
        except Exception as e:
            with self.lock:
                if not self.cancel_event.is_set(): self.state='HARDWARE_ERROR';self.error=str(e)
        finally:
            with self.lock: self.backend.release()
    def save(self):
        with self.lock:
            self.require('RESULTS_REVIEW');
            if self.worker and self.worker.is_alive(): raise StateError('measurement is finishing')
            p={'schema':1,'id':new_id(),'backend':'SIMULATION','name':self.config['name'],'instrument':self.config['instrument'],'cv_output':self.config['cv_output'],'gate':self.config.get('gate','None'),'audio_input':self.config['audio_input'],'created':datetime.now(timezone.utc).isoformat(),'settings':{k:self.config[k] for k in ('tolerance','stability','confidence','duration','settle')},'reference':self.reference,'model':copy.deepcopy(self.model),'points':copy.deepcopy(self.points),'verification':copy.deepcopy(self.verification)}
            self.store.save(p);self.profile=p;self.state='PROFILE_SAVED';return p
    def load(self,ident):
        with self.lock:
            if self.worker and self.worker.is_alive(): raise StateError('measurement already running')
            self.backend.release();self.profile=self.store.load(ident);self.model=copy.deepcopy(self.profile['model']);self.enabled=False;self.state='PROFILE_SAVED'
    def toggle(self,on):
        with self.lock:
            self.require('PROFILE_SAVED','CORRECTION_ENABLED','CORRECTION_BYPASSED');self.enabled=bool(on);self.state='CORRECTION_ENABLED' if on else 'CORRECTION_BYPASSED'
    def delete_profile(self,ident):
        with self.lock:
            self.store.delete(ident)
            if self.profile and self.profile['id']==ident:
                self.profile=None;self.model=None;self.enabled=False;self.state='INACTIVE'
    def apply_simulated(self,n):
        with self.lock:
            self.require('CORRECTION_ENABLED','CORRECTION_BYPASSED','PROFILE_SAVED');return correction(self.model,float(n)) if self.enabled else float(n)
