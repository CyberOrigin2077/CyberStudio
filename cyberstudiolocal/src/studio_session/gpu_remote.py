"""Optional operator-controlled SSH transport for the existing, versioned T2a runner.
The model sees the local plan and validated metric summaries only. No passwords or host shell in MCP.
"""
from __future__ import annotations
import argparse
import base64
import contextlib
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shlex
import subprocess
import time
import zipfile

from . import env as E, gpu_job as J

PREFIX="cyberstudio studio gpu"
ACTIONS=('eval','train-base','train-contact','recheck')
STEPS=(('base','train-base'),('base_check','recheck'),('contact','train-contact'),('contact_check','recheck'))


class ConnectionInterrupted(ValueError):
    """No remote completion can be inferred. Preserve the job id for polling."""



def _profile_path():
    return E.home()/'training-host.json'


def _file(key):
    E.run_path(key)  # same strict id grammar as the local session viewer
    return E.home()/'remote-jobs'/(key+'.json')


def validate(host,root,work,python,gpu):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,80}',host):
        raise ValueError('只接受 SSH 主机别名，不填密码或密钥')
    if not re.fullmatch(r'0|[1-9][0-9]?',str(gpu)):
        raise ValueError('需要指定分配给你的一张卡')
    for p in (root,work,python):
        if not re.fullmatch(r'/[a-zA-Z0-9._/-]{1,250}',p) or '..' in p.split('/') or str(PurePosixPath(p))!=p:
            raise ValueError('请填训练机上完整的绝对路径，勿使用变量、空格、~ 或 ..')
    if PurePosixPath(work).is_relative_to(root):
        raise ValueError('作业目录与 Training 原材料目录必须分开')
    return dict(host=host,root=root,work=work,python=python,gpu=str(gpu))


def profile():
    if not _profile_path().is_file():
        raise ValueError('先运行 '+PREFIX+' configure')
    return validate(**E.read(_profile_path()))


def _digest(p):
    return hashlib.sha256(J._compact(p)).hexdigest()


def _package():
    runner=(Path(J.__file__).read_text(encoding='utf8').partition('# END_PORTABLE_RUNNER')[0]
            +'\nif __name__ == "__main__":\n    sys.exit(main())\n').encode()
    with zipfile.ZipFile(E.home()/'t2a.zip') as z:
        manifest=z.read('manifest.json')
        if z.read('run_t2a.py')!=runner:raise ValueError('运行器版本已变，请重新生成交接包')
    m=json.loads(manifest)
    if (m.get('bundle')!=J.BUNDLE or hashlib.sha256(runner).hexdigest()!=m.get('runner_sha256')
            or _digest(m['assets'])!=J.BUNDLE or m['training']!=J.TRAIN or m['evaluation']!=J.EVAL):
        raise ValueError('交接包校验失败')
    return runner,manifest


def plan(job='eval',check_only=True):
    if job not in ACTIONS:raise ValueError('未知 T2a 作业')
    runner,manifest=_package()
    m=json.loads(manifest)
    configured=_profile_path().is_file()
    if configured:profile()
    return dict(local_only=True,executed=False,server_checked=False,configured=configured,
                runner_sha256=m['runner_sha256'],assets=len(m['assets']),job=job,
                training=J.TRAIN if job in J.TRAINERS else None,
                evaluation=J.EVAL if job in ('eval','recheck') else None,
                limits=J.LIMIT,requires='Linux x86_64, Python 3.11, CUDA, Training 原包和作业目录',
                next=(PREFIX+' configure' if not configured else PREFIX+' check'),
                command=None if check_only else PREFIX+' start '+job+(' --parent <训练作业编号>' if job=='recheck' else '')+' --execute')


def _ssh(cfg,script):
    # No persistent control socket, first-use trust change, forwarded agent or interactive password.
    cmd=['ssh','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=12',
         '-o','ControlPath=none','-o','ForwardAgent=no','-o','ClearAllForwardings=yes','-T',cfg['host'],'bash','-s']
    r=subprocess.run(cmd,input='set -euo pipefail\numask 077\n'+script+'\n',
                     capture_output=True,text=True,timeout=180)
    if r.returncode:
        error = ConnectionInterrupted if r.returncode == 255 else ValueError
        raise error('SSH 或远程作业预检失败。'+r.stderr.strip()[-340:])
    return r.stdout.strip()


