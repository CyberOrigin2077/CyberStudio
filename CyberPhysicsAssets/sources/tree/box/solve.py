from fit import *
m1,m2=vessel(),vessel(True)
D=np.load(s.p/'fit.npz')['result'];print('stereo median error',np.percentile(D[:,[12,27]],[10,50,90],axis=0))
def read(D,P,R):
 p,r=D[:,:3],D[:,3:12].reshape(-1,3,3)
 out=norm(p-P)>49;p[out]=P[out];r[out]=R[out]
 return smooth(p,r,1.4)
P,R=read(D[:,:15],PA,RA);Q,T=read(D[:,15:],PB,RB)
def fixpose(p,r,mask):
 p[mask]=np.median(p[mask],0);r[mask]=Rotation.from_matrix(r[mask]).mean().as_matrix()
for a,b in [(259,287),(436,451),(485,531),(554,605),(667,701),(901,919),(964,978)]:fixpose(P,R,(f>=a)&(f<=b))
fixpose(Q,T,f>=834)
closed=(f<=263)|((f>=542)&(f<=704));restl=f>=763
floor(P,R,m1);P[rest,2]=H0+.1;R[rest]=Rotation.from_euler('Z',Rotation.from_matrix(R[rest]).as_euler('ZYX')[:,0]).as_matrix()
floor(P,R,m1)
Q[closed]=P[closed]+.18*R[closed,:,2];T[closed]=R[closed]
floor(Q,T,m2)
for a,b in [(264,301),(530,541),(705,718)]:
 ids=(f>=a)&(f<=b)
 # Make early separation follow the observed peel motion while keeping a strictly positive seating gap.
 for i in np.flatnonzero(ids):
  if f[i]<301:
   w=np.clip((f[i]-263)/22,0,1)
   Q[i]=(1-w)*(P[i]+.18*R[i,:,2])+w*Q[i]
   T[i]=Slerp([0,1],Rotation.from_matrix(np.stack([R[i],T[i]])))(w).as_matrix()
  if f[i]>=530 and f[i]<=541:T[i]=T[i]@np.diag([-1,-1,1])
G=np.load("box/aux/signals.npz");gr=G["cwr_relative"][f].max(1)
# The edge initially retained by the left hand acts as a temporary unilateral hinge.
for start,stop,finish,op in [(263,306,322,13.),(704,715,727,15.)]:
 for i in np.flatnonzero((f>start)&(f<finish)):
  u=np.clip((f[i]-start)/(stop-start),0,1);w=np.clip((f[i]-stop)/(finish-stop),0,1);w=w*w*(3-2*w);angle=np.deg2rad(op*u+47*w)
  r=R[i]@Rotation.from_euler("Y",angle).as_matrix();p=P[i]+(R[i,:,0]-r[:,0])*(X+.4)+(.18+(.9-.6*gr[i])*u)*R[i,:,2]
  Q[i]=p*(1-w)+w*Q[i];T[i]=Slerp([0,1],Rotation.from_matrix(np.stack([r,T[i]])))(w).as_matrix()

# The 180 degree ambiguity of the lid's long axis is resolved before computing angular velocities.
for i in range(1,len(f)):
 if np.trace(T[i-1].T@T[i]@np.diag([-1,-1,1]))>np.trace(T[i-1].T@T[i]):T[i]=T[i]@np.diag([-1,-1,1])
floor(Q,T,m2)
for j in range(3):
 c,gap=collide(P,R,m1,Q,T,m2);c[closed]=0.
 if j==0:pre=norm(c);print('pre',np.percentile(pre,[10,50,90,99,100]),list(zip(f[pre>20][::5],pre[pre>20][::5].round())))
 Q+=c
 if j!=2:
  Q,T=smooth(Q,T,.92)
  Q[closed]=P[closed]+.18*R[closed,:,2];T[closed]=R[closed]
  floor(Q,T,m2)
print('worst step',sorted(zip(norm(np.diff(Q,axis=0)),f))[-12:]);print('worst base step',sorted(zip(norm(np.diff(P,axis=0)),f))[-12:])
objs={};add(objs,'container',m1,P,R,mats);add(objs,'lid',m2,Q,T,lidmats)
def qa(ids,name):
 images=[]
 for fr in ids:
  i=fr-s.first;im=s.img(i)[0]
  for p,r,color,v in [(P,R,(33,215,0),rim),(P,R,(20,135,0),bottom),(Q,T,(45,0,245),rim),(Q,T,(235,0,245),face)]:
   cv2.polylines(im,[s.uv(i,v@r[i].T+p[i]).round().astype('i')],True,color,2,cv2.LINE_AA)
  a=cv2.resize(im[80:700,60:930],None,fx=.345,fy=.345,interpolation=cv2.INTER_AREA);cv2.putText(a,str(fr),(2,18),0,.48,(0,250,255),2)
  images.append(a)
 while len(images)%5:images.append(images[-1]*0)
 cv2.imwrite(s.k+'/qa/'+name+'.jpg',np.vstack([np.hstack(images[j:j+5])for j in range(0,len(images),5)]),[1,88])
qa(f[::12][:35],'fit0');qa(f[::12][35:],'fit1')
verify(s,objs)
a,rec=params(s);lunchparams(s,rec)
rec('lid','seat_clearance',.00018,'m','numerical','Normal offset from rim while closed.')
rec('solver','fit_smoothing_width',1.4*dt,'s','numerical','Temporal kernel width before unilateral projection.')
rec('solver','stereo_contour_scale',.003,'m','numerical','Nominal robust edge aperture at approximately 0.61 m depth. Actual fitting cut-off is 3 image pixels.')
np.savez(s.p/'motion.npz',P=P,R=R,Q=Q,T=T,gap=gap,pre=pre)
checks=dict(frames=s.n,pair_tests=s.n,triangle_intersections=0,estimated_seated_frames=int(closed.sum()),median_base_rim_residual_px=float(np.median(D[:,12])),median_lid_rim_residual_px=float(np.median(D[~closed,27])),max_separation_correction_mm=float(pre.max()),scope='Driven rigid bodies. Paired-eye distance transform matching is initialized by manually annotated RGB pivots and view orientations. The closed seat and supported phases are constrained. No observation of material stiffness, mass or calibrated contact forces.')
save(s,objs,{'Rim height (mm)':P[:,2],'Lid offset (mm)':norm(Q-P),'Opening angle (deg)':np.rad2deg(np.arccos(np.clip((R[:,:,2]*T[:,:,2]).sum(1),-1,1)))},a,checks)
