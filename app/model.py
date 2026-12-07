"""Monotone inverse calibration mapping, in abstract semitone command units."""
import bisect, math
from pitch import hz_note

class CalibrationError(ValueError): pass

def fit(points, command_min, command_max, max_step_cents=500, reference_note=69, reference_hz=440):
    if not math.isfinite(reference_hz) or reference_hz<=0 or not math.isfinite(reference_note): raise CalibrationError('invalid reference pitch')
    if not (math.isfinite(command_min) and math.isfinite(command_max) and command_min < command_max): raise CalibrationError('invalid command limits')
    if len(points)<3: raise CalibrationError('at least three valid calibration points are required')
    pairs=[]
    for p in points:
        x,y=p['command'],reference_note+12*math.log2(p['hz']/reference_hz)
        if not all(map(math.isfinite,(x,y))) or not command_min<=x<=command_max: raise CalibrationError('invalid or out-of-range anchor')
        pairs.append((y,x))
    pairs.sort(key=lambda p:p[1])
    for (y0,x0),(y1,x1) in zip(pairs,pairs[1:]):
        if x1<=x0 or y1<=y0 or y1-y0 < .1*(x1-x0) or y1-y0 > 2*(x1-x0): raise CalibrationError('non-monotonic or implausible tracking')
    if any(abs(y-x)*100 > max_step_cents for y,x in pairs): raise CalibrationError('tracking error exceeds proposed correction limit')
    return {'anchors': [{'measured_note':y,'command':x} for y,x in pairs], 'command_min':command_min, 'command_max':command_max, 'quantum':1/120, 'reference_note':reference_note, 'reference_hz':reference_hz}

def correction(model, note):
    if not math.isfinite(note): raise CalibrationError('invalid note')
    a=model['anchors']; ys=[p['measured_note'] for p in a]
    if len(a)<3 or any(not math.isfinite(y) for y in ys) or any(x>=y for x,y in zip(ys,ys[1:])): raise CalibrationError('invalid model')
    if note < ys[0] or note > ys[-1]: raise CalibrationError('note outside calibrated range; bypass or explicitly re-calibrate')
    i=min(max(bisect.bisect_right(ys,note)-1,0),len(a)-2); p,q=a[i],a[i+1]
    out=p['command']+(note-p['measured_note'])*(q['command']-p['command'])/(q['measured_note']-p['measured_note'])
    qn=model['quantum']
    if not math.isfinite(qn) or qn<=0: raise CalibrationError('invalid quantization')
    out=round(out/qn)*qn
    if not model['command_min']<=out<=model['command_max']: raise CalibrationError('corrected command outside safe range')
    return out
