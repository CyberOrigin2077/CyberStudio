"""Validate paired observations, video timing and cross-modal measurements."""
from pathlib import Path
import sys,json,numpy as np,cv2,os,time,csv
from scipy.ndimage import gaussian_filter1d
from scipy.stats import spearmanr
cv2.setNumThreads(1)
def q(v):return np.percentile(v,[50,95,100]).round(6).tolist()
def corr(a,b):
 ok=np.isfinite(a)&np.isfinite(b)
 return round(float(spearmanr(gaussian_filter1d(a[ok],1.3),gaussian_filter1d(b[ok],1.3)).statistic),4)
def verify(k,screen=False):
 p=Path(k);aux=p/'aux';d=p/'data/03_processed';D=np.load(d/'dual_C_front.npz')
 prefix='screen_' if screen else ''
 sig=dict(np.load(aux/'signals.npz'));geo=dict(np.load(aux/(prefix+'geometry.npz')));g=np.load(p/'camera.npz');ids=g['ids']
 assert np.array_equal(ids,geo['frame']) and np.allclose(g['A'],geo['left_R'].transpose(0,2,1))
 ts=np.loadtxt(aux/(prefix+'timestamps.csv'),delimiter=',',skiprows=1)
 assert np.array_equal(ids,ts[:,0]) and np.all(np.diff(ts[:,1])>0)
 assert np.max(np.abs(ts[:,2]-ids*519/15625))<1e-8
 stats={'frames':len(ids),'front_range':[int(ids[0]),int(ids[-1])],'stereo_baseline_mm':round(np.linalg.norm(geo['T10_m'][:3,3])*1000,6),'virtual_focal_px':float(geo['K_left'][0,0]),'streams':{},'native_frame_period_s':519/15625,'analytical_limits':['Acoustic and tactile latency are not independently calibrated.','Filled hand frames remain explicitly marked.','The stereo consistency statistics use sampled feature matches and do not measure absolute depth.']}
 report=json.loads((aux/'clocks.json').read_text())
 tracks=np.load(d/'joint/global_front.npz')['joints_world_mm']
 speeds=np.linalg.norm(np.diff(tracks,axis=0,prepend=tracks[:1]),axis=-1).mean(-1)
 t={'frame':ids,'front_ns':sig['timestamp_ns'][ids],'relative_time_s':np.round((sig['timestamp_ns'][ids]-sig['timestamp_ns'][ids[0]])*1e-9,6),'any_filled':g['fill'].astype(int),'stereo_refined_both':D['stereo_refined'][ids].all(1).astype(int)}
 for name in ('cwl','cwr','down'):
  raw=np.load(aux/(name+'.npz'));src=np.loadtxt(p/f'data/05_replay/tables/video_{name}.csv',delimiter=',',skiprows=1,dtype='int64',usecols=2)
  assert len(src)==len(raw['features'])==len(raw['publish_ns'])
  assert np.all(np.diff(raw['publish_ns'])>0)
  lag=raw['publish_ns']-src
  idx=sig[name+'_idx'][ids];assert (idx>=0).all() and (idx<len(src)).all()
  delta=sig[name+'_dt_ms'][ids]
  shift=report['clock_shift_ns'][name if name!='down' else 'front']
  assert np.allclose((src[idx]+shift-sig['timestamp_ns'][ids])*1e-6,delta)
  flow=raw['features'][idx,0]
  v=speeds[:,0] if name=='cwl' else speeds[:,1] if name=='cwr' else speeds.mean(1)
  stats['streams'][name]={'frames':len(idx),'native_observation_count':len(src),'publish_time_minus_source_mid_ns':q(lag),'matched_abs_dt_ms':q(np.abs(delta)),'change_vs_hand_speed_spearman':corr(flow,v)}
  t[name+'_frame']=idx;t[name+'_dt_ms']=np.round(delta,6);t[name+'_rgb_change']=flow
 for h,name in enumerate(('cwl','cwr','front')):
  t[name+'_gyro_dps']=sig[name+'_gyr'][ids];t[name+'_acc_norm_native']=sig[name+'_acc'][ids]
  if h<2:
   t[name+'_hand_speed_mm_per_frame']=speeds[:,h];t[name+'_relative_adc']=np.nanmean(sig[name+'_relative'][ids],axis=1)
   for j in range(11):t[name+f'_adc{j+1}']=sig[name+'_tactile'][ids,j]
 for name in ('audio_rms','audio_high'):t[name]=sig[name][ids]
 stats['audio_high_vs_speed_spearman']=corr(t['audio_high'],speeds.mean(1))
 if not screen:
  with (aux/'aligned_traces.csv').open('w',newline='') as fp:
   writer=csv.writer(fp);writer.writerow(list(t))
   for row in zip(*t.values()):writer.writerow(['' if not np.isfinite(x) else x if isinstance(x,np.integer) else round(x,7) for x in row])
 folders={'left':'screen_l' if screen else 'rgb','right':'screen_r' if screen else 'right'}
 for name in ('left','right','cwl','cwr','down'):
  directory=p/folders[name] if name in folders else aux/name
  index=ids if name in ('left','right') else t[name+'_frame']
  sizes={x.name:x.stat().st_size for x in directory.glob('*.jpg')}
  assert min(sizes.get(f'{i:04d}.jpg',0) for i in index)>1500
  stats['streams'].setdefault(name,{}).update(matched_images=len(index),unique_matched_images=len(np.unique(index)))

 sift=cv2.SIFT_create(nfeatures=600);matcher=cv2.BFMatcher();samples=[]
 for f in np.linspace(ids[0],ids[-1],13,dtype=int):
  i=f-ids[0];l,r=[cv2.imread(str(p/folders[name]/f'{f:04d}.jpg'),0) for name in ('left','right')]
  assert l.shape==r.shape==(680,848) and not np.array_equal(l,r)
  u,a=sift.detectAndCompute(l,None);v,b=sift.detectAndCompute(r,None)
  ms=[m for m,n in matcher.knnMatch(a,b,k=2) if m.distance<.72*n.distance]
  if not ms:continue
  x,y,z=geo['right_R'][i]@geo['T10_m'][:3,3]
  cross=np.array([[0,-z,y],[z,0,-x],[-y,x,0]])
  F=np.linalg.inv(geo['K_right'][i]).T@cross@np.linalg.inv(geo['K_left'])
  l0=np.array([[*u[m.queryIdx].pt,1] for m in ms]);r0=np.array([[*v[m.trainIdx].pt,1] for m in ms]);lines=l0@F.T
  err=abs((lines*r0).sum(1))/np.linalg.norm(lines[:,:2],axis=1)
  samples.append({'frame':int(f),'matches':len(ms),'median_epipolar_error_px':round(float(np.median(err)),4),'median_pixel_displacement':round(float(np.median(np.linalg.norm(l0-r0,axis=1))),4)})
 stats['stereo_check']='Independent SIFT descriptors, nearest-neighbour ratio below 0.72, point-to-epipolar-line distance from camera calibration.'
 stats['stereo_samples']=samples;stats['median_epipolar_error_px']=round(float(np.median([it['median_epipolar_error_px'] for it in samples])),4)
 stats['sampled_match_count']=sum(it['matches'] for it in samples)
 (aux/(prefix+'observation_audit.json')).write_text(json.dumps(stats,indent=2)+'\n')
 print(k,len(ids),stats['sampled_match_count'],stats['median_epipolar_error_px'],flush=True)
 return stats
if __name__=='__main__':
 screen='--screen' in sys.argv
 allstats={k:verify(k,screen) for k in ['key','onset','spatula','plate','box','scoop','pour']}
 Path('qa/'+('screen_' if screen else '')+'observation_audit.json').write_text(json.dumps(allstats,indent=2)+'\n')
