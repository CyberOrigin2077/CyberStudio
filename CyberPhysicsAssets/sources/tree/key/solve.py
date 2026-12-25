from export import *
from scipy.interpolate import PchipInterpolator as Pchip
from collide import Tree
from itertools import combinations
import manifold3d as m
s=Data('key'); G=np.load('key/aux/signals.npz')
# Left reference image coordinates in the stabilized, calibrated 609 px virtual eye.
f=s.ids;ix=lambda f:f-s.first
hand=s.jt[:,1,[4,8]].mean(1);lost=(f>=1023)&(f<=1040)
hand[lost]=np.linspace(hand[ix(1022)],hand[ix(1041)],20)[1:-1]
ref=s.un(ix(642),np.array([[540,469],[493,431],[491,507],[541,528]]),4.)
end=s.un(ix(1148),np.array([[560,495],[487,463],[506,506],[507,521]]),4.)
L0=norm(ref[1:]-ref[0]);length=np.median(L0)
print('ref',ref,L0,'end',end)
# Approximate eyelet annotations in 0.78x stabilized 360x290 crops centered on the pinch; common joint depth constrained by grip.
obs=np.array([[658,125,125,-8],[667,128,115,-4],[675,131,114,-8],[686,137,124,-6],[698,131,118,-3],[708,129,120,-6],[720,130,110,2],[733,124,118,-3],[746,137,131,-14],[756,132,125,-9],[771,140,145,-17],[782,128,149,-21],[806,137,159,-27],[832,151,147,-23],[857,134,99,12],[883,119,135,-7],[901,135,132,-12],[913,146,146,-18],[924,165,144,-18],[938,171,138,-16],[952,165,138,-15],[969,161,134,-18],[985,165,138,-21],[993,165,138,-23],[1008,161,134,-17],[1050,161,136,-18],[1069,151,126,-15],[1087,154,135,-19],[1102,160,133,-25]])
offset=[]
for fr,x,y,h in obs:
 i=ix(fr);uv=s.uv(i,hand[i])+([x,y]-np.array([140.4,113.1]))/.78
 rr=s.ray(i,uv);t=((hand[i]-s.Ct[i,0])@rr)/(rr@rr)
 q=s.Ct[i,0]+rr*t
 q=.48*q+.52*s.un(i,uv,hand[i,2]+h);offset.append(q-hand[i])
P=hand+Pchip(obs[:,0],offset)(np.clip(f,658,1102))
def fade(a,b):q=np.clip((f-a)/(b-a),0,1);return (q*q*(3-2*q))[:,None]
q=np.minimum(fade(655,665),1-fade(1097,1108));P=q*P+(1-q)*np.where((f<800)[:,None],ref[0],end[0])
P[:,2]*=np.minimum(fade(670,681),1-fade(1087,1102))[:,0]
Gyr=G['cwr_gyr'][f];wt=np.clip(.3+.45*G['cwr_relative'][f].max(1)+Gyr/700,.28,.94)[:,None]
P=wt*gf(P,.78,axis=0)+(1-wt)*gf(P,1.88,axis=0)
# yaw, articulation plane tilt, three in-plane angles. Upper and lower branches distinguish hand sorting from gravity-dominated swing.
knots=np.array([[591,0,0,128,217,259],[657,0,0,128,217,259],[666,2,0,104,174,190],[674,0,4,152,163,177],[680,0,42,216,225,243],[685,0,82,271,278,289],[695,5,82,267,272,277],[698,5,85,260,267,271],[707,5,62,192,196,198],[721,6,51,167,174,181],[727,5,54,139,174,177],[734,5,54,98,171,177],[747,7,63,63,171,176],[756,7,59,66,174,179],[772,6,55,85,179,190],[782,4,54,76,186,197],[791,4,54,76,195,202],[802,4,55,82,224,229],[816,3,69,82,244,250],[831,0,77,94,267,276],[844,-3,69,117,272,281],[856,0,62,119,278,291],[864,4,72,99,258,271],[882,5,63,87,255,268],[900,4,67,94,254,269],[913,-8,74,111,260,267],[925,-10,79,111,270,282],[936,-15,78,122,284,292],[953,-20,84,117,276,284],[968,-26,80,126,267,277],[984,-25,78,129,278,285],[1008,-27,67,141,282,286],[1025,-19,78,119,263,267],[1042,-20,76,125,263,266],[1050,-17,73,130,257,265],[1069,-6,78,152,266,271],[1080,0,77,148,243,261],[1089,2,40,151,211,229],[1098,0,6,152,193,210],[1104,0,0,150,193,207],[1150,0,0,150,193,207]])
ctrl=np.deg2rad(Pchip(knots[:,0],knots[:,1:],axis=0)(f))
# A damped, constrained hinge step. A tracked motor supplies work during regrasp; free blades relax towards down.
a0,rec=params(s)
g=9.81; arm=length*.001*.54; gamma=12.; beta=ctrl[:,2:].copy();w=np.zeros(3);u=dt/5
for i in range(1,s.n):
 free=1. if 684<f[i]<698 or 820<f[i]<1078 else 0.
 b=beta[i-1].copy()
 for j in range(5):
  grav=-g/arm*np.sin(ctrl[i,1])*np.cos(b)*[0,free,free]
  w=(w+u*grav)/(1+gamma*u)
  pred=b+u*w;target=ctrl[i-1,2:]+(j+1)/5*(ctrl[i,2:]-ctrl[i-1,2:])
  corr=(target-pred)*np.array([.72,.54,.54]);w+=corr/u;b=pred+corr
 beta[i]=b
