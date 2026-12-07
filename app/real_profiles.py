"""Separate, validated hardware calibration profiles; never writes projects."""
import json,math,os,tempfile
from pathlib import Path

class ProfileError(ValueError):pass
def validate(p):
 if not isinstance(p,dict) or p.get('schema')!=1 or p.get('backend')!='MPC_XL_CV1':raise ProfileError('Invalid hardware profile')
 ident=p.get('id','')
 if not isinstance(ident,str) or len(ident)!=32 or any(c not in '0123456789abcdef' for c in ident):raise ProfileError('Invalid profile identity')
 for key in ('name','instrument','cv_output','gate','audio_input','created'):
  if not isinstance(p.get(key),str) or not 0<len(p[key])<=120:raise ProfileError('Invalid '+key)
 if p['cv_output']!='CV 1' or p['gate']!='CV 2':raise ProfileError('Unexpected CV routing')
 try:
  model=p['model'];a=model['anchors'];ref=p['reference'];verify=p['verification'];settings=p['settings']
  if not 3<=len(a)<=128 or not 3<=len(verify)<=128:raise ValueError()
  if not all(math.isfinite(float(ref[k])) for k in ('hz','target_hz','error_cents','spread_cents','confidence','rms')):raise ValueError()
  tol=float(settings['tolerance']);stable=float(settings['stability']);quality=float(settings['confidence'])
  if not all(map(math.isfinite,(tol,stable,quality))) or not 1<=tol<=20 or not .5<=stable<=20 or not .8<=quality<=.999:raise ValueError()
  if ref['hz']<=0 or ref['target_hz']<=0 or abs(ref['error_cents'])>tol or not 0<=ref['spread_cents']<=stable or not quality<=ref['confidence']<=1 or not .008<=ref['rms']<=1:raise ValueError()
  low=float(model['command_min']);high=float(model['command_max'])
  reference_note=float(model['reference_note'])
  if not 0<=low<high<=127 or not low<=reference_note<=high or not math.isclose(float(model['quantum']),1/273,rel_tol=1e-9):raise ValueError()
  reference_code=int(model['reference_code'])
  if not 0<=reference_code+(low-reference_note)*273 or reference_code+(high-reference_note)*273>16383 or int(model['codes_per_semitone'])!=273:raise ValueError()
  previous_x=previous_y=-math.inf
  for row in a:
   y=float(row['measured_note']);x=float(row['command'])
   if not all(map(math.isfinite,(x,y))) or not low<=x<=high or x<=previous_x or y<=previous_y:raise ValueError()
   previous_x,previous_y=x,y
  if any(not math.isfinite(float(x['error_cents'])) or abs(float(x['error_cents']))>8 for x in verify):raise ValueError()
 except (TypeError,KeyError,ValueError,OverflowError) as e:raise ProfileError('Invalid measured calibration') from e
 return p

class RealStore:
 def __init__(self,root):self.root=Path(root)
 def save(self,p):
  validate(p);self.root.mkdir(mode=0o700,parents=True,exist_ok=True);dest=self.root/(p['id']+'.json');fd,tmp=tempfile.mkstemp(prefix='.profile-',dir=self.root)
  try:
   os.fchmod(fd,0o600)
   with os.fdopen(fd,'w') as f:json.dump(p,f,indent=2,allow_nan=False);f.write('\n');f.flush();os.fsync(f.fileno())
   os.replace(tmp,dest)
  finally:
   if os.path.exists(tmp):os.unlink(tmp)
  return p['id']
 def load(self,ident):
  if not isinstance(ident,str) or len(ident)!=32 or any(c not in '0123456789abcdef' for c in ident):raise ProfileError('Invalid profile identity')
  try:
   with (self.root/(ident+'.json')).open() as f:p=json.load(f,parse_constant=lambda _:(_ for _ in ()).throw(ProfileError('Invalid value')))
   if p.get('id')!=ident:raise ProfileError('Profile identity mismatch')
   return validate(p)
  except (OSError,json.JSONDecodeError,AttributeError) as e:raise ProfileError('Profile unreadable') from e
 def list(self):
  out=[]
  for path in sorted(self.root.glob('*.json')):
   try:out.append(self.load(path.stem))
   except ProfileError:pass
  return out
 def delete(self,ident):self.load(ident);(self.root/(ident+'.json')).unlink()
