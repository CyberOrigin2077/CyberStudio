from pathlib import Path
import struct
import numpy as np
from scipy.ndimage import gaussian_filter1d as gf
from collections import Counter
import sys
D=np.load(sys.argv[1] if len(sys.argv)>1 else 'rollout.npz')
ids=D['ids']
hands=D if 'hand' in D else np.load('baseline.npz')
assert np.array_equal(ids,hands['ids'])
j=hands['joints'];fv=hands['handfaces'];v=hands['hand']
out=Path('project');out.mkdir(exist_ok=True)
def mdd(name,vertices):
 assert len(vertices)==len(ids) and np.isfinite(vertices).all()
 with open(out/(name+'.mdd'),'wb') as f:
  f.write(struct.pack('>ii',len(vertices),vertices.shape[1]));f.write((np.arange(len(vertices))*.033216).astype('>f4').tobytes()); f.write((vertices*.01).astype('>f4').tobytes())
def unit(a):return a/np.maximum(np.linalg.norm(a,axis=-1,keepdims=True),.00001)
def make_hand(h):
 # The 778 original vertices are untouched. Additional rings close the open wrist and extend the sleeve.
 ff=fv[h].tolist();cc=Counter(tuple(sorted((a,b))) for t in ff for a,b in zip(t,t[1:]+t[:1]))
 edges={a:b for t in ff for a,b in zip(t,t[1:]+t[:1]) if cc[tuple(sorted((a,b)))]==1}
 k=min(edges);ring=[k]
 for i in range(15):ring.append(edges[ring[-1]])
 assert edges[ring[-1]]==ring[0]
 p=v[:,h,ring];mid=p.mean(1);end=mid-j[:,h,[5,9,13,17]].mean(1)
 ax=unit(.42*unit(end)+.58*np.array([(-1 if h==0 else 1)*.21,-1,-.20]))
 off=p-mid[:,None];coords=[v[:,h]];mat=[0]*len(ff);n=778
 for distance,scale,mt in [(2,1.,0),(13,.965,0),(17,.99,0),(19,1.075,1),(20,1.1,1),(22,1.1,2),(24,1.1,2),(25,1.1,1),(40,1.12,1),(43,1.14,1),(46,1.19,1),(52,1.28,1),(85,1.32,1),(155,1.42,1),(275,1.48,1)]:
  proj=off-ax[:,None]*np.sum(off*ax[:,None],-1,keepdims=True)
  mul=min(1,distance/38)
  sm=off*(1-mul)+unit(proj)*np.linalg.norm(off,axis=-1).mean(-1)[:,None,None]*mul
  q=mid[:,None]+distance*ax[:,None]+sm*scale
  coords.append(q)
  for i in range(16):
   i2=(i+1)%16;ff.append([ring[i2],ring[i],n+i,n+i2]);mat.append(mt)
  ring=list(range(n,n+16));n+=16
 ff.append(ring[::-1]);mat.append(1)
 X=np.concatenate(coords,1)
 mdd('hand_%s'%h,X)
 return X[0],ff,mat
import json
data={}
for h in range(2):
 co,fa,ma=make_hand(h);data['hand_%s'%h]=dict(x=(co*.01).tolist(),faces=fa,mats=ma)
X=D['sim'];mdd('loaf',X)
r=D['rest'].copy()
# Recipe coordinates reflect the uncompressed grid and stay attached to nodes.
r[:,0]=np.tile(np.linspace(-75,75,15),13*3)
r[:,1]=np.tile(np.repeat(np.linspace(-60,60,13),15),3)
r[:,2]=np.repeat([-11,0,11],15*13)
data['loaf']=dict(x=(X[0]*.01).tolist(),faces=D['faces'].tolist(),rest=r.tolist())
from camera_fit import matrices
co,lens=matrices(ids,v)
data['lens']=lens;data['camera']=co.tolist();data['frames']=ids.tolist();json.dump(data,open('scene.json','w'))
