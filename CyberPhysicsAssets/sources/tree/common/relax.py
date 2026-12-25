import ctypes as c, numpy as np,sys,os,time,struct
from pathlib import Path
from pre import raw
from scipy import sparse
from scipy.ndimage import gaussian_filter1d
from scipy.sparse.csgraph import shortest_path
root=Path(__file__).parent
nv=1035
SL=c.CDLL(str(root/'self2.so'));I=c.c_int;D=c.c_void_p
SL.selfcheck.argtypes=[I,I,I,I,D,D,D,D,D,D,c.c_float,D,D,D,D,D,I];SL.selfcheck.restype=None
p=lambda x:x.ctypes.data
def mult(A,x):
 return np.ascontiguousarray((A@x.transpose(1,0,2).reshape(A.shape[1],-1)).reshape(A.shape[0],len(x),-1).transpose(1,0,2))
def spread(A,d,n,reg):
 a=np.concatenate((d,((d*d).sum(-1,keepdims=True)>1.e-7)),axis=2)
 for _ in range(n):a=mult(A,a)
 return np.ascontiguousarray(a[:,:,:3]/(a[:,:,3:]+reg))
class Hand:
 def __init__(self,k,h):
  self.k=k;self.h=h;d=dict(np.load(k+'/aux/top%d.npz'%h));self.S=S=sparse.csr_matrix((d['w'],d['idx'],d['ptr']),shape=(int(d['idx'].size*0+len(d['ptr'])-1),1035));self.f=d['fine'];self.cg=t=d['tri'];self.mat=d['mat']
  e=np.concatenate([t[:,[0,1]],t[:,[1,2]],t[:,[2,0]]])
  mat=sparse.csr_matrix((np.ones(len(e),'f'),e.T),shape=(nv,nv));mat=(mat+mat.T).tocsr();mat.data[:]=1.
  self.A=(sparse.diags(1./np.asarray(mat.sum(1)).ravel())@mat).tocsr()
  self.prox=shortest_path(mat,directed=False,unweighted=True).astype('f')
 def detect(self,x,skin=0):
  S=self.S;d=np.zeros_like(x,order='C');q=np.zeros((len(x),2),'i');x=np.ascontiguousarray(x,'f')
  loc=np.zeros((len(x),nv,1),"f");SL.selfcheck(len(x),nv,S.shape[0],len(self.cg),p(x),p(S.indptr),p(S.indices),p(S.data),p(self.f),p(self.cg),skin,p(d),p(q),None,p(self.prox),p(loc),2)
  return d,q[:,0],loc
 def relax(self,x,nit=22):
  x=x.copy();orig=x.copy();best=x.copy();stats=np.full(len(x),1e9);A=self.A;idx=np.arange(len(x))
  for it in range(nit):
   d,q,loc=self.detect(x[idx]);better=q<stats[idx];best[idx[better]]=x[idx[better]];stats[idx[better]]=q[better]
   if it==0:before=q.copy()
   sel=np.where(q>0)[0];idx=idx[sel]
   if not len(sel):break
   q=q[sel];d=d[sel];loc=loc[sel]
   move=spread(A,d,7 if it<14 else 4,.075)
   move/=np.maximum(.54,np.linalg.norm(move,axis=-1,keepdims=True))
   strength=np.interp(q,[1,8,32,70,140,320],[.26,.45,.90,1.45,2.05,2.45]).astype('f')
   move*=strength[:,None,None]
   if it<4 and len(x)>80:
    v=np.zeros_like(x);v[idx]=move;move=.65*move+.35*gaussian_filter1d(v,.9,axis=0)[idx]
   y=x[idx]+move;mask=np.minimum(1.,.75*loc+.65*mult(A,loc))
   y+=.54*mask*(mult(A,y)-y)
   if it<9:
    v=y-orig[idx];y+=.09*(mult(A,v)-v)
   x[idx]=y
  return best,before,stats.astype('i')
if __name__=='__main__':
 for k in sys.argv[1:]:
  for h in range(2):
   st=time.time();s=Hand(k,h);x0=raw(k,h)
   x,a,b=s.relax(x0)
   delta=np.linalg.norm(x-x0,axis=-1)
   print(k,h,len(a),np.count_nonzero(a),np.count_nonzero(b),b.max(),np.percentile(delta,[90,99,100]),round(time.time()-st,1),flush=True)
   np.savez(k+'/aux/pre%d.npz'%h,x=x,before=a,after=b)

