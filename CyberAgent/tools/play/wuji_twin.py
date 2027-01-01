"""Rebuild the Pinch visualizer with the active Wuji Hand 2.2 model.

Reads the existing captured hand mesh sequence and glove signal only. All robot
geometry, object poses, contact forces and verdicts come from the active level.
The simulation advances at its native rate. The comparison uses the recording
clock, and the verdict includes the settle interval after the visible clip.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

import mujoco as mj
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from cyberstudio.play import level, run, sim

ASSETS = ROOT / 'cyberstudio/web/assets'
SITES = ['thumb','index','middle','ring','little','palm']


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(',',':')) + '\n',encoding='utf8')


class Buffer:
    def __init__(self):
        self.data = bytearray()

    def put(self, values, dtype):
        a = np.ascontiguousarray(values,dtype=dtype)
        out = dict(offset=len(self.data),type=dtype,shape=list(a.shape))
        self.data += a.tobytes()
        self.data += bytes(-len(self.data)%4)
        return out

    def preserve(self, obj, raw):
        if not isinstance(obj, dict):
            return obj
        if {'offset','type','shape'} <= obj.keys():
            a = np.frombuffer(raw, dtype=obj['type'], count=int(np.prod(obj['shape'])), offset=obj['offset'])
            return {**obj,**self.put(a.reshape(obj['shape']),obj['type'])}
        return {k:self.preserve(v,raw) for k,v in obj.items()}


def surface(m,g):
    mid = m.geom_dataid[g]
    if m.geom_type[g] != mj.mjtGeom.mjGEOM_MESH or mid<0:
        raise ValueError('The replay requires the active mesh geometry')
    vi, fi = m.mesh_vertadr[mid], m.mesh_faceadr[mid]
    v = m.mesh_vert[vi:vi+m.mesh_vertnum[mid]].astype(float)
    f = m.mesh_face[fi:fi+m.mesh_facenum[mid]]
    r = np.zeros(9)
    mj.mju_quat2Mat(r,m.geom_quat[g])
    return v @ r.reshape(3,3).T+m.geom_pos[g], f


def vertex_normals(v, f):
    # Unit face normals keep the larger end-cap triangles from flattening the ribs.
    normal = np.zeros_like(v)
    a,p,c = v[f].transpose(1,0,2)
    tri = np.cross(p-a,c-a)
    tri /= np.maximum(np.linalg.norm(tri,axis=1,keepdims=True),1e-12)
    for column in f.T:
        np.add.at(normal,column,tri)
    normal /= np.maximum(np.linalg.norm(normal,axis=1,keepdims=True),1e-12)
    return np.rint(normal*127)


def tree_base(m, blob):
    """Pack the three visual meshes in the object's frame, independently of contact geoms."""
    body = m.body('object').id
    vertices, faces, parts, outline = [], [], [], []
    # Support points across azimuth give the outline real vertices on the foot,
    # seam, rim and peg, without drawing each rib of the knitted surface.
    angles = np.arange(48) * (2 * np.pi / 48)
    start = offset = 0
    previous = None
    for color, slopes in [('red', (-2, 1)), ('white', (1,)), ('gold', (-1, 1))]:
        geom = m.geom('base_vis_' + color)
        v, f = surface(m, geom.id)
        if m.geom_bodyid[geom.id] != body or m.mesh(m.geom_dataid[geom.id]).name != 'base_' + color:
            raise ValueError('Expected the tree base visual meshes on the object body')
        if offset + len(v) > 65536:
            raise ValueError('Tree base exceeds the 16-bit index range')
        vertices.append(v)
        faces.append(f + offset)
        parts.append(dict(name=color, start=start, count=f.size))
        if color == 'gold':
            previous = None
        for slope in slopes:
            directions = np.array([np.cos(angles), np.sin(angles), np.full_like(angles, slope)])
            ring = (v @ directions).argmax(axis=0) + offset
            outline.extend((a, b) for a, b in zip(ring, np.roll(ring, -1)) if a != b)
            if previous is not None:
                outline.extend(zip(previous[::12], ring[::12]))
            previous = ring
        start += f.size
        offset += len(v)
    v, f = np.concatenate(vertices), np.concatenate(faces)
    return dict(what='Christmas tree base', parts=parts,
                size_mm=np.round(np.ptp(v,axis=0)*1000,1).tolist(),
                vertices=blob.put(v, '<f4'), faces=blob.put(f, '<u2'),
                normals=blob.put(vertex_normals(v, f), 'i1'),
                outline=blob.put(outline, '<u2'))


