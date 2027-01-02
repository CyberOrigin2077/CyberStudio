"""Audit source-native correspondences and expose full, original-front-indexed traces to the reconstruction."""
from pathlib import Path
import numpy as np,json,sys,csv,os,time
from scipy.spatial.transform import Rotation
from scipy.ndimage import gaussian_filter1d
def q(x):
 v=np.asarray(x);v=v[np.isfinite(v)];return np.percentile(v,[50,95,100]).round(5).tolist() if v.size else None
def nearest(t,s):
 i=np.searchsorted(t,s).clip(1,len(t)-1)
 i-=abs(t[i-1]-s)<=abs(t[i]-s)
 return i,t[i]-s
def motion_check(t,q,ts,gyro):
 ok=np.isfinite(q).all(1)&(np.linalg.norm(q,axis=1)>.9)
 t=t[ok];q=q[ok];R=Rotation.from_quat(q);dt=np.diff(t)*1e-9
 a=(R[:-1].inv()*R[1:]).magnitude()/dt*180/np.pi
 keep=(dt<.05)&(dt>.003)&(a<1100)
 T=((t[1:]+t[:-1])//2)[keep];a=a[keep]
 idx=(ts>=T.min())&(ts<=T.max())
 x=np.interp(ts[idx]-T[0],T-T[0],a)
 y=gyro[idx];sigma=.026/(np.median(np.diff(ts))*1e-9)
 return np.round(float(np.corrcoef(gaussian_filter1d(x,sigma),gaussian_filter1d(y,sigma))[0,1]),4),np.interp(ts-T[0],T-T[0],a,left=np.nan,right=np.nan)
def run(key):
 p=Path(key);dst=p/'aux';D=p/'data/03_processed';T=p/'data/05_replay/tables'
 clk=json.loads((D/'clock.json').read_text());cam=np.load(p/'camera.npz');ids=cam['ids'];a=np.load(T/'front_aligned.npz');t=a['timestamp_ns'];n=len(t);dts=np.diff(t)
 assert np.array_equal(cam['ns'],t[ids]) and np.array_equal(a['frame'],np.arange(n))
 names=('front','down','cwl','cwr')
 rows={'ids':np.arange(n),'ts':(t-t[0])*1e-9,'timestamp_ns':t,'in_range':np.isin(np.arange(n),ids),'frame_filled':np.zeros(n,bool)}
 rows['frame_filled'][ids]=cam['fill']
 d={'clip':key,'front_frames':n,'fps':'15625/519','frame_interval_ns':q(dts),'non_nominal_steps':int(np.sum(dts!=33216000)),'valid_frame_range':[int(ids[0]),int(ids[-1])],'valid_count':len(ids),'filled_frames':int(cam['fill'].sum()),'valid_all_sources_matched':int(a['all_sources_matched'][ids].sum()),'clock_shift_ns':clk['device_to_front_add_ns'],'motion_correction_ns':clk['motion_correction_ns'],'timebase':'front_device_ns','timing_distribution':'median, p95, maximum of absolute errors in ms over the usable interval','streams':{}}
 for stream in ('front','down','cwl','cwr','imu_front','imu_cwl','imu_cwr'):
  imu=stream.startswith('imu_');fn=(stream if imu else 'video_'+stream)+'.csv'
  nt=np.loadtxt(T/fn,delimiter=',',skiprows=1,usecols=1,dtype='int64')
  assert np.all(np.diff(nt)>0)
  i,dt=nearest(nt,t);valid=np.abs(dt)<=(6000000 if imu else 18000000)
  assert np.array_equal(i[valid],a[stream+'_row'][valid]) and np.array_equal(valid,a[stream+'_row']>=0)
  assert np.array_equal(dt[valid],a[stream+'_delta_ns'][valid])
  device=stream.replace('imu_','') if stream!='down' else 'front'
  rawtime=np.loadtxt(T/fn,delimiter=',',skiprows=1,usecols=2,dtype='int64')
  init_shift=nt-rawtime;assert np.ptp(init_shift)==0
  assert np.array_equal(nt,rawtime+init_shift)
  correction=clk['device_to_front_add_ns'][device]-int(init_shift[0])
  nt=rawtime+clk['device_to_front_add_ns'][device]
  i,dt=nearest(nt,t);valid=np.abs(dt)<=(6000000 if imu else 18000000)
  rows[stream+'_idx']=np.where(valid,i,-1);rows[stream+'_dt_ms']=np.where(valid,dt*1e-6,np.nan);rows[stream+'_ok']=valid
  info={'clock_change_from_initial_replay_ns':correction,'input':len(nt),'matched':int(valid[ids].sum()),'abs_dt_ms':q(np.abs(rows[stream+'_dt_ms'][ids]))}
  if imu:
   s=stream[4:];v=np.loadtxt(T/fn,delimiter=',',skiprows=1,usecols=range(3,9))
   vals=np.where(valid[:,None],v[i],np.nan)
   rows[s+'_gyro_xyz']=vals[:,:3];rows[s+'_acc_xyz']=vals[:,3:]
   rows[s+'_gyr']=np.linalg.norm(vals[:,:3],axis=1);rows[s+'_acc']=np.linalg.norm(vals[:,3:],axis=1)
   mot=np.load(T/'motion_120hz.npz');side={'front':'head','cwl':'left','cwr':'right'}[s]
   rot=mot['head_xyzw'] if s=='front' else mot[side+'_local_xyzw'][:,0]
   corr,omega=motion_check(mot['epoch_us']*1000+clk['motion_correction_ns'],rot,nt,np.linalg.norm(v[:,:3],axis=1))
   rows[s+'_omega']=omega[i];info['mocap_vs_gyro_speed_r']=corr
  d['streams'][stream]=info
 tac=np.load(D/'tactile_front.npz')
 assert np.array_equal(t,tac['timestamp_ns'])
 d['tactile_physical_latency_verified']=bool(tac['physical_latency_verified'])
 d['tactile_convention']='Uncalibrated ADC, per-channel P10 to P95 within the valid footage, clipped to [0,1]. NaN means unavailable.'
 for h,s in enumerate(['cwl','cwr']):
  table=np.loadtxt(T/f'tactile_{s}.csv',delimiter=',',skiprows=1,dtype='int64');valid=tac['valid'][:,h].copy();adc=tac['adc'][:,h].copy()
  table[:,6:17]+=((table[:,2]-table[:,1])+clk['device_to_front_add_ns'][s])[:,None];times=tac['sample_ns'][:,h];rows[s+'_tactile_dt_ms']=np.where(valid,(times-t[:,None])*1e-6,np.nan)
  for j in range(11):
   i,dt=nearest(table[:,6+j],t);ok=(np.abs(dt)<=5000000)&((table[i,4]&(1<<j))>0)&((table[i,5]&(1<<j))==0)
   assert np.array_equal(ok,valid[:,j]),(key,s,j,np.sum(ok!=valid[:,j]))
   assert np.array_equal(table[i[ok],17+j],adc[ok,j]) and np.array_equal(times[ok,j],table[i[ok],6+j])
  raw=np.where(valid,adc,np.nan);lo,hi=np.nanpercentile(raw[ids],[10,95],axis=0)
  rows[s+'_tactile']=raw;rows[s+'_relative']=np.clip((raw-lo)/np.maximum(1.,hi-lo),0.,1.);rows[s+'_tactile_valid']=valid
  d['streams']['tactile_'+s]={'input_rows':len(table),'all_channels_matched_frames':int(valid[ids].all(1).sum()),'abs_dt_ms':q(np.abs(rows[s+'_tactile_dt_ms'][ids])),'channel_p10_adc':lo.tolist(),'channel_p95_adc':hi.tolist()}
 for _ in range(240):
  if (dst/'audio_energy.npz').exists():break
  time.sleep(.4)
 w=np.load(dst/'audio_energy.npz');ta=w['ns'];assert np.all(np.diff(ta)>0)
 l=np.searchsorted(ta,t-16608000);r=np.searchsorted(ta,t+16608000)
 for s in ('rms','high'):
  x=w[s];rows['audio_'+s]=np.array([np.max(x[i:j]) if j>i else np.nan for i,j in zip(l,r)])
 rows['audio_ok']=r>l;rows['audio_dt_ms']=nearest(ta,t)[1]*1e-6
 d['streams']['audio']={'windows':len(ta),'matched':int(np.sum(r[ids]>l[ids])),'abs_dt_ms':q(abs(rows['audio_dt_ms'][ids])),'source':'MCAP publish timestamp as 50 ms PCM block start, 5 ms RMS and 1.15–11.5 kHz energy peaks, no original audio included. Acoustic latency is uncalibrated.'}
 if (dst/'down.npz').exists():
  flow=np.load(dst/'down.npz')['features'][:,0]
  rows['down_change']=np.where(rows['down_ok'],flow[rows['down_idx']],np.nan)
 tmp=dst/'signals.pending.npz';np.savez_compressed(tmp,**rows);os.replace(tmp,dst/'signals.npz')
 (dst/'clocks.json').write_text(json.dumps(d,indent=2)+'\n')
 print(key,len(ids),'filled',d['filled_frames'],'cams and ADC',d['valid_all_sources_matched'],'audio',d['streams']['audio']['matched'],'IMU r',[d['streams']['imu_'+s]['mocap_vs_gyro_speed_r'] for s in ('front','cwl','cwr')],flush=True)
 return d
if __name__=='__main__':
 records=[run(k) for k in sys.argv[1:]]
 if len(records)==7:
  Path('qa/observation_clocks.json').write_text(json.dumps(records,indent=2)+'\n')

