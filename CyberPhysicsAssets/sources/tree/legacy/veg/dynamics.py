"""Re-run from veg/: g++ -O3 -shared -fPIC -std=c++17 board_solver.cpp -o board_solver.so && python3 dynamics.py
Takes baseline ../egg/model.npz, ../egg/hands.npz and ../egg/events.csv.
No Blender scale/shape changes, and no changes to the input package.
"""
import numpy as np, json,ctypes as ct,csv,sys
from scipy.ndimage import gaussian_filter1d as gf,maximum_filter1d as mf,minimum_filter1d as mn
from scipy.spatial.transform import Rotation
from fit_slide import fit
fitres=fit()
print('slide estimate',fitres['apparent_accel_mps2'],flush=True)
m=dict(np.load('../egg/model.npz'))
p=m['P'].astype(float);q=m['Q'].astype(float);H=m['H'].astype(float);F=m['F'].astype(float)
vis=m['vis'];ids=m['ids'];wd=m['widths'];cut=m['cut'];n,b,_=p.shape;f=np.arange(n);dt=519/15625
event=list(csv.DictReader(open('../egg/events.csv')))
begin=np.array([int(e['start_frame']) for e in event])
c=np.cumsum(wd)-wd*.5;L=wd.sum();bend=lambda x: -22*(x/L)**4+7*np.sin(np.pi*x/L)
ost=np.c_[c,c*0,bend(c)]
N=np.array([.0083,1.,.0267]);N/=np.linalg.norm(N);boardcen=np.array([-671.,693.1,-450.])
def board(P):return 693.1+(13.5-(P[...,0]+671)*N[0]-(P[...,2]+450)*N[2])/N[1]
# Separate the handle from the board in the initial resting/grasp interval.
H[:,1]+=np.interp(f,[0,172,188,n-1],[.61,.61,0.,0.])
m['H']=H.astype('f')
from reassociate import associate
associate(m,p,q,vis,ids,c,L,wd)
from late import yaw_update,settle
yaw_update(q,cut)
oldp=p.copy()
rem=np.searchsorted(cut[:10],f,side='right')
ow=np.broadcast_to(np.arange(b),(n,b)).astype('i').copy();ow[~vis]=-1
of=np.zeros_like(p)
for i in range(10):
 ix=np.where(rem==i)[0]
 ow[ix,i:11]=i
 of[ix,i:11]=(ost[i:11]-ost[i])@q[ix,i].transpose(0,2,1)
 oldp[ix,i:11]=p[ix,i,None,:]+of[ix,i:11]
 q[ix,i:11]=q[ix,i,None]
# Remove low-speed interpolation while retaining observed reposition strokes.
guide=p[:,:,[0,2]].copy()
Rj=np.arange(b);orig=np.broadcast_to(Rj,(n,b)).astype('i').copy()
for z,t in enumerate(cut[10:]):
 a=11+z*2;k=ids[a,0]
 orig[t,a:a+2]=k
# Stabilize the held body by following a material station near the left palm.
# During cutting, minimize the robust signed offset from the reconstructed blade.
blade_plane=[]
for j,(a,t) in enumerate(zip(begin,cut)):
 k=j if j<10 else ids[11+2*(j-10),0]
 x=np.array([wd[k]/2,0,bend(c[k]+wd[k]/2)-bend(c[k])]) if j<10 else np.zeros(3)
 ix=np.arange(a,t)
 target=p[ix,k]+q[ix,k]@x
 loc=np.einsum('fi,fij->fj',target-H[ix],F[ix])
 good=(np.abs(loc[:,2])<17)&(loc[:,0]>51)&(loc[:,0]<225)&(loc[:,1]>-42)&(loc[:,1]<10)
 if not np.any(good):continue
 norm=F[ix,:,2][:,[0,2]]
 diff=-np.median((norm*loc[:,2,None])[good],axis=0)
 diff=diff*min(1,8./max(1e-6,np.linalg.norm(diff)))
 start=max(24,a-36,cut[j-1] if 0<j<10 else 24)
 keys=np.clip((f-start)/max(a-start,1),0,1)*np.clip((t+16-f)/16,0,1)
 keys=keys**2*(3-2*keys)
 guide[:,k]+=keys[:,None]*diff
 blade_plane.append([int(j+1),float(np.median(abs(loc[good,2]))),diff.tolist()])
# Estimate direct-contact gates from real hand vertices and blade in local C frames.
V=np.load('../egg/hands.npz')['V'];cc=V.mean(2)
near=np.full((n,b),1e5);blade=np.full((n,b),1e5)
for k in range(b):
 ix=np.where(vis[:,k])[0]
 for h in range(2):
  ixh=ix[np.linalg.norm(cc[ix,h]-p[ix,k],axis=1)<151]
  for i in range(0,len(ixh),240):
   seg=ixh[i:i+240];d=V[seg,h]-p[seg,k,None]
   near[seg,k]=np.minimum(near[seg,k],np.sqrt(np.einsum('fvi,fvi->fv',d,d).min(1)))
 rel=np.einsum('fi,fij->fj',p[ix,k]-H[ix],F[ix])
 dist=rel-np.clip(rel,[52,-35,0],[224,8,0])
 blade[ix,k]=np.linalg.norm(dist,axis=1)
