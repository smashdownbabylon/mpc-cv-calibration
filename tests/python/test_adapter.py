import math,tempfile,time,unittest
from pathlib import Path
from touch import Affine,GestureRouter,Rect
from framebuffer import Frame,rotate
from adapter import ShadowAdapter,note_label,W,H

def transform():return Affine.calibrate([((0,0),(0,0)),((2047,0),(W-1,0)),((0,2047),(0,H-1))],W,H)
def raw(x,y):return (x*2047/(W-1),y*2047/(H-1))
def tap(router,x,y):
    a,b=raw(x,y);assert router.down(1,a,b);router.up(1,a,b)
def wait(predicate,timeout=15):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        if predicate():return
        time.sleep(.02)
    raise AssertionError('timed out')
class AdapterTests(unittest.TestCase):
    def test_explicit_calibration_and_rejection(self):
        t=transform();self.assertEqual(t.map(0,0),(0,0));x,y=t.map(2047,2047);self.assertAlmostEqual(x,1279);self.assertAlmostEqual(y,799)
        self.assertIsNone(t.map(-10,0));self.assertIsNone(t.map(float('nan'),0))
        with self.assertRaises(ValueError):Affine.calibrate([((0,0),(0,0)),((1,1),(1,1)),((2,2),(2,2))],W,H)
        rot=Affine.calibrate([((0,0),(1279,0)),((0,2047),(0,0)),((2047,0),(1279,799))],W,H)
        x,y=rot.map(1023.5,1023.5);self.assertAlmostEqual(x,639.5);self.assertAlmostEqual(y,399.5)
    def test_stride_pixel_format_and_bounds(self):
        f=Frame(4,2,24);f.rect(0,0,4,2,0x112233);self.assertEqual(f.data[:4],bytes([0x33,0x22,0x11,0]));self.assertEqual(f.data[16:24],bytes(8));old=len(f.data);f.rect(-30,-30,1,1,0);f.text(-3,1,'A',2,0xffffff);self.assertEqual(len(f.data),old);self.assertTrue(f.png().startswith(b'\x89PNG'))
        with self.assertRaises(ValueError):Frame(8,3,16)
        with self.assertRaises(ValueError):Frame(8,3,0)
    def test_explicit_frame_rotation_with_padding(self):
        f=Frame(2,3,12)
        for y in range(3):
            for x in range(2):f.rect(x,y,1,1,0x000001+x+y*2)
        for angle in (0,90,180,270):
            rotated=rotate(f,angle)
            reverse=rotate(rotated,(-angle)%360)
            self.assertEqual((reverse.width,reverse.height),(2,3))
            for y in range(3):self.assertEqual(reverse.data[y*reverse.pitch:y*reverse.pitch+8],f.data[y*f.pitch:y*f.pitch+8])
        self.assertEqual((rotate(f,90).width,rotate(f,90).height),(3,2))
        with self.assertRaises(ValueError):rotate(f,45)
    def test_gesture_ownership_and_cancel(self):
        events=[];r=GestureRouter(transform(),lambda:{'go':Rect(10,10,100,100)},lambda a,v:events.append((a,v)))
        x,y=raw(20,20);self.assertTrue(r.down(7,x,y));self.assertFalse(r.down(8,x,y));r.up(8,x,y);self.assertEqual(events,[]);r.cancel();r.up(7,x,y);self.assertEqual(events,[])
        self.assertTrue(r.down(7,x,y));r.up(7,*raw(500,500));self.assertEqual(events,[]);tap(r,20,20);self.assertEqual(events,[('go',None)])
    def test_user_octaves(self):self.assertEqual(note_label(24),'C-3');self.assertEqual(note_label(48),'C-1')
    def test_simulated_touch_full_workflow(self):
        with tempfile.TemporaryDirectory() as d:
            a=ShadowAdapter(d);r=GestureRouter(transform(),a.regions,a.dispatch)
            self.assertEqual(a.screen(),'setup');f=a.frame();self.assertEqual(len(f.data),f.pitch*H)
            tap(r,120,570);self.assertEqual(a.screen(),'tune');self.assertEqual(a.controller.state,'MANUAL_TUNING')
            tap(r,105+720/2,480);wait(lambda:not a.busy());self.assertEqual(a.controller.state,'REFERENCE_STABLE')
            tap(r,940,590);wait(lambda:a.controller.worker is not None and not a.controller.worker.is_alive());s=a.controller.snapshot();self.assertEqual(s['state'],'RESULTS_REVIEW',s['error']);self.assertFalse(s['gate'])
            tap(r,830,580);self.assertEqual(a.controller.state,'PROFILE_SAVED');self.assertEqual(len(list(Path(d).glob('*.json'))),1)
            tap(r,100,530);self.assertEqual(a.controller.state,'CORRECTION_ENABLED');tap(r,100,530);self.assertEqual(a.controller.state,'CORRECTION_BYPASSED')
            tap(r,1050,740);self.assertEqual(a.controller.state,'CANCELED');self.assertFalse(a.controller.backend.gate)
    def test_cancel_during_slider_activity(self):
        with tempfile.TemporaryDirectory() as d:
            a=ShadowAdapter(d);a.dispatch('start');a.dispatch('tune',0);a.dispatch('cancel');wait(lambda:not a.busy());self.assertEqual(a.controller.state,'CANCELED');self.assertFalse(a.controller.backend.gate);self.assertIsNone(a.controller.backend.note)
if __name__=='__main__':unittest.main(verbosity=2)