def _stage(cfg,key,extra=()):
    folder=cfg['work']+'/cyberstudio-'+key
    runner,manifest=_package()
    lines=[f"export CYBERSTUDIO_JOB_LOCKDIR={cfg['work']}",f"mkdir -- {folder}", f"cd -- {folder}",'mkdir scratch',
           'export TMPDIR="$PWD/scratch" TMP="$PWD/scratch" TEMP="$PWD/scratch" XDG_CACHE_HOME="$PWD/scratch"']
    for name,data in (('run_t2a.py',runner),('manifest.json',manifest),*extra):
        lines.append(f"printf %s {base64.b64encode(data).decode()} | base64 -d > {name}")
        lines.append(f"echo '{hashlib.sha256(data).hexdigest()}  {name}' | sha256sum --status -c -")
    return folder,'\n'.join(lines)+'\n'


def _read(key,cfg):
    rec=E.read(_file(key))
    if rec['id']!=key or rec['profile']!=_digest(cfg):raise ValueError('作业与当前服务器配置不一致')
    return rec


def submit(action,*,execute=False,parent=None,before_launch=None,expected_profile=None,max_seconds=None,round_spec=None):
    if action not in ('check',*ACTIONS):raise ValueError('未知操作')
    if (action=='check')==execute:raise ValueError('仅 start 指明 --execute 后才会启动 GPU 作业')
    if bool(parent)!=(action=='recheck' or (action in J.TRAINERS and round_spec is not None and round_spec['mode'] in ('resume','fork'))):raise ValueError('仅 recheck 需要 --parent 指向已完成的训练')
    cfg=profile()
    if expected_profile is not None and cfg != expected_profile:
        raise ValueError('服务器配置已变化，本次不提交')
    key=E.make_id()
    extra=()
    if round_spec is not None:
        from . import rl_round
        driver=Path(rl_round.__file__).read_bytes()
        extra=(('rl_round.py',driver),('spec.json',J._compact(round_spec)))
    folder,stage=_stage(cfg,key,extra)
    command=[cfg['python'],'-I','-B','rl_round.py' if extra else 'run_t2a.py']
    check=shlex.join(command+['check','--root',cfg['root']])
    if action=='check':
        # The staging directory contains only two known files and an empty scratch directory.
        result=_ssh(cfg,stage+check+'\nunlink run_t2a.py\nunlink manifest.json\nrmdir scratch\ncd ..\nrmdir '+folder)
        return json.loads(result.splitlines()[-1])
    args=command+[action,'--root',cfg['root'],'--out',folder+'/result','--gpu',cfg['gpu'],'--authorized','--execute']
    record=dict(id=key,job=action,profile=_digest(cfg),status='launch_requested',at=E.stamp())
    if extra:
        record.update(spec=round_spec,driver_sha256=hashlib.sha256(driver).hexdigest(),max_seconds=max_seconds)
    if parent:
        prev=_read(parent,cfg)
        if prev['status'] not in (('completed','partial') if extra else ('completed',)) or prev['job'] not in J.TRAINERS:
            raise ValueError('请先取回已完成的训练回执')
        args+=['--training-run',cfg['work']+'/cyberstudio-'+parent+'/result','--receipt-sha256',prev['receipt_sha256']]
        record.update(parent=parent,parent_receipt_sha256=prev['receipt_sha256'])
    if extra and (type(max_seconds) is not int or max_seconds<=0):
        raise ValueError('缺少授权时长')
    E.write(_file(key),record)
    if before_launch:before_launch(key)
    if max_seconds is None:
        print('本次作业编号',key,'。断线时用',PREFIX,'status',key,'查询，勿重复提交。',flush=True)
    # Run the pinned script as a background job. It independently checks the GPU and required versions.
    recovery=''
    if extra and action in J.TRAINERS:
        recovery='if [ "$rc" != 0 ] && [ -f result/started.json ]; then '+shlex.join(args+['--recover'])+'; fi\n'
    if max_seconds is not None:
        if not extra and max_seconds not in (1800,7200):raise ValueError('运行时限无效')
        args=['timeout','--kill-after=15s',str(max_seconds),*args]
    bootstrap=('set +e\nSECONDS=0\n'+shlex.join(args)+'\nrc=$?\necho "$SECONDS" > duration\n'+recovery+
               'printf "%s" "$rc" > exit.tmp\nmv exit.tmp exit.code\n')
    launch='nohup bash -c '+shlex.quote(bootstrap)+' </dev/null >runner.log 2>&1 &\necho "$!"'
    pid=_ssh(cfg,stage+launch)
    if not pid.isdecimal():raise ConnectionInterrupted('未确认启动，请按作业编号查询')
    return dict(id=key,submitted=True,completed=False,command=PREFIX+' status '+key)


