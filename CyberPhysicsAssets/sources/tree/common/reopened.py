"""Audit reopened Blender deliverables at every integer frame. Do not change or resave scenes."""
import sys,time,os,json,csv,itertools,hashlib
import bpy
import numpy as np
from pathlib import Path
root=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(root/'common'))
from collide import Tree
k=sys.argv[sys.argv.index('--')+1]
p=root/k
qa=p/'qa'
scene=bpy.context.scene
metadata=json.loads((p/'scene.json').read_text())
bodies=[d['id']for d in metadata['objects']]
hand_names=['Left hand | 778 + wrist','Right hand | 778 + wrist']
floor='Workspace | support plane'
labels=['left','right']+bodies+['support']
objs=[scene.objects[n] for n in hand_names+bodies+[floor]]
assert Path(bpy.data.filepath).resolve()==(p/'project/scene.blend').resolve()
ids=np.load(p/'camera.npz')['ids'].astype(int)
assert np.array_equal(ids,np.arange(scene.frame_start,scene.frame_end+1))
raw=dict(np.load(p/'objects.npz'))
hand_in=[np.load(p/('aux/surface%d.npy'%h),mmap_mode='r')for h in range(2)]
for o in objs:
 assert not o.hide_render and not o.hide_viewport
 for m in o.modifiers:
  assert m.show_render==m.show_viewport,(o.name,m.name)
  if m.type=='SUBSURF':assert m.levels==m.render_levels
  if m.type=='MESH_CACHE':assert Path(bpy.path.abspath(m.filepath)).is_file(),m.filepath
def shape(o,dg):
 ev=o.evaluated_get(dg)
 me=ev.data
 M=np.array(ev.matrix_world,dtype=float)
 v=np.empty((len(me.vertices),3),'f');me.vertices.foreach_get('co',v.ravel())
 me.calc_loop_triangles()
 f=np.empty((len(me.loop_triangles),3),'i');me.loop_triangles.foreach_get('vertices',f.ravel())
 assert v.shape[0] and f.shape[0] and np.isfinite(v).all()
 return (v.astype('d')@M[:3,:3].T+M[:3,3])*1000.,f,v.astype('d')*1000.,M
def lengths(v,f):
 ii=f[:,0];jj=f[:,1]
 return np.linalg.norm(v[ii]-v[jj],axis=1)
def radius(v):return float(np.sqrt(np.mean(np.sum((v-v.mean(0))**2,axis=1))))
def hashfile(q):
 h=hashlib.sha256()
 with q.open('rb')as fi:
  for chunk in iter(lambda:fi.read(1048576),b''):h.update(chunk)
 return h.hexdigest()
keys=['left_self_pairs','right_self_pairs','hand_hand_pairs','left_object_pairs','right_object_pairs','object_object_pairs','rigid_self_pairs','surface_table_pairs','vertices_below_table']
trees=[];ref={};errors={};rows=[];pair_detail={};stats={};t0=time.monotonic()
def hit(i,j):
 z=trees[i].hits(trees[j])
 if len(z):
  key=labels[i]+' vs '+labels[j];q=pair_detail.setdefault(key,dict(frames=0,sum_pairs=0,first_frame=fr,first_triangles=z[:5].tolist(),last_frame=fr))
  q['frames']+=1;q['sum_pairs']+=len(z);q['last_frame']=fr
 return len(z)
