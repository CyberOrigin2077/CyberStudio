import bpy,numpy as np,time
s=bpy.context.scene;s.frame_set(128)
objs=sorted([o for o in s.objects if any(m.type=='MESH_CACHE' for m in o.modifiers)],key=lambda o:o.modifiers[0].filepath)
for k,o in enumerate(objs):
 o.modifiers.remove(o.modifiers[0]);sf=o.modifiers[0];sf.levels=sf.render_levels=2;sf.show_viewport=True
 n=len(o.data.vertices)
 def mapped(co):
  o.data.vertices.foreach_set('co',np.asarray(co,dtype='f').ravel());o.data.update();bpy.context.view_layer.update();dg=bpy.context.evaluated_depsgraph_get();ev=o.evaluated_get(dg).data
  t=np.empty((len(ev.vertices),3),'f');ev.vertices.foreach_get('co',t.ravel());return t
 ref=np.empty((n,3),'f');o.data.vertices.foreach_get('co',ref.ravel());t=mapped(ref)
 ii=[];jj=[];vv=[];t0=time.time()
 for i in range(0,n,3):
  co=np.zeros((n,3),'f');co[i:i+3]=np.eye(3)[:min(n-i,3)];u=mapped(co)
  a,b=np.where(abs(u)>1e-8);ii.append(a);jj.append(b+i);vv.append(u[a,b])
  if i%150==0:print('stencil',k,i,round(time.time()-t0,2),flush=True)
 np.savez('work/stencil%d.npz'%k,i=np.hstack(ii),j=np.hstack(jj),v=np.hstack(vv),shape=[len(t),n])
