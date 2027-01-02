from marks import *
from anno import *
import torch as t
import time
t.set_num_threads(5);t.set_num_interop_threads(1)
np.set_printoptions(precision=2,suppress=True)
def tt(a):return t.as_tensor(a,dtype=t.float32)
def n(x):return t.linalg.vector_norm(x,dim=-1)
def nn(x):return x/n(x)[...,None].clamp_min(1e-6)
def dp(a,b):return (a*b).sum(-1)
def hub(x,delta=6.):return 2*(delta**2)*((1+(x/delta)**2).sqrt()-1)
def clamp(x):return t.relu(x)
def sq(x):return x*x
def gen_initial():
 h=((ids>434)&(ids<727)).astype(int)
 iph=np.arange(N)
 hl=j[iph,h];hr=j[iph,1-h]
 pa=hl.mean(1);pa+=.23*(hl[:,4]-hl[:,[6,10]].mean(1))
 q=(hr[:,[3,4]].mean(1)+hr[:,[7,8,11,12]].mean(1))*.5
 A=nt(pa-q)
 # upright displaced during non-contact release
 s=np.zeros(N,bool);C=q.copy();L=pa.copy();LM=np.zeros((N,2));CM=np.zeros((N,2))
 P=np.load('anchors.npy');P[:,:3]-=T[marks[:,0].astype(int)-offset,0,2,:3]*(-7)
 P[:,3:]+=T[marks[:,0].astype(int)-offset,0,2,:3]*25
 for lo,hi in [(408,460),(705,785),(1065,1095)]:
  k=(ids>=lo)&(ids<=hi);ix=(marks[:,0]>=lo)&(marks[:,0]<=hi)
  idx=np.arange(lo,hi+1)-offset
  M=np.column_stack([np.interp(ids[idx],marks[ix,0],p)for p in P[ix].T])
  K=np.column_stack([np.interp(ids[idx],marks[ix,0],p)for p in marks[ix,1:].T])*2.
  C[k]=M[:,:3];L[k]=M[:,3:];LM[k]=K[:,2:];CM[k]=K[:,:2];s[k]=True
 # blend priors
 A[s]=nt(L[s]-C[s]);C=gf(C,1,axis=0);A=nt(gf(A,1,axis=0))
 return h,pa,q,A,C,L,s,LM,CM
h,pa,q,A,C,L,s,LM,CM=gen_initial()
for i in np.flatnonzero(occupied):
 o,d=ray(i,guide[i,:2],0)
 C[i]=o+d*((C[i]-o)@d+13)
 A[i]=nt(pa[i]-C[i])
X0=np.stack([C,C+A*148],axis=1);X=tt(X0).requires_grad_(True)
data=np.load('obs.npz');pts=data['points'];pix=data['pix']
iidx=np.arange(N);hands=j[iidx,h];ph=j[iidx,1-h]
g3=tt(pts);gmask=tt((pts[:,:,1]>300)&(pts[:,:,1]<1300));gm1=tt(LM);gm0=tt(CM)
G=tt(j.reshape((N,-1,3)));Gc=tt(hands);Gt=tt(ph)
Ts=tt(T);Ks=tt(K);Ds=tt(D);rs=tt(roots);V=tt(verts.reshape((N,-1,3))[:,::7].copy())
xx=tt(pa);q0=tt(q);ca=tt(C);la=tt(L);ang=tt(A)
infl=tt((~s).astype(float));sw=1-infl;cg=tt(guide);co=tt(occupied)
def project_t(x,e):
 y=(Ts[:,e,:3,:3]@x.unsqueeze(-1)).squeeze(-1)+Ts[:,e,:3,3];radius=n(y[:,:2]);z=t.atan2(radius,y[:,2]);b=z*z
 q=z*(1+b*(Ds[e,0]+b*(Ds[e,1]+b*(Ds[e,2]+b*Ds[e,3]))))/radius.clamp_min(.001)
 return y[:,:2]*q[:,None]*Ks[e,:2]+Ks[e,2:]-rs[:,e]
# visible logo nearest white cap
def mklogo():
 logos=pix[:,:,1]; xy=np.array([[cam(i,C[i],e)for e in (0,1)]for i in range(N)])[:,:,None]
 valid=(np.linalg.norm(logos-xy,axis=-1)<60)&(logos[...,0]>0)
 num=valid.sum(-1)
 obs=(logos*valid[...,None]).sum(-2)/np.maximum(1,num[...,None])
 return tt(obs),tt(num>=8)
