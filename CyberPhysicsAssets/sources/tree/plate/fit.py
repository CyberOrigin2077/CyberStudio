from geo import *
from scipy.interpolate import PchipInterpolator as Pchip
s=Data('plate')
o=np.load(s.p/'plate_obs.npy')
def fitrad(i):
 z=np.load(s.p/f'edges/{s.ids[i]}.npz')
 def res(x):
  a,b,h,r=x;q=np.array([a,b]);ds=[np.linalg.norm(s.un(i,z[kk],h,e)[:,:2]-q,axis=1)-r for e,kk in enumerate(['l','r'])]
  return np.concatenate(ds)
 fit=least_squares(res,np.r_[o[i,1:3],18,91],loss='soft_l1',f_scale=.65)
 return [*fit.x,np.median(abs(fit.fun))]
def scanrad():
 idx=np.flatnonzero((o[:,4]>.55)&((o[:,0]<193)|(o[:,0]>320)))
 rows=np.array([fitrad(i)for i in idx]);print('radius',len(rows),np.percentile(rows,[5,25,50,75,95],axis=0));np.savez(s.p/'calib.npz',rows=rows,idx=idx)
if __name__=='__main__' and len(sys.argv)>1:scanrad()
from multiprocessing import get_context
def Rplate(rx,b):
 return Rotation.from_euler('XY',[rx,b]).as_matrix()
def rxy(rr,n=116):
 a=np.arange(n)*(2*np.pi/n);return np.c_[rr*np.cos(a),rr*np.sin(a),np.zeros(n)]
RIM=rxy(91.48)
man=np.array([
[197,150,138,16,0,0],[200,150,136,20,0,-.04],[204,154,132,32,.01,-.24],[208,153,129,47,.08,-.36],[212,152,129,51,.12,-.36],[216,151,126,55,.17,-.23],
[220,157,117,89,.35,-.09],[224,156,104,130,.77,0],[228,151,101,158,1.,.06],[232,150,100,170,1.04,.06],[236,146,98,172,1.1,.09],[240,140,95,176,1.67,.4],
[244,152,124,161,2.35,.12],[248,162,134,141,2.85,-.21],[252,161,130,132,3.15,-.35],[256,164,123,145,3.67,-.15],[260,168,93,151,4.27,.23],[264,164,96,143,5.02,.3],[268,155,108,125,5.65,.12],
[272,157,105,108,5.8,.04],[276,154,99,98,5.78,-.08],[280,153,100,79,5.83,-.09],[284,152,104,58,5.91,-.08],[288,151,106,39,5.995,-.07],[292,151,109,26,6.13,-.04],[296,152,113,24,6.18,-.04],[300,155,111,19,6.23,-.01],[304,157,107,16,6.283,0.]])
interp=Pchip(man[:,0],man[:,1:],axis=0)
def elev(f):
 i=f-s.first;uv0=interp(f);x0=s.un(i,uv0[:2]*[W/290,H/250],uv0[2]);rx,b=uv0[3:];rot=Rplate(rx,b)
 # compensate for larger projected area of the near half of a tilted circle
 X=RIM@rot.T+x0
 pix=s.uv(i,X);px=uv0[:2]*[W/290,H/250]
 x0=s.un(i,2*px-.5*(pix.min(0)+pix.max(0)),uv0[2])
 imgs=s.img(i);edges=[]
 for k,im in enumerate(imgs):
  a=cv2.GaussianBlur(cv2.cvtColor(im,cv2.COLOR_BGR2GRAY),(5,5),1.8);can=cv2.Canny(a,35,84)
  edges.append(cv2.distanceTransform(255-can,cv2.DIST_L2,5))
 z0=np.r_[x0,rx*80,b*80]
 def res(z,cap,reg):
  rot=Rplate(z[3]/80,z[4]/80);P=RIM@rot.T+z[:3]
  g=[]
  for e in [0,1]:
   xy=s.uv(i,P,e)
   d=nd.map_coordinates(edges[e],xy.T[::-1],order=1,mode='nearest',output='d')
   g.append(d/(1.+(d/cap)**2)**.5)
  height=min(P[:,2].min(),(P*.0+(RIM*.68-[0,0,16])@rot.T+z[:3])[:,2].min())
  return np.r_[g[0],g[1],(z-z0)*np.array([.9,.9,1.,.8,.8])*reg,min(0,height-.1)*3]
 z=z0.copy()
 for cap,reg in [(22.,1.55),(9.,.63),(4.,.24)]:
  z=least_squares(lambda v:res(v,cap,reg),z,max_nfev=26,diff_step=1.e-5).x
 return np.r_[z[:3],z[3:]/80,np.median(res(z,100.,0))]
def check():
 with get_context('fork').Pool(5)as pool:high=np.array(pool.map(elev,range(197,305),chunksize=2))
 np.save(s.p/'high.npy',high)
 def draw(i,im):
  z=high[s.ids[i]-197];R=Rplate(*z[3:5]);p=RIM@R.T+z[:3]
  for pts,col in [(p,(0,230,40)),((RIM*.63-[0,0,16])@R.T+z[:3],(0,50,255))]:cv2.polylines(im,[np.rint(s.uv(i,pts)).astype('i')],True,col,3)
 s.sheet(list(range(198,304,5)),name='high',ncols=5,scale=.315,draw=draw)
 print(np.c_[np.arange(197,305),high][::3].round(2))
if __name__=='__main__' and len(sys.argv)==1:check()
