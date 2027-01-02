"""Stereo geometry for the accompanying front-view bread recording.

All 3D positions and distances are in the Y-up motion-capture world, in mm.
Frames are zero-based front-video frame IDs. Eye 0 is left, eye 1 is right.
By default, pixels are relative to the selected 1920 x 1200 eye. With full=True,
the right eye uses the 3840 x 1200 side-by-side coordinates (+1920 in x).

Dependencies: numpy, PyYAML. Set BREAD_DATA to the dataset directory or keep
the dataset at ./data beside this script. No video decoding is performed.

    p = cloud(500)
    l = project(500, p, 0)
    r = project(500, p, 1)
    c, direction = ray(500, l, 0)
    xyz, ray_gap_mm, error_px = triangulate(500, l, r, diagnostics=True)
"""
from pathlib import Path
from functools import lru_cache
import json
import os
import operator
import numpy as np
import yaml

ROOT = Path(os.environ.get('BREAD_DATA',Path(__file__).resolve().parent/'data'))
if not (ROOT/'03_processed').is_dir() and 'BREAD_DATA' not in os.environ:
    near = [d.parent for d in Path(__file__).resolve().parent.glob('*/03_processed')]
    if len(near) == 1:
        ROOT = near[0]
PROC = ROOT/'03_processed'
REPLAY = ROOT/'05_replay'
_root=Path(__file__).resolve().parent
front_file=PROC/'dual_C_front.npz'
archived=not front_file.is_file()
if archived:front_file=_root/'sensor_geometry.npz'
_calfile=_root/'sensor_calibration.yaml' if archived else REPLAY/'cal/grace-prod-front-calib.yaml'
with _calfile.open(encoding='utf8') as fp:
    _cal = yaml.safe_load(fp)
WIDTH, HEIGHT = _cal['cam0']['resolution']
INTRINSICS = np.array([_cal['cam%d'%i]['intrinsics'] for i in range(2)],dtype=float)
D = np.array([_cal['cam%d'%i]['distortion_coeffs'] for i in range(2)],dtype=float)
for i in (0,1):
    assert _cal[f'cam{i}']['distortion_model']=='equidistant'
    assert _cal[f'cam{i}']['resolution']==[WIDTH,HEIGHT]
with np.load(front_file,allow_pickle=False) as _f:
    T = _f['T_camera_world'].astype(float)
    timestamp_ns = _f['timestamp_ns']
    available = _f['in_range'] & np.isfinite(T).all(axis=(1,2,3))
    motion_valid = _f['motion_valid']
    refined = _f['stereo_refined'].any(axis=1)
    assert list(_f['camera_order'])==['cam0','cam1']
    assert np.array_equal(_f['frame'],np.arange(len(T)))
    assert str(_f['units'])=='mm'
CENTERS = -np.einsum('feji,fej->fei', T[...,:3,:3],T[...,:3,3])
BASELINE_MM = float(np.median(np.linalg.norm(CENTERS[available,0]-CENTERS[available,1],axis=-1)))

def _index(frame):
    i = operator.index(frame)
    if not 0 <= i < len(T):
        raise IndexError(f'Front-video frame {i} is outside 0..{len(T)-1}.')
    return i

def _eye(eye):
    if eye in (0,'L','left','cam0'):
        return 0
    if eye in (1,'R','right','cam1'):
        return 1
    raise ValueError('eye must be 0 (left) or 1 (right)')

def _arr(x,n):
    a = np.asarray(x,dtype=np.float64)
    if a.ndim==0 or a.shape[-1]!=n:
        raise ValueError(f'Expected an array of shape (..., {n}).')
    return a

def _distort(t,d):
    a,b,c,k=d
    u=t*t
    return t*(1+u*(a+u*(b+u*(c+u*k))))

def camera_xyz(frame, xyz, eye=0):
    """World (...,3) to camera (...,3), right/down/forward, millimetres."""
    i,e=_index(frame),_eye(eye)
    p=_arr(xyz,3)
    if not available[i]:
        return np.full(p.shape,np.nan)
    return p @ T[i,e,:3,:3].T + T[i,e,:3,3]

