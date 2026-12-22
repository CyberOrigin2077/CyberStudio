"""Solve a small number of tightly folded contacts against the moving handle.
Compare valid adjacent poses after registration to the steel, and retain the
smallest feasible local projection. The sleeve and distant joints stay fixed.
"""
from local_repair import *
def pose_relative(y,z0,z1):
 a=z0.mean(0);b=z1.mean(0)
 U,s,V=np.linalg.svd((z0-a).T@(z1-b));R=U@V
 assert np.linalg.det(R)>.999
 return (y-a)@R+b
def propose(g,base,initial,ok,i):
 z=initial[i]
 d,q,l=g.detect(z[None]);e,t=g.tool(z[None],np.array([i]))
 roots=np.flatnonzero((l[0,:,0]>0)|(length(d[0])>0)|(length(e[0])>0))
 assert len(roots)
 dist=g.prox[roots].min(0)
 left=ok[ok<i][-1];right=ok[ok>i][0]
 t0=(i-left)/(right-left)
 refs=[]
 for j in [left,right]:
  refs.append(pose_relative(initial[j],knife[j],knife[i]))
 roll=refs[0]*(1.-t0)+refs[1]*t0
 targets=[]
 for ref in [roll,refs[0],refs[1]]:
  for near,far in [(1,4),(2,7),(3,9),(4,11),(5,14),(7,18),(14,27),(25,38)]:
   weight=np.clip((far-dist)/(far-near),0,1)
   weight=weight*weight*(3-2*weight)
   weight[778:]=0
   targets.append(z+(ref-z)*weight[:,None])
  targets.append(ref.copy())
 return np.array(targets,'f')
def solvebatch(g,x,orig,idx,ok):
 z=np.stack([propose(g,orig,x,ok,i) for i in idx])
 nt=z.shape[1];r=np.repeat(idx,nt);trial=z.reshape(-1,nv,3)
 def evaluate(w,i):
  d,q,l=g.detect(w);_,t=g.tool(w,i);return q+t
 q=evaluate(trial,r)
 cost=length(trial-orig[r]);cost=np.square(cost[:,:778]).sum(axis=1)+3*cost.max(1)**2
 for j,i in enumerate(idx):
  ix=np.flatnonzero((r==i)&(q==0))
  if not len(ix):print('no solution',int(i+24),flush=True);continue
  p=ix[cost[ix].argmin()]
  x[i]=trial[p]
  print('f',int(i+24),'valid',len(ix),'rank',p%nt,'peak',round(float(length(x[i]-orig[i]).max()),3),flush=True)
def run():
 h=1;g=Hand(h);r=original(h);a=np.load(out/'base1.npz');x=a['x'].copy()
 ids=np.flatnonzero(a['score']>0);ok=np.flatnonzero(a['score']==0)
 solvebatch(g,x,r,ids,ok)
 _,q,_=g.detect(x[ids]);_,t=g.tool(x[ids],ids)
 print('remaining',ids[q+t>0]+24,'peak',np.percentile(length(x-r),[50,90,99,99.9,100]),flush=True)
 x[:,778:,1]+=np.load(out/'sleeve1.npy')
 np.save(out/'joint1.npy',x);save(h,x)
if __name__=='__main__':run()

