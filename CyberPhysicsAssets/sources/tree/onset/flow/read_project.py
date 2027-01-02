"""Load native Blender projects and check the time-varying water and hand controls against their source samples."""
import bpy,numpy as np,sys,os,time,json
from pathlib import Path
p=Path(bpy.data.filepath).resolve();k=p.parent.parent;f=k/'flow';s=bpy.context.scene;w=next(o for o in s.objects if o.name.startswith('Liquid |'));ids=np.load(k/'camera.npz')['ids'];side=p.name=='side.blend'
deps=sorted(set(bpy.utils.blend_paths(absolute=False,packed=False)));assert deps==['//hand0.mdd','//hand1.mdd','//liquid.abc'],deps
assert all(Path(bpy.path.abspath(x)).is_file() for x in deps)
assert (s.camera.name=='Side')==side
checks=ids if not side else np.unique(np.linspace(ids[0],ids[-1],35).round().astype(int))
hands=[next(o for o in s.objects if o.name.startswith(t+' hand |')) for t in ('Left','Right')]
V=[np.load(k/'aux'/f'surface{i}.npy',mmap_mode='r') for i in range(2)]
def pos(m):
 q=np.empty((len(m.vertices),3),'f');m.vertices.foreach_get('co',q.ravel());return q
err=[0.,0.];begin=time.time()
for fi in checks:
 s.frame_set(int(fi));dg=bpy.context.evaluated_depsgraph_get();idx=fi-ids[0]
 for h,O in enumerate(hands):
  v=pos(O.evaluated_get(dg).data);err[h]=max(err[h],float(np.max(abs(v-V[h][idx]))*1000))
 m=w.evaluated_get(dg).data;v=pos(m);t=np.empty(len(m.loops),'i');m.loops.foreach_get('vertex_index',t)
 with np.load(f/'mesh'/f'{fi:04d}.npz') as z:assert np.array_equal(z['v'],v) and np.array_equal(z['f'].ravel(),t),(k.name,p.name,fi)
 if idx%500==0:print(k.name,p.name,fi,round(time.time()-begin,2),err,flush=True)
assert max(err)<.001
meta=dict(project=p.name,frames_checked=len(checks),first=int(checks[0]),last=int(checks[-1]),relative_paths=deps,camera=s.camera.name,water_exact_vertices=True,water_exact_topology=True,hand_maximum_error_mm=err,elapsed_s=time.time()-begin)
(f/('native_'+p.stem+'.json')).write_text(json.dumps(meta,indent=2));print('PASS',meta,flush=True)

