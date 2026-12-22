from marks import *
import json,csv,os
def material(name,color,metallic=0,rough=.35,**kwargs):return dict(name=name,color=color,metallic=metallic,roughness=rough,**kwargs)
ceramic=material('Ivory satin ceramic',[.88,.75,.62],0,.245)
white=material('Chalk white polymer',[.87,.87,.865],0,.235)
steel=material('Satin stainless steel',[.49,.515,.565],.87,.21)
amber=material('Amber glass',[.18,.057,.014],.09,.17,transmission=.62)
butter=material('Ochre latch',[.92,.56,.10],0,.26)
def circle(r,z,n=64):
 a=np.arange(n)*2*np.pi/n;return np.c_[np.cos(a)*r,np.sin(a)*r,np.full(n,z)]
def rr(w,h,r,z,n=12):
 q=(np.arange(n)/(n-1)*.5*np.pi+np.arange(4)[:,None]*np.pi*.5).ravel()
 a=np.repeat([1,-1,-1,1],n);b=np.repeat([1,1,-1,-1],n);return np.c_[np.cos(q)*r+a*(w*.5-r),np.sin(q)*r+b*(h*.5-r),np.full(len(q),z)]
def rings(ls,slots=None,close=False):
 v=np.concatenate(ls);n=len(ls[0]);q=np.arange(n);tri=[];mat=[]
 for j in range(len(ls)-1+int(close)):
  b=j*n;d=(j+1)%len(ls)*n
  a=q+b;c=(q+1)%n+b
  tri.extend([np.c_[a,c,c-b+d],np.c_[a,c-b+d,a-b+d]]);mat.extend([slots[j] if slots is not None else 0]*(n*2))
 if not close:
  a=np.arange(1,n-1);b=(len(ls)-1)*n
  tri.extend([np.c_[a*0,a+1,a],np.c_[a*0+b,a+b,a+1+b]]);mat.extend([slots[0] if slots is not None else 0]*(n-2));mat.extend([slots[-1] if slots is not None else 0]*(n-2))
 return v,np.concatenate(tri).astype('i'),np.array(mat,'i')
def cat(*parts):
 vv=[];ff=[];mm=[];p=0
 for v,f,m in parts:vv.append(v);ff.append(f+p);mm.append(m);p+=len(v)
 return np.concatenate(vv),np.concatenate(ff),np.concatenate(mm)
def mov(part,c,r=I,m=None):
 v,f,mat=part;return v@r.T+c,f,mat if m is None else np.full(len(f),m,'i')
def lathe(profile,n=64,close=False):return rings([circle(a,b,n) for a,b,*_ in profile],[x[2] if len(x)>2 else 0 for x in profile],close)
def roundedbox(w,h,d,r=2,n=5,mat=0):
 return rings([rr(w-2*r*.45,h-2*r*.45,r*.55,-d*.5,n),rr(w,h,r,-d*.5+r*.45,n),rr(w,h,r,d*.5-r*.45,n),rr(w-2*r*.45,h-2*r*.45,r*.55,d*.5,n)],[mat]*4)
def traymesh(w,h,r,d,t,lean):
 # opening plane is z=0, bottom inward measured from this plane.
 def layer(l,z):return rr(w-2*l,h-2*l,r-l,z)
 b=lean
 p=[layer(b+5,-d),layer(b+2,-d+1),layer(b,-d+4),layer(.8,-5),layer(0,-4),layer(0,-1),layer(.7,0),layer(t-.65,0),layer(t,-.7),layer(b+t,-d+t+6),layer(b+t+1.5,-d+t+2.2),layer(b+t+5,-d+t)]
 return rings(p),rings([p[0],p[1],p[2],p[3],p[4],p[5],p[6]])
def yaw(theta):
 t=np.deg2rad(theta);return frames(np.stack([np.cos(t),np.zeros_like(t),np.sin(t)],-1),np.broadcast_to(U,np.shape(t)+(3,)))
