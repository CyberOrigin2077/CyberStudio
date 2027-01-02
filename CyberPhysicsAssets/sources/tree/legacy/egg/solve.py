from solve_knife import *
from scipy.signal import savgol_filter
from scipy.optimize import minimize_scalar
from scipy.spatial.transform import Slerp
from scipy.ndimage import gaussian_filter1d
from pathlib import Path
K=np.load('knife.npz');H=K['H'];F=K['F'];tstamp=d['t'];ticks=np.arange(n)
tb=np.load('table.npz');cloud=tb['data'];a=cloud[(cloud[:,0]<1600)&(cloud[:,1]==0)];b=cloud[cloud[:,1]==1]
stereo_skin=float(np.median(a[:,3]));stereo_disk=float(np.median(b[:,3]))
widths=np.array([37,23,29,31,30,28,28,30,28,26,23],float)
# regularize the projected slice spacings with stereo top-height of the peeled faces
widths[1:10]=.82*widths[1:10]+.18*stereo_disk
S=np.r_[0,np.cumsum(widths)];L=S[-1];cent=(S[:-1]+S[1:])/2
radius=(.46*stereo_skin+.54*56.)/2
def bend(s):return -22*(s/L)**4+7*np.sin(np.pi*s/L)
def rad(s):
 q=np.array([0,12,28,70,115,155,185,235,266,L-23,L-14,L-6,L-2,L])
 return np.interp(s,q,np.array([.39,.73,.88,.94,1.,1.03,1.06,1.08,1.045,.98,.86,.60,.32,.03]))*radius
# piece-local cross section, x parallel to intact centerline, y vertical, z perpendicular
def ring(i,side=0,nring=20,nside=36):
 s=np.linspace(S[i],S[i+1],nring)
 if side==0:ang=np.linspace(0,2*np.pi,nside,endpoint=False)
 else:ang=np.linspace(0,np.pi,nside+1)+(0 if side==1 else np.pi)
 rr=rad(s)[:,None]*(1+.012*np.cos(ang[None,:]*4)+.009*np.sin(ang[None,:]*3))
 z=rr*np.sin(ang);y=rr*np.cos(ang)
 # small oblique bias on the slice planes. First and last end taper into the pole.
 x=s[:,None]-cent[i]+.075*z
 return np.stack((x,y,z+bend(s)[:,None]-bend(cent[i])),-1)
# Reference tracking observations, acquired in calibrated left-eye table-rectified coordinates.
# (frame, on-axis material station, u, v, yaw). The hand residual is used locally between sparse anchors.
anchor=np.array([
[80,0,518,324,.065],[200,0,518,324,.065],[286,1,485,328,.07],[510,1,483,330,.07],
[590,2,455,331,.078],[705,2,458,331,.085],[772,3,425,327,.09],[909,3,431,329,.09],
[948,3,394,302,.245],[982,3,393,312,.24],[1050,4,344,296,.43],[1110,4,324,278,.56],
[1160,4,326,275,.55],[1203,4,309,282,.52],[1250,5,317,314,.34],[1380,5,315,312,.345],
[1435,5,315,324,.24],[1470,6,287,325,.285],[1585,6,282,326,.275],[1620,6,258,321,.32],
[1644,6,264,330,.38],[1680,7,319,316,.345],[1774,7,322,316,.33],[1833,7,341,324,.303],
[1895,8,307,329,.315],[1985,8,307,327,.32],[2037,8,299,320,.47],[2080,9,272,314,.50],
[2190,9,278,306,.58],[2247,9,272,320,.59],[2300,10,251,325,.62],[2385,10,253,328,.635],
[2410,10,218,337,.58],[2427,10,210,340,.52]])
def upright(yaw):
 a=np.array([0.,1.,0.]);b=np.array([np.sin(yaw),0.,np.cos(yaw)]);c=np.cross(a,b)
 return np.stack((a,b,c),1)
def intact(yaw):
 aa=np.array([np.cos(yaw),0.,-np.sin(yaw)]);bb=np.array([0.,1.,0.])
 return np.stack((aa,bb,np.cross(aa,bb)),1)
