"""Local, machine-readable experiment ledger. No simulation or model calls on read."""
import json
import os
import re
import threading
import logging
from pathlib import Path
from .paths import HOME
from . import experiment_names as names, handboard as hb

BASE = HOME / "experiments" / "records"
SCHEMA = "cyberstudio.experiment/v1"
NAME = re.compile(r"\d{8}_\d{4}_[A-Za-z0-9]+_[A-Za-z0-9]+(?:_\d{2,})?(?:_R\d{2,})?|" + hb.RUN_NAME.pattern)
BENCH_JOB = re.compile(r"bc-[0-9a-f]{16}")
HAND = "CyberHand-Bench"
_lock = threading.RLock()

def _store(record):
    key=record.get("name","")
    if not key or not NAME.fullmatch(key):return
    BASE.mkdir(parents=True,exist_ok=True)
    path=BASE/(key+'.json')
    if path.is_symlink():return
    doc={"schema":SCHEMA,**record}
    text=json.dumps(doc,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+'\n'
    if path.is_file() and path.read_text(encoding='utf-8')==text:return
    tmp=path.with_suffix(f'.{os.getpid()}.tmp')
    if tmp.is_symlink():return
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
        if not folder.is_dir() or folder.name not in names.OBJECT_TASKS:continue
        table=folder/'board.json'
        rows=json.loads(table.read_text()) if table.exists() else []
        for trial in names._files(folder/'runs','*.json'):
            if trial.get('object')!=folder.name or not trial.get('run'):continue
            names.decorate_objects({'result':trial,'object':folder.name})
            store_object_trial(trial, rows)


def store_object_trial(trial, rows):
    """Project one real result. The evaluator is the only source of scores."""
    key = trial.get('experiment_name')
    if not key:
        return
    entry = next((x for x in rows if x.get('run') == trial['run']), None)
    actor = trial.get('agent') or {}
    source = _only(actor, 'via client client_version declared') if actor.get('via') == 'mcp' else {}
    method = 'MCP' if source else trial['attribute'].split('.')[0]
    _store(dict(name=key, task=key.split('_')[2], collection='Objects', kind='object_trial',
                method=method, agent=source, status='completed', run_id=trial['run'],
                evidence='simulation', completed_utc=trial['created_utc'],
                protocol=_only(trial,'version engine schema protocol hand'),search=trial.get('search'),inputs=_only(trial,'object model attribute depth_mm squeeze_mm'),
                duration_s=trial.get('seconds'),score=trial['score'],measurements=trial['trials'],
                local_board=_only(entry,'rank held clean') if entry else None,
                trace_source='saved_result',replay='/objects/challenge?object='+trial['object']+'&experiment='+key))


def _jobs():
    """Index only local broker receipts. Never read prompts, policies or process logs."""
    rows = []
    for path in (HOME / 'bench-codex').glob('*/job.json'):
        if not BENCH_JOB.fullmatch(path.parent.name) or path.parent.is_symlink() or path.is_symlink():
            continue
        try:
            job = hb.load(path)
            if not isinstance(job, dict) or job.get('id') != path.parent.name or not names.minute(job.get('created')):
                continue
            tasks = {'object': names.OBJECT_TASKS, 'hand': hb.TASKS}.get(job.get('kind'), ())
            if job.get('task') in tasks and isinstance(job.get('results'), list):
                rows.append(job)
        except (OSError, ValueError, TypeError):
            continue
    return sorted(rows, key=lambda r: (r['created'], r['id']))


def _hand_records():
    """Use only the operator's active protocol and its board's published scores."""
    cfg = hb.config(HOME)
    if not cfg.get('store') or cfg.get('revision') != hb.VERSION:
        return {}
    live = {}
    store = Path(cfg['store'])
    for task in hb.SCOPES:
        board = hb.board(task, HOME)
        for row in board['rows'] + board['recent']:
            run = row['report'].split('run=')[-1]
            if not hb.RUN_NAME.fullmatch(run):
                continue
            folder = store / run
            path = folder / 'state.json'
            if folder.is_symlink() or path.is_symlink():
                continue
            try:
                state = hb.load(path)
            except (OSError, ValueError):
                continue
            # An all-task submission also appears on each single board. Index it once.
            if state.get('task') != task or state.get('id') != run or not hb.check_record(state, cfg):
                continue
            score = _only(row, 'expected evaluated successes identical eligible failures')
            score['score_percent'] = row.get('score') if 'rank' in row else None
            target = 'A1&board=all' if task == 'all' else task
            linked_job = state.get('codex_job')
            direct = isinstance(linked_job, str) and BENCH_JOB.fullmatch(linked_job)
            actor = {'via':'local-cli', 'declared_name':row['name']}
            if direct:
                actor.update(via='codex-app-server', client='Codex', model=state.get('model'))
            live[run] = dict(
                schema=SCHEMA, name=run, run_id=run, collection=HAND, task=task,
                kind='hand_practice' if state['practice'] else 'hand_submission',
                method='Codex' if direct else 'CLI', agent=actor,
                evidence='simulation', started_utc=row['started'], completed_utc=row['finished'],
                protocol=_only(state, 'protocol split revision image validation'),
                inputs=_only(state, 'policy_sha256 case'), status=row.get('status', 'complete'),
                score=score, local_board=_only(row, 'rank score expected eligible') if 'rank' in row else None,
                trace_source='worker', report=row['report'], replay='/challenges?task=' + target + '#mimic')
            if direct:
                live[run].update(session={'id':linked_job}, round=state.get('codex_round'))
                live[run]['replay'] = f'/challenges?task={target}&codex={linked_job}#mimic'
    return live


def _bench_records(existing, persist=False):
    """Reconcile sessions with canonical object trials and trusted CLI state snapshots."""
    try:
        live = _hand_records()
    except (OSError, ValueError, TypeError, KeyError):
        # A removed operator profile or a malformed receipt must not hide other experiment families.
        logging.exception("Cannot read the local CyberHand-Bench index")
        live = {}
    jobs = _jobs()
    assigned = names.bench_sessions(jobs, existing, persist)
    objects = {(r['inputs']['object'], r['run_id']): r for r in existing.values()
               if r.get('kind') == 'object_trial' and r.get('run_id') and r.get('inputs', {}).get('object')}
    # A worker can publish the first CLI receipt before the broker publishes the round.
    for record in live.values():
        ref = record.get('session', {})
        if ref.get('id') in assigned:
            ref['experiment_name'] = assigned[ref['id']]
    for job in jobs:
        key, task = assigned[job['id']], job['task']
        hand = job['kind'] == 'hand'
        user = dict(client='Codex', via='codex-app-server', model=job.get('model'),
                    client_version=job.get('version'), declared_name=job.get('name'))
        session = dict(schema=SCHEMA, name=key, run_id=job['id'], task=task if hand else names.OBJECT_TASKS[task],
                       collection=HAND if hand else 'Objects', kind='bench_session', method='Codex',
                       status=job.get('status'), started_utc=job['created'], updated_utc=job.get('updated'),
                       agent=user, evidence='simulation_session', trace_source='saved_result',
                       requested_rounds=job.get('rounds'), current_round=job.get('round'), rounds=[],
                       inputs={'task': task} if hand else {'object': task})
        if isinstance(job.get('progress'), dict):
            session['progress'] = _only(job['progress'], 'tick budget')
        if job.get('status') == 'error':
            session['error'] = _only(job, 'error error_en')
        if job.get('status') in ('done', 'stopped', 'error'):
            session['completed_utc'] = job.get('updated')
        if hand:
            session['replay'] = f"/challenges?task={task}&codex={job['id']}#mimic"
            session['inputs'].update(_only(job, 'episode_id'))
            session['protocol'] = _only(job, 'revision image')
        else:
            session['inputs']['seed'] = job.get('seed')
            session['replay'] = f"/objects/challenge?object={task}&tool=codex&job={job['id']}"
        for result in job['results']:
            if not isinstance(result, dict):
                continue
            run = result.get('run')
            item = _only(result, 'round seconds model_seconds success identical passed total failures ticks budget policy_sha256 '
                         'attribute depth_mm squeeze_mm held clean trials')
            related = live.get(run) if hand else objects.get((task, run))
            if related and (not hand or (related['task'] == task and related['kind'] == 'hand_practice')):
                item['experiment_name'] = related['name']
                info = {'experiment_name':key, 'id':job['id']}
                leaf = dict(related, session=info, round=item.get('round'), agent=user, method='Codex')
                if hand:
                    leaf['measurements'] = _only(result, 'episode_id failed gates metrics trace ticks budget')
                    leaf['replay'] = session['replay']
                live[related['name']] = leaf
            session['rounds'].append(item)
        session['score'] = {'completed_rounds': len(session['rounds'])}
        sub = job.get('submission') or {}
        if sub.get('run'):
            related = live.get(sub['run']) if hand else objects.get((task, sub['run']))
            if related and (not hand or (related['task'] == task and related['kind'] == 'hand_submission')):
                if hand:
                    live[related['name']] = dict(related, agent=user, method='Codex', round=sub.get('round'),
                                                 session={'experiment_name':key, 'id':job['id']})
                session['submission'] = dict(experiment_name=related['name'], round=sub.get('round'),
                                             status=related['status'], score=related['score'])
                if not hand:
                    session['submission'].update(_only(sub, 'added'))
                session['local_board'] = related.get('local_board')
        live[key] = session
    return live


def _saved_records():
    for path in BASE.glob('*.json'):
        if not NAME.fullmatch(path.stem) or path.is_symlink():
            continue
        try:
            doc = hb.load(path)
        except (OSError, ValueError):
            continue
        if isinstance(doc, dict) and doc.get('name') == path.stem and doc.get('schema') == SCHEMA:
            yield doc


def object_experiment_names(task):
    """Resolve stored run IDs without creating names during an MCP lookup."""
    return {r['run_id']:r['name'] for r in _saved_records() if r.get('kind') == 'object_trial'
            and r.get('run_id') and r.get('inputs', {}).get('object') == task}


def _snapshot():
    """CLI workers can advance after the last web event. Overlay in memory on read."""
    with _lock:
        docs = {doc['name']: doc for doc in _saved_records()}
        docs.update(_bench_records(docs))
        return docs


def _archive_bench():
    docs = {doc['name']: doc for doc in _saved_records()}
    for record in _bench_records(docs, persist=True).values():
        _store(record)


def refresh():
    """Update projections after a producer finishes. Index errors must not change the judge's outcome."""
    with _lock:
        for collect in (_pinch, _objects, _archive_bench):
            try:
                collect()
            except Exception:
                logging.exception("Cannot update local experiment index %s", collect.__name__)


def get_experiment(name):
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ValueError('Use an experiment name from list_experiments.')
    doc = _snapshot().get(name)
    if not doc:
        raise ValueError('Experiment not found.')
    return doc


def list_experiments(task=None, q=None, limit=20):
    if type(limit) != int or not 1 <= limit <= 100:
        raise ValueError('Limit must be 1 to 100.')
    if not all(x is None or isinstance(x, str) and len(x) <= 128 for x in (task,q)):
        raise ValueError('Use a short task name or query.')
    items = []
    for doc in _snapshot().values():
        accepted = (doc.get('task'), doc.get('collection'), doc.get('inputs', {}).get('object'))
        if task and task.casefold() not in {str(x).casefold() for x in accepted}:
            continue
        fields = (doc['name'], doc.get('run_id'), doc.get('method'), doc.get('collection'),
                  doc.get('inputs', {}).get('attribute'), doc.get('agent', {}).get('declared_name'),
                  doc.get('agent', {}).get('client'),
                  doc.get('session', {}).get('experiment_name'))
        if q and q.casefold() not in ' '.join(str(x) for x in fields if x).casefold():
            continue
        item = _only(doc, 'name kind task collection method evidence status started_utc updated_utc completed_utc '
                     'replay current_round requested_rounds round progress')
        item['score'] = _only(doc.get('score', {}), 'points of held clean trials best completed_rounds '
                              'expected evaluated successes identical eligible score_percent')
        if doc.get('session', {}).get('experiment_name'):
            item['session'] = doc['session']['experiment_name']
        if doc.get('submission'):
            item['submission'] = _only(doc['submission'], 'experiment_name status added')
            item['submission'].update(_only(doc['submission']['score'], 'expected evaluated score_percent'))
        if doc.get('local_board'):
            table = doc['local_board']
            score = table.get('score') if isinstance(table.get('score'),dict) else table
            item['local_board'] = _only(score, 'rank successes trials held clean score expected eligible')
        items.append(item)
    items.sort(key=lambda x:(x.get('completed_utc') or x.get('updated_utc') or x.get('started_utc') or '',x['name']),reverse=True)
    return dict(schema='cyberstudio.experiment-list/v1',count=len(items),items=items[:limit])
