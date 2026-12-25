from twist import *
p=np.load('obs.npz')['pix'][:,:,1];xy=np.array([[cam(i,C[i]-8*A[i],e)for e in [0,1]]for i in range(N)])
good=(np.linalg.norm(p-xy[:,:,None],axis=-1)<45).mean(-1)>.25
def planar(i,e,pts):
 o,y=ray(i,pts,e);k=C[i]-8*A[i]-o;d=((k@A[i])/np.minimum(-1e-5,y@(-A[i])))*-1
 return (y*d[:,None]-k)@np.stack([U[i],V[i]],axis=1)
def logo(i,e):
 u,v=xy[i,e].round().astype(int); x=max(0,u-58);y=max(0,v-58)
 im=eye(i,e)[y:v+58,x:u+58]
 if not im.size:return np.nan,0
 h,s,l=cv2.split(cv2.cvtColor(im,cv2.COLOR_BGR2HSV))
 gmask=(h>41)&(h<93)&(s>54)&(l>94)
 num,b,stats,center=cv2.connectedComponentsWithStats(gmask.astype(np.uint8))
 if num<=1:return np.nan,0
 k=1+np.argmax(stats[1:,4]*np.exp(-np.linalg.norm(center[1:]+[x-u,y-v],axis=-1)/28))
 if stats[k,4]<52:return np.nan,0
 pts=np.argwhere(b==k)[:,::-1]+[x,y]
 z=planar(i,e,pts);zc=z.mean(0);pts=z-zc;cov=pts.T@pts/len(pts)
 vals,vecs=np.linalg.eigh(cov);v0=vecs[:,0]
 if vals[0]<1 or vals[1]>64 or np.linalg.norm(zc)>24:return np.nan,0
 # tip of a circular segment determines ink direction via normalized skewness
 skew=np.mean((pts@v0)**3)/vals[0]**1.5
 dark=(s<54)&(l<205)&(l>65)
 xx=np.argwhere(dark)[:,::-1]+[x,y]
 if not len(xx):return np.nan,0
 tx=planar(i,e,xx)
 valid=(np.linalg.norm(tx-zc,axis=1)>5)&(np.linalg.norm(tx-zc,axis=1)<14)
 val=(tx[valid]-zc)@v0
 sign=skew-.7*(val.mean() if len(val)>15 else 0)/6
 n=v0*np.sign(sign);conf=np.clip((vals[1]/vals[0]-1)/2,0,1)*np.clip(abs(sign)/.55,0,1)*np.clip(len(z)/385,0,1)
 return np.arctan2(n[1],n[0]),conf
out=np.zeros((N,2,2));out[:,:,0]=np.nan
for i,e in np.argwhere(good):
 out[i,e]=logo(i,e)
np.save('logo.npy',out)
for i in np.flatnonzero(good.any(1))[::7]:
 print(ids[i],np.rad2deg(out[i,:,0]).round(1),out[i,:,1].round(2))

