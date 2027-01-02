"""Cross-check current user archive versus simulation inputs and direct hand interpolants."""
import numpy as np, json,sys,cv2,csv,os
from pathlib import Path
from scipy.stats import spearmanr
from observations import native
from concurrent.futures import ThreadPoolExecutor
cv2.setNumThreads(1)
D=np.load('rollout.npz');ids=D['ids'];n=len(ids)
src=Path('data/03_processed');F=np.load(src/'dual_C_front.npz');M=np.load(src/'MANO_120hz.npz');J=np.load(src/'dual_C_120hz.npz');S=np.load(src/'stereo_world_mm.npz')
T=np.load(src/'tactile_front.npz')
assert np.array_equal(F['timestamp_ns'][ids],D['times'])
assert np.array_equal(S['timestamp_ns'][ids],D['times'])
assert np.array_equal(T['timestamp_ns'][ids],D['times'])
assert np.array_equal(J['timestamp_ns'],M['timestamp_ns'])
out={}
def norms(t):return np.linalg.norm(t,axis=-1)
def summary(x):return dict(zip(['p05','p50','p95','max'],np.nanpercentile(x,[5,50,95,100]).astype(float).tolist()))
hand_v=F['vertices_world_mm'][ids];hand_j=F['joints_world_mm'][ids]
rest_err=norms(native(D['hand'])-hand_v)
joint_err=norms(native(D['joints'])-hand_j)
out['mdd_input_discrepancy_mm']=summary(rest_err);out['joint_input_discrepancy_mm']=summary(joint_err)
lo=F['lo'][ids];hi=F['hi'][ids];a=F['alpha'][ids,None,None,None]
def check(x,y):
 vals=x[lo]*(1-a)+x[hi]*a
 return norms(vals-y).mean((1,2))
man_err=check(M['vertices_world_mm'],hand_v)
j_err=check(J['joints_world_mm'],hand_j)
out['joint_vs_direct_linear_120Hz_sample_mm']=summary(j_err);out['mano_vs_direct_linear_120Hz_sample_mm']=summary(man_err)
marker=J['marker23_error_mm'];mask=J['marker23_used'];out['marker_median_residual_mm']=float(np.nanmedian(marker[mask]))
out['raw_motion_samples']=len(M['timestamp_ns']);out['front_frames']=len(F['timestamp_ns']);out['motion_filled_native_count']=int(M['is_filled'].any(1).sum())
out['frame_time_s']=519/15625;out['frames']=n;out['source_view_ids']=[int(ids[0]),int(ids[-1])]
out['source_time_provenance']=json.load(open('data/VERSION.json'))
counts=np.diff(S['offsets'])[ids];out['stereo_candidates']=int(counts.sum());out['stereo_candidates_per_frame']=summary(counts)
d=np.load('clean.npz');selected=np.diff(d['o']);out['retained_depth_points']=int(selected.sum());out['retained_depth_per_frame']=summary(selected)
out['max_cache_difference']={}
for name in ['tactile.npz','inertial_v2/inertial.npz','wrist_v2/aux_views.npz','wrist_v2/aux_strict.npz']:
 A=np.load(name);B=np.load('recheck/'+name)
 dif=[]
 for key in A.files:
  x,y=A[key],B[key]
  if x.dtype.kind in 'fbiu':
   assert np.allclose(x,y,rtol=1.e-9,atol=1.e-9,equal_nan=True),(name,key)
   if not np.array_equal(x,y,equal_nan=True):dif.append(np.nanmax(np.abs(x.astype(float)-y.astype(float))))
 out['max_cache_difference'][name]=float(max(dif+[0]))
v=np.load('recheck/wrist_v2/aux_views.npz');a=np.load('recheck/wrist_v2/aux_strict.npz');imu=np.load('recheck/inertial_v2/inertial.npz')
t=np.load('recheck/tactile.npz')
assert np.array_equal(T['adc'][ids],t['raw_adc'][ids])
out['tactile_channels_excluded_1based']=[(np.flatnonzero(~x)+1).tolist() for x in t['used']]
out['tactile_valid_fraction']=np.mean(T['valid'][ids],axis=(0,2)).tolist()
out['valid_aux_sync_by_view']=v['valid'][ids].sum(0).tolist()
out['aux_dt_abs_ms']=[summary(np.abs(x)) for x in v['dt_ms'][ids].T]
out['arch_support_frames']=int((a['arch_confidence'][ids]>.22).sum())
out['down_bright_fraction']=summary(v['down_bright_fraction'][ids])
out['down_orange_fraction']=summary(v['down_orange_fraction'][ids])
out['imu']=json.load(open('recheck/inertial_v2/inertial_stats.json'))
# Independent check on wrist and down-view camera motion. No camera-specific pose claim.
with open('observations.csv','w',encoding='utf-8-sig',newline='') as fp:
 w=csv.writer(fp);w.writerow('frame,front_ns,cwl_idx,cwr_idx,down_idx,cwl_dt_ms,cwr_dt_ms,down_dt_ms,mano_vertex_diff_mm,joint_diff_mm,stereo_candidates,retained_depth,tactile_L,tactile_R,arch_confidence,wrist_L_arc,wrist_R_arc,down_orange,down_bright,imu_motion,hand_reliability_L,hand_reliability_R,marker_fraction_L,marker_fraction_R'.split(','))
 for j,i in enumerate(ids):
  w.writerow([i,D['times'][j],*v['idx'][i],*v['dt_ms'][i],man_err[j],j_err[j],counts[j],selected[j],*D['adc'][j],a['arch_confidence'][i],*v['arch_ratio'][i],v['down_orange_fraction'][i],v['down_bright_fraction'][i],imu['motion'][j],*imu['reliability'][j],*imu['marker_fraction'][j]])
Path('observations.json').write_text(json.dumps(out,indent=2,ensure_ascii=False))
print(json.dumps(out,indent=2,ensure_ascii=False)[:1400])

