import numpy as np,cv2
from geom import *
def dots(i,verbose=0):
 x=cv2.imread('top/%04d.jpg'%i);u=cv2.cvtColor(x,cv2.COLOR_BGR2HSV)
 m=(np.min(x,axis=2)>238).astype(np.uint8); m[0:75]=0;m[440:]=0
 dm=cv2.distanceTransform(m,cv2.DIST_L2,5)
 peak=((dm==cv2.dilate(dm,np.ones((31,31),np.float32)))&(dm>10))
 t=[]
 for y,x0 in zip(*np.where(peak)):
  if any((x0-a)**2+(y-b)**2<300 for a,b,r in t):continue
  t.append((x0,y,round(dm[y,x0])))
 return t
if __name__=='__main__':
 for f in [570,750,975,1230,1455,1620,1680,1845,2061,2241,2430,2580,2730,2880,3000,3150,3324,3510,3660,3840,3921]:
  print(f,' '.join('%d,%d/%d'%(a,b,d) for a,b,d in dots(f) if d>=14))

