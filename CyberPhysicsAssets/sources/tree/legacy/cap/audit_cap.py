from geom import *
from pathlib import Path
import json,csv
m=dict(np.load('model.npz'));res=dict(np.load('residuals.npz'));tt=json.load(open("twist_fit.json"));raw=np.load(root/'dual_C_front.npz')
obs=np.load('obs.npz');p=obs['points'];uv=obs['pix'];ct=obs['count']
R=m['R'];C=m['C'];A=m['A'];cap=m['cap_center']
pts=p-C[:,None];ax=(pts*A[:,None]).sum(-1);rd=np.linalg.norm(pts-ax[...,None]*A[:,None],axis=-1)
ok=(p[...,1]>300)&(ax>=82)&(ax<=150)
def pct(x):return np.around(np.percentile(x,[5,50,95]),4).tolist()
def green_eval(i,e):
 ring=np.linspace(0,2*np.pi,36)
 label=[C[i]+radius*(np.cos(ring)[:,None]*R[i,:,0]+np.sin(ring)[:,None]*R[i,:,1])+z*A[i]for radius,z in [(30.,81.5),(30.,150.5)]]
 hull=cv2.convexHull(cam(i,np.vstack(label),e).astype('float32'));pts=uv[i,e,0]
 d=[cv2.pointPolygonTest(hull,(float(a),float(b)),True)for a,b in pts if a+b>0]
 return np.mean(np.array(d)>-4) if len(d)>0 else np.nan
cover=np.array([[green_eval(i,e) for e in (0,1)]for i in range(N)])
wrist=[]
for side in ['cwl','cwr']:
 tt0=np.genfromtxt(root/'sensors'/f'video_{side}.csv',delimiter=',',skip_header=1)[:,1].astype(np.int64)
 k=np.load(side+'.npy');wrist.append(abs(tt0[k]-g['timestamp_ns'])/1e6)
spans=[(116,406,'Right cap / left body'),(407,446,'Hand-over to right'),(447,706,'Left cap / right body'),(707,758,'Hand-over to left'),(759,1067,'Right cap / left body'),(1068,1095,'Hand-over at end')]
records=[]
for lo,hi,label in spans:
 sl=(ids>=lo)&(ids<=hi);c=m['opening_deg'][sl]
 records.append(dict(start=lo,end=hi,phase=label,range_deg=[round(float(min(c)),1),round(float(max(c)),1)],time_from_first_overlap_s=[float(ts[sl][0]),float(ts[sl][-1])]))
with open('trajectory.csv','w') as f:
 w=csv.writer(f)
 w.writerow('front_frame,t_from_F116_s,front_ns,body_origin_x_mm,body_origin_y_mm,body_origin_z_mm,axis_x,axis_y,axis_z,cap_x_mm,cap_y_mm,cap_z_mm,sim_open_deg,lift_from_lead_prior_mm,left_ADC_contact_score,right_ADC_contact_score,left_wrist_motion_px,right_wrist_motion_px,left_wrist_dt_ms,right_wrist_dt_ms,stereo_green_points,observed_logo_axis_deg,logo_confidence,green_visible_cover_left,green_visible_cover_right,raw_min_distance_mm,corr_min_distance_mm,source_fill_left,source_fill_right'.split(','))
 for i,fid in enumerate(ids):
  w.writerow([fid,ts[i],g['timestamp_ns'][i],*C[i],*A[i],*cap[i],m['opening_deg'][i],m['lift_prior_mm'][i],*m['contact'][i],*m['wrist_motion'][i],*[t[i]for t in wrist],ct[i],m['logo_mod180'][i] if m['logo_conf'][i]>0 else '',m['logo_conf'][i],*['' if not np.isfinite(x) else x for x in cover[i]],np.min(res['raw_min'][i]),np.min(res['corrected_min'][i]),*raw['is_filled'][fid]])
metrics=dict(first=int(ids[0]),last=int(ids[-1]),frames=int(N),duration_s=float(ts[-1]),step_ms=float(np.median(np.diff(ts))*1000),fill_frames=int(raw['is_filled'][ids].any(1).sum()),stereo_refined_frames=int(raw['stereo_refined'][ids].any(1).sum()),tactile_valid_fraction=float(valid.mean()),wrist_time_delta_p05_p50_p95_ms=[pct(x)for x in wrist],color_band_visible_px_containment_p05_p50_p95=[pct(x[np.isfinite(x)])for x in cover.T],color_band_frames=[int(np.isfinite(x).sum())for x in cover.T],color_band_stereo_points_used=int(ok.sum()),color_band_radial_residual_mm_p05_p50_p95=pct(abs(rd[ok]-29.8)),stage=records,contacts=json.load(open('contact_stats.json')),twist=tt,geometry=dict(radius_mm=29.8,cap_radius_mm=15.81,cap_center_to_base_mm=184,lead_assumption_mm=4.,f430_diam_mm=[56.2,58.65],f750_diam_mm=[59.37,59.59]),worst_contact_frame=int(ids[res['corrected_min'].min(-1).argmin()]),det_max_abs_error=float(np.max(abs(np.linalg.det(R)-1))))
print(json.dumps(metrics,indent=2));json.dump(metrics,open('metrics.json','w'),indent=2)