def project(frame, xyz, eye=0, full=False):
    """Return distorted pixels (...,2). Off-screen values are not clamped.

    Behind-camera points and frames outside motion coverage give NaNs.
    Finite points can be outside the sensor area; call in_view to test.
    """
    e=_eye(eye)
    p=camera_xyz(frame,xyz,e)
    rho=np.linalg.norm(p[...,:2],axis=-1)
    theta=np.arctan2(rho,p[...,2])
    td=_distort(theta,D[e])
    scale=np.divide(td,rho,out=np.zeros_like(td),where=rho>0)
    v=p[...,:2]*scale[...,None]*INTRINSICS[e,:2]+INTRINSICS[e,2:]
    if full:
        v[...,0]+=e*WIDTH
    return np.where((p[...,2]>0)[...,None],v,np.nan)

def in_view(uv,eye=0,full=False):
    """True for finite pixel coordinates inside the selected sensor area."""
    p=_arr(uv,2)
    x=p[...,0]-(_eye(eye)*WIDTH if full else 0)
    y=p[...,1]
    return (x>=0)&(x<WIDTH)&(y>=0)&(y<HEIGHT)

def ray(frame, uv, eye=0, full=False):
    """Return world origin (3,) in mm and unit direction(s) (...,3).

    Only forward-facing rays in the calibrated eye image are accepted.
    Invalid pixels and untracked frames give NaNs.
    """
    i,e=_index(frame),_eye(eye)
    pix=_arr(uv,2)
    center=CENTERS[i,e].copy()
    if not available[i]:
        return np.full(3,np.nan), np.full(pix.shape[:-1]+(3,),np.nan)
    st=(pix-INTRINSICS[e,2:]-[WIDTH*e if full else 0,0])/INTRINSICS[e,:2]
    radius=np.linalg.norm(st,axis=-1)
    ok=in_view(pix,e,full)&(radius<_distort(np.pi/2,D[e]))
    radius=np.where(ok,radius,0.)
    a,b,c,k=D[e]
    angle=radius.copy()
    for _ in range(8):
        u=angle**2
        deriv=1+u*(3*a+u*(5*b+u*(7*c+9*k*u)))
        angle=angle-(_distort(angle,D[e])-radius)/deriv
    ok&=(angle>=0)&(angle<np.pi/2)&(np.abs(_distort(angle,D[e])-radius)<1e-9)
    scale=np.divide(np.sin(angle),radius,out=np.ones_like(angle),where=radius>0)
    dcam=np.concatenate((st*scale[...,None],np.cos(angle)[...,None]),axis=-1)
    world=dcam@T[i,e,:3,:3]
    return center,np.where(ok[...,None],world,np.nan)

def triangulate(frame,uv0,uv1,full=False,*,diagnostics=False):
    """Triangulate paired raw fisheye pixels by closest-ray midpoint.

    Default output is xyz (...,3) world mm. With diagnostics=True return
    (xyz, distance_between_rays_mm, max_per_eye_reprojection_error_px).
    Parallel, backward, out-of-view or invalid rays yield NaNs. Other
    mismatched points are not silently discarded: inspect diagnostics.
    """
    c0,d0=ray(frame,uv0,0,full)
    c1,d1=ray(frame,uv1,1,full)
    d0,d1=np.broadcast_arrays(d0,d1)
    ab=np.sum(d0*d1,axis=-1)
    det=1-ab*ab
    b=c1-c0
    a0=d0@b
    a1=d1@b
    ok=det>1e-10
    den=np.where(ok,det,np.nan)
    s0=(a0-ab*a1)/den
    s1=(ab*a0-a1)/den
    ok&=(s0>0)&(s1>0)
    p0=c0+s0[...,None]*d0
    p1=c1+s1[...,None]*d1
    p=np.where(ok[...,None],(p0+p1)*0.5,np.nan)
    if not diagnostics:
        return p
    gap=np.where(ok,np.linalg.norm(p0-p1,axis=-1),np.nan)
    err=np.maximum(np.linalg.norm(project(frame,p,0,full)-uv0,axis=-1),
                   np.linalg.norm(project(frame,p,1,full)-uv1,axis=-1))
    return p,gap,err