def sensorworld(u,v,i,h=740):return back(np.array([u,v],float),float(h),C[int(i)])
def smooth_movement(a):
 p=np.array(a,float);return interp(p)
def trajectories():
 pts=[]
 for i,k,u,v,yaw in anchor:
  i,k=int(i),int(k);s=S[k]
  p=sensorworld(u,v,i)-intact(yaw)@np.array([s,0.,bend(s)])
  pts.append([i,p[0],p[2],yaw])
 # Left-hand coupling estimated by the motion between visual anchors, with dropout gating
 q=smooth_movement(pts)
 lj=gf(j[:,0,[4,5,8,9,12,13,16]].mean(1)[:,[0,2]],3,axis=0)
 dh=lj-gf(lj,16,axis=0)
 # motion transfer only when the left palm remains over the eggplant; mark known mismatch
 valid=(ii>=253)&(ii<2410)&~((ii>2326)&(ii<2365))&(j[:,0,5,1]<850)
 q[:,:2]+=gf(np.clip(dh,-11,11)*valid[:,None],2.5,axis=0)*.54
 R0=np.array([intact(y) for y in q[:,2]])
 h0=np.c_[q[:,0],np.zeros(n),q[:,1]];h0[:,1]=board(h0)+radius*1.1
 O=h0[:,None,:]+np.einsum('fij,bj->fbi',R0,np.stack([cent,cent*0,bend(cent)],1))
 return O,R0
# World frame at 3-6 mm image alignment tolerance. Each row updates the destination of a visible piece
# after it has been moved by the blade or hand. U,V are top-plane rectification pixels.
pre={
0:[[572,518,276],[1630,518,276],[1680,522,275],[1827,552,211],[3650,548,212],[3719,530,255],[3820,529,253]],
1:[[736,485,314],[930,485,314],[984,489,338],[1626,490,337],[1820,500,339]],
2:[[962,403,305],[1620,410,308],[1680,445,296],[1820,485,267]],
3:[[1212,377,248],[1627,384,248],[1680,493,150],[1820,530,130],[3618,530,130],[3660,514,156],[3700,453,192],[3758,381,348]],
4:[[1437,353,297],[1624,355,297],[1680,487,214],[1815,477,162],[3300,477,162],[3360,430,189],[3419,364,355]],
5:[[1600,305,344],[1620,299,328],[1680,420,240],[1825,405,217],[1990,405,217],[2070,433,210],[2490,392,289]],
6:[[1791,365,292],[1815,529,280],[3000,523,284],[3100,530,282],[3153,330,209],[3228,348,324]],
7:[[2004,315,307],[2026,318,284],[2063,390,260],[2217,402,260],[2454,337,326],[2600,369,353]],
8:[[2219,355,306],[2272,355,310],[2412,319,317],[2460,280,307],[2600,283,346],[2775,347,340]],
9:[[2406,251,309],[2469,229,298],[2817,221,280],[3310,226,277],[3524,249,283],[3582,375,342]],
10:[[2415,204,339],[2640,190,348],[3015,217,359],[3546,215,331],[3730,218,345]]}
# source piece id, split center and endpoints for each of the two halves
split=[
(5,385,288,.45,[(2555,287,238),(2610,294,235),(3200,294,228),(3333,293,203)],[(2547,405,277),(2625,404,265),(3440,426,244)]),
(7,375,357,.68,[(2680,330,365),(2800,322,444),(3340,353,435)],[(2670,406,358),(2730,407,360),(3010,413,365),(3510,428,366)]),
(8,347,341,.69,[(2868,274,336),(3300,268,333),(3630,260,315)],[(2865,349,315),(3200,349,315),(3420,335,284)]),
(1,493,338,.62,[(3000,475,361),(3320,474,356),(3690,480,355)],[(3000,519,352),(3600,518,347),(3840,558,345)]),
(2,475,273,.58,[(3078,455,286),(3340,467,281),(3700,452,286)],[(3075,496,253),(3375,482,257),(3700,495,257)]),
(6,350,323,.63,[(3295,331,338),(3420,270,334),(3710,268,363)],[(3290,362,310),(3500,345,225),(3720,347,219)]),
(4,365,352,.79,[(3485,305,365),(3599,309,300),(3680,309,278)],[(3485,385,338),(3620,409,300),(3720,426,287)]),
(9,372,344,.83,[(3645,287,354),(3690,216,309)],[(3645,396,309),(3730,452,300)]),
(3,382,351,.95,[(3810,360,345),(3879,352,344)],[(3810,391,351),(3879,393,361)])]
ii=np.arange(n)

