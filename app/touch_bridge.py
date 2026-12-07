"""Connect validated helper records to the existing simulated touch adapter.

No hardware is opened here. A real grab/reader must be independently
supervised, and this process must close it on failure or exit.
"""
import math,sys
from pathlib import Path
from touch import Affine,GestureRouter
from adapter import W,H
TARGETS=((160,150),(1120,150),(160,650),(1120,650))
class TouchBridge:
 def __init__(self,adapter,tolerance=60):
  self.adapter=adapter;self.tolerance=tolerance;self.phase='WAITING';self.limits=None;self.samples=[];self.contact=None;self.router=None;self.error=''
 def fail(self,reason):
  self.error=reason;self.phase='FAILED';self.contact=None
  if self.router:self.router.cancel()
  self.adapter.dispatch('cancel')
 def feed(self,line):
  if self.phase=='FAILED':raise ValueError('touch session failed')
  try:
   parts=line.strip().split()
   if parts==['C']:
    if self.phase not in ('CALIBRATING','ACTIVE'):raise ValueError('unexpected touch cancellation')
    if self.router:self.router.cancel()
    self.contact=None;return
   if self.phase=='WAITING':
    if len(parts)!=5 or parts[0]!='READY':raise ValueError('invalid ready record')
    lo_x,hi_x,lo_y,hi_y=map(int,parts[1:]);
    if not (lo_x<hi_x and lo_y<hi_y and hi_x-lo_x<=65535 and hi_y-lo_y<=65535):raise ValueError('invalid coordinate limits')
    self.limits=(lo_x,hi_x,lo_y,hi_y);self.phase='CALIBRATING';return
   if len(parts)!=4 or parts[0] not in ('D','M','U'):raise ValueError('invalid touch record')
   kind=parts[0];slot,x,y=map(int,parts[1:]);lo_x,hi_x,lo_y,hi_y=self.limits
   if not (0<=slot<10 and lo_x<=x<=hi_x and lo_y<=y<=hi_y):raise ValueError('touch outside limits')
   if self.phase=='ACTIVE':
    if kind=='D':
     if self.contact is not None:raise ValueError('multiple contacts')
     self.contact=slot;self.router.down(slot,x,y)
    elif kind=='M':
     if self.contact!=slot:raise ValueError('unexpected move')
     self.router.move(slot,x,y)
    else:
     if self.contact!=slot:raise ValueError('unexpected release')
     self.router.up(slot,x,y);self.contact=None
    return
   if kind=='D':
    if self.contact is not None:raise ValueError('multiple calibration contacts')
    self.contact=(slot,x,y);return
   if self.contact is None or self.contact[0]!=slot:raise ValueError('unexpected calibration event')
   if kind=='M':return
   _,sx,sy=self.contact;self.contact=None
   if abs(x-sx)>(hi_x-lo_x)*.04 or abs(y-sy)>(hi_y-lo_y)*.04:raise ValueError('calibration tap moved too far')
   self.samples.append(((sx+x)/2,(sy+y)/2))
   if len(self.samples)==4:
    transform=Affine.calibrate(list(zip(self.samples[:3],TARGETS[:3])),W,H)
    mapped=transform.map(*self.samples[3]);expected=TARGETS[3]
    if mapped is None or math.dist(mapped,expected)>self.tolerance:raise ValueError('fourth calibration point did not match')
    self.router=GestureRouter(transform,self.adapter.regions,self.adapter.dispatch);self.phase='ACTIVE'
  except (ValueError,IndexError,TypeError) as e:
   self.fail(str(e));raise
 def shutdown(self):
  if self.router:self.router.cancel()
  self.adapter.dispatch('cancel');self.phase='STOPPED'
