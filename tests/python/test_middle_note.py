"""Middle-note, octave-free calibration end to end with a simulated oscillator, through the real playback map."""
import math,sys,tempfile,time,unittest
from pathlib import Path
from real_controller import RealReferenceController,CENTER_CODE
from real_profiles import RealStore
import cv_playback_map as pm
def midi_hz(n):return 440*2**((n-69)/12)
class Osc:
 """CV code -> Hz. `sound_at_center` = MIDI note sounded at code 8192; tracking slope and a gentle bow (non-linear)."""
 def __init__(self,sound_at_center,slope=.97,bow=.004):self.c0=sound_at_center;self.slope=slope;self.bow=bow
 def note(self,code):x=(code-CENTER_CODE)/273;return self.c0+self.slope*x+self.bow*x*x/24
 def hz(self,code):return midi_hz(self.note(code))
class Hw:
 """Same code arithmetic as real_reference.HardwareReference."""
 def __init__(self,osc):self.osc=osc;self.running=False;self.reference_code=6553;self.reference_note=60;self.code=6553;self.closed=False;self.held=None
 def start(self,note):self.running=True;self.held=note;self.reference_note=note;self.code=self.reference_code
 def set_reference_code(self,code):self.code=self.reference_code=code;return code
 def set_command(self,note):
  code=round(self.reference_code+(note-self.reference_note)*273)
  if not 0<=code<=16383:raise ValueError('Selected range exceeds the CV output')
  self.code=code;return self.reference_note+(code-self.reference_code)/273
 def _m(self,target):hz=self.osc.hz(self.code);return dict(hz=hz,target_hz=target,error_cents=1200*math.log2(hz/target),spread_cents=.2,confidence=.99,rms=.1)
 def measure(self,target,duration,confidence,stability):return self._m(target)
 def reference_sample(self,target,duration,confidence):return self._m(target)
 def close(self):self.closed=True;self.running=False
CFG=dict(name='Synth 1',instrument='Analog synth',cv_output='CV 1',gate='CV 2',audio_input='Detected channel 1',reference=69,target_hz=440.0,low=0,high=0,step=6,duration=.22,settle=0,tolerance=3,stability=3,confidence=.9)
class MiddleNote(unittest.TestCase):
 def calibrate(self,osc,cfg=CFG):
  d=tempfile.mkdtemp();hw=Hw(osc);store=RealStore(Path(d));c=RealReferenceController(lambda _:hw,store)
  c.setup(dict(cfg));self.assertEqual(hw.held,60);self.assertEqual(hw.reference_note,cfg['reference']);self.assertEqual(hw.reference_code,CENTER_CODE)
  c.find_reference();self.assertEqual(c.state,'REFERENCE_STABLE',c.error);c.confirm();c.run()
  end=time.monotonic()+10
  while c.worker.is_alive() and time.monotonic()<end:time.sleep(.01)
  self.assertEqual(c.state,'RESULTS_REVIEW',c.error);return c,hw,c.save()
 def check_playback(self,profile,osc,shift):
  m=pm.build_map(profile)
  for n in range(45,94):                       # MPC notes across the calibrated 4 octaves
   native=6553+(n-60)*273
   sounded=osc.note(m[native])
   self.assertLess(abs(sounded-(n+shift))*100,1.5,f'MPC note {n} sounded {sounded:.3f}, wanted {n+shift}')
 def test_oscillator_an_octave_up_keeps_the_shift(self):
  osc=Osc(sound_at_center=80.6)              # near A5: nearest A is A5 (MIDI 81)
  c,hw,p=self.calibrate(osc)
  self.assertEqual(p['model']['octave_shift'],12);self.assertEqual(p['model']['middle_note'],69)
  self.assertEqual((c.config['low'],c.config['high']),(45,93))
  self.assertLess(abs(osc.note(hw.reference_code)-81)*100,3)          # tuned to A, in the oscillator's octave
  self.assertLess(abs(hw.reference_code-CENTER_CODE),6*273+50)        # within half an octave of 2.5 V
  self.assertLess(max(abs(v['error_cents']) for v in p['verification']),1.5)
  self.check_playback(p,osc,12)                                       # MPC A4 plays A5, every note in tune
 def test_same_oscillator_octave_down(self):
  osc=Osc(sound_at_center=57.3)              # nearest A is A3 (57)
  c,hw,p=self.calibrate(osc);self.assertEqual(p['model']['octave_shift'],-12);self.check_playback(p,osc,-12)
 def test_in_octave_behaves_like_before(self):
  osc=Osc(sound_at_center=68.8);c,hw,p=self.calibrate(osc);self.assertEqual(p['model']['octave_shift'],0);self.check_playback(p,osc,0)
 def test_far_from_center_never_runs_out_of_range(self):
  for center in (62.4,63.0,74.9,75.5):       # worst cases: the A is ~6 semitones away from 2.5 V
   osc=Osc(sound_at_center=center);c,hw,p=self.calibrate(osc)
   self.assertLessEqual(c.config['low'],46,center);self.assertGreaterEqual(c.config['high'],92,center)   # at worst the outermost step is skipped
   self.assertLess(max(abs(v['error_cents']) for v in p['verification']),1.5)
 def test_other_middle_note(self):
  cfg=dict(CFG,reference=60,target_hz=midi_hz(60));osc=Osc(sound_at_center=71.7)   # nearest C is C5 (72)
  c,hw,p=self.calibrate(osc,cfg);self.assertEqual(p['model']['octave_shift'],12);self.assertEqual((c.config['low'],c.config['high']),(36,84))
  m=pm.build_map(p);self.assertLess(abs(osc.note(m[6553])-72)*100,1.5)               # MPC C4 plays C5
 def test_edge_reference_trims_instead_of_failing(self):
  osc=Osc(sound_at_center=69);hw=Hw(osc);c=RealReferenceController(lambda _:hw)
  c.setup(dict(CFG));hw.set_reference_code(1500)                       # wheel moved far down
  for _ in range(3):c.reference_measure()
  c.reference.update(error_cents=0,spread_cents=0);c.reference['octave']=0;c.state='REFERENCE_STABLE';c.reference_time=time.monotonic()
  c.confirm();self.assertEqual(c.config['low'],69-1500//273);self.assertEqual(c.config['high'],93);c.cancel()
 def test_middle_note_limits(self):
  for bad in (23,104):
   c=RealReferenceController(lambda _:Hw(Osc(69)))
   with self.assertRaises(ValueError):c.setup(dict(CFG,reference=bad))
 def test_old_profiles_still_map_absolutely(self):
  fx=Path(__file__).resolve().parents[1]/'fixtures'
  import json
  for f in fx.glob('*.json'):
   p=json.loads(f.read_text());self.assertNotIn('octave_shift',p['model']);pm.build_map(p)
if __name__=='__main__':unittest.main(verbosity=1)