def interp(s,table):
 a=np.asarray(table);return np.array([np.interp(s.ids,a[:,0],x) for x in a[:,1:].T]).T
def flt(a,sig=2.):return smooth(a,sig,axis=0,mode='nearest')
def fitrot(r,sig=2.):
 a=flt(r,sig);u,_,v=np.linalg.svd(a);return u@v
def distmesh(v,f):
 a,b,c=v[f].transpose(1,0,2);return np.sum(np.cross(a,b)*c)/6
class Assets:
 def __init__(self,s,support):
  self.s=s;self.models={};self.desc={'objects':[],'support':dict(point=support,normal=[0,1,0],size=[1450,1200])}
 def add(self,name,part,p,r,materials,guard=None,hand=True):
  n=len(self.s.ids);p=np.broadcast_to(p,(n,3)).copy();r=np.broadcast_to(r,(n,3,3)).copy()
  v,f,m=part
  assert distmesh(v,f)>0,(name,distmesh(v,f))
  out=dict(v=v,f=f,mat=m,P=p,R=r)
  if guard is not None:out.update(guard_v=guard[0],guard_f=guard[1])
  self.models.update({name+'_'+k:v for k,v in out.items()})
  self.desc['objects'].append(dict(id=name,materials=materials,hand_collision=hand))
 def write(self):
  p=self.s.k;np.savez(p/'flow/staging.npz',**self.models);(p/'flow/staging.npz').replace(p/'objects.npz')
  (p/'scene.json').write_text(json.dumps(self.desc,indent=2));print(self.s.key,[o['id'] for o in self.desc['objects']],flush=True)
def dispenser():
 # z=0 is the flared collar rim, lower reservoir and upper polymer head share one wall.
 profile=[(26,-167,1),(29,-166,1),(30,-162,1),(30,-73,1),(29,-70,0),(30.5,-69,0),(31.5,-66,0),(31.5,-27,0),(32,-25,0),(32,-23,0),(31,-22,0),(31,-18,0),(33,-15,0),(33,-2,0),(32,0,0),(30,0,0),(30,-3,0),(27,-6,0),(12,-16,0),(6,-20,0),(6,-27,0),(27,-29,0),(27,-67,0),(26.6,-70,1),(27.4,-75,1),(27.4,-161,1),(25,-164,1)]
 body=lathe(profile);block=mov(roundedbox(15,21,78,4),[60,0,-67]);top=mov(roundedbox(36,21,11,4),[49,0,-22.4]);bot=mov(roundedbox(22,21,10,4),[47.9,0,-105.8]);switch=mov(roundedbox(25,18,6.5,3,mat=2),[49,0,-13.4])
 # separate, non-overlapping ferrules
 block=mov(roundedbox(15,21,72.25,4),[60,0,-64.34]);bot=mov(roundedbox(36,21,10,4),[48.5,0,-105.8]);top=mov(roundedbox(35,21,11,4),[49.6,0,-22.4])
 return cat(body,block,top,bot,switch),cat(lathe(profile[:15]),block,top,bot,switch)
def plane_guard(v,P,R,tv,T,S,margin=.9):
 # Separating plane at the receiving edge. Minimize rigid displacement over the admissible normals.
 a=np.linspace(0,np.pi*.5,51);N=np.stack([np.cos(a),np.zeros_like(a),np.sin(a)],-1)
 Nw=np.vstack([N,*(N@Rot.from_rotvec([0,0,q]).as_matrix() for q in np.arange(1,12)*np.pi/6)])
 short=N;shortsup=(tv@N.T).max(0);fullsup=(tv@Nw.T).max(0)
 raw=P.copy();dp=np.empty_like(P);angles=[]
 from scipy.spatial import ConvexHull
 vert=v[ConvexHull(v).vertices]
 for i in range(len(P)):
  local=(vert@R[i].T+P[i]-T[i])@S[i]
  N,sup=(Nw,fullsup) if i<65 else (short,shortsup)
  low=(local@N.T).min(0);eat=sup-low+margin
  j=np.argmin(eat);dp[i]=S[i]@N[j]*max(0.,eat[j])
 dp=flt(dp,2)
 for i in range(len(P)):
  local=(vert@R[i].T+P[i]+dp[i]-T[i])@S[i]
  N,sup=(Nw,fullsup) if i<65 else (short,shortsup)
  low=(local@N.T).min(0);eat=sup-low+margin;j=np.argmin(eat)
  dp[i]+=S[i]@N[j]*max(0.,eat[j])
 print('Separation shift p50,90,95,99,100',np.percentile(norm(dp),[50,90,95,99,100]));return raw+dp

