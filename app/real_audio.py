"""Read locally tapped MPC input samples and estimate pitch in a worker.

The caller must supply the observed PCM channel. This module never opens the
audio device, never controls CV, and does not infer physical jack routing.
"""
import json,math,subprocess
from pathlib import Path

class AudioError(RuntimeError):pass

class AudioInput:
 def __init__(self,ring,control,pitch,channel):
  self.ring=Path(ring);self.control=Path(control);self.pitch=Path(pitch)
  if not isinstance(channel,int) or not 0<=channel<28:raise ValueError('PCM channel must be 0–27')
  self.channel=channel
 def meters(self,seconds=.22):
  n=self._frames(seconds)
  try:
   p=subprocess.run([str(self.control),str(self.ring),'meters',str(n)],capture_output=True,timeout=12,check=True)
   data=json.loads(p.stdout)
   if data.get('frames')!=n or data.get('rate')!=44100 or len(data.get('channels',[]))!=28:raise AudioError('invalid input meter data')
   return data['channels']
  except (OSError,subprocess.SubprocessError,ValueError,TypeError,KeyError) as e:raise AudioError('audio meters unavailable: '+str(e)) from e
 def measure(self,seconds=.22):
  n=self._frames(seconds)
  try:
   raw=subprocess.run([str(self.control),str(self.ring),'capture',str(self.channel),str(n)],capture_output=True,timeout=12,check=True)
   if len(raw.stdout)!=n*4:raise AudioError('incomplete audio capture')
   result=subprocess.run([str(self.pitch),'44100'],input=raw.stdout,capture_output=True,timeout=10,check=True)
   value=json.loads(result.stdout)
   hz=value.get('hz');confidence=value.get('confidence');rms=value.get('rms')
   if (hz is not None and (not isinstance(hz,(int,float)) or not math.isfinite(hz) or hz<=0)) or not isinstance(confidence,(int,float)) or not math.isfinite(confidence) or not 0<=confidence<=1 or not isinstance(rms,(int,float)) or not math.isfinite(rms) or rms<0:raise AudioError('invalid pitch result')
   return value
  except (OSError,subprocess.SubprocessError,ValueError,TypeError,KeyError) as e:raise AudioError('audio measurement unavailable: '+str(e)) from e
 @staticmethod
 def _frames(seconds):
  if not isinstance(seconds,(int,float)) or not math.isfinite(seconds) or not .15<=seconds<=1:raise ValueError('capture must be 0.15–1 seconds')
  return round(44100*seconds)
