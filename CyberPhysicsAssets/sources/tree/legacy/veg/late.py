"""Late hand pushes: associated centres of visible cut faces by inspection of rectified frames.
Left/right association of partly hidden pieces remains uncertain."""
import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.spatial.transform import Rotation
def yaw_update(q,cut):
 n=len(q)
 for k,yaw in [(11,.85),(12,.48),(13,-1.12),(14,.20),(15,.84),(16,.92),(17,.95),(18,.62),(19,.78),(20,.61),(21,.77),(22,.18),(23,.91),(24,.42),(25,.40),(26,1.13),(27,1.1),(28,.14)]:
  a=cut[10+(k-11)//2];end=q[-1,k];y0=np.arctan2(-end[2,2],end[0,2]);change=np.arctan2(np.sin(yaw-y0),np.cos(yaw-y0))
  # Rolling direction is uncertain when the face is occluded. Limit angular correction.
  change=np.clip(change,-1.2,1.2);u=np.clip((np.arange(n)-a)/23.,0.,1.)
  rot=Rotation.from_rotvec(np.c_[0*u,change*u*u*(3-2*u),0*u]).as_matrix()
  q[:,k]=rot@q[:,k]
def settle(guide,act,m,C,q):
 a=np.arange(len(q));cut=m['cut'];ids=m['ids']
 def track(k,rows,until=3979):
  p=[];knots=[]
  for t,x,y in rows:
   c=C[t];xz=-np.array([x,y])-np.array([300.,200.]);target=c[[0,2]]+(xz-c[[0,2]])*((739.-c[1])/(711.-c[1]))
   if k>10:target-=(q[t,k]@m['r_%d'%k].mean((0,1))*.7)[[0,2]]
   p.append(target);knots.append(t)
  base=knots[0];t=np.arange(base,until)
  val=PchipInterpolator(knots,p,axis=0)(np.clip(t,base,knots[-1]))
  end=knots[-1]
  act[t,k]=0
  u=np.flatnonzero(np.linalg.norm(np.diff(val,axis=0,prepend=val[:1]),axis=1)>.09)
  if len(u):
   from scipy.ndimage import maximum_filter1d
   impulse=np.zeros(len(t),'i');impulse[u]=1
   act[t[maximum_filter1d(impulse,13)>0],k]=2
  # Maintain the last measured destination briefly after each contact, then fully static.
  act[base:base+12,k]=2
  guide[t,k]=val
 track(9,[(2760,227,303),(2780,218,280),(2820,210,280)],3490)
 track(10,[(2755,197,349),(2790,221,359),(2890,221,359),(3320,221,359),(3360,210,354),(3630,210,354),(3663,190,354)])
 track(11,[(2540,277,240),(2557,288,237),(2608,292,233),(3109,292,233),(3165,292,234),(3330,292,234),(3361,288,196),(3490,288,196),(3524,265,218)])
 track(12,[(2540,404,274),(2558,401,276),(3112,401,276),(3160,408,271),(3328,408,271),(3360,425,248),(3684,425,248),(3714,430,233)])
 track(13,[(2669,333,390),(2695,329,436),(3130,329,436),(3180,347,437)])
 track(14,[(2660,405,358),(2683,406,356),(3470,406,356),(3510,412,316),(3620,412,316),(3674,452,314)])
 track(15,[(2860,274,332),(2888,269,328),(3320,269,328),(3362,253,311),(3575,253,311),(3610,230,312),(3644,214,308)])
 track(16,[(2860,347,316),(2887,345,307),(3110,345,307),(3150,346,268),(3332,346,268),(3361,329,276),(3550,329,276),(3598,303,278)])
 track(17,[(2995,473,355),(3010,479,354),(3635,479,354),(3660,514,314)])
 track(18,[(2995,515,348),(3010,521,357),(3635,521,357),(3673,544,348)])
 track(19,[(3076,459,281),(3100,457,281),(3331,457,281),(3365,474,273),(3628,474,273),(3678,470,277)])
 track(20,[(3076,491,266),(3100,493,248),(3326,493,248),(3370,490,257),(3635,490,257),(3678,488,222)])
 track(21,[(3290,320,337),(3315,281,349),(3330,281,349),(3375,266,370)])
 track(22,[(3290,356,300),(3307,349,219),(3331,349,219),(3361,351,233)])
 track(23,[(3478,317,351),(3500,304,350),(3552,304,350),(3598,292,305)])
 track(24,[(3478,387,338),(3504,392,315),(3570,392,315),(3626,425,300)])
 track(25,[(3643,287,349),(3660,242,319),(3692,209,306)])
 track(26,[(3643,404,313),(3661,440,302)])
 return guide,act

