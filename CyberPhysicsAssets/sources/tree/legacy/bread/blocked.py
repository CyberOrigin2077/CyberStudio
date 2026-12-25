"""Post-hoc blocked sensitivity, without claiming independent test data."""
import calibrate as c
import numpy as np,json
from multiprocessing import get_context
from pathlib import Path
from itertools import product
allw=c.windows.copy()
train=allw[::2];valid=allw[1::2]
ps=list(product([.0007,.003,.014,.07,.24],[12.,34.,66.],[.095,.225,.365]))
def run(p):
 c.windows=train;a=c.evaluate(p)
 c.windows=valid;b=c.evaluate(p)
 return dict(params=p,train=a,other_windows=b)
with get_context('fork').Pool(3) as pool:
 out=pool.map(run,ps,chunksize=1)
best=min(out,key=lambda x:x['train']['loss'])
data={'fit_windows':train,'crosscheck_windows':valid,'best_on_fit':best,'grid':out,'note':'Both subsets are from the same take. Geometric guides use the full sequence; this check only splits the XPBD grid-search windows.'}
Path('blocked_fit.json').write_text(json.dumps(data,indent=2))
print(best)

