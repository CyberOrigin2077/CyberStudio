from pathlib import Path
import os,sys,numpy as np,cv2,yaml
import scipy.ndimage as nd
from scipy.spatial.transform import Rotation
from scipy.optimize import least_squares
cv2.setNumThreads(1)
W,H=960,824
F=609.
def unit(q):return q/np.maximum(np.linalg.norm(q,axis=-1,keepdims=True),1.e-12)
def data(name):
 p=Path(name);out=p/'rig';out.mkdir(exist_ok=True);d=p/'data'
 g=np.load(d/'03_processed/joint/global_front.npz');a=np.load(d/'03_processed/tactile_front.npz')
 cal=yaml.safe_load((d/'05_replay/cal/grace-prod-front-calib.yaml').read_bytes());cam=[cal['cam%d'%e] for e in (0,1)]
 T=g['T_camera_world'];ids=g['ids'];j=g['joints_world_mm'];V=g['vertices_world_mm'];K=[];D=[]
 for c in cam:
  fx,fy,cx,cy=c['intrinsics'];K.append(np.array([[fx,0,cx],[0,fy,cy],[0,0,1.]]));D.append(np.array(c['distortion_coeffs']))
 C=-(T[:,:,:3,:3].transpose(0,1,3,2)@T[:,:,:3,3,None])[...,0]
 goal=nd.gaussian_filter1d(j.mean((1,2)),5,axis=0)
 delta=goal-C[:,0];ex=unit(C[:,1]-C[:,0]);ey=unit(np.cross(delta,ex));ez=unit(np.cross(ex,ey))
 B=np.stack([ex,ey,ez],axis=2);center=np.zeros((len(j),2,2))
 for e in [0,1]:
  loc=np.einsum('nij,ni->nj',B,goal-C[:,e]);center[:,e]=[W/2,H/2]-F*loc[:,:2]/loc[:,2:]
 np.savez(out/'inputs.npz',j=j,ids=ids,V=V,faces=g['faces'],C=C,B=B,center=center,adc=a['adc'][ids],valid=a['valid'][ids],time=(g['timestamp_ns']-g['timestamp_ns'][0])*1.e-9)
 mov=d/'03_processed/fisheye.mp4';v=cv2.VideoCapture(str(mov));v.set(1,int(ids[0]))
 sgbm=cv2.StereoSGBM_create(minDisparity=-48,numDisparities=112,blockSize=5,P1=8*25,P2=32*25,disp12MaxDiff=1,preFilterCap=31,uniquenessRatio=11,speckleWindowSize=60,speckleRange=2)
 yy,xx=np.mgrid[:H//2,:W//2].astype('f')
 outp=out/'stereo';outp.mkdir(exist_ok=True)
 for i,f in enumerate(ids):
  ok,img=v.read();assert ok
  ims=[]
  for e in [0,1]:
   u,vv=center[i,e];new=np.array([[F,0,u],[0,F,vv],[0,0,1.]])
   rot=T[i,e,:3,:3]@B[i];mx,my=cv2.fisheye.initUndistortRectifyMap(K[e],D[e],rot.T,new,(W,H),cv2.CV_16SC2)
   im=cv2.remap(img[:,e*1920:(e+1)*1920],mx,my,cv2.INTER_LINEAR)
   ims.append(im)
  pair=np.hstack(ims);cv2.imwrite(str(outp/f'{f}.jpg'),pair,[1,95])
  if i%6==0 or i==len(ids)-1:
   small=[cv2.resize(im,(W//2,H//2),interpolation=cv2.INTER_AREA)for im in ims]
   ll,rr=[cv2.cvtColor(im,cv2.COLOR_BGR2GRAY)for im in small]
   disp=sgbm.compute(ll,rr).astype('f')/16.;raw_disp=2*disp-center[i,0,0]+center[i,1,0]
   z1=F*np.linalg.norm(C[i,1]-C[i,0])/np.maximum(raw_disp,1.e-4)
   Y,X=np.where((disp>-47.95)&(z1>160)&(z1<820)&(xx%3==1)&(yy%3==1));uv=np.stack((X,Y),1)*2.+.5
   pc=np.c_[(uv-center[i,0])/F,np.ones(len(uv))]*z1[Y,X,None]@B[i].T+C[i,0]
   np.savez(outp/f'{f}.npz',xyz=pc.astype('f'),color=small[0][Y,X],uv=uv.astype('f'))
  if i%100==0:print(name,i,f,flush=True)
 v.release();print(name,'DONE',flush=True)
if __name__=='__main__':
 from multiprocessing import get_context
 with get_context('fork').Pool(3)as pool:pool.map(data,sys.argv[1:])
