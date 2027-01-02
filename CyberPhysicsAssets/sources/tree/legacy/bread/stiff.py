from subcontact import *
import gap
from scipy.sparse import vstack as stack
var=ct.CDLL('./variation.so');q=var.penalty;q.argtypes=[ct.c_void_p]*4+[ct.c_double,ct.c_double];q.restype=ct.c_double
quad=prox_v2._quads()
Kmat=csr_matrix(np.eye(585)+1.25*L+.13*(L@L))
solid=var.rigidity;solid.argtypes=[ct.c_void_p]*3+[ct.c_double]*2;solid.restype=ct.c_double
def run(k,initial=None):
 base=X[k];z=base.copy() if initial is None else initial.copy()
 depth,vs,fs=sample_depth(k,z)
 def maximum():return max(s.max() for s in depth)
 def coarsem():return max(vv.max() for vv in coarse(k,z)[0])
 def state():return [float(maximum()),float(np.sum([t.sum() for t in depth])),float(np.linalg.norm(z-base,axis=1).max()),float(coarsem())]
 o=state();history=[o];best=z.copy();oldscore=o[0]+o[1]*.001
 As=[];bs=[]
 for step in range(10):
  if maximum() < .34 and coarsem()<.65:break
  c=constraints(k,z,depth,vs,fs,.16)
  e=constraints(k,z,*coarse(k,z),.22,S=I,samples=coarse_ids)
  if c is None and e is None:break
  cf=[cc for cc in [c,e] if cc is not None]
  A,N,b=(np.concatenate(rr) for rr in zip(*cf))
  J=csr_matrix((A[:,:,None]*N[:,None]).reshape(len(A),-1))
  As.append(J);bs.append(b+J@z.ravel()-.155)
  J=stack(As,format='csr')
  b=np.concatenate(bs);jt=J.T.tocsr()
  def loss(u):
   g=u.reshape(-1,3)-base
   grad=Kmat@g
   cost=.5 * np.sum(g*grad)
   cost+=q(u.ctypes.data,grad.ctypes.data,reference.ctypes.data,quad.ctypes.data,.171,28000.)
   cost+=solid(u.ctypes.data,grad.ctypes.data,base.ctypes.data,36.,.70)
   d=np.minimum(J@u-b,0.)
   cost+=85.*(d@d)
   return cost,grad.ravel()+170.*(jt@d)
  result=minimize(loss,z.ravel(),method='L-BFGS-B',jac=True,options={'maxiter':165,'ftol':1.e-11,'gtol':1.e-6,'maxcor':12})
  z=gap._run(result.x.reshape(1,-1,3),H[k:k+1],Fh,reference,-1,.12,1)[0]
  depth,vs,fs=sample_depth(k,z)
  metrics=state();history.append(metrics)
  cost=metrics[0]+metrics[1]*.001+.015*metrics[2]+.55*max(0.,metrics[3]-.5)
  if cost<oldscore:best=z.copy();oldscore=cost
  if (maximum() > o[0]+1.) or (metrics[2]>9.):break
 return best,history

def job(k):
 z,hist=run(k)
 return (k,z,hist)
if __name__=='__main__':
 threshold=float(sys.argv[1]) if len(sys.argv)>1 else .6
 ids=np.flatnonzero(peaks>threshold)
 if len(sys.argv)>2:ids=np.array(list(map(int,sys.argv[2:])))-128
 t0=time.time();print('n cases',len(ids),flush=True)
 Z=X.copy();log={}
 with get_context('fork').Pool(5) as pool:
  for i,(k,z,hist) in enumerate(pool.imap(job,ids)):
   Z[k]=z;log[str(k+128)]=hist
   if len(ids)<=24 or i%20==0:print('run',k+128,np.round(hist,3).tolist(),round(time.time()-t0,2),flush=True)
 ms=prox_v2.measure(Z[ids],H[ids],Fh,reference,threads=4)
 for idx,k in enumerate(ids):
  if len(ids)<=24 or ms['min_ratio'][idx]<.1 or ms['bread_max_mm'][idx]>1.25 or ms['hand_max_mm'][idx]>1.25:
   print('coarse',k+128,*[round(float(ms[aa][idx]),3) for aa in ['min_ratio','volume_ratio','bread_max_mm','hand_max_mm']],flush=True)
 np.savez('probe_e.npz',sim=Z,ix=ids,**ms)
 Path('solver_e.json').write_text(json.dumps(log,indent=2))

