from geom import *
wt=[];wp=[];wg=[]
for h,side in enumerate(['cwl','cwr']):
 d=[];prev=None
 for i,f in enumerate(ids):
  rgb=cv2.imread(f'wr/{side}{f}.jpg');x=cv2.cvtColor(rgb,cv2.COLOR_BGR2GRAY);x=x[32:260,58:408]
  h1,s,v=cv2.split(cv2.cvtColor(rgb,cv2.COLOR_BGR2HSV))
  green=((h1>38)&(h1<98)&(s>58)&(v>20)&(v<210))
  if prev is None:d.append([0,0,green.mean()]);prev=x;continue
  a=cv2.goodFeaturesToTrack(prev,65,.015,7)
  m,b,_=cv2.calcOpticalFlowPyrLK(prev,x,a,None,winSize=(15,15),maxLevel=2)
  flow=np.linalg.norm((m-a)[b==1],axis=-1)
  z=np.percentile(flow,65) if len(flow)>=7 else 0
  d.append([z,np.mean(cv2.absdiff(x,prev)),green.mean()]);prev=x
 wt.append(d)
wr=np.array(wt).transpose(1,0,2)
np.save('wr_obs.npy',wr)
print(np.percentile(wr,[5,50,90,99],axis=0))