def pour(s):
 a=Assets(s,[830,620,210])
 q,g=traymesh(196,112,32,72,3.5,6.5)
 roi=interp(s,[[81,914,975,-25,-97],[94,916,970,-25,-97],[101,892,965,82,-109],[108,843,920,219,-123],[120,838,885,237,-125],[135,838,865,229,-125],[195,846,864,221,-124],[310,844,864,206,-121],[424,846,865,217,-123],[539,844,865,209,-122],[654,844,864,222,-125],[768,844,866,224,-126],[883,848,870,219,-124],[997,847,870,221,-123],[1112,844,871,220,-124],[1227,840,875,227,-127],[1341,838,875,211,-122],[1456,838,875,216,-125],[1570,840,878,221,-126],[1685,844,879,226,-126],[1800,842,880,225,-126]])
 roi=flt(roi,1.8);tp=roi[:,:3];tr=yaw(roi[:,3])
 a.add('tray',q,tp,tr,[ceramic],g)
 c,r=s.grasp[1];r=fitrot(r,2.4);c=flt(c,2.)
 offs=interp(s,[[81,22,79,68],[195,13,80,59],[310,19,77,68],[424,14,79,58],[539,21,78,69],[654,24,78,69],[768,14,79,66],[883,15,70,72],[997,17,73,73],[1112,17,70,74],[1227,25,78,62],[1341,21,74,63],[1456,21,74,63],[1570,12,78,63],[1685,26,80,61],[1800,18,79,69]])
 # Fit grip phase from the palm to the outlet. Preserve one rigid body and one scale.
 outlet=c+mvv(r,offs)
 rod=unit(np.array([.035,.055,1.]));x=unit(np.array([-.05,-1.,0.]));R=r@frames(x,rod);q,g=dispenser()
 outlet=plane_guard(q[0],outlet,R,a.models['tray_v'],tp,tr)
 a.add('dispenser',q,outlet,R,[white,amber,butter],g);a.write()
def scoopladen():
 # Convex outer bowl and a 1.6 mm steel liner. Circular rim in the XY plane.
 q=np.linspace(.12,np.pi/2,14);outer=[(34.5*np.sin(t),-25*np.cos(t)-.9) for t in q]
 inner=[(32.9*np.sin(t),-23.4*np.cos(t)-.9) for t in q[::-1]]
 head=lathe(outer+[(34.15,-.26),(33.7,0.),(33.25,-.26)]+inner,48)
 # The formed metal handle has a rising neck and a wider flattened grip.
 profile=[(35.2,-.2,10,1.8),(36.3,.9,11.5,2.),(40,7.,11,2.4),(43,13.,11,2.4),(46,17.,11,2.4),(51,21.,11,2.4),(56,24.,11,2.4),(60,26.,11,2.4),(66,29.,11,2.4),(70,31.,10.,2.6),(75,33.,10.,2.6),(84,38.,11,2.6),(98,45.,11,2.6),(112,53.,12.,2.6),(142,73.,15.,2.6),(170,98.,20.,2.6),(200,126.,22.,2.6),(220,144.,22.,2.5),(221,145.,18.,1.8)]
 L=[]
 for x,z,w,h in profile:
  local=rr(w,h,.7,0,4)
  L.append(np.c_[np.ones(len(local))*x-local[:,1]*.53,local[:,0],local[:,1]*.85+z])
 stem=rings(L)
 return cat(head,stem),cat(lathe(outer+[(34.15,-.26),(33.7,0.)],48),stem)
