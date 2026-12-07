"""Explicitly simulated backend; never touches an MPC, audio device or MIDI."""
import math, random
from pitch import note_hz

class SimulatedBackend:
    sample_rate = 12000
    def __init__(self, seed=123, waveform='saw', scale=.035, curve=.012):
        self.rng=random.Random(seed); self.waveform=waveform; self.scale=scale; self.curve=curve
        self.offset_cents=-17.; self.reference=60; self.note=None; self.gate=False
        self.missing=False; self.unstable=False; self.sample_idx=0; self.noise=.006; self.limit=(36.,84.); self.quantum=1/120
    def send_pitch(self, note, gate=True):
        if not math.isfinite(note) or not self.limit[0] <= note <= self.limit[1]: raise ValueError('simulated output outside configured range')
        self.note=round(note/self.quantum)*self.quantum; self.gate=bool(gate)
        return self.note
    def release(self): self.gate=False; self.note=None
    def read_audio(self, duration=.22):
        if not .1 <= duration <= 1.: raise ValueError('invalid duration')
        n=int(self.sample_rate*duration)
        if self.missing or self.note is None: return [0.0]*n
        error=self.offset_cents + 100*self.scale*(self.note-self.reference) + self.curve*(self.note-self.reference)**2
        if self.unstable:
            self.sample_idx+=1;error+=45 if self.sample_idx%2 else -45
        f=note_hz(self.note)*2**(error/1200); phase=self.rng.random()*2*math.pi
        out=[]
        for i in range(n):
            x=2*math.pi*f*i/self.sample_rate+phase
            if self.waveform=='sine': v=math.sin(x)
            elif self.waveform=='triangle': v=sum(((-1)**((k-1)//2))*math.sin(k*x)/(k*k) for k in (1,3,5,7))
            elif self.waveform=='pulse': v=sum(math.sin(k*x)/k for k in (1,3,5,7))
            elif self.waveform=='saw': v=sum(math.sin(k*x)/k for k in (1,2,3,4,5))
            else: raise ValueError('unknown simulated waveform')
            out.append(.30*v + self.rng.uniform(-self.noise,self.noise))
        return out
