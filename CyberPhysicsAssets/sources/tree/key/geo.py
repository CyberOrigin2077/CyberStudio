from rigobs import *
import json,csv
from scipy.spatial import cKDTree
from scipy.ndimage import gaussian_filter1d as gf
def load(k):
 p=Path(k)/'rig';return p,dict(np.load(p/'inputs.npz'))
def table(k):
 p,d=load(k);PC=[]
 for f in sorted((p/'stereo').glob('*.npz')):
  z=np.load(f);a=z['xyz'];b,g,r=z['color'].astype('f').T
  wood=(r>b*1.26)&(r>g*1.14)&(r<210)&(r>47)&(g>21)&(b>15)&(np.abs(a[:,0]-800)<410)&(np.abs(a[:,2]-240)<410)
  PC.append(a[wood][::6])
 v=np.vstack(PC).astype(float);hist,bin_edges=np.histogram(v[:,1],np.arange(680.,1080.,1.));peak=bin_edges[nd.gaussian_filter1d(hist,2).argmax()]+.5
 A=np.c_[np.ones(len(v)),v[:,0]-800,v[:,2]-240];c=np.array([peak,0.,0.]);h=v[:,1]
 for tol in [24,15,11,9.,8.,8.]:
  m=abs(A@c-h)<tol
  c=least_squares(lambda u:A[m]@u-h[m],c,loss='soft_l1',f_scale=2.).x
 n=unit(np.array([-c[1],1,-c[2]]));ex=np.array([-.508,0.,-.861]);ey=unit(np.cross(n,ex));ex=np.cross(ey,n);base=np.stack([ex,ey,n],1);org=np.array([800,c[0],240]);print(k,c,len(v),m.sum(),np.median(abs(A[m]@c-h[m])),flush=True)
 np.savez(p/'plane.npz',org=org,base=base,coef=c,mae=np.median(abs(A[m]@c-h[m])),inliers=m.sum(),n=len(v),captures=len(PC))
class Data:
 def __init__(s,k):
  s.p,d=load(k);d.update(dict(np.load(s.p/'plane.npz')));s.__dict__.update(d)
  s.k=k;s.first=int(s.ids[0]);s.n=len(s.ids);s.nrm=s.base[:,2];s.ps=s.p/'stereo'
  s.jt=s.loc(s.j);s.Vt=s.loc(s.V);s.Ct=s.loc(s.C);s.Bt=s.base.T@s.B
 def loc(s,x):return (x-s.org)@s.base
 def world(s,x):return x@s.base.T+s.org
 def uv(s,i,x,e=0):
  q=(x-s.Ct[i,e])@s.Bt[i]
  return q[...,:2]*F/q[...,2:]+s.center[i,e]
 def ray(s,i,pix,e=0):
  q=(pix-s.center[i,e])/F;return np.concatenate([q,np.ones_like(q[...,:1])],-1)@s.Bt[i].T
 def un(s,i,pix,h=0,e=0):
  ray=s.ray(i,pix,e);c=s.Ct[i,e]
  return c+ray*((h-c[2])/ray[...,2])[...,None]
 def tri(s,i,l,r):
  l,r=map(np.asarray,(l,r));d=l[...,0]-r[...,0]+s.center[i,1,0]-s.center[i,0,0]
  return s.Ct[i,0]+s.ray(i,l)*(F*np.linalg.norm(s.Ct[i,1]-s.Ct[i,0])/d)[...,None]
 def img(s,i):
  fr=cv2.imread(str(s.ps/f'{s.ids[i]}.jpg'));return [fr[:,:W],fr[:,W:]]
 def top(s,i,height=0.,w=620,h=490):
  imgs=s.img(i);corners=np.array([[0,0],[w,0],[w,h],[0,h]],'f')
  xyz=np.c_[corners[:,0]-w/2,h/2-corners[:,1],np.full(4,height)]
  return [cv2.warpPerspective(im,cv2.getPerspectiveTransform(s.uv(i,xyz,e).astype('f'),corners),(w,h)) for e,im in enumerate(imgs)]
 def sheet(s,ids,name='overview2',ncols=4,scale=.42,raw=True,hh=18,draw=None):
  aa=[]
  for f in ids:
   i=f-s.first;im=s.img(i)[0] if raw else s.top(i,hh)[0]
   if draw:draw(i,im)
   im=cv2.resize(im,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA);cv2.putText(im,str(f),(6,23),0,.7,(14,250,255),2,cv2.LINE_AA);aa.append(im)
  while len(aa)%ncols:aa.append(np.zeros_like(aa[0]))
  cv2.imwrite(f'{s.k}/qa/{name}.jpg',np.vstack([np.hstack(aa[i:i+ncols])for i in range(0,len(aa),ncols)]))
if __name__=='__main__':
 for k in sys.argv[1:]:
  s=Data(k);fs=sorted(int(f.stem)for f in s.ps.glob('*.jpg'));sel=np.array(fs)[np.linspace(0,len(fs)-1,12).round().astype(int)]
  s.sheet(sel,raw=False,scale=.65);s.sheet(sel,name='rect',scale=.45)
