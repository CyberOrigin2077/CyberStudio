"""Project-scoped transport to the user's training server. Only pinned adapters and typed numerical inputs cross SSH.

SSH reuses one master connection (ControlMaster, same socket pattern as the platform's jobs.Remote) and retries
connection-level failures, so every remote script here is written to be safe to run twice: staging goes to a
temporary directory that is renamed into place, and a job is launched only by whoever creates ``launched``.
"""
from __future__ import annotations
import base64
import hashlib
import json
from pathlib import Path
import shlex
import subprocess
import time

from . import env as E, gpu_remote as G
from .gpu_job import _compact
from .fresh_assets import verify

from .lab_contract import FILES as MODULES
# Fetched files and the receipt field holding each digest. train_log.jsonl is checked by its first
# ``train_log_rows`` lines, because a timed-out trainer may append one row after its last receipt.
ARTIFACTS={"policy.pt":"policy_sha","initial.npz":"initial_sha","replay.npz":"replay_sha",
           "nominal.npz":"nominal_sha","train_log.jsonl":"train_log_sha"}
REQUIREMENTS=("stable-baselines3==2.7.1 gymnasium==1.2.2 cloudpickle==3.1.2 Farama-Notifications==0.0.4 "
              "matplotlib==3.10.7 contourpy==1.3.3 cycler==0.12.1 fonttools==4.60.1 kiwisolver==1.4.9 pyparsing==3.2.5")
SSH_OPTS=["-o","BatchMode=yes","-o","StrictHostKeyChecking=yes","-o","ConnectTimeout=15",
          "-o","ServerAliveInterval=30","-o","ServerAliveCountMax=4",
          "-o","ControlMaster=auto","-o","ControlPath=~/.ssh/cyber-%C","-o","ControlPersist=300",
          "-o","ForwardAgent=no","-o","ClearAllForwardings=yes"]
SSH=["ssh","-T",*SSH_OPTS]
RETRIES,RETRY_WAIT=5,3.
RSYNC_TRANSIENT=(10,12,30,35,255)
DATA_SUFFIX=(".json",".npz",".npy",".csv",".txt",".yaml",".yml")


def _retry(cmd,transient=(255,),**kw):
    """Run a local ssh/rsync command; retry only connection-level failures and timeouts."""
    for attempt in range(RETRIES):
        try:
            r=subprocess.run(cmd,**kw)
        except subprocess.TimeoutExpired:
            if attempt==RETRIES-1:raise
        else:
            if r.returncode not in transient or attempt==RETRIES-1:return r
        time.sleep(RETRY_WAIT*(attempt+1))


def _ssh(cfg,script,timeout=180):
    r=_retry(SSH+[cfg["host"],"bash","-s"],input="set -euo pipefail\numask 077\n"+script+"\n",
             capture_output=True,text=True,timeout=timeout)
    if r.returncode:
        error=G.ConnectionInterrupted if r.returncode==255 else ValueError
        raise error("SSH 或远程作业预检失败。"+r.stderr.strip()[-340:])
    return r.stdout.strip()


def runtime(cfg):
    return str(Path(cfg["work"]).parent/"openlab-v1")


def provision(kit,cfg):
    meta=verify(kit)
    base=runtime(cfg)
    target=base+"/inputs-"+meta["digest"][:12]
    env=f'export TMPDIR={base}/tmp TEMP={base}/tmp TMP={base}/tmp XDG_CACHE_HOME={base}/tmp PIP_CACHE_DIR={base}/tmp/pip MPLCONFIGDIR={base}/tmp/mpl CUDA_VISIBLE_DEVICES=""'
    _ssh(cfg,f"""mkdir -p -- {base}/tmp {target} {cfg['work']}
{env}
if [ ! -f {base}/deps/stable_baselines3/__init__.py ]; then
 {cfg['python']} -I -B -m pip install --disable-pip-version-check --only-binary=:all: --no-compile --target {base}/deps --no-deps {REQUIREMENTS}
fi
{cfg['python']} -I -B -c 'import sys;sys.path.insert(0,"{base}/deps");import stable_baselines3 as s,gymnasium,mujoco,torch;assert s.__version__=="2.7.1" and mujoco.__version__=="3.17.0"'
""",timeout=900)
    names=sorted(meta["files"])+["kit.json"]
    r=_retry(["rsync","-rztc","--partial","--timeout=120","--files-from=-","-e",shlex.join(SSH),str(kit)+"/",cfg["host"]+":"+target+"/"],
             transient=RSYNC_TRANSIENT,input=("\n".join(names)+"\n").encode(),capture_output=True,timeout=1800)
    if r.returncode:raise ValueError("素材同步失败。"+r.stderr.decode(errors="replace").strip()[-340:])
    return target