@lru_cache(maxsize=1)
def _cache():
    with np.load(PROC/'stereo_world_mm.npz',allow_pickle=False) as src:
        assert np.array_equal(src['timestamp_ns'], timestamp_ns)
        assert np.array_equal(src['frame'],np.arange(len(T)))
        points=src['points_world_mm']
        offsets=src['offsets']
        assert len(points)==offsets[-1] and np.all(np.diff(offsets)>=0)
        points.flags.writeable=False
        return points,offsets

def cloud(frame):
    """Read-only (N,3) point cloud in mm, near hands only, not labeled objects.

    The original reconstruction filtered points to either hand-joint bounding
    box expanded by 35 mm in rectified camera space. Empty for frames 0–127.
    """
    i=_index(frame)
    pts,ofs=_cache()
    return pts[ofs[i]:ofs[i+1]]

def _stats(arr):
    x=np.asarray(arr).reshape(-1)
    finite=x[np.isfinite(x)]
    return dict(N=int(len(x)),valid=int(len(finite)),p50=float(np.median(finite)),
                p95=float(np.percentile(finite,95)),max=float(np.max(finite)))

def validate():
    """Verify convention and implementation against the original numeric exports.

    This tests internal consistency, not absolute physical accuracy.
    """
    with np.load(PROC/'dual_C_front.npz',allow_pickle=False) as f:
        j=f['joints_world_mm']
        uv=f['uv']
    ids=np.flatnonzero(available)
    px=[]; mm=[];gaps=[];reproj=[];err_full=[]
    for i in ids:
        truth=j[i].astype(float)
        u,v=uv[i,:,0,:],uv[i,:,1,:]
        for e,p in enumerate((u,v)):
            px.append(np.linalg.norm(project(i,truth,e)-p,axis=-1))
        xyz,gap,err=triangulate(i,u,v,diagnostics=True)
        mm.append(np.linalg.norm(xyz-truth,axis=-1))
        gaps.append(gap);reproj.append(err)
        if i%100==0:
            full_xyz=triangulate(i,u,v+[WIDTH,0],full=True)
            err_full.append(np.linalg.norm(full_xyz-xyz,axis=-1))
    p,off=_cache()
    with np.load(REPLAY/'vision/stereo.npz',allow_pickle=False) as st:
        np.testing.assert_array_equal(st['timestamp_ns'],timestamp_ns)
        np.testing.assert_array_equal(st['counts'],np.diff(off))
        delta=st['rt']-st['rect'][:,0]@T[:,0,:3,:]
        check_cloud=[]
        rows=st['points']
        K=st['K']; rt=st['rt']
        for i in (128,500,1000,1314,1491,1500,1775):
            x,y,z=rows[i,:len(cloud(i)),:3].astype(float).T
            X=np.stack([(x-K[i,0,2])*z/K[i,0,0],(y-K[i,1,2])*z/K[i,1,1],z],axis=1)
            W=(X-rt[i,:,3])@rt[i,:,:3]
            check_cloud.append(np.linalg.norm(W-cloud(i),axis=1))
    results=dict(frame_count=len(T),available_frames=len(ids),motion_valid_frames=int(motion_valid.sum()),
                 stereo_refined_frames=np.flatnonzero(refined).tolist(),baseline_mm=BASELINE_MM,
                 first_tracked_frame=int(ids[0]),last_tracked_frame=int(ids[-1]),
                 cloud_points=int(len(p)),cloud_nonempty_frames=int((np.diff(off)>0).sum()),
                 joint_projection_vs_export_px=_stats(px),
                 joint_triangulation_vs_export_mm=_stats(mm),ray_gap_mm=_stats(gaps),
                 triangulation_reprojection_px=_stats(reproj),full_vs_local_mm=_stats(err_full),
                 rt_max_abs_difference=float(np.max(np.abs(delta))),
                 cloud_world_vs_rectified_mm=_stats(np.concatenate(check_cloud)))
    assert results['joint_projection_vs_export_px']['p95']<0.001
    assert results['joint_triangulation_vs_export_mm']['p95']<0.01
    assert results['cloud_world_vs_rectified_mm']['p95']<0.001
    assert results['full_vs_local_mm']['max']<1e-7
    return results

if __name__=='__main__':
    print(json.dumps(validate(),ensure_ascii=False,indent=2))
