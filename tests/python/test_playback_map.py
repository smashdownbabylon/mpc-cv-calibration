import json, glob, math, os, sys, unittest
import cv_playback_map as pm
HERE = os.path.dirname(os.path.abspath(__file__))
PROFILES = sorted(glob.glob(os.path.join(HERE, '..', 'fixtures', '*.json')))
def load(p): return json.load(open(p))
def native_code(note): return round(6553 + (note - 60) * 273)
class Map(unittest.TestCase):
    def test_profiles_present(self): self.assertGreaterEqual(len(PROFILES), 2)
    def test_reference_note_lands_on_reference_code(self):
        for p in PROFILES:
            prof = load(p); m = pm.build_map(prof); mo = prof['model']
            self.assertLessEqual(abs(m[native_code(mo['reference_note'])] - mo['reference_code']), 1, p)
    def test_anchors_reproduced(self):
        # MPC note == an anchor's measured note -> the command the calibrator used for it
        for p in PROFILES:
            prof = load(p); m = pm.build_map(prof); mo = prof['model']
            for a in mo['anchors']:
                want = mo['reference_code'] + (a['command'] - mo['reference_note']) * 273
                c = 6553 + (a['measured_note'] - 60) * 273
                if 0 <= c <= 16383:
                    self.assertLessEqual(abs(m[round(c)] - want), 2, (p, a))
    def test_matches_app_model_correction_in_range(self):
        from model import correction
        for p in PROFILES:
            prof = load(p); mo = prof['model']; m = pm.build_map(prof)
            lo = min(a['measured_note'] for a in mo['anchors']); hi = max(a['measured_note'] for a in mo['anchors'])
            for n in [x / 4 for x in range(int(lo * 4) + 1, int(hi * 4))]:
                c = native_code(n)
                if not 0 <= c <= 16383: continue
                x = correction(mo, pm.native_note(c))
                self.assertLessEqual(abs(m[c] - (mo['reference_code'] + (x - mo['reference_note']) * 273)), 1.01, (p, n))
    def test_monotone_and_bounded(self):
        for p in PROFILES:
            m = pm.build_map(load(p)); self.assertEqual(len(m), 16384)
            self.assertTrue(all(0 <= v <= 16383 for v in m)); self.assertTrue(all(b >= a for a, b in zip(m, m[1:])))
    def test_flat_tracking_correction_direction(self):
        # the fixture synth tracks flat (sent 60 -> plays 58.68): MPC note 60 must be sent ~61.5 semitones above ref 48.
        prof = load([p for p in PROFILES if 'c5ebb490' in p][0]); m = pm.build_map(prof); mo = prof['model']
        sent = mo['reference_note'] + (m[native_code(60)] - mo['reference_code']) / 273
        self.assertAlmostEqual(sent, 61.49, delta=0.05)
    def test_pack_roundtrip(self):
        import struct
        m = pm.build_map(load(PROFILES[0])); b = pm.pack(m); self.assertEqual(len(b), 32768)
        self.assertEqual(list(struct.unpack('<16384H', b)), m)
    def test_rejects_bad_profile(self):
        prof = load(PROFILES[0]); prof['model']['anchors'][2]['command'] = prof['model']['anchors'][1]['command']
        with self.assertRaises(pm.MapError): pm.build_map(prof)
if __name__ == '__main__': unittest.main(verbosity=1)
