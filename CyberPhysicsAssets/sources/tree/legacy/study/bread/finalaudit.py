from pathlib import Path
import csv,hashlib,json,numpy as np,sys
from flags import load
base=Path('../../bread/fresh_extract/project')
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def runs(a):return a[np.any(a[:,1:10]>0,1),0].astype(int)
def mm(p,n):return np.memmap(p,mode='r',dtype='>f4',offset=8+1648*4,shape=(1648,n,3)).astype(float)*100
a=load('clean1');assert np.array_equal(a[:,0],np.arange(128,1776))
for tag in sys.argv[1:]:
 b=load(tag)
 if len(b)==1648:assert np.array_equal(b[:,0],np.arange(128,1776))
 else:assert np.array_equal(b[:,0],runs(a)),(tag,runs(a),b[:,0])
 a[b[:,0].astype(int)-128]=b
def check(p):
 print(p,'remaining',runs(a),'minZ',a[:,10:].min(0))
check('clean')
old=np.loadtxt('work/base.csv',delimiter=',',skiprows=1);self0=np.loadtxt('self_frames.csv',delimiter=',',skiprows=1)
assert np.array_equal(old[:,0],a[:,0]) and np.array_equal(self0[:,0],a[:,0])
st=np.hstack([old[:,0:7],self0[:,1:4],old[:,7:]])
assert st.shape==a.shape
info={}
for name,d in [('before',st),('after',a)]:
 r=dict(left_right_frames=int((d[:,1]>0).sum()),left_loaf_frames=int((d[:,2]>0).sum()),right_loaf_frames=int((d[:,3]>0).sum()),hand_loaf_frames=int(np.any(d[:,2:4]>0,1).sum()),table_frames=int(np.any(d[:,4:7]>0,1).sum()),min_clearance_to_table_mm=float(d[:,10:].min()+172),left_self_frames=int((d[:,7]>0).sum()),right_self_frames=int((d[:,8]>0).sum()),loaf_self_frames=int((d[:,9]>0).sum()),any_intersection_frames=len(runs(d)))
 info[name]=r
metrics=json.load(open('clean_metrics.json'));desc={'scope':'Blender 4.5.16. All original integer frames, viewport subdivision matched render level two. All six cross-object pairs among hands with sleeves, loaf and table plus three within-object BVH tests. Within each mesh, same polygons and pairs sharing a vertex were excluded. No swept-time or solid containment proof.','first':128,'last':1775,'frames':len(a),'measurements':info,'geometry':metrics,'sha256':{p.name:digest(p) for p in Path('clean').glob('*') if p.suffix in ['.mdd','.blend']}}
cor=[]
for n,m in [('hand_0',1018),('hand_1',1018),('loaf',585)]:
 x=mm(Path('clean')/(n+'.mdd'),m);y=mm(base/(n+'.mdd'),m)
 for tag,sl in ([(n,slice(0,778)),(n+'_sleeve',slice(778,None))] if m>585 else [(n,slice(None))]):
  c=np.linalg.norm(x[:,sl]-y[:,sl],axis=-1);peak=c.max(1);cor.append(peak)
  desc[tag]=dict(max_shift_mm=float(c.max()),p95_vertex_shift_mm=float(np.percentile(c,95)),p95_peak_shift_mm=float(np.percentile(peak,95)),peak_frame=int(peak.argmax()+128),frames_above_0_01_mm=int((peak>.01).sum()))
print(json.dumps(desc,indent=2));assert not runs(a).size and a[:,10:].min()>-172 and metrics['min_tet_ratio']>0
Path('clean_audit.json').write_text(json.dumps(desc,indent=2)+'\n')
with open('clean_contact.csv','w') as f:
 w=csv.writer(f);names=open('work/clean10.csv').readline().strip().split(',')[1:]
 w.writerow(['frame']+['before_'+i for i in names]+['after_'+i for i in names]+[f'{k}_max_shift_mm' for k in ['left','left_sleeve','right','right_sleeve','loaf']])
 for i,(x,y) in enumerate(zip(st,a)):w.writerow([int(y[0]),*x[1:],*y[1:],*[round(float(v[i]),6) for v in cor]])
