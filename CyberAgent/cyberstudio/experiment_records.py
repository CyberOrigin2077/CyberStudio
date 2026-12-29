"""Local, machine-readable experiment ledger. No simulation or model calls on read."""
from datetime import datetime
import json
import os
import re
import threading
import logging
from pathlib import Path
from .paths import HOME
from . import experiment_names as names

BASE = HOME / "experiments" / "records"
SCHEMA = "cyberstudio.experiment/v1"
NAME = re.compile(r"\d{8}_\d{4}_[A-Za-z0-9]+_[A-Za-z0-9]+(?:_\d{2,})?(?:_R\d{2,})?")
_lock = threading.RLock()

def _store(record):
    key=record.get("name","")
    if not key or not NAME.fullmatch(key):return
    BASE.mkdir(parents=True,exist_ok=True)
    path=BASE/(key+'.json')
    doc={"schema":SCHEMA,**record}
    text=json.dumps(doc,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+'\n'
    if path.is_file() and path.read_text(encoding='utf-8')==text:return
    tmp=path.with_suffix(f'.{os.getpid()}.tmp')
    tmp.write_text(text,encoding='utf-8')
    os.replace(tmp,path)

def _only(d, keys):
    return {k:d[k] for k in keys.split() if k in d}

def _pinch():
    # Use only stored data. Never run the leaderboard evaluator when indexing.
    from .play import level
    game=level.load_level('pinch')
    src=HOME/'play'/'pinch'
    entries={}
    for row in names._files(src/'entries','*.json'):
        if row.get('level_sha256')!=game.fingerprint():continue
        from .play import policy
        entries[policy.sha256(row['policy'])]=_only(row,'entry_id score submitted_utc')
    sessions=names._files(HOME/'pinch-codex','cx-*.json')
    by_run={}
    with names.registry() as db:
        for j in sessions:
            if not j.get('id'):continue
            names.attach_job(db,j)
            for r in j.get('results',[]):
                by_run[r.get('run')]=(j,r)
    for cert in names._files(src/'runs','*.json'):
        h=cert.get('policy',{}).get('sha256')
        if not isinstance(h,str):continue
        rid=h[:12]
        j,r=by_run.get(rid,({},{}))
        if j.get('level')!=cert.get('level_sha256') or r.get('digest')!=h:j,r={},{}
        name=r.get('experiment_name')
        if not name:
            data=names.decorate_level({'level_sha256':cert.get('level_sha256'),'runs':[dict(run=rid,agent=cert.get('agent'),form=cert['policy'].get('form'),created_utc=cert.get('created_utc',''))]})
            name=data['runs'][0].get('experiment_name')
        if not name:continue
        board=entries.get(h)
        summary=cert['score']
        events=[e for e in j.get('events',[]) if e.get('round') in (0,r.get('experiment_round'))]
        _store(dict(name=name,task='Pinch',kind='policy',status='completed',evidence=cert.get('evidence','physics_rollout'),
            started_utc=j.get('created') or cert.get('created_utc'),completed_utc=cert.get('created_utc'),
            method=j.get('agent',{}).get('client') or cert.get('agent',{}).get('client') or 'Policy',
            run_id=rid,agent=_only(j.get('agent') or cert.get('agent') or {},'client client_version model via declared'),
            score=summary,local_board=board,protocol={'level_sha256':cert.get('level_sha256'),'made_with':cert.get('made_with'),
                'checks':game.doc['score']['checks'] if cert.get('level_sha256')==game.fingerprint() else None},
            inputs={'seed':j.get('seed'),'starting_points':j.get('base_points'),'challenge':j.get('challenge'),
                'policy':_only(cert['policy'],'form sha256 document')},
            measurements=_only(r,'failed_checks per_row by_friction cell changes model_seconds sim_seconds'),
            session=_only(j,'id experiment_name rounds phase'),round=r.get('experiment_round'),
            events=events,trace_source='observed' if events else 'saved_result',
            result_sha256=cert.get('result_sha256'),replay='/play?experiment='+name))
    for j in sessions:
        if 'experiment_name' not in j:continue
        runs=[_only(r,'experiment_name points experiment_round experiment_best') for r in j.get('results',[])]
        best=next((r for r in runs if r.get('experiment_best')),None)
        _store(dict(name=j['experiment_name'],task='Pinch',kind='session',method='Codex',status=j['phase'],started_utc=j.get('created'),
                    updated_utc=j.get('updated'),evidence='simulation_session',score={'best':best,'completed_rounds':len(runs)},
                    rounds=runs,requested_rounds=j.get('rounds'),initial_policy=j.get('seed'),starting_points=j.get('base_points'),
                    events=j.get('events',[]),trace_source='observed' if j.get('events') else 'saved_result'))

def _objects():
    for folder in sorted((HOME/'object-trials'/'v1').glob('*/*')):
        if not folder.is_dir() or folder.name not in ('bottle-cap','pet-bottle','spatula'):continue
        table=folder/'board.json'
        rows=json.loads(table.read_text()) if table.exists() else []
        for trial in names._files(folder/'runs','*.json'):
            if trial.get('object')!=folder.name or not trial.get('run'):continue
            names.decorate_objects({'result':trial,'object':folder.name})
            key=trial.get('experiment_name')
            if not key:continue
            entry=next((x for x in rows if x.get('run')==trial['run']),None)
            _store(dict(name=key,task=key.split('_')[2],collection='Objects',kind='object_trial',method=trial['attribute'].split('.')[0],
                status='completed',run_id=trial['run'],evidence='simulation',completed_utc=trial['created_utc'],
                protocol=_only(trial,'version engine schema'),inputs=_only(trial,'object model attribute depth_mm squeeze_mm'),
                duration_s=trial.get('seconds'),score=trial['score'],measurements=trial['trials'],
                local_board=_only(entry,'rank held clean') if entry else None,
                trace_source='saved_result',replay='/objects/challenge?object='+folder.name+'&experiment='+key))

def refresh():
    """Update projections after a producer finishes. Index errors must not change the judge's outcome."""
    with _lock:
        for collect in (_pinch,_objects):
            try:collect()
            except Exception:
                logging.exception("Cannot update local experiment index %s",collect.__name__)

def get_experiment(name):
    if not isinstance(name,str) or not NAME.fullmatch(name):
        raise ValueError('Use an experiment name from list_experiments.')
    path=BASE/(name+'.json')
    if path.is_symlink() or not path.is_file():raise ValueError('Experiment not found.')
    doc=json.loads(path.read_text(encoding='utf-8'))
    if doc.get('name')!=name or doc.get('schema')!=SCHEMA:raise ValueError('Invalid experiment record.')
    return doc

def list_experiments(task=None,q=None,limit=20):
    if type(limit)!=int or not 1<=limit<=100:raise ValueError('Limit must be 1 to 100.')
    if not all(x is None or isinstance(x,str) and len(x)<=128 for x in (task,q)):
        raise ValueError('Use a short task name or query.')
    items=[]
    for p in BASE.glob('*.json'):
        if not NAME.fullmatch(p.stem):continue
        try:doc=get_experiment(p.stem)
        except (OSError,ValueError):continue
        if task and task.lower() not in {str(x).lower() for x in (doc['task'],doc.get('collection'),doc.get('inputs',{}).get('object'))}:continue
        if q and q.casefold() not in ' '.join(str(x) for x in (doc['name'],doc.get('run_id'),doc.get('method'),doc.get('collection'),doc.get('inputs',{}).get('attribute'))).casefold():continue
        item=_only(doc,'name kind task method status started_utc completed_utc replay')
        item['score']=_only(doc.get('score',{}),'points of held clean trials best completed_rounds')
        if doc.get('local_board'):
            item['local_board']=_only(doc['local_board'].get('score',doc['local_board']),'rank successes trials held clean')
        items.append(item)
    items.sort(key=lambda x:(x.get('completed_utc') or x.get('started_utc') or '',x['name']),reverse=True)
    return dict(schema='cyberstudio.experiment-list/v1',count=len(items),items=items[:limit])
