"""CPU contact experiment. The scene and commands are immutable inputs, never model-supplied paths."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import tempfile
import zipfile

def implementation(code):
    if code == "chair":
        from . import chair_session as module
    elif code == "release":
        from . import return_session as module
    else:
        raise ValueError("未知的接触实验")
    return module


def read_snapshot(path, name, code):
    engine = implementation(code)
    from physdiag.assets import _collect, _zip
    # The importer stages only the explicitly selected dynamics files.
    with tempfile.TemporaryDirectory(prefix="flow-sim-") as d:
        dest = Path(d) / 'snapshot'
        engine.prepare(Path(path), dest)
        files = _collect(dest)
        if not files or any(not b for b in files.values()):
            raise ValueError('物理快照缺少可用数据')
        return dict(payload=_zip(files), media_type='application/zip', evidence_kind='sim',
                    picture=None, notes=['已登记的 F501 物理起点和控制，重新积分后才能评估反馈。'],
                    summary={'title':'Apollo · '+code, 'files':len(files)},
                    provenance={'source':'F501/return_chair/'+code, 'files':{
                        n:hashlib.sha256(b).hexdigest() for n,b in files.items()}})


def save(path, data):
    path.write_text(json.dumps(data, allow_nan=False, ensure_ascii=False, default=lambda v:v.tolist()),encoding='utf8')


def execute(code, action, job):
    engine = implementation(code)
    inputs = job['inputs']
    out = Path(job['output_dir'])
    cfg = job.get('config', {})
    with tempfile.TemporaryDirectory(dir=out.parent,prefix='physical-') as tmp:
        root = Path(tmp)
        with zipfile.ZipFile(inputs['snapshot']['path']) as z:
            if any(not (root/n).resolve().is_relative_to(root) for n in z.namelist()):
                raise ValueError('物理快照包含外部路径')
            z.extractall(root)
        if action == 'baseline':
            data = engine.baseline(root,out)
        elif action == 'train':
            data = engine.train(root, out, iterations=cfg['iterations'], seed=17, mode=cfg['mode'])
        elif action == 'evaluate':
            data = engine.evaluate(root, Path(inputs['policy']['path']), out, seed=911)
            if data.get('policy_sha256', inputs['policy']['sha256']) != inputs['policy']['sha256']:
                raise ValueError('策略回读不一致')
            data['policy_sha256'] = inputs['policy']['sha256']
        else:
            raise ValueError('未知物理实验')
    data.update(action=action, evidence_kind='sim', task_success=None,
                asset_sha256=inputs['snapshot']['sha256'], schema_version='F501DynamicsReport.v1')
    save(out/'report.json',data)
    stats=data.get('trained',data.get('baseline',{}))
    metrics={code+'.'+key:stats[key] for key in ('success_rate','support_rate','max_stroke_mm','mean_return','position_error_mm','tail_drift_mm','goal_error_mm','shift_mm')
             if isinstance(stats.get(key),(int,float))}
    outputs={'report':dict(kind='F501DynamicsReport',path='report.json',summary={'action':action,**metrics})}
    if action=='train':
        sha=hashlib.sha256((out/'policy.npz').read_bytes()).hexdigest()
        if sha!=data['policy_sha256']:
            raise ValueError('训练文件与报告不一致')
        outputs.update(policy=dict(kind='F501Feedback',path='policy.npz',media_type='application/x-npz'),
                       history=dict(kind='F501DynamicsHistory',path='history.json',media_type='application/octet-stream'))
    else:
        outputs['replay']=dict(kind='F501DynamicReplay',path='replay.npz',media_type='application/x-npz')
    if job['declared_outputs']!={k:o['kind'] for k,o in outputs.items()}:
        raise ValueError('动力学产物不匹配')
    save(out/'outputs.json',dict(evidence_kind='sim',outputs=outputs,metrics=metrics,
                               metric_units={k:'mm' for k in metrics if k.endswith('_mm')},events=[]))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('code',choices=('release','chair'))
    parser.add_argument('action', choices=('baseline','train','evaluate'))
    parser.add_argument('--input',type=Path,required=True)
    args=parser.parse_args()
    execute(args.code,args.action,json.loads(args.input.read_text()))

