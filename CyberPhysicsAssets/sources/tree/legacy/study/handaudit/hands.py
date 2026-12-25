"""Source-frame access to exact evaluated world-space hands. No interpolation."""
from pathlib import Path
from functools import lru_cache
import numpy as np
ROOT=Path(__file__).resolve().parent
@lru_cache(maxsize=4)
def cache(h,corrected=True):
    base=ROOT/'joint' if corrected else ROOT
    return tuple(np.load(base/f'hand{h}_{name}.npy',mmap_mode='r') for name in ('mm','quads','diag'))
def hand(h,frame,corrected=True):
    if h not in (0,1) or not 24<=frame<=3893:raise ValueError((h,frame))
    v,q,d=cache(h,corrected)
    i=int(frame)-24
    diag=np.unpackbits(d[i])[:len(q)].astype(bool)
    t=q.copy()
    t[diag]=np.roll(t[diag],-1,axis=1)
    tri=np.stack((t[:,[0,1,2]],t[:,[0,2,3]]),axis=1).reshape(-1,3)
    return v[i],tri

