"""Always-available tuner for the CV Calibration app (hardware mode).

Reads MPC's own input through the audio tap ring (audio_control capture -> pitch_native), on a background thread.
It arms the ring only if nobody else has (a running calibration reference already arms it) and disarms on stop only
what it armed itself, so it never disturbs a measurement in progress."""
import math, subprocess, threading, time
from pathlib import Path

SIGNAL_RMS = .003        # below this: "No signal"
MIN_CONFIDENCE = .85

def note_of(hz):
    """(midi, cents, name) for the nearest equal-tempered note (A4 = 440 Hz)."""
    exact = 69 + 12 * math.log2(hz / 440.0); n = round(exact)
    name = ('C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B')[n % 12] + str(n // 12 - 1)
    return n, (exact - n) * 100, name

class Tuner:
    def __init__(self, session_dir, channel=0, measure=None, ring_ctl=None, interval=.12, ring=None):
        d = Path(session_dir); self.d = d; self.ring = Path(ring) if ring else d / 'audio.ring'; self.channel = channel; self.interval = interval
        self._measure = measure; self._ring_ctl = ring_ctl
        self.lock = threading.Lock(); self.reading = None; self.error = ''; self.armed_by_me = False
        self._stop = threading.Event(); self._thread = None

    # -- ring + measurement (replaceable in tests) --
    def ring_ctl(self, cmd):
        if self._ring_ctl: return self._ring_ctl(cmd)
        r = subprocess.run([str(self.d / 'audio_control'), str(self.ring), cmd], capture_output=True, text=True, timeout=3)
        if r.returncode: raise RuntimeError(r.stderr.strip() or 'audio_control failed')
        return r.stdout
    def measure(self):
        if self._measure: return self._measure(self.channel)
        from real_audio import AudioInput
        return AudioInput(self.ring, self.d / 'audio_control', self.d / 'pitch_native', self.channel).measure(.15)

    def running(self): return self._thread is not None and self._thread.is_alive()
    def start(self):
        if self.running(): return
        self._stop.clear(); self.error = ''
        try:
            fields = dict(p.split('=', 1) for p in self.ring_ctl('status').split() if '=' in p)
            if fields.get('configured') != '1': raise RuntimeError('MPC audio input not available')
            if fields.get('enabled') == '0': self.ring_ctl('arm'); self.armed_by_me = True
        except Exception as e:
            self.error = 'Tuner unavailable: ' + str(e)[:80]; return
        self._thread = threading.Thread(target=self._run, daemon=True, name='cv-tuner'); self._thread.start()
    def stop(self):
        self._stop.set(); t = self._thread
        if t: t.join(timeout=2)
        self._thread = None
        if self.armed_by_me:
            try: self.ring_ctl('disarm')
            except Exception: pass
            self.armed_by_me = False
        with self.lock: self.reading = None
    def set_channel(self, ch):
        self.channel = ch
        with self.lock: self.reading = None

    def _run(self):
        time.sleep(.2)   # let the ring fill after arming
        while not self._stop.is_set():
            try:
                r = self.measure(); hz = r.get('hz'); rms = float(r.get('rms') or 0); conf = float(r.get('confidence') or 0)
                if rms < SIGNAL_RMS: val = dict(state='silent', rms=rms)
                elif not hz or conf < MIN_CONFIDENCE: val = dict(state='unclear', rms=rms)
                else:
                    n, cents, name = note_of(float(hz)); val = dict(state='pitch', hz=float(hz), midi=n, cents=cents, name=name, rms=rms, confidence=conf)
                val['t'] = time.monotonic()
                with self.lock: self.reading = val; self.error = ''
            except Exception as e:
                with self.lock: self.error = 'Measurement failed: ' + str(e)[:70]
            self._stop.wait(self.interval)
    def snapshot(self):
        with self.lock: return (dict(self.reading) if self.reading else None), self.error
