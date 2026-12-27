"""Render the app's screens offline into PNGs (docs/images). No device I/O.

Uses the app's own drawing code in hardware mode, with example data from
tests/fixtures. Needs Pillow and `tools/build.sh host`.

    python3 tools/render_screenshots.py . docs/images
"""
import json,os,shutil,sys,tempfile,copy
from pathlib import Path
REPO=Path(sys.argv[1]);OUT=Path(sys.argv[2]);OUT.mkdir(exist_ok=True)
sys.path[:0]=[str(REPO/'app'),str(REPO/'backend')]
from native_app import NativeApp
from real_profiles import RealStore
t=Path(tempfile.mkdtemp());root=t/'cv'/'profiles';root.mkdir(parents=True);sess=t/'sess';sess.mkdir()
FIX=REPO/'tests'/'fixtures'
for f in FIX.iterdir():shutil.copy(f,root)
os.environ['MPC_CV_PROFILE_ROOT']=str(root);os.environ['TMPDIR']=str(sess)
prof=json.load(open(FIX/'c5ebb49031424f68885b919fcf590cc9.json'))
class FakeTuner:
    def __init__(s,r):s.r=r;s.error=''
    def running(s):return True
    def start(s):pass
    def stop(s):pass
    def set_channel(s,c):pass
    def snapshot(s):return dict(s.r),''
def app():
    a=NativeApp(t/'sim');a.exit_enabled=True;a.exit_label='Exit to MPC'
    (t/'cv'/'active.json').unlink(missing_ok=True);a.enable_outputs(REPO/'tile'/'outputs.conf',t/'table2',REPO/'build'/'host'/'cv_correct_ctl2',t/'cv')
    a.enable_hardware_option(lambda c:None,RealStore(root));return a
def shot(a,name,snap=None):
    if snap is not None:
        base=a.controller.snapshot();base.update(snap);a.controller.snapshot=lambda b=base:copy.deepcopy(b)
    img,_=a.render();img.convert('RGB').save(OUT/name,optimize=True);print('wrote',name,img.size)
# 1 setup, more settings open
a=app();a.dispatch('details');shot(a,'01-setup.png')
# 2 reference tuning: close to target, not yet stable
a=app();ref=dict(hz=437.9,target_hz=440.0,error_cents=-8.3,confidence=.998,rms=.011,spread_cents=.4)
a.reference_focused=True;shot(a,'02-reference.png',dict(state='MANUAL_TUNING',reference=ref,reference_code=9210))
# 3 sweep in progress
a=app();shot(a,'03-calibrate.png',dict(state='CALIBRATION_SWEEP',progress=.58,current=dict(command=75.0)))
# 4 results with tracking details, using the published fixture's data
a=app();a.expanded=True;cfg=dict(a.config);lo=min(p['command'] for p in prof['points']);hi=max(p['command'] for p in prof['points'])
cfg.update(low=lo,high=hi)
shot(a,'04-results.png',dict(state='RESULTS_REVIEW',config=cfg,points=prof['points'],verification=prof['verification'],model=prof['model']))
# 5 profiles: selected + correction enabled, list open
a=app();a.page='profiles';a.controller.load(prof['id']);a.dispatch('enable');a.expanded=True;shot(a,'05-profiles.png')
# 6 tuner
a=app();a.tuner=FakeTuner(dict(state='pitch',name='A3',hz=220.31,midi=57,cents=2.4,rms=.03));a.view='tuner';shot(a,'06-tuner.png')
# 7 outputs: CV 1 corrected with a profile
a=app();a.controller.load(prof['id']);a.dispatch('enable');a.view='outputs';shot(a,'07-outputs.png')
shutil.rmtree(t)
