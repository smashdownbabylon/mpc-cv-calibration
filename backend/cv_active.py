"""Active correction list (takeover tile): which profile corrects which CV output, each switchable on its own.

Files (on the MPC's data partition, survive reboots and firmware updates):
  <data>/active.json   {"schema": 1, "outputs": [{"output": "CV 1", "profile_id": "<32 hex>|", "enabled": bool}, ...]}
  <data>/profiles/<id>.json   saved calibration profiles (real_profiles.validate)
  <data>/playback.json  legacy single-profile setting; converted to a CV 1 row once if active.json is missing
outputs.conf (shipped with the tile): one line per output, "CV1 0xbf 0 1" (status, MSB CC, LSB CC) or "CV2 ?" when the
output's message format is not confirmed yet. Unconfirmed outputs are listed but cannot be switched on.

apply() builds each row's map (cv_playback_map) and loads it into the shared table with cv_correct_ctl2. Fail-open:
a row that cannot be applied is left off and reported; the others still apply.
CLI:  cv_active.py apply TABLE CTL OUTPUTS_CONF     (prints one status line per output)"""
import json, os, subprocess, sys, tempfile
from pathlib import Path

DATA = Path(os.environ.get('MPC_CV_DATA', '/data/cv-calibration'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import cv_playback_map as pm

class ActiveError(ValueError): pass

def read_outputs(path):
    """[(name 'CV 1', (status, msb, lsb) or None)] in file order."""
    out = []
    for line in Path(path).read_text().splitlines():
        parts = line.split('#', 1)[0].split()
        if not parts: continue
        name = parts[0]
        if not (name.startswith('CV') and name[2:].isdigit() and 1 <= int(name[2:]) <= 8): raise ActiveError('bad output ' + name)
        fmt = None
        if parts[1:] != ['?']:
            if len(parts) != 4: raise ActiveError('bad format for ' + name)
            s, m, l = (int(x, 0) for x in parts[1:])
            if not (0x80 <= s <= 0xff and 0 <= m <= 127 and 0 <= l <= 127 and m != l): raise ActiveError('bad format for ' + name)
            fmt = (s, m, l)
        out.append(('CV ' + name[2:], fmt))
    return out

def _blank(outputs): return [{'output': n, 'profile_id': '', 'enabled': False} for n, _ in outputs]

def load_active(outputs, data=None):
    data = Path(data or DATA); rows = _blank(outputs); byname = {r['output']: r for r in rows}
    try: saved = json.loads((data / 'active.json').read_text())
    except FileNotFoundError:
        saved = None
        try:   # one-time conversion of the old single-profile setting
            old = json.loads((data / 'playback.json').read_text())
            if old.get('profile_id'): saved = {'schema': 1, 'outputs': [{'output': 'CV 1', 'profile_id': old['profile_id'], 'enabled': bool(old.get('enabled'))}]}
        except (OSError, ValueError, AttributeError): pass
    except (OSError, ValueError): saved = None
    if isinstance(saved, dict) and saved.get('schema') == 1 and isinstance(saved.get('outputs'), list):
        for r in saved['outputs']:
            if isinstance(r, dict) and r.get('output') in byname:
                pid = str(r.get('profile_id') or '')
                byname[r['output']].update(profile_id=pid if len(pid) == 32 else '', enabled=bool(r.get('enabled')) and len(pid) == 32)
    return rows

def save_active(rows, data=None):
    data = Path(data or DATA); data.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(data), prefix='.active.')
    with os.fdopen(fd, 'w') as f:
        json.dump({'schema': 1, 'outputs': rows}, f, indent=2); f.write('\n'); f.flush(); os.fsync(f.fileno())
    os.chmod(tmp, 0o600); os.replace(tmp, data / 'active.json')

def _ctl(ctl, table, *args):
    return subprocess.run([str(ctl), str(table), *map(str, args)], capture_output=True, text=True, timeout=10)

def apply(table, ctl, outputs, rows, data=None, loaded=None):
    """Make the table match rows. `loaded` (dict output -> (profile_id, mtime)) skips rebuilding unchanged maps.
    Returns [(output, state, detail)], state in on|off|error|unsupported."""
    from real_profiles import validate
    data = Path(data or DATA); loaded = {} if loaded is None else loaded; status = []
    if not Path(table).exists():
        r = _ctl(ctl, table, 'create')
        if r.returncode: raise ActiveError('table create failed: ' + r.stderr.strip())
    fmts = dict(outputs)
    for i, row in enumerate(rows, start=1):
        name = row['output']; fmt = fmts.get(name); pid = row['profile_id']
        if fmt is None:
            status.append((name, 'unsupported', 'message format not confirmed yet')); continue
        if loaded.get(name + '#fmt') != fmt:   # (re)configuring switches the output off; enable below restores it
            r = _ctl(ctl, table, 'configure', i, *fmt)
            if r.returncode: status.append((name, 'error', 'configure failed')); continue
            loaded[name + '#fmt'] = fmt; loaded.pop(name, None)
        if not pid:
            _ctl(ctl, table, 'enable', i, 0); loaded.pop(name, None); status.append((name, 'off', 'no profile')); continue
        try:
            path = data / 'profiles' / (pid + '.json'); mtime = path.stat().st_mtime
            if loaded.get(name) != (pid, mtime):
                prof = validate(json.loads(path.read_text()))
                if prof.get('id') != pid: raise ActiveError('profile id mismatch')
                m = pm.build_map(prof)
                with tempfile.NamedTemporaryFile(dir=str(Path(table).parent), delete=False) as f: f.write(pm.pack(m)); tmp = f.name
                try: r = _ctl(ctl, table, 'load', i, tmp, pid)
                finally: os.unlink(tmp)
                if r.returncode: raise ActiveError('table load failed: ' + r.stderr.strip())
                loaded[name] = (pid, mtime)
            r = _ctl(ctl, table, 'enable', i, 1 if row['enabled'] else 0)
            if r.returncode: raise ActiveError('enable failed: ' + r.stderr.strip())
            status.append((name, 'on' if row['enabled'] else 'off', pid))
        except FileNotFoundError:
            _ctl(ctl, table, 'enable', i, 0); loaded.pop(name, None); status.append((name, 'error', 'profile no longer exists'))
        except Exception as e:
            _ctl(ctl, table, 'enable', i, 0); loaded.pop(name, None); status.append((name, 'error', str(e)[:120]))
    return status

def main(argv):
    if len(argv) != 5 or argv[1] != 'apply': print(__doc__.split('CLI:')[1].strip(), file=sys.stderr); return 2
    table, ctl, conf = argv[2:]
    outputs = read_outputs(conf); rows = load_active(outputs)
    for name, state, detail in apply(table, ctl, outputs, rows): print(f'{name.replace(" ", "")} {state} {detail}')
    return 0

if __name__ == '__main__': sys.exit(main(sys.argv))