def collect(key,*,expected_profile=None):
    cfg=profile()
    if expected_profile is not None and cfg!=expected_profile:
        raise ValueError('服务器选择已变化，停止取回')
    record=_read(key,cfg)
    folder=cfg['work']+'/cyberstudio-'+key
    duration='if [ -f duration ]; then echo DURATION "$(cat duration)"; fi' if record.get('spec') else ''
    text=_ssh(cfg,f'''cd -- {folder}
{duration}
if [ ! -f exit.code ]; then
  echo PROGRESS
  if [ -s result/fit/log.jsonl ]; then tail -n 2 result/fit/log.jsonl; fi
elif [ -s result/receipt.json ] && {{ [ "$(cat exit.code)" = "0" ] || grep -q '"status":"partial"' result/receipt.json; }}; then
  echo RECEIPT
  cat result/receipt.json
else
  printf 'FAILED %s ' "$(cat exit.code)"
  tail -c 460 runner.log
  if [ -f result/train.log ]; then tail -c 560 result/train.log; fi
  if [ -f result/trained.log ]; then tail -c 560 result/trained.log; fi
fi''')
    if record.get('spec') and text.startswith('DURATION '):
        header,_,text=text.partition('\n')
        record['seconds']=max(1,min(record['max_seconds'],int(header.split()[1])+1))
    if text.startswith('FAILED'):
        record['status']='failed'
        record['error']=re.sub(r'[^\x20-\x7e\u4e00-\u9fff]+',' ',text[7:])[-1024:]
        E.write(_file(key),record)
        raise ValueError('远端执行失败。'+text[7:])
    # The trainer creates log.jsonl before the first CUDA compilation. During
    # writes its final line can be incomplete. Never apply this tolerance to receipts.
    if text == 'PROGRESS' or text.startswith('PROGRESS\n'):
        for line in reversed(text.splitlines()[1:]):
            try:
                row=json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row,dict) and _counter(row.get('iteration')) is not None:
                return dict(id=key,status='running',iteration=row['iteration'],sim_steps=_counter(row.get('sim_steps')))
        return dict(id=key,status='running',iteration=None,sim_steps=None)
    is_receipt=text.startswith('RECEIPT\n') or text=='RECEIPT'
    if is_receipt:
        text=text.partition('\n')[2]
    doc=json.loads(text)
    if not is_receipt and isinstance(doc,dict) and 'schema' not in doc and ('iteration' in doc or not doc):
        return dict(id=key,status='尚未收到完成回执',iteration=doc.get('iteration'),sim_steps=doc.get('sim_steps'))
    runner,manifest=_package()
    digest=hashlib.sha256(text.encode()).hexdigest()
    adaptive=bool(record.get('spec') and record['job'] in J.TRAINERS)
    if (doc.get('schema')!=('T2aRound.v2' if adaptive else 'T2aJob.v1') or doc.get('bundle')!=J.BUNDLE
            or doc.get('status') not in (('completed','partial') if adaptive else ('completed',))
            or doc.get('runner_sha256')!=hashlib.sha256(runner).hexdigest() or doc.get('action')!=record['job']
            or not doc.get('environment',{}).get('cuda_verified') or doc.get('task_success') is not None
            or (record.get('receipt_sha256') and digest!=record['receipt_sha256'])):
        raise ValueError('远端回执未通过版本或状态检查')
    inputs=json.loads(manifest)['assets']
    hashes={k:inputs[str(p)] for k,p in J.WEIGHTS.items()}
    if doc.get('input_checkpoints')!=hashes:raise ValueError('初始权重摘要不匹配')
    if adaptive:
        from .adaptive import verified_training
        stats=verified_training(record,doc,inputs)
    elif record['job'] in J.TRAINERS:
        if doc.get('training')!=J.TRAIN or not re.fullmatch('[0-9a-f]{64}',doc.get('checkpoint_sha256','')):
            raise ValueError('训练方案不一致')
        stats=dict(checkpoint_sha256=doc['checkpoint_sha256'],steps=doc['logged_sim_steps'])
    else:
        if record['job']=='recheck':
            if record['parent_receipt_sha256']!=doc.get('parent_receipt_sha256'):raise ValueError('复验引用了不同训练')
            hashes={'trained':record['spec']['source_sha256'] if record.get('spec') else _read(record['parent'],cfg)['summary']['checkpoint_sha256']}
        from .rl_round import DEV
        protocol=DEV if record.get('spec',{}).get('mode')=='probe' else J.EVAL
        if doc.get('protocol')!=protocol or set(doc['metrics'])!=set(hashes):raise ValueError('评测方案不一致')
        stats={}
        for name,row in doc['metrics'].items():
            if row['checkpoint_sha256']!=hashes[name] or row['n']!=J.EVAL['episodes']:raise ValueError('复验权重或分母不一致')
            stats[name]={k:row[k] for k in ('n','completed','held','index_press_while_held','combined','original_success')}
            if any(type(v) is not int or not 0<=v<=J.EVAL['episodes'] for v in stats[name].values()):
                raise ValueError('无效评测计数')
            if not re.fullmatch('[a-f0-9]{64}',row.get('initial_sha256') or ''):
                raise ValueError('缺少初态摘要')
            ids=row.get('combined_ids',[])
            if not isinstance(ids,list) or any(type(x) is not int or x<0 or x>=row['n'] for x in ids) or len(ids)!=len(set(ids)) or len(ids)!=row['combined']:
                raise ValueError('联合通过回合编号不符')
            stats[name].update(initial_sha256=row['initial_sha256'],combined_ids=ids)
    record.update(receipt_sha256=digest,status=doc['status'],summary=stats,task_success=None)
    _file(key).with_suffix('.receipt.json').write_bytes(text.encode())
    E.write(_file(key),record)
    return {k:v for k,v in record.items() if k!='profile'}


