from solve import *
from scipy.spatial.transform import Rotation
from scipy.ndimage import map_coordinates
from scipy.interpolate import interp1d
sc=c.CDLL(str(root/'map.so'));sc.score.argtypes=[I,I,I,D,D,D,D,D,D,D,c.c_float,D,D];sc.score.restype=None
def unit(q):return q/np.maximum(.00001,np.linalg.norm(q,axis=-1,keepdims=True))
def grid(w):
 w.fields=[]
 for j,t,P,R in w.parts:
  if not j.endswith('_guard') and j+'_guard_v' in w.d:continue
  lo=t.v.min(0)-12;hi=t.v.max(0)+12;delta=np.clip(np.prod(hi-lo)**(1/3)/99.,1.,3.)
  shape=np.ceil((hi-lo)/delta).astype(int)+1
  x=cont((np.indices(shape).reshape(3,-1).T*delta+lo)[None]);fld=np.zeros(x.shape[1],'f');u=np.zeros_like(x)
  PP=np.zeros((1,3),'f');RR=np.eye(3,dtype='f')
  cc.project(t.h,1,len(fld),p(x),p(PP),p(RR),12.,p(u),p(fld))
  w.fields.append((P,R,cont(12.-fld),cont(lo),cont(shape),1./delta))
def sleeve(x,w,h,cam):
 # Construct the unmeasured forearm behind the measured wrist, tangent to the support.
 a=x[:,778:794].copy();mid=a.mean(1);r=a-mid[:,None];tgt=x[:,-17:-1].mean(1)-mid
 z=unit(np.cross(r,np.roll(r,-1,axis=1)).sum(1));z*=np.where((z*tgt).sum(1)>0,1.,-1.)[:,None]
 tgt=unit(tgt-(tgt@w.n)[:,None]*w.n)
 side=cam['E'][:,:,0]*(1 if h else -1);side=unit(side-(side@w.n)[:,None]*w.n)
 tgt=unit(.70*tgt+.30*side+.16*w.n)
 axis=np.cross(z,tgt);angle=np.arccos(np.clip((z*tgt).sum(1),-1,1))
 axis=unit(axis);angle=np.minimum(angle,1.80)
 direction=z;prev=np.zeros_like(mid);center=mid.copy();last=0;radius=np.linalg.norm(r,axis=2).mean(1)
 for j,(l,scale) in enumerate(zip([2,11,13,15,16,18,20,21,39,44,47,51,85,165,300,390],[1.,.99,1,1.10,1.11,1.11,1.11,1.11,1.12,1.15,1.29,1.4,1.49,1.63,1.68,1.71])):
  t=np.minimum(1,l/(45+angle*38));V=Rotation.from_rotvec(axis*(angle*t)[:,None]).as_matrix()
  target=np.einsum('ijk,ik->ij',V,z);v=unit(target+direction)
  center+=(l-last)*v;direction=target;last=l
  q=r@V.transpose(0,2,1)
  q=(1-t[:,None,None])*q+t[:,None,None]*unit(q)*radius[:,None,None]
  y=center[:,None]+q*scale
  lift=np.maximum(0,w.base+1.-(y@w.n).min(1))
  y+=lift[:,None,None]*w.n
  x[:,778+16*j:794+16*j]=y
 x[:,-1]=x[:,-17:-1].mean(1);return x
def initial(k,h,s,w,ids):
 cam=dict(np.load(k+'/camera.npz'));x=np.load(k+'/aux/pre%d.npz'%h)['x'].copy()
 raw0=raw(k,h);x[:,778:]=raw0[:,778:]
 if k=='key' and h==1:
  f=cam['ids'];sel=(f>1022)&(f<1041);x[sel]=interp1d(f[~sel],x[~sel],axis=0)(f[sel])
 x=sleeve(x,w,h,cam)[ids];cen=x[:,:778].mean(1);view=unit(cen-cam['C'][ids])
 q=x.copy()
 for _ in range(6):q=mult(s.A,q)
 a=np.arange(0,778,6);rd=np.minimum(np.linalg.norm((q-x)[:,a],axis=2),6.0);centers=x[:,a]+unit((q-x)[:,a])*rd[...,None]
 centers=cont(centers);radius=cont(rd+.65);level=((x[:,:794]@w.n).min(1)-w.base)
 def cost(shift):
  shift=cont(shift);n,l=shift.shape[:2];acc=np.zeros((n,l),'f')
  for P,R,field,start,shape,step in w.fields:
   PP=cont(P[ids]);RR=cont(R[ids]);sc.score(n,len(a),l,p(centers),p(PP),p(RR),p(shift),p(field),p(start),p(shape),step,p(radius),p(acc))
  d=np.minimum(0.,level[:,None]+shift@w.n-.35)
  axial=(view[:,None]*shift).sum(2)
  penalty=(shift*shift).sum(2)-.815*axial**2
  return acc+8.*d*d+.09*penalty
 n=len(ids);xyz=np.mgrid[-4:5,-4:5,-4:5].reshape(3,-1).T*12.
 D=cont(np.concatenate([np.broadcast_to(xyz,(n,len(xyz),3)),view[:,None]*np.arange(-78,79,5)[None,:,None]],axis=1))
 prev=None;norm=np.arange(n);keep=5
 for step in [None,5.5,2.4,1.1]:
  if step:
   jitter=np.mgrid[-1:2,-1:2,-1:2].reshape(3,-1).T*step
   D=cont((top[:,:,None]+jitter).reshape(n,-1,3))
  val=cost(D);idx=np.argsort(val,1)[:,:keep];top=D[norm[:,None],idx]
  if step==None:before=val[:,364];first=val.min(1)
 # Select temporally coherent corrections using forward and backward neighbour candidates.
 core=top[:,0];wide=np.stack([np.roll(core,j,0) for j in range(-4,5)],axis=1)
 D=cont(np.concatenate([top,wide,gaussian_filter1d(core,1.35,axis=0)[:,None],np.zeros((n,1,3))],axis=1))
 val=cost(D);acc=val[0];back=[]
 for i in range(1,n):
  transition=acc[:,None]+.72*np.square(D[i-1,:,None]-D[i,None]).sum(2)
  back.append(transition.argmin(0));acc=val[i]+transition.min(0)
 path=[acc.argmin()]
 for b in back[::-1]:path.append(b[path[-1]])
 correction=D[norm,path[::-1]];correction=gaussian_filter1d(correction,.78,axis=0,mode='nearest')
 print(k,h,'translation mm',np.percentile(np.linalg.norm(correction,axis=-1),[50,90,100]).round(1),'cost',np.median(before).round(1),np.median(val.min(1)).round(1),flush=True)
 return x+correction[:,None],correction
if __name__=='__main__':
 for k in sys.argv[1:]:
  w=World(k);st=time.time();grid(w);print(k,'grid',round(time.time()-st,1),flush=True)
  for h in range(2):
   s=Hand(k,h);N=len(np.load(k+'/camera.npz')['ids']);ids=np.arange(N)
   xx=[];dd=[]
   for i in range(0,N,450):
    x,d=initial(k,h,s,w,ids[i:i+450]);xx.append(x);dd.append(d)
   x=np.concatenate(xx);d=np.concatenate(dd)
   np.savez(k+'/aux/aligned%d.npz'%h,x=x,d=d)
   check(k,h,s,w,ids[::13],x[::13]);print('elapsed',round(time.time()-st,2),flush=True)

