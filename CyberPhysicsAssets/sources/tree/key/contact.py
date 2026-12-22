from export import *
from scipy.interpolate import PchipInterpolator as Pchip
from collide import Tree
def sheet2(s,fs,name,raw=0,scale=.5,ncol=6):
 a=[]
 for f in fs:
  i=f-s.first
  if not raw:im=s.top(i,57.,580,500)[0]
  else:im=s.img(i)[0][80:700,60:930]
  im=cv2.resize(im,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA);cv2.putText(im,str(f),(6,18),0,.55,(0,240,255),2,cv2.LINE_AA);a.append(im)
 while len(a)%ncol:a.append(np.zeros_like(a[0]))
 cv2.imwrite(s.k+'/qa/'+name+'.jpg',np.vstack([np.hstack(a[j:j+ncol]) for j in range(0,len(a),ncol)]),[1,82])
if __name__=='__main__':
 for k in ['spatula','box']:
  s=Data(k)
  for j,a in enumerate(np.array_split(s.ids[::12],2)):
   sheet2(s,a,'A'+str(j),1,.345,5)
  sheet2(s,s.ids[::15],'tops',0,.43,6)
  for f in s.ids[::36]:
   i=f-s.first
   d=np.load(s.ps/f'{f}.npz');q=s.loc(d['xyz']);b,g,r=d['color'].astype(float).T;mask=(r>161)&(b>122)&(abs(q[:,1])<116)&(abs(q[:,0])<88)&(q[:,2]>0);a=q[mask,2]
   print(k,f,'handLR',np.rint(s.jt[i,:,[4,8]].mean(0)).astype(int).ravel(),'height',np.round(np.percentile(a,[10,50,90])) if len(a)>0 else None,'mode',np.argmax(gf(np.histogram(a,np.arange(0,360))[0].astype(float),2)))

