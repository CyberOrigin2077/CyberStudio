from rigids import *
sys.path.insert(0,'common')
from collide import Tree
def check(k):
 path=Path(k);S=json.load(open(path/'scene.json'));A=dict(np.load(path/'objects.npz'));d=np.load(path/'camera.npz');ids=d['ids'];Y=S['support']['point'][1]
 names=[x['id'] for x in S['objects']];t=[];vv=[];q={}
 for name in names:
  v,f,P,R=[A[name+'_'+suffix] for suffix in ['v','f','P','R']]
  tr=Tree(v,f);assert np.max(np.abs(np.linalg.det(R)-1))<1.e-5
  e=np.sort(f[:,[0,1,1,2,2,0]].reshape(-1,2),axis=1);defects=np.sum(np.unique(e,axis=0,return_counts=True)[1]!=2)
  hits=tr.hits();assert len(hits)==0,(name,hits[:8],len(hits))
  assert not defects
  q[name]={'self_hits':len(hits),'open_edges':int(defects),'mm3':float(distmesh(v,f)),'vertices':len(v),'max_delta_mm':float(np.max(norm(np.diff(P,axis=0))))}
  if name+'_guard_v' in A:
   gt=Tree(A[name+'_guard_v'],A[name+'_guard_f']);q[name]['guard_self']=len(gt.hits());assert not q[name]['guard_self']
  vv.append((v,f,P,R));t.append(tr)
 n=len(names);pairs=[(i,j) for i in range(n) for j in range(i)];cols=[names[i]+'_'+names[j] for i,j in pairs]
 with open(path/'flow/solid_check.csv','w') as f:
  wr=csv.writer(f);wr.writerow(['frame','min_support_clearance_mm',*cols]);rows=[]
  for a,fi in enumerate(ids):
   y=[]
   for ob,(v,tri,P,R) in zip(t,vv):
    x=v@R[a].T+P[a];y.append(x[:,1].min()-Y);ob.set(x)
   row=[int(fi),min(y),*[len(t[i].hits(t[j])) for i,j in pairs]];rows.append(row);wr.writerow(row)
 z=np.array(rows);q.update(frames=len(ids),first=int(ids[0]),last=int(ids[-1]),min_support_mm=float(z[:,1].min()),pair_violations={col:int((z[:,2+j]>0).sum()) for j,col in enumerate(cols)})
 print(k,q)
 (path/'flow/solid_check.json').write_text(json.dumps(q,indent=2))
if __name__=='__main__':
 for name in sys.argv[1:]:check(name)

