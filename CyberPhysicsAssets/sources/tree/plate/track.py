from geo import *
from multiprocessing import get_context
s=Data('plate')
def pack(i):
 top=s.top(i,18)
 edge=[];imall=[]
 for e,im in enumerate(top):
  b,g,r=im.transpose(2,0,1);mask=((g>155)&(r>170)&(b>115)).astype('uint8')
  cs,_=cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_NONE)
  q=np.concatenate([c[:,0] for c in cs if len(c)>220],0).astype(float)
  edge.append(q);imall.append(mask)
 y,x=np.ogrid[-50:51,-50:51];r=np.sqrt(x*x+y*y)
 a=np.float32((r>40)&(r<45.5));b=np.float32((r>=45.5)&(r<51))
 z=cv2.filter2D(cv2.resize(np.float32(imall[0]+imall[1])/2.,(310,245),interpolation=cv2.INTER_AREA),-1,a/a.sum()-b/b.sum())
 z[:45]=z[-46:]=-99;z[:,:54]=z[:,-54:]=-99
 y,x=np.unravel_index(z.argmax(),z.shape)
 q=np.array([x*2+.5,y*2+.5,91.])
 k=np.vstack(edge)
 for tol in [8,5,3]:
  m=abs(np.linalg.norm(k-q[:2],axis=1)-q[2])<tol
  if m.sum()<40:break
  q=least_squares(lambda w:np.r_[np.linalg.norm(k[m]-w[:2],axis=1)-w[2],(w[2]-91.)*2],q,loss='soft_l1').x
 # save candidates near fitted limb and retrieve true source pixels
 obs=[]
 for e,pts in enumerate(edge):
  p=pts[abs(np.linalg.norm(pts-q[:2],axis=1)-q[2])<5][::3];t=np.c_[p[:,0]-310,245-p[:,1],np.full(len(p),18)]
  obs.append(s.uv(i,t,e))
 np.savez(s.p/f'edges/{s.ids[i]}.npz',l=obs[0],r=obs[1])
 return [s.ids[i],q[0]-310,245-q[1],q[2],z[y,x],m.sum()]
if __name__=='__main__':
 (s.p/'edges').mkdir(exist_ok=True)
 with get_context('fork').Pool(5)as pool:tab=np.array(pool.map(pack,range(s.n),chunksize=4))
 np.save(s.p/'plate_obs.npy',tab)
 print('clean stats',np.percentile(tab[tab[:,4]>.61],[5,50,95],axis=0));print(tab[::14].round(2))
