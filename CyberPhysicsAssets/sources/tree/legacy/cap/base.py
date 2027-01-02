from pathlib import Path
import numpy as np,cv2,yaml,json
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation as Rot
from scipy.ndimage import gaussian_filter1d as gf
cv2.setNumThreads(1)
root=Path('data/03_processed')
g=np.load(root/'joint/global_front.npz')
ids=g['ids']; N=len(ids); offset=int(ids[0]);assert np.array_equal(ids,offset+np.arange(N))
T=g['T_camera_world'];verts=g['vertices_world_mm'];j=g['joints_world_mm'];ts=(g['timestamp_ns']-g['timestamp_ns'][0])/1e9
m=np.load(root/'tactile_front.npz');adc=m['adc'][ids].astype(float);valid=m['valid'][ids]
cal=yaml.safe_load(open('data/05_replay/cal/grace-prod-front-calib.yaml'))
K=np.array([cal['cam'+str(e)]['intrinsics'] for e in (0,1)])
D=np.array([cal['cam'+str(e)]['distortion_coeffs'] for e in (0,1)])
def project(x,i,e=0):
 y=x@T[i,e,:3,:3].T+T[i,e,:3,3]
 r=np.linalg.norm(y[...,:2],axis=-1)
 a=np.arctan2(r,y[...,2]);b=a*a
 q=(a*(1+b*(D[e,0]+b*(D[e,1]+b*(D[e,2]+b*D[e,3])))))/np.maximum(r,1e-11)
 return y[...,:2]*q[...,None]*K[e,:2]+K[e,2:]
def uv(i):return project(j[i],i)
def image(f):
 im=cv2.imread(f'thumb/{f}.jpg')
 return im
def nt(x):return x/np.maximum(np.linalg.norm(x,axis=-1,keepdims=True),1e-9)
def sheet(frames,name='crops',width=420,h=400,ncol=4,draw=None):
 frames=list(frames);a=[]
 for f in frames:
  i=f-offset;im=image(f)
  ctr=uv(i)[:,[4,8,12]].mean(axis=(0,1));x,y=np.rint(ctr-[width/2,h/2]).astype(int);x=max(0,min(x,1920-width));y=max(0,min(y,1200-h))
  if draw:draw(im,i)
  p=im[y:y+h,x:x+width].copy();cv2.putText(p,str(f),(10,27),0,.7,(0,255,255),2);a.append(p)
 while len(a)%ncol:a.append(np.zeros_like(a[0]))
 cv2.imwrite(name+'.jpg',np.vstack([np.hstack(a[i:i+ncol]) for i in range(0,len(a),ncol)]))
if __name__=='__main__': 
 sheet([120,160,200,240,300,360,420,450,480,550,600,710,750,850,970,1080],'crops',420,370)
 print(np.max(np.abs(uv(2)-g['uv'][2,:,0])),np.max(np.abs(uv(2)-g['uv'][2,0,:])))