def geometry(m,ids,blob):
    index = {int(b):i for i,b in enumerate(ids)}
    bodies, meshes, tips = [], [], []
    for i,b in enumerate(ids):
        name = m.body(b).name
        site = next((j for j in range(5) if name.startswith(f'left_finger{j+1}_')),5)
        bodies.append(dict(name=name,parent=index.get(int(m.body_parentid[b]),-1),site=site,pad=name.endswith('_pad')))
        for g in np.flatnonzero(m.geom_bodyid==b):
            v,f = surface(m,g)
            original = m.mesh(m.geom_dataid[g]).name
            if not original.startswith('l_') or len(v)>65535:
                raise ValueError('Expected a Wuji Hand 2.2 left link')
            lo = v.min(axis=0)
            scale = float(np.ptp(v,axis=0).max())/65535
            meshes.append(dict(body=i,link=original,count=len(v),origin=lo.tolist(),scale=scale,
                               light=bool(m.geom_rgba[g,0]>.5),
                               positions=blob.put(np.rint((v-lo)/scale),'<u2'),
                               indices=blob.put(f,'<u2'),normals=blob.put(vertex_normals(v,f),'i1')))
    for finger in range(1,6):
        site = m.site(f'left_finger{finger}_tip').id
        tips.append(dict(body=index[int(m.site_bodyid[site])],pos=m.site_pos[site].tolist()))
    if len(bodies)!=28 or len(meshes)!=27 or len({r['link'] for r in meshes})!=27:
        raise ValueError('The Wuji hand must include a wrist base and 27 links')
    return dict(model='wuji22-left',what='Wuji Hand 2.2 left. Local MuJoCo simulation with no policy correction.',
                bodies=bodies,meshes=meshes,tips=tips,sites=SITES,runs={},
                pose_layout='body poses per frame, xyz then wxyz',contact_layout='per-site point in m and normal force in N')


def contacts(motion, recorded, n, dt, t0):
    rows=[]
    for i,site in enumerate(SITES):
        signal=recorded['rows'][i]
        if signal['site'] != site or len(signal['glove_signal'])!=n:
            raise ValueError('Recording and simulation timelines disagree')
        hit=motion['contact'][:n,i]
        edges=np.diff(np.r_[0,hit,0])
        windows=[[round(t0+j*dt,5),round(t0+k*dt,5)]
                 for j,k in zip(np.flatnonzero(edges==1),np.flatnonzero(edges==-1))]
        reference=np.array([any(a<=t0+s*dt<b for a,b in signal['glove']) for s in range(n)])
        onset=windows[0][0]-signal['glove'][0][0] if windows and signal['glove'] else None
        forces=motion['force'][:n,i]
        rows.append(dict(site=site,glove=signal['glove'],glove_signal=signal['glove_signal'],sim=windows,
                         agreement=round(float(np.mean(hit==reference)),4),onset_error_s=onset,
                         peak_force_n=round(float(forces.max()),3),force_n=np.round(forces,3).tolist()))
    return rows


