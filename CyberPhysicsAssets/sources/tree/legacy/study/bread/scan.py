import bpy,numpy as np,sys,csv,time,json
from pathlib import Path
from mathutils.bvhtree import BVHTree
args=sys.argv[sys.argv.index('--')+1:];tag=args[0]
s=bpy.context.scene
objs=sorted([o for o in s.objects if any(m.type=='MESH_CACHE' for m in o.modifiers)],key=lambda o:o.modifiers[0].filepath)
for o in objs:o.modifiers[1].levels=o.modifiers[1].render_levels=2
table=next(o for o in s.objects if 'tabletop' in o.name)
tabpts=[table.matrix_world@v.co for v in table.data.vertices];print('table',tabpts,flush=True);T=BVHTree.FromPolygons(tabpts,[tuple(p.vertices) for p in table.data.polygons])
start=time.perf_counter()
with open('work/'+tag+'.csv','w',buffering=1) as fp:
 w=csv.writer(fp);w.writerow(['frame','left_right','left_loaf','right_loaf','left_table','right_table','loaf_table','left_min_z_mm','right_min_z_mm','loaf_min_z_mm'])
 for f in range(128,1776):
  s.frame_set(f);dg=bpy.context.evaluated_depsgraph_get()
  trees=[BVHTree.FromObject(o,dg) for o in objs]
  co=[]
  for j,o in enumerate(objs):
   x=o.evaluated_get(dg).data
   z=np.empty(len(x.vertices)*3,'f');x.vertices.foreach_get('co',z);co.append(round(float(z[2::3].min())*100,4))
   if f==128:
    x.calc_loop_triangles();tri=np.empty((len(x.loop_triangles),3),'i');x.loop_triangles.foreach_get('vertices',tri.ravel());np.save('work/tri%d.npy'%j,tri)
    v=z.reshape(-1,3)[tri];print(o.name,'volume',np.einsum('ij,ij->',v[:,0],np.cross(v[:,1],v[:,2]))/6,flush=True)
  row=[f]+[len(trees[i].overlap(trees[j])) for i,j in [(0,1),(0,2),(1,2)]]+[len(t.overlap(T)) for t in trees]+co;w.writerow(row)
  if f%100==0:print(f,row[1:],round(time.perf_counter()-start,2),flush=True)
