import os,sys,tempfile,textwrap,unittest
from pathlib import Path
from real_audio import AudioInput
from real_reference import HardwareReference

class ReferenceTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();d=Path(self.tmp.name);self.log=d/'commands';self.ring=d/'ring';self.ring.write_bytes(b'x')
  def program(name,body):
   p=d/name;p.write_text('#!'+sys.executable+'\n'+textwrap.dedent(body));p.chmod(0o700);return p
  self.notes=program('notes',f'''
import sys
print('READY target=129:2',flush=True)
for s in sys.stdin:
 with open({str(self.log)!r},'a') as f:f.write(s)
 if s.strip()=='QUIT':break
 print('OK',flush=True)
''')
  self.control=program('control',f'''
import os,sys,json
with open({str(self.log)!r},'a') as f:f.write('CONTROL '+sys.argv[2]+'\\n')
if sys.argv[2]=='capture':sys.stdout.buffer.write(bytes(int(sys.argv[4])*4))
elif sys.argv[2]=='meters':print(json.dumps({{'frames':int(sys.argv[3]),'rate':44100,'channels':[{{'index':i,'rms':float(os.environ.get('FAKE_RMS','0.011')) if i==0 else 0,'peak':0}} for i in range(28)]}}))
elif sys.argv[2]=='status':print('enabled=0 configured=1 head=0 calls=0 frames=0 dropped=0 rejected=0')
''')
  self.pitch=program('pitch',"""
import sys,json
sys.stdin.buffer.read()
print(json.dumps({'hz':130.8128,'confidence':.99,'rms':.2,'reason':''}))
""")
  self.writer=program('writer',f'''
import sys
with open({str(self.log)!r},'a') as f:f.write('CV '+sys.argv[3]+'\\n')
''')
 def tearDown(self):self.tmp.cleanup();os.environ.pop('FAKE_RMS',None)
 def test_silent_input_fails_releases_and_disarms(self):
  from real_audio import AudioError
  os.environ['FAKE_RMS']='0.000003'
  a=HardwareReference(self.ring,self.control,self.pitch,self.notes,0,self.writer,1234,7);a.SIGNAL_WAIT=.4
  with self.assertRaises(AudioError) as e:a.start(48)
  self.assertIn('No signal on input 1',str(e.exception));self.assertFalse(a.running)
  log=self.log.read_text();self.assertIn('HOLD 48',log);self.assertIn('QUIT',log);self.assertIn('CONTROL disarm',log)
 def test_reference_starts_measures_and_releases(self):
  a=HardwareReference(self.ring,self.control,self.pitch,self.notes,0)
  try:
   a.start(48);m=a.measure(130.8128);self.assertAlmostEqual(m['error_cents'],0,places=5);self.assertAlmostEqual(a.reference_sample(130.8128)['error_cents'],0,places=5);self.assertEqual(len(a.audio.meters()),28)
  finally:a.close()
  log=self.log.read_text();self.assertIn('CONTROL arm',log);self.assertIn('HOLD 48',log);self.assertIn('QUIT',log);self.assertIn('CONTROL disarm',log)
 def test_rejects_invalid_channel_and_note(self):
  with self.assertRaises(ValueError):AudioInput(self.ring,self.control,self.pitch,28)
  a=HardwareReference(self.ring,self.control,self.pitch,self.notes,0)
  try:
   with self.assertRaises(ValueError):a.start(90)
  finally:a.close()
  self.assertNotIn('HOLD 90',self.log.read_text())
 def test_cv_commands_are_bounded_and_restored(self):
  a=HardwareReference(self.ring,self.control,self.pitch,self.notes,0,self.writer,123,42)
  try:
   a.start(60);a.set_command(61);self.assertEqual(a.last_code,6826)
   with self.assertRaises(ValueError):a.set_command(128)
  finally:a.close()
  log=self.log.read_text();self.assertIn('CV 6826',log);self.assertTrue(log.rstrip().endswith('CONTROL disarm'));self.assertGreaterEqual(log.count('CV 6553'),2)
 def test_calibrating_marker_lifecycle(self):
  marker=self.ring.parent/'calibrating'
  a=HardwareReference(self.ring,self.control,self.pitch,self.notes,0,self.writer,1234,7)
  a.start(48);self.assertEqual(marker.read_text().strip(),str(os.getpid()));a.close();self.assertFalse(marker.exists())
  os.environ['FAKE_RMS']='0.000003';b=HardwareReference(self.ring,self.control,self.pitch,self.notes,0,self.writer,1234,7);b.SIGNAL_WAIT=.3
  with self.assertRaises(Exception):b.start(48)
  self.assertFalse(marker.exists())
if __name__=='__main__':unittest.main(verbosity=2)
