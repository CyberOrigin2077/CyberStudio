"""Shape preserving polish of occluded contact patches. No image-space operations."""
from self import *
def polish(h,frames):
 s=Self(h);adj=adja(h);raw=read(h,'../../fluid/project')
 recorded=np.load(R/'cap/data/03_processed/joint/global_front.npz')['vertices_world_mm'][:,h]
 x=read(h,'last');ii=np.array(frames)-116;v=x[ii].copy();r=raw[ii].copy()
 r[:,:778]=((recorded[ii]-C[ii,None,:])@M[ii]).astype('f')
 d0=norm(v-r);weights=(d0>3.)[...,None].astype('f')
 for _ in range(2):weights=np.minimum(1.,weights+5*mult(adj,weights))
 weights=np.minimum(1.,2*smooth(adj,weights,5))
 a,b=adj.nonzero();sel=(a<778)&(b<778);a=a[sel];b=b[sel]
 G=sparse.csr_matrix((np.ones(len(a),'f'),(a,np.arange(len(a)))),shape=(nv,len(a)))
 G=sparse.diags(1./np.maximum(1,np.asarray(G.sum(1)).ravel()))@G
 regular=np.median(norm(recorded[::11,a]-recorded[::11,b]),0).clip(1.5,28.)
 target=.55*regular+.45*norm(r[:,a]-r[:,b])
 def strain(y):
  e=y[:,a]-y[:,b];length=norm(e).clip(.01)
  d=e*(target/length-1.)[...,None]
  dr=np.ascontiguousarray((G@d.transpose(1,0,2).reshape(len(a),-1)).reshape(nv,len(y),3).transpose(1,0,2))
  en=np.mean((length-target)**2,axis=1)
  return dr,en
 def project(y):
  for _ in range(5):
   S=s.S;d=np.zeros_like(y);q=np.zeros((len(y),2),'f');le=lift[ii]
   L.fine(len(y),nv,S.shape[0],len(s.f),p(y),p(le),p(S.indptr),p(S.indices),p(S.data),p(s.f),.103,p(d),p(q))
   if q[:,0].max()<.0008:break
   y+=1.24*d+.25*mult(adj,d)
  return y,q[:,0]
 def loss(y):
  dr,en=strain(y);dp=y-r
  en=en+.30*np.mean(norm(dp-mult(adj,dp))**2,axis=1)+.012*np.mean(norm(y-v)**2,axis=1)
  return dr,en
 def local(y,d,q):
  patch=s.local;shift=spread(adj,d,4,.135)
  y+=shift/np.maximum(.68,norm(shift)[...,None])*np.clip((q*.011+.38)[:,None,None],.24,2.)
  y+=.60*np.minimum(1.,.78*patch+.55*mult(adj,patch))*(mult(adj,y)-y)
  return y
 y=v.copy();_,start=loss(y);best=y.copy();score=start.copy();epoch=np.zeros(len(v),'i')
 for j in range(32):
  if j<25:
   du=y-r;dr,er=loss(y)
   y+=weights*(.32*(mult(adj,du)-du)+.66*dr+.023*(v-y))
  y,p0=project(y)
  d,q=s.detect(y,mode=2)
  _,en=loss(y);improve=(q==0)&(en<score)&(p0<.035)
  best[improve]=y[improve];score[improve]=en[improve];epoch[improve]=j+1
  y=local(y,d,q)
 print('shape',h,'frame  epoch  reference_energy   new_energy    peak_step    tracking_peak',flush=True)
 print(np.c_[frames,epoch,start,score,norm(best-v).max(1),norm(best-r).max(1)].round(3),flush=True)
 src=O/'last'/f'hand{h}.mdd';world=np.fromfile(src,dtype='>f4',offset=8+4*N).reshape(N,nv,3)
 world[ii]+=(best-v)@M[ii].transpose(0,2,1)*.001
 out=O/'polish';out.mkdir(exist_ok=True)
 with open(out/f'hand{h}.mdd','wb') as f:f.write(open(src,'rb').read(8+N*4));f.write(world.tobytes())
if __name__=='__main__':
 polish(0,[587,588,589])
 polish(1,[174,175,176,188,189,190,191,235,327,328,380,386,784,785,786])
