"""Project nonadjacent hand surface intersections and knife contact on the same subdivision cage."""
from pathlib import Path
import numpy as np,ctypes as c,sys,json,time,os
from scipy import sparse
from scipy.ndimage import gaussian_filter1d
P=Path(__file__).resolve().parent
out=P/'joint';out.mkdir(exist_ok=True)
L=c.CDLL(str(P/'compound.so'));I=c.c_int;D=c.c_void_p;F=c.c_float
L.selfcheck.argtypes=[I,I,I,I,D,D,D,D,D,D,F,D,D,D,D,D,I];L.selfcheck.restype=None
L.toolcheck.argtypes=[I,I,I,I,D,D,D,D,D,D,D,D,I,D,D];L.toolcheck.restype=None
n=3870;nv=1034
knife=np.load(P/'knife_mm.npy',mmap_mode='r');props=np.load(P/'props.npz')
kt=np.ascontiguousarray(np.vstack((props['blade'],props['handle'])),dtype='i')
def ptr(a):assert a.flags.c_contiguous and a.dtype in (np.float32,np.int32);return a.ctypes.data
def length(v):return np.sqrt(np.einsum('...i,...i->...',v,v))
def mat(A,x):return np.ascontiguousarray((A@x.transpose(1,0,2).reshape(nv,-1)).reshape(nv,len(x),-1).transpose(1,0,2))
def spread(A,v,steps=6,reg=.08):
 a=np.concatenate((v,(length(v)>.001)[...,None]),axis=2)
 for _ in range(steps):a=.12*a+.88*mat(A,a)
 return np.ascontiguousarray(a[:,:,:3]/(a[:,:,3:]+reg))
def original(h):
 path=P.parent.parent/'veg/guard/project'/f'hand{h}.mdd'
 return np.ascontiguousarray(np.memmap(path,mode='r',dtype='>f4',offset=8+4*n,shape=(n,nv,3)),dtype='f')*1000.
def save(h,x,where=out):
 p=P.parent.parent/'veg/guard/project'/f'hand{h}.mdd'
 with p.open('rb') as fi,(where/f'hand{h}.mdd').open('wb') as fo:
  fo.write(fi.read(8+4*n));fo.write((x*.001).astype('>f4').tobytes())
class Hand:
 def __init__(self,h):
  self.h=h
  z=np.load(P/f'basis{h}.npz')
  self.S=sparse.csr_matrix((z['val'],(z['row'],z['col'])),shape=z['shape'])
  self.t=np.load(P/f'hand{h}_first_tri.npy')
  fc=json.load(open(P.parent.parent/'egg/topology.json'))[str(h)]['faces']
  self.g=np.array(fc[:1538],dtype='i')
  self.prox=np.load(P.parent/'bottle'/f'hops{h}.npy')
  edges=np.asarray([(a,b) for f in fc for a,b in zip(f,f[1:]+f[:1])],dtype='i')
  a=sparse.csr_matrix((np.ones(len(edges),'f'),edges.T),shape=(nv,nv));a=a+a.T;a.data[:]=1
  self.A=(sparse.diags(1./np.asarray(a.sum(1)).ravel())@a).tocsr()
 def args(self,x):
  z=self.S;return [len(x),nv,z.shape[0],len(self.g),ptr(x),ptr(z.indptr),ptr(z.indices),ptr(z.data),ptr(self.t),ptr(self.g)]
 def detect(self,x,skin=0.,mode=2):
  x=np.ascontiguousarray(x);d=np.zeros_like(x);q=np.zeros((len(x),2),'i');local=np.zeros((len(x),nv,1),'f')
  L.selfcheck(*self.args(x),skin,ptr(d),ptr(q),None,ptr(self.prox),ptr(local),mode)
  return d,q[:,0],local
 def tool(self,x,idx):
  x=np.ascontiguousarray(x);z=np.ascontiguousarray(knife[idx]);d=np.zeros_like(x);q=np.zeros(len(x),'i')
  L.toolcheck(*self.args(x),ptr(z),ptr(kt),len(kt),ptr(d),ptr(q))
  return d,q
 def solve(self,ids,x,loops=18):
  st=time.time();idx=np.arange(len(ids))
  x=x.copy();ref=x.copy();a=self.A;best=x.copy();bscore=np.full(len(ids),1.e8)
  for it in range(loops):
   z=x[idx]
   # Safety envelope is used only in a final pass. Avoid treating neighbours sharing a vertex as contacts.
   d,count,local=self.detect(z)
   e,tools=self.tool(z,ids[idx])
   score=count+tools*1.4
   improve=score<bscore[idx]
   best[idx[improve]]=z[improve];bscore[idx[improve]]=score[improve]
   sel=np.flatnonzero(score>0);idx=idx[sel]
   print(self.h,'round',it,'left',len(idx),'self',np.count_nonzero(count),'tool',np.count_nonzero(tools),'peak',int(score.max()),'elapsed',round(time.time()-st,1),flush=True)
   if not len(idx):break
   d=d[sel];e=e[sel];count=count[sel];local=local[sel];z=z[sel]
   # Spread separating impulses along the surface graph, never through free space.
   v=spread(a,d,5 if it<8 else 3,.075)
   v/=np.maximum(.62,length(v)[...,None])
   amp=np.select([count>360,count>175,count>80,count>18],[1.75,1.22,.82,.43],.224).astype('f')
   v*=amp[:,None,None]
   if it<4 and len(ids)>100:
    tmp=np.zeros_like(x);tmp[idx]=v
    v=.76*v+.24*gaussian_filter1d(tmp,.77,axis=0,mode='nearest')[idx]
   y=z+v
   mask=np.minimum(1.,.80*local+.50*mat(a,local))
   y+=.51*mask*(mat(a,y)-y)
   if it<6:
    d0=y-ref[idx];y+=.042*(mat(a,d0)-d0)
   if np.any(e):
    move=1.12*e+.36*mat(a,e)
    y+=move
   y[:,778:]=ref[idx,778:]
   x[idx]=y
  return best,bscore
def run(h,trial):
 g=Hand(h);ref=original(h)
 if trial:
  ids=np.unique(np.r_[np.arange(1,n,39),[174,228,1231,1726,3154,3680]])
 else:ids=np.arange(n)
 result,score=g.solve(ids,ref[ids])
 delta=length(result-ref[ids]);print('stats',h,'bad',int((score>0).sum()),'peak',score.max(),'motion',np.percentile(delta,[50,90,95,99,99.9,100]),flush=True)
 tag='sample' if trial else 'base'
 np.savez(out/f'{tag}{h}.npz',x=result,ids=ids,score=score)
 if not trial:save(h,result)
if __name__=='__main__':
 for h in (0,1):run(h,'--test' in sys.argv)

