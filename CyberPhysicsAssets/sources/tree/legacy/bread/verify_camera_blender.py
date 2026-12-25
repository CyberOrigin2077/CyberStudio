"""Blender background verification of projection matrices against the fitted path.
Optional actual scene:
blender -b project/Bread_C.blend --python-exit-code 1 --python verify_camera_blender.py -- rollout.npz
"""
from pathlib import Path
import numpy as np,sys,bpy,json
from mathutils import Matrix
P=Path(__file__).resolve().parent
sys.path.insert(0,str(P))
from camera_fit import *
source=Path(sys.argv[sys.argv.index('--')+1])
r=np.load(source);ids=r['ids'];hand=r['hand']
actual=bpy.data.filepath!=''
scene=bpy.context.scene
poses,lens=matrices(ids)
if not actual:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene=bpy.context.scene
    c=bpy.data.cameras.new('Reference camera')
    obj=bpy.data.objects.new('Projection check',c)
    scene.collection.objects.link(obj)
    scene.camera=obj;c.lens=LENS_MM;c.clip_start=.01;c.clip_end=200
    obj.rotation_mode='QUATERNION'
    prev=None
    for f0,p in zip(ids,poses):
        m=Matrix(p).to_4x4();q=m.to_quaternion()
        if prev is not None and prev.dot(q)<0:q.negate()
        prev=q;obj.location=m.translation;obj.rotation_quaternion=q
        obj.keyframe_insert(data_path='location',frame=int(f0));obj.keyframe_insert(data_path='rotation_quaternion',frame=int(f0))
else:obj=scene.camera
dist=[];l=[]
for f0,p in zip(ids,hand):
    f0=int(f0);scene.frame_set(f0)
    dg=bpy.context.evaluated_depsgraph_get()
    co=obj.evaluated_get(dg)
    mat=np.array(co.calc_matrix_camera(dg,x=960,y=768,scale_x=1.,scale_y=1.)@co.matrix_world.inverted())
    l.append(co.data.lens)
    h=p.reshape(-1,3).astype(float)
    a=h*.01@mat[:,:3].T+mat[:,3]
    px=a[:,:2]/a[:,3:]*np.array([250.,-200.])+np.array([249.5,199.5])
    dist.extend(np.linalg.norm(px-proj(f0,h),axis=1).tolist())
res=dict(frames=len(ids),vertices=len(dist),actual_blend=actual,version=bpy.app.version_string,lens_mm_bounds=[float(min(l)),float(max(l))],mean_px=float(np.mean(dist)),p95_px=float(np.percentile(dist,95)),max_px=float(np.max(dist)))
print('Projection check',res)
assert max(dist)<.002 and np.ptp(l)<.0001
Path('blender_projection_check.json').write_text(json.dumps(res,indent=2))
