import array, os, socket, struct, tempfile, unittest, subprocess, sys, hashlib, time
from framebuffer import Frame
from frame_ipc import send_frame,receive_frame,send_touch,receive_touch
from touch import Affine,GestureRouter,Rect
class IPCTests(unittest.TestCase):
    def setUp(self):self.a,self.b=socket.socketpair(socket.AF_UNIX,socket.SOCK_DGRAM)
    def tearDown(self):self.a.close();self.b.close()
    def test_frame_transfer_and_lifetime(self):
        f=Frame(7,4,32);f.rect(0,0,7,4,0x123456);send_frame(self.a,f);w,h,p,data=receive_frame(self.b)
        self.assertEqual((w,h,p),(7,4,32));self.assertEqual(data,bytes(f.data));self.assertEqual(data[:4],b'\x56\x34\x12\x00')
    def test_frame_to_separate_process(self):
        source=Frame(16,8,80);source.rect(0,0,16,8,0x336699)
        code="import socket,sys,hashlib;from frame_ipc import receive_frame;s=socket.socket(fileno=int(sys.argv[1]));w,h,p,b=receive_frame(s);print(w,h,p,hashlib.sha256(b).hexdigest())"
        child=subprocess.Popen([sys.executable,'-c',code,str(self.b.fileno())],pass_fds=(self.b.fileno(),),stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        send_frame(self.a,source);out,err=child.communicate(timeout=10)
        self.assertEqual(child.returncode,0,err);self.assertEqual(out.strip(),f'16 8 80 {hashlib.sha256(source.data).hexdigest()}')
    def test_cross_process_calibration_interaction(self):
        from adapter import ShadowAdapter,W,H
        with tempfile.TemporaryDirectory() as d:
            app=ShadowAdapter(d);router=GestureRouter(Affine((1,0,0,0,1,0),W,H),app.regions,app.dispatch)
            code=("import socket,sys;from frame_ipc import receive_frame,send_touch;s=socket.socket(fileno=int(sys.argv[1]));"
                  "receive_frame(s);send_touch(s,'down',1,120,570);send_touch(s,'up',1,120,570);"
                  "receive_frame(s);send_touch(s,'down',1,465,480);send_touch(s,'up',1,465,480);"
                  "w,h,p,b=receive_frame(s);print('FRAMES_AND_TOUCH_OK',w,h,p,len(b))")
            self.a.settimeout(20)
            child=subprocess.Popen([sys.executable,'-c',code,str(self.b.fileno())],pass_fds=(self.b.fileno(),),stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            try:
                send_frame(self.a,app.frame());receive_touch(self.a,router);receive_touch(self.a,router)
                self.assertEqual(app.screen(),'tune');send_frame(self.a,app.frame());receive_touch(self.a,router);receive_touch(self.a,router)
                deadline=time.monotonic()+20
                while app.busy() and time.monotonic()<deadline:time.sleep(.02)
                self.assertEqual(app.controller.state,'REFERENCE_STABLE');send_frame(self.a,app.frame())
                out,err=child.communicate(timeout=20);self.assertEqual(child.returncode,0,err);self.assertIn('FRAMES_AND_TOUCH_OK 1280 800 5120 4096000',out)
            finally:
                app.dispatch('cancel')
                if child.poll() is None:child.kill();child.wait()
    def test_malformed_frames_and_extra_descriptors_rejected(self):
        self.a.send(b'bad');
        with self.assertRaises(ValueError):receive_frame(self.b)
        with tempfile.TemporaryFile() as f:
            packet=struct.pack('<4sIIIII',b'CVF1',1,1,1,4,4);f.write(b'1234');f.flush();self.a.sendmsg([packet],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[f.fileno(),f.fileno()]))])
            with self.assertRaises(ValueError):receive_frame(self.b)
    def test_touch_and_invalid_packets(self):
        e=[];t=Affine((1,0,0,0,1,0),100,100);r=GestureRouter(t,lambda:{'go':Rect(10,10,50,50)},lambda a,v:e.append(a))
        send_touch(self.a,'down',3,20,20);receive_touch(self.b,r);send_touch(self.a,'up',3,20,20);receive_touch(self.b,r);self.assertEqual(e,['go'])
        self.a.send(b'bad');
        with self.assertRaises(ValueError):receive_touch(self.b,r)
        with self.assertRaises(ValueError):send_touch(self.a,'down',1,float('nan'),1)
if __name__=='__main__':unittest.main(verbosity=2)
