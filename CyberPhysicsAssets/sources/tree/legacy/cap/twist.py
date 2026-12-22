from geom import *
m=np.load('track.npz');A=nt(gf(m['A'],.82,axis=0));C=gf(m['C'],.8,axis=0);holder=m['holder'];tact=m['tact'];sw=m['sw'];wr=np.load('wr_obs.npy')
def tr(x):return x.swapaxes(-1,-2)
def dangle(x,a):
 x=x-x.mean(-2,keepdims=True);M=tr(x[1:])@x[:-1]
 u,s,v=np.linalg.svd(M);w=u@v
 u[:,:,2]*=np.linalg.det(w)[:,None];vrot=Rot.from_matrix(u@v).as_rotvec()
 return np.r_[0,(vrot*nt(a[1:]+a[:-1])).sum(-1)]
ix=np.arange(N)
hull=np.stack([dangle(j[:,h,[0,1,2,5,6,9,10,13,14,17,18]],A)for h in (0,1)],-1)
twist=np.stack([dangle(j[:,h,[2,3,4,5,6,7,8,9,10,11,12]],A)for h in [0,1]],-1)
# Wrist-camera optical flow reduces confidence in a sticking contact during occlusion and finger reset.
dn=gf(wr[:,:,0],1.1,axis=0);wv=1/(1+dn/np.percentile(dn,87,axis=0))
ct=gf((tact*(.68+.32*wv)),.8,axis=0)
body_spin=hull[ix,holder];cap_spin=twist[ix,1-holder];cap_grip=ct[ix,1-holder];body_grip=ct[ix,holder]
taking=(((ids>=116)&(ids<=406))|((ids>=447)&(ids<=706))|((ids>=759)&(ids<=1067)))
drive=gf((cap_spin-body_spin)*taking,.9)
body_spin=gf(body_spin,.9)
R=[np.array([0.,1.,0.])];R[0]=nt(np.cross(A[0],R[0]))
for i in range(1,N):
 x=R[-1];v=Rot.from_rotvec(np.cross(A[i-1],A[i])).apply(x)
 v=Rot.from_rotvec(A[i]*body_spin[i]).apply(v)
 R.append(nt(v-A[i]*(v@A[i])))
U=np.array(R);V=np.cross(A,U)
def frame(phi):
 b=U*np.cos(phi)[:,None]+V*np.sin(phi)[:,None]
 return np.stack([b,np.cross(A,b),A],-1)
def baseline():
 cumulative=np.cumsum((cap_spin-body_spin)*taking*np.clip((cap_grip-.25)/.28,0,1))
 for interval in [(116,406),(447,706),(759,1067)]:
  print('frames',interval)
  for a in range(interval[0],interval[1],10):
   q=slice(a-offset,min(N,a-offset+10)); print(a,*[round(np.rad2deg(r[q].sum())) for r in [body_spin,cap_spin,drive]],round(cap_grip[q].mean(),2),round(wv[q,1-holder[a-offset]].mean(),2),round(np.rad2deg(cumulative[a-offset])))
if __name__=='__main__':baseline()