def directory(cfg,sid,jid):
    from .selection import SESSION
    if not SESSION.fullmatch(sid):raise ValueError("无效的会话")
    E.run_path(jid)
    return cfg["work"]+"/fresh-"+sid+"/"+jid


def safe_name(name):
    import re
    return bool(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*[.]py",name))


def safe_file(name):
    """Controller sources plus the parameter / config files they read, all flat in experiments/."""
    import re
    return safe_name(name) or bool(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,80}",name)
                                    and name.endswith(DATA_SUFFIX) and ".." not in name)


def launch_script(cfg,doc,seconds,files):
    """Idempotent: stage in a temporary directory, rename into place, launch once via ``mkdir launched``."""
    jid=doc["id"]
    where=directory(cfg,doc["session"],jid)
    parent=str(Path(where).parent)
    base=runtime(cfg)
    wait=int((doc.get("gpu") or {}).get("wait") or 0)
    cmd=shlex.join([cfg['python'],'-I','-B','lab_worker.py',base+"/inputs-"+doc["kit"][:12],base+"/deps",str(int(seconds))])
    stage=[]
    for name,data in files.items():
        stage.extend([f"printf %s {base64.b64encode(data).decode()} | base64 -d > {name}",
                      f"echo '{hashlib.sha256(data).hexdigest()}  {name}' | sha256sum --status -c -"])
    # The outer guard also covers a bounded wait for an idle GPU; the worker limits its own run time.
    body=f"""set +e
echo $$ > controller.pid
SECONDS=0
timeout --kill-after=10s {int(seconds)+wait} {cmd} &
child=$!
echo "$child" > timeout.pid
wait "$child"
rc=$?
echo "$SECONDS" > duration
echo "$rc" > exit.tmp
mv exit.tmp exit.code
"""
    job_sha=hashlib.sha256(files["job.json"]).hexdigest()
    return f"""mkdir -p -- {parent}
find {parent} -maxdepth 1 -name '.stage-*' -mmin +30 -exec rm -rf -- {{}} + 2>/dev/null || true
if [ ! -d {where} ]; then
 S=$(mktemp -d {parent}/.stage-XXXXXX)
 cd -- "$S"
 mkdir tmp{' experiments' if any(n.startswith('experiments/') for n in files) else ''}
 {chr(10).join(' '+x for x in stage).strip()}
 cd -- {parent}
 mv -T -- "$S" {where} 2>/dev/null || rm -rf -- "$S"
fi
cd -- {where}
echo '{job_sha}  job.json' | sha256sum --status -c - || {{ echo MISMATCH; exit 3; }}
if [ -e controller.pid ]; then
 echo ALREADY
elif mkdir launched 2>/dev/null; then
 export HOME="$PWD/tmp" TMPDIR="$PWD/tmp" TMP="$PWD/tmp" TEMP="$PWD/tmp" XDG_CACHE_HOME="$PWD/tmp" MPLCONFIGDIR="$PWD/tmp" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 CUDA_VISIBLE_DEVICES=""
 nohup bash -c {shlex.quote(body)} </dev/null >runner.log 2>&1 &
 echo "STARTED $!"
else
 echo ALREADY
fi"""


def submit(cfg,doc,seconds):
    files={n:(E.HERE/n).read_bytes() for n in MODULES}
    if {n:hashlib.sha256(x).hexdigest() for n,x in files.items()}!=doc["code"]:
        raise ValueError("运行器在提交过程中有变化，未发送")
    controller=doc.get("controller_files",{})
    if controller:
        stage=E.home()/"code"/doc["id"]
        for name,digest in controller.items():
            if not safe_file(name):raise ValueError("无效的控制器或参数文件名 "+name)
            buf=(stage/name).read_bytes()
            if hashlib.sha256(buf).hexdigest()!=digest:raise ValueError("控制器快照发生变化")
            files["experiments/"+name]=buf
    files["job.json"]=_compact(doc)
    ack=_ssh(cfg,launch_script(cfg,doc,seconds,files),timeout=300)
    last=ack.splitlines()[-1] if ack else ""
    if last=="MISMATCH" or not (last=="ALREADY" or last.startswith("STARTED ")):
        raise G.ConnectionInterrupted("启动确认中断 "+last[-80:])
    return last.split()[0]


def cancel(cfg,sid,key):
    folder=directory(cfg,sid,key)
    return _ssh(cfg,f"""cd -- {folder}
if [ ! -e exit.code ] && [ -s timeout.pid ]; then
 p=$(cat timeout.pid)
 [[ "$p" =~ ^[0-9]+$ ]]
 if [ -d /proc/$p ] && [ "$(readlink /proc/$p/cwd)" = "$PWD" ] && [ "$(cat /proc/$p/comm)" = timeout ]; then kill -TERM "$p"; fi
fi""")


