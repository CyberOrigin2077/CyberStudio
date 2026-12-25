"""Build the compact surface reference from the independent pre-export solution."""
from pathlib import Path
import numpy as np, hashlib, csv
O=Path(__file__).resolve().parent
def update(h,x,dtype=None):h.update(np.ascontiguousarray(x,dtype).tobytes())
with (O/'surface_reference.csv').open('w') as f:
 w=csv.writer(f);w.writerow('frame vertices triangles sha256_xyz_faces_material_smoothing'.split())
 for i in range(24,3894):
  with np.load(O/'mesh'/f'{i:04d}.npz') as a:
   v=a['v'];t=a['f'];m=a['mat']
  h=hashlib.sha256();update(h,v+np.float32(0),'<f4');update(h,t,'<i4');update(h,m,'<i4');update(h,np.isin(m,[0,2]),'u1')
  w.writerow((i,len(v),len(t),h.hexdigest()))
print('Reference written for 3,870 samples.')

