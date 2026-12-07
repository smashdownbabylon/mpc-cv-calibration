import json, os, shutil, tempfile, unittest
from pathlib import Path
from native_app import NativeApp
from real_profiles import RealStore
SHOT=tempfile.gettempdir()+'/'  # screenshots for manual inspection
class FakeTuner:
    def __init__(s): s.r=None; s.error=''; s.armed_by_me=False; s._run=False; s.channel=0; s.starts=0; s.stops=0
    def running(s): return s._run
    def start(s): s._run=True; s.armed_by_me=True; s.starts+=1
    def stop(s): s._run=False; s.armed_by_me=False; s.stops+=1
    def set_channel(s,c): s.channel=c
    def snapshot(s): return (dict(s.r) if s.r else None), s.error
class Base(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.mkdtemp(); root=Path(self.t)/'cv'/'profiles'; root.mkdir(parents=True)
        self.sess=Path(self.t)/'sess'; self.sess.mkdir(); os.environ['MPC_CV_PROFILE_ROOT']=str(root); os.environ['TMPDIR']=str(self.sess)
        self.app=NativeApp(Path(self.t)/'sim')
    def tearDown(self): shutil.rmtree(self.t)
    def hw(self): self.app.enable_hardware_option(lambda c:None, RealStore(Path(os.environ['MPC_CV_PROFILE_ROOT']))); self.ft=FakeTuner(); self.app.tuner=self.ft
class TunerUI(Base):
    def test_no_tuner_tab_in_simulation(self):
        self.app.render(); self.assertNotIn('nav:tuner', self.app._regions)
    def test_tab_starts_and_leaving_stops(self):
        self.hw(); self.app.render(); self.assertIn('nav:tuner', self.app._regions)
        self.app.tick(); self.assertEqual(self.ft.starts, 0)                    # not on tuner: never started
        self.app.dispatch('nav:tuner'); self.app.tick(); self.assertTrue(self.ft.running())
        self.app.dispatch('nav:profiles'); self.app.tick(); self.assertFalse(self.ft.running()); self.assertEqual(self.ft.stops, 1)
    def test_shutdown_stops_tuner(self):
        self.hw(); self.app.dispatch('nav:tuner'); self.app.tick(); self.app.shutdown(); self.assertFalse(self.ft.running())
    def test_renders_and_updates_partially(self):
        self.hw(); (self.sess/'playback.status').write_text(json.dumps({'state':'enabled','name':'Example synth'}))
        self.app.dispatch('nav:tuner'); self.app.tick(); img,dirty=self.app.render(); self.assertEqual(dirty,[(0,0,1280,800)])
        img.save(SHOT+'tuner_listening.png')
        self.ft.r={'state':'pitch','hz':261.8,'midi':60,'cents':1.2,'name':'C4','rms':.011,'confidence':.99}
        img,dirty=self.app.render(); self.assertEqual(dirty,[(48,262,975,572)]); img.save(SHOT+'tuner_c4.png')
        img,dirty=self.app.render(); self.assertEqual(dirty,[])                  # unchanged reading: nothing sent
        self.ft.r={'state':'pitch','hz':125.0,'midi':47,'cents':-21.4,'name':'B2','rms':.03,'confidence':.99}
        img,dirty=self.app.render(); self.assertEqual(dirty,[(48,262,975,572)]); img.save(SHOT+'tuner_flat.png')
        (self.sess/'playback.status').write_text(json.dumps({'state':'bypassed'}))
        img,dirty=self.app.render(); self.assertEqual(dirty,[(0,0,1280,800)])     # correction status change: full redraw
        self.ft.r={'state':'silent','rms':.000003}; img,_=self.app.render(); img.save(SHOT+'tuner_silent.png')
    def test_input_toggle(self):
        self.hw(); self.app.dispatch('nav:tuner'); self.app.tick(); self.app.render(); self.assertIn('tuner_input', self.app._regions)
        self.app.dispatch('tuner_input'); self.assertEqual(self.ft.channel, 1); self.assertEqual(self.app.tuner_channel, 1)
class FakeNotes:
    def __init__(s,log): s.log=log
    def start(s): s.log.append('start')
    def hold(s,n): s.log.append(('hold',n))
    def close(s): s.log.append('close')
class TestNotes(Base):
    def setUp(self):
        super().setUp(); self.hw(); self.log=[]; self.app.notes_factory=lambda: FakeNotes(self.log)
        self.app.dispatch('nav:tuner'); self.app.tick(); self.app.render()
    def test_buttons_present(self):
        for n in (48,55,60,67,72): self.assertIn('test_note:%d'%n, self.app._regions)
    def test_hold_switch_stop(self):
        self.app.dispatch('test_note:60'); self.assertEqual(self.log,['start',('hold',60)]); self.assertEqual(self.app.test_note,60)
        self.app.dispatch('test_note:67'); self.assertEqual(self.log[-1],('hold',67)); self.assertEqual(self.log.count('start'),1)
        self.app.dispatch('test_note:67'); self.assertEqual(self.log[-1],'close'); self.assertIsNone(self.app.test_note)
    def test_leaving_tab_releases(self):
        self.app.dispatch('test_note:48'); self.app.dispatch('nav:profiles'); self.app.tick(); self.assertEqual(self.log[-1],'close'); self.assertIsNone(self.app.test_note)
    def test_shutdown_releases(self):
        self.app.dispatch('test_note:72'); self.app.shutdown(); self.assertEqual(self.log[-1],'close')
    def test_refused_while_measuring(self):
        self.app.controller.hardware=type('HW',(),{'reference_code':7078,'running':True})(); self.app.invalidate(); self.app.render()
        self.assertNotIn('test_note:60', self.app._regions)
        self.app.dispatch('test_note:60'); self.assertEqual(self.log,[]); self.assertIn('unavailable', self.app.error)
        self.app.controller.hardware=None
    def test_failure_is_reported_and_cleaned(self):
        class Boom(FakeNotes):
            def hold(s,n): raise RuntimeError('note sender did not respond')
        self.app.notes_factory=lambda: Boom(self.log); self.app.dispatch('test_note:60')
        self.assertIsNone(self.app.test_note); self.assertIn('Test note failed', self.app.error); self.assertEqual(self.log[-1],'close')
    def test_screenshot_holding(self):
        self.ft.r={'state':'pitch','hz':261.7,'midi':60,'cents':0.7,'name':'C4','rms':.012,'confidence':.99}
        (self.sess/'playback.status').write_text('{"state":"enabled","name":"Example synth"}')
        self.app.dispatch('test_note:60'); img,_=self.app.render(); img.save(SHOT+'tuner_testnote.png')
if __name__=='__main__': unittest.main(verbosity=1)