def poll(cfg,sid,key,*,request=None,seconds=None):
    folder=directory(cfg,sid,key)
    data=_ssh(cfg,f"""if [ ! -d {folder} ]; then echo UNCLAIMED; exit 0; fi
cd -- {folder}
if [ ! -d launched ] && [ ! -e controller.pid ]; then echo UNLAUNCHED; exit 0; fi
if [ -e exit.code ]; then
 echo EXIT "$(cat exit.code)" "$(cat duration)" "$(cat queued 2>/dev/null || echo 0)"
 if [ -s receipt.json ]; then cat receipt.json; else tail -c 1500 runner.log; fi
else
 echo WAIT
 tail -c 450 runner.log
fi""")
    header,_,content=data.partition("\n")
    if header in ("UNCLAIMED","UNLAUNCHED"):
        # Re-send only the original reservation. Staging and launch are idempotent on the server.
        if not request or request["id"]!=key or request["session"]!=sid or not seconds:
            raise ValueError("训练机没有该作业目录" if header=="UNCLAIMED" else "训练机上的作业未启动")
        submit(cfg,request,seconds)
        return {"status":"running","confirmed":True}
    if header=="WAIT":
        for row in reversed(content.splitlines()):
            if row.startswith('{"waiting_gpu"'):return {"status":"running","confirmed":True,"waiting_gpu":True}
            if row.startswith('{"steps":'):
                try:return {"status":"running","confirmed":True,"steps":int(json.loads(row)["steps"])}
                except (KeyError,TypeError,ValueError):continue
        return {"status":"running","confirmed":True}
    marker,code,elapsed,*rest=header.split()
    if marker!="EXIT":raise ValueError("未找到退出回执")
    queued=int(rest[0]) if rest and rest[0].isdigit() else 0
    # Waiting for an idle GPU is not charged to the research budget.
    base=dict(exit=int(code),seconds=max(1,int(elapsed)+1-queued),queued_seconds=queued)
    if not content.startswith("{") or not content.endswith("}"):
        if base["exit"]==0:raise ValueError("成功退出但未取得回执")
        return dict(base,status="failed",error=content[-700:])
    rec=json.loads(content)
    if rec["id"]!=key or rec["session"]!=sid:raise ValueError("远程项目身份不一致")
    if rec["status"]=="partial" and not base["exit"]:raise ValueError("检查点缺少最终回执")
    if rec["status"]=="completed" and base["exit"]:raise ValueError("退出码与完成回执不一致")
    return dict(base,status=rec["status"],receipt=rec)


def _cat(cfg,path,out):
    with out.open("wb") as f:
        r=_retry(SSH+[cfg["host"],"cat -- "+shlex.quote(path)],stdout=f,stdin=subprocess.DEVNULL,
                 stderr=subprocess.PIPE,timeout=300)
        if r.returncode:
            raise (G.ConnectionInterrupted if r.returncode==255 else ValueError)("取回失败 "+Path(path).name)


def prefix_lines(data,rows):
    """The first ``rows`` complete lines, as bytes."""
    complete=data.split(b"\n")[:-1]
    if not 0<=rows<=len(complete):raise ValueError("训练记录行数少于回执")
    return b"".join(x+b"\n" for x in complete[:rows])


def fetch(cfg,sid,key,receipt,folder):
    source=directory(cfg,sid,key)
    folder.mkdir(exist_ok=True,parents=True)
    for n,field in ARTIFACTS.items():
        if field not in receipt or n=="policy.pt" and receipt["action"]!="train":continue
        dest=folder/n
        if dest.exists() and E.sha(dest)==receipt[field]:continue
        p=folder/(n+".tmp")
        try:
            _cat(cfg,source+"/"+n,p)
            if n=="train_log.jsonl":
                p.write_bytes(prefix_lines(p.read_bytes(),int(receipt.get("train_log_rows",0))))
            if E.sha(p)!=receipt[field]:raise ValueError(n+" 文件与回执不一致")
            p.replace(dest)
        finally:p.unlink(missing_ok=True)
    E.write(folder/"receipt.json",receipt)


def provision_controller(cfg):
    base=runtime(cfg)
    command=f'cd {base} && umask 077 && export TMPDIR="$PWD/tmp" TEMP="$PWD/tmp" TMP="$PWD/tmp" XDG_CACHE_HOME="$PWD/tmp" PIP_CACHE_DIR="$PWD/tmp/pip" OPENBLAS_NUM_THREADS=1 && {cfg["python"]} -I -B - "$PWD"'
    r=_retry(SSH+[cfg["host"],command],input=(E.HERE/"controller_runtime.py").read_bytes(),timeout=900)
    if r.returncode:raise ValueError("控制器运行环境配置失败，退出码 "+str(r.returncode))
