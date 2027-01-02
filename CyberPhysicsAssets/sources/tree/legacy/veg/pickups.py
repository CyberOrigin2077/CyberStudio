"""Manually associated centres from the distance-transform peaks of white flesh.
Each tuple in calibrated left-eye orthophoto pixels. Narrow blade-sweep windows
instead of slow interpolation between sparse distant section anchors."""
import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.ndimage import gaussian_filter1d as gf
def update(guide,act,speed,g,cut,ids):
 T=np.load('../egg/hands.npz')['T'][:,0]
 C=-np.einsum('fji,fj->fi',T[:,:3,:3],T[:,:3,3])
 def back(fr,p):
  c=C[fr];xz=-np.array(p)-np.array([300.,200.])
  return c[[0,2]]+(xz-c[[0,2]])*((739.-c[1])/(711.-c[1]))
 def pulse(k,start,end,obs):
  t=np.arange(start,end+1)
  ff=[a for a,x,y in obs]
  path=PchipInterpolator(ff,np.array([back(a,[x,y]) for a,x,y in obs]),axis=0)(np.clip(t,ff[0],ff[-1]))
  guide[t,k]=gf(path,1.05,axis=0)
  act[t,k]=2
 # Control applied only in the frames when the blade really sweeps the group.
 for k,r in {
   2:[(1635,415,312),(1641,421,308),(1644,440,297),(1647,451,291),(1654,444,295)],
   3:[(1635,386,248),(1641,437,199),(1644,484,157),(1647,493,152),(1654,494,150)],
   4:[(1635,352,298),(1641,400,242),(1644,469,215),(1647,487,215),(1654,485,214)],
   5:[(1635,324,343),(1641,357,287),(1644,410,245),(1647,424,237),(1654,420,240)]}.items():pulse(k,1634,1659,r)
 for k in range(6):
  act[1619:1634,k]=0
  act[1660:1794,k]=0
 for k,r in {
 0:[(1794,520,282),(1800,522,280),(1806,525,281),(1815,528,282)],
 1:[(1794,493,338),(1800,503,340),(1806,508,339),(1815,504,341)],
 2:[(1794,444,296),(1800,467,292),(1806,487,272),(1815,482,270)],
 3:[(1794,493,151),(1800,501,146),(1806,529,128),(1815,529,128)],
 4:[(1794,487,214),(1800,506,209),(1806,553,209),(1815,553,209)],
 5:[(1794,418,240),(1800,434,228),(1806,477,164),(1812,477,164),(1821,477,164)],
 6:[(1794,366,306),(1800,405,283),(1806,450,204),(1812,436,202),(1821,407,218)]}.items():pulse(k,1794,1826,r)
 for k in range(7):act[1827:2024,k]=0
 pulse(7,2024,2047,[(2025,318,288),(2031,359,268),(2034,404,257),(2041,389,261)])
 pulse(6,2024,2047,[(2025,409,220),(2034,432,210),(2041,433,210)])
 # Additional monochrome lateral motions visible at late secondary cuts.
 for k in range(29):
  t=np.arange(len(guide))
  start=cut[k if k<10 else 9 if k==10 else 10+(k-11)//2]
  # Large, observed relocation spans, incl. displacements transmitted through a touching neighbour.
  ix=(t>max(2200,start+23))&(speed[:,k]>.65)&(act[:,k]==0)
  act[ix,k]=1
 # During the middle third these pieces retain their order and do not creep.
 for k,end in [(0,3660),(1,2870),(2,2970),(3,3610),(4,3310),(5,3080),(6,2370)]:
  act[2048:end,k]=0
 pulse(5,3085,3156,[(3085,477,164),(3110,478,164),(3134,381,177),(3153,330,209)])
 pulse(4,3310,3380,[(3310,554,210),(3333,550,212),(3354,440,252),(3380,385,327)])
 pulse(0,3660,3717,[(3660,527,281),(3690,532,279),(3717,537,273)])
 return guide,act

