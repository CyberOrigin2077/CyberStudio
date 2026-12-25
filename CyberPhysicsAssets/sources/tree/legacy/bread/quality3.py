"""Evaluate registered first-hit depth on the same observed rays for all three trajectories."""
from model import *
from multiprocessing import get_context
import csv,json
paths=['baseline.npz','rollout.npz','forward.npz']
sims=[np.load(p)['sim'] for p in paths]
def verify(k):
 p=obs(k);out=[]
 for x in sims:
  e=abs(ray_errors(x[k],k,p));ok=np.isfinite(e);o=e[ok]
  out.extend([len(p),len(o),np.mean(np.nan_to_num(e,nan=25.).clip(0,25.)) if len(p)>=30 else np.nan,np.median(o) if len(o) else np.nan,np.mean(o) if len(o) else np.nan])
 return out
if __name__=='__main__':
 with get_context('fork').Pool(10) as p:arr=np.asarray(p.map(verify,range(len(ids)),chunksize=10))
 np.savez_compressed('quality.npz',ids=ids,table=arr[:,:10],forward=arr[:,10:])
 names=['v2','v3','forward']
 valid=arr[:,0]>=30;out={'excluded':ids[~valid].tolist(),'usable_frames':int(valid.sum())}
 for i,name in enumerate(names):
  dat=arr[valid,i*5:(i+1)*5];out[name]={'capped_mm':float(dat[:,2].mean()),'mean_hit_ratio':float((dat[:,1]/dat[:,0]).mean()),'mean_mae_hits_only_mm':float(np.nanmean(dat[:,4]))}
 out['v3_vs_v2_better']=int((arr[valid,7]<arr[valid,2]).sum())
 dist=np.linalg.norm(sims[1]-sims[2],axis=2)
 out['delta_over_forward_mm']={'mean':float(dist.mean()),'median':float(np.median(dist)),'p95':float(np.percentile(dist,95)),'max':float(dist.max())}
 print(out);json.dump(out,open('quality.json','w'),indent=2)
 with open('alignment.csv','w',encoding='utf-8-sig',newline='') as f:
  w=csv.writer(f);w.writerow(['frame','time_s','samples','v2_mm','v3_mm','forward_mm','v3_vs_forward_mean_vertex_mm','v3_vs_forward_peak_vertex_mm'])
  for k,i in enumerate(ids): w.writerow([i,round(k*519/15625,6),int(arr[k,0]),*[round(v,6) if np.isfinite(v) else '' for v in [*arr[k,[2,7,12]],dist[k].mean(),dist[k].max()]]])
