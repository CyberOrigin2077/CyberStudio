"""Resolve residual crossings introduced by Blender's actual choice of quad diagonals."""
from solver import *
from self_scan import Tree,gethands
from rightpatch import pose_relative
import shutil
def run(h,trial):
 a=np.loadtxt(out/f'check{h}.csv',skiprows=1,delimiter=',').astype(int)
 if not trial:assert np.all(a[:,0]==np.arange(24,3894))
 idx=np.flatnonzero(a[:,1:].any(1));g=Hand(h);read=gethands(h,out)
 path=out/f'hand{h}.mdd';kwargs=dict(dtype='>f4',offset=8+n*4,shape=(n,nv,3))
 x=np.memmap(path,mode='r',**kwargs).astype('f')*1000
 board=Tree(props['board_points_mm'],props['board_tri']);failed=[]
 for i in idx:
  v,t=read(i);hand=Tree(v,t);trg=Tree(knife[i],kt)
  selfpairs=hand.hits();toolpairs=hand.hits(trg);bp=hand.hits(board);ctrl=x[i].copy()
  hits=np.unique(np.r_[selfpairs.ravel(),toolpairs[:,0],bp[:,0]])
  roots=np.unique(g.g[hits[hits<1538*24]//24])
  if not len(roots):roots=np.unique(g.S[np.unique(t[hits])].indices)
  dist=g.prox[roots].min(0)
  smooth=(g.A@ctrl-ctrl)*np.exp(-.5*(dist/1.15)**2)[:,None]
  cand=[ctrl+smooth*amp for amp in (.012,.04,.11,.23,.4,.62,.91)]
  for pairs,obs,faces in ((toolpairs,knife[i],kt),(bp,props['board_points_mm'],props['board_tri'])):
   if not len(pairs):continue
   tri=obs[faces[pairs[:,1]]];normal=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]);normal/=np.maximum(.00001,length(normal)[:,None])
   n0=normal.mean(axis=0);n0/=max(np.linalg.norm(n0),1.e-6)
   for move in (.04,.11,.20,.4,.85,1.6,3.2,6.4,10.4):
    cand.append(ctrl+np.exp(-.5*(dist/2.)**2)[:,None]*n0*move)
  for dt in (-1,1,-2,2,-4,4,-8,8):
   j=i+dt
   if not 0<=j<n:continue
   for raw in (x[j],pose_relative(x[j],knife[j],knife[i])):
    for radius in (3.,5.,8.):
     w=np.clip(1.-np.maximum(0.,dist-1.)/radius,0,1);w=w*w*(3.-2.*w)
     cand.append(ctrl+w[:,None]*(raw-ctrl))
  for y in cand:
   y=np.ascontiguousarray(y,dtype='f');hand.set(v+g.S@(y-ctrl))
   if all(not len(hand.hits(z,n=1)) for z in [None,board,trg]):
    print('patch',h,i+24,a[i,1:].tolist(),float(length(y-ctrl).max()),flush=True);x[i]=y;break
  else:failed.append(int(i+24))
 print('total',h,len(idx),'unresolved',failed,flush=True)
 if trial or failed:return
 np.save(out/f'patch{h}.npy',idx)
 if not len(idx):return
 work=out/f'hand{h}.patch.mdd';shutil.copyfile(path,work)
 m=np.memmap(work,mode='r+',**kwargs);m[idx]=x[idx]*.001;m.flush();del m
 os.replace(work,path)
if __name__=='__main__':run(int(sys.argv[1]),'--test' in sys.argv)