def fit_events():
 train=np.arange(len(stroke))%3!=2
 X=np.stack([np.ones(len(stroke)),(np.arange(len(stroke))<10).astype(float),stroke[:,1]-stroke[:,0]],1)
 w=np.linalg.lstsq(X[train],(stroke[:,2]-stroke[:,1])[train],rcond=None)[0]
 pred=np.rint(stroke[:,1]+np.maximum(X@w,1)).astype(int)
 cut=np.rint(np.clip(.24*pred+.76*stroke[:,2],stroke[:,1]+1,stroke[:,3]-3)).astype(int)
 return cut,pred,w,~train
cut,pred,lagfit,test=fit_events()
def fit_rate():
 groups=[(0,[543,549,555,561,567,573,579,585],[[492,313],[495,303],[504,278],[511,273],[518,267],[512,285],[515,279],[514,275]]),
 (1,[720,723,729,735,741,747,753],[[471,311],[472,307],[484,320],[492,311],[487,310],[482,312],[483,313]]),
 (4,[1404,1410,1428,1434,1440,1446],[[340,327],[349,325],[346,301],[337,303],[352,297],[353,297]])]
 def cost(omega):
  errs=[]
  for k,fr,p in groups:
   x=(np.array(fr)-cut[k])*519/15625
   h=(1+omega*x)*np.exp(-omega*x)
   a=np.stack((np.ones(len(x)),h),1);A=np.linalg.lstsq(a,p,rcond=None)[0]
   errs.extend(np.linalg.norm(a@A-np.asarray(p),axis=1))
  return np.mean(np.minimum(errs,18)**2)
 res=minimize_scalar(cost,bounds=(1.6,15),method='bounded')
 return res.x,np.sqrt(res.fun)
omega,fiterr=fit_rate()
def tracks(rows):
 return interp([[f,*sensorworld(u,v,f,h=740)] for f,u,v in rows])
def orient(B,dst,u):
 v=Rotation.from_matrix(B.T@dst).as_rotvec()
 return B@Rotation.from_rotvec(v*u[:,None]).as_matrix()
def spring(x):
 z=omega*np.maximum(x,0)*(519/15625);return 1-(1+z)*np.exp(-z)
