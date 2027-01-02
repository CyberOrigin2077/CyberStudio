"""Bidirectional surface contact correction in millimetres. Python 3 + NumPy + SciPy + g++."""
from pathlib import Path
import numpy as np
import ctypes as ct, subprocess,os,tempfile
from scipy.ndimage import gaussian_filter1d
from functools import lru_cache
from collections import Counter
@lru_cache(maxsize=1)
def _lib():
    root=Path(__file__).resolve().parent
    path=root/'libcontact.so'
    src=root/'contact.cpp'
    if not path.exists() or path.stat().st_mtime<src.stat().st_mtime:
        tmp=root/f'tmp_{os.getpid()}.so'
        subprocess.run(['g++','-std=c++17','-O3','-march=native','-shared','-fPIC','-fopenmp',str(src),'-o',str(tmp)],check=True)
        tmp.replace(path)
    f=ct.CDLL(str(path)).contact
    f.argtypes=[ct.c_int]+[ct.c_void_p]*4+[ct.c_int,ct.c_void_p,ct.c_void_p,ct.c_int,ct.c_double,ct.c_void_p,ct.c_int]
    f.restype=None
    return f
def _quads():
    grid=np.arange(585).reshape(3,13,15)
    result=[]
    for ar,flip in [(grid[0],1),(grid[-1],0),(grid[:,0],0),(grid[:,-1],1),(grid[:,:,0],1),(grid[:,:,-1],0)]:
        f=np.stack([ar[:-1,:-1],ar[:-1,1:],ar[1:,1:],ar[1:,:-1]],-1).reshape(-1,4)
        result.append(f[:,::-1] if flip else f)
    return np.ascontiguousarray(np.concatenate(result),np.int32)
def _cap(faces):
    h=[]
    for ff in faces.tolist():
        c=Counter(tuple(sorted((i,j))) for f in ff for i,j in zip(f,f[1:]+f[:1]))
        g={i:j for f in ff for i,j in zip(f,f[1:]+f[:1]) if c[tuple(sorted((i,j)))]==1}
        if g:
            ring=[min(g)]
            for _ in range(len(g)-1):ring.append(g[ring[-1]])
            assert g[ring[-1]]==ring[0]
            ff=ff+[[ring[0],ring[i+1],ring[i]] for i in range(1,len(ring)-1)]
        h.append(ff)
    return np.ascontiguousarray(h,np.int32)
def _run(sim,hand,handfaces,rest,rounds=0,margin=1.25,threads=8,initial=None,want=False):
    n=len(sim)
    S,H,R=[np.ascontiguousarray(v,np.float64) for v in [sim,hand,rest]]
    assert S.shape==(n,585,3) and H.shape==(n,2,778,3) and R.shape==(585,3)
    assert np.isfinite(S).all() and np.isfinite(H).all()
    F=_cap(np.asarray(handfaces))
    assert F.ndim==3 and F.shape[0]==2 and F.shape[-1]==3 and F.min()>=0 and F.max()<778
    Q=_quads();out=np.array(S if initial is None else initial,dtype=np.float64,order='C',copy=True)
    assert out.shape==S.shape
    stats=np.zeros((n,12)) if want else None
    _lib()(n,S.ctypes.data,out.ctypes.data,H.ctypes.data,F.ctypes.data,F.shape[1],R.ctypes.data,Q.ctypes.data,rounds,margin,None if stats is None else stats.ctypes.data,threads)
    return (out,stats) if want else out
def correct(sim,hand,handfaces,rest,rounds=10,margin=1.75,threads=8,sigma=1.2,finish=4,polish=.43):
    """Return a corrected copy of N x 585 x 3. Filter only displacements, holding the hands fixed."""
    out=_run(sim,hand,handfaces,rest,rounds,margin,threads)
    if sigma>0 and len(out)>1:
        out=sim+gaussian_filter1d(out-sim,sigma,axis=0,mode='nearest')
        out=_run(sim,hand,handfaces,rest,finish or -1,margin,threads,initial=out)
        if polish>0:
            out=sim+gaussian_filter1d(out-sim,polish,axis=0,mode='nearest')
            out=_run(sim,hand,handfaces,rest,-1,margin,threads,initial=out)
    return out
def measure(sim,hand,handfaces,rest,threads=8):
    """Return a dict of per-frame stats: counts for intruding vertices, depth in mm, and tet/volume ratios."""
    _,a=_run(sim,hand,handfaces,rest,threads=threads,want=True)
    keys=('hand_inside','hand_over2','hand_sum_mm','hand_max_mm','bread_inside','bread_over2','bread_sum_mm','bread_max_mm','min_ratio','volume_ratio','hand_near2','bread_count')
    return dict(zip(keys,a.T))
