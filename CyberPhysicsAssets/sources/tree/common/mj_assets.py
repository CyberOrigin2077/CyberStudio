"""Build simulator-ready Y-up SI rigid assets from final object-local meshes and source-indexed motion tracks."""
import os,sys,json,math,shutil,hashlib,time,argparse,xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np
from scipy.spatial import ConvexHull
from scipy.spatial.transform import Rotation as Rot
import trimesh
import mujoco as mj
BASE=Path(__file__).resolve().parents[1]
OUT=BASE/'deliver/simulator'
sub=ET.SubElement
def text(x):
 if isinstance(x,str):return x
 return ' '.join(format(float(t),'.12g')for t in np.asarray(x).ravel())
def el(p,t,**a):return sub(p,t,{k:text(v) for k,v in a.items() if v is not None})
def dump(path,data):
 path.write_text(json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False,default=lambda x:x.tolist() if isinstance(x,np.ndarray) else x.item())+'\n')
def quat(R):return np.roll(Rot.from_matrix(R).as_quat(),1,axis=-1)
def Ry(t):return Rot.from_rotvec([0,t,0]).as_matrix()
def Rz(t):return Rot.from_rotvec([0,0,t]).as_matrix()
def unit(x):return x/max(1.e-13,np.linalg.norm(x))
def mat_z(z):
 z=unit(z);x=unit(np.cross([0,0,1] if abs(z[2])<.9 else [0,1,0],z));return np.stack([x,np.cross(z,x),z],axis=1)
def look(a,b):
 z=unit(a-b);x=unit(np.cross([0,1,0],z));y=np.cross(z,x);return np.stack([x,y],0)
def norm(A):return np.linalg.norm(A,axis=-1)
def write_mesh(path,v,f):
 # OBJ is explicitly in metres. Each material remains on its original triangles.
 ids,ix=np.unique(np.asarray(f,dtype=int).ravel(),return_inverse=True);V=v[ids];F=ix.reshape(-1,3)
 assert np.isfinite(V).all() and len(V)>=3
 with path.open('w') as fp:
  fp.write('# Object-local coordinates in metres\n')
  for x in V:fp.write('v '+text(x)+'\n')
  if np.linalg.matrix_rank(V-V.mean(0),tol=1e-8)<3:
   xyz=V.mean(0)+unit(np.cross(V[F[0,1]]-V[F[0,0]],V[F[0,2]]-V[F[0,0]]))*.00002
   fp.write('v '+text(xyz)+'\n')
  for i,j,k in F+1:fp.write(f'f {i} {j} {k}\n')
def mass_model(V,F,m):
 tri=trimesh.Trimesh(vertices=V,faces=F,process=False)
 if tri.is_watertight and tri.volume>1.e-12 and tri.is_winding_consistent:
  c=tri.center_mass;I=tri.moment_inertia*(m/tri.volume);method='Closed mesh volume with a uniform effective density'
 else:
  t=V[F];a=norm(np.cross(t[:,1]-t[:,0],t[:,2]-t[:,0]));w=m*a/a.sum();c=np.average(t.mean(1),weights=w,axis=0)
  t=t-c;h=t.sum(1)
  J=(np.einsum('t,tvi,tvj->ij',w,t,t)+np.einsum('t,ti,tj->ij',w,h,h))/12.
  I=np.eye(3)*np.trace(J)-J;method='Uniform triangle shell with exact area weighting'
 I=(I+I.T)/2.;ev,E=np.linalg.eigh(I)
 assert ev.min()>0 and ev[2]<ev[0]+ev[1]+1e-11,(ev,m)
 if np.linalg.det(E)<0:E[:,0]*=-1
 return dict(m=m,c=c,I=I,diag=ev,axes=E,method=method,volume_m3=float(tri.volume) if tri.is_watertight else None)
