"""Resolve local foldovers with a minimal blend to the closest valid local posture."""
from local_repair import *
from scipy.ndimage import gaussian_filter1d
def run():
 h=0;g=Hand(h);r=original(h);a=np.load(out/'base0.npz');x=a['x'].copy();ids=np.flatnonzero(a['score']>0)
 raw=x[ids].copy()
 d,q,l=g.detect(raw)
 dist=np.stack([g.prox[np.flatnonzero(ll)].min(0) for ll in l])
 tgt=patch(raw,np.broadcast_to(r[2424-24],raw.shape),dist,1,4.)
 # Search only the unresolved neighbourhoods. Other cage points and other times stay fixed.
 best=np.full(len(ids),np.inf);bestpose=raw.copy();bad=np.ones(len(ids),bool)
 for src in [2424,1441,115]:
  idx=np.flatnonzero(bad)
  if not len(idx):break
  cur=raw[idx];tar=patch(cur,np.broadcast_to(r[src-24],cur.shape),dist[idx],1,4.)
  _,q,_=g.detect(tar)
  ok=q==0;idx=idx[ok];cur=cur[ok];tar=tar[ok]
  if not len(idx):continue
  lo=np.zeros(len(idx),'f');hi=np.ones(len(idx),'f')
  for _ in range(5):
   t=(lo+hi)*.5
   v=cur+(tar-cur)*t[:,None,None]
   _,q,_=g.detect(v)
   lo[q>0]=t[q>0];hi[q==0]=t[q==0]
  v=cur+(tar-cur)*np.minimum(1.,hi+.024)[:,None,None]
  _,q,_=g.detect(v);v[q>0]=tar[q>0]
  bestpose[idx]=v;bad[idx]=False
  print('source',src,'residual',sum(bad),'weights',np.percentile(hi,[0,50,95,100]),flush=True)
 x[ids]=bestpose
 # Resmooth incremental displacements over time wherever the resulting contact remains feasible.
 win=np.arange(ids.min()-4,ids.max()+5);y=x[win]
 for smooth in [1.25,.6]:
  v=r[win]+gaussian_filter1d(y-r[win],smooth,axis=0,mode='nearest')
  _,q,_=g.detect(v)
  y[q==0]=v[q==0]
 x[win]=y
 _,q,_=g.detect(y);_,tools=g.tool(y,win)
 print('remaining',win[q>0]+24,'tool',win[tools>0]+24,'delta',np.percentile(length(x[win]-r[win]),[50,90,95,99,99.9,100]),flush=True)
 x[:,778:,1]+=np.load(out/'sleeve0.npy')
 np.save(out/'joint0.npy',x)
 save(h,x)
if __name__=='__main__':run()

