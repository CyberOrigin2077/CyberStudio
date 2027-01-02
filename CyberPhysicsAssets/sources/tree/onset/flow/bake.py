"""Bake world-space triangular water meshes. Axes disabled on the export time-tag modifier."""
from pathlib import Path
import bpy,numpy as np,os,time,json
k=Path(os.environ.get('TASK','.')).resolve();p=k/'flow';d=p/'mesh';ids=np.load(p/'state.npz')['frame']
bpy.ops.wm.read_factory_settings(use_empty=True);s=bpy.context.scene;s.frame_start=int(ids[0]);s.frame_end=int(ids[-1]);s.render.fps=30;s.render.fps_base=30*519/15625
m=bpy.data.meshes.new('Hydrodynamic surface');o=bpy.data.objects.new('Liquid',m);s.collection.objects.link(o);o.select_set(True);bpy.context.view_layer.objects.active=o
tag=o.modifiers.new('Sample time','SMOOTH');tag.factor=0.;tag.use_x=tag.use_y=tag.use_z=False
for f in [s.frame_start,s.frame_end]:tag.keyframe_insert(data_path='factor',frame=f)
seen=set();log=[];prior=-1
def load(scene,*args):
 global prior
 f=scene.frame_current
 if prior==f or f<s.frame_start or f>s.frame_end:return
 try:
  with np.load(d/f'{f:04d}.npz') as a:v=np.ascontiguousarray(a['v'],'f');tri=np.ascontiguousarray(a['f'],'i')
  assert tri.max()<len(v) and tri.min()>=0 and np.isfinite(v).all()
  m.clear_geometry();m.vertices.add(len(v));m.vertices.foreach_set('co',v.ravel());m.loops.add(tri.size);m.loops.foreach_set('vertex_index',tri.ravel())
  m.polygons.add(len(tri));m.polygons.foreach_set('loop_start',np.arange(len(tri),dtype='i')*3);m.polygons.foreach_set('use_smooth',np.ones(len(tri),bool));m.update(calc_edges=True)
  seen.add(f);prior=f
 except Exception as e:log.append((f,str(e)));raise
bpy.app.handlers.frame_change_pre.append(load);s.frame_set(s.frame_start);bpy.context.view_layer.update()
target=k/'project/liquid.abc';tmp=p/'baking.abc'
r=bpy.ops.wm.alembic_export(filepath=str(tmp),start=s.frame_start,end=s.frame_end,selected=True,flatten=True,uvs=False,normals=False,vcolors=False,face_sets=False,orcos=False,triangulate=False,global_scale=1,export_custom_properties=False,as_background_job=False)
bpy.app.handlers.frame_change_pre.remove(load)
assert not log and len(seen)==len(ids) and r=={'FINISHED'},(log[:4],len(seen))
bpy.data.objects.remove(o,do_unlink=True);bpy.ops.wm.alembic_import(filepath=str(tmp),set_frame_range=False,as_background_job=False,always_add_cache_reader=True)
w=bpy.context.object;w.modifiers[0].read_data={'VERT','POLY'}
if hasattr(w.modifiers[0],'use_vertex_interpolation'):w.modifiers[0].use_vertex_interpolation=False
for fi in ids:
 f=int(fi);s.frame_set(f);dg=bpy.context.evaluated_depsgraph_get();m=w.evaluated_get(dg).data
 a=np.load(d/f'{f:04d}.npz');v=np.empty((len(m.vertices),3),'f');m.vertices.foreach_get('co',v.ravel())
 t=np.empty(len(m.loops),'i');m.loops.foreach_get('vertex_index',t)
 assert np.array_equal(v,a['v']) and np.array_equal(t,a['f'].ravel()),f
tmp.replace(target)
meta={'filename':target.name,'frames_checked':len(ids),'first':s.frame_start,'last':s.frame_end,'maximum_vertex_error_mm':0.,'exact_faces':True,'bytes':target.stat().st_size}
(p/'liquid_readback.json').write_text(json.dumps(meta,indent=2));print(k.name,meta,flush=True)

