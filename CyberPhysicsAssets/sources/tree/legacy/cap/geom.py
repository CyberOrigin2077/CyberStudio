from base import *
roots=np.load('roots.npy')
def ray(i,px,e):
 a,b,c,d=D[e]
 x=(np.asarray(px)+roots[i,e]-K[e,2:])/K[e,:2];r=np.linalg.norm(x,axis=-1);q=r.copy()
 for _ in range(8):
  u=q*q
  q=q-(q*(1+u*(a+u*(b+u*(c+u*d))))-r)/(1+u*(3*a+u*(5*b+u*(7*c+9*d*u))))
 y=np.concatenate([x*(np.sin(q)/np.maximum(r,1e-9))[...,None],np.cos(q)[...,None]],axis=-1)
 A=T[i,e,:3,:3]; O=-T[i,e,:3,3]@A
 return O,y@A
def tri(i,p,q):
 o,u=ray(i,p,0);a,v=ray(i,q,1);w=a-o;d=(u*v).sum(-1);s=(u*w).sum(-1);t=(v*w).sum(-1);x=(s-d*t)/(1-d*d);y=(d*s-t)/(1-d*d);X=o+u*x[...,None];Y=a+v*y[...,None];return (X+Y)*.5,np.linalg.norm(X-Y,axis=-1)
def cam(i,x,e=0):return project(x,i,e)-roots[i,e]
def eye(i,e=0):return cv2.imread(f'eye/{e}_{i+offset}.jpg')
def axisfit(i,a,b):
 x,err=tri(i,a,b);d=np.linalg.norm(x[1:]-x[0],axis=-1);print(i+offset,np.round(x,1),np.round(err,1),np.round(d,2))
 print('hands',j[i].mean(1).round(1));print('radius',np.linalg.norm(x[1]-x[2])/2)
 return x
if __name__=='__main__':
 a=axisfit(430-116,[[92,183],[240,178],[207,264],[347,213],[313,298],[371,267]],[[84,193],[226,181],[196,268],[333,211],[305,296],[368,265]])
 b=axisfit(750-116,[[179,10],[136,183],[264,174],[153,315],[270,308],[212,370]],[[142,25],[110,198],[237,177],[133,321],[255,308],[204,378]])
 print('dim',[(np.linalg.norm(x[3]-x[4]),np.linalg.norm(x[1]-x[3])) for x in [a,b]])