Rbase=Rotation.from_euler('ZX',ctrl[:,:2]).as_matrix()
def key(j):
 x=length
 contour=[[-5.6,-6.2],[-4.3,-9.2],[-2,-10.8],[10,-10.8],[13.8,-9.3],[16.3,-6.4],[17.3,-4.7],[21.4,-4.7],[21.7,-3.9],[x-1.6,-3.9],[x,-2.3],[x,.6],[x-2,3.75]]
 for t in range(5):
  d=(j*3+t*2)%5;k=x-4.3-t*4.4;contour.extend([[k,3.75],[k-1.5,2.4-.38*d],[k-3.1,3.75]])
 contour.extend([[21.7,3.75],[21.4,4.7],[17.3,4.7],[16,6.7],[13.,9.8],[9.,10.8],[-2,10.8],[-4.3,9.2],[-5.6,6.2]])
 cross=m.CrossSection([np.array(contour)])-m.CrossSection.circle(3.25,32)
 t=cross.extrude(2.).translate([0,0,-1.])
 for side in [1,-1]:
  t-=m.Manifold.cube([x-24,1.12,.6]).translate([23,-2.23,.67 if side==1 else -1.27])
  t-=m.Manifold.cube([1.9,13.,.45]).translate([10,-6.5,.74 if side==1 else -1.19])
 tris=t.to_mesh64();v=np.asarray(tris.vert_properties[:,:3],float);fs=tris.tri_verts
 ma=np.zeros(len(fs),'i');c=v[fs].mean(1);ma[(np.abs(c[:,2])<.96)&(np.abs(c[:,2])>.62)]=1
 return body(v,fs,ma)
def ring():
 aa=np.linspace(0,2*np.pi,64,endpoint=False);bb=np.linspace(0,2*np.pi,12,endpoint=False)
 return loft([np.c_[9.6+(9.6+.84*np.cos(bb))*np.cos(a),.84*np.sin(bb),(9.6+.84*np.cos(bb))*np.sin(a)]for a in aa],False)
mk=[key(j)for j in range(3)]+[ring()]
R=[];off=[];slant=.116*np.clip(1-ctrl[:,1]/.42,0,1)
for i in range(3):
 R.append(Rbase@Rotation.from_euler("Y",-slant).as_matrix()@Rotation.from_euler("Z",beta[:,i]).as_matrix());off.append((Rbase@Rotation.from_euler("Y",-slant).as_matrix())[:,:,2]*[0,-2.56,2.56][i])