def scoop(s):
 a=Assets(s,[825,575,205]);tray,guard=traymesh(196,112,32,72,3.5,6.5)
 # Left hand supports the base. Its roll changes as the user turns the tray.
 phi=interp(s,[[87,-105],[108,-93],[120,-64],[144,-58],[160,-55],[234,-53],[308,-43],[335,-49],[362,-63],[381,-73],[455,-79],[529,-80],[1044,-78],[1192,-77]])[:,0]
 rel=interp(s,[[87,-10,58,-38],[120,-18,60,-15],[160,-21,61,-11],[234,-21,57,-12],[308,-21,65,-12],[381,-24,63,1],[455,-24,61,2],[529,-24,59,3],[897,-24,59,3],[1192,-24,59,3]])
 tp=flt(s.j[:,0,9]+rel,2.2);tr=yaw(flt(phi,2.6));a.add('tray',tray,tp,tr,[ceramic],guard)
 c,r=s.grasp[1];c=flt(c,2.1);r=fitrot(r,2.1)
 # Cues for rotation around the handle come from edge-on ladle silhouettes in the two eyes.
 roll=interp(s,[[87,2],[130,7],[148,31],[164,2],[184,0],[195,4],[205,38],[217,82],[227,91],[240,64],[252,34],[264,2],[282,0],[304,2],[321,8],[336,60],[351,85],[364,61],[380,78],[396,64],[422,46],[448,32],[465,34],[480,30],[494,4],[518,0],[552,3],[574,15],[586,55],[602,93],[614,83],[633,62],[649,6],[674,1],[704,2],[718,14],[731,58],[744,92],[756,74],[769,49],[780,5],[810,1],[836,3],[850,19],[864,67],[876,95],[887,85],[908,53],[924,5],[950,0],[975,4],[990,29],[1008,91],[1022,85],[1043,73],[1056,47],[1069,6],[1093,0],[1120,4],[1131,13],[1144,67],[1152,77],[1165,45],[1186,4],[1192,3]])[:,0]
 roll=flt(roll,2.1);dp=interp(s,[[87,-25,138,-143],[130,-17,147,-140],[170,-23,146,-145],[205,-7,146,-144],[234,12,145,-149],[260,-20,147,-142],[308,-26,147,-136],[381,23,149,-144],[455,-3,161,-145],[490,-30,154,-140],[529,-30,154,-140],[566,-13,155,-141],[602,25,156,-138],[640,-1,152,-144],[676,-22,152,-148],[712,-12,152,-148],[750,26,149,-151],[785,-6,152,-146],[823,-13,157,-147],[855,-4,156,-146],[897,8,154,-149],[925,-9,155,-145],[971,-14,156,-142],[1000,6,157,-145],[1044,4,158,-146],[1070,-12,156,-144],[1118,-17,158,-144],[1152,7,155,-150],[1192,-13,154,-155]])
 cp=c+mvv(r,dp);q=mvt(tr,cp-tp)
 # Vertical center observations and immersion intervals, relative to the moving tray lip.
 z=interp(s,[[87,-77],[96,-46],[108,50],[120,85],[132,32],[144,-5],[160,-26],[168,-34],[181,0],[192,66],[212,116],[228,102],[234,58],[247,-9],[264,-35],[277,-6],[290,72],[307,116],[328,113],[347,110],[360,69],[374,17],[381,8],[401,-23],[433,-27],[455,-18],[476,-29],[492,-35],[506,-11],[529,47],[550,69],[572,90],[602,123],[612,70],[625,9],[637,-25],[645,-35],[657,-13],[676,52],[695,80],[715,109],[731,117],[742,80],[756,6],[770,-29],[777,-35],[784,-27],[798,23],[823,90],[840,102],[864,122],[875,128],[887,62],[898,16],[908,-16],[919,-35],[926,-25],[940,19],[971,96],[988,105],[1008,103],[1020,47],[1033,5],[1044,-3],[1058,-35],[1067,-33],[1082,30],[1102,98],[1118,132],[1130,110],[1141,62],[1152,21],[1173,-13],[1187,-30],[1192,-30]])[:,0]
 q[:,2]=.18*q[:,2]+.82*flt(z,1.55)
 blend=np.clip((s.ids-102)/15,0.,1.)[:,None]
 xy=q[:,:2];xy[:]=xy*(1-blend)+blend*np.clip(xy,[-47,-12],[47,12])
 # The first approach is beside the tray. A minimum-height crossing clears its rim.
 q[(s.ids>=102)&(s.ids<=113),2]=np.maximum(40.,q[(s.ids>=102)&(s.ids<=113),2])
 q[:,1]-=np.clip((33.-q[:,2])/55.,0.,1.)*np.clip(q[:,1]+6,0,18);q=flt(q,1.6);cp=tp+mvv(tr,q)
 z0=np.array([0,0,1.]);tip=c+mvv(r,[23,5,58]);stem=unit(tip-cp)
 horiz=unit(stem-stem[:,1:2]*U);Y=unit(np.cross(U,horiz));Z=unit(np.cross(stem,Y))
 b=np.deg2rad(34.);rot0=np.stack([stem*np.cos(b)-Z*np.sin(b),Y,stem*np.sin(b)+Z*np.cos(b)],-1)
 # The lower side of the rolled lip faces the tray center.
 R=Rot.from_rotvec(stem*np.deg2rad(roll)[:,None]).as_matrix()@rot0
 R=fitrot(R,1.85)
 spoon,sg=scoopladen()
 # Contact constraints. Find the minimum vertical elevation that keeps every ladle surface inside the
 # valid opening or outside the rim. Include all near-wall handle vertices.
 from scipy.ndimage import maximum_filter1d
 v=spoon[0];edge=v[spoon[1][2800:]][:,[0,1,1,2,2,0]].reshape(-1,2,3);v=np.vstack([v,np.mean(edge,axis=1)]);proj=np.zeros(len(cp))
 for i in range(len(cp)):
  x=(v@R[i].T+cp[i]-tp[i])@tr[i]
  if s.ids[i]<108:
   if np.min(norm(np.maximum(abs(x[:,:2])-[67,25],0)))>37:continue
   proj[i]=max(0.,1.-x[:,2].min());continue
  # Each wall is tapered. Conservatively reserve a planar margin at the lip and floor.
  dist=norm(np.maximum(abs(x[:,:2])-[66,24],0))
  need=np.maximum(-66.-x[:,2],np.where(dist>25.,1.1-x[:,2],-1000.))
  proj[i]=max(0.,need.max())
 cp[:,1]+=np.maximum(proj,flt(maximum_filter1d(proj,5),1.8))
 a.add('ladle',spoon,cp,R,[steel],sg);a.write()
 print('ladle contact mm',np.percentile(proj,[0,50,90,95,99,100]))
 print('min z per group',[np.min((cp-tp)[(s.ids>=a0)&(s.ids<=b0),1]).round(1) for a0,b0 in [(140,184),(245,280),(390,515),(628,667),(758,793),(898,940),(1030,1080),(1165,1192)]])

