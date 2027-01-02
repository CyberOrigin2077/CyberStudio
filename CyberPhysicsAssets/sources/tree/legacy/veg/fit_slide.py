"""Fits effective planar braking to three visible centre sequences after separation.
Uses rectified observations, not the fitted blender trajectory. Length in mm, time in seconds.
"""
import numpy as np
from scipy.optimize import least_squares
groups=[(0,[543,549,555,561,567,573,579,585],[[492,313],[495,303],[504,278],[511,273],[518,267],[512,285],[515,279],[514,275]]),
(1,[720,723,729,735,741,747,753],[[471,311],[472,307],[484,320],[492,311],[487,310],[482,312],[483,313]]),
(4,[1404,1410,1428,1434,1440,1446],[[340,327],[349,325],[346,301],[337,303],[352,297],[353,297]])]
def fit():
 T=np.load('../egg/hands.npz')['T']
 tracks=[]
 for k,fr,p in groups:
  c=-np.einsum('fji,fj->fi',T[fr,0,:3,:3],T[fr,0,:3,3])
  xy=np.array(p)*-1.0-np.array([300,200])
  xz=c[:,[0,2]]+(xy-c[:,[0,2]])*((740.-c[:,1])/(711.-c[:,1]))[:,None]
  tracks.append(((np.array(fr)-fr[0])*519./15625,xz))
 def err(v,mu,tr):
  t,y=tr
  u=v[2:];s=np.linalg.norm(u)
  z=np.minimum(t,s/(9810*mu))
  return (v[:2]+(z-0.5*9810*mu*z*z/max(s,1e-6))[:,None]*u-y).ravel()
 def loss(mu):
  e=[];vel=[]
  for t,y in tracks:
   v0=(y[-1]-y[0])/(np.linalg.norm(y[-1]-y[0])+1e-6)*np.sqrt(2*9810*mu*np.linalg.norm(y[-1]-y[0]))
   fit=least_squares(err,np.r_[y[0],v0],args=(mu,(t,y)),loss='soft_l1',f_scale=6.)
   e+=list(np.linalg.norm(fit.fun.reshape(-1,2),axis=1));vel.append(np.linalg.norm(fit.x[2:]))
  return np.sqrt(np.mean(np.minimum(e,18.)**2)),vel
 grid=np.geomspace(.003,1.,41);trial=[loss(m) for m in grid]
 errors=np.array([e[0] for e in trial]);i=errors.argmin()
 return dict(mu_app=float(grid[i]),apparent_accel_mps2=float(grid[i]*9.81),rms_clipped_mm=float(errors[i]),within_10pct_mu_range=[float(grid[errors<errors[i]*1.1].min()),float(grid[errors<errors[i]*1.1].max())],v0_mm_s=list(trial[i][1]),sweep_mu_rms_mm=np.c_[grid,errors].round(6).tolist())
if __name__=='__main__': print(fit())