lo,ls=mklogo()
def rad(y):
 # longitudinal offset from seated cap centre towards base. outer bevel near cap and cylindrical label.
 return 15.8-2.3*((y-8)/5).clamp(0,1)+16.3*((y-16)/39).clamp(0,1)-1.8*((y-171)/12).clamp(0,1)
def dist(p,c,a):
 d=p-c[:,None];y=dp(d,a[:,None]);r=n(d-y[...,None]*a[:,None])
 return r,y
def sdf(p,c,a,margin):
 r,y=dist(p,c,a);return t.maximum(t.maximum(r-rad(y),-8.5-y),y-184.)-margin
w_j=tt([8,7,7,6,5,7,6,6,5,8,6,5,5,7,6,5,5,7,6,5,5]*2)
Tact=np.log1p(np.maximum(adc,0))
th=(Tact-np.percentile(Tact,7,axis=0))/(np.percentile(Tact,94,axis=0)-np.percentile(Tact,7,axis=0)+1e-6)
tact=gf(np.clip(th,0,1).mean(2),1,axis=0);tact0=tt(tact[iidx,h]);tact1=tt(tact[iidx,1-h])
def loss(m=0,ret=False):
 c=X[:,0];v=X[:,1]-c;a=nn(v);b=c+a*116
 r,y=dist(g3,c,a)
 w3=gmask*(y>50)*(y<176)*(r<67)
 L3=((hub(r-29.8,4)+.8*hub(clamp(82-y)+clamp(y-150),4))*w3).sum(1)/(w3.sum(1)+3)
 # thumb, index & middle finger groups
 rc,yc=dist(Gc,c,a);rt,yt=dist(Gt,c,a)
 top=(t.stack([((rt[:,idx]-20).square()+clamp(yt[:,idx]-15).square()+clamp(-15-yt[:,idx]).square()).min(1).values for idx in [[3,4],[6,7,8],[10,11,12]]],1)+.01).sqrt()
 side=(t.stack([((rc[:,idx]-36).square()+clamp(yc[:,idx]-185).square()+clamp(62-yc[:,idx]).square()).min(1).values for idx in [[3,4],[6,7,8],[10,11,12],[14,15,16]]],1)+.01).sqrt()
 collision=clamp(-sdf(G,c,a,w_j)).square().sum(1)*.6
 if m:collision+=clamp(-sdf(V,c,a,0.8)).square().sum(1)*.32
 reg=(n(v)-148).square()*4
 d0=v-v.mean(0)
 d1=X[1:]-X[:-1];d2=d1[1:]-d1[:-1]
 temporal=1.8*hub(d2,4).sum()+.025*hub(d1,6).sum()
 base=hub(c-ca,9).sum(1)*(.15*infl+.35*sw)+hub((a-ang)*130,15).sum(1)*.014
 radial=n((xx-c)-dp(xx-c,a)[:,None]*a); lax=dp(xx-c,a)
 grip=(.28*radial.square()+.2*sq(clamp(lax-184)+clamp(107-lax)) + (.3+tact0)*hub(side,5).sum(1))*(1-.9*sw)
 lcap=(.30+.85*tact1)*hub(top,5).sum(1)*infl*(1-.92*co)
 rgbreg=sw*(.25*hub(project_t(c,0)-gm0).sum(1)+.10*hub(project_t(b,0)-gm1).sum(1)+.15*hub(b-la).sum(1))
 logo=0
 for e in (0,1):
  yp=project_t(c-7*a,e);logo=logo+.30*ls[:,e]*hub(clamp(n(yp-lo[:,e])-7),5)
 guide2d=co*(.32*hub(project_t(c,0)-cg[:,:2],9).sum(1)+.72*hub(project_t(c+a*58,0)-cg[:,2:],8).sum(1))
 ls0=[reg,base,collision,grip,lcap,2.4*L3,rgbreg,logo,guide2d]
 if ret:return np.round(t.stack(ls0).detach().mean(1).numpy(),2),round(temporal.item()/N,1)
 return sum(ls0).sum()+temporal
def save():
 x=X.detach().numpy();a=nt(x[:,1]-x[:,0]);np.savez('track.npz',ids=ids,C=x[:,0],A=a,P=x[:,1],init=X0,tact=tact,holder=h,sw=s)
if __name__=='__main__':
 start=time.time();print('init',loss(1,True),flush=True)
 for M,it in [(0,95),(1,80)]:
  optim=t.optim.LBFGS([X],lr=1.,max_iter=it,history_size=12,line_search_fn='strong_wolfe',tolerance_change=0.001)
  def closure():
   optim.zero_grad();l=loss(M);l.backward();return l
  optim.step(closure);save();print(M,loss(M,True),time.time()-start,flush=True)

