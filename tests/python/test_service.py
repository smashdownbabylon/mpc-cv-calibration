import json, os, shutil, subprocess, sys, tempfile, time, unittest, struct, glob
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..'))
APP = os.path.join(REPO, 'app'); BACKEND = os.path.join(REPO, 'backend')
CTL_HOST = os.environ.get('CV_CORRECT_CTL') or os.path.join(REPO, 'build', 'host', 'cv_correct_ctl')  # tools/build.sh host
@unittest.skipUnless(os.path.exists(CTL_HOST), "needs build/host/cv_correct_ctl (run tools/build.sh host)")
class Service(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp(); self.d = os.path.join(self.t, 'sess'); os.mkdir(self.d)
        self.pr = os.path.join(self.t, 'profiles'); os.mkdir(self.pr)
        for p in glob.glob(os.path.join(HERE, '..', 'fixtures', '*.json')): shutil.copy(p, self.pr)
        shutil.copy(os.path.join(APP, 'real_profiles.py'), self.d)
        shutil.copy(CTL_HOST, os.path.join(self.d, 'cv_correct_ctl'))
        self.table = os.path.join(self.d, 'cv_correct.table')
        subprocess.run([os.path.join(self.d, 'cv_correct_ctl'), self.table, 'create'], check=True)
        self.settings = os.path.join(self.t, 'playback.json'); self.tile = os.path.join(self.t, 'state')
        open(self.tile, 'w').write('seq=1 active=0\n')
        env = dict(os.environ, CVCAL_DIR=self.d, MPC_CV_PLAYBACK=self.settings, MPC_CV_PROFILE_ROOT=self.pr, MPC_CV_STATE=self.tile, MPC_CV_POLL='0.05')
        self.p = subprocess.Popen([sys.executable, os.path.join(BACKEND, 'cv_playback_service.py')], env=env)
    def tearDown(self): self.p.terminate(); self.p.wait(); shutil.rmtree(self.t)
    def status(self):
        return subprocess.run([os.path.join(self.d, 'cv_correct_ctl'), self.table, 'status'], capture_output=True, text=True).stdout
    def app(self):
        try: return json.load(open(os.path.join(self.d, 'playback.status')))
        except Exception: return {}
    def wait(self, cond, what):
        for _ in range(100):
            if cond(): return
            time.sleep(0.05)
        self.fail(what + ' :: ' + self.status() + ' ' + json.dumps(self.app()))
    def setting(self, on, pid='c5ebb49031424f68885b919fcf590cc9'):
        json.dump({'enabled': on, 'profile_id': pid}, open(self.settings, 'w'))
    def test_lifecycle(self):
        self.wait(lambda: self.app().get('state') == 'bypassed', 'starts bypassed')
        self.assertIn('enabled=0', self.status())
        self.setting(True)
        self.wait(lambda: self.app().get('state') == 'enabled' and 'enabled=1 valid=1' in self.status(), 'enable applies profile')
        self.assertIn('profile=c5ebb49031424f68885b919fcf590cc9', self.status()); self.assertEqual(self.app()['name'], 'Example synth')
        # map in the table == build_map
        import cv_playback_map as pm
        raw = open(self.table, 'rb').read(); off = len(raw) - 32768
        self.assertEqual(list(struct.unpack('<16384H', raw[off:])), pm.build_map(json.load(open(os.path.join(self.pr, 'c5ebb49031424f68885b919fcf590cc9.json')))))
        open(self.tile, 'w').write('seq=2 active=1\n'); time.sleep(.3)          # app open (e.g. tuner): stays ON
        self.assertEqual(self.app().get('state'), 'enabled'); self.assertIn('enabled=1', self.status())
        cal = os.path.join(self.d, 'calibrating'); open(cal, 'w').write(str(os.getpid()) + '\n')
        self.wait(lambda: self.app().get('state') == 'calibrating' and 'enabled=0' in self.status(), 'measuring -> bypass')
        os.unlink(cal)
        self.wait(lambda: self.app().get('state') == 'enabled' and 'enabled=1' in self.status(), 'measurement done -> re-enabled')
        open(cal, 'w').write('999999\n')                                       # stale marker from a dead process
        time.sleep(.3); self.assertEqual(self.app().get('state'), 'enabled'); os.unlink(cal)
        self.setting(True, '6102082a6947417b92ddc175d6ff4d82')
        self.wait(lambda: 'profile=6102082a' in self.status() and 'enabled=1' in self.status(), 'switch profile')
        self.setting(False, '6102082a6947417b92ddc175d6ff4d82')
        self.wait(lambda: self.app().get('state') == 'bypassed' and 'enabled=0' in self.status(), 'bypass')
    def test_deleted_profile_fails_open(self):
        self.setting(True); self.wait(lambda: 'enabled=1' in self.status(), 'enabled')
        os.unlink(os.path.join(self.pr, 'c5ebb49031424f68885b919fcf590cc9.json'))
        self.wait(lambda: self.app().get('state') == 'error' and 'enabled=0' in self.status(), 'deleted -> error + disabled')
        self.assertIn('no longer exists', self.app()['error'])
    def test_corrupt_profile_never_enables(self):
        p = os.path.join(self.pr, 'c5ebb49031424f68885b919fcf590cc9.json'); d = json.load(open(p)); d['model']['codes_per_semitone'] = 200; json.dump(d, open(p, 'w'))
        self.setting(True)
        self.wait(lambda: self.app().get('state') == 'error', 'invalid profile -> error')
        self.assertIn('enabled=0', self.status()); self.assertIn('valid=0', self.status())
if __name__ == '__main__': unittest.main(verbosity=1)
