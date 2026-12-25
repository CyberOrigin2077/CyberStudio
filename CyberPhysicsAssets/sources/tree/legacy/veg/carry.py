"""Hand-guided lifts with 3D vertical separation. No free lifting without measured fingertip elevation."""
import numpy as np
from scipy.ndimage import gaussian_filter1d as gf
from scipy.interpolate import PchipInterpolator
def carry(m,guide,act,C,q):
 d=np.load('../egg/hands.npz');V=d['V'][:,0];j=d['j'][:,0]
 # Thumb-index pinch half-space. Use measured separation, body centre and end constraints.
 grip=.5*(j[:,4]+j[:,8]);h=np.percentile(V[:,:,1],.65,axis=1)
 lift=np.zeros_like(act,dtype=float);records=[]
 def back(t,u,v):
  c=C[t];xz=-np.array([u,v])-np.array([300.,200.])
  return c[[0,2]]+(xz-c[[0,2]])*((739.-c[1])/(711.-c[1]))
 def pickup(k,since,a,b,until,start,end):
  u=back(a,*start);v=back(b,*end)
  ix=np.arange(a,b+1);w=(ix-a)/(b-a);w=w*w*(3-2*w)
  xz=gf(grip[ix][:,[0,2]],.72,axis=0);low=gf(h[ix],.67)
  target=xz+(u-xz[0])*(1-w[:,None])+(v-xz[-1])*w[:,None]
  height=np.maximum(0,low-(low[0]*(1-w)+low[-1]*w))
  # Preserve the source hold until an actual grip, and retain the landing until the next incision.
  act[since:a,k]=0;guide[since:a,k]=u
  act[ix,k]=5;guide[ix,k]=target;lift[ix,k]=height
  act[b+1:until,k]=0;guide[b+1:until,k]=v
  records.append((k,a,b,int(ix[height.argmax()]),float(height.max())))
 # Secondary #1 is the front disk. The upper disk stays put until the second pickup.
 act[2080:2450,7]=0
 for a,b,u,v in [(2450,2468,(390,261),(385,288))]:
  f=np.arange(a,b+1);w=(f-a)/(b-a);w=w*w*(3-2*w)
  guide[f,7]=back(a,*u)*(1-w[:,None])+back(b,*v)*w[:,None];act[f,7]=2
 pickup(6,2050,2590,2605,2605,(430,209),(376,356))
 pickup(5,2050,3181,3202,3215,(478,164),(352,325))
 pickup(4,2050,3365,3388,3410,(554,210),(367,351))
 pickup(9,2800,3505,3524,3573,(210,280),(372,345))
 pickup(3,2050,3701,3721,3741,(531,129),(383,351))
 # F2736–2750: measured push of the remaining two end pieces instead of delayed drift.
 for k,a,b,u,v in [(9,2736,2750,(226,304),(210,280)),(10,2736,2750,(197,349),(220,357))]:
  f=np.arange(a,b+1);w=(f-a)/(b-a);w=w*w*(3-2*w)
  guide[f,k]=back(a,*u)*(1-w[:,None])+back(b,*v)*w[:,None]
  act[2731:a,k]=0;act[f,k]=2;act[b+1:2880,k]=0;guide[b+1:2880,k]=back(b,*v)
 m['lift_mm']=lift.astype('f');m['lift_log']=np.array(records)
 print('Measured lifts',records,flush=True)
 return lift

