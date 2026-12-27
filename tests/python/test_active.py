"""The active list (one profile and one switch per CV output), its correction table, and the app's screens for it."""
import glob, json, os, shutil, struct, subprocess, tempfile, unittest
from pathlib import Path
import cv_active, cv_playback_map as pm
REPO = Path(__file__).resolve().parents[2]
CTL = Path(os.environ.get('CV_CORRECT_CTL2') or REPO / 'build/host/cv_correct_ctl2')
CONF = Path(os.environ.get('CV_OUTPUTS_CONF') or REPO / 'tile/outputs.conf')
A, B = 'c5ebb49031424f68885b919fcf590cc9', '6102082a6947417b92ddc175d6ff4d82'

@unittest.skipUnless(CTL.exists(), 'needs build/host/cv_correct_ctl2 (run tools/build.sh host)')
class Active(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.t)
        self.data = self.t / 'data'; self.pr = self.data / 'profiles'; self.pr.mkdir(parents=True)
        for f in glob.glob(str(REPO / 'tests/fixtures/*.json')): shutil.copy(f, self.pr)
        self.table = self.t / 'table2'; self.outputs = cv_active.read_outputs(CONF)
    def status(self, n=1):
        out = subprocess.run([str(CTL), str(self.table), 'status'], capture_output=True, text=True, check=True).stdout
        return next(l for l in out.splitlines() if l.lower().replace(' ', '').startswith((f'cv{n}', f'output={n}', f'out{n}')))
    def apply(self, rows, loaded=None): return dict((n, (s, d)) for n, s, d in cv_active.apply(self.table, CTL, self.outputs, rows, self.data, loaded))
    def rows(self, pid='', on=False):
        r = cv_active._blank(self.outputs); r[0].update(profile_id=pid, enabled=on); return r

    def test_on_off_and_switching_profile(self):
        self.assertEqual(self.apply(self.rows())['CV 1'][0], 'off'); self.assertIn('enabled=0', self.status())
        self.assertEqual(self.apply(self.rows(A, True))['CV 1'][0], 'on'); s = self.status()
        self.assertIn('enabled=1', s); self.assertIn(A, s)
        codes = struct.pack('<16384H', *pm.build_map(json.loads((self.pr / (A + '.json')).read_text())))
        self.assertIn(codes, self.table.read_bytes(), 'the table holds exactly the profile\'s map')
        self.apply(self.rows(B, True)); self.assertIn(B, self.status())
        self.apply(self.rows(B, False)); self.assertIn('enabled=0', self.status())
    def test_only_confirmed_outputs(self):
        st = self.apply(self.rows(A, True)); self.assertEqual([n for n, (s, _) in st.items() if s != 'unsupported'], ['CV 1'])
    def test_deleted_or_damaged_profile_switches_off(self):
        self.apply(self.rows(A, True)); (self.pr / (A + '.json')).unlink()
        self.assertEqual(self.apply(self.rows(A, True))['CV 1'][0], 'error'); self.assertIn('enabled=0', self.status())
        p = self.pr / (B + '.json'); d = json.loads(p.read_text()); d['model']['codes_per_semitone'] = 200; p.write_text(json.dumps(d))
        self.assertEqual(self.apply(self.rows(B, True))['CV 1'][0], 'error'); self.assertIn('enabled=0', self.status())
    def test_saved_list_and_old_setting(self):
        (self.data / 'playback.json').write_text(json.dumps({'enabled': True, 'profile_id': A}))   # from v0.1.0
        self.assertEqual(cv_active.load_active(self.outputs, self.data)[0], {'output': 'CV 1', 'profile_id': A, 'enabled': True})
        cv_active.save_active(self.rows(B), self.data); self.assertEqual(cv_active.load_active(self.outputs, self.data)[0]['profile_id'], B)
        (self.data / 'active.json').write_text('{broken'); self.assertFalse(cv_active.load_active(self.outputs, self.data)[0]['enabled'])

    def app(self):
        from native_app import NativeApp
        from real_profiles import RealStore
        os.environ['MPC_CV_PROFILE_ROOT'] = str(self.pr); a = NativeApp(self.t / 'sim'); self.addCleanup(a.shutdown); a.exit_enabled = True
        a.enable_outputs(CONF, self.table, CTL, self.data); a.enable_hardware_option(lambda c: None, RealStore(self.pr)); return a
    def test_app_enable_and_bypass_on_profiles(self):
        a = self.app(); a.page = 'profiles'; a.controller.load(A); a.render()
        a.dispatch('enable'); a.render(); self.assertEqual(a.error, ''); self.assertIn('enabled=1', self.status())
        self.assertTrue(json.loads((self.data / 'active.json').read_text())['outputs'][0]['enabled'], 'kept for the next start')
        a.dispatch('bypass'); a.render(); self.assertIn('enabled=0', self.status()); self.assertEqual(a.out_rows[0]['profile_id'], A)
    def test_app_start_with_a_profile_in_use(self):
        cv_active.save_active(self.rows(A, True), self.data)   # as after a power-on: nothing selected in this session yet
        a = self.app(); a.view = 'profiles'; a.render(); self.assertIn('bypass', a.regions()); self.assertNotIn('enable', a.regions())
        a.dispatch('bypass'); a.render(); self.assertIn('enabled=0', self.status()); self.assertIn('enable', a.regions(), 'can be switched on again')
        a.dispatch('enable'); a.render(); self.assertEqual(a.error, ''); self.assertIn('enabled=1', self.status()); self.assertIn(A, self.status())
        (self.pr / (A + '.json')).unlink(); a.invalidate(); a.render(); self.assertNotIn('enable', a.regions())
    def test_app_outputs_page(self):
        a = self.app(); a.view = 'outputs'; a.render(); self.assertNotIn('out_toggle:0', a.regions())   # no profile yet: no switch
        a.dispatch('out_profile:0'); a.render(); self.assertIn('out_toggle:0', a.regions()); self.assertIn('enabled=0', self.status())
        a.dispatch('out_toggle:0'); a.render(); self.assertIn('enabled=1', self.status()); self.assertNotIn('out_toggle:2', a.regions())

if __name__ == '__main__': unittest.main()
