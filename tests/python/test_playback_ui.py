import json, os, shutil, tempfile, unittest
from pathlib import Path
from native_app import NativeApp
from real_profiles import RealStore
FIX=str(Path(__file__).resolve().parents[1]/'fixtures')
class UI(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.mkdtemp(); self.root=Path(self.t)/'cv'/'profiles'; self.root.mkdir(parents=True)
        for f in os.listdir(FIX): shutil.copy(os.path.join(FIX,f), self.root)
        self.sess=Path(self.t)/'sess'; self.sess.mkdir()
        os.environ['MPC_CV_PROFILE_ROOT']=str(self.root); os.environ['TMPDIR']=str(self.sess)
        self.app=NativeApp(Path(self.t)/'sim'); self.app.enable_hardware_option(lambda c:None, RealStore(self.root))
        self.app.page='profiles'
    def tearDown(self): shutil.rmtree(self.t)
    def settings(self): return json.loads((self.root.parent/'playback.json').read_text())
    def text(self): self.app.render(); return self.app
    def test_enable_needs_profile(self):
        self.app.render(); self.assertNotIn('enable', self.app._regions)        # disabled button: no region
        self.app.handle('enable') if hasattr(self.app,'handle') else None
        self.assertFalse((self.root.parent/'playback.json').exists())
    def act(self, a):
        for name in ('dispatch','action','on_action','handle_action'):
            if hasattr(self.app, name): return getattr(self.app, name)(a)
        raise AttributeError('no action entry point')
    def test_enable_then_bypass(self):
        self.app.controller.load('c5ebb49031424f68885b919fcf590cc9'); self.app.render()
        self.assertIn('enable', self.app._regions); self.assertNotIn('bypass', self.app._regions)
        self.act('enable'); self.assertEqual(self.settings(), {'enabled': True, 'profile_id': 'c5ebb49031424f68885b919fcf590cc9'})
        self.assertEqual(oct((self.root.parent/'playback.json').stat().st_mode & 0o777), '0o600')
        self.app.render(); self.assertNotIn('enable', self.app._regions); self.assertIn('bypass', self.app._regions)
        self.act('bypass'); self.assertEqual(self.settings(), {'enabled': False, 'profile_id': 'c5ebb49031424f68885b919fcf590cc9'})
    def test_other_profile_enabled_offers_switch(self):
        self.app.controller.load('c5ebb49031424f68885b919fcf590cc9'); self.act('enable')
        self.app.controller.load('6102082a6947417b92ddc175d6ff4d82'); self.app.render()
        self.assertIn('enable', self.app._regions); self.assertIn('bypass', self.app._regions)
        self.act('enable'); self.assertEqual(self.settings()['profile_id'], '6102082a6947417b92ddc175d6ff4d82')
    def test_service_error_shown(self):
        self.app.controller.load('c5ebb49031424f68885b919fcf590cc9'); self.act('enable')
        (self.sess/'playback.status').write_text(json.dumps({'state':'error','error':'Selected profile no longer exists'}))
        self.assertEqual(self.app._playback_service_error(), 'Selected profile no longer exists')
        self.app.render()
    def test_saved_dates_and_order(self):
        from native_app import saved_label
        self.assertEqual(saved_label('2026-12-02T16:48:06.580903+00:00'), '2 Dec 2026, 16:48 UTC')
        self.assertEqual(saved_label(None), 'date unknown')
        drawn=[]; orig=self.app._text
        self.app._text=lambda d,x,y,t,*a,**k:(drawn.append(t),orig(d,x,y,t,*a,**k))
        self.app.controller.load('c5ebb49031424f68885b919fcf590cc9'); self.act('enable'); self.app.expanded=True; self.app.render()
        dates=[t for t in drawn if t.startswith('Saved ')]
        self.assertEqual(dates[0], 'Saved 2 Dec 2026, 16:48 UTC  ·  IN USE')   # newest first, marked in use
        self.assertTrue(dates[1].startswith('Saved 10 Nov 2026'))
        self.assertTrue(any('saved 2 Dec 2026' in t for t in drawn))           # header line
        self.app.image.save(os.path.join(tempfile.gettempdir(),'profiles.png'))
    def test_new_calibration_button_in_hardware_mode(self):
        self.app.render(); self.assertIn('new', self.app._regions)
        self.app.controller.load('c5ebb49031424f68885b919fcf590cc9'); self.act('enable'); self.app.render(); self.assertIn('new', self.app._regions)
if __name__=='__main__': unittest.main(verbosity=1)