def main(argv):
    parser=argparse.ArgumentParser(prog=PREFIX)
    sub=parser.add_subparsers(dest='cmd',required=True)
    conf=sub.add_parser('configure',help='本机保存 SSH 别名、路径与指定卡，不连接服务器')
    for name in ('host','root','work','python','gpu'):conf.add_argument('--'+name)
    sub.add_parser('check',help='只在指定主机校验训练机环境与原包，不启动训练')
    start=sub.add_parser('start',help='明确启动一项作业')
    start.add_argument('job',choices=ACTIONS)
    start.add_argument('--parent')
    start.add_argument('--execute',action='store_true')
    study=sub.add_parser('compare',help='同预算基线和接触训练，分别重评；仅 --execute 真的提交')
    study.add_argument('--execute',action='store_true')
    study.add_argument('--resume',metavar='ID')
    study.add_argument('--session',metavar='SESSION',help='已确认的服务器实验会话。同一命令重连时查询原作业。')
    sub.add_parser('results',help='查看已同步的最近对照统计')
    sub.add_parser('plan',help='离线查看接入状态')
    fetch=sub.add_parser('fetch',help='按回执校验并取回自己的权重、训练记录或复验轨迹')
    fetch.add_argument('key')
    fetch.add_argument('--checkpoint',type=int)
    status=sub.add_parser('status',help='同步一项作业的回执')
    status.add_argument('key')
    status.add_argument('--watch-session',help='只跟踪该会话已有的作业，回执到达后自动结束')
    args=parser.parse_args(argv)
    if args.cmd=='configure':
        labels=['已配置的 SSH 别名','远端 Training 原包绝对路径','远端已存在的作业目录','远端 Python 3.11 解释器','分配的 GPU 编号']
        cfg=validate(*(getattr(args,k) or input(title+' › ').strip()
                       for k,title in zip(('host','root','work','python','gpu'),labels)))
        E.write(_profile_path(),cfg)
        _profile_path().chmod(0o600)
        print('配置已保存，未联网。下一步运行 '+PREFIX+' check')
        return 0
    try:
        if args.cmd=='plan':result=plan()
        elif args.cmd=='compare':result=compare(args.execute,args.resume,session=args.session)
        elif args.cmd=='results':result=local_result()
        elif args.cmd=='check':result=submit('check')
        elif args.cmd=='fetch':
            from .adaptive import fetch
            result=fetch(args.key,args.checkpoint)
        elif args.cmd=='status':
            if args.watch_session:
                from .research_gpu import follow_existing
                follow_existing(args.watch_session,args.key)
                return 0
            result=collect(args.key)
        else:result=submit(args.job,execute=args.execute,parent=args.parent)
    except subprocess.TimeoutExpired:
        raise ValueError('SSH 超时，请查询作业状态而不要重复提交') from None
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result.get('ready',True) else 2


