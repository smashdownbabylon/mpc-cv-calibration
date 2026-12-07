"""Synthetic touch transforms and gestures. No evdev access or device grabs."""
from dataclasses import dataclass
import math

@dataclass(frozen=True)
class Rect:
    x:int; y:int; w:int; h:int
    def contains(self,x,y): return self.x<=x<self.x+self.w and self.y<=y<self.y+self.h

class Affine:
    """Calibrate raw input coordinates to logical pixels using three known pairs.

    This transform is only applied when explicitly supplied. It does not imply
    a physical panel rotation or device-specific coordinate mapping.
    """
    def __init__(self, matrix, width, height):
        if width<1 or height<1 or len(matrix)!=6 or not all(math.isfinite(v) for v in matrix): raise ValueError('invalid transform')
        self.a,self.b,self.c,self.d,self.e,self.f=matrix;self.width=width;self.height=height
    @classmethod
    def calibrate(cls, pairs, width, height):
        if len(pairs)!=3: raise ValueError('exactly three calibration points required')
        (x1,y1),(u1,v1)=pairs[0];(x2,y2),(u2,v2)=pairs[1];(x3,y3),(u3,v3)=pairs[2]
        values=(x1,y1,x2,y2,x3,y3,u1,v1,u2,v2,u3,v3)
        if not all(math.isfinite(v) for v in values): raise ValueError('non-finite calibration')
        det=(x1*(y2-y3)+x2*(y3-y1)+x3*(y1-y2))
        if abs(det)<1e-9: raise ValueError('degenerate touch calibration')
        def solve(z1,z2,z3):
            return ((z1*(y2-y3)+z2*(y3-y1)+z3*(y1-y2))/det,
                    (x1*(z2-z3)+x2*(z3-z1)+x3*(z1-z2))/det,
                    (x1*(y3*z2-y2*z3)+x2*(y1*z3-y3*z1)+x3*(y2*z1-y1*z2))/(-det))
        a,b,c=solve(u1,u2,u3);d,e,f=solve(v1,v2,v3)
        return cls((a,b,c,d,e,f),width,height)
    def map(self,x,y):
        if not math.isfinite(x) or not math.isfinite(y): return None
        u=self.a*x+self.b*y+self.c;v=self.d*x+self.e*y+self.f
        if not (0<=u<self.width and 0<=v<self.height):return None
        return u,v

class GestureRouter:
    """Single-contact event model; emits action only on valid release.

    Slider drags emit bounded values on move; all state is discarded on cancel.
    No input is forwarded, grabbed or consumed by this offline model.
    """
    def __init__(self,transform,regions,dispatch):
        self.transform=transform;self.regions=regions;self.dispatch=dispatch;self.active=None
    def down(self,contact,x,y):
        if self.active is not None:return False
        point=self.transform.map(x,y)
        if point is None:return False
        for name,rect in self.regions().items():
            if rect.contains(*point):self.active=(contact,name,rect);return True
        return False
    def move(self,contact,x,y):
        if self.active is None or self.active[0]!=contact:return
        _,name,rect=self.active;point=self.transform.map(x,y)
        if name=='tuning' and point and rect.w>1:
            self.dispatch('tune',max(-50,min(50,round((point[0]-rect.x)/(rect.w-1)*100-50))))
    def up(self,contact,x,y):
        if self.active is None or self.active[0]!=contact:return
        _,name,rect=self.active;self.active=None;point=self.transform.map(x,y)
        if point is None:return
        if name=='tuning':
            if rect.w>1:self.dispatch('tune',max(-50,min(50,round((point[0]-rect.x)/(rect.w-1)*100-50))))
        elif rect.contains(*point):self.dispatch(name,None)
    def cancel(self):self.active=None
