import math, time, unittest
import cv_tuner as ct
class FakeRing:
    def __init__(self, enabled='0', configured='1'): self.enabled = enabled; self.configured = configured; self.log = []
    def __call__(self, cmd):
        self.log.append(cmd)
        if cmd == 'status': return f'enabled={self.enabled} configured={self.configured} head=0'
        if cmd == 'arm': self.enabled = '1'
        if cmd == 'disarm': self.enabled = '0'
        return ''
def hz_of(midi, cents=0): return 440 * 2 ** ((midi + cents / 100 - 69) / 12)
class Tuner(unittest.TestCase):
    def wait(self, t, cond):
        for _ in range(100):
            r, e = t.snapshot()
            if cond(r, e): return r, e
            time.sleep(.02)
        self.fail('timeout: %r' % (t.snapshot(),))
    def test_note_of(self):
        self.assertEqual(ct.note_of(261.6256)[2], 'C4'); self.assertEqual(ct.note_of(130.8128)[0], 48)
        n, c, name = ct.note_of(hz_of(60, -12)); self.assertEqual((n, name), (60, 'C4')); self.assertAlmostEqual(c, -12, places=6)
        self.assertEqual(ct.note_of(hz_of(57, 49))[2], 'A3'); self.assertEqual(ct.note_of(hz_of(57, 51))[2], 'A#3')
    def test_reads_pitch_and_arms_then_disarms(self):
        ring = FakeRing(); t = ct.Tuner('/x', measure=lambda ch: {'hz': hz_of(60, 3.5), 'confidence': .99, 'rms': .011}, ring_ctl=ring, interval=.01)
        t.start(); self.assertTrue(t.armed_by_me)
        r, e = self.wait(t, lambda r, e: r and r['state'] == 'pitch')
        self.assertEqual(r['name'], 'C4'); self.assertAlmostEqual(r['cents'], 3.5, places=3)
        t.stop(); self.assertEqual(ring.enabled, '0'); self.assertIn('disarm', ring.log); self.assertIsNone(t.snapshot()[0])
    def test_does_not_disarm_a_running_calibration(self):
        ring = FakeRing(enabled='1'); t = ct.Tuner('/x', measure=lambda ch: {'hz': 220, 'confidence': .99, 'rms': .02}, ring_ctl=ring, interval=.01)
        t.start(); self.assertFalse(t.armed_by_me); self.wait(t, lambda r, e: r is not None); t.stop()
        self.assertEqual(ring.enabled, '1'); self.assertNotIn('disarm', ring.log)
    def test_silence_and_unclear(self):
        ring = FakeRing(); t = ct.Tuner('/x', measure=lambda ch: {'hz': None, 'confidence': 0, 'rms': .000003}, ring_ctl=ring, interval=.01)
        t.start(); self.wait(t, lambda r, e: r and r['state'] == 'silent'); t.stop()
        t = ct.Tuner('/x', measure=lambda ch: {'hz': 200, 'confidence': .5, 'rms': .02}, ring_ctl=FakeRing(), interval=.01)
        t.start(); self.wait(t, lambda r, e: r and r['state'] == 'unclear'); t.stop()
    def test_unavailable_input(self):
        t = ct.Tuner('/x', measure=lambda ch: {}, ring_ctl=FakeRing(configured='0')); t.start()
        self.assertFalse(t.running()); self.assertIn('not available', t.snapshot()[1])
    def test_channel_passed(self):
        seen = []; t = ct.Tuner('/x', channel=1, measure=lambda ch: (seen.append(ch), {'hz': 220, 'confidence': .99, 'rms': .02})[1], ring_ctl=FakeRing(), interval=.01)
        t.start(); self.wait(t, lambda r, e: r is not None); t.stop(); self.assertEqual(set(seen), {1})
    def test_measure_error_reported_not_fatal(self):
        calls = []
        def m(ch):
            calls.append(1)
            if len(calls) < 3: raise RuntimeError('ring overwritten')
            return {'hz': 220, 'confidence': .99, 'rms': .02}
        t = ct.Tuner('/x', measure=m, ring_ctl=FakeRing(), interval=.01); t.start()
        self.wait(t, lambda r, e: r and r['state'] == 'pitch'); t.stop()
if __name__ == '__main__': unittest.main(verbosity=1)
