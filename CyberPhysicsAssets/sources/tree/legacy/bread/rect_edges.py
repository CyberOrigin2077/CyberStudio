"""Extract reliable silhouette contacts only where real bread borders the background.
Run from the capture replay's working directory with roi/ and data/ or pass --root.
Use rect_edges.npz as frame constraints. Inputs are rectified RGB, measured hands, masks and filtered stereo candidates.
"""
from pathlib import Path
import numpy as np, cv2
from scipy.spatial import cKDTree
def measure(f):
 k=f-128
 idx=k%30;block=128+k-idx
 if block not in mask_cache:
  with np.load(root/f'data/05_replay/vision/block31_{block:06d}.npz') as q:
   mask_cache.clear()
   mask_cache[block]=np.unpackbits(q['mask'][:,:2],axis=-1),q['origin'][:,:2]
 mask,orig=mask_cache[block]
 im=cv2.imread(str(roi/('%04d.png'%f)))
 mx,my=camera_fit.raw_map(f)
 seg=np.zeros((400,500),'uint8')
 for h in [0,1]:
  ox,oy=orig[idx,h]
  seg|=cv2.remap(mask[idx,h],mx-np.float32(ox),my-np.float32(oy),cv2.INTER_NEAREST)
 # Local gradient and reliable outermost foreground runs.
 im=cv2.GaussianBlur(im,(3,3),0)
 b,g,r=im.astype(np.int16).transpose(2,0,1)
 fg=((r>=215)&(g>155))|((r-b>40)&(g>74)&(r>144)&(g-b>6))|((r>201)&(r-b>24)&(g>159))
 fg=cv2.morphologyEx(fg.astype(np.uint8),cv2.MORPH_OPEN,np.ones((5,5),np.uint8))
 fg[:6]=0;fg[377:]=0
 ex=np.arange(120,381,8)
 h=camera_fit.proj(f,hand[k].reshape(-1,3))
 wr=camera_fit.proj(f,joints[k,:,0,:])
 tree=cKDTree(h)
 pts=[]
 for side in (1,-1):
  y=np.argmax(fg[::side,ex],axis=0)
  if side<0:y=399-y
  mask0=(y>10)&(y<359)
  y=np.clip(y,10,359)
  colour=np.minimum(1,np.maximum(0.,(r-b-15)/32.))
  colour=cv2.blur(colour.astype('f'),(9,17))
  bright=cv2.blur(r.astype('f'),(7,7))
  inside=cv2.blur(fg.astype('f'),(9,13))
  hands=cv2.dilate(seg,np.ones((7,7),'u1'))
  hands=cv2.blur(hands.astype('f'),(15,21))
  C=colour[y+side*10,ex]
  M=np.maximum(0.,1.-hands[y+side*9,ex]*2.4)
  B=(bright[y+side*6,ex]-bright[y-side*6,ex])
  N=inside[y+side*9,ex]
  dx=tree.query(np.stack([ex,y],axis=1))[0]
  dw=np.linalg.norm(np.stack([ex,y],axis=1)[:,None]-wr[None],axis=-1).min(1)
  dist=np.clip((dx-7)/9,0,1)*np.clip((dw-44)/18,0,1)
  depth=11
  G=cv2.blur((g-b).astype('f'),(7,11))[y+side*depth,ex]
  gval=cv2.blur(g.astype('f'),(7,11))[y+side*depth,ex]
  warm=np.clip((G-7)/26,0.,1.)
  col=np.maximum(warm,.37*np.clip((gval-209.)/35.,0.,1.))
  bg=np.clip((B-8)/32.,0.,1.)*np.clip((N-.48)/.34,0.,1.)
  gl=.40+.60*M
  val=mask0*dist*bg*col*gl
  val[np.abs(ex-250)>103]*=.60
  pts.append(np.stack([ex,y,val,np.full_like(y,side)],1))
 return np.vstack(pts)
if __name__=='__main__':
 import argparse
 from functools import partial
 from multiprocessing import get_context
 ap=argparse.ArgumentParser()
 ap.add_argument('--root',type=Path,default=Path('.'))
 ap.add_argument('--roi',type=Path,default=Path('calibrated'))
 ap.add_argument('--out',type=Path,default=Path('rect_edges.npz'))
 args=ap.parse_args();root=args.root;roi=args.roi
 import sys;sys.path.insert(0,str(root.resolve()))
 import camera_fit;camera_fit.paths()
 cv2.setNumThreads(1)
 mask_cache={}
 a=np.load(root/"baseline.npz");hand=a["hand"];joints=a["joints"]

 frames=np.arange(128,1776)
 with get_context('fork').Pool(6) as pool: data=np.stack(pool.map(measure,frames,chunksize=30))
 coords=data[:,:,1].reshape(len(frames),2,-1);weight=data[:,:,2].reshape(len(frames),2,-1)
 # Require neighbouring x columns to trace a coherent boundary and reject isolated detections.
 ok=weight>.075
 neigh=np.zeros_like(weight)
 for n in [1,2]:
  pair=(np.abs(coords[:,:,n:]-coords[:,:,:-n])<14*n)&ok[:,:,n:]&ok[:,:,:-n]
  neigh[:,:,n:]+=pair;neigh[:,:,:-n]+=pair
 weight*=np.clip(neigh*.60,0,1)
 weight[weight<.12]=0.
 # Reject top/bottom contacts that are too far from every independently
 # reconstructed colour-filtered stereo point. Keep confidence continuous.
 d=np.load(root/'clean.npz');pts=d['p'];o=d['o']
 for k,f in enumerate(frames):
  valid=data[k,:,2]>0
  if not valid.any():continue
  p=pts[o[k]:o[k+1]]
  if len(p)<30:
   data[k,:,2]=0;continue
  nn=cKDTree(camera_fit.proj(f,p)).query(data[k,valid,:2])[0]
  wt=np.clip((29.-nn)/15.,0.,1.)
  data[k,valid,2]*=wt
 # During the near-edge-on turn the left index pad overlaps the crust.
 # Do not trust upper endpoints if they fall on that ambiguous outline.
 data[(frames>=1327)&(frames<=1366),:33,2]=0
 # Retain only adjacent support on the same contour, plus support in
 # at least one of 4 neighbouring frames at a similar ray and height.
 w=data[:,:,2].reshape(-1,2,33);v=w>.11
 y=data[:,:,1].reshape(-1,2,33)
 adj=np.zeros_like(v);tim=np.zeros_like(v)
 for j in [1,2]:
  op=v[:,:,j:]&v[:,:,:-j]&(np.abs(y[:,:,j:]-y[:,:,:-j])<11*j)
  adj[:,:,j:]|=op;adj[:,:,:-j]|=op
  for dlt in [-2,-1,0,1,2]:
   h=slice(max(0,dlt),min(33,33+dlt));u=slice(max(0,-dlt),min(33,33-dlt))
   op=v[j:,:,h]&v[:-j,:,u]&(np.abs(y[j:,:,h]-y[:-j,:,u])<15*j)
   tim[j:,:,h]|=op;tim[:-j,:,u]|=op
 w[~(tim&adj&v)]=0.
 data[:,:,1][data[:,:,2]<=0]=np.nan
 np.savez_compressed(args.out,rows=data,ids=frames)
 print('ray count',np.sum(data[:,:,2]>.15),'frames',np.sum((data[:,:,2]>.15).any(1)))
