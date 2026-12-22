"""Resolve the F1794–1821 pile sweep by order preservation in the ortho views.
The leading cap retains its distinctive stem in view on the right. The adjacent
near-identical 28.388 mm disks are associated with the later cuts in reverse order.
"""
import numpy as np
from scipy.spatial.transform import Rotation
def associate(m,p,q,vis,ids,cent,L,wd):
 t=1822
 pre=p.copy();qr=q.copy()
 p[t:,[5,6]]=pre[t:,[6,5]]
 q[t:,[5,6]]=qr[t:,[6,5]]
 vis[t:,[5,6]]=vis[t:,[6,5]].copy()
 for a,b in [(5,6),(6,5)]:
  R=Rotation.from_matrix(qr[t,a].T@qr[t,b]).as_rotvec()
  w=np.clip((np.arange(1794,t)-1794)/(t-1794),0,1)
  q[1794:t,a]=qr[t,a]@Rotation.from_rotvec((w*w*(3-2*w))[:,None]*R).as_matrix()
 # At F2499 the upper disk is still present. Update the parent identities of the first two bisections.
 t=2115
 p[t:,[6,7]]=p[t:,[7,6]].copy()
 qt=q.copy()
 q[t:,[6,7]]=qt[t:,[7,6]]
 vis[t:,[6,7]]=vis[t:,[7,6]].copy()
 for a,b in [(6,7),(7,6)]:
  R=Rotation.from_matrix(qt[t,a].T@qt[t,b]).as_rotvec()
  w=np.clip((np.arange(2024,t)-2024)/(t-2024),0,1)
  q[2024:t,a]=qt[t,a]@Rotation.from_rotvec((w*w*(3-2*w))[:,None]*R).as_matrix()
 for k in [11,12,13,14,21,22]:
  i={11:7,12:7,13:6,14:6,21:5,22:5}[k];ids[k,0]=i
  aa=m['r_%d'%i];ang=np.linspace(0,np.pi,37)+(0 if ids[k,1]==1 else np.pi)
  s=np.linspace(cent[i]-.5*wd[i],cent[i]+.5*wd[i],len(aa))
  bend=lambda x:-22*(x/L)**4+7*np.sin(np.pi*x/L)
  radius=aa[:,0,1:2]/1.012
  rr=radius*(1+.012*np.cos(ang*4)+.009*np.sin(ang*3))
  yz=rr*np.sin(ang)
  m['r_%d'%k]=np.stack((s[:,None]-cent[i]+.075*yz,rr*np.cos(ang),yz+(bend(s)-bend(cent[i]))[:,None]),-1).astype('f')

