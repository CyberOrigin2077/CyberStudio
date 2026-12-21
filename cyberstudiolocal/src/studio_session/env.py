"""Local research workspace. User data, model assets and project records stay outside the installation."""
from __future__ import annotations

import contextlib
import datetime
import hashlib
import json
import os
import re
import secrets
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = HERE.parents[1]
DEFAULT = WORK / 'var' / 'studio-live' if (WORK/'pyproject.toml').exists() else Path.home()/'.cyberstudio'/'studio-live'
A,B='01_ignite','02_chair'
TITLES={'all':'点火、放回与拉椅',A:'点亮三根蜡烛',B:'双手拉出椅子'}
PROMPTS={'all':'让 Apollo 照示范点完三根蜡烛，把点火枪放回桌上，再把椅子拉出来。',A:'左手取枪，按示范顺序点亮三根蜡烛，再把工具放回圆桌。', B:'让 Apollo 绕到椅子旁，双手握住扶手向外拉，然后撤手。'}
ROLES={'cyberagent-lead':'CyberAgent','cyber-data':'CyberData','cyber-scribe':'CyberScribe','cyber-mimic':'CyberMimic','cyber-dex':'CyberDex','physics-diag':'Diagnosis','physics-eval':'CyberPhysics-Eval','audit':'Audit','memory-curator':'CyberMemory'}
LEAD='cyberagent-lead'
def home():
    return Path(os.environ.get('CYBERSTUDIO_ROOM',DEFAULT)).expanduser().resolve()

def write(file,data):
    file.parent.mkdir(exist_ok=True,parents=True)
    tmp=file.with_name('.'+file.name+'.'+secrets.token_hex(5))
    tmp.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,default=lambda v:v.tolist()),encoding='utf-8')
    tmp.replace(file)

def read(file):
    return json.loads(file.read_text(encoding='utf-8'))

def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def temporary_environment():
    tmp=home()/'tmp'
    cache=tmp/'cache'
    cache.mkdir(parents=True,exist_ok=True,mode=0o700)
    return dict(TMPDIR=str(tmp),TMP=str(tmp),TEMP=str(tmp),
                XDG_CACHE_HOME=str(cache),UV_CACHE_DIR=str(cache/'uv'),PIP_CACHE_DIR=str(cache/'pip'),
                npm_config_cache=str(cache/'npm'),MPLCONFIGDIR=str(cache/'matplotlib'),
                PYTHONDONTWRITEBYTECODE='1')
def bind():
    root=home()
    root.mkdir(exist_ok=True,parents=True,mode=0o700)
    tmp=root/'tmp'
    tmp.mkdir(exist_ok=True,mode=0o700)
    for key in ('CYBER_ROOT','CYBER_HOME','CYBER_VAULT','CYBER_TOKEN','CYBER_ROLE','CYBER_SESSION','CYBER_TEAM','CYBER_ROLES_PATH','CYBER_SKILLS_PATH'):
        os.environ.pop(key,None)
    os.environ.update(CYBER_ROOT=str(root/'lab'),CYBER_HOME=str(root/'lab/var'),
                      CYBER_VAULT=str(root/'lab/vault'),TMPDIR=str(tmp),
                      PYTHONDONTWRITEBYTECODE='1',OPENBLAS_NUM_THREADS='1')
    os.environ.update(temporary_environment())
    import tempfile
    tempfile.tempdir=str(tmp)

def settings():
    return read(home()/'room.json')
def url():
    return 'http://127.0.0.1:'+str(settings()['port'])
def package():
    return Path(settings()['package'])
def stage_names(t):
    if t not in TITLES:raise ValueError('未知任务范围')
    return [A,B] if t=='all' else [t]

def match(text):
    a=any(x in text.lower() for x in ('蜡烛','点火','点亮','取枪','放枪','点燃','扳机','ignit','candle'))
    b=any(x in text.lower() for x in ('椅','凳','扶手','chair'))
    return 'all' if (a and b) or any(x in text for x in ('全程','完整','两段')) else A if a else B if b else None

def make_id():
    return datetime.datetime.now().strftime('%m%d-%H%M%S-')+secrets.token_hex(3)
def run_path(key):
    if not re.fullmatch(r'[0-9]{4}-[0-9]{6}-[0-9a-f]{6}',str(key)):raise ValueError('实验 ID 无效')
    return home()/'sessions'/key
def records():
    for f in sorted((home()/'sessions').glob('*/run.json'),reverse=True):
        yield read(f)
def locate(pid):
    if not re.fullmatch(r'proj-[\w-]+',str(pid)):raise ValueError('项目 ID 无效')
    file=home()/'projects'/(pid+'.json')
    if not file.is_file():raise ValueError('项目未在本工作台打开，用 studio_open 打开新项目。')
    return run_path(read(file)['session'])

