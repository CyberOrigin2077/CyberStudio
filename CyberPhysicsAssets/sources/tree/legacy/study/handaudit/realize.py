"""Read source MDD via its original Blender modifier stack. Save exact render-level vertices and diagonals."""
import bpy,numpy as np,csv,json,sys,time,os
from pathlib import Path
P=Path(__file__).resolve().parent;O=P/'joint'
sys.path.insert(0,str(P.parent))
from collide import Tree
h=int(sys.argv[sys.argv.index('--')+1]);s=bpy.context.scene
s.render.use_simplify=False
o=bpy.data.objects[('Left','Right')[h]+' hand | 778 + wrist']
for ob in list(s.objects):
 if ob!=o:bpy.data.objects.remove(ob,do_unlink=True)
o.modifiers[0].filepath=str(O/f'hand{h}.mdd')
o.modifiers[-1].show_viewport=True;o.modifiers[-1].levels=o.modifiers[-1].render_levels=2
bpy.context.view_layer.update()
props=np.load(P/'props.npz')
k=np.load(P/'knife_mm.npy',mmap_mode='r')
v=np.empty((22618,3),'f');t=np.empty((45232,3),'i')
q=np.load(P/f'hand{h}_quads.npy')
np.save(O/f'hand{h}_quads.npy',q)
blade=Tree(k[0],props['blade']);handle=Tree(k[0],props['handle']);board=Tree(props['board_points_mm'],props['board_tri'])
hand=None;start=time.monotonic()
idxlist=np.arange(3870)
if os.environ.get('PATCH'):
 idxlist=np.load(O/f'patch{h}.npy').astype(int);mode='r+'
else:mode='w+'
V=np.lib.format.open_memmap(O/f'hand{h}_mm.npy',mode=mode,shape=(3870,len(v),3),dtype='f')
D=np.lib.format.open_memmap(O/f'hand{h}_diag.npy',mode=mode,shape=(3870,2827),dtype='u1')
check=O/f'check{h}.csv'
if mode=='r+':records=np.loadtxt(check,skiprows=1,delimiter=',').astype(int)
else:records=np.zeros((3870,5),int)
def report():
 np.savetxt(check,records,fmt='%d',delimiter=',',header='frame,self,blade,handle,board',comments='')
for j,i in enumerate(idxlist):
 f=int(i)+24;s.frame_set(f);dg=bpy.context.evaluated_depsgraph_get()
 ob=o.evaluated_get(dg);m=ob.data
 assert len(m.vertices)==len(v) and len(m.loop_triangles)==len(t)
 m.vertices.foreach_get('co',v.ravel());v*=1000
 m.loop_triangles.foreach_get('vertices',t.ravel())
 V[i]=v
 # Vertex 1 and 3 occur together in the first triangle iff that is the chosen diagonal.
 d=((t[::2]==q[:,1,None]).any(1)&(t[::2]==q[:,3,None]).any(1));D[i]=np.packbits(d)
 if hand is None:hand=Tree(v,t)
 else:hand.set(v,t)
 blade.set(k[i]);handle.set(k[i])
 records[i]=[f,len(hand.hits()),len(hand.hits(blade)),len(hand.hits(handle)),len(hand.hits(board))]
 if j in (0,9,99) or j%250==249 or j==len(idxlist)-1:
  report()
  print(h,'f',f,'time',round(time.monotonic()-start,2),'hits',np.count_nonzero(records[:,1:],axis=0),flush=True)
  if mode=='w+':(O/f'latest{h}').write_text(str(f))
V.flush();D.flush();report()

