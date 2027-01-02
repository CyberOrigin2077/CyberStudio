from geom import *
# Manually marked apparent cap and label centres in the 340x270 display images; Y-up world in mm, no object scaling.
marks=np.array([
[408,178,129,154,154],[410,168,123,150,157],[413,114,94,136,161],[416,89,86,139,151],[419,69,86,143,136],[422,50,91,141,125],[425,48,92,140,124],[428,44,96,137,121],[431,51,89,146,118],[434,67,75,152,125],[437,92,64,166,125],[440,104,68,175,125],[443,114,72,185,131],[446,117,83,192,137],[449,112,96,196,140],[452,119,107,203,144],[455,124,110,208,143],[460,135,117,214,144],
[705,151,127,197,169],[710,208,82,215,170],[715,182,51,188,152],[720,158,46,193,137],[725,146,23,181,119],[730,100,22,146,106],[735,84,23,128,110],[740,52,23,100,110],[745,45,7,88,110],[750,89,4,103,120],[755,171,38,132,130],[760,216,81,153,138],[765,216,108,157,143],[770,220,112,164,150],[775,218,115,163,151],[780,217,121,168,152],[785,218,122,164,152],
[1065,203,106,154,154],[1070,163,92,145,152],[1075,70,67,127,131],[1080,72,60,144,129],[1085,88,55,157,127],[1090,111,56,166,119],[1095,115,69,176,134]],float)
def lookup(i,u,v,depth0=350):
 e0,e1=[cv2.cvtColor(eye(i,e),cv2.COLOR_BGR2GRAY) for e in [0,1]]
 o,d=ray(i,[u,v],0)
 step=np.arange(190,590,.8)
 cand=o+d*step[:,None]
 v0=cam(i,cand,1)
 a=np.arange(-26,27,3)
 yy,xx=np.meshgrid(a,a);pts=np.array([xx.ravel(),yy.ravel()]).T
 p0=cv2.remap(e0,np.float32(([u,v]+pts)[None]),None,cv2.INTER_LINEAR).astype(float).ravel()
 p1=cv2.remap(e1,np.float32(v0[:,None]+pts[None]),None,cv2.INTER_LINEAR).astype(float)
 q=np.mean(np.minimum(abs(p0-p1),55),axis=1)+.01*abs(step-depth0)
 k=q.argmin();return cand[k],q[k],step[k]
if __name__=='__main__':
 out=[]
 for f,x,y,u,v in marks:
  i=int(f)-offset
  C,ce,dc=lookup(i,x*2,y*2)
  L,le,dl=lookup(i,u*2,v*2)
  print(int(f),C.round().astype(int),round(ce,1),int(dc),L.round().astype(int),round(le,1),int(dl),round(np.linalg.norm(C-L)))
  out.append([*C,*L])
 np.save('anchors.npy',np.array(out))
