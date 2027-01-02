"""Calibrated virtual stereo views with the same pinhole geometry as the physical replay."""
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import cv2,numpy as np,os,yaml,av,sys,time
cv2.setNumThreads(1)
def setup(k):
 p=Path(k);d=p/'data';out=p/'aux';(p/'rgb').mkdir(exist_ok=True);(p/'right').mkdir(exist_ok=True)
 cam=np.load(p/'camera.npz');a=cam['A'].astype(float);ids=cam['ids'];f=float(cam['F'])
 assert (int(cam['W']),int(cam['H']))==(848,680)
 assert np.array_equal(ids,np.arange(ids[0],ids[-1]+1))
 cal=yaml.safe_load((d/'05_replay/cal/grace-prod-front-calib.yaml').read_text())
 def lens(k):
  c=cal[k];x,y,u,v=c['intrinsics'];assert c['distortion_model']=='equidistant' and c['resolution']==[1920,1200]
  return np.array([[x,0,u],[0,y,v],[0,0,1.]],float),np.array(c['distortion_coeffs'],float)
 K0,D0=lens('cam0');K1,D1=lens('cam1')
 t10=np.array(cal['cam1']['T_cam1_cam0']);R=t10[:3,:3];b=t10[:3,3]*1000
 assert np.allclose(K0,cam['K']) and np.allclose(D0,cam['dist'])
 J=np.load(d/'03_processed/joint/global_front.npz')['joints_world_mm'].mean((1,2))
 depth=np.nanmedian(np.einsum('ij,ij->i',J-cam['C'],cam['E'][:,:,2]))
 K=np.array([[f,0,423.5],[0,f,339.5],[0,0,1.]])
 LL=a.transpose(0,2,1);RR=(R@a).transpose(0,2,1);shift=RR@b
 Kr=np.repeat(K[None],len(ids),axis=0);Kr[:,:2,2]-=f*shift[:,:2]/(depth+shift[:,2:])
 W_L=np.zeros((len(ids),3,4));W_L[:,:,:3]=cam['E'].transpose(0,2,1);W_L[:,:,3]=-np.einsum('nij,nj->ni',W_L[:,:,:3],cam['C'])
 W_R=W_L.copy();W_R[:,:,3]+=shift
 np.savez(out/'geometry.npz',frame=ids,K_left=K,K_right=Kr,left_R=LL,right_R=RR,K0=K0,D0=D0,K1=K1,D1=D1,T10_m=t10,focus_depth_mm=depth,world_to_left_mm=W_L,world_to_right_mm=W_R,PL=K@W_L,PR=Kr@W_R)
 print('geometry',k,len(ids),ids[[0,-1]],'F',f,'depth',round(depth,2),flush=True)
def render(k):
 p=Path(k);g=dict(np.load(p/'aux/geometry.npz'));ids=g['frame']
 v=p/'data/03_processed/fisheye.mp4'
 samples=set(np.linspace(ids[0],ids[-1],12,dtype=int));thumbs=[];times=[];st=time.monotonic()
 with av.open(str(v)) as vid:
  stream=vid.streams.video[0];stream.thread_count=2
  assert (stream.width,stream.height)==(3840,1200)
  for f,fr in enumerate(vid.decode(stream)):
   if f<ids[0]:continue
   if f>ids[-1]:break
   i=f-ids[0];assert ids[i]==f
   times.append((f,fr.pts,float(fr.time)))
   image=fr.to_ndarray(format='bgr24')
   for j,folder,name in [(0,'rgb','left'),(1,'right','right')]:
    path=p/folder/f'{f:04d}.jpg'
    if path.exists() and f not in samples:continue
    base=g['K_right'][i] if j else g['K_left']
    mx,my=cv2.fisheye.initUndistortRectifyMap(g[f'K{j}'],g[f'D{j}'],g[name+'_R'][i],base,(848,680),cv2.CV_16SC2)
    rgb=cv2.remap(image[:,1920*j:1920*j+1920],mx,my,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT,borderValue=(38,33,30))
    tmp=path.with_suffix('.part.jpg');assert cv2.imwrite(str(tmp),rgb,[cv2.IMWRITE_JPEG_QUALITY,96]);os.replace(tmp,path)
    if j==0 and f in samples:
     t=cv2.resize(rgb,(352,282),interpolation=cv2.INTER_AREA);cv2.rectangle(t,(0,0),(69,25),(12,18,25),-1);cv2.putText(t,str(f),(5,20),0,.65,(153,255,216),1,cv2.LINE_AA);thumbs.append(t)
   if i%300==0:print(k,f,round(time.monotonic()-st,1),flush=True)
 assert len(times)==len(ids)
 np.savetxt(p/'aux/timestamps.csv',times,fmt='%d,%d,%.9f',header='frame,pts,time_s',comments='')
 cv2.imwrite(str(p/'qa/rectified.jpg'),np.vstack([np.hstack(thumbs[j:j+4]) for j in range(0,12,4)]),[cv2.IMWRITE_JPEG_QUALITY,95])
 print('done',k,round(time.monotonic()-st,1),flush=True)
if __name__=='__main__':
 for k in sys.argv[1:]:setup(k)
 with ProcessPoolExecutor(max_workers=2) as ex:list(ex.map(render,sys.argv[1:]))

