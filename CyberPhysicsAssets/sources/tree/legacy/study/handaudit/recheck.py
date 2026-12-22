"""Open an unchanged scene with the two alternate point caches and check the evaluated meshes."""
import bpy,numpy as np,os,sys,time,json,csv,struct
from pathlib import Path
from mathutils.bvhtree import BVHTree
P=Path(__file__).resolve().parent
trial=os.environ.get('TRIAL','')=='1'
dst=P/'trial' if trial else P
PARENT=P.parent/'project'
s=bpy.context.scene;s.render.use_simplify=False
hands=[bpy.data.objects[t+' hand | 778 + wrist'] for t in ('Left','Right')]
knife=bpy.data.objects['EGG · Knife'];board=bpy.data.objects['EGG · Chopping surface']
for o in list(s.objects):
 if o.type=='MESH' and o not in hands+[knife,board]:bpy.data.objects.remove(o,do_unlink=True)
for i,o in enumerate(hands):
 sub=o.modifiers[-1];sub.levels=sub.render_levels=2;sub.show_viewport=True;sub.show_render=True
 o.modifiers[0].filepath=str(dst/f'hand{i}.mdd')
 assert np.allclose(o.matrix_world,np.eye(4))
def geom(o,dg):
 e=o.evaluated_get(dg);m=e.data
 v=np.empty((len(m.vertices),3),'f');m.vertices.foreach_get('co',v.ravel())
 T=np.asarray(e.matrix_world,dtype=np.float32)
 t=np.empty((len(m.loop_triangles),3),np.int32)
 m.loop_triangles.foreach_get('vertices',t.ravel())
 return v@T[:3,:3].T+T[:3,3],t,m
def tree(v,t):return BVHTree.FromPolygons(v.tolist(),t.tolist(),all_triangles=True,epsilon=0.0)
def cache(h,root):
 return np.memmap(root/f'hand{h}.mdd',mode='r',dtype='>f4',offset=8+3870*4,shape=(3870,1034,3))
def header(h,root):
 with (root/f'hand{h}.mdd').open('rb') as fd:return fd.read(8+3870*4)
def lookup(root,kind,h):
 return np.load(root/f'hand{h}_{kind}.npy',mmap_mode='r')
src=[cache(h,PARENT) for h in (0,1)];out=[cache(h,dst) for h in (0,1)]
assert all(header(h,PARENT)==header(h,dst) for h in (0,1))
original=np.loadtxt(P/'overlap.csv',skiprows=1,delimiter=',').astype(int)
if trial:original=original[original[:,0]<=max(x["frame"] for x in json.loads((dst/"projection.json").read_text()))+1]
rechecked=original.copy()
changed=np.zeros((3870,2),bool)
for h in (0,1):
 for a in range(0,3870,64):
  changed[a:a+64,h]=np.any(src[h][a:a+64]!=out[h][a:a+64],axis=(1,2))
patch_idx=np.flatnonzero(changed.any(1))
check=np.unique(np.r_[patch_idx,patch_idx-1,patch_idx+1])
check=check[(check>=0)&(check<len(original))]
assert set(np.flatnonzero(original[:,1:].any(1)))<=set(patch_idx)
print('changed',len(patch_idx),'check',len(check),flush=True)
V=[lookup(P,'mm',h) for h in (0,1)]
Q=[lookup(P,'quads',h) for h in (0,1)]
patches=[];details=[];max_unchanged=0
for x,i in enumerate(check):
 f=int(i+24);s.frame_set(f);dg=bpy.context.evaluated_depsgraph_get()
 kv,kt,km=geom(knife,dg)
 mi=np.empty(len(km.loop_triangles),'i');km.loop_triangles.foreach_get('material_index',mi)
 bv,bt,_=geom(board,dg)
 tools=[tree(kv,kt[mi!=2]),tree(kv,kt[mi==2]),tree(bv,bt)]
 H=[];patch={};moves=[]
 for h,o in enumerate(hands):
  v,t,m=geom(o,dg)
  H.append(BVHTree.FromObject(o,dg,deform=True,cage=False,epsilon=0.0))
  q=Q[h]
  diag=((t[::2]==q[:,1,None]).any(1)&(t[::2]==q[:,3,None]).any(1))
  v=v*1000
  err=np.linalg.norm(v-V[h][i],axis=1)
  if not changed[i,h]:max_unchanged=max(max_unchanged,float(err.max()))
  moves.append(float(err.max()))
  if changed[i,h]:
   patch[f'h{h}_v']=v;patch[f'h{h}_diag']=np.packbits(diag)
 pairs=[H[0].overlap(H[1])]+[h.overlap(r) for h in H for r in tools]
 counts=[len(p) for p in pairs]
 rechecked[i,1:]=counts
 if patch:
  patches.append((int(i),patch))
  details.append({'frame':f,'max_change_mm':moves,'overlaps':counts})
 if x%25==0 or any(counts):print(f,moves,counts,flush=True)
assert max_unchanged<.002,max_unchanged
idx=np.flatnonzero(rechecked[:,1:].any(axis=1))
report={'first':24,'last':int(rechecked[-1,0]),'changed_frames':(patch_idx+24).tolist(),'rechecked_frames':(check+24).tolist(),'max_difference_in_untouched_neighbors_mm':max_unchanged,'remaining_intersection_frames':(idx+24).tolist(),'per_changed_frame':details,'method':'Direct Blender BVH overlap on all original frames plus re-evaluation of every frame with changed MDD bytes and its immediate neighbors. Unchanged cache bytes retain the source audit. Inter-frame motion is not included.'}
(dst/'recheck.json').write_text(json.dumps(report,indent=2)+'\n')
with (P/'overlap.csv').open() as inp:head=inp.readline().strip()
np.savetxt(dst/'overlap_corrected.csv',rechecked,fmt='%d',delimiter=',',header=head,comments='')
print('checked',len(check),'unresolved',len(idx),'unchanged delta',max_unchanged,'max patch',max([max(a['max_change_mm']) for a in details],default=0.),flush=True)
if not trial:
 assert len(rechecked)==3870 and len(idx)==0
 # Use a sparse patch alongside the read-only base memmaps. Only changed rows are stored.
 for h in (0,1):
  vv=[(i,p) for i,p in patches if f'h{h}_v' in p]
  np.savez(dst/f'hand{h}_patch.npz',index=np.array([i for i,p in vv],int),verts=np.array([p[f'h{h}_v'] for i,p in vv],dtype='f'),diag=np.array([p[f'h{h}_diag'] for i,p in vv],dtype=np.uint8))

