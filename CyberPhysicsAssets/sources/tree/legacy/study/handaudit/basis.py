"""Measure the actual linear OpenSubdiv operator. The loaded scene is never saved."""
import bpy,numpy as np,os,sys,time,json
from pathlib import Path
P=Path(__file__).resolve().parent
s=bpy.context.scene
s.render.use_simplify=False
hands=[bpy.data.objects[t+' hand | 778 + wrist'] for t in ('Left','Right')]
for o in list(s.objects):
 if o not in hands:bpy.data.objects.remove(o,do_unlink=True)
for h,o in enumerate(hands):
 o.modifiers.remove(o.modifiers[0])
 mod=o.modifiers[-1];mod.levels=mod.render_levels=2;mod.show_viewport=True
s.frame_set(24);bpy.context.view_layer.update()
for h,o in enumerate(hands):
 t0=time.time()
 orig=o.data;grid=np.zeros((1034,3),'f');out=np.empty((22618,3),'f')
 dg=bpy.context.evaluated_depsgraph_get()
 M=np.zeros((22618,1035),'f')
 for i in range(0,1034,3):
  grid.fill(0); n=min(3,1034-i)
  grid[np.arange(n)+i,np.arange(n)]=1
  orig.vertices.foreach_set('co',grid.ravel());orig.update()
  bpy.context.view_layer.update();m=o.evaluated_get(dg).data
  m.vertices.foreach_get('co',out.ravel())
  M[:,i:i+3]=out
  if i%300==0:print('basis',h,i,round(time.time()-t0,1),flush=True)
 assert np.max(np.abs(M.sum(axis=1)-1))<1.e-5
 a,b=np.nonzero(M[:,:1034])
 np.savez(P/f'basis{h}.npz',row=a.astype('i'),col=b.astype('i'),val=M[a,b],shape=[22618,1034])
 print('done',h,len(a),round(time.time()-t0,1),flush=True)

