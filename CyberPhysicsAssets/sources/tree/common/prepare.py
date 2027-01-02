"""Stereo hand and camera data in mm. No per-frame geometry scale."""
import numpy as np, cv2, json,sys,os
from pathlib import Path
from collections import Counter
from scipy.ndimage import gaussian_filter1d as smooth
cv2.setNumThreads(2)
def unit(x):return x/np.linalg.norm(x,axis=-1,keepdims=True).clip(1e-9)
W=848;H=680
def prep(root):
 key=Path(root).name
 p=Path(root)/'data/03_processed'
 G=np.load(p/'joint/global_front.npz');D=np.load(p/'dual_C_front.npz');ids=G['ids'];V=G['vertices_world_mm'];J=G['joints_world_mm'];fv=G['faces'];T=G['T_camera_world'][:,0]
 Xtra=Path(root)/'corrected_hands.npz'
 if Xtra.exists():
  corr=np.load(Xtra);assert np.array_equal(corr['ids'],ids)
  print('Using contact correction',np.percentile(np.linalg.norm(V-corr['vertices_world_mm'],axis=-1),[90,99,100]));V=corr['vertices_world_mm'].astype(float)
 assert np.all(np.diff(ids)==1)
 F=757. if key=='cap' else 700.
 K=np.array([[619.2647774938814,0,934.3373806144058],[0,619.3212872776556,612.3569809966141],[0,0,1]])
 dist=np.array([-.031108500788716152,.012269552402813695,-.006542191644709944,.0007857978705044094])
 R=T[:,:3,:3].transpose(0,2,1);C=-(R@T[:,:3,3,None])[:,:,0];points=J.reshape(len(ids),-1,3)
 goal=.35*(points.min(1)+points.max(1))+.30*points.mean(1)
 if key=='egg':goal=.43*goal+.57*np.array([-664.,742.,-574.])
 if key=="cap" and (Path(root)/"model.npz").exists():
  mb=np.load(Path(root)/"model.npz");goal=.67*goal+.33*(mb["C"]+mb["R"][:,:,2]*72)
 goal=smooth(goal,5,axis=0,mode='nearest')
 z=unit(np.einsum('nji,nj->ni',R,goal-C));x=np.array([1.,0,0])-z[:,0,None]/(1+z[:,2:])*(z+np.array([0,0,1]));y=np.cross(z,x)
 A=np.stack([x,y,z],axis=2);E=R@A
 M=np.tile(np.eye(4),(len(ids),1,1));M[:,:3,:3]=E@np.diag([1,-1,-1]);M[:,:3,3]=C*.001
 q=(points-C[:,None])@E;pr=q[:,:,:2]/q[:,:,2:]*F+np.array([(W-1)/2,(H-1)/2])
 uv0=G['uv'][:,:,0].reshape(-1,2)
 raw=(points-C[:,None])@R
 fish=cv2.fisheye.distortPoints((raw[:,:,:2]/raw[:,:,2:]).reshape(-1,1,2).astype('d'),K,dist).reshape(-1,2)
 diff=np.linalg.norm(fish-uv0,axis=1)
 print(key,'pose range',goal.min(0),goal.max(0),'reproj px',np.nanpercentile(diff,[50,99,100]),'in-frame',np.mean((pr[...,0]>0)&(pr[...,0]<W)&(pr[...,1]>0)&(pr[...,1]<H)))
 # Find the open boundary of each MANO hand. Extend behind it only.
 ret={}
 for h in range(2):
  ff=fv[h].astype(int).tolist();cc=Counter(tuple(sorted((a,b))) for t in ff for a,b in zip(t,t[1:]+t[:1]))
  edge={a:b for t in ff for a,b in zip(t,t[1:]+t[:1]) if cc[tuple(sorted((a,b)))]==1}
  ring=[min(edge)]
  for i in range(15):ring.append(edge[ring[-1]])
  assert edge[ring[-1]]==ring[0]
  v=V[:,h];wp=v[:,ring];mid=wp.mean(1);offset=wp-mid[:,None];end=mid-J[:,h,[5,9,13,17]].mean(1)
  # Relative forearm orientation is a visual extension behind the measured wrist.
  wrist=unit(end);toward=unit(E[:,:,1]+(.31 if h else -.31)*E[:,:,0]+.46*E[:,:,2])
  toward=unit(toward+np.array([0.,-.15,0.]))
  axis=unit(.29*wrist+.71*toward)
  coords=[v];mats=[0]*len(ff);n=v.shape[1]
  for length,scale,mt in [(2,1.,0),(11,.99,0),(13,1.,0),(15,1.1,1),(16,1.11,1),(18,1.11,2),(20,1.11,2),(21,1.11,1),(39,1.12,1),(44,1.15,1),(47,1.29,1),(51,1.4,1),(85,1.49,1),(165,1.63,1),(300,1.68,1),(390,1.71,1)]:
   t=min(1,length/34);ax0=unit(axis*t+wrist*(1-t)*.35+toward*(1-t)*.65)
   proj=offset-ax0[:,None]*np.sum(offset*ax0[:,None],-1,keepdims=True)
   q=mid[:,None]+length*ax0[:,None]+(offset*(1-t)+unit(proj)*np.linalg.norm(offset,axis=-1).mean(-1)[:,None,None]*t)*scale
   coords.append(q)
   for i in range(16):
    nxt=(i+1)%16;ff.append([ring[nxt],ring[i],n+i,n+nxt]);mats.append(mt)
   ring=list(range(n,n+16));n+=16
  ff.append(ring[::-1]);mats.append(1)
  vv=np.concatenate(coords,1)*.001
  np.save(Path(root)/('hand%d.npy'%h),vv.astype('f'));ret[str(h)]={'faces':ff,'mats':mats}
 (Path(root)/'topology.json').write_text(json.dumps(ret))
 mark=np.array(D['is_filled'][ids]).any(1);touch=np.load(p/'tactile_front.npz')
 np.savez_compressed(Path(root)/'camera.npz',ids=ids,K=K,dist=dist,A=A,M=M,C=C,E=E,F=F,W=W,H=H,pr=pr,fill=mark,ns=G['timestamp_ns'],adc=touch['adc'][ids],adc_valid=touch['valid'][ids],stereo=D['stereo_refined'][ids])
 json.dump({'frames':len(ids),'first':int(ids[0]),'last':int(ids[-1]),'width':W,'height':H,'fixed_focal':F,'timebase':'15625/519','frames_marked_filled':int(mark.sum()),'filled_stereo_both':int(np.sum(mark&D['stereo_refined'][ids].all(1))),'joints_in_field':float(np.mean((pr[...,0]>0)&(pr[...,0]<W)&(pr[...,1]>0)&(pr[...,1]<H))),'fish_projection_vs_supplied_uv_p50_p99_max_px':np.nanpercentile(diff,[50,99,100]).tolist()},open(Path(root)/'camera_audit.json','w'),indent=2)
if __name__=='__main__':
 for x in sys.argv[1:]:prep(x)

