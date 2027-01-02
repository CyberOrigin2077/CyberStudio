from pathlib import Path
import numpy as np,cv2,os
from scipy.spatial import cKDTree
import camera_bread as cam
from scipy.ndimage import gaussian_filter1d
root=cam.ROOT
F=np.load(cam.front_file)
J=F['joints_world_mm'];uv=F['uv'];F0=128;N=len(J)
C=uv[:,:,0].mean(axis=(1,2)).astype(int)
M=np.array([[0,0,-1],[-1,0,0],[0,1,0]],float);O=np.array([120.,870.,775.])
def world(p):return (p-O)@M.T
def native(p):return p@M+O
def proj(i,p):return cam.project(i,native(p))-C[i]+[250,200]
j=world(J)
if cam.archived:
 # Stored baseline hands already use the solver coordinates. The untracked prefix is invalid.
 h=np.load(Path(__file__).resolve().parent/'baseline.npz')['hand']
 v=np.full((N,)+h.shape[1:],np.nan)
 v[F0:]=h
 V=native(v)
else:
 V=F['vertices_world_mm']
 v=world(V)
if __name__=='__main__':
 points=[]; offsets=[0]; stats=[]
 picks=[128,180,240,330,420,525,650,750,860,950,1060,1150,1240,1350,1408,1420,1460,1505,1551,1561,1572,1587,1620,1658,1680,1700,1750,1775]
 pictures=[]
 for i in range(F0,N):
  pp=cam.cloud(i);p=world(pp);q=cam.project(i,pp)-C[i]+[250,200];u,w=q.round().astype(int).T
  im=cv2.imread('roi/%04d.png'%i)
  b,g,r=cv2.GaussianBlur(im,(5,5),0)[w.clip(0,399),u.clip(0,499)].astype(float).T
  if (i-128)%30==0:
   blk=np.load(root/f'05_replay/vision/block31_{i:06d}.npz');mask=np.unpackbits(blk['mask'][:,:2],axis=-1);orig=blk['origin'][:,:2];assert blk['frame'][0]==i
  hidx=(i-128)%30;hand=np.zeros(len(p),bool)
  for h in [0,1]:
   su,sw=(np.stack((u,w),1)+C[i]-[250,200]-orig[hidx,h]).T
   hand|=(su>=0)&(su<320)&(sw>=0)&(sw<320)&(cv2.dilate(mask[hidx,h],np.ones((7,7),np.uint8))[sw.clip(0,319),su.clip(0,319)]!=0)
  dw=np.linalg.norm(p[:,None]-j[i,None,:,0],axis=-1).min(1)
  nn=cKDTree(v[i].reshape(-1,3)).query(p)[0];mid=j[i,:,[3,4,6,10,14,18]].mean(axis=(0,1))
  rgb=(r-b>22)&(r-g>=-6)&(g-b>7)&(r>117)&(g>85)&(dw>49)&((~hand)|((r-b>33)&(nn>13)&(abs(p[:,0]-mid[0])<50)))
  good=(np.linalg.norm(p-mid,axis=1)<125)&(nn>9.5)&rgb&(u>=0)&(u<500)&(w>=0)&(w<400)
  pts=p[good];pts=pts[cKDTree(pts).query(pts,k=5)[0][:,-1]<13] if len(pts) else pts
  points.extend(pts);offsets.append(len(points))
  if i in picks:
   for xx,yy in proj(i,pts).astype(int):cv2.circle(im,(xx,yy),1,(0,100,240),-1)
   cv2.putText(im,str(i),(14,35),0,1,(0,255,200),2)
   pictures.append(cv2.resize(im,(375,300)))
   print(i,len(pts),'p10 p50 p90',np.percentile(pts,[10,50,90],axis=0).astype(int).tolist() if len(pts)>0 else '-','thumbs', np.round(j[i,:,4]).astype(int).tolist(),'middle',j[i,:,9].astype(int).tolist(),flush=True)
 pts=np.array(points,'f');off=np.array(offsets,int)
 np.savez_compressed('clean.npz',p=pts,o=off)
 print('point counts',len(pts),np.percentile(np.diff(off),[0,1,10,25,50,95,100]))
 cv2.imwrite('masks3.jpg',np.vstack([np.hstack(pictures[i:i+4]) for i in range(0,len(pictures),4)]))
