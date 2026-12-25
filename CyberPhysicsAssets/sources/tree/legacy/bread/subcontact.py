"""Unilateral contact constraints on the 585-node material grid; all units mm."""
from pathlib import Path
import ctypes as ct,json,sys,time
from multiprocessing import get_context
import numpy as np
from scipy.spatial import cKDTree
from scipy.optimize import minimize
from scipy.sparse import csr_matrix
from trimesh.triangles import closest_point,points_to_barycentric
import prox_v2
P=Path("audit_v3")
m=json.loads((P/'manifest.json').read_text())
F=['hand_0','hand_1','loaf']
samples=[np.ascontiguousarray(np.load(P/(n+'_sample.npy')),dtype=np.int32) for n in F]
metadata=np.array([[m[n]['v'],m[n]['t'],len(s)] for n,s in zip(F,samples)],np.int32)
v=[np.memmap(P/(n+'.vt'),mode='r',dtype='f4',shape=(1648,m[n]['v'],3)) for n in F]
f=[np.memmap(P/(n+'.tri'),mode='r',dtype='i4',shape=(1648,m[n]['t'],3)) for n in F]
shape=[len(a) for a in samples]
lib=ct.CDLL('./diag.so');op=lib.one;op.argtypes=[ct.c_void_p]*11;op.restype=None
S=np.load('subdivision.npy').astype(float)
mat=csr_matrix(S)
src=np.load('snapshots/rollout.npz')
reference=src['rest'].astype(float);X=src['sim'].astype(float);H=src['hand'];Fh=src['handfaces']
old=np.genfromtxt('snapshots/surface_audit.csv',delimiter=',',skip_header=1)
peaks=np.maximum(old[:,4],old[:,9])
K0=np.arange(585).reshape(3,13,15)
L=np.zeros((585,585),float)
for axis in range(3):
 a=K0.swapaxes(axis,0);i=a[1:].ravel();j=a[:-1].ravel()
 L[i,j]=L[j,i]=-1
np.fill_diagonal(L,-L.sum(1))
B=np.linalg.inv(np.eye(585)+.62*L)
K=B.T@B
def sample_depth(k,z):
 vv=[v[0][k],v[1][k],np.ascontiguousarray(mat@z,dtype='f4')]
 ff=[s[k] for s in f];out=np.empty(sum(shape))
 arrays=[metadata]+vv+ff+samples+[out]
 op(*[a.ctypes.data for a in arrays])
 return np.split(out,np.cumsum(shape)[:-1]),vv,ff
def closest(pts,vs,fs):
 tris=vs[fs].astype(float)
 ks=min(50,len(tris));indices=cKDTree(tris.mean(axis=1)).query(pts,k=ks)[1]
 cand=tris[indices]
 got=closest_point(cand.reshape(-1,3,3),np.repeat(pts,ks,axis=0)).reshape(-1,ks,3)
 error=np.sum((got-pts[:,None])**2,axis=2);ix=(np.arange(len(pts)),error.argmin(1))
 return got[ix],fs[indices[ix]],np.sqrt(error[ix])
def constraints(k,z,depth,vv,ff,limit,S=S,samples=samples):
 mats=[];direc=[];b=[]
 for h,dep in enumerate(depth):
  idx=np.flatnonzero(dep>limit)
  if not len(idx):continue
  ii=samples[h][idx];pt=vv[h][ii].astype(float)
  if h<2:
   c,ids,d=closest(pt,vv[2],ff[2]);d3=points_to_barycentric(vv[2][ids].astype(float),c)
   A=np.einsum('ij,ijk->ik',d3,S[ids])
   normal=(pt-c)/np.maximum(d[:,None],.001)
  else:
   a,_,da=closest(pt,vv[0],ff[0]);b0,_,db=closest(pt,vv[1],ff[1])
   choose=np.abs(da-dep[idx])<=np.abs(db-dep[idx]);d=np.where(choose,da,db)
   c=np.where(choose[:,None],a,b0);A=S[ii];normal=(c-pt)/np.maximum(d[:,None],.001)
  good=(abs(d-dep[idx])<.22)&np.all(np.isfinite(A),axis=1)
  mats.append(A[good]);direc.append(normal[good]);b.append(dep[idx][good]+.06)
 if not len(mats):return None
 A=np.vstack(mats);N=np.vstack(direc);q=np.hstack(b)
 if not len(A):return None
 return A,N,q
coarse_ids=[np.arange(778,dtype=np.int32) for _ in range(2)]+[np.ascontiguousarray(np.unique(src['faces']),np.int32)]
quads=src['faces']
coarse_faces=[*prox_v2._cap(Fh)]+[np.ascontiguousarray(np.r_[quads[:,[0,1,2]],quads[:,[0,2,3]]],np.int32)]
coarse_meta=np.array([[778,1552,778],[778,1552,778],[585,880,len(coarse_ids[-1])]],dtype=np.int32)
def coarse(k,z):
 vv=[np.ascontiguousarray(a,np.float32) for a in [H[k,0],H[k,1],z]]
 out=np.empty(np.sum(coarse_meta[:,2]))
 op(*[a.ctypes.data for a in ([coarse_meta]+vv+coarse_faces+coarse_ids+[out])])
 return np.split(out,[778,1556]),vv,coarse_faces
I=np.eye(585)
