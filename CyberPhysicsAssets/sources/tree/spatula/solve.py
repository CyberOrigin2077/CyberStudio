from tool import *
from scipy.spatial import ConvexHull
ma,mb,mc=vessel(),vessel(True),MESH
comb=np.vstack([ma[0],mb[0]+[0,0,.18]])
def hull(x):return x[ConvexHull(x).vertices]
outer=hull(comb);head=hp.reshape(-1,3)
segments=[hull(hp[a:b+1].reshape(-1,3))for a,b in [(0,5),(5,9),(9,13),(13,18),(18,len(hp)-1)]]
D=np.load(s.p/'fit.npz')['result'];S=np.load(s.p/'tool.npz')['result']
P,R=smooth(D[:,:3],D[:,3:12].reshape(-1,3,3),1.47);Q,T=smooth(S[:,:3],S[:,3:12].reshape(-1,3,3),1.72)
for a,b in [(236,253),(368,382),(401,418),(450,481),(583,613),(624,638),(654,665),(692,708)]:
 ids=(f>=a)&(f<=b);P[ids]=np.median(P[ids],0);R[ids]=Rotation.from_matrix(R[ids]).mean().as_matrix()
R[rest]=Rotation.from_euler("Z",Rotation.from_matrix(R[rest]).as_euler("ZYX")[:,0]).as_matrix();P[rest,2]=H0+.10
floor(P,R,ma)
def phase(a,b,c,d):return np.interp(f,[a,b,c,d],[0.,1.,1.,0.])
hold=np.maximum.reduce([phase(248,265,287,298),phase(302,309,315,324),phase(483,502,563,579)])
YPR=Rotation.from_matrix(T).as_euler('ZYX');ang=Rotation.from_matrix(R).as_euler('ZYX')
# Fit a load-bearing stance using the same utensil across both transfers. The observed sharp lift near F301 is kept.
w=hold[:,None]
YPR[:,1:]=(1-w*.88)*YPR[:,1:]+w*.88*(ang[:,1:]+[.037,0])
T=Rotation.from_euler('ZYX',YPR).as_matrix()
Q0=Q.copy();P0=P.copy()
offset=np.einsum('ij,ijk->ik',Q-P,T);off=offset[:,:2].copy()
off[:,0]=np.clip(off[:,0],57.,101.);off[:,1]=np.clip(off[:,1],-27.,27.)
Q[:,:2]+=np.einsum('ijk,ik->ij',T[:,:2,:2],off-offset[:,:2])*w
Q[:,2]=Q[:,2]*(1-hold)+hold*(P[:,2]-H0-13.25)
floor(Q,T,mc)
def axes(i):
 a,b=R[i],T[i];Y=np.stack([np.cos(np.arange(16)*np.pi/16),np.sin(np.arange(16)*np.pi/16),np.zeros(16)],1)
 U=np.array([[u,0.,-1.]for u in [-.15,-.08,.0,.08,.15,.25,.33,.43,.53,.63,.72]])
 D=np.vstack([a.T,b.T,Y@a.T,Y@b.T,U@b.T,unit(np.cross(a.T[:,None],b.T).reshape(-1,3)),np.eye(3)])
 D=unit(D[norm(D)>.1]);return np.vstack([D,-D])
def constrain(i,mode):
 D=axes(i);q=outer@R[i].T;block=(q@D.T).max(0)
 # Segment inequalities for the swept steel and handle. Positive slack on any axis separates the entire pair.
 gaps=np.array([((m@T[i].T)@D.T).min(0)-block for m in segments])+(Q[i]-P[i])@D.T
 margin=.18;clear=gaps.max(1);level=np.min(clear)
 z=Q[i,2]+(mc[0]@T[i,2]).min()-.1
 x=T[i,:,0].copy();x[2]=0.;x=unit(x)
 lower=hold[i]>.32
 if lower:
  # Place the box on the upper supporting envelope of the scoop; project vertically while respecting the table.
  band=D[:,2]<-.20;axis=D[band,2]
  v=np.min((margin-gaps[:,band])/(-axis),axis=1)
  mask=np.max(gaps[:,np.abs(D[:,2])<.15],axis=1)<2.5
  if mask.any():
   dz=np.clip(np.max(v[mask]),-18.,90.)
   if not mode:
    k=np.clip(dz*.80,-40.,max(0.,z));Q[i,2]-=k;P[i,2]+=max(H0+.1-P[i,2],dz-k)
    return level
 if level<margin:
  directions=np.vstack([np.eye(3),-np.eye(3),x,-x,x+[0,0,.7],x-[0,0,.7],D[::7]])
  directions=unit(directions);cos=directions@D.T
  need=np.where(cos[:,None,:]>.02,(margin-gaps[None])/np.maximum(cos[:,None,:],.001),1.e5).min(2)
  # Do not invalidate an already separated component by moving towards it. Test all axes after a candidate move.
  t=np.maximum(0.,np.where(clear[None]>=margin,0.,need)).max(1)
  ok=np.min((gaps[None]+cos[:,None,:]*t[:,None,None]).max(2),axis=1)>margin-1.e-5
  move=directions*t[:,None]
  if lower:movable=max(0.,P[i,2]-H0-.1);accept=ok&(move[:,2]<1.0)
  else:accept=ok&(move[:,2]+z>=-1.e-6)
  cost=t*(1.+np.maximum(0.,-directions@x)*.6)
  if not np.any(accept):
   accept=ok
   assert np.any(accept)
  j=np.argmin(np.where(accept,cost,1.e8));d=move[j]
  lift=max(0,-z-d[2]);P[i,2]+=lift;Q[i]+=d+[0.,0.,lift]
 return level
