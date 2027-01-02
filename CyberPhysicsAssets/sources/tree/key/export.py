from geo import *
import trimesh
dt=519/15625
def body(v,f,mat=None):
 m=trimesh.Trimesh(vertices=np.asarray(v),faces=np.asarray(f),process=False)
 assert m.is_watertight and m.is_winding_consistent,(m.is_watertight,m.is_winding_consistent,m.euler_number)
 if m.volume<0:m.invert()
 assert m.volume>0 and np.min(m.area_faces)>1e-9
 return np.array(m.vertices),np.array(m.faces,'i'),(np.asarray(mat,'i')if mat is not None else np.zeros(len(m.faces),'i'))
def loft(rings,cap=True):
 v=np.vstack(rings);n=len(rings[0]);assert all(len(x)==n for x in rings)
 f=[]
 def quad(a,b,c,d):f.extend([[a,b,c],[a,c,d]])
 for k in range(len(rings)-1+int(not cap)):
  a=k*n;b=(k+1)%len(rings)*n
  for j in range(n):q=(j+1)%n;quad(a+j,a+q,b+q,b+j)
 if cap:
  v=np.vstack([v,rings[0].mean(0),rings[-1].mean(0)])
  for j in range(n):
   q=(j+1)%n;t=(len(rings)-1)*n;f.extend([[len(v)-2,q,j],[len(v)-1,t+j,t+q]])
 return body(v,f)
def mat(name,color,metal=.0,rough=.38):return dict(name=name,color=color,metallic=metal,roughness=rough)
def norm(x):return np.linalg.norm(x,axis=-1)
def clearance(v,P,R):return np.array([(v@r[2]).min()for r in R])+P[:,2]
def add(objects,k,mesh,P,R,mats,collision=True,guard=None):
 v,f,ma=mesh
 assert len(P)==len(R);assert np.max(abs(R@R.transpose(0,2,1)-np.eye(3)))<1.e-5
 assert np.min(np.linalg.det(R))>.99999 and ma.max()<len(mats)
 objects[k]=(dict(id=k,materials=mats,hand_collision=collision),dict(v=v,f=f,mat=ma,P=P,R=R))
 if guard is not None:objects[k][1].update(guard_v=guard[0],guard_f=guard[1])
def save(s,objects,metrics,parameters,checks):
 ps=Path(s.k);out={};js=[]
 for k,(desc,vals) in objects.items():
  js.append(desc);d=vals.copy();c=clearance(d['v'],d['P'],d['R'])
  print(k,len(d['v']),len(d['f']),'clearance',round(c.min(),4),'max step',round(norm(np.diff(d['P'],axis=0)).max(),2),flush=True)
  assert c.min()>=-.001 and len(c)==len(s.ids)
  checks[k+'_min_clearance_mm']=float(c.min())
  d['P']=s.world(d['P']);d['R']=s.base@d['R'];out.update({k+'_'+n:v for n,v in d.items()})
 assert np.array_equal(s.ids,np.load(ps/'camera.npz')['ids'])
 for v in out.values():assert np.isfinite(v).all()
 np.savez(ps/'objects.npz',**out)
 support=dict(point=s.org.tolist(),normal=s.nrm.tolist(),size=[1300.,1000.])
 (ps/'scene.json').write_text(json.dumps(dict(objects=js,support=support),indent=2))
 (ps/'params.json').write_text(json.dumps(parameters,indent=2,allow_nan=False))
 (ps/'rig/audit.json').write_text(json.dumps(checks,indent=2,allow_nan=False))
 assert len(metrics)==3
 np.savetxt(ps/'metrics.csv',np.column_stack([s.ids]+list(metrics.values())),delimiter=',',header=','.join(['frame']+list(metrics)),fmt=['%d','%.6g','%.6g','%.6g'],comments='')
def params(s):
 a=[]
 def rec(asset,name,value,u,kind,evidence,source=None,confidence='medium'):
  a.append(dict(asset=asset,name=name,value=float(value),unit=u,kind=kind,used_in_run=kind!='assumed',evidence=evidence,source=source or s.k+'/solve.py',confidence=confidence))
 for key,x in zip(['height_at_anchor','slope_x','slope_z'],s.coef):
  rec('table',key,x*.001 if key=='height_at_anchor' else x,'m' if key=='height_at_anchor' else '1','fit',f'Stereo wood surface, {int(s.inliers)} inliers in {int(s.captures)} frame pairs. Median absolute plane residual {float(s.mae):.2f} mm. Anchor x=0.800 m, z=0.240 m.',s.k+'/rig/plane.npz')
 rec('solver','time_step',dt,'s','measured','Aligned camera timestamps.',s.k+'/camera.npz','high')
 return a,rec
