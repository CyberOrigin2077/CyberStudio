"""Run the exported job using Python 3.11+ with NumPy. No network access."""
from pathlib import Path
import base64,json
import numpy as np
from learner import train,predict
root=Path(__file__).resolve().parent
job=json.loads((root/'job.json').read_text(encoding='utf8'))
out=root/'results'
def report(row):
    if row['epoch']%10==0:print(f"{row['epoch']}/{row['epochs']} | MAE {row['holdout_deg']:.3f} deg",flush=True)
res=train(root,job['task'],job['method'],out_dir=out,epochs=job['epochs'],on_progress=report,refine=job.get("refine", False))
assert np.allclose(predict(out/'policy.npz',res['frames']),res['predictions'][job['epochs']],atol=1e-5)
def pack(arr):
    return base64.b64encode(np.ascontiguousarray(arr,dtype='<f4').tobytes()).decode('ascii')
record=dict(job=job,metrics=res['summary'],history=res['history'],reference=pack(res['reference']),predictions={str(k):pack(p) for k,p in res['predictions'].items()})
(out/'return.json').write_text(json.dumps(record,allow_nan=False),encoding='utf8')
print('Saved results/policy.npz and results/return.json')

