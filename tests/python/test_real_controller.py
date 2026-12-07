"""Exercise the measured sweep and profile using a synthetic oscillator."""
import math,sys,tempfile,time,unittest
from pathlib import Path
from real_controller import RealReferenceController
from real_profiles import RealStore
class FakeHardware:
 def __init__(self):self.running=False;self.command=60;self.reference_code=6553;self.closed=False
 def start(self,note):self.running=True;self.command=note
 def set_command(self,n):
  if not 60<=n<=67:raise ValueError('out of range')
  self.command=60+round((n-60)*273)/273;return self.command
 def measure(self,target,duration,confidence,stability):
  hz=261.625565*2**((self.command-60)*.9/12)
  return dict(hz=hz,target_hz=target,error_cents=1200*math.log2(hz/target),spread_cents=.2,confidence=.99,rms=.1)
 def reference_sample(self,target,duration,confidence):
  hz=261.625565*2**((self.command-60)*.9/12)
  return dict(hz=hz,target_hz=target,error_cents=1200*math.log2(hz/target),confidence=.99,rms=.1)
 def close(self):self.closed=True;self.running=False
# Three tests of the pre-middle-note controller (fixed reference note, fixed range) were removed on
# 2026-12-07: the deployed controller deliberately changed that behaviour; test_middle_note.py covers it.
class RealControllerTests(unittest.TestCase):
 def test_out_of_range_rejected_before_start(self):
  h=FakeHardware();c=RealReferenceController(lambda _:h)
  with self.assertRaises(ValueError):c.setup(dict(reference=60,low=48,high=72,step=2,target_hz=261.6,duration=.22,settle=0,tolerance=5,stability=3,confidence=.9))
  self.assertFalse(h.running)
if __name__=='__main__':unittest.main(verbosity=2)
