#!/usr/bin/env python3
"""Create a synthetic four-target calibration image. Does not open hardware."""
import argparse,os,struct,sys
from pathlib import Path
from framebuffer import Frame,rotate
from touch_bridge import TARGETS

def logical_frame(completed=0):
 f=Frame(1280,800);f.rect(0,0,1280,800,0x10171b);f.rect(0,0,1280,75,0x202a2e);f.text(35,22,'TOUCH EACH NUMBER IN ORDER',4,0xeaf3f1)
 for i,(x,y) in enumerate(TARGETS,1):
  color=0x62d5c8 if i<=completed else 0x347f79
  f.rect(x-35,y-35,70,70,color);f.rect(x-4,y-26,8,52,0x10171b);f.rect(x-26,y-4,52,8,0x10171b);f.text(x+48,y-10,str(i),4,0xeaf3f1)
 f.text(35,755,'TEMPORARY TOUCH TEST',3,0xe5b75a);return f

def main():
 p=argparse.ArgumentParser();p.add_argument('--output',required=True);p.add_argument('--rotation',type=int,choices=(90,270),required=True);a=p.parse_args()
 f=rotate(logical_frame(),a.rotation);fd=os.open(a.output,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
 with os.fdopen(fd,'wb') as out:out.write(struct.pack('<4sIIIII',b'CVF1',1,f.width,f.height,f.pitch,len(f.data)));out.write(f.data)
 print('Created simulated touch-target image',f.width,'x',f.height,'rotation',a.rotation)
if __name__=='__main__':main()