@contextlib.contextmanager
def locked(folder):
    import fcntl
    folder.mkdir(parents=True,exist_ok=True)
    with (folder/'.lock').open('a') as f:
        fcntl.flock(f.fileno(),fcntl.LOCK_EX)
        try:yield
        finally:fcntl.flock(f.fileno(),fcntl.LOCK_UN)

def setup(package_dir, viewer_dir, port=4343):
    bind()
    from cyberstudio.service import Cyber
    root=home()
    pkg=Path(package_dir).expanduser().resolve()
    view=Path(viewer_dir).expanduser().resolve()
    for file in ['manifest.json','assets/scene.xml','reference/sequence.npz','reference/robot_seed.npz',
                 *['tasks/'+k+'/task.json' for k in [A,B]]]:
        if not (pkg/file).is_file():raise ValueError('缺少 '+file)
    if read(pkg/'manifest.json').get('scene_id')!='F501':raise ValueError('请选择 F501 场景包')
    if not 1024<=int(port)<=65535:raise ValueError('端口无效')
    marker=root/'room.json'
    if marker.exists():
        prior=settings()
        if prior['package']!=str(pkg):raise ValueError('请用新的 CYBERSTUDIO_ROOM 建立新素材库')
    elif (root/'lab/var/cyber.db').exists() and not (root/'.studio-managed').exists():
        raise ValueError('该目录有其他实验库，请另选 CYBERSTUDIO_ROOM')
    (root/'.studio-managed').touch(exist_ok=True)
    from cyberstudio.seed import ensure_tokens
    ensure_tokens()
    render_dir=root/'renderer'
    render_dir.mkdir(exist_ok=True)
    for name in ('scene.json','scene.bin'):
        f=view/name
        if not f.is_file():raise FileNotFoundError('缺少三维资源 '+name)
        if f.resolve()!=(render_dir/name).resolve():shutil.copyfile(f,render_dir/name)
    view=render_dir
    replay=dict(fps=15625/519,first=206,last=1380,tasks=[read(pkg/'tasks'/k/'task.json') for k in [A,B]],markers=[])
    (root/'replay-data.js').write_text('window.F501='+json.dumps(replay,ensure_ascii=False)+';',encoding='utf8')
    if (pkg.parents[1]/'CyberStudio_F501_Research/experiments_delta.zip').is_file() and pkg.parent.name=='CyberStudio_F501_Training':
        from .archive import build
        build(pkg.parents[1],root)
        from .gpu_job import build as gpu_bundle
        gpu_bundle(pkg.parent,root)
    svc=Cyber(role='platform',session='studio-setup')
    try:
        svc.init()
        for provider in ('research_team','physdiag','f501_lab'):
            got=svc.provider_setup(provider)['result']
            if got.get('lessons',{}).get('conflicts'):
                print('存在需核对的经验分支，已保留现场版本', file=__import__('sys').stderr)
            for row in got.get('capabilities',[]):
                if not row.get('ok'):raise ValueError(f'{provider} 注册失败 {row}')
        assets={}
        for key,kind,file,name in [('package','ScenePackage',pkg,'f501-studio'),(A,'TaskDefinition',pkg/'tasks'/A/'task.json','f501-ignite'),(B,'TaskDefinition',pkg/'tasks'/B/'task.json','f501-chair')]:
            reg=svc.register_asset(kind,file,name)
            assets[key]='artifact:'+reg['artifact_id']
        if (pkg.parent/'Flow15/flow15_check.npz').is_file():
            asset=svc.register_asset('F501Dynamics',pkg.parent,'flow15-contact')
            assets['dynamics']='artifact:'+asset['artifact_id']
        motion=pkg.parent/'F501/current/runs/wbrl/return_chair'
        if (motion/'verified.npz').is_file():
            assets['release']='artifact:'+svc.register_asset('F501Release',pkg.parent,'apollo-release')['artifact_id']
        chair_env=root/'engines/chair-317/bin/python'
        if (motion/'soft2400.npz').is_file() and chair_env.is_file():
            svc.set_runtime_env('f501-chair-317',chair_env,[str(HERE.parent)],note='F501 Apollo · MuJoCo 3.17.0 椅子二进制模型')
            assets['chair']='artifact:'+svc.register_asset('F501Chair',pkg.parent,'apollo-chair')['artifact_id']
        # Store the exact input IDs, never rely on the most recently moved named ref.
        cfg=dict(package=str(pkg),viewer=str(view),port=int(port),assets=assets,
                 seed_sha256=sha(pkg/'reference/robot_seed.npz'),scene_sha256=sha(pkg/'assets/scene.xml'))
        write(marker,cfg)
        return {'room':str(root),'assets':assets,'skills':len(svc.skills()),'roles':len(svc.team_roles()),'viewer':url()}
    finally:svc.close()


def stamp():
    return datetime.datetime.now().astimezone().isoformat(timespec='seconds')



def room_id():
    return hashlib.sha256(str(home()).encode()).hexdigest()[:20]
