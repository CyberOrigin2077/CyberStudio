from contact import *
import multiprocessing as mp
from scipy.spatial.transform import Slerp
import functools
X,Y,R0,H0,H1=96.25,60.75,37.5,51.5,10.2
def rounded(a,b,r,h=0,n=8,m=5):
 ps=[]
 for j in range(4):
  t=(j+np.arange(n+1)/n)*np.pi/2
  T=(j+.5)*np.pi/2;off=np.sign([np.cos(T),np.sin(T)])*np.array([a-r,b-r])
  ps.append(np.c_[np.cos(t),np.sin(t)]*r+off)
 return np.c_[np.vstack([np.vstack([p,np.linspace(p[-1],ps[(j+1)%4][0],m+2)[1:-1]]) for j,p in enumerate(ps)]),np.full((n+1+m)*4,h)]
def border(inset,z,corner=None,n=8,m=5):
 return rounded(X-inset,Y-inset,corner if corner is not None else max(3,R0-inset*.55),z,n,m)
def vessel(lid=False,guard=False):
 if lid:
  prof=[(2,0),(.65,.54),(0,1.5),(.23,2.2),(1,2.7),(4.25,2.7),(5.5,3.25),(7.,7.1),(8.1,8.5),(10.6,9.4),(12,10.0),(14.7,H1),(16,9.3),(18.3,6.3),(20.2,5.85),(23.6,5.7)]
  if not guard:prof+=[(23.6,4.15),(20.0,4.15),(17.75,4.8),(15.,8.),(13.5,8.45),(11.,7.85),(8.65,6.4),(7.,2.25),(5.4,.6),(4.,.0)]
  else:prof=prof[:-4]
  if not guard:prof=prof[1:]+prof[:1]
 else:
  prof=[(36,-H0+1.4),(33,-H0+1.4),(31.2,-H0+.42),(29.5,-H0),(23.,-H0),(19.8,-H0+.8),(16,-H0+2.3),(13.7,-H0+5.6),(12.7,-H0+8.2),(7.,-7.),(6.,-4.6),(4.6,-3.6),(2.1,-3.4),(.65,-3.),(.0,-2.1),(.3,-.8),(1.1,-.24),(3.1,0)]
  if not guard:prof+=[(5.1,-.2),(6.8,-1.1),(8.2,-3),(9.,-6),(14.95,-H0+8.9),(16.,-H0+6.5),(18.7,-H0+4.1),(21.,-H0+3.),(25,-H0+2.25),(29,-H0+2.25),(32.5,-H0+3.7),(35,-H0+3.7)]
 if lid and not guard:
  # Start on the elevated public face and finish on the recessed underside. Both caps are planar.
  prof=[(23.6,5.7),(20.2,5.85),(18.3,6.3),(16,9.3),(14.7,H1),(12,10.0),(10.6,9.4),(8.1,8.5),(7.,7.1),(5.5,3.25),(4.25,2.7),(1,2.7),(.23,2.2),(0,1.5),(.65,.54),(2,0),(4.,0),(5.4,.6),(7.,2.25),(8.65,6.4),(11.,7.85),(13.5,8.45),(15.,8.),(17.75,4.8),(20,4.15),(23.6,4.15)]
 if lid and guard:prof=[(1.5,0),(0,1.6),(5,3.25),(8.3,8.7),(12,H1)]
 out=loft([border(d,z)for d,z in prof])
 assert not len(Tree(*out[:2]).hits(n=1)),(lid,guard)
 return out
def project(s,i,row):
 # Stabilized crop x/y, optical distance in mm (negative means constrained to table height), ZYX camera Euler angles, then table mode.
 u,v,d,y,p,r,t=row
 pixel=np.array([u,v])/.345+[60,80];Q=s.Bt[i]@np.diag([1,-1,-1])
 rot=Rotation.from_euler('ZYX',[y,p,r],degrees=True).as_matrix()
 if t==1:return s.un(i,pixel,d),rot
 if t==2:return s.un(i,pixel,d),Q@rot
 return s.Ct[i,0]+s.ray(i,pixel)*d,Q@rot
def seeds(s,rows):
 r=np.array(rows,float);ff=r[:,0].astype(int);idx=ff-s.first
 pp,rr=zip(*(project(s,i,a[1:])for i,a in zip(idx,r)))
 fs=np.clip(s.ids,ff.min(),ff.max())
 P=Pchip(ff,np.array(pp),axis=0)(fs);R=Slerp(ff,Rotation.from_matrix(np.array(rr)))(fs).as_matrix()
 return P,R
def edges(s,i):
 out=[]
 for im in s.img(i):
  a=cv2.GaussianBlur(cv2.cvtColor(im,cv2.COLOR_BGR2GRAY),(5,5),1.45)
  can=cv2.Canny(a,23,58);out.append(cv2.distanceTransform(255-can,cv2.DIST_L2,5))
 return out
