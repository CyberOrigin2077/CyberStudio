from geom import *
from scipy.spatial import cKDTree
from scipy.optimize import least_squares
def work():
 s=np.load('data/03_processed/stereo_world_mm.npz');u=s['points_world_mm'];u=u[(u[:,1]>690)&(u[:,1]<729)][::10]
 for i in range(3):
  r=least_squares(lambda x:x[0]*(u[:,0]+700)+x[1]*(u[:,2]+570)+x[2]-u[:,1],np.array([.0,.0,708.0]),loss='cauchy',f_scale=3,diff_step=1e-3)
  u=u[np.abs(r.fun)<6]
 print('plane',r.x)
 candidates=[]
 for i in range(90,3870,15):
  l=cv2.imread('top/%04d.jpg'%i);rr=cv2.imread('top/%04dR.jpg'%i)
  if l is None or rr is None: continue
  def masks(im):
   b,g,r=cv2.split(im.astype(np.int16))
   skin=((b.astype(float)>g*1.12)&(r>g+2)&(b>24)&(b>r*.83)&(g<140)).astype('uint8')
   white=(np.min(im,2)>222).astype('uint8')
   return skin,white
  for k,(L,R) in enumerate(zip(masks(l),masks(rr))):
   U=np.zeros(l.shape[:2],'uint8');U[130:385,130:610]=1
   if k==1:
    for h in [0,1]:
     coords=projecttop(V[i,h],C[i]).astype(np.int32)
     cv2.fillConvexPoly(U,cv2.convexHull(coords),0)
   L=L*U;R=R*U
   if min(L.sum(),R.sum())<1100:continue
   cs=[]
   for o in range(-3,17):
    q=(np.roll(R,o,1)*L).sum()
    cs.append(q/(L.sum()+R.sum()-q))
   x=np.argmax(cs)-3
   if 0<x<15 and max(cs)>(.45 if k==0 else .65):
    c2=-T[i,1,:3,:3].T@T[i,1,:3,3]
    m=-(c2-C[i])[0]
    h=x*(C[i,1]-711)/(m+x)
    candidates.append([i,k,x,h,max(cs)])
 c=np.array(candidates);np.savetxt('stereo_height.csv',c,delimiter=',',header='frame,kind,disparity_mm,height_mm,iou')
 for k in [0,1]:
  ids=c[:,1]==k
  if k==0: ids&=c[:,0]<1600
  if ids.sum():print(k,ids.sum(),np.percentile(c[ids,3],[5,25,50,75,95]),'overlap',np.median(c[ids,4]))
 np.savez('table.npz',plane=r.x,data=c)
if __name__=='__main__':work()