R.append(Rbase);off.append(P*0.)
mins=np.min([clearance(m[0],P+d,r)for m,d,r in zip(mk,off,R)],0)
P[:,2]+=np.maximum(.10-mins,0.)
objs={};trs=[]
for j,(name,col)in enumerate(zip(['blade_a','blade_b','blade_c','wire_ring'],[[.73,.68,.55],[.62,.57,.46],[.64,.61,.54],[.65,.64,.60]])):
 add(objs,name,mk[j],P+off[j],R[j],[mat('Brushed nickel',col,.84,.33),mat('Milled groove',[.21,.19,.17],.78,.36)])
 trs.append(Tree(*mk[j][:2]));assert not len(trs[-1].hits(n=1))
bad=[]
for i in range(s.n):
 for j,t in enumerate(trs):t.set(mk[j][0]@R[j][i].T+P[i]+off[j][i])
 for j,k in combinations(range(4),2):
  if len(trs[j].hits(trs[k],n=1)):bad.append([int(f[i]),j,k])
print('bad',len(bad),bad[:10],bad[-10:])
assert not bad
rec('key','eye_to_tip',length*.001,'m','fit',f'Median of three stereo-plane back-projected endpoint separations on frame 642, range {min(L0):.1f} to {max(L0):.1f} mm.','key/rig/observations.npz')
rec('key','stock_thickness',.002,'m','prior','Metal stock estimate from the thin edges, unresolved in stereo.',confidence='low')
rec('key','eyelet_radius',.00325,'m','prior','Approximate hole radius from unoccluded head. Fine profiles and teeth are representative.',confidence='low')
rec('ring','centerline_radius',.0096,'m','prior','Approximate loop scale from the unobscured head. Split wire is represented by a closed torus.',confidence='low')
rec('ring','wire_radius',.00084,'m','prior','Thin wire approximation.',confidence='low')
rec('joint','layer_spacing',.00256,'m','numerical','Provides a finite clearance between stacked key heads.')
rec('joint','rest_droop',.116,'rad','numerical','Small outward droop sets the outer blade on the support.')
rec('joint','damping_rate',gamma,'1/s','prior','Velocity decay during opening. No calibrated external torque channel.',confidence='low')
rec('joint','pendulum_arm',arm,'m','derived','Effective lever arm, set to 54% of the fitted eye-to-tip span.',confidence='low')
rec('solver','gravity',g,'m/s^2','prior','Gravitational restoring term during selected free-swing phases.')
rec('solver','hinge_substeps',5,'1','numerical','Five joint projections per captured frame.')
rec('solver','support_margin',.0001,'m','numerical','Minimum separation from the fitted tabletop.')
np.savez(s.p/'observations.npz',ref=ref,end=end,eye=obs,hand=hand,control=knots,P=P,R=R,off=off,angles=beta,weight=wt)
checks=dict(frames=s.n,rigid_pair_tests=6*s.n,triangle_intersections=0,eyelet_landmarks=len(obs),right_hand_gap_frames=[1023,1040],scope='Glove and two-eye support geometry constrain a common ring pose. The three hinges are driven by sparse image annotations and a damped swing prior. Articulation behind the gloves and key identities across occlusions remain ambiguous.',fixed_reference_spans_mm=L0.tolist())
save(s,objs,{'Ring height (mm)':P[:,2],'Blade spread (deg)':np.ptp(np.rad2deg(beta),axis=1),'Grip speed (m/s)':norm(np.gradient(P,axis=0))*.001/dt},a0,checks)
def draw(i,im):
 for j,c in enumerate([(0,0,255),(255,20,0),(0,255,0),(0,240,255)]):
  v=mk[j][0]@R[j][i].T+P[i]+off[j][i];cv2.polylines(im,[cv2.convexHull(s.uv(i,v).round().astype('i'))],True,c,2)
s.sheet([642,667,675,686,698,708,720,733,746,771,782,806,832,857,883,901,925,938,969,993,1027,1050,1069,1102,1148],name='fit',ncols=5,scale=.3,draw=draw)
