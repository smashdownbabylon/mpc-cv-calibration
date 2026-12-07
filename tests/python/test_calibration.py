import copy, json, math, random, tempfile, time, unittest
from backend import SimulatedBackend
from controller import Controller, StateError
from model import fit, correction, CalibrationError
from pitch import estimate, note_hz, cents
from profiles import Store, ProfileError

CONFIG={'name':'Studio','instrument':'Sim oscillator','cv_output':'Sim CV 1','audio_input':'Sim input 1','gate':'Sim Gate 1','low':48,'high':72,'reference':48,'target_hz':note_hz(48),'step':4,'settle':0,'duration':.22}
class MeasurementTests(unittest.TestCase):
    def test_waveforms_and_sample_rates(self):
        for rate in (12000,16000):
            for wave in ('sine','triangle','saw','pulse'):
                for note in (48,60,72):
                    b=SimulatedBackend(waveform=wave,scale=0,curve=0);b.sample_rate=rate;b.offset_cents=0;b.send_pitch(note)
                    m=estimate(b.read_audio(.25),rate)
                    self.assertIsNotNone(m.hz,(rate,wave,note,m.reason));self.assertLess(abs(cents(m.hz,note_hz(note))),4,(rate,wave,note,m.hz));self.assertGreater(m.confidence,.9)
    def test_strong_harmonics(self):
        sr=12000;f=146.83
        x=[.15*math.sin(2*math.pi*f*i/sr)+.55*math.sin(4*math.pi*f*i/sr) for i in range(3000)]
        m=estimate(x,sr);self.assertIsNotNone(m.hz);self.assertLess(abs(cents(m.hz,f)),4)
    def test_missing_noise_clipping(self):
        self.assertIsNone(estimate([0.0]*2400,12000).hz)
        r=random.Random(12); self.assertIsNone(estimate([r.uniform(-.2,.2) for _ in range(2400)],12000).hz)
        self.assertIn('clipping',estimate([1.0 if i%4<2 else -1.0 for i in range(2400)],12000).reason)
    def test_band_edges(self):
        for f in (60.,550.):
            sr=12000;x=[.25*sum(math.sin(2*math.pi*f*k*i/sr)/k for k in range(1,5)) for i in range(int(.22*sr))]
            m=estimate(x,sr);self.assertIsNotNone(m.hz);self.assertLess(abs(cents(m.hz,f)),4)
    def test_invalid_input(self):
        self.assertIsNone(estimate([float('nan')]*400,12000).hz)
        with self.assertRaises(ValueError): estimate([0.]*100,0)
        with self.assertRaises(ValueError): cents(0,440)

class ModelTests(unittest.TestCase):
    def test_inverse_and_range(self):
        p=[{'command':x,'hz':note_hz(60+(x-60)*1.05)} for x in (48,54,60,66,72)]
        m=fit(p,36,84);self.assertAlmostEqual(correction(m,63),60+3/1.05,delta=.01)
        with self.assertRaises(CalibrationError): correction(m,30)
        with self.assertRaises(CalibrationError): correction(m,100)
    def test_non_monotonic_and_duplicate(self):
        p=[{'command':x,'hz':note_hz(y)} for x,y in [(48,48),(54,55),(60,53)]]
        with self.assertRaises(CalibrationError):fit(p,36,84)
        with self.assertRaises(CalibrationError):fit(p[:2],36,84)
    def test_reference_frequency_anchor(self):
        p=[{'command':n,'hz':432*2**((n-69)/12)} for n in (48,60,72)]
        m=fit(p,36,84,reference_note=69,reference_hz=432)
        self.assertAlmostEqual(correction(m,63),63,delta=.01)

