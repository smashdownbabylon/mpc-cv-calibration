import tempfile,threading,time,unittest
from native_app import NativeApp

def wait_for(test,seconds=25):
 end=time.monotonic()+seconds
 while time.monotonic()<end:
  if test():return
  time.sleep(.02)
 raise AssertionError('timed out')

class NativeTests(unittest.TestCase):
 def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.app=NativeApp(self.tmp.name)
 def tearDown(self):self.app.shutdown();self.tmp.cleanup()
 def test_full_simulated_flow_and_retained_tune_regions(self):
  a=self.app;im,damage=a.render();self.assertEqual(damage,[(0,0,1280,800)]);self.assertIn('start',a.regions())
  a.dispatch('start');wait_for(lambda:not a.busy);self.assertEqual(a.screen(),'tune');a.render()
  a.dispatch('tune',0);wait_for(lambda:not a.busy and a.queued_tune is None);self.assertEqual(a.controller.state,'REFERENCE_STABLE')
  _,damage=a.render();self.assertTrue(damage);self.assertNotEqual(damage,[(0,0,1280,800)]);self.assertIn('confirm',a.regions())
  a.dispatch('confirm');wait_for(lambda:a.controller.state in ('RESULTS_REVIEW','VERIFICATION_FAILURE'),35);self.assertEqual(a.controller.state,'RESULTS_REVIEW');a.render();self.assertIn('save',a.regions())
  a.dispatch('save');wait_for(lambda:not a.busy);a.render();self.assertEqual(a.screen(),'profiles');self.assertIsNotNone(a.controller.profile)
  a.dispatch('enable');wait_for(lambda:not a.busy);self.assertTrue(a.controller.enabled)
  a.dispatch('try_note');self.assertIsInstance(a.try_result,float)
  a.dispatch('bypass');wait_for(lambda:not a.busy);self.assertFalse(a.controller.enabled)
 def test_setup_keyboard_all_settings_and_profile_navigation(self):
  a=self.app;a.render();a.dispatch('edit:name');a.keyboard_text='Studio';a.dispatch('key:ok');self.assertEqual(a.config['name'],'Studio')
  a.dispatch('details');a.render();self.assertIn('edit:reference',a.regions());a.dispatch('settings_page');a.render();self.assertIn('edit:confidence',a.regions())
  old=a.config['cv_output'];a.dispatch('cycle:cv_output');self.assertNotEqual(a.config['cv_output'],old)
  a.dispatch('profiles');a.render();self.assertEqual(a.screen(),'profiles');a.dispatch('new');a.render();self.assertEqual(a.screen(),'setup')
 def test_disabled_confirm_is_not_clickable(self):
  a=self.app;a.render();a.dispatch('start');wait_for(lambda:not a.busy);a.render();self.assertNotIn('confirm',a.regions())
  a.dispatch('tune',0);wait_for(lambda:not a.busy and a.queued_tune is None);a.render();self.assertIn('confirm',a.regions())
  a.dispatch('tune',-35);wait_for(lambda:not a.busy and a.queued_tune is None);a.render();self.assertNotIn('confirm',a.regions())
 def test_slider_repaints_only_its_own_region(self):
  a=self.app;a.render();a.dispatch('start');wait_for(lambda:not a.busy);a.render()
  a.display_offset=-5;_,damage=a.render()
  self.assertEqual(damage,[(45,558,815,635)])
 def test_reference_refresh_does_not_block_drag(self):
  a=self.app;a.render();a.dispatch('start');wait_for(lambda:not a.busy)
  a.last_reference_poll=0;a.tick(dragging=True);self.assertFalse(a.busy)
  a.tick(dragging=False);wait_for(lambda:not a.busy);self.assertGreater(a.last_reference_poll,0);self.assertIsNotNone(a.controller.reference)
 def test_native_display_frame_matches_existing_rotation(self):
  from native_ui_process import rotate_for_display
  a=self.app;a.render();reference=rotate_for_display(a.frame());direct=a.display_frame()
  self.assertEqual((reference.width,reference.height,reference.pitch,reference.data),(direct.width,direct.height,direct.pitch,direct.data))
 def test_rotated_dirty_patch_matches_complete_display_frame(self):
  from native_ui_process import patch_pixels
  a=self.app;image,_=a.render();full=a.display_frame()
  for box in ((0,0,1280,800),(45,558,815,635),(10,20,37,47)):
   x,y,w,h,data=patch_pixels(image,box)
   for row in range(h):self.assertEqual(data[row*w*4:(row+1)*w*4],full.data[(y+row)*full.pitch+x*4:(y+row)*full.pitch+(x+w)*4])
 def test_saved_touch_mapping_uses_verified_coordinates(self):
  from native_ui_process import use_saved_touch_mapping
  from touch_bridge import TouchBridge
  from pathlib import Path
  a=self.app;a.render();b=TouchBridge(a);b.feed('READY 0 2047 0 2047')
  path=Path(self.tmp.name)/'mapping';path.write_text('1 0 0 0 1 0')
  self.assertTrue(use_saved_touch_mapping(b,path));self.assertEqual(b.phase,'ACTIVE')
  b.feed('D 0 100 665');b.feed('U 0 100 665');wait_for(lambda:not a.busy);self.assertEqual(a.screen(),'tune')
 def test_explicit_action_is_not_lost_during_measurement(self):
  a=self.app;started=threading.Event();release=threading.Event();called=threading.Event()
  def measurement():started.set();release.wait(2)
  self.assertTrue(a._async(measurement));self.assertTrue(started.wait(1));self.assertTrue(a._async(called.set,queue=True));release.set();self.assertTrue(called.wait(2));wait_for(lambda:not a.busy)

if __name__=='__main__':unittest.main(verbosity=2)
