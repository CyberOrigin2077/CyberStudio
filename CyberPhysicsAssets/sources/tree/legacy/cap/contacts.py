from geom import *
from scipy import sparse
from scipy.ndimage import gaussian_filter1d
import json
m=np.load('model.npz')
C=m['C'].astype(np.float32);A=m['A'].astype(np.float32);lift=m['lift_prior_mm'].astype(np.float32)
faces=g['faces']
coeff=np.array([(15.84,-9),(15.84,7.8),(15.26,8.4),(15.26,12.4),(14,13),(15,17),(14,19),(16.6,24),(20,29),(22,33),(24,37),(26,41),(27.8,46),(29,52),(29.65,57),(29.75,75),(29.95,81),(29.95,150),(29.9,153),(29.7,166),(29.3,171),(28.7,176),(27.8,179),(26.8,181),(25.1,183),(22.2,184)])
def sdf(v):
 x=v-C[:,None,None];a=A[:,None,None]
 d=(x*a).sum(-1);off=x-d[...,None]*a;rad=np.linalg.norm(off,axis=-1)
 r=np.interp(d,coeff[:,1],coeff[:,0]).astype('f')
 signed=rad-r;front=-8.45-lift[:,None,None]-d;back=d-184
 sd=np.maximum(np.maximum(front,back),signed)
 direction=off/np.maximum(.001,rad[...,None]);direction=np.where((front>signed)[...,None],-a,direction);direction=np.where((back>signed)[...,None],a,direction)
 return sd,direction
def metrics(sd):
 dep=np.maximum(-sd,0);count=(dep>0).sum(-1)
 return dict(mean_penetration_mm=float(dep.mean()),fraction_intruding=float((dep>0).mean()),fraction_over_2mm=float((dep>2).mean()),fraction_over_5mm=float((dep>5).mean()),depth_max_mm=float(dep.max()),penetration_conditional_p50_p95_mm=np.percentile(dep[dep>0],[50,95]).tolist(),frame_peak_median_p95_mm=np.percentile(dep.max((1,2)),[50,95]).tolist())
def adjacency(f):
 v=np.vstack([f[:,[0,1]],f[:,[1,2]],f[:,[2,0]]]);adj=sparse.csr_matrix((np.ones(len(v),np.float32),(v[:,0],v[:,1])),shape=(778,778));adj=adj+adj.T
 return (sparse.diags(1/np.ravel(adj.sum(1)))@adj).tocsr()
adj=adjacency(faces[0])
def smooth(d):
 z=d.transpose(2,0,1,3).reshape(778,-1)
 return (adj@z).reshape((778,N,2,3)).transpose(1,2,0,3).copy()
def limit(x,cap):return x/np.maximum(1,np.linalg.norm(x,axis=-1,keepdims=True)/cap)
def run():
 sd,n=sdf(verts);print('raw',metrics(sd),flush=True)
 # Local contact correction. Use a consistent smoothed outward field to avoid projecting a deeply occluded finger across the axis.
 delta=np.zeros_like(verts)
 norm=nt(n+.75*smooth(n));msk=(sd<9)
 for it in range(8):
  d,nv=sdf(verts+delta)
  goal=norm*np.clip(.40-d,0,5)[...,None]
  move=limit(delta+.88*goal,7.5)
  q=smooth(move)
  delta=.65*q+.35*move
  delta=limit(gaussian_filter1d(delta,.5,axis=0),7.5)
 corr=verts+delta
 sd1,n1=sdf(corr)
 stats=dict(raw=metrics(sd),corrected=metrics(sd1),correction_norm_p50_p95_p99_max_mm=np.percentile(np.linalg.norm(delta,axis=-1),[50,95,99,100]).tolist(),hand_vertex_count=int(sd.size))
 print('corr',stats,flush=True)
 np.savez('corrected_hands.npz',ids=ids,vertices_world_mm=corr,faces=faces)
 np.savez('residuals.npz',ids=ids,raw_min=sd.min(-1),corrected_min=sd1.min(-1),intruding_count=(sd1<0).sum(-1),correction=np.linalg.norm(delta,axis=-1).max(-1))
 json.dump(stats,open('contact_stats.json','w'),indent=2)
if __name__=='__main__':run()

