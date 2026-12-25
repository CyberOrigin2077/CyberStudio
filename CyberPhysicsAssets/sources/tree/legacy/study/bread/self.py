import bpy,numpy as np,sys,time,csv
from mathutils.bvhtree import BVHTree
from pathlib import Path
s=bpy.context.scene;objs=sorted([o for o in s.objects if any(m.type=='MESH_CACHE' for m in o.modifiers)],key=lambda o:o.modifiers[0].filepath)
for o in objs:o.modifiers[1].levels=o.modifiers[1].render_levels=2
part=int(sys.argv[sys.argv.index('--')+1]);mode=sys.argv[sys.argv.index('--')+2];t=time.perf_counter();graph={}
with open('work/self_%s%d.csv'%(mode,part),'w',buffering=1) as f:
 w=csv.writer(f);w.writerow(['frame','left','right','loaf','left_area','right_area','loaf_area'])
 for frame in range(128+part,1776,4):
  s.frame_set(frame);dg=bpy.context.evaluated_depsgraph_get();counts=[];areas=[]
  for h,o in enumerate(objs):
   m=o.evaluated_get(dg).data
   if h not in graph:graph[h]=[frozenset(p.vertices) for p in m.polygons]
   tree=BVHTree.FromObject(o,dg);pairs=tree.overlap(tree)
   a=graph[h];hit={(min(i,j),max(i,j)) for i,j in pairs if i!=j and a[i].isdisjoint(a[j])};counts.append(len(hit))
   near=set(n for ij in hit for n in ij);areas.append(round(sum(m.polygons[n].area for n in near)*1e4,3))
  w.writerow([frame,*counts,*areas])
  if frame%160==0:print(frame,counts,round(time.perf_counter()-t,1),flush=True)
