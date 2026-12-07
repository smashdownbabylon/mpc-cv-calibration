import unittest,tempfile,time
from native_app import NativeApp
import real_reference as rr
from real_audio import AudioError
class Modal(unittest.TestCase):
 def test_delete_dialog_is_modal(self):
  app=NativeApp(tempfile.mkdtemp());app.page='profiles';app.expanded=True;app.delete_pending='0'*32
  app.render()
  self.assertEqual(set(app._regions),{'delete_cancel','delete_confirm'})
  # the tap point that used to hit 'New calibration' (x 475-556, y 365-390) now resolves to delete_confirm
  hits=[k for k,r in app._regions.items() if r.contains(500,375)];self.assertEqual(hits,['delete_confirm'])
  hits=[k for k,r in app._regions.items() if r.contains(400,375)];self.assertEqual(hits,['delete_cancel'])
 def test_no_dialog_keeps_new_button(self):
  app=NativeApp(tempfile.mkdtemp());app.page='profiles';app.render();self.assertIn('new',app._regions)
class FakeAudio:
 def __init__(s,levels,channel=0):s.levels=list(levels);s.channel=channel;s.calls=0
 def meters(s,sec):
  s.calls+=1;v=s.levels.pop(0) if s.levels else s.last
  s.last=v
  if v is None:raise AudioError('not yet')
  ch=[{'rms':0.0}]*28;ch=list(ch);ch[s.channel]={'rms':v};return ch
class Signal(unittest.TestCase):
 def mk(s,levels,ch=0):
  h=rr.HardwareReference.__new__(rr.HardwareReference);h.audio=FakeAudio(levels,ch);return h
 def test_silence_fails_with_clear_message(self):
  h=self.mk([0.000003]);h.SIGNAL_WAIT=.5;t=time.monotonic()
  with self.assertRaises(AudioError) as e:h._require_signal()
  self.assertIn('No signal on input 1',str(e.exception));self.assertIn('CV track',str(e.exception));self.assertLess(time.monotonic()-t,1.5)
 def test_signal_passes_immediately(self):
  h=self.mk([0.011]);self.assertAlmostEqual(h._require_signal(),0.011);self.assertEqual(h.audio.calls,1)
 def test_signal_after_attack_and_ring_fill(self):
  h=self.mk([None,0.0001,0.011]);self.assertAlmostEqual(h._require_signal(),0.011)
 def test_input_2_reported(self):
  h=self.mk([0.0],ch=1);h.SIGNAL_WAIT=.2
  with self.assertRaises(AudioError) as e:h._require_signal()
  self.assertIn('input 2',str(e.exception))
if __name__=='__main__':unittest.main(verbosity=1)
