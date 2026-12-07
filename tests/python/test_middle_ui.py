import os,shutil,tempfile,unittest
from pathlib import Path
from native_app import NativeApp,note_label
from real_profiles import RealStore
SHOT=tempfile.gettempdir()+'/'  # screenshots for manual inspection
class MiddleUI(unittest.TestCase):
 def setUp(self):
  self.t=tempfile.mkdtemp();root=Path(self.t)/'p';root.mkdir();os.environ['MPC_CV_PROFILE_ROOT']=str(root);os.environ['TMPDIR']=self.t
  self.app=NativeApp(Path(self.t)/'sim');self.app.enable_hardware_option(lambda c:None,RealStore(root))
 def tearDown(self):shutil.rmtree(self.t)
 def test_defaults_A4(self):
  c=self.app.config;self.assertEqual((c['reference'],c['low'],c['high']),(69,45,93));self.assertAlmostEqual(c['target_hz'],440.0,3)
  self.assertTrue(note_label(69).startswith('A4'));self.assertTrue(note_label(60).startswith('C4'))
 def test_setup_shows_middle_note_only(self):
  self.app.dispatch('details');img,_=self.app.render();img.save(SHOT+'setup_middle.png')
  self.assertIn('edit:reference',self.app._regions);self.assertNotIn('edit:low',self.app._regions);self.assertNotIn('edit:high',self.app._regions)
 def test_editing_middle_moves_range(self):
  self.app.keyboard='reference';self.app.keyboard_text='60';self.app._save_keyboard()
  c=self.app.config;self.assertEqual((c['reference'],c['low'],c['high']),(60,36,84));self.assertAlmostEqual(c['target_hz'],261.6256,3)
  self.app.keyboard='reference';self.app.keyboard_text='110';self.app._save_keyboard();self.assertEqual(self.app.config['reference'],60);self.assertTrue(self.app.error)
if __name__=='__main__':unittest.main()
