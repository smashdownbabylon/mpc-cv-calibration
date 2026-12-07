"""CV1 playback-correction service (absolute mode).

Inputs : /data/cv-calibration/playback.json  {"enabled": bool, "profile_id": "<32 hex>"}  (written by the app)
         /data/cv-calibration/profiles/<id>.json, validated with real_profiles.validate
         <session>/calibrating  (pid of a running calibration measurement -> bypass while it lives)
Output : the shared table via cv_correct_ctl (load map, enable 0/1) and <session>/playback.status (JSON for the app).
Fail-open: any error leaves correction disabled (MPC's own CV passes through unchanged)."""
import json, os, subprocess, sys, tempfile, time
from pathlib import Path

DIR = Path(os.environ.get('CVCAL_DIR', '/run/cv-shadow-c2.boot'))
TABLE = DIR / 'cv_correct.table'; CTL = DIR / 'cv_correct_ctl'
SETTINGS = Path(os.environ.get('MPC_CV_PLAYBACK', '/data/cv-calibration/playback.json'))
PROFILES = Path(os.environ.get('MPC_CV_PROFILE_ROOT', '/data/cv-calibration/profiles'))
TILE = Path(os.environ.get('MPC_CV_STATE', '/tmp/cvmenu-tile/state'))
STATUS = DIR / 'playback.status'; LOG = DIR / 'playback.log'
POLL = float(os.environ.get('MPC_CV_POLL', '0.25'))
sys.path.insert(0, str(Path(__file__).resolve().parent)); sys.path.insert(1, str(DIR))
import cv_playback_map as pm

def log(msg):
    try:
        with open(LOG, 'a') as f: f.write(time.strftime('%H:%M:%S ') + msg + '\n')
    except OSError: pass

def ctl(*args):
    return subprocess.run([str(CTL), str(TABLE), *args], capture_output=True, text=True, timeout=5)

def read_settings():
    try:
        s = json.loads(SETTINGS.read_text())
        return bool(s.get('enabled')), str(s.get('profile_id') or '')
    except (OSError, ValueError, AttributeError): return False, ''

def measuring():
    """True while a calibration measurement holds <session>/calibrating with a live pid. Correction is NOT paused
    merely because the app is open (its tuner must hear corrected playback)."""
    try: pid = int((DIR / 'calibrating').read_text().split()[0])
    except (OSError, ValueError, IndexError): return False
    return pid > 1 and os.path.exists(f'/proc/{pid}') if os.path.isdir('/proc') else _alive(pid)

def _alive(pid):
    try: os.kill(pid, 0); return True
    except ProcessLookupError: return False
    except PermissionError: return True

def write_status(**kw):
    kw['time'] = time.time()
    fd, tmp = tempfile.mkstemp(dir=str(DIR), prefix='.playback.')
    with os.fdopen(fd, 'w') as f: json.dump(kw, f)
    os.replace(tmp, STATUS)

def load_profile(pid):
    from real_profiles import validate
    p = PROFILES / (pid + '.json')
    prof = validate(json.loads(p.read_text()))
    if prof.get('id') != pid: raise ValueError('profile id mismatch')
    return prof, p.stat().st_mtime

def main():
    while not (TABLE.is_file() and CTL.is_file()):
        log('waiting for correction table'); time.sleep(2)
    log('service start (absolute mode)')
    ctl('enable', '0')
    loaded = None; loaded_mtime = None; name = ''; error = ''; last = None; hw = None
    while True:
        want, pid = read_settings(); calibrating = measuring()
        if want and pid:
            try:
                mtime = (PROFILES / (pid + '.json')).stat().st_mtime
                if (pid, mtime) != (loaded, loaded_mtime):
                    ctl('enable', '0'); prof, mtime = load_profile(pid)
                    m = pm.build_map(prof)
                    with tempfile.NamedTemporaryFile(dir=str(DIR), delete=False) as f: f.write(pm.pack(m)); tmp = f.name
                    r = ctl('load', tmp, pid); os.unlink(tmp)
                    if r.returncode: raise RuntimeError('table load failed: ' + r.stderr.strip())
                    loaded, loaded_mtime, name, error = pid, mtime, prof.get('name', ''), ''
                    (lo, hi), (plo, phi) = pm.coverage(prof)
                    log(f'loaded {pid} "{name}" measured {lo:.2f}-{hi:.2f} playable MIDI {plo}-{phi}')
            except FileNotFoundError:
                loaded = None; error = 'Selected profile no longer exists'
            except Exception as e:
                loaded = None; error = 'Profile could not be applied: ' + str(e)[:120]
        active = bool(want and pid and loaded == pid and not error and not calibrating)
        state = ('error' if want and error else 'calibrating' if want and calibrating and loaded == pid else
                 'enabled' if active else 'bypassed')
        key = (active, state, loaded, error)
        if key != last:
            r = ctl('enable', '1' if active else '0')
            if active and r.returncode: active = False; state = 'error'; error = 'Correction could not be enabled'
            log(f'state={state} profile={loaded or "-"}' + (f' error={error}' if error else ''))
            last = key
        write_status(state=state, profile_id=loaded or pid or None, name=name if loaded else '', error=error)
        time.sleep(POLL)

if __name__ == '__main__':
    try: main()
    except KeyboardInterrupt: pass
