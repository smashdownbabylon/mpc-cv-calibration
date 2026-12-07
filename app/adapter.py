"""Calibration-to-Shadow adapter for offline testing only.

Consumes synthetic touch events and emits owned XRGB8888 frames; does not open
DRM, evdev, audio, MIDI or connect to the MPC. It uses the existing simulator's
controller instead of duplicating measurement or profile behavior.
"""
import sys, threading, math
from pathlib import Path
from controller import Controller
from profiles import Store
from pitch import note_hz
from framebuffer import Frame
from touch import Rect

W,H=1280,800
BG=0x10171b; PANEL=0x202a2e; FG=0xeaf3f1; MUTED=0x9bafb0; TEAL=0x62d5c8; BUTTON=0x347f79; AMBER=0xe5b75a; RED=0x995a55
DEFAULT={'name':'Shadow Demo','instrument':'Sim Oscillator','cv_output':'Sim CV 1','gate':'Sim Gate 1','audio_input':'Sim Input 1','low':48,'high':72,'reference':48,'target_hz':note_hz(48),'step':4,'settle':.02,'duration':.22}

def note_label(note):
    n=math.floor(note+.5); names=('C','C#','D','D#','E','F','F#','G','G#','A','A#','B')
    # Hardware-independent, user-requested convention: MIDI 24 = C-3.
    return names[n%12]+str(n//12-5)

class ShadowAdapter:
    def __init__(self,profiles_dir):
        self.controller=Controller(Store(profiles_dir));self.guard=threading.RLock();self.pending_tune=None;self.tuning_worker=None;self.last_error=''
    def screen(self):
        s=self.controller.snapshot(); st=s['state']
        if st in ('INACTIVE','CANCELED','SETUP','HARDWARE_ERROR'):return 'setup'
        if st in ('AWAITING_AUDIO_SIGNAL','MANUAL_TUNING','REFERENCE_STABLE','REFERENCE_CONFIRMED'):return 'tune'
        if st in ('CALIBRATION_SWEEP','MEASUREMENT_RETRY','FITTING_CORRECTION','VERIFICATION'):return 'sweep'
        if st in ('VERIFICATION_FAILURE','RESULTS_REVIEW'):return 'results'
        return 'profile'
    def regions(self):
        s=self.screen();regions={'cancel':Rect(1000,710,230,65)}
        if s=='setup':regions['start']=Rect(70,545,340,75)
        elif s=='tune':
            regions['tuning']=Rect(105,445,720,80)
            if self.controller.snapshot()['state']=='REFERENCE_STABLE' and not self.busy():regions['confirm']=Rect(900,560,300,75)
        elif s=='results':
            if self.controller.snapshot()['state']=='RESULTS_REVIEW':regions['save']=Rect(780,555,420,75)
            else:regions['retune']=Rect(780,555,420,75)
        elif s=='profile':regions['toggle']=Rect(70,500,350,75)
        return regions
    def busy(self):
        with self.guard:return self.tuning_worker is not None and self.tuning_worker.is_alive()
    def dispatch(self,action,value=None):
        if action=='cancel':
            with self.guard:self.pending_tune=None;self.controller.cancel()
            return
        if action=='tune':
            with self.guard:
                if self.screen()!='tune':return
                self.pending_tune=max(-50,min(50,float(value)))
                if self.tuning_worker is None or not self.tuning_worker.is_alive():
                    self.tuning_worker=threading.Thread(target=self._tuning_loop,daemon=True);self.tuning_worker.start()
            return
        try:
            if action=='start' and self.screen()=='setup': self.controller.setup(DEFAULT.copy());self.controller.reference_measure()
            elif action=='confirm' and self.screen()=='tune' and not self.busy():self.controller.confirm();self.controller.run()
            elif action=='save' and self.screen()=='results':self.controller.save()
            elif action=='retune' and self.screen()=='results':self.controller.retune();self.controller.reference_measure()
            elif action=='toggle' and self.screen()=='profile':self.controller.toggle(not self.controller.enabled)
        except (ValueError,OSError) as e:self.last_error=str(e)
    def _tuning_loop(self):
        while True:
            with self.guard:
                if self.pending_tune is None or self.screen()!='tune':self.pending_tune=None;return
                value=self.pending_tune;self.pending_tune=None
            try:self.controller.tune_simulation(value);self.controller.reference_measure()
            except (ValueError,OSError) as e:self.last_error=str(e)
    def frame(self,pitch=None):
        s=self.controller.snapshot();screen=self.screen();f=Frame(W,H,pitch);f.rect(0,0,W,H,BG);f.rect(0,0,W,78,PANEL);f.text(38,24,'CV CALIBRATION',4,FG);f.text(890,28,'SIMULATION ONLY',3,AMBER)
        f.rect(35,100,1210,570,PANEL)
        if screen=='setup':
            f.text(70,135,'SET UP CALIBRATION',5,FG);f.text(70,220,'SIM CV 1     SIM INPUT 1',4,MUTED);f.text(70,285,'REFERENCE MIDI 48  130.81 HZ',3,MUTED);self._button(f,self.regions()['start'],'START')
        elif screen=='tune':
            r=s['reference'];f.text(70,132,'TUNE THE OSCILLATOR',5,FG);f.text(70,220,'REFERENCE '+note_label(s['config']['reference'])+'  MIDI '+str(s['config']['reference']),3,MUTED)
            f.text(70,276,'TARGET '+format(s['config']['target_hz'],'.2f')+' HZ',4,FG)
            if r:
                e=r['error_cents'];f.text(70,345,'MEASURED '+format(r['hz'],'.2f')+' HZ',4,FG);f.text(725,345,format(e,'+.1f')+' CENTS',4,TEAL if abs(e)<=s['config']['tolerance'] else AMBER)
            else:f.text(70,345,'WAITING FOR SIGNAL',4,AMBER)
            bar=self.regions()['tuning'];f.rect(bar.x,bar.y+30,bar.w,16,0x445b5d);n=(s['sim_tuning_offset']+50)/100;f.rect(bar.x+int(n*(bar.w-12)),bar.y+10,12,55,TEAL);f.text(105,545,'SIMULATED TUNING',3,MUTED)
            if 'confirm' in self.regions():self._button(f,self.regions()['confirm'],'CONTINUE')
        elif screen=='sweep':
            f.text(70,145,'CALIBRATING',5,FG);f.text(70,245,str(round(s['progress']*100))+'%',7,TEAL);f.rect(70,365,1000,22,0x425255);f.rect(70,365,int(1000*s['progress']),22,TEAL)
        elif screen=='results':
            ok=s['state']=='RESULTS_REVIEW';f.text(70,145,'CALIBRATION COMPLETE' if ok else 'CHECK TUNING',5,FG)
            v=s['verification']
            if v:
                before=sum(abs(x['before_error_cents']) for x in v)/len(v);after=sum(abs(x['error_cents']) for x in v)/len(v)
                f.text(70,255,'BEFORE '+format(before,'.1f')+' CENTS',4,AMBER);f.text(70,330,'AFTER '+format(after,'.1f')+' CENTS',4,TEAL)
            label='SAVE PROFILE' if ok else 'RETUNE';self._button(f,self.regions()['save' if ok else 'retune'],label)
        else:
            f.text(70,145,'PROFILE',5,FG);f.text(70,230,'SHADOW DEMO',5,FG);f.text(70,315,'CORRECTION ENABLED' if s['enabled'] else 'CORRECTION BYPASSED',4,TEAL if s['enabled'] else AMBER);self._button(f,self.regions()['toggle'],'BYPASS' if s['enabled'] else 'ENABLE')
        self._button(f,self.regions()['cancel'],'CANCEL',RED)
        return f
    @staticmethod
    def _button(frame,rect,label,color=BUTTON):frame.rect(rect.x,rect.y,rect.w,rect.h,color);frame.text(rect.x+20,rect.y+25,label,3,FG)
