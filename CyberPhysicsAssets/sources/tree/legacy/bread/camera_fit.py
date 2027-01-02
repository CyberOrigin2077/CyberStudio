"""Fixed-intrinsic camera shared by the rectified front view and Blender.

Input xyz uses the simulation coordinates in millimetres. Pixel (0, 0) is the
centre of the top-left sample. The virtual 500 x 400 sensor is centred on
(249.5, 199.5). Position and direction vary, focal length remains fixed.
"""
from pathlib import Path
from functools import lru_cache
import json
import numpy as np
FIRST,LAST=128,1775
WIDTH,HEIGHT=500,400
FOCAL=480.0
LENS_MM=36.0*FOCAL/WIDTH
MODE='left_pinhole_480'
K=np.array([[FOCAL,0.,(WIDTH-1)/2],[0.,FOCAL,(HEIGHT-1)/2],[0.,0.,1.]])
TABLE=Path(__file__).resolve().parent/'camera_paths.npz'
def _unit(a):return a/np.maximum(np.linalg.norm(a,axis=-1,keepdims=True),1e-12)

def create_paths(save=True):
    """Regenerate the camera path from measured hands only, not bread shape."""
    import cv2
    from scipy.ndimage import gaussian_filter1d
    from observations import M,uv,cam,world,V
    frames=np.arange(FIRST,LAST+1)
    center=world(cam.CENTERS[frames,0])
    sensor_R=M@cam.T[frames,0,:3,:3].transpose(0,2,1)
    sensor_K=cam.INTRINSICS[0]
    fx,fy,cx,cy=sensor_K
    eye=np.array([[fx,0,cx],[0,fy,cy],[0,0,1]],float)
    D=cam.D[0]
    # Blend joint centre and centre of the full projected hand bounds so that
    # the wrists are included during extension. Filter only the aim direction.
    uv0=uv[frames,:,0].mean((1,2)).astype(np.float64)
    for j,f in enumerate(frames):
        raw=cam.project(int(f),V[f].reshape(-1,3),0)
        anchor=(raw.min(0)+raw.max(0))*.5
        uv0[j]=uv0[j]*.65+anchor*.35
    tangent=cv2.fisheye.undistortPoints(uv0[:,None],eye,D)[:,0]
    aim=_unit(np.c_[tangent,np.ones(len(frames))])
    z=_unit(gaussian_filter1d(aim,3.0,axis=0,mode='nearest'))
    # Shortest rotation from the forward axis onto the selected principal ray.
    x=np.array([1.,0,0])-z[:,0,None]/(1+z[:,2:])*(z+np.array([0,0,1]))
    y=np.cross(z,x)
    A=np.stack([x,y,z],2)
    R=sensor_R@A
    a=dict(frame=frames,center=center,R=R,A=A,sensor_K=eye,D=D,K=K)
    if save:np.savez_compressed(TABLE,**a)
    return a

@lru_cache(1)
def paths():
    if not TABLE.exists():return create_paths(False)
    with np.load(TABLE,allow_pickle=False) as f:
        a=dict(f)
    assert np.array_equal(a['K'],K) and np.array_equal(a['frame'],np.arange(FIRST,LAST+1))
    return a

def _index(f):
    f=int(f)
    if f<FIRST or f>LAST:raise IndexError(f'No calibrated replay camera for frame {f}.')
    return f-FIRST

def proj(f,xyz_world_mm):
    """Input (...,3) simulation points. Return (...,2) rectified local pixels."""
    k=_index(f);a=paths()
    q=(np.asarray(xyz_world_mm,dtype=float)-a['center'][k])@a['R'][k]
    return K[:2,2]+FOCAL*q[...,:2]/np.where(q[...,2:]>0,q[...,2:],np.nan)

def raw_to_virtual(f,pixel):
    """Raw cam0 pixel centre coordinates to the common rectified camera."""
    import cv2
    k=_index(f);a=paths()
    pixel=np.asarray(pixel,dtype=np.float64)
    y=cv2.fisheye.undistortPoints(pixel.reshape(-1,1,2),a['sensor_K'],a['D'],R=a['A'][k].T,P=K)
    return y.reshape(pixel.shape)

def raw_map(f):
    """Inverse map destination to source for cv2.remap on the left eye."""
    import cv2
    k=_index(f);a=paths()
    return cv2.fisheye.initUndistortRectifyMap(a['sensor_K'],a['D'],a['A'][k].T,K,(WIDTH,HEIGHT),cv2.CV_32FC1)

def matrices(ids,hand=None):
    """Drop-in API for prepare_scene.py using Blender's -Z forward, +Y up."""
    a=paths();ix=np.array([_index(f) for f in ids])
    pose=np.concatenate((a['R'][ix]@np.diag([1,-1,-1]),a['center'][ix,:,None]*.01),2)
    return pose,[LENS_MM]*len(ids)

if __name__=='__main__':
    create_paths(True)
