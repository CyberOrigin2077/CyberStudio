from pathlib import Path
import numpy as np,sys,os,cv2
from scipy.spatial.transform import Rotation as Rot,Slerp
from scipy.ndimage import gaussian_filter1d as smooth
from scipy.optimize import least_squares
cv2.setNumThreads(2)
K=np.array([[[619.2647774938814,0,934.3373806144058],[0,619.3212872776556,612.3569809966141],[0,0,1]],[[616.6170330939052,0,930.0784078028726],[0,616.7545846125081,586.6590548943932],[0,0,1]]])
D=np.array([[-.031108500788716152,.012269552402813695,-.006542191644709944,.0007857978705044094],[-.02336152368810624,.002883280950557834,-.0018618225529063637,-.00003883769983286072]])
def norm(a):return np.linalg.norm(a,axis=-1)
def unit(a):return a/norm(a)[...,None].clip(1e-8)
def frames(x,z):
 z=unit(z);y=unit(np.cross(z,x));x=np.cross(y,z);return np.stack([x,y,z],-1)
def mvv(r,x):return (r@np.array(x)[...,None])[...,0]
def mvt(r,x):return (r.swapaxes(-1,-2)@np.array(x)[...,None])[...,0]
U=np.array([0.,1.,0.]);I=np.eye(3)
class Scene:
 def __init__(self,key):
  self.key=key;self.k=Path(key);self.p=self.k/'flow';self.q=self.k/'data/03_processed'
  def src(a):
   f=self.q/a
   return f if f.exists() else self.p/Path(a).name
  self.g=g=np.load(src('joint/global_front.npz'));self.ids=g['ids'];self.j=g['joints_world_mm'].astype('d');self.v=g['vertices_world_mm'].astype('d');self.uv=g['uv'].astype('d');self.T=g['T_camera_world'].astype('d');self.start=self.ids[0];self.dt=np.median(np.diff(g['timestamp_ns']))*1.e-9
  self.touch=np.load(src('tactile_front.npz'))['adc'][self.ids].astype('d')
  self.grasp=[]
  for h in range(2):
   p=self.j[:,h];a=p[:,[0,5,9,13,17,6,10,14,18,1,2]]
   xyz=a.mean(1)
   x=p[:,9]-p[:,0];z=p[:,5]-p[:,17];r=frames(x,z)
   self.grasp.append((xyz,r))
 def i(self,f):return np.asarray(f)-self.start
 def proj(self,f,xyz,h=0):
  t=self.T[self.i(f),h];a=mvv(t[...,:3,:3],xyz)+t[...,:3,3]
  return cv2.fisheye.distortPoints(np.ascontiguousarray((a[...,:2]/a[...,2:]).reshape(-1,1,2),'d'),K[h],D[h]).reshape(a.shape[:-1]+(2,))
 def ray(self,f,uv,h=0):
  t=self.T[self.i(f),h];r=t[:3,:3].T;c=-r@t[:3,3]
  x=cv2.fisheye.undistortPoints(np.ascontiguousarray(uv,'d').reshape(-1,1,2),K[h],D[h]).reshape(-1,2)
  return c,unit(np.c_[x,np.ones(len(x))]@r.T)
 def hit(self,f,uv,y,h=0):
  c,u=self.ray(f,uv,h);return c+u*((y-c[1])/u[:,1])[:,None]
 def tri(self,f,uv0,uv1):
  a,x=self.ray(f,uv0);b,y=self.ray(f,uv1,1)
  m=np.stack([x,-y],axis=-1);v=mvv(np.linalg.pinv(m),b-a);p=a+v[:,:1]*x;q=b+v[:,1:]*y;return (p+q)*.5,norm(p-q)
 def image(self,f):
  fn=self.p/f'f{f:04d}.jpg'
  if fn.is_file():return cv2.imread(str(fn))
  return cv2.imread(str(self.k/f'aux/preview/{f:04d}.jpg'))
 def sheet(self,ids,rows,width=400,height=250,shrink=2,shift=(0,0)):
  ims=[]
  for j,f in enumerate(ids):
   im=self.image(f);eyes=[]
   for h in [0,1]:
    u,v=(self.uv[self.i(f),:,h].reshape(-1,2).mean(0)+.5).astype(int)
    a=np.clip(u-shrink*width//2+shift[0],0,1920-width*shrink);b=np.clip(v-shrink*height//2+shift[1],0,1200-height*shrink)
    roi=im[b:b+height*shrink,a+1920*h:a+1920*h+width*shrink]
    roi=cv2.resize(roi,(width,height),interpolation=3)
    for x in range(0,width,50):
     for y in range(0,height,50):cv2.drawMarker(roi,(x,y),(245,118,80),0,5,1)
    cv2.putText(roi,f'{f} {a} {b}',(5,16),0,.53,(30,242,255),1,cv2.LINE_AA)
    eyes.append(roi)
   ims.append(np.hstack(eyes))
  cv2.imwrite(str(self.p/f'pairs{rows}.jpg'),np.vstack(ims),[cv2.IMWRITE_JPEG_QUALITY,95])
if __name__=='__main__':
 s=Scene(sys.argv[1]);df=sorted(int(p.stem[1:]) for p in s.p.glob('f????.jpg'))
 for j in range(4):s.sheet(df[j*4:j*4+4],j,width=450,height=260)
 print(s.key,s.ids[[0,-1]],s.dt)