def flaskmesh():
 prof=[(29.,-189,2),(31.5,-188,2),(32.6,-184,2),(32.6,-181,2),(32.4,-180,0),(33,-177,0),(33,-33,0),(32.25,-29,0),(29.5,-25,0),(27,-23,1),(26.8,-20,1),(27.6,-18,1),(27.6,-16,1),(26.75,-15,1),(26.75,-6,1),(27.4,-5,1),(27.4,-2,1),(26.8,-.3,1),(24.4,0,1),(23.8,-1,1),(23.8,-23,1),(24.8,-25,1),(28.,-30,1),(28.8,-36,1),(28.8,-178,1),(26,-183,1)]
 return lathe(prof),lathe(prof[:19])
def lidmesh():
 # Main screw head, through-hole and drinking tube. Flip lid is a separate hollow shell.
 p=[(31.5,0,0),(33,1.3,1),(33,4,1),(32.9,4.5,1),(32.9,17.3,1),(33,17.8,0),(33,21,0),(31.2,23,0),(14,23,0),(11,24.5,0),(8,26.5,0),(5.7,38,0),(4.8,39,0),(3.65,39,0),(3.65,0,0)]
 q=lathe(p,48,True);latch=mov(roundedbox(4.0,20.,18.5,1.6,mat=2),[-35.35,0,11.4])
 return cat(q,latch),cat(lathe(p[:13],48),latch)
