from knife_fit import *
from scipy.ndimage import median_filter
def blend(x,a,b):
 u=np.clip((x-a)/(b-a),0,1);return (3-2*u)*u*u
def angles(F):
 a=F[:,:,0]; y=np.arctan2(a[:,0],a[:,2]); p=np.arcsin(a[:,1]);Q=knife_frame(y,p,0.)
 r=np.arctan2((Q[:,:,2]*F[:,:,1]).sum(1),(Q[:,:,1]*F[:,:,1]).sum(1))
 return np.stack((y,p,r),-1)
def solve():
 x=fit()
 Hraw,Fraw=defpose(x);ii=np.arange(n);H=gf(Hraw,1.1,axis=0)
 ang=gf(angles(Fraw),1.35,axis=0)
 h0=[-1018.,724.0,-629.]; h1=[-934.,724.,-634.]
 yaw,pitch,roll=ang.T.copy()
 target=np.array([[0,.03,.023,1.57],[174,.03,.023,1.57],[185,.178,.02,1.23],[204,.105,-.05,.79],[214,.065,-.08,.28],[224,.10,.15,.9],[234,.03,.22,1.50],[246,-.16,.12,1.49],[259,.16,.05,.83],[276,.38,-.05,.04]])
 aa=interp(target)[:277];yaw[:277],pitch[:277],roll[:277]=aa.T
 p=interp([[3808,*ang[3808]],[3825,.21,-.13,.91],[3837,-.15,-.15,1.21],[3849,-.055,-.12,1.35],[3862,-.205,.02,1.57],[3978,-.205,.02,1.57]])
 yaw[3808:],pitch[3808:],roll[3808:]=p[3808:].T
 w=blend(ii,173,214)[:,None];H=(1-w)*h0+w*H
 w=blend(ii,3834,3866)[:,None];H=(1-w)*H+w*h1
 pitch[275:3806]=np.clip(pitch[275:3806],-.58,.32)
 roll[275:3806]=np.clip(roll[275:3806],-.83,.83)
 F=knife_frame(yaw,pitch,roll)
 pre=clearance(H,F);xcut=stroke[:,1].astype(int)
 best_pitch_correction=np.median(pre[xcut])/161.
 pitch[275:3806]-=best_pitch_correction
 F=knife_frame(yaw,pitch,roll);p0=clearance(H,F)
 active=np.zeros(n)
 for ai,mi,ci,di in stroke:
  active=np.maximum(active,blend(ii,ai+(mi-ai)*.35,mi)*blend(di-ii,0,di-ci))
 target=np.maximum(.65,p0*(1-active))
 for _ in range(6):
  F=knife_frame(yaw,pitch,roll)
  c=clearance(H,F);g=clearance(H,knife_frame(yaw,pitch+.001,roll))
  v=(target-c)/np.maximum(np.abs(g-c)*1000,50)
  pitch+=np.clip(v,-.08,.08)*blend(ii,204,245)*blend(3844-ii,0,34)
 F=knife_frame(yaw,pitch,roll);uv1,uv2=projection(H,F,ii);kd=unit(uv2-uv1)
 l=np.load('lines.npy');ix=l[:,0].astype(int)
 a,b=l[:,1:3],l[:,3:5];d=b-a;length=np.linalg.norm(d,axis=1)
 di=unit(d);di*=np.sign(-di[:,1,None]);e2=np.stack((di[:,1],-di[:,0]),-1)
 center=(a+b)/2;prj=(center-uv1[ix]);along=(prj*kd[ix]).sum(1)
 errN=(prj*e2).sum(1);errT=((center-uv2[ix])*e2).sum(1)
 dirgap=(kd[ix]*e2).sum(1)
 sel=(along>-20)&(along<205)&(abs(errN)<26)&(abs(errT)<65)&(abs(dirgap)<.31)
 weight=length**1.6*np.exp(-.5*((errN/14)**2+(errT/41)**2+(dirgap/.23)**2))*sel
 val=(errT+.15*errN)/210.;out=np.zeros(n);confidence=np.zeros(n)
 for i in np.unique(ix[sel]):
  a=(ix==i)&sel;k=np.argmax(weight[a]);w=weight[a][k]
  if w>40:out[i]=np.clip(val[a][k],-.3,.3);confidence[i]=min(1.,w/370.)
 ls=gf(out*confidence,3.7)/(.015+gf(confidence,3.7));ls=gf(median_filter(ls,7),2.5)
 def line_error(F):
  ix=obs[:,0].astype(int);u,v=projection(H,F,ix)
  di=unit(v-u);N=np.stack([di[:,1],-di[:,0]],1);return ((obs[:,1:3]-u)*N).sum(1)
 err0=line_error(F)
 yaw+=ls*blend(ii,260,292)*blend(3825-ii,0,35)
 err1=line_error(knife_frame(yaw,pitch,roll))
 fi=obs[:,0].astype(int);train=(np.arange(len(fi))%4!=3)
 adj=gf(np.interp(ii,fi[train],(err1/187)[train],left=0,right=0),6)*.8
 yaw+=adj
 roll*=1.-active*.6
 F=knife_frame(yaw,pitch,roll);H[:,1]+=np.maximum(.58-clearance(H,F),0.)
 err2=line_error(F)
 print('PITCH',best_pitch_correction,'VISUAL',sum(sel))
 print('ERRPRE',np.round(err0),'ERRVIS',np.round(err1),'ERRFINAL',np.round(err2))
 print('CHECK',err2[~train])
 print('clearance',np.percentile(clearance(H,F)[24:3893],[0,1,10,50,99]))
 print('correct',np.percentile(np.linalg.norm(H[300:3800]-Hraw[300:3800],axis=-1),[0,50,95,100]))
 np.savez('knife.npz',H=H,F=F,x=x,rawclr=pre,clr=clearance(H,F),fitclr=p0,line_error=err2,raw_error=err0,train=train,support=confidence,stroke=stroke,obs=obs,trigger=active)
if __name__=='__main__':solve()
