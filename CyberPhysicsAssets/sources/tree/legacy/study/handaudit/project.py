"""Local nonpenetration projection against evaluated blade, handle, board, and the other hand.
Compute corrections in millimetres, pull them back to control points through OpenSubdiv.
Uses the original cached frame as the reference in every iteration. No .blend is overwritten.
"""
import bpy,numpy as np,os,sys,time,json,csv,struct,shutil
from pathlib import Path
from mathutils.bvhtree import BVHTree
P=Path(__file__).resolve().parent
n=3870;lo=24
trial=os.environ.get('TRIAL','')=='1'
dst=P/'trial' if trial else P
dst.mkdir(exist_ok=True)
source=P.parent/'project'
def norm(x):return np.linalg.norm(x,axis=-1)
def tree(v,t):
 return BVHTree.FromPolygons((v*.001).tolist(),t.tolist(),all_triangles=True,epsilon=0.0)
def unit(a):return a/np.maximum(norm(a)[...,None],1.e-9)
def mm(h,file):return np.memmap(file/f'hand{h}.mdd',mode='r+' if file!=source else 'r',dtype='>f4',offset=8+n*4,shape=(n,1034,3))
def triangles(h,i):
 q=Q[h];d=np.unpackbits(D[h][i])[:len(q)].astype(bool)
 t=q.copy();t[d]=np.roll(t[d],-1,axis=1)
 return np.stack((t[:,[0,1,2]],t[:,[0,2,3]]),axis=1).reshape(-1,3)
def deform(h,d):
 w,col,start=B[h]
 return np.add.reduceat(w[:,None]*d[col],start,axis=0)
B=[];Q=[];D=[];V=[];C=[];out=[]
for h in (0,1):
 z=np.load(P/f'basis{h}.npz')
 B.append((z['val'],z['col'],np.flatnonzero(np.diff(z['row'],prepend=-1))))
 Q.append(np.load(P/f'hand{h}_quads.npy'))
 D.append(np.load(P/f'hand{h}_diag.npy',mmap_mode='r'))
 V.append(np.load(P/f'hand{h}_mm.npy',mmap_mode='r'))
 C.append(mm(h,source))
 shutil.copyfile(source/f'hand{h}.mdd',dst/f'hand{h}.mdd')
 out.append(mm(h,dst))
knife=np.load(P/'knife_mm.npy',mmap_mode='r')
prop=dict(np.load(P/'props.npz'));b=prop['board_points_mm'];bt=prop['board_tri']
board=(b,bt,tree(b,bt))
report=[]
def test(v,t,tools):
 # Keep just the hand faces in the broad-phase box of the target.
 p0,p1=v.min(0),v.max(0)
 results=[];all_idx=[]
 for u,tt,bvh in tools:
  b0,b1=u.min(0)-.015,u.max(0)+.015
  if (b1<p0).any() or (p1<b0).any():results.append([]);continue
  inside=np.all((v>=b0-9)&(v<=b1+9),axis=1)
  select=np.flatnonzero(inside[t].any(1))
  if not len(select):results.append([]);continue
  r=tree(v,t[select]).overlap(bvh)
  results.append([(int(select[m]),int(a)) for m,a in r])
 return results
def contact(v,t,other,ot,pairs,margin=.085):
 # Plane inequalities for overlapping triangle pairs. A narrow patch is corrected per iteration.
 p=np.array(pairs);a=v[t[p[:,0]]];b=other[ot[p[:,1]]]
 n=unit(np.cross(b[:,1]-b[:,0],b[:,2]-b[:,0]))
 sep=((a-b[:,0,None])*n[:,None]).sum(-1)
 index=np.argmin(sep,axis=1)
 minsep=sep[np.arange(len(sep)),index]
 pos=a[np.arange(len(a)),index]
 depth=np.maximum(margin-minsep,margin)
 return pos,n,depth