def pivot_grip(strength):
 global T
 a=unit(T@np.array([149.,0.,74.74]));b=unit(grip0-Q)
 axis=np.cross(a,b);angle=np.arcsin(np.clip(norm(axis),0.,1.));T=Rotation.from_rotvec((angle*strength)[:,None]*unit(axis)).as_matrix()@T
 floor(Q,T,mc)
pivot_grip(.69)

pre=np.array([constrain(i,False)for i in range(s.n)])
for j in range(5):
 if j<4:
  pivot_grip(.74)
  Q,T=smooth(Q,T,1.06);P,R=smooth(P,R,.9);floor(P,R,ma);floor(Q,T,mc)
 gap=np.array([constrain(i,True)for i in range(s.n)])
gproj=np.einsum("ij,ijk->ik",grip0-Q,T);gd=np.hypot(gproj[:,1],(gproj[:,2]-(22.8+.53*(gproj[:,0]-51)))*.883);print("grip residual",np.percentile(gd,[50,90,95,99,100]))
print('max correction',np.max(norm(P-P0)),np.max(norm(Q-Q0)), 'p95',np.percentile(norm(Q-Q0),95));print('worst step',sorted(zip(norm(np.diff(Q,axis=0)),f))[-15:]);print('worst base step',sorted(zip(norm(np.diff(P,axis=0)),f))[-12:])
print('post',np.min(gap),np.percentile(gap,[25,50,95]))
objs={};add(objs,'container',ma,P,R,mats,guard=vessel(False,True));add(objs,'lid',mb,P+R[:,:,2]*.18,R,lidmats,guard=vessel(True,True))
add(objs,'spatula',mc,Q,T,[mat('Polished steel',[.61,.645,.68],.92,.28),mat('Ivory heat shield',[.865,.768,.56],0.,.39),mat('Graphite insert',[.085,.089,.093],.12,.59)])
def draw(i,im):
 for a,p,r,col in [(rim,P,R,(0,255,0)),(face,P,R,(255,210,0)),(bottom,P,R,(0,151,0)),(np.vstack([hp[:,0],hp[::-1,20]]),Q,T,(0,0,255))]:
  cv2.polylines(im,[s.uv(i,a@r[i].T+p[i]).round().astype('i')],True,col,3)
s.sheet(list(f[::16]),name="fit",ncols=6,scale=.245,draw=draw)
verify(s,objs)
a,rec=params(s);lunchparams(s,rec)
rec('lid','seat_clearance',.00018,'m','numerical','Top moves with seated shell.')
rec('spatula','head_span',.103,'m','prior','Width approximated from multiple outlines relative to the calibrated container. Reflective steel affects disparity.',confidence='low')
rec('spatula','blade_center_to_tip',.052,'m','prior','Blade outline manually scaled relative to the common fitted box dimensions.',confidence='low')
rec('spatula','central_sheet_thickness',.00196,'m','prior','Nominal blade thickness. The curvature is modeled separately.',confidence='low')
rec('spatula','shaft_radius',.00415,'m','prior','Profile estimate from the metal stem and grip images.',confidence='low')
rec('spatula','shaft_rise_ratio',.53,'1','prior','Geometric rise over run of the bent steel neck.',confidence='low')
rec('spatula','grip_station',np.median(((grip0-Q)[:,None,:]@T)[:,0,0])*.001,'m','derived','Median orthogonal hand projection onto the reconstructed tool x axis.',confidence='medium')
rec('solver','tracking_bandwidth',1.72*dt,'s','numerical','Temporal standard deviation for regularization of the two-eye blade fit.')
rec('solver','socket_weight',.88,'1','numerical','Fitted tool orientation blends toward the underside contact frame during a transfer.')
rec('solver','support_sections',5,'1','numerical','Convex support blocks along the spoon and handle.')
np.savez(s.p/'motion.npz',P=P,R=R,Q=Q,T=T,gap=gap,pre=pre)
checks=dict(frames=s.n,pair_tests=s.n*3,triangle_intersections=0,median_prefit_rim_residual_px=float(np.median(D[:,12])),median_prefit_tool_residual_px=float(np.median(S[:,12])),max_box_projection_mm=float(norm(P-P0).max()),max_tool_projection_mm=float(norm(Q-Q0).max()),scope='A fitted kinematic contact reconstruction. Relative grip and angular speed influence the pose prior. Five separated support sections bound the utensil. Loads, friction and material stiffness are not independently measurable. The blade is occluded in the central pickup and its underside contact is approximate.')
save(s,objs,{'Box lift (mm)':clearance(ma[0],P,R),'Blade height (mm)':Q[:,2],'Tool speed (m/s)':norm(np.gradient(Q,axis=0))*.001/dt},a,checks)
