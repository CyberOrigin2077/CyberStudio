"""Fit only folded local neighbourhoods to their own recorded valid configurations."""
from solver import *
from self_scan import Tree,gethands
def rotate_to(X,Y,w):
 a=np.sum(X*w[...,None],1,keepdims=True)/w.sum(1,keepdims=True)[...,None]
 b=np.sum(Y*w[...,None],1,keepdims=True)/w.sum(1,keepdims=True)[...,None]
 xx=X-a;yy=Y-b
 U,s,V=np.linalg.svd(np.swapaxes(xx*w[...,None],1,2)@yy)
 r=U@V
 neg=np.linalg.det(r)<0;U[neg,:,-1]*=-1
 return xx@(U@V)+b
def patch(x0,template,dist,inner=1,outer=5):
 w=np.exp(-.5*(dist/(outer*.72))**2).astype('f')
 near=np.clip((outer-dist)/(outer-inner),0.,1.)
 near=near*near*(3.-2.*near)
 return x0+(rotate_to(template,x0,w)-x0)*near[...,None]
def test(h):
 m=Hand(h);r=original(h);s=np.load(out/f'sample{h}.npz');js=np.flatnonzero(s['score']>0)
 x=s['x'][js];ids=s['ids'][js]
 d,q,l=m.detect(x)
 dist=np.stack([m.prox[np.flatnonzero(ll)].min(0) for ll in l])
 print('baseline',ids+24,q)
 for f in ([24,115,236,981,1441,2424,2525,3732] if h==0 else [24,110,239,3859]):
  for radius in (4,7):
   y=patch(x,np.broadcast_to(r[f-24],x.shape),dist,1,radius)
   _,q,l=m.detect(y);e,t=m.tool(y,ids)
   print(f,radius,'S',q,'T',t,'D',np.round(length(y-x).max(1),1),flush=True)
if __name__=='__main__':test(0);test(1)

