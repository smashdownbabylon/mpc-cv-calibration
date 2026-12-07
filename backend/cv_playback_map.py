"""Build the CV1 playback-correction table (ABSOLUTE mode) from a saved MPC_XL_CV1 profile.

MPC writes CV1 pitch as a native 14-bit code: native_note(c) = 60 + (c - 6553)/273 (observed on device).
The profile's anchors say which calibrator COMMAND (in semitones, relative to reference_note at
reference_code — the same 14-bit code space cv1_write uses) produced which MEASURED note.
For each native code we want the instrument to sound native_note(c), so:
    command = inverse_anchors(native_note)            (piecewise-linear, as model.correction)
    output  = reference_code + (command - reference_note) * 273
Outside the measured range the end segments are extended linearly; outputs are clamped to 0..16383.
The result is non-decreasing (anchors are strictly increasing in both axes)."""
import math, struct

NATIVE_REF_CODE, NATIVE_REF_NOTE, CPS, CODES = 6553, 60.0, 273, 16384

class MapError(ValueError): pass

def native_note(code): return NATIVE_REF_NOTE + (code - NATIVE_REF_CODE) / CPS

def _anchors(profile):
    m = profile['model']
    pts = sorted((float(a['measured_note']), float(a['command'])) for a in m['anchors'])
    if len(pts) < 3: raise MapError('profile needs at least 3 anchors')
    for (y0, x0), (y1, x1) in zip(pts, pts[1:]):
        if not (y1 > y0 and x1 > x0): raise MapError('anchors are not strictly increasing')
    if int(m['codes_per_semitone']) != CPS: raise MapError('unexpected codes_per_semitone')
    return pts, int(m['reference_code']), float(m['reference_note'])

def command_for(pts, note):
    """Inverse tracking curve: calibrator command that sounds `note` (extends end segments)."""
    if note <= pts[0][0]: (y0, x0), (y1, x1) = pts[0], pts[1]
    elif note >= pts[-1][0]: (y0, x0), (y1, x1) = pts[-2], pts[-1]
    else:
        i = max(k for k in range(len(pts) - 1) if pts[k][0] <= note)
        (y0, x0), (y1, x1) = pts[i], pts[i + 1]
    return x0 + (note - y0) * (x1 - x0) / (y1 - y0)

def build_map(profile):
    pts, ref_code, ref_note = _anchors(profile)
    out = []
    for c in range(CODES):
        x = command_for(pts, native_note(c))
        out.append(min(CODES - 1, max(0, round(ref_code + (x - ref_note) * CPS))))
    if any(b < a for a, b in zip(out, out[1:])): raise MapError('map is not monotone')
    return out

def coverage(profile):
    """(lowest, highest) MPC note inside the measured range, and the playable range before clamping."""
    pts, ref_code, ref_note = _anchors(profile)
    lo_play = hi_play = None
    for n in range(0, 128):
        code = ref_code + (command_for(pts, n) - ref_note) * CPS
        if 0 <= code <= CODES - 1:
            lo_play = n if lo_play is None else lo_play; hi_play = n
    return (pts[0][0], pts[-1][0]), (lo_play, hi_play)

def pack(m): return struct.pack('<%dH' % CODES, *m)
