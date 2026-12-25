from fit import *
from export import *
from scipy.signal import savgol_filter
z=np.load(s.p/'calib.npz');cal=z['rows'];radius,height=np.median(cal[:,[3,2]],0)
def mesh():
 theta=np.arange(168)*2*np.pi/168
 rings=[]
 for r,z,amp in [(48,0,0),(54,0,0),(59,1,0),(64,2,0),(69,4,.24),(80,11,.34),(88,14,.16),(90,14.6,0),(radius,15.1,0),(radius,15.68,0),(90.65,height,0),(88.3,15.76,.13),(80,12.55,.35),(69,5.7,.24),(64,3.45,0),(59,2.35,0),(54,1.47,0),(48,1.39,0)]:
  rings.append(np.c_[r*np.cos(theta),r*np.sin(theta),z-height+amp*np.cos(84*theta)])
 return loft(rings)
shape=mesh()
Z=np.load(s.p/'high.npy')
P=np.c_[o[:,1:3],np.full(s.n,height+.10)]
# Reproject original contour samples to the calibrated rim height rather than changing any dimension.
P[:,:2]+=(P[:,:2]-s.Ct[:,0,:2])*(18-height)/(s.Ct[:,0,2:]-18)
P[s.ids<=124,:2]=np.median(P[s.ids<=124,:2],0)
roll=np.zeros((s.n,2));roll[s.ids>=300,0]=2*np.pi
high=(s.ids>=197)&(s.ids<300);n=high.sum()
P[high]=Z[:n,:3];roll[high]=Z[:n,3:5]
w=np.arange(len(P))
for a,b in [(197,299)]:
 idx=(s.ids>a)&(s.ids<b)
 for col in [P,roll]:
  med=nd.median_filter(col,(3,1));c=col.copy();err=norm(c-med);thr=.115 if col is roll else 7.
  mask=(err>thr)&idx;col[mask]=med[mask]
  col[idx]=gf(col,1.03,axis=0)[idx]
# Table-state contact integration with a drag term identified from the unassisted runs.
G=np.load('plate/aux/signals.npz');tact=np.stack([G['cwl_relative'][s.ids],G['cwr_relative'][s.ids]],axis=1)
v0=np.gradient(gf(P[:,:2],.74,axis=0),axis=0);dv=np.diff(v0,axis=0,prepend=v0[:1])
rr=norm(s.Vt[:,:,:778,:2]-P[:,None,None,:2])
dz=s.Vt[:,:,:778,2]-P[:,None,None,2]
near=np.min(np.hypot(np.maximum(0.,rr-radius),np.maximum(0.,dz)),axis=2)
touch=(np.exp(-.5*(near/8.)**2)*(.5+.5*tact.max(2))).max(1)
speed=norm(v0);decel=-(dv*unit(v0)).sum(1)*.001/(dt*dt)
free=(~high)&(speed>3.0)&(near.min(1)>9)&(o[:,4]>.42)
good=np.flatnonzero(free);train=good[::2];val=good[1::2]
print('contact-free fit set',len(good),s.ids[good],np.round(decel[good],3))
if len(train)<4:raise RuntimeError('Insufficient unsupported transitions')
grid=np.linspace(.01,1.,199)
def objective(q,g):return abs(decel[g]-q*9.81)
mu=grid[np.argmin([np.median(objective(q,train)) for q in grid])]
print('mu',mu,np.mean(objective(mu,val)))
out=P.copy();vel=np.zeros(2);drag=mu*9810*dt**2
for i in range(1,s.n):
 speed0=norm(vel);v=vel*max(0,1-drag/max(speed0,1e-6))
 pred=out[i-1,:2]+v
 gain=.80+.13*touch[i] if not high[i] else 1.
 if i>1 and not high[i] and norm(P[i,:2]-out[i-1,:2])<.52 and speed0<.76:gain=0.
 out[i,:2]=pred+(P[i,:2]-pred)*gain
 vel=out[i,:2]-out[i-1,:2]
P=out
R=np.array([Rplate(*z)for z in roll]);c=clearance(shape[0],P,R)
P[:,2]+=np.maximum(0.,.10-c)
c=clearance(shape[0],P,R)
a,rec=params(s)
for key,v,u,why in [('outer_radius',radius*.001,'m','Radius'),('rim_height',height*.001,'m','Table-relative rim height')]:
 rec('plate',key,v,u,'fit',f'{why} from the median of {len(cal)} independent two-eye ring fits. Median contour residual {np.median(cal[:,4]):.3f} mm.','plate/rig/calib.npz')
rec('plate','base_thickness',.00139,'m','prior','Thin molded wall approximation. The two surfaces cannot be resolved reliably from the stereo disparity.','plate/solve.py','low')
rec('contact','effective_slide_ratio',mu,'1','fit',f'Robust deceleration fit from {len(train)} optically tracked coasting samples beyond the estimated glove envelope. Mean absolute acceleration residual {np.mean(objective(mu,val)):.3f} m/s^2 on {len(val)} alternating samples. Includes pose errors and possible hidden hand forces.','plate/rig/slide.npz','low')
rec('solver','gravity',9.81,'m/s^2','prior','Sets the scale of the planar braking term.')
rec('solver','support_margin',.0001,'m','numerical','Lower bound on the distance to the fitted tabletop.')
rec('solver','contact_falloff',.008,'m','numerical','Spatial width of the glove proximity weight. Relative tactile signals modulate the response.')
np.savez(s.p/'slide.npz',obs=o,coast=good,train=train,validation=val,decel=decel,mu=mu,touch=touch)
objs={};add(objs,'plate',shape,P,R,[mat('Ivory molded fiber',[.83,.697,.54],.01,.52)])
checks=dict(frames=s.n,calibration_pairs=len(cal),coast_samples=len(good),median_calibration_contour_error_mm=float(np.median(cal[:,4])),pitch_ambiguous='Axial spin is unobservable on the circular rim. The roll follows a continuous full-turn branch constrained by changing front and rear visibility.',peak_clearance_mm=float(c.max()))
save(s,objs,{'Rim height (mm)':P[:,2],'Planar speed (m/s)':norm(np.gradient(P[:,:2],axis=0))*.001/dt,'Table gap (mm)':c},a,checks)
np.savez(s.p/'output.npz',P=P,R=R)
def draw(i,im):
 for pts,col in [(RIM,(0,230,40)),(RIM*.63-[0,0,16],(0,50,255))]:cv2.polylines(im,[np.rint(s.uv(i,pts@R[i].T+P[i])).astype('i')],True,col,3)
s.sheet([54,151,183,202,222,239,246,254,264,273,286,301,336,417,490,545,617,698,738,839],name='fit',ncols=5,scale=.29,draw=draw)
