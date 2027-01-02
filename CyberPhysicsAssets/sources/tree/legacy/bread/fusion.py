"""Shared measured hands, gripper sites, stereo rays and two-eye colour samples."""
from model import *
from multiprocessing import get_context
import sys, prox_v2 as contact
from scipy.ndimage import median_filter
from scipy.spatial.distance import cdist
cv2.setNumThreads(1)
vo=np.load('baseline.npz')
hands=vo['hand']
fh=vo['handfaces']
L=CDLL(str(Path('rays.so').resolve()))
L.intersect.argtypes=[c_int,c_int]+[c_void_p]*5;L.intersect.restype=None
def hit(z,k,p,tri=tri):
 x=np.ascontiguousarray(z,dtype=float);p=np.ascontiguousarray(p,dtype=float)
 a=np.zeros((len(p),4))
 L.intersect(len(tri),len(p),x.ctypes.data,tri.ctypes.data,eyes[k].ctypes.data,p.ctypes.data,a.ctypes.data)
 return a
def phase(x):return np.interp(ids,*np.array(x,float).T)
def field(k):
 i=k+128
 b,g,r=cv2.imread('roi/%04d.png'%i).astype('i').transpose(2,0,1)
 mask=(((r>174)&(g>149)&(b>80))|((r-b>35)&(g-b>9)&(r>120)&(g>81))).astype('uint8')
 mask=cv2.morphologyEx(mask,cv2.MORPH_OPEN,np.ones((5,5),'uint8'))
 mask=cv2.morphologyEx(mask,cv2.MORPH_CLOSE,np.ones((17,17),'uint8'))
 dist=cv2.distanceTransform(1-mask,cv2.DIST_L2,5)
 uv=proj(i,G[k,:3]+np.r_[np.zeros((1,3)),np.eye(3)])
 return dist,(uv[1:]-uv[0]).T,np.array(np.gradient(dist),float)[::-1]
def quick(z,step=9):
 scores=ray_score(z,0,step=step,ns=105);fr=scores[:,0]
 print('errors, hits',[(name,np.round(np.nanmean(scores[(fr>=a)&(fr<=b),2:],0),3)) for (name,a,b) in [('all',128,1775),('roll',717,781),('edges',997,1087),('test',1600,1674)]])
imu=np.load('inertial_v2/inertial.npz')
aux=np.load('wrist_v2/aux_views.npz')
assert (aux['front_timestamp_ns'][ids]==vo['times']).all()
imrel=imu['reliability'];motion=imu['motion']
adata=np.load('tactile.npz')
chn=np.where(adata['used'][None]&adata['channel_valid'][ids],np.nan_to_num(adata['channel_response'][ids]),0.)
chn=smooth(median_filter(chn,size=(3,1,1),mode='nearest'),1.)
tip=J1[:,:,[4,8,12,16,20]]
palm=J1[:,:,[5,9,13,17]]
# Approximate palm regions from the diagram in the source viewer. No force or exact taxel positions are assumed.
p0,p1,p2,p3=[palm[:,:,i] for i in range(4)]
pad=np.stack([.6*p0+.4*p1,.7*p1+.3*p2,.60*p2+.4*p3,.68*p3+.32*wrist,.53*p0+.47*wrist,.51*p2+.49*wrist],2)
anchors=np.concatenate([.78*tip+.22*J1[:,:,[3,7,11,15,19]],pad],2)
rgb=np.load('rgb.npz')
grids=rgb['field'];ctr=rgb['center']
def support():
 strict=np.load("wrist_v2/aux_strict.npz")
 r=strict['arch_ratio'][ids]
 return np.nan_to_num(r),np.where(np.isfinite(r),strict['arch_confidence'][ids],0.)
arch,quality=support()
def sample(k,z,e):
 xy=cam.project(k+128,native(z),e)-ctr[k,e]+[250,200]
 u,v=np.floor(xy*.25).astype('i').T
 return grids[k,e][:,v.clip(0,99),u.clip(0,124)].T/255.
