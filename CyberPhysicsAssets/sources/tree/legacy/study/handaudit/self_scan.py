"""Check nonadjacent triangles within the same final hand mesh, one sample per source frame."""
from pathlib import Path
import os,time,sys,numpy as np,json
from concurrent.futures import ProcessPoolExecutor
P=Path(__file__).resolve().parent
sys.path.insert(0,str(P.parent))
import importlib.util
spec=importlib.util.spec_from_file_location("collide_api",P.parent/"collide.py"); mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod); Tree,gethands=mod.Tree,mod.gethands
def worker(h):
 get=gethands(h,P)
 tree=Tree(*get(0))
 t=time.monotonic()
 hits=0
 with (P/f'self{h}.csv').open('w') as f:
  f.write('frame,pairs\n')
  for i in range(3870):
   if i%100==0:
    while int((P/'progress').read_text().strip() or '0')<min(3893,24+i+99):time.sleep(1)
   tree.set(*get(i));p=tree.hits()
   if len(p):
    hits+=1
    if hits<6:print('contact',h,i+24,len(p),p[:3].tolist(),flush=True)
   f.write(f'{i+24},{len(p)}\n')
   if i%250==0 or i==3869:
    f.flush();print('checked',h,i+24,'hits',hits,'elapsed',round(time.monotonic()-t,1),flush=True)
if __name__=='__main__':
 with ProcessPoolExecutor(max_workers=2) as pool:list(pool.map(worker,[0,1]))

