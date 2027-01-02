import bpy,numpy as np,time
t0=time.perf_counter()
bpy.context.scene.frame_set(128)
loaf=[o for o in bpy.context.scene.objects if o.name.startswith('Toast')][0]
print('sub',loaf.name,flush=True)
loaf.modifiers.remove(loaf.modifiers[0]);sf=loaf.modifiers[0];sf.levels=sf.render_levels=2;sf.show_viewport=True
n=len(loaf.data.vertices)
def mapped(co):
 loaf.data.vertices.foreach_set('co',np.asarray(co,dtype=np.float32).ravel())
 loaf.data.update();bpy.context.view_layer.update()
 dg=bpy.context.evaluated_depsgraph_get()
 ev=loaf.evaluated_get(dg).data
 t=np.empty((len(ev.vertices),3),np.float32);ev.vertices.foreach_get('co',t.ravel())
 return t
assert n==585
S=np.empty((7185,n),np.float32)
for i in range(0,n,3):
 co=np.zeros((n,3));co[i:i+3]=np.eye(3)
 S[:,i:i+3]=mapped(co)
 if i%90==0:print('op',i,time.perf_counter()-t0,flush=True)
print('test',abs(S.sum(1)-1.).max(),flush=True)
assert np.max(abs(S.sum(1)-1))<.0001
x=np.load('snapshots/rollout.npz')['sim'][0]
check=mapped(x)
print('max error',np.max(abs(S@x-check)),flush=True)
print('max error from projected baked frame',np.max(abs(S@x-np.memmap('audit_v3/loaf.vt',mode='r',dtype=np.float32,shape=(7185,3)))),flush=True)
np.save('subdivision.npy',S)