def local_result():
    path=E.home()/'rl-study'/'last.json'
    if not path.exists():
        return dict(status='no_results',executed=False,command=PREFIX+' compare --execute',limits=J.LIMIT)
    return E.read(path)


def contrast(a,b):
    if not a.get('initial_sha256') or a['initial_sha256']!=b.get('initial_sha256'):
        raise ValueError('初态不相同，拒绝作配对比较。两份原始回执均保留。')
    if a['n']!=b['n'] or b['n']!=32:raise ValueError('分母不同，拒绝比较')
    first,second=set(a['combined_ids']),set(b['combined_ids'])
    return dict(base=a,contact=b,n=32,delta_pp=(b['combined']-a['combined'])*100/32,
                rescued=sorted(second-first),regressed=sorted(first-second),task_success=None,
                metric='combined / 32',limits=J.LIMIT+' 单个训练种子，只比较整套接触奖励。')


def compare(execute=False,resume=None,session=None):
    if session is not None:
        return _compare_session(session, execute, resume)
    steps=list(STEPS)
    if not execute:
        return dict(executed=False,steps=steps,training=J.TRAIN,evaluation=J.EVAL,
                    command=PREFIX+' compare --execute',limits=J.LIMIT)
    cfg=profile()
    key=resume or E.make_id()
    E.run_path(key)
    root=E.home()/'rl-study'
    root.mkdir(exist_ok=True)
    state=root/(key+'.json')
    if resume:
        data=E.read(state)
        if data['profile']!=_digest(cfg):raise ValueError('服务器配置已更换')
    else:
        data=dict(id=key,profile=_digest(cfg),jobs={})
        E.write(state,data)
    print('对照实验',key,'。若终端退出，恢复命令为',PREFIX,'compare --resume',key,'--execute',flush=True)
    report={}
    with E.locked(root/key):
        data=E.read(state)
        for stage,action in steps:
            def record(job_id):
                data['jobs'][stage]=job_id
                E.write(state,data)
            if stage not in data['jobs']:
                print(stage,action,flush=True)
                parent=data['jobs'][stage.split('_')[0]] if action=='recheck' else None
                submit(action,execute=True,parent=parent,before_launch=record)
            job_id=data['jobs'][stage]
            previous=''
            while True:
                status=collect(job_id)
                if status['status']=='completed':
                    report[stage]=status['summary']
                    print(stage,'完成',json.dumps(status['summary'],ensure_ascii=False),flush=True)
                    break
                if str(status)!=previous:
                    print(stage,status,flush=True)
                    previous=str(status)
                time.sleep(15)
            if stage!=steps[-1][0]:time.sleep(2)
        result=dict(id=key,status='completed',jobs=data['jobs'],training_seed=J.TRAIN['seed'],
                    evaluation_seed=J.EVAL['seed'],evidence_kind='sim',at=E.stamp(),
                    **contrast(report['base_check']['trained'],report['contact_check']['trained']))
        E.write(root/(key+'.result.json'),result)
        E.write(root/'last.json',result)
        return result



def _selection(session, *, check_files=False):
    """Confirm the terminal's selection. Never derive a selection from last.json."""
    from . import selection
    selected = selection.read(session) if isinstance(session, str) else None
    if (not selected or selected.get("id") != session or selected.get("device") != "server"
            or selected.get("scope") != "gpu" or selected.get("scene") != "F501"
            or selected.get("task") != E.A or selected.get("host") not in ("Claude Code", "Codex")):
        raise ValueError("请在当前终端会话选择服务器和 T2a 任务")
    selection.validate(selected)
    cfg = profile()
    if (selected.get("profile_digest") != _digest(cfg) or selected.get("server") != cfg["host"]
            or selected.get("gpu") != cfg["gpu"]):
        raise ValueError("服务器或 GPU 与终端选择不符，请重新选择")
    for name, path in (("scene_sha256", "assets/scene.xml"), ("seed_sha256", "reference/robot_seed.npz")):
        value = selected.get(name)
        if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
            raise ValueError("工作台缺少已确认的场景或机器人参考摘要")
        if check_files and value != E.sha(E.package() / path):
            raise ValueError("场景或机器人参考已变化，请核实材料后重新选择")
    # Only the immutable parts are bound. The workbench is free to update display state.
    fingerprint = _digest({k: selected[k] for k in (
        "id", "host", "device", "scope", "task", "server", "gpu", "robot", "hand",
        "scene", "assets", "profile_digest", "scene_sha256", "seed_sha256")})
    return cfg, fingerprint


