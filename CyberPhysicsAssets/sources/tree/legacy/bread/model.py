from drive import *
from ctypes import c_int,c_void_p,c_double,CDLL
from pathlib import Path
lib=CDLL(str(Path('sim.so').resolve()));evolve=lib.evolve;evolve.restype=None
evolve.argtypes=[c_int]*7+[c_void_p]*5+[c_double]*4+[c_void_p]*2
nx=15;ny=13;nz=3;mass=.065
def grid(ax=nx,ay=ny,az=nz):
 w,t,s=np.meshgrid(np.linspace(-1,1,az),np.linspace(-1,1,ay),np.linspace(-1,1,ax),indexing='ij')
 return np.c_[s.ravel(),t.ravel(),w.ravel()]
Q=grid()
def colliders():
 sph=[];rad=[]
 for h in (0,1):
  a=J1[:,h]
  for f in range(5):
   for m in range(3):
    i=4*f+m+1
    for frac in [0,.5]:
     sph.append(a[:,i]*(1-frac)+a[:,i+1]*frac)
     rad.append(([12,11,10] if f==0 else [10,8.9,8])[m]-(1 if f==4 else 0))
   sph.append(a[:,f*4+4]);rad.append(9.8 if f==0 else 8.3 if f!=4 else 7.5)
  for f in [5,9,13,17]:
   for l in [.23,.45,.68]:
    sph.append(a[:,f]*(1-l)+a[:,0]*l+(a[:,f]-a[:,9])*l*.4)
    rad.append(12.3 if f==17 else 14.5)
 return np.stack(sph,1),np.array(rad)
sph,rad=colliders()
def topology(nx,ny,nz):
 arr=np.arange(nx*ny*nz).reshape(nz,ny,nx);res=[]
 for m,flip in [(arr[0],1),(arr[-1],0),(arr[:,0,:],0),(arr[:,-1,:],1),(arr[:,:,0],1),(arr[:,:,-1],0)]:
  f=np.stack([m[:-1,:-1],m[:-1,1:],m[1:,1:],m[1:,:-1]],-1).reshape(-1,4)
  res.append(f[:,::-1] if flip else f)
 return np.concatenate(res)
faces=topology(nx,ny,nz)
tri=np.ascontiguousarray(np.r_[faces[:,[0,1,2]],faces[:,[0,2,3]]],np.int32)
eyes=np.ascontiguousarray(world(cam.CENTERS[F0:,0]))
raydepth=lib.raydepth;raydepth.argtypes=[c_int]*2+[c_void_p]*5;raydepth.restype=None
def ray_errors(z,k,p):
 points=np.ascontiguousarray(p,dtype=float);verts=np.ascontiguousarray(z,dtype=float)
 res=np.empty(len(p),float)
 raydepth(len(tri),len(p),verts.ctypes.data,tri.ctypes.data,eyes[k].ctypes.data,points.ctypes.data,res.ctypes.data)
 return np.where(res>1e8,np.nan,res)
def ray_score(trajectory,start,step=1,ns=60):
 results=[]
 for ii in range(0,len(trajectory),step):
  k=ii+start; pts=obs(k)
  if len(pts)<30:continue
  pts=pts[np.linspace(0,len(pts)-1,min(ns,len(pts))).round().astype(int)]
  dist=ray_errors(trajectory[ii],k,pts)
  results.append([k+128,len(pts),np.isfinite(dist).mean(),np.nan_to_num(abs(dist),nan=25.).clip(0,25).mean(),np.nanmedian(abs(dist)) if np.isfinite(dist).any() else np.nan])
 return np.array(results)