class WorkflowTests(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.store=Store(self.tmp.name);self.c=Controller(self.store)
    def tearDown(self):self.c.cancel();self.tmp.cleanup()
    def setup_ref(self):
        self.c.setup(CONFIG);initial=self.c.reference_measure();self.assertEqual(initial['state'],'MANUAL_TUNING')
        with self.assertRaises(StateError):self.c.confirm()
        self.c.tune_simulation(0);self.assertEqual(self.c.reference_measure()['state'],'REFERENCE_STABLE');self.c.confirm()
    def test_end_to_end_and_independent_verification(self):
        self.setup_ref();self.c.run();self.c.worker.join(30);s=self.c.snapshot();self.assertEqual(s['state'],'RESULTS_REVIEW',s['error']);self.assertFalse(s['gate'])
        raw=sum(abs(x['before_error_cents']) for x in s['verification'])/len(s['verification']);post=sum(abs(x['error_cents']) for x in s['verification'])/len(s['verification'])
        self.assertLess(post,3);self.assertLess(post,raw/5)
        for v in s['verification']:self.assertFalse(any(abs(v['requested_note']-p['command'])<.01 for p in s['points']))
        profile=self.c.save();self.assertEqual(len(self.store.list()),1);self.c.toggle(True);self.assertNotEqual(self.c.apply_simulated(60),60);self.c.toggle(False);self.assertEqual(self.c.apply_simulated(60),60)
        self.c.load(profile['id']);self.assertEqual(self.c.profile['name'],'Studio');self.assertFalse(self.c.enabled)
    def test_missing_and_unstable(self):
        self.c.setup(CONFIG);self.c.backend.missing=True;s=self.c.reference_measure();self.assertEqual(s['state'],'MANUAL_TUNING');self.assertIn('signal',s['error']);self.assertIsNone(s['reference'])
        self.c.backend.missing=False;self.c.backend.unstable=True;s=self.c.reference_measure();self.assertIn('unstable',s['error']);self.assertNotEqual(s['state'],'REFERENCE_STABLE')
    def test_verification_rejects_new_drift(self):
        self.setup_ref();original=self.c.backend.read_audio
        def drift(duration):
            if self.c.state=='VERIFICATION': self.c.backend.offset_cents=25
            return original(duration)
        self.c.backend.read_audio=drift;self.c.run();self.c.worker.join(30);s=self.c.snapshot()
        self.assertEqual(s['state'],'VERIFICATION_FAILURE',s['error']);self.assertFalse(s['gate'])
        with self.assertRaises(StateError):self.c.save()
        with self.assertRaises(StateError):self.c.run()
        self.c.retune();self.assertEqual(self.c.state,'MANUAL_TUNING')
    def test_configurable_quality_thresholds(self):
        with self.assertRaises(StateError):self.c.setup({**CONFIG,'confidence':1.5})
        self.c.setup({**CONFIG,'tolerance':20,'stability':4,'confidence':.85})
        s=self.c.reference_measure();self.assertEqual(s['state'],'REFERENCE_STABLE');self.c.confirm();self.assertEqual(self.c.state,'REFERENCE_CONFIRMED')
    def test_stale_reference_cannot_confirm(self):
        self.c.setup(CONFIG);self.c.tune_simulation(0);self.c.reference_measure();self.c.reference_time-=10
        with self.assertRaises(StateError):self.c.confirm()
    def test_cancel_stops_gate_and_prevents_late_commands(self):
        self.setup_ref();self.c.run();self.c.cancel();self.c.worker.join(30);s=self.c.snapshot();self.assertEqual(s['state'],'CANCELED');self.assertFalse(s['gate']);self.assertIsNone(self.c.backend.note)
    def test_reject_invalid_settings(self):
        with self.assertRaises(StateError):self.c.setup({**CONFIG,'low':72,'high':48})
        with self.assertRaises(StateError):self.c.setup({**CONFIG,'target_hz':float('nan')})
        with self.assertRaises(StateError):self.c.setup({**CONFIG,'high':84})
    def test_corrupt_profile(self):
        self.setup_ref();self.c.run();self.c.worker.join(30);p=self.c.save();path=self.store.root/(p['id']+'.json');path.write_text('{broken')
        with self.assertRaises(ProfileError):self.store.load(p['id'])
        path.write_text(json.dumps({**p,'model':{**p['model'],'quantum':float('nan')}}))
        with self.assertRaises(ProfileError):self.store.load(p['id'])
        with self.assertRaises(ProfileError):self.store.load('../escape')
if __name__=='__main__':unittest.main(verbosity=2)