def generate():
 pbase,rb=trajectories()
 nh=11+len(split)*2
 P=np.zeros((n,nh,3));Q=np.broadcast_to(np.eye(3),(n,nh,3,3)).copy();vis=np.zeros((n,nh),bool)
 ids=[];rads=[];splitmap={e[0]:i for i,e in enumerate(split)}
 for i in range(11):
  ids.append((i,0));rads.append(float(rad(cent[i])))
  a=cut[i] if i<10 else 2397
  p=pbase[a,i].copy();rows=pre[i]
  P[:,i]=pbase[:,i];Q[:,i]=rb;vis[:,i]=True
  goal=tracks(rows);b=rows[0][0]
  q=np.clip(spring(ii-a)/max(spring(b-a),.01),0,1)
  P[a:,i]=(p+(goal-p)*q[:,None])[a:]
  rot_y=split[splitmap[i]][3] if i in splitmap else .56
  swap=orient(rb[a],upright(rot_y),blend(ii,a,max(a+12,b-2)))
  Q[a:,i]=swap[a:]
  if i in splitmap:
   z=splitmap[i];_,u,v,ang,*rest=split[z]
   f=cut[z+10];toe=stroke[z+10,0];center=sensorworld(u,v,toe)
   starts=max(toe-65,min(toe-20,max(a+8,rows[-2][0] if len(rows)>2 else toe-45)))
   mix=blend(ii,starts,toe)
   pt=gf(j[:,0,[4,8,12,16]].mean(1),3,axis=0)
   effect=np.clip(pt-gf(pt,15,axis=0),-21,21)*((1-mix)*mix)[:,None]*1.35
   effect[:,1]=0.
   P[:,i]=P[:,i]*(1-mix[:,None])+center*mix[:,None]+effect
   vis[f:,i]=False
  if i<10:
   w=blend(ii,stroke[i,0],stroke[i,1])*blend(a+10-ii,0,10)
   P[:,i]-=rb[:,:,0]*(1.1*w[:,None])
 for z,(i,u,v,ang,rows1,rows2) in enumerate(split):
  f=cut[z+10]
  for h,rows in enumerate([rows1,rows2]):
   k=11+z*2+h
   ids.append((i,1+h));rads.append(float(rad(cent[i])*.78));vis[f:,k]=True
   Q[:,k]=Q[f,i];P[:,k]=P[f,i]
   goal=tracks(rows);q0=np.clip(spring(ii-f)/max(spring(rows[0][0]-f),.01),0,1)
   delta=ang+.58*np.sin(k*7.31)
   Q[:,k]=orient(Q[f,i],upright(delta),blend(ii,f,rows[0][0]))
   adj=Q[:,k,:,2]*((1-2*h)*rad(cent[i])*.4244)
   P[:,k]+=q0[:,None]*(goal-P[f,i]-adj)
 ids=np.array(ids);hw=np.zeros((n,nh,3))
 for k,(i,h) in enumerate(ids):
  if h:hw[:,k]=Q[:,k,:,2]*(1 if h==1 else -1)*rad(cent[i])*.4244
 P+=hw;eligible=vis.copy()
 for i in range(11):eligible[:((cut[i] if i<10 else 2397)+20),i]=False
 for k in range(11,nh):eligible[:cut[10+(k-11)//2]+12,k]=False
 pairs=[]
 for i in range(nh):
  for k in range(i+1,nh):
   ix=np.where(eligible[:,i]&eligible[:,k])[0]
   if len(ix):pairs.append((i,k,ix))
 P0=P.copy()
 for _ in range(8):
  for i,k,ix in pairs:
   d=P[ix,k]-P[ix,i];d[:,1]=0.
   ell=np.linalg.norm(d,axis=1)+1e-5
   overlap=np.maximum((rads[i]+rads[k])*.98-ell,0.)
   shift=(.43*overlap/ell)[:,None]*d
   P[ix,i]-=shift;P[ix,k]+=shift
 P=P0+gf(P-P0,3.2,axis=0)-hw
 floors=[]
 for k,(i,half) in enumerate(ids):
  verts=ring(i,half,14,36).reshape(-1,3)
  lo=(Q[:,k,1]+Q[:,k,0]*.0083+Q[:,k,2]*.0267)@verts.T
  low=lo.min(1)
  yy=board(P[:,k])-low+.32
  if half==0:
   start=cut[i] if i<10 else 2397
   q=blend(ii,start,start+10)
   yy=(1-q)*np.maximum(yy,pbase[:,k,1])+q*yy
  P[:,k,1]=yy
  floors.append(float((yy+low-board(P[:,k])).min()))
 return P,Q,vis,ids,min(floors)
if __name__=='__main__':
 P,Q,vis,ids,floor=generate()
 profiles={'r_%d'%z:ring(i,h,14,36).astype('f') for z,(i,h) in enumerate(ids)}
 np.savez('model.npz',P=P.astype('f'),Q=Q.astype('f'),vis=vis,ids=ids,H=H.astype('f'),F=F.astype('f'),blade=blade.astype('f'),widths=widths,cut=cut,**profiles)
 print('cut',cut,'predict',pred,'omega',omega,'fitted mm',fiterr,'height',floor,'body',L,'diam',radius*2)
 print('VIS',vis.sum(1)[::150]);print('gap',np.percentile(K['clr'],[0,5,50,95]))
 print('heldout timing', (pred-stroke[:,2])[test])

