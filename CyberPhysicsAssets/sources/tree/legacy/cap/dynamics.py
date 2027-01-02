from twist import *
from scipy.signal import lfilter
import csv
# A fixed helical cap has two visually symmetric axes when only the edge of the green print is visible.
def wrap2(x):return .5*np.angle(np.exp(2j*x))
def wrap(x):return np.angle(np.exp(1j*x))
logo=np.load('logo.npy');theta=np.nan_to_num(logo[:,:,0]);w=logo[:,:,1]
z=(np.exp(2j*theta)*w).sum(1);obs=.5*np.angle(z)
conf=np.minimum(1,abs(z)/1.5)
q=np.array([i for i in range(1,N-4) if conf[i]>.40 and conf[i+4]>.40 and taking[i] and taking[i+4]])
q=q[np.abs(wrap2(obs[q+4]-obs[q]))<np.deg2rad(65)]
train=(ids[q]<760);val=~train
inc=wrap2(obs[q+4]-obs[q])
def score(drive):
 phi=np.cumsum(drive)
 err=wrap2(phi[q+4]-phi[q]-inc)
 v=np.rad2deg(abs(err));return [np.mean(np.minimum(v[train],20)),np.median(v[train]),np.median(v[val]),np.mean(v[val])]
def dynamics(gain,lag,critical,spin_mix,shift):
 # Contact-dependent first-order overdamped rotational clutch. Input is observed relative angular increment.
 a=np.clip((cap_grip-critical)/.155,.0,1.)
 x=gf(np.roll((spin_mix*cap_spin+(1-spin_mix)*hull[ix,1-holder]-body_spin)*taking,shift),.75)
 return lfilter([gain*(1-lag)],[1,-lag],x*a)*taking
results=[]
for lag in [0,.23,.5,.69]:
 for crit in [0,.075,.13,.18,.23,.28,.33]:
  for mix in [0,.5,1]:
   for sh in [-1,0,1]:
    f=dynamics(1,lag,crit,mix,sh)
    for gain in [.55,.70,.85,1.,1.15,1.30]:
     results.append([*score(f*gain),gain,lag,crit,mix,sh])
best=min(results,key=lambda x:x[0]);p=best[4:];omega=dynamics(*p)
print('fit',best,'n',train.sum(),val.sum(),'raw',score(drive),'null',score(drive*0))
print('opening',[(s,e,np.round(np.rad2deg(np.cumsum(omega[(ids>=s)&(ids<=e)]))[[0,-1]]))for s,e in [(116,406),(447,706),(759,1067)]])
# Derive the initial cap orientation from the strongest coherent view in the first fitting interval.
free=np.cumsum(omega);phi=free.copy();sh=(ids>=142)&(ids<=168)
phi0=np.angle(np.sum(np.exp(1j*(theta[sh]-free[sh,None]))*w[sh]))
# Constrain helical travel at the inferred tight limit. No independently measured lead or torque.
angle=np.zeros(N);angle[0]=-.55
for i in range(1,N):angle[i]=np.clip(angle[i-1]+omega[i],-2*np.pi,0)
lift=-4.0*angle/(2*np.pi)
pr=phi0-angle[0]-np.pi/2
# radial reference tied to label centre during the F430 hand-off
i0=430-offset;view=-T[i0,0,2,:3];alpha=np.arctan2(view@V[i0],view@U[i0])
bodyR=frame(np.full(N,alpha));capR=frame(angle+pr)
print('range',np.rad2deg(angle).min(),np.rad2deg(angle).max(), 'stop',score(np.diff(angle,prepend=angle[0])))
np.savez('model.npz',ids=ids,t=ts,C=C,A=A,R=bodyR,cap_center=C-A*lift[:,None],cap_rotation=capR,opening_deg=-np.rad2deg(angle),lift_prior_mm=lift,drive_input_rad=drive,sim_delta_rad=omega,holder=holder,contact=tact,clutch_contact=cap_grip,wrist_motion=wr[:,:,0],logo_mod180=np.rad2deg(obs),logo_conf=conf)
with open('twist_fit.json','w') as f:
 json.dump(dict(gain=p[0],lag=p[1],adc_threshold=p[2],finger_weight=p[3],frame_shift=p[4],train_pairs=int(train.sum()),validation_pairs=int(val.sum()),fit_metrics=best[:4],baseline=score(drive),fixed=score(drive*0),constrained=score(np.diff(angle,prepend=angle[0])),max_swing_deg=float(np.ptp(np.rad2deg(angle))),max_lift_assumed_mm=float(lift.max()),angle0_deg=float(np.rad2deg(phi0)),stamp='F116-1095'),f,indent=2)
np.savetxt('fit_candidates.csv',results,delimiter=',',header='mean_truncated_deg,median_train_deg,median_validation_deg,mean_validation_deg,gain,lag,threshold,finger_weight,frame_shift',comments='')

