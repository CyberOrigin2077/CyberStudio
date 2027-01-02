"""Reconstruct a volume constrained free surface from the particle density field, mm."""
from forcing import *
from scipy.ndimage import gaussian_filter as blur, label
import os, multiprocessing as mp
from pathlib import Path
sys.path.insert(0,'deps')
from skimage.measure import marching_cubes
cfg=json.load(open('config.json'));N=cfg['frames'];tgt=cfg['water_ml'];g=np.load('drive.npz')['R'][:,1];xyz=np.memmap('liquid.bin',dtype='f',mode='r',shape=(N,cfg['particles'],3))
h=2.;x=np.arange(-34.,34.01,h);z=np.arange(-10.,188.01,h)
X,Y,Z=[v.astype('f') for v in np.meshgrid(x,x,z,indexing='ij')]
org=np.array([x[0],x[0],z[0]],'f');shape=X.shape
bound=-sdf(X,Y,Z).astype('f')
sigma=3.8/h;correction=blur(np.clip((bound-.4)/1.6,0,1),sigma).clip(.018)
area=(bound>0)
def density(p):
 a=(p-org)/h;b=a.astype(np.int32);t=a-b;d=np.zeros(shape,'f')
 for i in range(8):
  c=np.array([i&1,(i>>1)&1,i>>2]);weight=np.prod(np.where(c,t,1-t),1)
  idx=(b[:,0]+c[0])*shape[1]*shape[2]+(b[:,1]+c[1])*shape[2]+(b[:,2]+c[2])
  d+=np.bincount(idx,weight,minlength=d.size).reshape(shape).astype('f')
 return blur(d,sigma)/correction*(cfg['estimated_envelope_ml']*1000*cfg['initial_fill_fraction']/len(p)/h**3)
def volume(v,f):
 a,b,c=v[f].transpose(1,0,2)
 return np.einsum('ij,ij->',a,np.cross(b,c),dtype='d')/6000
def one(i):
 p=xyz[i];den=density(p)
 # Determine the isovalue using the actual closed triangle volume.
 def iso(q):
  field=np.minimum(bound,(den-q)*11.)
  v,f,_,_=marching_cubes(field,level=0.,method='lewiner',allow_degenerate=True)
  v=v*h+org
  r=np.hypot(v[:,0],v[:,1]);adj=np.minimum(1.,radius(v[:,2])/r.clip(.0001))
  v[:,:2]*=adj[:,None];v[:,2]=np.clip(v[:,2],-4.,bottom(r*adj))
  vol=volume(v,f)
  if vol<0:f=f[:,::-1];vol=-vol
  return vol,v,f
 a,b=.02,1.2;lev=float(np.quantile(den[area],1.-cfg['initial_fill_fraction']))
 last=None;best=1e6
 for j in range(9):
  vol,v,f=iso(lev);err=vol-tgt
  if abs(err)<best:vv,ff,vl,which=v,f,vol,lev;best=abs(err)
  if abs(err)<.06:break
  if err>0:a=lev
  else:b=lev
  slope=-(err-last[1])/(lev-last[0]) if last and abs(lev-last[0])>1e-6 else 36
  nextq=lev+err/max(5.,slope);last=(lev,err);lev=nextq if a<nextq<b else (a+b)/2
 v,f=vv,ff;surface=sdf(*v.T)<-2.2;top=v[surface];ytop=top@g[i];pos=top.mean(0)
 cov=np.cov(top.T);evec=np.linalg.eigh(cov)[1][:,0];evec*=np.sign(evec@g[i])
 worlddelta=np.arccos(np.clip(evec@g[i],-1,1))*180/np.pi
 zaxis=evec@pos/evec[2] if abs(evec[2])>.05 else np.nan
 # Vertex and edge probes on the cavity, and check two incident faces per edge.
 ab=(v[f[:,0]]+v[f[:,1]])*.5
 mx=float(sdf(*v.T).max());edge=float(sdf(*ab.T).max())
 m=(f[:,[0,1,2]].astype('int64')*len(v)+f[:,[1,2,0]]).ravel()
 ok=bool(len(f)==2*len(v)-4)
 np.savez('mesh/%04d.npz'%(116+i),v=(v*.001).astype('f'),f=f.astype('i'))
 return [116+i,vl,which,len(v),len(f),mx,edge,worlddelta,zaxis,len(top),int(ok),np.ptp(ytop),float(sdf(*p.T).max())]
if __name__=='__main__':
 Path('mesh').mkdir(exist_ok=True)
 import csv
 ids=list(range(N)) if len(sys.argv)<2 else [int(f)-116 for f in sys.argv[1:]]
 with mp.Pool(5) as pool,open('surface.csv','w') as file:
  w=csv.writer(file);w.writerow('frame mesh_ml level vertices faces max_wall_mm mid_edge_mm normal_vs_up_deg axis_mm surface_count euler_sphere peak_to_peak_y_mm particle_wall_mm'.split())
  for j,r in enumerate(pool.imap(one,ids,chunksize=3)):
   w.writerow(r)
   if j%48==0 or len(ids)<20:print(r,flush=True);file.flush()

