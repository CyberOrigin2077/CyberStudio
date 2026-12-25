from pathlib import Path
import numpy as np, json
import prox_v2
d=np.load('snapshots/rollout.npz');p=np.load('probe_e.npz')
Z=p['sim'].astype('f4');active=np.where(np.max(np.abs(Z-d['sim']),axis=(1,2))>.00001)[0]
assert np.all(np.isin(active,p["ix"]))
M=prox_v2.measure(Z,d['hand'],d['handfaces'],d['rest'],threads=5)
assert M['min_ratio'].min()>.1
save={k:d[k] for k in d.files}
save.update(M);save['sim']=Z
np.savez_compressed('rollout.npz',**save)
print('volume minimum',M['min_ratio'].min(),'center max mm',np.max(np.linalg.norm((Z-d['sim']).mean(1),axis=1)))
Path('changed.json').write_text(json.dumps((active+128).tolist()))

