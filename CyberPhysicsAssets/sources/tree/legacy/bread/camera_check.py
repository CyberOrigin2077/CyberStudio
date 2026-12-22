"""Calibration consistency checks. This does not measure absolute tracking accuracy."""
import json,sys,cv2
from pathlib import Path
from camera_fit import *
from observations import cam,V
D=np.load(sys.argv[1] if len(sys.argv)>1 else 'rollout.npz')
ids=D['ids'];hand=D['hand'];sim=D['sim']
a=paths()
poses,lens=matrices(ids,hand)
def summary(x):
 q=np.asarray(x).ravel()
 return dict(mean=float(np.mean(q)),p50=float(np.median(q)),p95=float(np.percentile(q,95)),max=float(q.max()))
dif=[];camdiff=[];handuv=[];simuv=[];ranges=[];lookup=[]
for k,f in enumerate(ids):
 H=hand[k].reshape(-1,3)
 q=proj(f,H);P=proj(f,sim[k]);handuv.append(q);simuv.append(P)
 raw=cam.project(f,V[f].reshape(-1,3))
 reg=raw_to_virtual(f,raw)
 dif.append(np.linalg.norm(reg-q,axis=1))
 b=(H*.01-poses[k,:,3])@poses[k,:,:3]
 uvb=b[:,:2]/(-b[:,2:])*np.array([1.,-1.])*lens[k]*500/36+np.array([249.5,199.5])
 camdiff.append(np.linalg.norm(uvb-reg,axis=1))
 if k%15==0:
  mx,my=raw_map(f)
  ranges.append([mx.min(),mx.max(),my.min(),my.max()])
  ix=q.round().astype(np.int32)
  j=(ix[:,0]>1)&(ix[:,0]<498)&(ix[:,1]>1)&(ix[:,1]<398)
  xy=ix[j];src=np.stack((mx[xy[:,1],xy[:,0]],my[xy[:,1],xy[:,0]]),1)
  lookup.extend(np.linalg.norm(raw_to_virtual(f,src)-xy,axis=-1).tolist())
def extent(x):
 z=np.stack(x)
 out=((z<-.5)|(z>np.array([[499.5,399.5]]))).any(-1)
 return dict(num_frames_outside=int(out.any(1).sum()),point_count=int(np.prod(z.shape[:2])),point_outside_count=int(out.sum()),xmin_ymin=z.min((0,1)).tolist(),xmax_ymax=z.max((0,1)).tolist())
r=np.array(ranges)
result=dict(frames=len(ids),focal_px=float(FOCAL),lens_mm=float(LENS_MM),temporal_zoom_ratio=float(max(lens)/min(lens)),resolution=[500,400],intrinsics=K.tolist(),projection_model_discrepancy_px=summary(dif),blender_model_discrepancy_px=summary(camdiff),inverse_map_roundtrip_px=summary(lookup),left_eye_sampling_bounds=[float(r[:,0].min()),float(r[:,1].max()),float(r[:,2].min()),float(r[:,3].max())],hand=extent(handuv),bread=extent(simuv),note='Internal projection consistency, not the uncertainty of the measured MANO pose or actual bread.')
Path('camera_validation.json').write_text(json.dumps(result,indent=2));print(json.dumps(result,indent=2))