def _queue(session):
    # Validate again at the file boundary: this function never accepts a path.
    from .selection import SESSION
    if not isinstance(session, str) or not SESSION.fullmatch(session):
        raise ValueError("无效的工作台会话")
    return E.home() / "rl-study" / "by-session" / (session + ".json")


@contextlib.contextmanager
def _exclusive(path):
    import fcntl
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with path.with_suffix(".lock").open("a") as f:
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("本会话已有终端在跟进 GPU 对照，请在工作台查看进度，不要重复提交") from None
        yield


def _attached(path):
    """A hard-killed terminal leaves a running file but loses its local lease."""
    import fcntl
    try:
        with path.with_suffix(".lock").open("r") as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except FileNotFoundError:
        pass
    return False


def _binding(state, session, cfg, fingerprint):
    if (state.get("session") != session or state.get("profile") != _digest(cfg)
            or state.get("selection") != fingerprint or state.get("bundle") != J.BUNDLE):
        raise ValueError("该实验与当前会话、配置或素材版本不匹配")
    E.run_path(state["id"])
    if state.get("status") == "completed":
        result = state["result"]
        if (result.get("id") != state["id"] or result.get("jobs") != state["jobs"]
                or set(state["jobs"]) != set(dict(STEPS))):
            raise ValueError("结果编号或作业清单与本会话不匹配")


def _counter(value):
    return value if type(value) is int and value >= 0 else None


def session_study(session):
    """Read the local snapshot without any network call or credential/path output."""
    if not session:
        return None
    try:
        path = _queue(session)
        if not path.is_file():
            return None
        cfg, fingerprint = _selection(session, check_files=True)
        state = E.read(path)
        _binding(state, session, cfg, fingerprint)
        status = state["status"]
        if status not in ("running", "completed", "failed", "interrupted") or state["stage"] not in dict(STEPS):
            return None
        if status == "running" and not _attached(path):
            status = "interrupted"
        public = dict(id=state["id"], stage=state["stage"], status=status,
                      iteration=_counter(state.get("iteration")), sim_steps=_counter(state.get("sim_steps")))
        if status == "completed":
            pair = state["result"]
            result = {}
            for arm in ("base", "contact"):
                n, hits = _counter(pair[arm]["n"]), _counter(pair[arm]["combined"])
                if n != J.EVAL["episodes"] or hits is None or hits > n:
                    return None
                result[arm] = dict(n=n, combined=hits)
            result["delta_pp"] = (result["contact"]["combined"] - result["base"]["combined"]) * 100 / n
            public["result"] = result
        return public
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def _preflight(cfg):
    """Run the distinct read-only remote check. The actual job also checks the GPU."""
    report = submit("check", expected_profile=cfg)
    expected_assets = len(json.loads(_package()[1])["assets"])
    if (report.get("status") != "dry_run" or report.get("action") != "check"
            or report.get("executed") is not False or report.get("ready") is not True
            or report.get("blockers") or report.get("bundle") != J.BUNDLE
            or report.get("assets") != expected_assets):
        raise ValueError("服务器预检未通过，未启动新作业。请先用 " + PREFIX + " check 核对材料和环境。")