MASS={'bottle':.016,'cap':.0022,'plate':.012,'blade_a':.009,'blade_b':.0085,'blade_c':.009,'wire_ring':.00105,'tray':.205,'dispenser':.225,'basin':.285,'flask':.245,'closure':.047,'protector':.012,'tube':.005,'ladle':.091,'box':.095,'container':.095,'lid':.056,'spatula':.125}
FRICTION={'bottle':.40,'cap':.43,'plate':.30,'blade_a':.32,'blade_b':.32,'blade_c':.32,'wire_ring':.32,'tray':.45,'dispenser':.48,'basin':.46,'flask':.42,'closure':.42,'protector':.44,'tube':.4,'ladle':.33,'box':.39,'container':.39,'lid':.42,'spatula':.33}
class Scene:
 def __init__(self,k):
  self.k=k;self.src=BASE/'common/mj_inputs/bottle' if k=='bottle' else BASE/k;self.root=OUT/k;self.root.mkdir(exist_ok=True,parents=True);(self.root/'meshes').mkdir(exist_ok=True)
  self.desc=json.loads((self.src/'scene.json').read_text());self.info={x['id']:x for x in self.desc['objects']};self.names=list(self.info)
  self.params=json.loads((self.src/'params.json').read_text()) if (self.src/'params.json').exists() else []
  self.obj=dict(np.load(self.src/'objects.npz'));self.ids=np.load(self.src/'camera.npz')['ids'];self.N=len(self.ids)
  self.sup=self.desc['support'];self.plane=np.array(self.sup['point'])*.001;self.normal=unit(np.array(self.sup['normal'],float))
  self.v={};self.f={};self.p={};self.rot={};self.phys={};self.visual={};self.mu={};self.entries=[];self.report={};self.shapes={};self.param_keys=set()
  self.dt=.0002
  self.rec('solver','time_step',self.dt,'s','numerical','MuJoCo integration step. The archived camera cadence is kept separately.')
  self.rec('solver','gravity',9.81,'m/s^2','numerical','World +Y points upward. Gravity acts along negative Y.')
  self.rec('table','thickness',.048,'m','prior','Finite support below the supplied contact plane.',conf='low')
  self.rec('table','sliding_friction',.36,'1','prior','Table friction default. Dynamic objects use higher contact priority.',conf='low')
  for name,val in zip(('x','y','z'),self.plane):self.rec('table','anchor_'+name,val,'m','prior' if k in ('scoop','pour','bottle') else 'derived','Nominal lower boundary for suspended objects. No observed worktop contact.' if k in ('scoop','pour','bottle') else 'Support point from the reconstructed scene.',k+'/scene.json','low' if k in ('scoop','pour','bottle') else 'medium')
  for name,val in zip(('x','y','z'),self.normal):self.rec('table','normal_'+name,val,'1','derived','Unit normal from the scene geometry.',k+'/scene.json','medium')
  for n in self.names:self.load(n)
 def rec(self,asset,name,value,unit,kind,evidence,src='common/mj_assets.py',conf='high'):
  if (asset,name) in self.param_keys:return
  self.param_keys.add((asset,name))
  if self.k=='bottle' and src.startswith('bottle/'):src='common/mj_inputs/'+src
  self.entries.append(dict(asset=asset,name=name,value=float(value),unit=unit,kind=kind,used_in_run=True,evidence=evidence,source=src,confidence=conf,stage='mujoco'))
 def find_param(self,n,keys):
  return next((r for r in self.params if r['asset'] in (n,'contact' if n in ('plate','box','tray','base','container') else n) and r['name'] in keys and r.get('used_in_run',True)),None)
 def load(self,n):
  v=self.v[n]=self.obj[n+'_v'].astype(float)*.001;f=self.f[n]=self.obj[n+'_f'].astype(int)
  p=self.p[n]=self.obj[n+'_P'].astype(float)*.001;R=self.rot[n]=self.obj[n+'_R'].astype(float)
  assert len(p)==len(R)==self.N and np.max(abs(np.linalg.det(R)-1.))<1.e-4
  self.visual[n]=[]
  for mid,mat in enumerate(self.info[n]['materials']):
   faces=f[self.obj[n+'_mat']==mid]
   if not len(faces):continue
   fn=f'{n}_m{mid}';write_mesh(self.root/'meshes'/(fn+'.obj'),v,faces)
   self.visual[n].append((fn,mat,len(faces)))
  assert sum(x[2]for x in self.visual[n])==len(f)
  for param,unit_name,default,candidates,why in [
   ('mass','kg',MASS.get(n,.100),('dry_mass','body_mass','mass_kg','mass'),'Dry hardware mass prior by object type. No scale measurement is present.'),
   ('sliding_friction','1',FRICTION.get(n,.41),('sliding_friction','dynamic_friction','effective_slide_ratio','kinetic_friction','friction_coefficient'),'Effective dry sliding prior. This coefficient has not been separately measured.')]:
   src=self.find_param(n,candidates)
   value=float(src['value']) if src else default
   if src and src['unit']=='g':value*=.001
   if src:self.rec(n,param,value,unit_name,src['kind'],src['evidence'],src['source'],src['confidence'])
   else:self.rec(n,param,value,unit_name,'prior',why,conf='low')
   if param=='mass':self.phys[n]=mass_model(v,f,value)
   else:self.mu[n]=value
  x=self.phys[n]
  for key,z in zip(('x','y','z'),x['c']):self.rec(n,'center_of_mass_'+key,z,'m','derived',x['method']+'.',self.k+'/objects.npz','low')
  for key,z in zip(('xx','yy','zz','xy','xz','yz'),[x['I'][i,j] for i,j in ((0,0),(1,1),(2,2),(0,1),(0,2),(1,2))]):self.rec(n,'inertia_'+key,z,'kg*m^2','derived',x['method']+' and the assigned mass. Tensor at the center of mass in local axes.',self.k+'/objects.npz','low')

 def newmodel(self,names,mode='scene'):
  self.active=names;self.mode=mode;self.count={};self.hulls={};self.rules={};self.free=[];self.joint_tracks={};self.colliders={};self.contacts=[]
  x=self.xml=ET.Element('mujoco',model=self.k+'_'+mode)
  el(x,'compiler',angle='radian',autolimits='true',inertiafromgeom='false',balanceinertia='false',fusestatic='false')
  el(x,'option',timestep=self.dt,gravity=[0,-9.81,0],solver='Newton',integrator='implicitfast',iterations=65,tolerance=1e-10,cone='elliptic',impratio=3)
  el(x,'size',memory='48M')
  el(x,'statistic',center=self.plane+[0,.09,0],extent=.85)
  vis=el(x,'visual');el(vis,'global',offwidth=1280,offheight=720,azimuth=90,elevation=-20)
  el(vis,'map',znear=.002,zfar=9)
  el(vis,'headlight',diffuse=[.45,.45,.45],ambient=[.26,.26,.26],specular=[.2,.2,.2])
  self.assets=el(x,'asset');world=self.world=el(x,'worldbody')
  O=self.plane;B=mat_z(self.normal);size=np.array(self.sup['size'],float)*.001
  el(self.assets,'material',name='worktop',rgba=[.24,.165,.111,1],specular=.2,shininess=.17)
  el(world,'geom',name='support',type='box',size=[size[0]/2,size[1]/2,.024],pos=O-.024*self.normal,quat=quat(B),material='worktop',friction=[.36,.001,.00008],priority=0,condim=4,solref=[.00052,1],solimp=[.96,.995,.0006],group=0)
  target=np.mean([self.p[n][0]+self.rot[n][0]@self.phys[n]['c']for n in names],0)
  center=np.mean([self.p[n].mean(0) for n in names],0);radius=max(.25,max(float(norm(self.p[n]-center).max()+norm(self.v[n]).max()) for n in names))
  for key,eye,goal in [('overview',center+np.array([1.2,1.2,1.55])*radius,center),('detail',target+np.array([.29,.32,.42]),target),('side',center+np.array([0,.38,2.6])*radius,center)]:
   el(world,'camera',name=key,pos=eye,xyaxes=look(eye,goal),fovy=45)
  el(world,'light',name='studio',pos=target+[.45,.9,.6],dir=unit(np.array([-.45,-.9,-.6])),diffuse=[.63,.62,.58],specular=[.27,.27,.27],castshadow='true')
  el(world,'light',name='fill',pos=target+[-.55,.65,-.3],dir=unit(np.array([.55,-.65,.3])),diffuse=[.32,.38,.44],specular=[.14,.15,.16],castshadow='false')
  return world
 def body(self,n,parent=None,pos=None,R=None):
  parent=self.world if parent is None else parent;isfree=pos is None
  b=el(parent,'body',name=n,pos=self.p[n][0] if isfree else pos,quat=quat(self.rot[n][0] if isfree else R))
  x=self.phys[n]
  el(b,'inertial',pos=x['c'],mass=x['m'],quat=quat(x['axes']),diaginertia=x['diag'])
  if isfree:
   el(b,'freejoint',name=n+'_free');self.free.append(n)
  for mesh,material,nf in self.visual[n]:
   rgb=material.get('color',[.44,.44,.44]);a=1.-.6*material.get('transmission',0)
   el(self.assets,'material',name=mesh,rgba=[*rgb[:3],a],metallic=material.get('metallic',0),roughness=material.get('roughness',.4),specular=.15+.65*material.get('metallic',0),shininess=max(.02,1.-material.get('roughness',.4)))
   el(self.assets,'mesh',name=mesh,file='meshes/'+mesh+'.obj',inertia='shell')
   el(b,'geom',name=mesh+'_visual',type='mesh',mesh=mesh,material=mesh,group=2,density=0,contype=0,conaffinity=0)
  self.count[n]=0;self.colliders[n]=[]
  self.collision(b,n)
  return b
 def collider(self,b,n,typ,**kw):
  self.count[n]+=1
  lbl=f'{n}_contact_{self.count[n]:03}'
  ent=el(b,'geom',name=lbl,type=typ,group=3,rgba=[.16,.76,.59,0.],density=0,contype=1,conaffinity=1,priority=1,condim=4,friction=[self.mu[n],.0006,.00003],solref=[.00052,1],solimp=[.97,.995,.0005],**kw)
  self.colliders[n].append(lbl);return ent
 def capsule(self,b,n,a,d,r):self.collider(b,n,'capsule',fromto=np.r_[a,d]*.001,size=r*.001)
 def box(self,b,n,c,h,R=np.eye(3)):self.collider(b,n,'box',pos=np.asarray(c)*.001,size=np.asarray(h)*.001,quat=quat(R))
 def cyl(self,b,n,r,lo,hi):
  self.collider(b,n,'cylinder',pos=[0,0,(lo+hi)*.0005],size=[r*.001,(hi-lo)*.0005])
 def hull(self,b,n,P,reps=1):
  # P is a small local convex part, never the whole shell of an open vessel.
  x=np.asarray(P,dtype=float).reshape(-1,3);x=np.unique(np.round(x,7),axis=0)
  if len(x)<4 or np.linalg.matrix_rank(x-x.mean(0),tol=1e-6)<3:raise ValueError((n,x))
  H=ConvexHull(x);points=x[H.vertices];number=len(self.hulls)+1;key=f'{n}_part_{number:03}'
  origin=points.mean(0);points=points-origin
  self.hulls[key]=int(len(points))
  # Use millimetre-scale vertex values and declare the conversion to SI explicitly.
  el(self.assets,'mesh',name=key,vertex=points,scale=[.001]*3,inertia='convex')
  for i in range(reps):
   R=Rz(i*2*np.pi/reps);self.collider(b,n,'mesh',mesh=key,pos=R@origin*.001,quat=quat(R))
 def revolve(self,b,n,cells,nt=16):
  a=np.pi/nt
  for profile in cells:
   points=[[r*np.cos(a),q*r*np.sin(a),z] for r,z in profile for q in (-1,1)]
   self.hull(b,n,points,nt)
 def tub(self,b,n,v,N):
  # Cross-sections follow the exact rounded-rectangle contour. Each corner is made from four wedges.
  rings=v.reshape(-1,N,3);nr=len(rings);assert nr==12
  self.hull(b,n,rings[[0,11]])
  arc=N//4
  for corner in range(4):
   ix=np.rint(np.linspace(0,arc-1,5)).astype(int)+corner*arc
   for i,j in zip(ix,np.r_[ix[1:],(corner+1)*arc]):
    pp=rings[:,np.arange(i,j+1)%N]
    self.hull(b,n,pp[[0,1,2,9,10,11]])
    self.hull(b,n,pp[2:10])
 def collision(self,b,n):
  v=self.v[n]*1000
  if n in ('tray','basin') and len(v)==576:self.tub(b,n,v,48)
  elif n=='plate':
   h=-v[:,2].min();self.cyl(b,n,54,-h,1.39-h)
   self.revolve(b,n,[[(r,z-h) for r,z in pr] for pr in [[(53.5,0),(54,0),(59,1),(64,2),(64,3.45),(59,2.35),(53.5,1.39)],[(64,2),(69,4),(80,11),(80,12.55),(69,5.7),(64,3.45)],[(80,11),(88,14),(91.48,15.1),(91.48,15.68),(90.65,h),(88.3,15.76),(80,12.55)]]],24)
  elif n=='dispenser':
   self.cyl(b,n,26,-167,-164)
   self.revolve(b,n,[[(25,-167),(29,-166),(30,-162),(30,-73),(27.4,-75),(27.4,-161),(25,-164)],[(30,-73),(31.5,-66),(31.5,-27),(27,-29),(27,-67),(27.4,-75)],[(31.5,-29),(32,-23),(31,-18),(6,-20),(6,-27),(27,-29)],[(31,-20),(33,-15),(33,-2),(32,0),(30,0),(27,-6),(12,-16),(6,-20)]],20)
   for i in range(4):self.hull(b,n,v[1728+i*80:1728+(i+1)*80])
  elif n=='flask':
   self.cyl(b,n,29,-189,-183)
   self.revolve(b,n,[[(26,-189),(29,-189),(32.6,-184),(33,-177),(28.8,-178),(26,-183)],[(33,-177),(33,-33),(28,-30),(28.8,-36),(28.8,-178)],[(33,-33),(29.5,-25),(27,-23),(23.8,-23),(24.8,-25),(28,-30),(28.8,-36)],[(27,-23),(27.6,-18),(27.4,-2),(26.8,-.3),(24.4,0),(23.8,-1),(23.8,-23)]],20)
  elif n=='closure':
   self.revolve(b,n,[[(3.65,0),(31.5,0),(33,1.3),(33,21),(31.2,23),(3.65,23)],[(3.65,23),(14,23),(8,26.5),(5.7,38),(4.8,39),(3.65,39)]],16)
   self.hull(b,n,v[720:])
  elif n=='tube':
   self.revolve(b,n,[[(2.4,-144),(3.5,-144),(3.5,-.34),(2.4,-.34)]],12)
  elif n=='protector':
   self.revolve(b,n,[[(31.75,0),(32.5,1),(31.5,17),(30,20),(27,21.7),(27,19.7),(29,17.5),(29,2),(30,.1)],[(5,19.7),(27,19.7),(27,21.7),(5,21.2)]],16)
  elif n=='ladle':
   bowl=v[:1488].reshape(31,48,3);self.cyl(b,n,4.15,bowl[0,0,2],bowl[-1,0,2])
   for i,j in [(0,3),(3,6),(6,9),(9,11),(11,13),(13,15)]:
    pieces=np.r_[i:j+1,30-j:31-i];self.revolve(b,n,[[(bowl[e,0,0],bowl[e,0,2])for e in pieces]],16)
   h=v[1488:].reshape(-1,16,3)
   for i in range(0,len(h)-1,2):self.hull(b,n,h[i:i+3])
  elif n=='wire_ring':
   c=v.reshape(64,12,3).mean(1)[::2]
   for i in range(len(c)):self.capsule(b,n,c[i-1],c[i],.84)
  elif n.startswith('blade_'):
   self.revolve(b,n,[[(3.25,-1),(5.6,-1),(5.6,1),(3.25,1)]],12)
   self.hull(b,n,v[(v[:,0]>4.9)&(v[:,0]<22.1)])
   self.hull(b,n,v[v[:,0]>=19.5])
   for s in (-1,1):
    self.hull(b,n,v[(v[:,0]<11.1)&(s*v[:,1]>=4.85)])
  else:self.other_shapes(b,n,v)


 def other_shapes(self,b,n,v):
  if n in ('bottle','cap'):self.bottle_shape(b,n)
  elif n in ('container','lid'):
   rings=v[:-2].reshape(-1,56,3)
   if n=='container':
    cells=[[0,1,2,3,4,5,6,24,25,26,27,28,29],[6,7,8,22,23,24],[8,9,10,20,21,22],list(range(10,21))]
   else:
    cells=[[0,1,2,23,24,25],[2,3,4,5,6,20,21,22,23],[6,7,8,9,17,18,19,20],list(range(9,18))]
   self.hull(b,n,rings[[0,-1]])
   for k in range(4):
    for i,j in ((0,2),(2,4),(4,6),(6,8),(8,14)):
     w=rings[:,np.arange(i+14*k,j+1+14*k)%56]
     for prof in cells:self.hull(b,n,w[prof])
  elif n=='spatula':
   self.spatula(b,n,v)
  else:raise ValueError((n,len(v)))
 def relative(self,p,q):
  Q=self.rot[p].transpose(0,2,1)
  return np.einsum('nij,nj->ni',Q,self.p[q]-self.p[p]),Q@self.rot[q]
 def latch(self,p,q):
  D,R=self.relative(p,q);d=norm(D-D[0]);a=norm(Rot.from_matrix(R@R[0].T).as_rotvec())
  self.lock=(d<.00003)&(a<.00015)
  if not self.lock[0]:raise ValueError('first frame must be closed')
  # The archive supplies seated geometry. Equality is enabled only for the same seat and orientation.
  eq=el(self.xml,'equality');el(eq,'weld',name='seat',body1=p,body2=q,active='true',solref=[.00072,1],solimp=[.99,.999,.0002],torquescale=.06)
  self.rec(q,'weld_time_constant',.00072,'s','numerical','Regularization time constant of the switchable weld.')
  self.rec(q,'weld_lever',.06,'m','numerical','Angular scale for the detachable seat equality when latched.')
  self.rec(q,'seat_offset',D[0,2],'m','derived','Axial seat from the first recorded relative pose.',self.k+'/objects.npz','medium')
  self.rec(q,'seat_tracking_tolerance',.00003,'m','numerical','Relative translation tolerance for replay latch activation.')
  self.rec(q,'seat_angle_tolerance',.00015,'rad','numerical','Relative rotation tolerance for replay latch activation.')
 def assembly(self):
  names=self.active;self.lock=None
  if self.mode=='scene' and self.k=='bottle':self.thread()
  elif self.mode=='scene' and self.k=='key':
   ring=self.body('wire_ring')
   rate=next(float(r['value'])for r in self.params if r['name']=='damping_rate')
   for n in [n for n in names if n!='wire_ring']:
    dp,dr=self.relative('wire_ring',n);theta=np.unwrap(np.arctan2(dr[:,0,2],dr[:,2,2]));beta=np.unwrap(np.arctan2(dr[:,1,0],dr[:,1,1]))
    layer=(Ry(-theta[0])@dp[0])[2]
    p=el(ring,'body',name=n+'_pivot',pos=[0,0,0],quat=quat(Ry(theta[0])))
    el(p,'inertial',pos=[0,0,0],mass=.00002,diaginertia=[1e-9]*3)
    j1=n+'_droop';j2=n+'_swing';self.joint_tracks[j1]=theta;self.joint_tracks[j2]=beta
    el(p,'joint',name=j1,type='hinge',axis=[0,1,0],range=[-.145,.04],ref=theta[0],damping=.00004)
    blade=self.body(n,p,[0,0,layer],Rz(beta[0]));x=self.phys[n]
    damping=rate*(x['I'][2,2]+x['m']*np.dot(x['c'][:2],x['c'][:2]))
    el(blade,'joint',name=j2,type='hinge',axis=[0,0,1],ref=beta[0],damping=damping)
    self.rec(n,'swing_damping',damping,'N*m*s/rad','derived','Kinematic decay rate from the reconstruction times estimated polar inertia about the eyelet.','key/params.json','low')
    self.rec(n,'droop_damping',.00004,'N*m*s/rad','prior','Finite hinge damping for the passive auxiliary axis.',conf='low')
    self.rec(n,'eyelet_offset',layer,'m','derived','Axial ring spacing from the initial relative transform.','key/objects.npz','medium')
    self.rec(n+'_pivot','carrier_mass',.00002,'kg','numerical','Small carrier for the two-axis joint.')
    self.rec(n+'_pivot','isotropic_inertia',1.e-9,'kg*m^2','numerical','Principal inertia per carrier axis.')
    for j,u in zip(('lower','upper'),[-.145,.04]):self.rec(n,'droop_'+j,u,'rad','prior','Passive hinge bound around the recorded droop.',conf='low')
  elif self.mode=='scene' and self.k=='onset':
   self.body('basin');self.body('flask');cap=self.body('closure')
   self.body('tube',cap,[0,0,0],np.eye(3));pr=self.body('protector',cap,[0,0,.0246],np.eye(3))
   _,dr=self.relative('closure','protector');ang=np.unwrap(np.arctan2(dr[:,0,2],dr[:,2,2]))
   self.joint_tracks['cover_hinge']=ang
   el(pr,'joint',name='cover_hinge',type='hinge',axis=[0,1,0],pos=[.034,0,0],range=[-.03,2.10],damping=.0001)
   for name,val in [('offset',.0246),('pin_radius',.034)]:self.rec('protector',name,val,'m','derived','Geometry matching the reconstructed pivot and rotating cap.','onset/objects.npz','medium')
   self.rec('protector','hinge_damping',.0001,'N*m*s/rad','prior','Unmeasured passive flip-cover hinge damping.',conf='low')
   for j,u in zip(('lower','upper'),[-.03,2.10]):self.rec('protector','hinge_'+j,u,'rad','prior','End stops around the reconstructed opening interval.',conf='low')
   self.latch('flask','closure')
  else:
   for n in names:self.body(n)
   if self.mode=='scene' and self.k in ('box','spatula') and 'lid' in names and 'container' in names:self.latch('container','lid')
 def motion(self,m):
  q=np.tile(m.qpos0,(self.N,1))
  for n in self.free:
   a=int(m.joint(n+'_free').qposadr[0]);q[:,a:a+3]=self.p[n]
   w=quat(self.rot[n]);flip=np.where((w[1:]*w[:-1]).sum(1)<0,-1.,1.);sgn=np.r_[1,np.cumprod(flip)]*np.sign(w[0]@m.qpos0[a+3:a+7])
   q[:,a+3:a+7]=w*sgn[:,None]
  for name,track in self.joint_tracks.items():q[:,int(m.joint(name).qposadr[0])]=track
  assert np.max(abs(q[0]-m.qpos0))<1.e-6,(self.k,self.mode,'init')
  v=np.empty((self.N,m.nv),np.float64)
  for i in range(self.N):
   lo=max(i-1,0);hi=min(i+1,self.N-1)
   mj.mj_differentiatePos(m,v[i],self.t[hi]-self.t[lo],q[lo],q[hi])
  lock=np.empty((self.N,0),np.uint8) if self.lock is None else self.lock.astype('uint8')[:,None]
  return q,v,lock
 def save_model(self,path):
  ET.indent(self.xml,space='  ');ET.ElementTree(self.xml).write(path,encoding='utf-8',xml_declaration=True)
  return mj.MjModel.from_xml_path(str(path))


 def bore_test(self,m,d):
  if self.mode=='scene':return None
  n=self.mode;profiles={'bottle':(6,168),'cap':(7,5),'plate':(27,10),'container':(21,42),'tray':(18,60),'basin':(26,98),'flask':(10,175),'dispenser':(3.5,155),'ladle':(10,19),'lid':(20,3.5),'protector':(2,0),'tube':(1.2,0),'closure':(2.,0),'blade_a':(1.5,0),'blade_b':(1.5,0),'blade_c':(1.5,0)}
  if n not in profiles:return None
  offset,depth=profiles[n];direction=1 if n in ('lid','bottle') else -1;mask=np.array([0,0,0,1,0,0],np.uint8);idx=np.zeros(1,dtype=np.int32)
  heights=[];al=m.geom_rgba[:,3].copy();m.geom_rgba[m.geom_group==3,3]=1
  for x,y in [(0.,0.),(offset,0.),(-offset,0.),(0.,offset),(0.,-offset)]:
   origin=self.p[n][0]+self.rot[n][0]@np.array([x,y,-direction*60.])*.001
   v=np.ascontiguousarray(direction*self.rot[n][0][:,2]);z=mj.mj_ray(m,d,origin,v,mask,False,-1,idx)
   heights.append(None if z<0 else float(z-.060))
  m.geom_rgba[:,3]=al
  ok=all(q is None if not depth else q is not None and q>depth*.001 for q in heights)
  result=dict(passed=ok,ray_origin='Depth referenced to local z = 0 with 60 mm of standoff. Collision group 3 only.',direction_local_z=direction,offset_m=offset*.001,minimum_required_depth_m=depth*.001 if depth else None,expected='cavity' if depth else 'through bore',center_plus_x_minus_x_plus_y_minus_y_depth_m=heights)
  if not ok:raise ValueError((self.k,self.mode,'aperture check',result))
  return result
 def verification(self,m,q,v,lock):
  d=mj.MjData(m);names=self.active;bids=[m.body(n).id for n in names];gtable=m.geom('support').id
  P=np.stack([self.p[n] for n in names],1);R=np.stack([self.rot[n] for n in names],1)
  mj.mj_resetDataKeyframe(m,d,0);mj.mj_forward(m,d);bore=self.bore_test(m,d)
  hard=[];maxgap=0.;maxangle=0.;worst=0.;worst_pair=None;nc=0
  for i in range(self.N):
   d.qpos[:]=q[i];d.qvel[:]=v[i];d.eq_active[:]=lock[i];d.time=self.t[i];mj.mj_forward(m,d)
   maxgap=max(maxgap,float(np.max(norm(d.xpos[bids]-P[i]))))
   rel=d.xmat[bids].reshape(-1,3,3)@R[i].transpose(0,2,1)
   maxangle=max(maxangle,float(np.max(np.arctan2(norm((rel-rel.transpose(0,2,1)).reshape(-1,9))/np.sqrt(8.),(np.trace(rel,axis1=1,axis2=2)-1.)/2.))))
   if d.ncon:
    j=d.contact.dist.argmin();pen=float(-d.contact.dist[j])
    if pen>.00001:nc+=1
    if pen>worst:
     worst=pen;worst_pair=dict(frame=int(self.ids[i]),geom=[m.geom(g).name for g in d.contact.geom[j]])
   if not np.isfinite(d.qacc).all():raise ValueError((self.mode,i,'nonfinite'))
  assert maxgap<2.e-7 and maxangle<1.e-5,(self.k,self.mode,maxgap,maxangle)
  replay=dict(frames_tested=self.N,max_origin_error_m=maxgap,max_rotation_error_rad=maxangle,largest_contact_overlap_m=worst,worst_pair=worst_pair,frames_with_overlap_over_10um=nc,latched_frames=int(lock.sum()) if self.k!='bottle' else 0,active_equality_frames=int(lock.sum()),warning_counts=d.warning.number.copy())
  mj.mj_resetDataKeyframe(m,d,0);mj.mj_forward(m,d)
  z0=d.xipos[bids].copy();clearance=np.array([((self.v[n]@self.rot[n][0].T+self.p[n][0]-self.plane)@self.normal).min() for n in names])
  nstep=round(1./self.dt);hit=None;hit_body={n:None for n in names};peak=peak_table=0.;last=None;max_speed=0.;worst_free=None
  for i in range(nstep):
   mj.mj_step(m,d)
   if d.ncon:
    pair=d.contact.geom;mask=(pair==gtable).any(1)
    if mask.any():
     if hit is None:hit=i*self.dt
     peak_table=max(peak_table,float(-d.contact.dist[mask].min()))
     for bid in np.unique(m.geom_bodyid[pair[mask]]):
      name=m.body(bid).name
      if name in hit_body and hit_body[name] is None:hit_body[name]=i*self.dt
     last=i*self.dt
    j=d.contact.dist.argmin()
    if -d.contact.dist[j]>peak:
     peak=float(-d.contact.dist[j]);worst_free=dict(t_s=i*self.dt,geom=[m.geom(g).name for g in pair[j]])
   if i%25==0:
    if not np.isfinite(d.qvel).all():raise ValueError('nonfinite velocities')
    max_speed=max(max_speed,float(norm(d.cvel[bids,3:]).max()))
  mj.mj_forward(m,d);z1=d.xipos[bids];delta=z1-z0
  dyn=dict(release='Zero generalized velocities at the first captured pose. No external control.',steps=nstep,duration_s=d.time,first_table_contact_s=hit,last_table_contact_s=last,peak_table_overlap_m=peak_table,peak_any_contact_overlap_m=peak,worst_contact=worst_free,max_sampled_body_speed_m_s=max_speed,warning_counts=d.warning.number.copy(),bodies={})
  for i,n in enumerate(names):
   dyn['bodies'][n]=dict(initial_visual_clearance_m=clearance[i],first_direct_table_contact_s=hit_body[n],displacement_com_m=delta[i],net_tangential_travel_m=norm(delta[i]-self.normal*(delta[i]@self.normal)),end_com_speed_m_s=norm(d.cvel[bids[i],3:]),end_angular_speed_rad_s=norm(d.cvel[bids[i],:3]))
  assert np.isfinite(d.qpos).all() and abs(d.time-1.)<1.e-6 and not np.any(d.warning.number) and not np.any(replay['warning_counts']),(self.k,self.mode,d.time,d.warning.number,replay['warning_counts'])
  return dict(model=self.mode+'.xml',objects=names,collision_geom_counts=self.count.copy(),nq=m.nq,nv=m.nv,njnt=m.njnt,neq=m.neq,total_mesh_count=m.nmesh,aperture_probe=bore,replay=replay,free_release=dyn)
 def build(self):
  ns=np.load(self.src/'camera.npz')['ns'];self.t=(ns-ns[0]).astype(np.float64)*1.e-9
  assert np.all(np.diff(self.t)>0)
  self.rec('trajectory','frame_period',np.median(np.diff(self.t)),'s','measured','Recorded frame clock in camera alignment.',self.k+'/camera.npz')
  self.rec('solver','contact_time_constant',.00052,'s','numerical','Object contact regularization with damping ratio 1.')
  self.rec('solver','contact_damping_ratio',1.,'1','numerical','Critical contact damping.')
  self.rec('solver','torsional_friction',.0006,'m','prior','Torsional contact radius for condim 4.',conf='low')
  self.rec('solver','max_iterations',65,'1','numerical','Upper bound for Newton iterations.')
  self.rec('solver','tolerance',1.e-10,'1','numerical','Newton convergence tolerance.')
  self.rec('solver','impratio',3.,'1','numerical','Tangential to normal constraint impedance ratio.')
  for a,l in zip('uv',self.sup['size']):self.rec('table','span_'+a,l*.001,'m','derived','Extent from the reconstructed support.',self.k+'/scene.json','medium')
  payload=dict(frame=self.ids,t=self.t,timestamp_ns=ns,object_names=np.array(self.names),pos_m=np.stack([self.p[n]for n in self.names],1),rotation=np.stack([self.rot[n]for n in self.names],1))
  models={};modes=['scene']+self.names
  for mode in modes:
   self.newmodel(self.names if mode=='scene' else [mode],mode);self.assembly();path=self.root/(mode+'.xml')
   m=self.save_model(path);q,v,lock=self.motion(m)
   kf=el(self.xml,'keyframe');el(kf,'key',name='initial',time=0,qpos=q[0],qvel=np.zeros(m.nv))
   m=self.save_model(path);payload[mode+'_qpos']=q;payload[mode+'_qvel']=v;payload[mode+'_eq_active']=lock
   models[mode]=r=self.verification(m,q,v,lock)
   if mode=='scene' and self.k=='bottle':r['screw_cycle']=self.drive_test(m)
   print(self.k,mode,'geoms',m.ngeom,'overlap mm',round(1000*r['replay']['largest_contact_overlap_m'],5),'free peak mm',round(1000*r['free_release']['peak_any_contact_overlap_m'],4),'touch',r['free_release']['first_table_contact_s'],flush=True)
  np.savez_compressed(self.root/'trajectory.npz',**payload)
  dump(self.root/'engine_params.json',self.entries)
  hashes={f:hashlib.sha256((self.src/f).read_bytes()).hexdigest()for f in ('scene.json','objects.npz','camera.npz','params.json') if (self.src/f).exists()}
  verification=dict(scene=self.k,mujoco_version=mj.__version__,frame_count=self.N,first_frame=int(self.ids[0]),last_frame=int(self.ids[-1]),source_sha256=hashes,models=models)
  dump(self.root/'verification.json',verification)
  if self.k=='bottle':shutil.copy2(self.src/'data_sha256.json',self.root/'source_sha256.json')
  if (self.root/'test.xml').is_file():(self.root/'test.xml').unlink()
  if (BASE/'common/mj_replay.py').is_file():shutil.copy2(BASE/'common/mj_replay.py',self.root/'run.py')
  if hasattr(self,'readme'):self.readme()
  return verification


 def spatula(self,b,n,v):
  rings=v[:-2].reshape(-1,40,3)
  # Cut both along and across the working end. The raised edges do not seal the shallow channel.
  for a,z in [(0,2),(2,4),(4,6),(6,8),(8,10),(10,12)]:
   for i,j in zip([0,3,5,7,10,13,15,17],[3,5,7,10,13,15,17,20]):
    self.hull(b,n,rings[a:z+1,np.r_[i:j+1,40-j:41-i]%40])
  for i,j in ((12,14),(14,17),(17,19),(19,21),(21,24),(24,30),(30,33)):
   self.hull(b,n,rings[i:j+1])


 def bottle_shape(self,b,n):
  if n=='cap':
   self.cyl(b,n,13.65,-8.30,-6.0)
   self.revolve(b,n,[[(13.35,-8.30),(13.9,-8.30),(14.9,-8.05),(15.74,-7.4),(15.8,-6.2),(15.8,6.50),(15.69,7.3),(14.90,7.65),(13.4,7.65),(13.40,-6.0)]],24)
   return
  # Positive local Z runs into the bottle, ending at the recessed base.
  self.cyl(b,n,6.2,177.4,179.0)
  self.revolve(b,n,[
    [(12,-5),(12.6,0),(12.6,8.4),(11.,8.4),(10.9,0),(10.7,-5)],
    [(12.6,8.4),(13.2,8.4),(15.1,8.5),(15.15,11.9),(14.1,12.4),(14.,15),(15.15,17),(14.,20),(13.1,20),(12.4,18),(11.1,13),(11.,8.4)],
    [(14.,20),(16.6,24),(20.,29),(24.,37),(23.2,37),(19.1,29),(15.6,24),(13.1,20)],
    [(24.,37),(26.,41),(27.8,46),(29.,52),(29.65,57),(29.75,62),(28.7,62),(28.2,52),(27.,46),(25.2,41),(23.2,37)],
    [(29.75,62),(29.95,68.5),(29.90,75),(29.91,81.5),(28.9,81.5),(27.3,77),(27.3,65),(28.7,62)],
    [(29.91,81.5),(29.91,150.5),(28.9,150.5),(28.9,81.5)],
    [(29.91,150.5),(30.,152.6),(29.95,158.8),(29.65,165),(29.3,171),(28.7,176),(27.8,176),(27.6,156),(28.9,150.5)],
    [(28.7,176),(27.8,179),(26.8,181),(25.1,183),(22.2,184),(19.4,183.8),(19.,181.35),(23.6,181.5),(25.8,180),(27.,178),(27.8,176)],
    [(19.4,183.8),(15.,181),(6.,179),(6.,177.4),(15.,179.35),(19.,181.35)]],24)
 def thread(self):
  bottle=self.body('bottle');ang=self.obj['thread_theta'];z=self.obj['thread_axial']
  p,R=self.relative('bottle','cap')
  phase=np.arctan2(R[0,1,0],R[0,0,0])-ang[0]
  pars={a['name']:a for a in self.params if a['asset']=='thread'}
  lead=pars['lead_per_turn']['value'];lo=pars['minimum_angle']['value'];hi=pars['maximum_angle']['value']
  k=lead/(2*np.pi);assert np.max(abs(z-k*ang))<1.e-9
  cap=self.body('cap',bottle,[0.,0.,z[0]],Rz(phase+ang[0]))
  el(cap,'joint',name='cap_twist',type='hinge',axis=[0,0,1],range=[lo,hi],ref=ang[0],damping=.00028,frictionloss=.00175,solreflimit=[.00062,1],solreffriction=[.00062,1])
  el(cap,'joint',name='cap_slide',type='slide',axis=[0,0,1],range=[k*lo,k*hi],ref=z[0],damping=.004,solreflimit=[.00062,1])
  eq=el(self.xml,'equality');el(eq,'joint',name='screw_lead',joint1='cap_slide',joint2='cap_twist',polycoef=[0,k,0,0,0],active='true',solref=[.00052,1],solimp=[.997,.999,.00005])
  self.joint_tracks={'cap_twist':ang,'cap_slide':z};self.lock=np.ones(self.N,dtype=bool)
  for key in ('lead_per_turn','minimum_angle','maximum_angle','initial_angle'):
   r=pars[key];self.rec('thread',key,r['value'],r['unit'],r['kind'],r['evidence'],r['source'],r['confidence'])
  self.rec('thread','orientation_at_seat',phase,'rad','derived','Constant rotation between the cap print frame and the bottle frame at zero opening.','fluid/drive.npz','medium')
  self.rec('thread','hinge_damping',.00028,'N*m*s/rad','prior','Passive dry screw damping. No torque transducer.',conf='low')
  self.rec('thread','axial_damping',.004,'N*s/m','prior','Passive axial guide damping.',conf='low')
  self.rec('thread','dry_torque',.00175,'N*m','prior','Coulomb resistance default. No measured breakaway torque.',conf='low')
  self.rec('thread','axial_travel_per_radian',k,'m/rad','derived','Lead divided by two pi. Positive local Z points toward the bottle base.','fluid/drive.npz','medium')
  self.rec('thread','limit_time_constant',.00062,'s','numerical','Soft limits on both screw coordinates.')


 def drive_test(self,m):
  d=mj.MjData(m);mj.mj_resetDataKeyframe(m,d,0);q0=m.qpos0[:7].copy();j=m.joint('cap_twist');h=m.joint('cap_slide')
  ai=int(j.qposadr[0]);li=int(h.qposadr[0]);di=int(j.dofadr[0])
  k=m.eq_data[0,1];err=0.;extrema=[0.,-np.inf];samples=[]
  # Kinematic test fixture. Hold the free base at its first pose, retaining active cap dynamics.
  for sgn in (-1,1):
   for it in range(round(.58/self.dt)):
    d.qpos[:7]=q0;d.qvel[:6]=0.;d.qfrc_applied[di]=sgn*.0055
    mj.mj_step(m,d);a=d.qpos[ai];z=d.qpos[li]
    err=max(err,abs(z-k*a));extrema=[min(extrema[0],a),max(extrema[1],a)]
   samples.append([a,z])
  result=dict(fixture='Base reset to first pose at each step. The applied torque is alternately negative and positive for 0.58 seconds.',torque_magnitude_Nm=.0055,max_abs_screw_error_m=err,extrema_rad=extrema,states_at_reversal_and_end_rad_m=samples,warning_counts=d.warning.number.copy())
  assert abs(samples[0][0]+2*np.pi)<.01 and abs(samples[1][0])<.01 and err<.0001 and not d.warning.number.any(),result
  return result


 def readme(self):
  k=self.k;f=int(self.ids[0]);g=int(self.ids[-1]);single=self.names[0]
  title={'key':'Three keys on a wire ring','onset':'Flip cover, removable closure and basin','pour':'Dispensing bottle and tray','scoop':'Ladle and tray','box':'Box with a removable lid','plate':'Sliding plate','spatula':'Lifting a closed box with a spatula','bottle':'Twisting a bottle cap'}[k]
  description={
   'key':'The wire ring moves freely. Each key has two passive axes through its eyelet, with a light numerical carrier between them. The spacing follows the three fitted layers. Each single-key XML detaches that key from the ring.',
   'box':'The lid and container each have six free coordinates. A switchable seat weld holds the lid only when the two recorded poses match their initial closed relationship. Use --unlock to release that weld before free motion.',
   'spatula':'The utensil has a segmented head and a separately profiled shaft. The observed box stays seated under a detachable lid weld. Use --unlock to release it before free motion.',
   'plate':'The shallow rim uses radial sectors around a flat floor. Sliding friction uses the reconstructed effective deceleration ratio. No independent scale measurement underlies the mass.',
   'onset':'The cup, basin and removable closure are rigid bodies. The drinking tube is fixed to the closure. The protector rotates on an offset hinge. A switchable seat weld engages when the reconstructed closure is seated in its initial orientation. Use --unlock to release it.',
   'pour':'The dispenser and tray are independent free bodies. The narrow central outlet in the collision shape is geometric. Hydraulic discharge uses a separately estimated effective area.',
   'scoop':'The ladle uses nested radial profiles and several handle sections. The tray has separate wall and floor colliders.',
   'bottle':'The bottle includes the printed label and tamper ring. Its origin is the cap seat. Local +Z runs from the neck toward the base. The fitted cap angle is negative when opening. The screw uses cap_twist in radians and cap_slide in metres, with q_slide = 0.004 × q_twist / (2π). The available travel is one turn from −2π to zero. The starting angle is −0.55 rad. The screw remains coupled through its limits. Torque and damping are engineering priors. The cap never detaches in this interval.'}[k]
  supplemental=''
  if k in ('onset','pour','scoop','bottle'):
   supplemental+='\nThe rigid model uses dry masses. Liquid behavior is a separate one-way simulation under the fluid directory. Liquid pressure, added mass and momentum do not feed back into this rigid release.\n'
  if k in ('scoop','pour','bottle'):
   supplemental+='\nThe object is held above the support at the start. The lower surface is a nominal scene boundary. Its height does not represent an observed landing.\n'
  readme=f"""# {title}

This package uses MuJoCo 3.3.7 in SI units. World +Y points up. Gravity acts along −Y. The trajectory spans original frames {f} through {g} at {1/np.median(np.diff(self.t)):.6f} Hz. A passive release takes one step every {self.dt:.7f} s.

## Quick start

Run these commands in this directory. The first three examples run without a display. The final command opens the interactive viewer.

    python -m pip install numpy mujoco==3.3.7
    python run.py --mode replay
    python run.py --mode free --frame {f} --seconds 1 --save release.npz
    python run.py --asset {single} --mode free --seconds 1
    python run.py --viewer --mode replay --camera overview

Use a Python installation with a working graphics context for the viewer. On macOS start the viewer command with mjpython. Select the detail or side camera to inspect the start pose.

## Model

Open scene.xml for the complete assembly. Each name below also has a standalone XML including the support. Keep the meshes directory next to these files.

{chr(10).join('- '+n+'.xml'for n in self.names)}

{description}
{supplemental}
Group 0 contains the support. Group 2 contains the visible material meshes. Group 3 contains the transparent contact parts. Collision geometry approximates the surface with primitive shapes and individual convex sections. Hollow objects use separate walls and bottoms. The visual material meshes are disabled for collision. To inspect contact geometry in a custom viewer, set the alpha of group 3 to a visible value and enable that group.

## Motion and initial conditions

The initial keyframe stores the source start pose at rest. Replay assigns the reconstructed coordinates and estimated velocities at each recorded time and calls mj_forward. It reproduces the prescribed geometry. Passive release starts from the selected pose and calls mj_step under gravity, joint limits and contact. Add --moving to retain estimated initial velocities. No hands or external controller drive the passive run. An object held in the capture can therefore drop or tip.

trajectory.npz stores the original frame numbers, source timestamp_ns, relative seconds t, object_names, pos_m and rotation. Rotation matrices transform local column vectors into the world frame. For each XML stem the archive includes matching _qpos, _qvel and _eq_active arrays. Free-joint rotations use the MuJoCo wxyz convention. The standalone assemblies have different coordinate counts.

    import mujoco
    import run
    model, state, reference = run.load("scene")
    run.set_frame(model, state, reference, 0, moving=False)
    mujoco.mj_step(model, state)

## Checks and interpretation

engine_params.json gives the source, confidence and units for mass, inertia, contact and solver settings. Inertia tensors refer to the body center of mass in local axes. Mass and friction entries marked prior require separate calibration for quantitative force predictions.

verification.json records a full pose comparison, collision diagnostics and a one-second passive release for every XML. The reported table-contact times refer to each body's own collision parts. Attached or stacked bodies can be supported indirectly. A large tangential displacement after an elevated release can reflect a physical fall or roll. Overlap is the MuJoCo contact distance under compliant contact. For hollow parts, five rays test the collision geometry at the center and at four offsets. These sparse probes do not certify watertightness or unrestricted motion through every point.
"""
  (self.root/'README.md').write_text(readme)

if __name__=='__main__':
 ap=argparse.ArgumentParser(description=__doc__)
 ap.add_argument('scenes',nargs='*',default=['plate','key','box','spatula','onset','pour','scoop','bottle'])
 args=ap.parse_args()
 for key in args.scenes:
  if key=='bottle' and not (BASE/'common/mj_inputs/bottle/objects.npz').is_file():
   from mj_bottle_input import prepare
   prepare(BASE/'common/mj_inputs/bottle')
  Scene(key).build()

