"""Human-readable experiment names for the local browser and downloadable records.
IDs used by the judge, the deduplication key, certificates and stored URLs are unchanged.
"""
import json
import re
import sqlite3
from contextlib import contextmanager, closing
from datetime import datetime
from pathlib import Path
from .paths import HOME

def minute(iso):
    if not isinstance(iso,str):return None
    try:return datetime.fromisoformat(iso.replace('Z','+00:00')).astimezone().strftime('%Y%m%d_%H%M')
    except (ValueError, OverflowError):return None

@contextmanager
def registry():
    path=HOME/'experiments'
    path.mkdir(exist_ok=True,parents=True)
    with closing(sqlite3.connect(path/'names.sqlite3',timeout=10)) as db:
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS names (item TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL)')
            db.execute('BEGIN IMMEDIATE')
            yield db

def reserve(db,key,created,task,method):
    row=db.execute('SELECT name FROM names WHERE item=?',(key,)).fetchone()
    if row:return row[0]
    stamp=minute(created)
    if not stamp:return None
    stem=f'{stamp}_{task}_{method}'
    index=1
    while True:
        candidate=stem if index==1 else f'{stem}_{index:02d}'
        if db.execute('INSERT OR IGNORE INTO names(item,name) VALUES(?,?)',(key,candidate)).rowcount:return candidate
        index+=1

def attach_job(db,job):
    name=reserve(db,'cx:'+job['id'],job.get('created'),'Pinch','Codex')
    if not name:return
    job['experiment_name']=name
    for i,r in enumerate(job.get('results',[]),1):
        r.update(experiment_name=f'{name}_R{i:02d}',experiment_round=i,experiment_start=job['created'],
                 experiment_best=r.get('run')==job.get('best'),experiment_base=job.get('base_points'),
                 experiment_seed=job.get('seed'),experiment_job=job['id'])

def job_name(job):
    if job:
        with registry() as db:attach_job(db,job)
    return job

def _files(folder,mask):
    docs=[]
    for p in folder.glob(mask):
        try:
            x=json.loads(p.read_text())
            if isinstance(x,dict):docs.append(x)
        except (OSError,ValueError):continue
    return sorted(docs,key=lambda d:(d.get('created') or d.get('created_utc') or '',d.get('id','')))

def decorate_level(level):
    jobs=_files(HOME/'pinch-codex','cx-*.json')
    versions={}
    with registry() as db:
        for job in jobs:
            if not job.get('id') or job.get('level')!=level.get('level_sha256'):continue
            attach_job(db,job)
            for r in job.get('results',[]):
                versions[r.get('run')]={k:v for k,v in r.items() if k.startswith('experiment_')}
        for row in sorted(level.get('runs',[]),key=lambda x:x.get('created_utc','')):
            rid=row['run']
            if rid in versions:
                row.update(versions[rid])
            else:
                agent=row.get('agent') or {}
                method='Codex' if agent.get('client')=='Codex' else 'Python' if row.get('form')=='python' else 'MCP' if agent.get('via')=='mcp' else 'Policy'
                name=reserve(db,'run:'+rid+':'+row.get('created_utc',''),row.get('created_utc'),'Pinch',method)
                if name:row['experiment_name']=name
    return level

from .attributes import library as object_library
OBJECT_TASKS = {slug:object_library.key(slug) for slug in object_library.ITEMS}


def bench_sessions(jobs, existing, persist):
    """Reserve stable names on producer writes. Read-only clients never open SQLite."""
    def task(job):
        # Hand submissions use A1...A5 directly, so session names use HandA1...HandA5.
        return OBJECT_TASKS[job['task']] if job['kind'] == 'object' else 'Hand' + job['task']

    if not jobs:
        return {}
    if persist:
        with registry() as db:
            return {j['id']: reserve(db, 'bench:' + j['id'], j['created'], task(j), 'Codex')
                    for j in jobs}
    by_id = {v['run_id']: k for k, v in existing.items() if v.get('kind') == 'bench_session'}
    used = set(existing)
    for j in jobs:
        if j['id'] in by_id:
            continue
        stem = f"{minute(j['created'])}_{task(j)}_Codex"
        key, number = stem, 1
        while key in used:
            number += 1
            key = f'{stem}_{number:02}'
        by_id[j['id']] = key
        used.add(key)
    return by_id


def decorate_objects(data, *, mcp_agent=None):
    """Include both the selected run and the board, including unranked repeats."""
    if not data or 'object' not in data:return data
    items=[*data.get('board',[]),data.get('result'),data.get('entry')]
    task=OBJECT_TASKS[data['object']]
    with registry() as db:
        db.execute('CREATE TABLE IF NOT EXISTS object_mcp (item TEXT PRIMARY KEY, agent TEXT NOT NULL)')
        for r in sorted(filter(None,items),key=lambda x:x.get('created_utc','')):
            method={'tripod':'Tripod','pinch2':'Pinch2','pinch5':'Pinch5'}.get(r.get('attribute','').split('.')[0],'Pick')
            item='obj:'+data['object']+':'+r['run']
            # The judge's original result stays immutable. Attribution survives a ledger rebuild.
            if mcp_agent is not None and r is data.get('result'):
                db.execute('INSERT OR IGNORE INTO object_mcp(item,agent) VALUES(?,?)',
                           (item,json.dumps(mcp_agent,ensure_ascii=False)))
            agent=db.execute('SELECT agent FROM object_mcp WHERE item=?',(item,)).fetchone()
            if agent:
                r['agent']=json.loads(agent[0])
            name=reserve(db,item,r.get('created_utc'),task,method)
            if name:r['experiment_name']=name
    return data
