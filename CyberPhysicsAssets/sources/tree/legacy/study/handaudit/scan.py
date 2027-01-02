"""Evaluate both hand meshes at render subdivision in the base scene, without saving a .blend."""
import bpy,numpy as np,os,sys,time,json,csv,struct
from pathlib import Path
from mathutils.bvhtree import BVHTree
from numpy.lib.format import open_memmap
P=Path(__file__).resolve().parent
s=bpy.context.scene
s.render.use_simplify=False
lo,hi=s.frame_start,s.frame_end
base=P.parent/'project'
hands=[bpy.data.objects[t+' hand | 778 + wrist'] for t in ('Left','Right')]
knife=bpy.data.objects['EGG · Knife'];board=bpy.data.objects['EGG · Chopping surface']
for o in list(s.objects):
 if o.type=='MESH' and o not in hands+[knife,board]:bpy.data.objects.remove(o,do_unlink=True)
for i,o in enumerate(hands):
 sub=o.modifiers[-1];sub.levels=sub.render_levels=2;sub.show_viewport=True;sub.show_render=True
 assert np.allclose(o.matrix_world,np.eye(4))
 o.modifiers[0].filepath=str(P.parent.parent/'veg/guard/project'/f'hand{i}.mdd')
assert lo==24 and hi==3893
n=hi-lo+1
def coords(m):
 v=np.empty((len(m.vertices),3),'f');m.vertices.foreach_get('co',v.ravel());return v
def triangles(m):
 t=np.empty((len(m.loop_triangles),3),np.int32)
 m.loop_triangles.foreach_get('vertices',t.ravel())
 return t
def mesh_obj(o,dg):
 e=o.evaluated_get(dg);mesh=e.data
 T=np.asarray(e.matrix_world,dtype=np.float32)
 return coords(mesh)@T[:3,:3].T+T[:3,3],triangles(mesh),mesh
def tree(v,t):return BVHTree.FromPolygons(v.tolist(),t.tolist(),all_triangles=True,epsilon=0.0)
def quads(m):
 q=np.empty(len(m.loops),'i');m.loops.foreach_get('vertex_index',q)
 assert len(q)==4*len(m.polygons)
 return q.reshape(-1,4)
s.frame_set(lo);bpy.context.view_layer.update();dg=bpy.context.evaluated_depsgraph_get()
bv,bt,bm=mesh_obj(board,dg);bb=tree(bv,bt)
kv,kt,km=mesh_obj(knife,dg)
mi=np.empty(len(km.loop_triangles),'i');km.loop_triangles.foreach_get('material_index',mi)
assert set(mi)=={0,1,2}
blade,handle=kt[mi!=2],kt[mi==2]
print('blade,handle,board triangles',len(blade),len(handle),len(bt),flush=True)
poses=open_memmap(P/'knife_mm.npy',mode='w+',dtype='f4',shape=(n,len(kv),3))
np.savez(P/'props.npz',blade=blade,handle=handle,board_points_mm=bv*1000,board_tri=bt)
verts=[];qs=[];bits=[];first=[];vars=[0,0]
for h,o in enumerate(hands):
 me=o.evaluated_get(dg).data
 q=quads(me);qs.append(q)
 v=coords(me);first.append(triangles(me))
 assert len(first[-1])==2*len(q)
 np.save(P/f'hand{h}_quads.npy',q);np.save(P/f'hand{h}_first_tri.npy',first[-1])
 verts.append(open_memmap(P/f'hand{h}_mm.npy',mode='w+',dtype=np.float32,shape=(n,len(v),3)))
 bits.append(open_memmap(P/f'hand{h}_diag.npy',mode='w+',dtype='u1',shape=(n,(len(q)+7)//8)))
 print('hand',h,verts[-1].shape,qs[-1].shape,first[-1].shape,flush=True)
header=['frame','left_right','left_blade','left_handle','left_board','right_blade','right_handle','right_board']
stats=[]
t0=time.monotonic();detail={}
with (P/'overlap.csv').open('w',newline='') as file:
 csvout=csv.writer(file);csvout.writerow(header)
 for i,f in enumerate(range(lo,hi+1)):
  s.frame_set(f);dg=bpy.context.evaluated_depsgraph_get()
  kv,ktt,_=mesh_obj(knife,dg);assert np.array_equal(ktt,kt)
  poses[i]=1000*kv
  tools=[tree(kv,blade),tree(kv,handle),bb]
  ht=[]
  for h,o in enumerate(hands):
   e=o.evaluated_get(dg);m=e.data
   v=coords(m);t=triangles(m)
   assert len(v)==22618 and len(t)==45232 and np.array_equal(quads(m),qs[h])
   assert np.allclose(e.matrix_world,np.eye(4))
   verts[h][i]=v*1000.
   # Triangles of each quad share either the 0-2 or 1-3 diagonal. Save Blender's choice per frame.
   q=qs[h];diag=((t[::2]==q[:,1,None]).any(1)&(t[::2]==q[:,3,None]).any(1))
   bits[h][i]=np.packbits(diag)
   if not np.array_equal(t,first[h]):vars[h]+=1
   if i%100==0:
    u=np.where(diag[:,None],np.roll(q,-1,axis=1),q)
    ref=np.stack((u[:,[0,1,2]],u[:,[0,2,3]]),axis=1)
    assert np.array_equal(np.sort(np.sort(t.reshape(-1,2,3),axis=-1),axis=1),np.sort(np.sort(ref,axis=-1),axis=1))
   ht.append(BVHTree.FromObject(o,dg,deform=True,cage=False,epsilon=0.0))
  pairs=[ht[0].overlap(ht[1])]+[hh.overlap(ob) for hh in ht for ob in tools]
  row=[f]+[len(x) for x in pairs];stats.append(row);csvout.writerow(row)
  if any(row[1:]):
   detail[f]={k:r[:48] for k,r in zip(header[1:],pairs) if r}
   if len(detail)<7: print('contact',row,flush=True)
  if (i+1)%100==0 or i in (0,5,19,49) or i==n-1:
   file.flush()
   (P/'progress').write_text(f'{f}\n')
   print('frame',f,'elapsed',round(time.monotonic()-t0,2),'touching',len(detail),'variable',vars,flush=True)
for a in verts+bits+[poses]:a.flush()
rows=np.asarray(stats)
audit={'source':'study/project/base.blend','first_frame':lo,'last_frame':hi,'sampled_frames':len(stats),'subdivision_level':2,'world_coordinates':'millimeters float32; row = frame - 24','triangulation_different_from_first_frame':vars,'hand_shape':list(verts[0].shape),'diagonal_pack':'np.unpackbits(diag[i])[:len(quads)]; 0 = corners 0-2, 1 = 1-3.','tests':{k:{'frame_count':int((rows[:,j]>0).sum()),'overlap_pairs':int(rows[:,j].sum()),'peak':int(rows[:,j].max())} for j,k in enumerate(header) if j},'method':'BVHTree.FromObject with evaluated render-level subdivision. Knife split by blade, honed edge and grip materials. Board bevel evaluated. Surface intersections at each recorded frame, no subframe claim.'}
(P/'audit.json').write_text(json.dumps(audit,indent=2)+'\n'); (P/'pairs.json').write_text(json.dumps(detail)+'\n')
print(audit,flush=True)

