"""Export visual geometry only, from local MJCF to a static GLB in metres.

Run from CyberAgent with a Python environment containing mujoco and numpy.
Preserve the vertex and face order of every source mesh. Inputs stay read-only.
Pass a trusted H2 scene and an Apollo with Wuji 2.2 scene, not training data.
Output files go in CYBERSTUDIO_HOME/hardware, outside the application.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import struct

import mujoco as mj
import numpy as np

# Explicit inclusion, never export a whole robot by traversing an assembly with third-party hands.
H2_LINKS = {'pelvis', 'waist_yaw_link', 'waist_roll_link', 'torso_link', 'head_pitch_link', 'head_yaw_link'} | {
    f'{side}_{joint}_link' for side in ('left','right') for joint in
    ('hip_pitch','hip_roll','hip_yaw','knee','ankle_roll','ankle_pitch',
     'shoulder_pitch','shoulder_roll','shoulder_yaw','elbow','wrist_roll')}
APOLLO_LINKS = {'base_link','torso_roll_link','torso_pitch_link','torso_link','neck_yaw_link',
                'neck_pitch_link','neck_roll_link'} | {
    f'{side}_{joint}_link' for side in ('l','r') for joint in
    ('shoulder_aa','shoulder_ie','shoulder_fe','elbow_fe','wrist_roll',
     'hip_ie','hip_aa','hip_fe','knee_fe','ankle_ie','foot')}
HANDS = ('l_mount','r_mount')
MODEL = {
    'wuji22': ('wujihand2_2-left', 'Wuji Technology 2025, MIT'),
    'unitree-h2': ('H2_CyberHand', 'Unitree Robotics 2016–2024, BSD-3-Clause'),
    'apollo': ('apollo_wuji22_scene', 'Apptronik Apollo, MuJoCo Menagerie, Apache-2.0'),
    'apollo-wuji22': ('apollo_wuji22_scene', 'Apptronik Apollo, Apache-2.0 / Wuji Technology 2025, MIT'),
}
PALETTE = {
    'ceramic': ([.75,.80,.81], .17, .36),
    'alloy': ([.42,.51,.57], .63, .34),
    'silver': ([.54,.61,.67], .66, .32),
    'rubber': ([.022,.029,.035], .08, .60),
    'graphite': ([.055,.071,.083], .43, .40),
    'titanium': ([.23,.28,.32], .55, .35),
}


def cylinder(size):
    """Visual cylinders (forearm sleeves on the Wuji-equipped Apollo)."""
    n = 40
    theta = np.arange(n) * (2*np.pi/n)
    ring = np.array([np.cos(theta), np.sin(theta)]).T * size[0]
    lo = np.column_stack([ring, np.full(n, -size[1])])
    hi = np.column_stack([ring, np.full(n, size[1])])
    pts = np.vstack([lo, hi, lo, hi, [0.,0.,-size[1]], [0.,0.,size[1]]])
    tri = []
    for i in range(n):
        j = (i+1)%n
        tri.extend(((i,j,j+n),(j+n,i+n,i),(n*4,j+n*2,i+n*2),(n*4+1,i+n*3,j+n*3)))
    return pts, np.asarray(tri)


def surface(m, g):
    if m.geom_type[g] == mj.mjtGeom.mjGEOM_CYLINDER:
        return cylinder(m.geom_size[g])
    if m.geom_type[g] != mj.mjtGeom.mjGEOM_MESH:
        return None
    i = m.geom_dataid[g]
    start = m.mesh_vertadr[i]
    points = m.mesh_vert[start:start+m.mesh_vertnum[i]].astype(float)
    start = m.mesh_faceadr[i]
    faces = m.mesh_face[start:start+m.mesh_facenum[i]].copy()
    return points, faces


def normals(v, f):
    a,b,c = v[f].transpose(1,0,2)
    n = np.cross(b-a, c-a)
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True),1e-16)
    result = np.zeros_like(v)
    for i in range(3):
        np.add.at(result, f[:,i], n)
    length = np.linalg.norm(result,axis=1)
    result[length<1e-10] = [0,1,0]
    return result/np.linalg.norm(result,axis=1,keepdims=True)


def model_parts(path, key):
    m = mj.MjModel.from_xml_path(str(path.resolve()))
    if m.names.split(b'\0',1)[0].decode() != MODEL[key][0]:
        raise ValueError(f"Expected the documented source for {key}.")
    data = mj.MjData(m)
    if key != 'wuji22':
        mj.mj_resetDataKeyframe(m, data, m.key('stand').id)
    mj.mj_forward(m, data)
    hand = key == 'wuji22'
    if hand:
        basis = np.array([[1,0,0],[0,0,-1],[0,1,0]],dtype=float)
    else:
        l,r = ('left_shoulder_pitch_link','right_shoulder_pitch_link') if key=='unitree-h2' else ('l_shoulder_aa_link','r_shoulder_aa_link')
        left = data.body(l).xpos - data.body(r).xpos
        left[2] = 0
        left /= np.linalg.norm(left)
        up = [0.,0.,1.]
        basis = np.array([left, up, np.cross(left,up)])
    if not np.isclose(np.linalg.det(basis), 1.0):
        raise ValueError('Unexpected coordinate transform')
    parts = []
    fingers = set()
    for i in range(1,m.nbody):
        if m.body(i).name in HANDS or int(m.body_parentid[i]) in fingers:
            fingers.add(i)
    for g in range(m.ngeom):
        if m.geom_group[g] != 1 or m.geom_rgba[g,3] == 0 or m.geom_contype[g] or m.geom_conaffinity[g]:
            continue
        i = int(m.geom_bodyid[g])
        body = m.body(i).name
        if key == 'unitree-h2' and body not in H2_LINKS:
            continue
        if key.startswith('apollo') and body not in APOLLO_LINKS and not (key=='apollo-wuji22' and i in fingers):
            continue
        if not i:
            continue
        part = surface(m,g)
        if part is None:
            continue
        v, f = part
        v = (v @ data.geom_xmat[g].reshape(3,3).T + data.geom_xpos[g]) @ basis.T
        mat_id = m.geom_matid[g]
        mat = m.material(mat_id).name if mat_id >= 0 else ''
        value = float(m.geom_rgba[g,0])
        if hand or i in fingers:
            color = 'silver' if 'metal_silver' in mat else 'rubber' if 'pad' in mat or 'rubber' in mat else 'graphite'
        elif key=='unitree-h2':
            color = 'graphite' if value < .6 or 'waist' in body or 'wrist' in body else 'alloy'
        else:
            color = 'ceramic' if value>.7 else 'titanium' if value>.3 else 'graphite'
        parts.append((body,v,f,color))
    if not parts or (key=='unitree-h2' and set(p[0] for p in parts)!=H2_LINKS):
        raise ValueError(f'Unexpected visual link inventory in {key}')
    return parts


def export(parts, key, dest):
    buf = bytearray()
    doc = dict(asset={'version':'2.0','generator':'CyberStudio hardware_preview · static visual meshes',
                      'copyright':MODEL[key][1]},
               buffers=[{}], bufferViews=[], accessors=[], materials=[], meshes=[], nodes=[],
               scenes=[{'nodes':list(range(len(parts)))}],scene=0)
    for name,(rgb,metal,rough) in PALETTE.items():
        doc['materials'].append(dict(name=name,doubleSided=True,pbrMetallicRoughness=dict(baseColorFactor=rgb+[1.],
                                      metallicFactor=metal,roughnessFactor=rough)))

    def accessor(values, kind, index=False, bounds=False):
        dtype = '<u2' if index and values.max()<65536 else '<u4' if index else '<f4'
        a = np.ascontiguousarray(values,dtype=dtype)
        view = dict(buffer=0, byteOffset=len(buf),byteLength=a.nbytes, target=34963 if index else 34962)
        acc = dict(bufferView=len(doc['bufferViews']), count=len(a),
                   componentType={'<u2':5123,'<u4':5125,'<f4':5126}[dtype], type=kind)
        if bounds:
            acc.update(min=a.min(axis=0).tolist(),max=a.max(axis=0).tolist())
        doc['bufferViews'].append(view)
        doc['accessors'].append(acc)
        buf.extend(a.tobytes())
        buf.extend(bytes(-len(buf)%4))
        return len(doc['accessors'])-1

    points = np.concatenate([v for _,v,_,_ in parts])
    low,high = points.min(axis=0),points.max(axis=0)
    origin = .5*(high+low)
    origin[1]=low[1]
    for name,v,f,color in parts:
        v = v-origin
        attrs = dict(POSITION=accessor(v,'VEC3',bounds=True), NORMAL=accessor(normals(v,f),'VEC3'))
        prim = dict(attributes=attrs,indices=accessor(f.ravel(),'SCALAR',index=True),
                    material=list(PALETTE).index(color))
        doc['nodes'].append(dict(name=name,mesh=len(doc['meshes'])))
        doc['meshes'].append(dict(name=name,primitives=[prim]))
    doc['buffers'][0]['byteLength'] = len(buf)
    encoded = json.dumps(doc,separators=(',',':'),allow_nan=False).encode()
    encoded += b' ' * (-len(encoded)%4)
    raw = struct.pack('<4sIIII',b'glTF',2,28+len(encoded)+len(buf),len(encoded),0x4e4f534a)
    raw += encoded + struct.pack('<II',len(buf),0x004e4942) + buf
    temp = dest.with_suffix('.tmp')
    temp.write_bytes(raw)
    temp.replace(dest)
    print(key, len(parts), 'visuals,',sum(len(f) for _,_,f,_ in parts),'triangles,',
          len(raw),'bytes, extents (mm)',np.rint(1000*(high-low)).astype(int).tolist())


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wuji',type=Path,help='Official hand2/hand2_2/body/mjcf/left.xml, revision 829c9aa')
    parser.add_argument('--h2',type=Path,help='Local Unitree H2 scene XML')
    parser.add_argument('--apollo',type=Path,help='Local Apollo + Wuji 2.2 scene XML')
    parser.add_argument('--out',type=Path,required=True)
    a=parser.parse_args()
    if not (a.wuji or a.h2 or a.apollo):
        parser.error('Choose at least one of --wuji, --h2 or --apollo')
    a.out.mkdir(parents=True,exist_ok=True)
    for slug,p in [('wuji22',a.wuji),('unitree-h2',a.h2),('apollo',a.apollo),('apollo-wuji22',a.apollo)]:
        if p:
            export(model_parts(p,slug),slug,a.out/(slug+'.glb'))
