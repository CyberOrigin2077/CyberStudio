"""Independent exact-triangle final checks. The original torso and instrument motion are unchanged."""
from self_scan import Tree,gethands,P
import sys,numpy as np,json,time,hashlib
from pathlib import Path
O=P/'joint';G=np.load(P.parent/'cache/grid.npz')['tri'];mesh=np.load(P.parent/'cache/pre.npy',mmap_mode='r')
get=[gethands(h,O) for h in (0,1)]
trees=[Tree(*u(0)) for u in get];body=[Tree(mesh[0,i],G[i]) for i in range(22)]
left=np.load(O/'hand0_mm.npy',mmap_mode='r');right=np.load(O/'hand1_mm.npy',mmap_mode='r')
sw=np.unique(np.load(O/'hand0_quads.npy')[1538*12:])
sleeve=Tree(left[0],get[0](0)[1][1538*24:])
stats=np.zeros((3870,3),int);problems=[];tic=time.monotonic()
for i in range(3870):
 stats[i,0]=i+24
 a,b=left[i],right[i]
 if np.all((a.max(0)>=b.min(0))&(b.max(0)>=a.min(0))):
  for j,tree in enumerate(trees):tree.set(*get[j](i))
  stats[i,1]=len(trees[0].hits(trees[1]))
 v=a[sw];bb0,bb1=v.min(0),v.max(0)
 mn=mesh[i].min(1);mx=mesh[i].max(1)
 indexes=np.flatnonzero(((mx>=bb0)&(mn<=bb1)).all(1))
 if len(indexes):
  sleeve.set(a,get[0](i)[1][1538*24:])
  for j in indexes:
   body[j].set(mesh[i,j]);hits=sleeve.hits(body[j])
   if len(hits):
    stats[i,2]+=len(hits)
    problems.append([int(i+24),int(j),int(len(hits))])
 if i%500==0:print('frame',i+24,'elapsed',round(time.monotonic()-tic,1),'issues',np.count_nonzero(stats[:,1:],axis=0),flush=True)
np.savetxt(O/'cross.csv',stats,delimiter=',',fmt='%d',header='frame,left_right,left_sleeve_slices',comments='')
print('complete',np.count_nonzero(stats[:,1:],axis=0),problems[:15],flush=True)
(O/'sleeve_after.json').write_text(json.dumps(problems)+'\n')

