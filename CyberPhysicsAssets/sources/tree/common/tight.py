from registration import *
def selfclear(s,x,ids,verbose=False):
 x=x.copy();d,q,L=s.detect(x);q0=q.copy();A=s.A
 for i in range(25):
  ii=np.flatnonzero(q)
  if not len(ii):break
  t=x[ii];l=L[ii]
  for j in range(3 if i<5 else 6):l=np.maximum(l,np.minimum(1.,mult(A,l)*2.45))
  u=spread(A,d[ii],7,.042)
  length=np.linalg.norm(u,axis=-1,keepdims=True)
  corr=np.clip(q[ii,None,None]**.5*.25,.40,2.1)*u/np.maximum(.65,length)
  t+=corr
  t+=.48*l*(mult(A,t)-t)
  x[ii]=t;d[ii],q[ii],L[ii]=s.detect(x[ii])
 if verbose:print('self pass',s.h,len(x),np.count_nonzero(q0),np.count_nonzero(q),np.max(q),ids[q>0][:20],flush=True)
 return x,q
def start(k,h,s,w):
 r=np.load(k+'/aux/aligned%d.npz'%h);x=r['x'];d=r['d'];ids=np.load(k+'/camera.npz')['ids'];x-=d[:,None]
 if k=='key' and h==1:
  # Repair a short depth loss; the neighbouring images show a nearly still wrist.
  sel=(ids>=1019)&(ids<=1044);x[sel]=interp1d(ids[~sel],x[~sel],axis=0)(ids[sel])
 # Smooth isolated direction switches in hand corrections, in the local object frame.
 from scipy.ndimage import median_filter
 if h==0 and k in ['pour','scoop']:
  P=w.d['tray_P'];R=w.d['tray_R'];v=cont(w.d['tray_v']);t=(x-P[:,None])@R
  print(k,'tray local',np.percentile(t[:,:778,2].min(1),[10,50,90]),np.percentile(t[:,:778,2].max(1),[10,50,90]),flush=True)
  dt=(d[:,None]@R)[:,0];print('delta local',np.round(np.percentile(dt,[5,50,95],axis=0),1),flush=True)
  dt=median_filter(dt,size=(9,1),mode='nearest')
  d=(dt[:,None]@R.transpose(0,2,1))[:,0]
 d=gaussian_filter1d(median_filter(d,size=(5,1),mode='nearest'),1.1,axis=0,mode='nearest')
 x+=d[:,None]
 return x,ids
def process(k,h,s,w):
 st=time.time();x,ids=start(k,h,s,w);N=len(x);A=s.A;orig=x.copy();src=x.copy()
 v=mult(s.S,x);up=np.maximum(0,w.base+.36-(v@w.n).min(1));x+=up[:,None,None]*w.n
 del v
 # Keep tracked wrist fixed during local contact projection. Use the actual surface after proxy registration.
 for i in range(6):
  idx=np.arange(N) if i==0 else idx
  if not len(idx):break
  a=x[idx];v=mult(s.S,a);d,depth=w.proj(v,idx,.27)
  ok=depth.max(1)>.025
  if i in [0,5]:print('projection',i,ok.sum(),np.percentile(depth.max(1),[50,90,100]).round(2),flush=True)
  idx=idx[ok];d=d[ok];depth=depth[ok];a=a[ok]
  if not len(idx):break
  u=mult(s.S.T,d)/np.maximum(.84,mult(s.S.T,cont(depth[...,None]>.0001)))
  diff=spread(A,u,6 if i<2 else 3,.075)
  a+=diff*1.01+u*.42
  dv=a-src[idx];a+=.12*(mult(A,dv)-dv);x[idx]=a
 x,q=selfclear(s,x,ids,True)
 dm=np.linalg.norm(x-orig,axis=2);print('shift',np.percentile(dm,[95,99,100]).round(1),round(time.time()-st,2),flush=True)
 np.savez(k+'/aux/tight%d.npz'%h,x=x,q=q)
 check(k,h,s,w,np.arange(0,N,12),x[::12])
if __name__=='__main__':
 for k in sys.argv[1:]:
  w=World(k)
  for h in [0,1]:process(k,h,Hand(k,h),w)

