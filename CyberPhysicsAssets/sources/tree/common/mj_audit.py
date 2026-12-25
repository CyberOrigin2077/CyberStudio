"""Independent CPU-only smoke test of each released XML and public run module."""
import contextlib, os, tempfile, importlib.util, hashlib, io, json, sys
from pathlib import Path
import numpy as np
import mujoco as mj

BASE=Path(__file__).resolve().parents[1];ROOT=BASE/'deliver/simulator'
def load_module(path):
 s=importlib.util.spec_from_file_location('run',path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
 return m
def release(k):
 p=ROOT/k;v=json.loads((p/'verification.json').read_text())
 src=BASE/'common/mj_inputs/bottle' if k=='bottle' else BASE/k
 assert all(hashlib.sha256((src/f).read_bytes()).hexdigest()==sha for f,sha in v['source_sha256'].items()),k
 rows=json.loads((p/'engine_params.json').read_text());names=['asset','name','value','unit','kind','used_in_run','evidence','source','confidence','stage']
 assert all(set(r)==set(names) and np.isfinite(r['value']) and r['stage']=='mujoco' and r['confidence'] in ('high','medium','low') and r['kind'] in ('fit','measured','derived','prior','numerical','assumed') for r in rows)
 assert (p/'README.md').is_file()
 run=load_module(p/'run.py');out={}
 for name,meta in v['models'].items():
  m,d,track=run.load(name);assert m.nkey==1 and m.nq==meta['nq'] and m.nv==meta['nv']
  assert np.allclose(track['qpos'][0],m.qpos0,atol=1.e-7)
  assert np.allclose(m.opt.gravity,[0,-9.81,0]);assert np.isfinite(track['qvel']).all()
  assert all(m.body(n).mass[0]>0 and min(m.body(n).inertia)>0 for n in meta['objects'])
  assert len(track['t'])==v['frame_count'] and ((np.diff(track['t'])-.033216)**2).max()<1e-14
  for i in sorted({0,len(track['frame'])//2,len(track['frame'])-1}):
   run.set_frame(m,d,track,i,True);ns=track['timestamp_ns'][i]
   assert np.isfinite(d.qpos).all()
   run.set_frame(m,d,track,i,False,True)
   if m.neq:assert int(d.eq_active[0])==int(k=='bottle')
   for _ in range(60):mj.mj_step(m,d)
   assert not d.warning.number.any() and np.isfinite(d.qvel).all()
  if name=='scene':
   for mode in ('replay','free'):
    sys.argv=['run.py','--mode',mode,'--frame',str(v['first_frame'])]
    if mode=='free':sys.argv+=['--seconds','.06','--unlock']
    with contextlib.redirect_stdout(io.StringIO()) as buf:run.main()
    stats=json.loads(buf.getvalue());assert stats['finite'] and not any(stats['warnings'])
    if mode=='replay':assert stats['source_end']==v['last_frame']
  ap=meta['aperture_probe'];assert ap is None or ap['passed']
  rep=meta['replay'];dyn=meta['free_release']
  assert not any(dyn['warning_counts']) and not any(rep['warning_counts'])
  assert rep['frames_with_overlap_over_10um']==0 and rep['max_rotation_error_rad']<1.e-5
  assert abs(dyn['duration_s']-1.)<.00001 and dyn['steps']==5000 and dyn['first_table_contact_s'] is not None
  out[name]=dict(replay_frames=rep['frames_tested'],peak_dynamic_overlap_mm=1000*dyn['peak_any_contact_overlap_m'],peak_replay_overlap_mm=1000*rep['largest_contact_overlap_m'],first_contact_s=dyn['first_table_contact_s'],rays=0 if not ap else 5,origin_error_m=rep['max_origin_error_m'],angle_error_rad=rep['max_rotation_error_rad'])
 return dict(engine_params=len(rows),modes=out)
if __name__=='__main__':
 groups='plate key box spatula onset pour scoop bottle'.split()
 audit={}
 for k in groups:
  audit[k]=release(k);print(k,len(audit[k]['modes']),audit[k]['engine_params'],flush=True)
 a=[m for g in audit.values()for m in g['modes'].values()]
 summary=dict(groups=len(groups),xml_models=len(a),all_scene_frames=sum(g['modes']['scene']['replay_frames']for g in audit.values()),all_model_frames=sum(r['replay_frames'] for r in a),rays=sum(r['rays']for r in a),max_dynamic_overlap_mm=max(r['peak_dynamic_overlap_mm'] for r in a),max_replay_overlap_mm=max(r['peak_replay_overlap_mm']for r in a),max_origin_error_m=max(r['origin_error_m'] for r in a),max_angle_error_rad=max(r['angle_error_rad'] for r in a))
 print(summary);(BASE/'qa/mj_assets_audit.json').write_text(json.dumps(dict(summary=summary,scenes=audit),indent=2)+'\n')