rim=border(0,0,n=5,m=13)
bottom=border(20,-H0,n=4,m=7)
face=border(16,9,n=4,m=10)
def fitcore(s,i,E,P,R,which,locked=None):
 pts=np.vstack([rim if which!='both' else rim+[0,0,1],face if which!='base' else bottom])
 weights=np.r_[np.ones(len(rim)),np.full(len(pts)-len(rim),.61 if which=='base' else .85)]
 def split(z):
  if locked is not None:return P+np.r_[z[:2],0],Rotation.from_rotvec([0,0,z[2]/68]).as_matrix()@R
  return P+z[:3],Rotation.from_rotvec(z[3:]/68).as_matrix()@R
 def res(z,cap,reg):
  p,r=split(z);q=pts@r.T+p;d=[]
  for e in [0,1]:
   uv=s.uv(i,q,e);m=nd.map_coordinates(E[e],uv.T[::-1],order=1,mode='nearest',output='d');d.append(weights*m/(1+(m/cap)**2)**.5)
  pen=max(0.,.1-float(q[:,2].min()))
  return np.r_[d[0],d[1],z*reg,pen*3.]
 z=np.zeros(3 if locked is not None else 6)
 for cap,reg in [(18,1.45),(7,.62),(3.0,.38)]:z=least_squares(lambda v:res(v,cap,reg),z,max_nfev=13,diff_step=1.e-5).x
 p,r=split(z)
 return np.r_[p,r.ravel(),np.median(res(z,999,0.)[:len(rim)]),z[:2]]
def smooth(P,R,sigma=1.4):
 A=gf(P,sigma,axis=0);M=gf(R,sigma,axis=0);U,_,V=np.linalg.svd(M);return A,U@V
def floor(P,R,m,tol=.1,force=False):
 c=clearance(m[0],P,R);P[:,2]+=tol-c if force else np.maximum(tol-c,0.)
def collide(P1,R1,m1,P2,R2,m2,which='lid',tol=.18):
 # Half-space separation of full surfaces. For a scoop use support axes of the head and of the load.
 x=m1[0];y=m2[0];n=len(P1)
 corr=np.zeros((n,3));gap=np.zeros(n)
 for i in range(n):
  a=R1[i];b=R2[i];D=np.vstack((a.T,b.T,unit(np.cross(a.T[:,None],b.T).reshape(-1,3))))
  D=D[norm(D)>.98];D=np.vstack((D,-D));q=x@a.T;w=y@b.T
  d=(P2[i]-P1[i])@D.T+(w@D.T).min(0)-(q@D.T).max(0)
  if which=='lid':
   # Keep the open lid above the wooden work surface. Tangential constraints can separate the bodies when both rest.
   allow=(D[:,2]*np.maximum(0,tol-d)+P2[i,2]+w[:,2].min()>=.095)
  else:allow=(D[:,2]*np.maximum(0,tol-d)+P2[i,2]+w[:,2].min()>=.095)
  j=np.argmax(np.where(allow,d,-1.e6));gap[i]=d[j];corr[i]=D[j]*max(0,tol-d[j])
 return corr,gap
def verify(s,obj):
 from itertools import combinations
 trs=[Tree(d['v'],d['f'])for _,d in obj.values()];bad=[]
 for i in range(s.n):
  for j,(_,d)in enumerate(obj.values()):trs[j].set(d['v']@d['R'][i].T+d['P'][i])
  for a,b in combinations(range(len(trs)),2):
   if len(trs[a].hits(trs[b],n=1)):bad.append([int(s.ids[i]),a,b])
 print('triangle contact failures',len(bad),bad[:20],flush=True)
 assert not bad
def lunchparams(s,rec):
 for k,v in [('long_span',2*X),('short_span',2*Y)]:rec('container',k,v*.001,'m','fit','Rounded-rectangle extents estimated from the rectified bright outer rim on the support at spatula F365 and F699. Both captures use a visually matching box.','spatula/rig/dimensions.json')
 rec('container','corner_radius',R0*.001,'m','prior','Nominal local corner geometry. A whole-arc fit near 54 mm also captures curved end walls.','spatula/rig/dimensions.json')
 rec('container','rim_elevation',H0*.001,'m','fit','Table-referenced stereo height of closed panel minus an assumed 5.7 mm raised panel.','spatula/rig/dimensions.json')
 rec('container','wall_thickness',.0021,'m','prior','Nominal molded profile, variable at the rim and recessed base. The true thickness is not resolved.',confidence='low')
 rec('lid','ridge_height',H1*.001,'m','prior','Stepped cover profile from the visible raised band. Ridge height is approximate.',confidence='low')
 rec('solver','support_margin',.0001,'m','numerical','Table minimum signed separation.')
 rec('solver','body_margin',.00018,'m','numerical','Minimum object separation used by the half-space contact projection.')
mats=[mat('Wheat fiber  |  satin ivory',[.76,.583,.448],.0,.59)]
lidmats=[mat('Wheat fiber  |  pearl ridge',[.88,.712,.564],.0,.49)]
if __name__=='__main__':
 for b in [0,1]:
  for c in [0,1]:print([x.shape for x in vessel(b,c)])

