from relax import *
from collide import Tree
import json,trimesh
cc=c.CDLL(str(root/'proj.so'));cc.project.argtypes=[D,I,I,D,D,D,c.c_float,D,D];cc.project.restype=None
cc.batchhit.argtypes=[I,I,I,I,I,D,D,D,D,I,D];cc.batchhit.restype=None
def cont(a):return np.ascontiguousarray(a,'f')
def hits(a,t,b=None,u=None,lim=1):
 a=cont(a);n=len(a);q=np.zeros(n,'i');b=cont(b) if b is not None else None
 cc.batchhit(n,len(a[0]),len(b[0]) if b is not None else 1,len(t),len(u) if u is not None else 1,p(a),p(b) if b is not None else None,p(t),p(u) if u is not None else None,lim,p(q));return q
class World:
 def __init__(self,k):
  self.k=k;self.d=d=dict(np.load(k+'/objects.npz'));self.tab=tab=json.load(open(k+'/scene.json'));self.parts=[];self.surfs=[]
  self.pl=pl=tab['support'];self.n=cont(pl['normal']);self.n/=np.linalg.norm(self.n);self.a=cont(pl['point']);self.base=self.a@self.n
  for o in tab['objects']:
   j=o['id'];R=cont(d[j+'_R'].transpose(0,2,1));P=cont(d[j+'_P'])
   assert np.max(abs(R@R.transpose(0,2,1)-np.eye(3)))<.0001
   self.surfs.append((j,cont(d[j+'_v']),np.ascontiguousarray(d[j+'_f'],'i'),P,R))
   if not o.get('hand_collision',True):continue
   g=j+'_guard' if j+'_guard_v' in d else j
   for z in dict.fromkeys([g,j]):
    t=trimesh.Trimesh(d[z+'_v'],d[z+'_f'],process=False)
    chunks=t.split(only_watertight=False)
    for obj in chunks:
     if len(obj.faces)<4:continue
     self.parts.append((z,Tree(obj.vertices,obj.faces),P,R))
 def proj(self,x,ids,gap,which='both'):
  x=cont(x);u=np.zeros_like(x);a=np.zeros(x.shape[:2],'f')
  for j,t,P,R in self.parts:
   if which=='guard' and not j.endswith('_guard') and j+'_guard_v' in self.d:continue
   if which=='real' and j.endswith('_guard'):continue
   r=cont(R[ids]);q=cont(P[ids])
   cc.project(t.h,len(x),x.shape[1],p(x),p(q),p(r),gap,p(u),p(a))
  delta=self.base+gap-x@self.n;u+=np.maximum(0,delta)[...,None]*self.n;a=np.maximum(a,delta)
  return u,a
 def surfaces(self,ids):
  for j,v,f,P,R in self.surfs:yield j,cont((v@R[ids]+P[ids,None])*.001)*1000,f
def solve(k,h,s,w,ids,its=10):
 x=np.load(k+'/aux/pre%d.npz'%h)['x'][ids];x0=raw(k,h)[ids];A=s.A;st=time.time();base=x.copy()
 for it in range(its):
  fine=it>=5;src=mult(s.S,x) if fine else x
  d,a=w.proj(src,ids,.38 if it<5 else .24,'guard' if it<4 else 'both')
  if it in [0,2,5,its-1]:print(k,h,it,'pen',np.round(np.percentile(a.max(1),[10,50,95,100]),2),'count',np.round(np.percentile((a>.02).sum(1),[50,95,100]),1),'shift',np.round(np.percentile(np.linalg.norm(x-x0,axis=-1),[95,99,100]),1),round(time.time()-st,1),flush=True)
  if fine:
   T=s.S.T;d=mult(T,d)/np.maximum(.62,mult(T,cont(a[...,None]>.0001)))
  diff=spread(A,d,14 if it<2 else 6 if it<5 else 3,.055 if it<5 else .12)
  if it<4 and len(ids)>80:diff=.40*gaussian_filter1d(diff,1.1,axis=0)+.60*diff
  x+=diff*(1.32 if it<5 else .92)+d*(.045 if it<5 else .54)
  if it<7:
   dv=x-base;x+=.4*(mult(A,dv)-dv)
 return x
def check(k,h,s,w,ids,x):
 v=mult(s.S,x);a=w.proj(v,ids,0)[1];b=s.detect(x)[1]
 print(k,h,'post',len(ids),'self',np.count_nonzero(b),b.max(),'inside',np.count_nonzero(a.max(1)),a.max(),flush=True)
 for j,vv,f in w.surfaces(ids):
  q=hits(v,s.f,vv,f,5000);print(j,np.count_nonzero(q),q.max(),flush=True)
if __name__=='__main__':
 k=sys.argv[1];w=World(k);N=len(np.load(k+'/camera.npz')['ids']);step=int(sys.argv[2]);ids=np.arange(0,N,step)
 for h in range(2):
  s=Hand(k,h);x=solve(k,h,s,w,ids);check(k,h,s,w,ids,x);np.save(k+'/aux/sample%d.npy'%h,x)