def step(control,sets):
 x=np.concatenate([r[0] for r in sets]);nr=np.concatenate([r[1] for r in sets]);depth=np.concatenate([r[2] for r in sets])
 # Use a spatial kernel on original control vertices. A capped move prevents any single facet
 # from dominating the result at the bevel or at a blade/handle corner.
 loc=control.astype('f')
 a=np.exp(-.5*(norm(loc[:,None]-x[None])/8.0)**2)
 a[a<.001]=0
 raw=(a*(depth**2)[None])@nr
 raw/=np.maximum(.12,(a*depth[None]).sum(1))[:,None]
 mag=norm(raw)
 raw*=np.minimum(1.,1.1/np.maximum(mag,1e-8))[:,None]
 raw*=np.minimum(1.,a.max(axis=1)*1.68)[:,None]
 return raw
rows=np.loadtxt(P/'overlap.csv',skiprows=1,delimiter=',').astype(int)
work=rows[rows[:,1:].any(axis=1)]
print('frames',len(work),flush=True)
for row in work:
 f=int(row[0]);i=f-lo
 seq=[h for h in (0,1) if row[1] or row[2+3*h:5+3*h].any()]
 tools=[(knife[i],p,tree(knife[i],p)) for p in (prop['blade'],prop['handle'])]+[board]
 T=[triangles(h,i) for h in (0,1)]
 orig=[np.asarray(C[h][i],dtype='f')*1000 for h in (0,1)]
 d=[np.zeros_like(v) for v in orig]
 initial=None
 for it in range(35):
  u=[V[h][i]+deform(h,d[h]) if np.any(d[h]) else V[h][i] for h in (0,1)]
  problems=[[],[]];nhits=[];hc=0
  for h in seq:
   pairs=test(u[h],T[h],tools)
   nhits.extend(len(p) for p in pairs)
   for j,r in enumerate(pairs):
    if r:
     ov,ot,_=tools[j]
     problems[h].append(contact(u[h],T[h],ov,ot,r,.09))
  if row[1]:
   z=tree(u[0],T[0]).overlap(tree(u[1],T[1]));hc=len(z)
   if z:
    for h in (0,1):
     z0=z if h==0 else [(j,a) for a,j in z]
     x,nr,dep=contact(u[h],T[h],u[1-h],T[1-h],z0,.11)
     problems[h].append((x,nr,.55*dep))
  hits=sum(nhits)+hc
  if initial is None:initial=nhits+[hc]
  if not hits:break
  for h in seq:
   if problems[h]:
    move=step(orig[h]+d[h],problems[h])
    d[h]+=move
  if it==34:print('unresolved',f,nhits,hc,flush=True)
 # Reduce motion with a line search on the solved patch while keeping an inward-step reserve.
 if not hits and it>0:
  du=[deform(h,d[h]) for h in (0,1)]
  low=0.;high=1.
  for j in range(6):
   r=.5*(low+high)
   z=[V[h][i]+r*du[h] for h in (0,1)]
   clash=any(any(test(z[h],T[h],tools)) for h in seq)
   if not clash and row[1]:clash=bool(tree(z[0],T[0]).overlap(tree(z[1],T[1])))
   if clash:low=r
   else:high=r
  limit=max(float(norm(x).max()) for x in du)
  scale=min(1.,high+.075/max(.001,limit))
  for h in seq:d[h]*=scale
 for h in seq:
  active=norm(d[h])>1e-5
  if active.any():out[h][i,active]=(orig[h][active]+d[h][active])*.001
 info=dict(frame=f,hands=seq,triangle_pairs=initial,iterations=it,remaining=int(hits),peak_control_move_mm=[float(norm(x).max()) for x in d])
 report.append(info)
 if len(report)<=25 or len(report)%50==0:print(info,flush=True)
for a in out:a.flush()
(dst/'projection.json').write_text(json.dumps(report,indent=2)+'\n')
print('completed',len(report),flush=True)