def rebuild(out):
    capture=ASSETS/'scribe'
    head=read(capture/'scribe-twin.json')
    raw=(capture/'scribe-twin.bin').read_bytes()
    if hashlib.sha256(raw).hexdigest()!=head['bin_sha256']:
        raise ValueError('Inconsistent source capture')
    recorded=read(capture/'scribe-sim.json')
    if recorded['episode']!=head['episode']:
        raise ValueError('Wrong recording')
    game=level.load_level('pinch')
    if game.problems():
        raise ValueError(game.problems())
    env=run._env(game)
    n,dt,t0=env.K, head['step_s'],head['window_s'][0]
    if head['steps']!=n or head['episode']!=game.doc['recording']['episode']:
        raise ValueError('Unexpected reference timeline')
    blob=Buffer()
    head['human']=blob.preserve(head['human'],raw)
    obj=head['object']
    obj['recorded']=blob.preserve(obj['recorded'],raw)
    obj.update(tree_base(env.model, blob))
    origin=np.asarray(game.doc['scene']['origin'],float)
    ref=env.obj_ref.copy()
    ref[:,:3]-=origin
    obj['reference']=blob.put(ref,'<f4')
    # Keep the original recorded track intact. The upright base uses the same
    # measured XYZ path, with the same table clearance as the level reference.
    track = obj['recorded']
    visual = np.frombuffer(blob.data, dtype=track['type'], offset=track['offset'],
                           count=int(np.prod(track['shape']))).reshape(track['shape']).copy()
    visual[:, 2] = np.maximum(visual[:, 2], ref[-1, 2])
    visual[:, 3:] = ref[-1, 3:]
    obj['trackedVisual'] = blob.put(visual, '<f4')
    obj['pose_layout'] = ('xyz then wxyz. recorded: original reconstruction, trackedVisual: upright '
                          'base per capture frame, reference: target per simulation step')
    robot=geometry(env.model,env.hand_bodies,blob)
    robot['model_sha256']=game.doc['model']['sha256']
    head['robot']=robot
    head['unpin_step']=env.k_unpin
    head['limits']=[s for s in head['limits'] if 'CyberDex' not in s and not s.startswith('Wuji forces')]
    head['limits'].append('Wuji forces are simulated. The two friction levels are controlled comparisons.')
    focus=.5*(env.tips_ref.mean(1)+env.obj_ref[:,:3])-origin
    head['focus']=blob.put(np.column_stack([np.convolve(np.pad(c,20,mode='edge'),np.ones(41)/41,'valid') for c in focus.T]),'<f4')
    reports={}
    mu=game.doc['model']['pad_friction']
    second=.7 if mu!=.7 else .3
    for name,friction in [('model',mu),('fit',second)]:
        raw_run=run._rollout(game,None,sim.Scenario(dxy=(0.,0.),pad_friction=friction),record=True)
        motion=raw_run['record']
        verdict=run.judge(raw_run,game.doc['score']['checks'])
        cell=run._cell(raw_run,verdict,friction,0)
        pose=motion['pose'][:n].copy()
        pose[:,:,:3]-=origin
        obj_pose=motion['object'][:n].copy()
        obj_pose[:,:3]-=origin
        points=motion['contact_point'][:n]
        points=np.where(np.abs(points).sum(-1,keepdims=True)>0,points-origin,0)
        robot['runs'][name]=dict(pad_friction=friction,object_mass_kg=env.mass0,
                 pose=blob.put(pose,'<f4'),object=blob.put(obj_pose,'<f4'),
                 contact_point=blob.put(points,'<f4'),contact_force=blob.put(motion['contact_force'][:n],'<f4'))
        reports[name]=dict(object_size_mm=obj['size_mm'], episode=head['episode'],hand='left',model='wuji22-left',window_s=head['window_s'],
            step_s=dt,steps=n,slow=game.doc['recording']['slow'],unpin_step=env.k_unpin,
            sites=SITES,rows=contacts(motion,recorded,n,dt,t0),agreement=cell['contact_agreement'],
            checks=game.doc['score']['checks'],
            outcome=dict(success=verdict['ok'],**verdict),cell=cell,
            object_error_mm=dict(at_release=round(raw_run['error_at_release_m']*1000,2),final_xy=cell['final_xy_mm']),
            object_z_mm=dict(reference=np.round((ref[:,2]-ref[0,2])*1000,1).tolist(),
                             simulation=np.round((obj_pose[:,2]-ref[0,2])*1000,1).tolist()),
            tip_error_mm=round(raw_run['tip_error_m']*1000,2),evidence='simulation',
            assumed=dict(object_mass_kg=env.mass0,fingertip_friction=friction,
                         glove_threshold=recorded['assumed']['glove_threshold']),
            media={'recording':recorded['media']['recording']})
        print('Wuji',name,friction,cell)
    head['bin_sha256']=hashlib.sha256(blob.data).hexdigest()
    print('Packed',len(blob.data),'bytes,',len(robot['bodies']),'links including base')
    (out/'scribe').mkdir(parents=True,exist_ok=True)
    (out/'play').mkdir(parents=True,exist_ok=True)
    (out/'scribe'/'scribe-twin.bin').write_bytes(blob.data)
    write(out/'scribe'/'scribe-twin.json',head)
    write(out/'play'/'wuji-contacts.json',dict(runs=reports,model_sha256=robot['model_sha256']))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,default=ASSETS)
    rebuild(parser.parse_args().out)
