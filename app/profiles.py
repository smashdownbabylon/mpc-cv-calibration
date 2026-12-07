"""Validated, versioned local profiles; writes are atomic within the profile directory."""
import json, math, os, tempfile, uuid
from pathlib import Path
from model import correction, CalibrationError

class ProfileError(ValueError): pass

def validate(p):
    if not isinstance(p,dict) or p.get('schema')!=1 or p.get('backend')!='SIMULATION': raise ProfileError('unsupported or non-simulated profile')
    if not isinstance(p.get('id'),str) or len(p['id'])!=32 or any(c not in '0123456789abcdef' for c in p['id']): raise ProfileError('invalid profile id')
    for key in ('name','instrument','cv_output','gate','audio_input','created'):
        if not isinstance(p.get(key),str) or not 0<len(p[key])<=120: raise ProfileError('invalid '+key)
    try:
        m=p['model']; a=m['anchors']; lo=float(m['command_min']);hi=float(m['command_max']);q=float(m['quantum'])
        ref_note=float(m['reference_note']);ref_hz=float(m['reference_hz'])
        if not 3<=len(a)<=128 or not all(math.isfinite(x) for x in (lo,hi,q,ref_note,ref_hz)) or ref_hz<=0 or not 0<q<=1 or lo>=hi: raise ValueError()
        settings=p['settings'];tol=float(settings['tolerance']);stable=float(settings['stability']);quality=float(settings['confidence'])
        if not all(math.isfinite(x) for x in (tol,stable,quality)) or not 1<=tol<=20 or not .5<=stable<=20 or not .8<=quality<=.999: raise ValueError()
        reference=p['reference']; ref_error=float(reference['error_cents']);spread=float(reference['spread_cents']);confidence=float(reference['confidence'])
        if not all(math.isfinite(x) for x in (ref_error,spread,confidence)) or abs(ref_error)>tol or not 0<=spread<=stable or not quality<=confidence<=1: raise ValueError()
        prev_y=prev_x=-math.inf
        for row in a:
            y,x=float(row['measured_note']),float(row['command'])
            if not all(math.isfinite(z) for z in (x,y)) or not lo<=x<=hi or y<=prev_y or x<=prev_x: raise ValueError()
            prev_y,prev_x=y,x
        correction(m,(float(a[0]['measured_note'])+float(a[-1]['measured_note']))/2)
        v=p['verification']; errors=[float(x['error_cents']) for x in v]
        if len(errors)<3 or len(errors)>128 or not all(math.isfinite(x) and abs(x)<=8 for x in errors): raise ValueError()
    except (KeyError,TypeError,ValueError,OverflowError,CalibrationError) as e: raise ProfileError('invalid calibration data') from e
    return p

class Store:
    def __init__(self,root): self.root=Path(root); self.root.mkdir(mode=0o700,parents=True,exist_ok=True)
    def save(self,p):
        validate(p); dest=self.root/(p['id']+'.json')
        raw=json.dumps(p,indent=2,allow_nan=False)+'\n'
        fd,tmp=tempfile.mkstemp(prefix='.profile-',dir=self.root)
        try:
            os.fchmod(fd,0o600)
            with os.fdopen(fd,'w') as f: f.write(raw);f.flush();os.fsync(f.fileno())
            os.replace(tmp,dest)
        finally:
            if os.path.exists(tmp): os.unlink(tmp)
        return p['id']
    def load(self,ident):
        if not isinstance(ident,str) or len(ident)!=32 or any(c not in '0123456789abcdef' for c in ident): raise ProfileError('invalid profile id')
        try:
            with (self.root/(ident+'.json')).open() as f: p=json.load(f,parse_constant=lambda _: (_ for _ in ()).throw(ProfileError('non-finite value')))
            if p.get('id')!=ident: raise ProfileError('profile identity mismatch')
            return validate(p)
        except (OSError,json.JSONDecodeError,AttributeError) as e: raise ProfileError('profile unreadable or corrupt') from e
    def list(self):
        out=[]
        for path in sorted(self.root.glob('*.json')):
            try: out.append(self.load(path.stem))
            except ProfileError: pass
        return out
    def delete(self,ident):
        self.load(ident);(self.root/(ident+'.json')).unlink()

def new_id(): return uuid.uuid4().hex
