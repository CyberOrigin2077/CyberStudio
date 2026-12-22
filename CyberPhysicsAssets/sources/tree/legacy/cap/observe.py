from geom import *
import multiprocessing as mp
s=np.load(root/'stereo_world_mm.npz');xyz=s['points_world_mm'];sh=s['offsets']
def masks(i,e):
 im=eye(i,e)
 h,s,v=cv2.split(cv2.cvtColor(im,cv2.COLOR_BGR2HSV))
 green=(h>34)&(h<95)&(s>60)&(v>22)&(v<186)
 logo=(h>42)&(h<90)&(s>58)&(v>138)
 solid=((h<37)&(v>113)&(s>=26))|(v>=220)
 return [green,logo,solid]
def obs(i):
 np.random.seed(i);f=ids[i];pc=xyz[sh[f]:sh[f+1]]; mask=[]
 pts=[];rgb=[];K=64
 for e in (0,1):
  vv=np.rint(cam(i,pc,e)).astype(int)
  valid=(vv[:,0]>=2)&(vv[:,1]>=2)&(vv[:,0]<678)&(vv[:,1]<538)
  y,x=vv[:,1].clip(0,539),vv[:,0].clip(0,679)
  values=[]
  for t,m in enumerate(masks(i,e)[:2]):
   a=cv2.morphologyEx(m.astype(np.uint8),cv2.MORPH_OPEN,np.ones((3,3),np.uint8))
   ix=np.argwhere(a>0)[:,::-1]
   if len(ix)>0:
    ix=ix[np.random.choice(len(ix),K,replace=len(ix)<K)]
   else:ix=np.zeros((K,2))
   values.append(ix)
   if t==0:mask.append(valid&(a[y,x]!=0))
  rgb.append(values)
 pick=mask[0]|mask[1]
 c=pc[pick]
 z=np.zeros((K,3))
 if len(c):z[:min(K,len(c))]=c[np.random.permutation(len(c))[:K]]
 return z,np.array(rgb),len(c)
if __name__=='__main__':
 with mp.Pool(4)as pool:vals=pool.map(obs,range(N))
 x,p,n=map(np.array,zip(*vals));np.savez('obs.npz',points=x,pix=p,count=n)
 for i in range(4,N,30):
  a=x[i][x[i,:,0]!=0];print(i+offset,n[i],np.median(a,axis=0).round() if len(a) else '-',np.std(a,axis=0).round() if len(a) else '-')

