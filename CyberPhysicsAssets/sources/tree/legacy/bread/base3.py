"""A single reference solid. Fit only pose, bending and twist to image features.
Reference dimensions in mm never enter the frame-level parameter vector."""
from fusion import *
from scipy.ndimage import map_coordinates
from scipy.interpolate import PchipInterpolator
import camera_fit
W0,H0,T0=138.,111.,15.0
# Parameterization: x y z, Euler xyz, twist, x and y bending angles (radians).
# Neutral arc is integrated from a bounded tangent field, not scaled with pose.
def body(G,Q=Q):
 s,t,w=Q.T
 xx=s*(1-.042*t**8);yy=t*(1-.055*s**8)+.043*(1-s**2)*np.maximum(t,0.)**3
 def arc(u,z,L):
  # Gauss midpoint quadrature. Flat in the limbs of a deep fold.
  r=np.linspace(.5/8.,1.-.5/8.,8)
  c=1.65*np.clip((abs(z)-.64)/1.38,0,1)**1.4
  b=z*(1.-.140*np.clip((abs(z)-1.23)/.95,0,1))
  q=c+.0001
  angle=lambda h: b[...,None]*np.tanh(q[...,None]*h)/np.tanh(q[...,None])
  a=angle(u[:,None]*r)
  return np.cos(a).mean(-1)*u*L*.5,np.sin(a).mean(-1)*u*L*.5,angle(u[:,None])[...,0]
 x,z1,tx=arc(xx,G[:,7,None],W0);y,z2,ty=arc(yy,G[:,8,None],H0)
 k=w*T0*.5*(1-.075*s**6-.075*t**6)
 dx=x-k*np.sin(tx)*np.cos(ty)
 dy=y-k*np.sin(ty)*np.cos(tx)
 dz=z1+z2+k*np.cos(tx)*np.cos(ty)
 dz-=dz.mean(1,keepdims=True)
 u=G[:,6,None]*s;YX=dy*np.cos(u)-dz*np.sin(u);ZX=dy*np.sin(u)+dz*np.cos(u)
 X=np.stack([dx,YX,ZX],2)
 return (X-X.mean(1,keepdims=True))@Rotation.from_euler('xyz',G[:,3:6]).as_matrix().transpose(0,2,1)+G[:,None,:3]
r3=body(np.zeros((1,9)))[0]
def full(Q3):
 return np.concatenate([body(v) for v in np.array_split(Q3,max(1,len(Q3)//60))])
def seq(el):
 return PchipInterpolator(*np.array(el,dtype=float).T)(ids)
def lift(z):return np.deg2rad(z)
def initpose():
 baseline=np.load('baseline.npz')
 # Prior centroids and orientations are warm starts. Discard the previous dimensions and offsets.
 prev=baseline['guide'];X=np.c_[prev[:,:3],prev[:,5:11]]
 X[:,:3]=.78*X[:,:3]+.22*baseline['sim'].mean(1)
 X[:,6]=np.clip(smooth(X[:,6],3.2)*.5,-.23,.23)
 # Visual fold phases. The signed angle is the tangent angle at the boundary.
 A=seq([(128,-.40),(149,-.40),(155,-.52),(165,-1.87),(181,-2.00),(201,-1.94),(222,-1.95),(311,-1.95),(321,-1.87),(339,-1.87),(348,-1.85),(355,-1.18),(363,-.23),(381,-.23),(421,-.42),(440,-.65),(462,-.23),(479,-.68),(504,-.52),(518,-.1),(530,-.44),(543,-1.95),(571,-1.97),(640,-1.97),(700,-1.9),(743,-2.06),(762,-2.03),(781,-1.66),(789,-1.4),(800,-.39),(811,-.06),(1100,.0),(1280,0.),(1445,0.),(1455,-.15),(1470,-.78),(1508,-.91),(1517,-.16),(1535,-.14),(1551,-.64),(1584,-.69),(1594,-.14),(1620,-.16),(1655,-.51),(1668,-.15),(1690,-.15),(1703,-1.97),(1717,-2.03),(1737,-2.00),(1746,-1.82),(1755,-1.40),(1766,-.38),(1775,-.39)])
 B=seq([(128,-.08),(165,.01),(600,0),(784,0),(798,.04),(812,.33),(823,1.1),(838,1.89),(870,2.07),(940,1.95),(1001,1.96),(1023,2.00),(1042,2.04),(1052,1.96),(1060,1.72),(1072,1.59),(1089,.77),(1106,.33),(1125,.20),(1144,.52),(1156,.94),(1177,1.86),(1209,1.97),(1256,1.85),(1269,1.25),(1283,.13),(1323,.13),(1345,.47),(1360,1.15),(1390,2.05),(1440,2.1),(1458,0),(1668,0),(1775,0)])
 X[:,7]=A;X[:,8]=B
 from landmarks import hints
 inside=(ids>=700)&(ids<=1450)
 a=hints(ids[inside]);X[inside,3:6]=np.deg2rad(a[:,:3]);X[inside,7:]=a[:,3:].clip(-2.12,2.12)
 X[ids>1450,3]-=np.pi;X[ids>1450,7:]*=-1.
 X[inside,6]*=.62
 return smooth(X,1.85)
initial=initpose()
