import os,sys,hashlib,json,csv
from pathlib import Path
import numpy as np
here=Path.cwd();raw=(here/'../../bread/fresh_extract').resolve();sys.path.insert(0,str(raw));os.chdir(raw)
import stability,score_outlines,model
data=np.load('rollout.npz');q=np.memmap(here/'clean/loaf.mdd',mode='r',dtype='>f4',offset=8+1648*4,shape=(1648,585,3)).astype(float)*100
r,summary=stability.compute(q,data['rest'],data['ids'])
pts=np.load('rect_edges.npz');cam=np.load('camera_paths.npz');dx=score_outlines.eval_one({'faces':data['faces'],'sim':q,'ids':data['ids']},pts['rows'],cam,data['ids'])
dv=np.clip(abs(dx),0,25);cnt=(pts['rows'][:,:,2]>.15).sum(1);out=np.divide(np.nansum(dv,1),cnt,out=np.full(len(q),np.nan),where=cnt>0)
z=[]
for i,v in enumerate(q):
 p=model.obs(i);e=abs(model.ray_errors(v,i,p));z.append(float(np.mean(np.nan_to_num(e,nan=25).clip(0,25))) if len(p)>=30 else float('nan'))
stats=dict(frames=len(q),depth_capped25_mm=float(np.nanmean(z)),depth_frames=int(np.isfinite(z).sum()),outline_capped25_px=float(np.nanmean(out)),outline_frames=int(np.isfinite(out).sum()),min_tet_ratio=r['min_tet_ratio'].min(),max_arc_step_mm=float(np.nanmax(r['max_abs_xy_change_mm'])),p95_arc_step_mm=float(np.nanpercentile(r['max_abs_xy_change_mm'],95)),reference_volume_mm3=summary['reference_total_volume_mm3'])
print(stats,flush=True);(here/'clean_metrics.json').write_text(json.dumps(stats,indent=2))
with (here/'clean_frames.csv').open('w',newline='') as f:
 w=csv.writer(f);fields=['material_x_mm','material_y_mm','thickness_mm','max_abs_xy_change_mm','total_volume_ratio','min_tet_ratio'];w.writerow(['frame','time_s','depth_capped25_mm','final_frame_capped25_px']+['final_'+j for j in fields])
 for k,frame in enumerate(data['ids']):
  row=[k*.033216,z[k],out[k]]+[r[name][k] for name in fields];w.writerow([frame]+[round(float(x),7) if np.isfinite(x) else '' for x in row])
