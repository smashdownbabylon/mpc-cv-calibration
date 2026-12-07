"""Monophonic, offline YIN-style estimator. Simulation only; no audio device access."""
import math
from dataclasses import dataclass

@dataclass(frozen=True)
class Measurement:
    hz: float | None
    confidence: float
    rms: float
    reason: str = ""

def cents(hz, target):
    if not (math.isfinite(hz) and math.isfinite(target) and hz > 0 and target > 0):
        raise ValueError('frequencies must be finite and positive')
    return 1200 * math.log2(hz / target)

def note_hz(note):
    return 440.0 * 2 ** ((note - 69.0) / 12.0)

def hz_note(hz):
    if not math.isfinite(hz) or hz <= 0: raise ValueError('invalid frequency')
    return 69 + 12 * math.log2(hz / 440)

def estimate(samples, sample_rate, fmin=45., fmax=1500., threshold=.15):
    """YIN cumulative mean-normalized difference; rejects weak/aperiodic input.

    Frequency range and at least two periods must fit the input. Harmonic-rich
    signals remain potentially ambiguous; confidence is periodicity, not proof
    that a selected period is the fundamental.
    """
    if not (math.isfinite(sample_rate) and sample_rate > 0 and 0 < fmin < fmax < sample_rate / 2):
        raise ValueError('invalid sample rate or frequency range')
    if len(samples) < 32 or any(not math.isfinite(x) for x in samples):
        return Measurement(None, 0, 0, 'invalid or insufficient samples')
    mean = sum(samples) / len(samples)
    x = [v - mean for v in samples]
    rms = math.sqrt(sum(v*v for v in x) / len(x))
    if rms < .008: return Measurement(None, 0, rms, 'signal missing or too quiet')
    if sum(abs(v) >= .999 for v in samples) / len(samples) > .03:
        return Measurement(None, 0, rms, 'input clipping')
    lo = max(2, int(sample_rate / fmax)); hi = min(int(sample_rate / fmin), len(x)//2 - 1)
    if hi <= lo: return Measurement(None, 0, rms, 'window too short for range')
    # Equal-length comparison at every lag avoids favoring large lags.
    n = len(x) - hi
    diff = [0.] * (hi + 1); cmnd = [1.] * (hi + 1); running = 0.
    for lag in range(1, hi + 1):
        d = sum((x[i] - x[i+lag]) ** 2 for i in range(n))
        diff[lag] = d; running += d
        cmnd[lag] = d * lag / running if running > 1e-18 else 1.
    chosen = None
    for lag in range(lo, hi):
        if cmnd[lag] < threshold:
            while lag + 1 <= hi and cmnd[lag+1] < cmnd[lag]: lag += 1
            chosen = lag; break
    if chosen is None:
        return Measurement(None, max(0., 1-min(cmnd[lo:hi+1])), rms, 'no stable periodic signal')
    # Compare the interpolated quality of the selected period and its
    # double. Raw integer-lag errors can wrongly promote high notes.
    def refined_score(j):
        if not 1<=j<hi: return cmnd[j]
        a,b,c=cmnd[j-1:j+2];d=a-2*b+c
        return max(0.,b-(a-c)**2/(8*d)) if d>1e-15 else b
    center=chosen*2
    left=max(chosen+1,int(center*.96));right=min(hi-1,int(center*1.04)+1)
    if left<=right:
        candidate=min(range(left,right+1),key=lambda j:cmnd[j])
        original=refined_score(chosen);alternate=refined_score(candidate)
        if original>.01 and alternate<original*.35 and original-alternate>.01:
            chosen=candidate
    delta = 0.
    if 1 <= chosen < hi:
        a,b,c = cmnd[chosen-1:chosen+2]; denom = a - 2*b + c
        if abs(denom) > 1e-15: delta = max(-.5, min(.5, .5*(a-c)/denom))
    hz = sample_rate / (chosen + delta)
    if not (fmin <= hz <= fmax): return Measurement(None, 0, rms, 'frequency outside measurement range')
    return Measurement(hz, max(0., min(1., 1-cmnd[chosen])), rms)