print('Opened',k,len(ids),labels,flush=True)
with (qa/'reopened.csv.tmp').open('w',newline='') as fcsv:
 writer=None
 for idx,num in enumerate(ids):
  fr=int(num);scene.frame_set(fr,subframe=0.);bpy.context.view_layer.update()
  dg=bpy.context.evaluated_depsgraph_get()
  meshes=[shape(o,dg)for o in objs]
  fv,ff,_,M=meshes[-1];origin=fv.mean(0)
  n=np.cross(fv[ff[0,1]]-fv[ff[0,0]],fv[ff[0,2]]-fv[ff[0,0]]);n/=np.linalg.norm(n)
  if n@metadata['support']['normal']<0:n=-n
  gap=[];errs=[];scales=[];edges=[];localdrift=[];axis=[];penetration=0
  for i,(v,f,vloc,mat)in enumerate(meshes):
   name=labels[i]
   if idx==0:
    trees.append(Tree(v,f))
    stats[name]=dict(vertices=len(v),triangles=len(f),min_support_gap_mm=1.e8,peak_source_error_mm=0.)
    if 2<=i<len(objs)-1:
     ref[i]=(v.copy(),vloc.copy(),radius(v),lengths(v,f),f.copy())
     stats[name].update(maximum_edge_drift_mm=0.,maximum_rms_scale_drift=0.,maximum_basis_scale_drift=0.,maximum_local_vertex_drift_mm=0.,reference_rms_radius_mm=ref[i][2])
   else:
    assert trees[i].n==len(v) and trees[i].t==len(f)
    trees[i].set(v,f)
   if i==len(objs)-1:continue
   d=(v-origin)@n;gap.append(float(d.min()));penetration+=int(np.count_nonzero(d<0))
   st=stats[name];st['min_support_gap_mm']=min(st['min_support_gap_mm'],gap[-1])
   if i<2:
    src=hand_in[i][idx].astype(float)*1000
   else:
    src=raw[name+'_v']@raw[name+'_R'][idx].T+raw[name+'_P'][idx]
    v0,u0,r0,e0,f0=ref[i];assert np.array_equal(f,f0)
    e=float(np.abs(lengths(v,f)-e0).max())
    b=float(np.abs(np.linalg.svd(mat[:3,:3],compute_uv=False)-1.).max())
    r=abs(radius(v)/r0-1)
    l=float(np.linalg.norm(vloc-u0,axis=1).max())
    edges.append(e);axis.append(b);scales.append(r);localdrift.append(l)
    for field,x in [('maximum_edge_drift_mm',e),('maximum_rms_scale_drift',r),('maximum_basis_scale_drift',b),('maximum_local_vertex_drift_mm',l)]:
     st[field]=max(st[field],x)
   errs.append(float(np.linalg.norm(src-v,axis=1).max()))
   st['peak_source_error_mm']=max(st['peak_source_error_mm'],errs[-1])
  rigid=list(range(2,len(objs)-1))
  a=[hit(0,0),hit(1,1),hit(0,1),sum(hit(0,j) for j in rigid),sum(hit(1,j)for j in rigid),sum(hit(i,j)for i,j in itertools.combinations(rigid,2)),sum(hit(j,j) for j in rigid),sum(hit(i,len(objs)-1)for i in range(len(objs)-1)),penetration]
  row=dict(frame=fr,**dict(zip(keys,a)),left_table_gap_mm=gap[0],right_table_gap_mm=gap[1],object_table_gap_mm=min(gap[2:]),max_edge_length_change_mm=max(edges),max_rms_scale_change=max(scales),max_basis_scale_error=max(axis),max_local_vertex_change_mm=max(localdrift),max_hand_cache_error_mm=max(errs[:2]),max_rigid_source_error_mm=max(errs[2:]))
  if not idx:
   writer=csv.DictWriter(fcsv,fieldnames=list(row));writer.writeheader()
  writer.writerow(row);rows.append(row)
  if any(a) and len(errors)<30:errors[fr]=a
  if idx%100==0 or idx==len(ids)-1:
   fcsv.flush();print(k,fr,idx+1,'of',len(ids),'errors',list(errors)[:8],'peak',max(errs),round(time.monotonic()-t0,1),flush=True)
(qa/'reopened.csv.tmp').replace(qa/'reopened.csv')
ct={q:sum(int(r[q]>0)for r in rows)for q in keys}
peak={q:max(r[q]for r in rows)for q in rows[0]if q.startswith('max_')}
minimum={q:min(r[q]for r in rows)for q in rows[0]if q.endswith('_gap_mm')}
del stats['support']['min_support_gap_mm'],stats['support']['peak_source_error_mm']
data=dict(scene=k,blender=bpy.app.version_string,first=int(ids[0]),last=int(ids[-1]),frames=len(ids),objects=stats,
          pass_all=not any(ct.values()) and peak['max_hand_cache_error_mm']<.01 and peak['max_rigid_source_error_mm']<.01 and peak['max_edge_length_change_mm']<.001,
          flagged_frame_counts=ct,unique_flagged_frames=sum(any(r[q]for q in keys)for r in rows),pair_details=pair_detail,
          support_clearance=minimum,rigid_and_cache_metrics=peak,sha256={x:hashfile(p/'project'/x)for x in ['scene.blend','hand0.mdd','hand1.mdd']},
          method='Reopened scene.blend, original frame numbers, evaluated dependency graph, world-space loop triangles, BVH broad phase and SAT triangle pairs. Self checks exclude faces sharing any vertex. Support is measured on the evaluated plane. All tested modifiers have identical viewport and render settings. Units are millimetres except dimensionless scale errors.',
          limits='Discrete surface intersections only. No continuous collision detection or test for complete containment. Water and shader-only bump detail excluded. Rigid edge and scale drift are measured from frame one and the actual world transform, independently of apparent image size.')
(qa/'reopened.json.tmp').write_text(json.dumps(data,indent=2,allow_nan=False))
(qa/'reopened.json.tmp').replace(qa/'reopened.json')
print('SUMMARY',k,ct,minimum,peak,flush=True)