def _compare_session(session, execute, resume):
    cfg, fingerprint = _selection(session, check_files=execute)
    from . import selection
    if selection.read(session).get('recipe'):
        raise ValueError('自主研究会话有独立任务预算，不能附加固定对照。')
    path = _queue(session)
    command = f"{PREFIX} compare --session {session} --execute"
    if not execute:
        return dict(executed=False, steps=list(STEPS), training=J.TRAIN, evaluation=J.EVAL,
                    command=command, limits=J.LIMIT, study=session_study(session))
    if execute is not True:
        raise ValueError("必须由用户明确指定 --execute")
    with _exclusive(path):
        if path.exists():
            state = E.read(path)
            _binding(state, session, cfg, fingerprint)
            if resume is not None and state["id"] != resume:
                raise ValueError("恢复编号与本会话不匹配")
            if state["status"] == "completed":
                return state["result"]
        else:
            if resume is not None:
                raise ValueError("本会话没有该对照记录，不能导入其他会话")
            state = dict(id=E.make_id(), session=session, profile=_digest(cfg), selection=fingerprint,
                         bundle=J.BUNDLE, jobs={}, stage="base", created=E.stamp())
        def save(**changes):
            state.update(changes, at=E.stamp())
            E.write(path, state)

        def confirm():
            current, selected = _selection(session, check_files=True)
            _binding(state, session, current, selected)
            try:
                runner, _ = _package()
            except (zipfile.BadZipFile, OSError, KeyError) as exc:
                raise ValueError("本机 T2a 交接包缺失或内容损坏，请重新配置。") from exc
            signature = hashlib.sha256(runner).hexdigest()
            if state.setdefault("runner_sha256", signature) != signature:
                raise ValueError("作业运行器已更新，不能用不同版本接续旧实验")

        save(status="running")
        print("本会话对照", state["id"], "。中断后仍用", command, flush=True)
        try:
            confirm()
            # A resumed command polls its outstanding job before preparing new work.
            # A check is required once per invocation that launches any new stage.
            checked = False
            report = {}
            for index, (stage, action) in enumerate(STEPS):
                if state["stage"] != stage and stage not in state["jobs"]:
                    save(stage=stage, iteration=None, sim_steps=None)
                if stage not in state["jobs"]:
                    if not checked:
                        confirm()
                        _preflight(cfg)
                        checked = True
                    confirm()
                    parent = state["jobs"][stage.split("_")[0]] if action == "recheck" else None

                    def reserve(key):
                        # Persist the binding before the SSH call. An ambiguous launch is
                        # queried by id on retry, never replaced by a new training run.
                        record = _read(key, cfg)
                        record.update(study=state["id"], session=session, stage=stage)
                        E.write(_file(key), record)
                        state["jobs"][stage] = key
                        save(stage=stage, iteration=None, sim_steps=None)

                    submit(action, execute=True, parent=parent, before_launch=reserve, expected_profile=cfg)
                key = state["jobs"][stage]
                record = _read(key, cfg)
                if (record.get("session") != session or record.get("study") != state["id"]
                        or record.get("stage") != stage or record.get("job") != action):
                    raise ValueError("作业与当前对照记录不符")
                if record["status"] == "failed":
                    raise ValueError("远端作业已失败。保留本轮证据，请检查失败原因再开新会话。")
                while record["status"] != "completed":
                    current, selected = _selection(session)
                    _binding(state, session, current, selected)
                    status = collect(key)
                    if status["status"] == "completed":
                        record = status
                        break
                    progress = (_counter(status.get("iteration")), _counter(status.get("sim_steps")))
                    if progress != (state.get("iteration"), state.get("sim_steps")):
                        save(stage=stage, iteration=progress[0], sim_steps=progress[1])
                        print(stage, "iteration", progress[0], "sim_steps", progress[1], flush=True)
                    time.sleep(15)
                report[stage] = record["summary"]
                if index + 1 < len(STEPS) and STEPS[index + 1][0] not in state["jobs"]:
                    time.sleep(2)
            confirm()
            result = dict(id=state["id"], status="completed", jobs=state["jobs"],
                          training_seed=J.TRAIN["seed"], evaluation_seed=J.EVAL["seed"],
                          evidence_kind="sim", at=E.stamp(),
                          **contrast(report["base_check"]["trained"], report["contact_check"]["trained"]))
            save(stage="contact_check", status="completed", result=result, iteration=None, sim_steps=None)
            return result
        except BaseException as exc:
            interrupted = isinstance(exc, (KeyboardInterrupt, SystemExit, ConnectionInterrupted,
                                           subprocess.TimeoutExpired, TimeoutError, ConnectionError, json.JSONDecodeError))
            save(status="interrupted" if interrupted else "failed")
            raise
