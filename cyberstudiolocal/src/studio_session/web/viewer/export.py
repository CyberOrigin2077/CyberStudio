"""Build offline scene from the local MuJoCo asset pack (one-time development step).
Uses numpy, scipy, mujoco and optionally fast-simplification. Browser requires none of these.
"""
import json, argparse
from pathlib import Path
import numpy as np
import mujoco as mj
try:
    import fast_simplification as simplifier
except ImportError:
    simplifier = None  # Preserve the source meshes in an offline installation.
from scipy.spatial.transform import Rotation
from scipy.ndimage import gaussian_filter1d
args=argparse.ArgumentParser()
args.add_argument('package',type=Path)
args.add_argument('destination',type=Path)
opts=args.parse_args()
HERE=opts.destination.resolve()
ROOT=opts.package.resolve()
HERE.mkdir(parents=True,exist_ok=True)
model=mj.MjModel.from_xml_path(str(ROOT/'assets/scene.xml'))
pose=np.load(ROOT/'reference/robot_seed.npz')
seq=np.load(ROOT/'reference/sequence.npz')
n=len(seq['frame'])
assert np.all(pose['frame']==seq['frame'])
assert np.allclose(model.jnt_pos,0)
assert np.allclose(model.qpos0[7:81],0)
assert np.all(model.body_jntnum<=1)
def val(x): return np.asarray(x).round(11).tolist()
bodies=[]
for idx in range(model.nbody):
    b=model.body(idx)
    obj=dict(name=b.name,parent=int(b.parentid[0]),pos=val(b.pos),quat=val(b.quat))
    if b.jntnum[0]:
        j=model.joint(b.jntadr[0])
        obj.update(joint=int(j.type[0]),addr=int(j.qposadr[0]),axis=val(j.axis))
    bodies.append(obj)
buf=bytearray()
def append(a,dtype='<f4'):
    while len(buf)%4:buf.append(0)
    offset=len(buf)
    buf.extend(np.ascontiguousarray(a,dtype).tobytes())
    return offset
def reduce(v,f,bid):
    # Avoid simplifying tips of the fingers and preserve details in wide shots.
    goal=2600 if 16<=bid<=69 else 3800 if 0<bid<83 else 6200 if bid in (90,106) else 1600
    if bid in (1,6,9,71,77):goal=6400
    if simplifier is not None and len(f)>goal*1.12:
        v,f=simplifier.simplify(v.astype(np.float64),f.copy(),target_count=goal,agg=6)
    # Weld only smooth normals. Sharp ridges have separate vertices.
    xyz=v[f];norm=np.cross(xyz[:,1]-xyz[:,0],xyz[:,2]-xyz[:,0]);length=np.linalg.norm(norm,axis=-1)
    ok=length>1.e-14
    f=f[ok];norm=norm[ok]/length[ok,None]
    means=np.zeros_like(v)
    for i in range(3):np.add.at(means,f[:,i],norm)
    means/=np.maximum(np.linalg.norm(means,axis=-1,keepdims=True),1e-9)
    arr=means[f];mask=(norm[:,None]*arr).sum(axis=2)<0.67
    arr=np.where(mask[:,:,None],norm[:,None,:],arr)
    nv=np.round(arr*127).astype('i1').reshape(-1,3)
    flat=f.reshape(-1)
    keys=flat.astype('i8')*256**3+nv[:,0].astype('i8')*65536+nv[:,1].astype('i8')*256+nv[:,2]
    _,ids,index=np.unique(keys,return_index=True,return_inverse=True)
    return v[flat[ids]],nv[ids],index
geometries={};geoms=[];tri=0
for i in range(model.ngeom):
    g=model.geom(i)
    if g.group[0]==3 or g.rgba[3]<.05 or g.type[0]==0:continue
    body=int(g.bodyid[0])
    obj=dict(id=i,body=body,rgba=val(g.rgba.astype(float)),pos=val(g.pos),quat=val(g.quat),size=val(g.size),type=int(g.type[0]))
    if obj['type']==7:
        k=int(g.dataid[0]);obj['mesh']=k
        if k not in geometries:
            m=model.mesh(k)
            v=model.mesh_vert[m.vertadr[0]:m.vertadr[0]+m.vertnum[0]]
            f=model.mesh_face[m.faceadr[0]:m.faceadr[0]+m.facenum[0]]
            v,nv,index=reduce(v,f,body)
            geometries[k]=dict(v=append(v),vn=append(nv,'i1'),i=append(index,'<u4' if len(v)>=65536 else '<u2'),nv=len(v),ni=index.size)
        tri+=geometries[k]['ni']//3
    geoms.append(obj)
paths={}
paths['seed']=append(pose['apollo_qpos'])
for key in ['igniter','chair0']:
    k=list(seq['object_names']).index(key)
    for which in ['world','task']:
        Ts=seq['T_'+which+'_object'][:,k]
        quats=Rotation.from_matrix(Ts[:,:3,:3]).as_quat(scalar_first=True)
        paths[key+'_'+which]=append(np.column_stack([Ts[:,:3,3],quats]))
# Stable camera framing uses the seed wrists. Scrubbing should never jitter with policy error.
d=mj.MjData(model);targets=[]
for frame,q in zip(pose['frame'],pose['apollo_qpos']):
    d.qpos[:81]=q
    mj.mj_kinematics(model,d)
    targets.append(d.xpos[[1,9,16,46,27,56]].copy())
smoothed=gaussian_filter1d(np.array(targets),sigma=4,axis=0)
paths['aim']=append(smoothed)
data=dict(bodies=bodies,geoms=geoms,meshes=geometries,paths=paths,first=int(seq['frame'][0]),last=int(seq['frame'][-1]))
(HERE/'scene.bin').write_bytes(buf)
(HERE/'scene.json').write_text(json.dumps(data,separators=(',',':')))
print(f"{len(geoms)} visible pieces, {tri} faces, {len(buf)/1e6:.2f} MB")
tmp=HERE / "pose-export"
tmp.mkdir(exist_ok=True)
tests=[]
for frame in [210,294,454,950,1070,1243,1355]:
    d.qpos[:81]=pose['apollo_qpos'][frame-data['first']]
    mj.mj_kinematics(model,d)
    tests.append(dict(frame=frame,pos=val(d.xpos[:83]),quat=val(d.xquat[:83])))
(tmp/'test.json').write_text(json.dumps(tests))

