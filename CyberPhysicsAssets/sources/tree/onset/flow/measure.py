from rigids import *
from fitfluid import intervals
def inspect(k):
 s=Scene(k);p=s.p;A=dict(np.load(s.k/'objects.npz'));st=dict(np.load(p/'state.npz'));syn=dict(np.load(s.k/'aux/signals.npz'));ids=s.ids
 targets={'pour':[('outlet','dispenser',[0,0,0]),('tray','tray',[0,0,0])],'onset':[('mouth','flask',[0,0,0]),('basin','basin',[0,0,-103.25])],'scoop':[('cup','ladle',[0,0,0]),('tray','tray',[0,0,0])]}[k]
 metrics={}
 with (p/'landmarks.csv').open('w') as fp:
  wr=csv.writer(fp);wr.writerow('landmark frame left_u left_v right_u right_v left_error_px right_error_px stereo_ray_gap_mm'.split())
  for label,name,q in targets:
   d=[]
   for f,x,gap,u,v in getobs(s,label):
    i=s.i(f);y=A[name+'_P'][i]+A[name+'_R'][i]@q
    left=norm(s.proj(f,y)-u);right=norm(s.proj(f,y,1)-v);wr.writerow([label,f,*u,*v,left,right,gap]);d.append([left,right,gap])
   a=np.array(d);metrics[label]={'in_sample_pairs':len(a),'median_left_error_px':float(np.median(a[:,0])),'median_right_error_px':float(np.median(a[:,1])),'p90_both_eyes_px':float(np.percentile(a[:,:2],90)),'median_ray_gap_mm':float(np.median(a[:,2]))}
 f=st['flow_m3s']*1.e6;over=f>.7
 windows=intervals(over,ids,2)
 labels={'onset':[(346,350,351,'fit','first small-nozzle streak'),(510,520,510,'check','late droplets after tilt reversal'),(856,860,857,'fit','open neck first continuous stream'),(1060,1076,1068,'fit','last clearly visible return to residual drops')],'pour':[(301,309,303,'fit','first visible metered jet'),(348,358,350,'check','first return upright'),(486,526,502,'check','second wetting, white outlet on white tray'),(648,660,650,'check','second return upright'),(790,809,795,'check','third high-tilt transfer'),(1198,1221,1215,'check','third transfer ends'),(1249,1260,1254,'check','final long transfer'),(1467,1521,1490,'fit','depletion inferred from fading waves')],'scoop':[(198,218,203,'check','first return'),(326,350,327,'check','second return'),(571,602,580,'check','third return'),(720,744,725,'check','fourth return'),(850,875,855,'check','fifth return'),(990,1010,991,'check','sixth return'),(1130,1152,1136,'check','seventh return')]}[k]
 event=[]
 for lo,hi,approx,role,what in labels:
  t=min([a for ab in windows for a in ab],key=lambda x:abs(x-approx))
  event.append(dict(observed_window=[lo,hi],model_frame=t,role=role,observation=what,error_to_window_s=float(max(0,lo-t,t-hi)*519/15625),model_tilt_rad=float(st['angle_rad'][s.i(t)])))
 aux={}
 for n in ['audio_high','audio_rms','cwl_gyr','cwr_gyr','cwl_relative','cwr_relative']:
  z=np.asarray(syn[n][ids]);z=z if z.ndim==1 else np.nanmean(z,axis=1);aux[n]={'valid_frames':int(np.isfinite(z).sum()),'median_during_simulated_discharge':float(np.nanmedian(z[over])),'median_outside_simulated_discharge':float(np.nanmedian(z[~over]))}
 meta={'task':k,'frames':len(ids),'sparse_stereo_fit_check':metrics,'flow_threshold_ml_s':.7,'modeled_flow_windows':windows,'coarse_event_checks':event,'auxiliary_diagnostics':aux,'limitations':['Pose residuals reuse the approximate initialization landmarks and describe internal consistency.','The annotated transfer intervals are approximate and are not an independent labelled benchmark. Tilt and immersion use the recorded hand motion and visible cues.','The model may interrupt weak flow transiently. Transfer timing is more observable than volume.','Acoustic and tactile signals are diagnostic features, not calibrated volume or pressure measurements.','Visual water and absolute volumes depend on the assumed initial charge and effective cavity dimensions.']}
 (p/'observation_audit.json').write_text(json.dumps(meta,indent=2));print(k,metrics,windows)
if __name__=='__main__':
 for k in sys.argv[1:]:inspect(k)