def covermesh():
 # Hollow protector runs from z=0 to 22 mm, opening on its lower face.
 p=[(31.75,0,0),(32.5,1,0),(32.5,4,0),(31.5,5,0),(31.5,17,0),(30,20,0),(27,21.7,0),(7,21.7,0),(6,21.2,0),(5,21.2,0),(5,19.7,0),(27,19.7,0),(29,17.5,0),(29,2,0),(30,.1,0)]
 return lathe(p,48,True),lathe(p[:9],48)
def onset(s):
 a=Assets(s,[826,775,214]);tray,guard=traymesh(306,304,40,108,4,18)
 tp=np.array([826.,883.,220.]);tr=yaw(-126.)
 a.add('basin',tray,tp,tr,[material('Saffron wash basin',[.9,.57,.095],0,.30)],guard)
 body,bg=flaskmesh();lid,lg=lidmesh();flip,fg=covermesh()
 c,r=s.grasp[1];l,h=s.grasp[0];r=fitrot(r,1.75);h=fitrot(h,1.75);c=flt(c,1.8);l=flt(l,1.8)
 def ph(a,b):
  x=np.clip((s.ids-a)/(b-a),0.,1.)[:,None];return x*x*(3.-2.*x)
 def mix(x,y,a,b):return x+(y-x)*ph(a,b)
 # First lift is by the closure. The later pouring grip is below the neck.
 base=np.array([710.,775.4+189,-30.]);z=U.copy()
 pre=c+mvv(r,[26,41,-4]);pose=mix(base,pre,165,180)
 neck=c+mvv(r,interp(s,[[195,28,41,1],[224,28,41,5],[238,22,36,25],[254,23,34,37],[277,12,25,51],[301,8,14,70],[335,6,9,75],[396,4,10,78],[468,6,11,77],[543,9,10,75],[597,7,13,73],[621,10,20,65]]))
 pose=mix(pose,neck,192,209);axis=unit(mix(np.broadcast_to(U,pose.shape),r[:,:,2],181,225))
 # Lock the body to the observed left-hand grip after hand-off.
 lp=l+mvv(h,[35,-22,155]);lp+=interp(s,[[623,0,-10,7],[684,-9,-10,20],[726,-9,1,7],[812,-5,2,4],[907,-2,0,1],[982,-4,-3,0],[1056,2,-7,-2],[1130,0,1,3],[1205,-2,3,-1]])
 pose=mix(pose,lp,614,643)
 za=unit(h[:,:,2]+interp(s,[[630,-.015,.19,.35],[685,-.1,.14,.19],[731,-.06,.09,.02],[811,-.02,.08,.03],[900,0,.05,.015],[971,0,.08,.01],[1060,0,.09,.01],[1130,0,.03,.02],[1205,0,.06,.02]]))
 axis=unit(mix(axis,za,619,651))
 axis=unit(flt(axis,1.7));pose=flt(pose,1.65)
 guide=np.broadcast_to(np.array([-.78,.38,.48]),axis.shape)
 R=frames(guide,axis)
 # Maintain a real seating plane under the thermos whenever it is standing.
 low=np.min(R[:,1,:]@body[0].T,axis=1)+pose[:,1];pose[:,1]+=np.maximum(0.,775.35-low)
 from scipy.ndimage import maximum_filter1d
 # Discrete release/rethread motions measured from the two openings.
 length=interp(s,[[90,.52],[678,.52],[752,2.0],[768,4.4],[774,10.],[782,87],[792,159],[806,206],[828,177],[852,159],[910,155],[979,153],[1053,184],[1103,198],[1120,208],[1130,178],[1140,95],[1149,20],[1156,5.],[1168,2.0],[1205,.52]])[:,0]
 free=c+mvv(r,[-11,39,35])
 loose=ph(786,813)*(1.-ph(1119,1147))
 vec=unit(free-pose)
 # While the tube remains inside the neck, constrain its axis to the bore.
 dirn=unit(axis*(1-loose)+vec*loose)
 length=flt(length*(1-loose[:,0])+np.clip(norm(free-pose),155,280)*loose[:,0],1.7)
 twist=interp(s,[[90,0],[646,0],[683,84],[709,117],[728,220],[743,225],[774,348],[804,359],[1118,357],[1154,351],[1174,236],[1205,132]])[:,0]
 lidR=frames(guide,dirn)@Rot.from_rotvec(np.c_[np.zeros((len(s.ids),2)),np.deg2rad(flt(twist,2.2))]).as_matrix()
 lidp=pose+dirn*length[:,None]
 swing=interp(s,[[90,0],[248,0],[254,15],[259,97],[266,116],[550,116],[559,91],[570,9],[576,0],[1205,0]])[:,0]
 rot=Rot.from_rotvec(np.c_[np.zeros(len(s.ids)),np.deg2rad(flt(swing,1.4)),np.zeros(len(s.ids))]).as_matrix()
 flipR=lidR@rot;flipp=lidp+mvv(lidR,[34,0,24.6])-mvv(flipR,[34,0,0])
 tube=lathe([(3.5,-144),(3.5,-.34),(2.4,-.34),(2.4,-144)],20,True)
 # Clearance projection against the physical rim. All five pieces retain their mutual transforms.
 from scipy.spatial import ConvexHull
 piece=[(body[0],pose,R),(lid[0],lidp,lidR),(flip[0],flipp,flipR),(tube[0],lidp,lidR)]
 delta=np.zeros(len(pose))
 for v,P,A in piece:
  y=v[ConvexHull(v).vertices]
  for i in range(len(pose)):
   x=(y@A[i].T+P[i]-tp)@tr
   hit=(abs(x[:,0])<155)&(abs(x[:,1])<154)
   if hit.any():delta[i]=max(delta[i],.8-np.min(x[hit,2]))
 delta=np.maximum(delta,flt(maximum_filter1d(delta,5),1.75));print('Basin shifts',np.percentile(delta,[0,50,95,100]))
 for p in [pose,lidp,flipp]:p[:,1]+=delta
 dark=material('Charcoal seal',[.015,.013,.014],.05,.28)
 a.add('flask',body,pose,R,[white,steel,dark],bg)
 a.add('closure',lid,lidp,lidR,[white,dark,amber],lg)
 a.add('protector',flip,flipp,flipR,[material('Smoked flip shield',[.34,.22,.14],.05,.16,transmission=.72)],fg)
 a.add('tube',tube,lidp,lidR,[material('Clear drinking tube',[.78,.81,.83],0,.22,transmission=.55)],lathe([(3.5,-144),(3.5,-.34)],20))
 a.write()

if __name__=='__main__':
 for k in sys.argv[1:]:globals()[k](Scene(k))

