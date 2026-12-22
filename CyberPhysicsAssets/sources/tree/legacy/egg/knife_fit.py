from geom import *
import json
from scipy.signal import find_peaks
from scipy.interpolate import PchipInterpolator
from pathlib import Path
def interp(knots):
 a=np.asarray(knots)
 return PchipInterpolator(a[:,0],a[:,1:],axis=0)(np.clip(np.arange(n),a[0,0],a[-1,0]))
# RGB rectified plane. A measurement near incision, unit slope, right-hand control window.
obs=np.array([[300,351+150,175+150,.383],[450,333+150,183+150,.365],[510,333+150,183+150,.372],[660,308+150,181+150,.340],[855,280+150,181+150,.347],[1140,178+150,119+150,.371],[1335,165+150,155+150,.444],[1560,130+150,181+150,.543],[1755,174+150,166+150,.433],[1944,160+150,176+150,.362],[2145,128+150,151+150,.331],[2355,108+150,170+150,.58],[2502,185+200,136+150,.437],[2631,175+200,207+150,.693],[2799,152+200,193+150,.82],[2955,292+200,180+150,.76],[3039,285+200,124+150,.645],[3243,145+200,176+150,.68],[3450,166+200,213+150,.90],[3597,173+200,195+150,1.07],[3780,181+200,204+150,1.43]])
# Trigger references for parameter selection are visually annotated intervals near split, first visible displacement, start blade crossing.
stroke=np.array([[365,446,530,552],[587,680,707,728],[757,856,910,938],[1088,1156,1177,1204],[1280,1349,1385,1402],[1467,1565,1587,1612],[1690,1762,1773,1792],[1851,1942,1983,2007],[2082,2158,2197,2214],[2292,2362,2387,2402],[2479,2503,2524,2541],[2603,2632,2641,2671],[2769,2810,2848,2870],[2919,2955,2980,3000],[3019,3039,3065,3092],[3217,3253,3274,3290],[3416,3444,3456,3470],[3580,3604,3628,3648],[3742,3780,3798,3813]])
def unit(a):return a/np.maximum(np.linalg.norm(a,axis=-1,keepdims=True),1.e-8)
def knife_frame(yaw,pitch,roll):
 a=np.stack((np.sin(yaw)*np.cos(pitch),np.sin(pitch),np.cos(yaw)*np.cos(pitch)),-1)
 u=unit(np.cross(a,np.array([0.,1.,0.])))
 b=np.cross(u,a)*np.cos(roll)[...,None]+u*np.sin(roll)[...,None]
 c=np.cross(a,b)
 return np.stack((a,b,c),-1)
def defpose(x):
 return O+R@x[:3], R@knife_frame(*x[3:])
def board(p):
 return 710.2-(p[...,0]+700)*.0083-(p[...,2]+570)*.0267
blade=np.array([[52,-38,0],[115,-38,0],[145,-37.7,0],[173,-35,0],[191,-30,0],[207,-23,0],[217,-16,0],[225,-6,0],[226,2,0],[215,5,0],[190,8,0],[140,9,0],[85,10,0],[52,10,0]])
def clearance(h,F):
 a=h[...,None,:]+blade@np.swapaxes(F,-1,-2)
 return (a[...,1]-board(a)).min(-1)
def projection(H,Q,ix):
 u=projecttop(H[ix]+Q[ix]@np.array([45,9,0]),C[ix])
 v=projecttop(H[ix]+Q[ix]@np.array([215,5,0]),C[ix])
 return u,v
def fit():
 ix=obs[:,0].astype(int)
 def res(x):
  H,F=defpose(x)
  u,v=projection(H,F,ix)
  di=unit(v-u);N=np.stack([di[:,1],-di[:,0]],1); e=((obs[:,1:3]-u)*N).sum(1)
  pt=unit(np.stack([obs[:,3],np.ones(len(ix))],1))
  slope=(pt*N).sum(1)
  cl=clearance(H[ix],F[ix])
  y=(H[ix,1]-O[ix,1]+20)
  return np.r_[e/6,slope*16,cl[1:]/10,y/7,(x[:3]-[-1,-19,-3])/6,(x[3:]-[.34,-.2,0])/[.18,.2,.23]]
 a=least_squares(res,[-1.,-18.,-6,.35,-.22,0],loss='soft_l1')
 x=a.x;print('fit',x)
 H,F=defpose(x);u,v=projection(H,F,ix);cl=clearance(H[ix],F[ix])
 di=unit(v-u);N=np.stack([di[:,1],-di[:,0]],1);e=((obs[:,1:3]-u)*N).sum(1)
 print('lines')
 for i in range(len(ix)):print(ix[i],u[i].round().astype(int),v[i].round().astype(int), 'gap',round(cl[i]),'heading',round(di[i,0]/di[i,1],2), 'line_err',round(e[i]))
 return x
if __name__=='__main__':fit()
