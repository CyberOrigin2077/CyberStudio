"""Clear the fabric over the board and the reconstructed slices without moving hand controls."""
from solver import *
from self_scan import Tree,gethands
from scipy.ndimage import maximum_filter1d,gaussian_filter1d
def contacts(h):
 out={}
 for p in ('pre0.csv','pre1.csv'):
  for r in (P.parent/'cache'/p).read_text().splitlines():
   f,j,x=map(int,r.split(','))
   if x==24+h:out.setdefault(f-24,[]).append(j)
 rows=np.loadtxt(P/'overlap.csv',skiprows=1,delimiter=',')
 for i in np.flatnonzero(rows[:,4+3*h]):out.setdefault(i,[]).append(22)
 return out
def run(h):
 hand=Hand(h);get=gethands(h,P)
 mesh=np.load(P.parent/'cache/pre.npy',mmap_mode='r');G=np.load(P.parent/'cache/grid.npz')['tri']
 q=np.load(P/f'hand{h}_quads.npy')
 wrist=np.unique(q[1538*12:])
 weight=np.repeat(np.clip((np.arange(16)-2.)/13.,0.,1.),16).astype('f')
 weights=hand.S[:,778:]@weight
 obs=contacts(h)
 amp=np.zeros(n,'f');report=[]
 for i,ids in sorted(obs.items()):
  v,t=get(i)
  sleeve_t=t[1538*24:]
  tree=Tree(v,sleeve_t)
  detail=[]
  for j in ids:
   y,tt=(mesh[i,j],G[j]) if j<22 else (props['board_points_mm'],props['board_tri'])
   trg=Tree(y,tt)
   hits=tree.hits(trg)
   if len(hits):
    step=1.
    # Only distal sleeve rings rise. The upper arm remains continuous with the glove at the cuff.
    alt=v.copy()
    for step in np.r_[np.arange(1.,21.,1.),np.arange(22.,100.,2.),np.arange(100.,180.,5.)]:
     alt[:,1]=v[:,1]+weights*step;tree.set(alt)
     if not len(tree.hits(trg,n=1)):break
    tree.set(v)
    amp[i]=max(amp[i],step+.75)
    detail.append([j,len(hits),float(step)])
   else:detail.append([j,0,0.])
  report.append([int(i)+24,detail])
  print('contact',h,i+24,detail,flush=True)
 # Smooth the trajectory while preserving the clearance envelope. Widen local peaks by two samples.
 envelope=gaussian_filter1d(maximum_filter1d(amp,5),1.25)
 a=np.maximum(amp,envelope)
 for _ in range(4):a=np.maximum(amp,gaussian_filter1d(a,1.2))
 delta=a[:,None]*weight[None]
 np.save(out/f'sleeve{h}.npy',delta.astype('f'))
 (out/f'sleeve{h}.json').write_text(json.dumps({'events':report,'peak_distal_correction_mm':float(delta.max()),'affected_frames':np.flatnonzero(a>.001).size},indent=2)+'\n')
 print('sleeve',h,'peak',delta.max(),'frames',sum(a>.001),flush=True)
if __name__=='__main__':
 for h in (0,1):run(h)