del V
g=np.minimum(near,blade)
contact=mn(g,size=9,axis=0)<52.
# Coupled motion to the main and secondary cuts. Once out of contact, enter
# kinetic braking immediately and clamp to rest at the zero-speed crossing.
act=np.zeros((n,b),'i')
vel=np.diff(guide,axis=0,prepend=guide[:1])
speed=gf(np.linalg.norm(vel,axis=-1),2.,axis=0)
act[contact&(speed>.155)]=1
for k in range(11):
 t=cut[min(k,9)]
 if k<10:
  # Suppress contact jitter for the intact body in a static grasp.
  a=0 if k==0 else cut[k-1]
  y=guide[a:t,k];sm=gf(y,2.1,axis=0)
  anchor=sm[0].copy()
  for i in range(len(sm)):
   r=sm[i]-anchor;l=np.linalg.norm(r)
   if l>1.35:anchor=anchor+r*(1.-1.35/l)
   y[i]=anchor
  guide[a:t,k]=gf(y,1.6,axis=0)
  act[a:t,k]=4
 z=28 if k!=10 else 37
 act[t:t+z,k]=2
for j,t in enumerate(cut[10:]):
 k=ids[11+2*j,0];a=begin[10+j]
 act[a-14:t,k]=3
 # Finite lead-in for observed hand transport. Only for the addressed piece.
 ii=np.arange(max(a-68,cut[min(k,9)]+28),a-14)
 act[ii[(speed[ii,k]>.24)&(mn(g[:,k],19)[ii]<90)],k]=1
 act[t:t+28,11+j*2:13+j*2]=2
from pickups import update
guide,act=update(guide,act,speed,g,cut,ids)
TT=np.load("../egg/hands.npz")["T"][:,0];CC=-np.einsum("fji,fj->fi",TT[:,:3,:3],TT[:,:3,3]);guide,act=settle(guide,act,m,CC,q)
from carry import carry
lift=carry(m,guide,act,CC,q)
act[~vis]=0
vel=np.diff(guide,axis=0,prepend=guide[:1]);drive=np.stack([vel,of[:,:,[0,2]]],0)
print('gates',np.unique(act,return_counts=True),flush=True)
# All support extrema come from the actual Blender profile rings.
nd=72;a=np.arange(nd)*np.pi/nd;directions=np.c_[np.cos(a),np.sin(a)]
ext=np.empty((n,b,2,nd));height=np.zeros((n,b));tall=height.copy();mass=np.zeros((n,b))
for k in range(b):
 v=m['r_%d'%k].reshape(-1,3).astype(float)
 unique,rev=np.unique(q[:,k].reshape(-1,9),axis=0,return_inverse=True)
 uq=unique.reshape(-1,3,3);size=len(uq);bounds=np.empty((size,2,nd));floor=np.empty(size);roof=np.empty(size)
 for start in range(0,size,96):
  seg=slice(start,start+96);vv=v@uq[seg].transpose(0,2,1)
  floor[seg]=(vv@N).min(1);roof[seg]=(vv@N).max(1)
  uv=vv[:,:,[0,2]]@directions.T
  bounds[seg,0,:]=uv.min(1);bounds[seg,1,:]=uv.max(1)
 ext[:,k]=bounds[rev];height[:,k]=floor[rev];tall[:,k]=(roof-floor)[rev]
 # Relative mass from integrated area of all profile rings. Density cancels.
 r=m['r_%d'%k];A=.5*np.abs(np.sum(r[:,:,1]*np.roll(r[:,:,2],1,axis=1)-r[:,:,2]*np.roll(r[:,:,1],1,axis=1),axis=1))
 mass[:,k]=A.mean()*wd[ids[k,0]]
for k in range(10):mass[rem==k,k]=mass[0,k:11].sum() if k else mass[0,:11].sum()
imass=1./mass
# Individual rigid-body motion on the sloping board.
solve=ct.CDLL('./board_solver.so').solve
solve.argtypes=[ct.c_int]*3+[ct.c_void_p]*10+[ct.c_double]+[ct.c_void_p]*2;solve.restype=None
pos=np.zeros_like(guide,order='C');push=np.zeros((n,b))
args=[np.ascontiguousarray(a) for a in [directions,ext,ow,orig,act,guide,drive,imass,lift,tall]]
solve(n,b,nd,*[a.ctypes.data for a in args],fitres['apparent_accel_mps2']*1000*dt**2,pos.ctypes.data,push.ctypes.data)
p[:,:,[0,2]]=pos
p[:,:,1]=board(p)+(.085+lift-height)/N[1]
for k in range(10):
 ix=np.flatnonzero(rem==k)
 deep=(height[ix,k:11]+of[ix,k:11]@N).min(1)
 p[ix,k,1]=board(p[ix,k])+(.085-deep)/N[1]
 p[ix,k:11]=p[ix,k,None,:]+of[ix,k:11]
p=p.astype('f').astype(float)
m['P']=p.astype('f');m['Q']=q.astype('f')
m['guide_contact']=act;m['constraint_push_mm']=push.astype('f')
np.savez('dynamics_only.npz',**m)
print('Candidate ready',flush=True)
# Both scenes are independently reloaded in verify_dynamics.py.
audit={'effective_deceleration':fitres,'static_friction_lower_bound_from_slope_only':float(np.hypot(.0083,.0267)),'axis_count':nd,'board_normal':N.tolist(),'board_inset_mm':.085,'start_stop':[24,3893],'handle_lift_mm':.61,'cut_center_prior_adjustments':blade_plane}
audit['lifts_station_start_end_peak_height_mm']=m['lift_log'].tolist()
json.dump(audit,open('dynamics.json','w'),indent=2)
np.savez('dynamics_gates.npz',g=g,act=act,push=push,guide=guide)

