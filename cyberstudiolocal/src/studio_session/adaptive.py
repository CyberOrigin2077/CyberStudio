"""T2a research sessions. A signed-off wall-time grant, a lineage of native checkpoints,
and an independent final review. No model calls or GPU jobs when reading a plan."""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess

from . import env as E, gpu_job as J, gpu_remote as remote, rl_round as R, work as W

BUSY = {"reserved", "running", "interrupted"}
TRAIN = set(J.TRAINERS)


def verified_training(record, doc, inputs):
    spec = record["spec"]
    step, name = doc["checkpoint_iteration"], doc["checkpoint_file"]
    partial = doc["status"] == "partial"
    if (doc["driver_sha256"] != record["driver_sha256"] or doc["spec"] != spec
            or doc.get("parent_receipt_sha256") != record.get("parent_receipt_sha256")
            or type(step) is not int or not spec["start"] < step <= spec["target"]
            or (not partial and (step != spec["target"] or name != "model_final.pt"))
            or type(doc["logged_sim_steps"]) is not int or doc["logged_sim_steps"] < 1
            or doc["policy_updated"] != (step > R.options(spec)["wm_only_iters"])
            or (not spec["edits"] and doc["reference_sha256"] != inputs[str(J.REF)])):
        raise ValueError("训练时钟、策略更新、来源或参考不匹配")
    for file, item in doc["checkpoints"].items():
        n = item["iteration"]
        if (type(n) is not int or not spec["start"] < n <= step
                or file not in (f"model_{n}.pt", "model_final.pt")
                or not re.fullmatch("[a-f0-9]{64}", item["sha256"])):
            raise ValueError("检查点索引无效")
    if (doc["checkpoints"][name] != dict(iteration=step, sha256=doc["checkpoint_sha256"])
            or not all(re.fullmatch("[a-f0-9]{64}",doc[k]) for k in ("reference_sha256","log_sha256"))):
        raise ValueError("策略或日志摘要缺失")
    return {k:doc[k] for k in ("checkpoint_sha256","checkpoint_file","checkpoint_iteration",
            "checkpoints","policy_updated","log_sha256","reference_sha256","trend")} | dict(steps=doc["logged_sim_steps"])


def checkpoint(rec, number=None):
    if rec["status"] not in ("completed","partial") or rec["job"] not in TRAIN:
        raise ValueError("请选择有回执的训练")
    s = rec["summary"]
    if "checkpoints" not in s:
        if number not in (None,J.TRAIN["iterations"]):
            raise ValueError("旧作业仅保存了第 500 轮")
        return "model_500.pt", J.TRAIN["iterations"], s["checkpoint_sha256"]
    name = s["checkpoint_file"] if number in (None,s["checkpoint_iteration"]) else f"model_{number}.pt"
    item = s["checkpoints"].get(name)
    if not item or not re.fullmatch(r"model_(?:[0-9]+|final)\.pt",name):
        raise ValueError("没有该轮的原生检查点")
    return name, item["iteration"], item["sha256"]


def source(key, cfg):
    rec = remote._read(key,cfg)
    receipt = remote._file(key).with_suffix(".receipt.json")
    if not rec.get("session") or not rec.get("project") or E.sha(receipt) != rec.get("receipt_sha256"):
        raise ValueError("找不到已核验的用户训练回执")
    checkpoint(rec)
    return rec


def previous(cfg):
    """Only offer finished, locally verified user training jobs on this same profile."""
    result = []
    for path in sorted((E.home()/"remote-jobs").glob("*.json"), reverse=True):
        if "." in path.stem:
            continue
        try:
            rec = source(path.stem,cfg)
            result.append((path.stem,rec["job"],checkpoint(rec)[1]))
        except (OSError,KeyError,TypeError,ValueError):
            continue
    return result


def plan(setup):
    return dict(executed=False,actions=["eval",*J.TRAINERS,"probe","recheck"],training=R.DEFAULTS,
                initial="model_5500",evaluation=J.EVAL,development=R.DEV,limits=J.LIMIT,
                grant_seconds=setup["gpu_seconds"],imported=setup.get("imported"),
                usage="iterations 是新增轮数。resume 用同一配置和参考恢复网络及优化器，不含回放池或随机数状态。"
                      "fork 从指定权重热启动新试验。reference 可检查 edits，inspect 读取作业诊断。"
                      "probe 用开发初态。recheck 先冻结所选策略，完成后不能再训练。")


def reference(edits,sample=None):
    """Preview actual target windows locally, without sending material to the model."""
    import numpy as np
    import mujoco as mj
    root = E.package().parent
    manifest = json.loads(remote._package()[1])
    for p in (J.REF,J.SCENE,Path("F501/source/tactile/apollo.npz")):
        if E.sha(root/p) != manifest["assets"][str(p)]:
            raise ValueError("参考、手部参数或场景和训练机清单不一致")
    with np.load(root/J.REF, allow_pickle=False) as f:
        original = dict(f)
    z = R.edit_reference(root,edits) if edits else original
    phases = z["phase"]
    cuts = [0,*list(np.flatnonzero(phases[1:]!=phases[:-1])+1),len(phases)]
    m = mj.MjModel.from_xml_path(str(root/J.SCENE))
    joints = {f"L_J{i}":m.joint(f"L_J{i}").range.tolist() for i in range(23)}
    delta = np.linalg.norm(z["pad_loc"]-original["pad_loc"],axis=-1)
    position={}
    if sample is not None:
        position=dict(sample=sample,source_frame=float(z["frames"][sample]),phase=str(z["phase"][sample]),
                      joint_rad={name:round(float(z["guide"][sample,int(m.joint(name).qposadr[0])]),6) for name in joints},
                      fingertips_in_object_mm=(z["pad_loc"][sample,:5,:]*1000).round(3).tolist())
    return dict(position=position,source=str(J.REF),source_sha256=manifest["assets"][str(J.REF)],joint_limits_rad=joints,
                phase_windows=[(str(phases[a]),int(a),int(b)-1) for a,b in zip(cuts,cuts[1:])],
                clock="0–422 为 50Hz 采样索引，非原视频帧。窗口 start < peak < end，余弦渐变。",
                changed_samples=int(np.any(z["guide"]!=original["guide"],axis=1).sum()),
                peak_pad_displacement_mm=round(float(delta.max()*1000),5),edits=edits,
                limits="只做原模型运动学检查，需训练和动力学验证。")


def remaining(gpu):
    """Unspent seconds of a T2a grant, which only platform jobs draw on. Fresh research sessions also have ./remote
    runs and terminal extensions: they use the session ledger, lab_remote.ledger (lab_tools.ledger)."""
    from .lab_remote import held
    return max(0,gpu["budget"]["seconds"] - held(gpu["jobs"]))


def new_spec(s,cfg,a):
    jobs = s["gpu"]["jobs"]
    if any(j["action"]=="recheck" and j["status"]=="completed" for j in jobs):
        raise ValueError("本次正式复验已封存，请进入独立审核。")
    fit = a.job in TRAIN
    key = a.parent_job_id
    imported=s["gpu"].get("imported")
    if fit and imported and not any(j["action"] in TRAIN and j["status"] in ("completed","partial") for j in jobs):
        if key!=imported["id"]:
            raise ValueError("首项训练应从用户指定的父策略接续，请传 parent_job_id="+imported["id"])
    mode = (a.mode or ("resume" if key else "initial")) if fit else a.job
    if not fit and any(x is not None for x in (a.iterations,a.mode,a.options,a.edits)):
        raise ValueError("评测不可修改训练参数")
    if (mode in ("probe","recheck","resume","fork")) != bool(key) or (a.checkpoint and not key):
        raise ValueError("续训、分支、开发诊断或复验必须指定 parent_job_id")
    spec = dict(mode=mode)
    prior = {}
    start = 0
    if key:
        item = next((j for j in jobs if j["id"]==key),None)
        imported = s["gpu"].get("imported") or {}
        if not item and (key != imported.get("id") or mode not in ("resume","fork")):
            raise ValueError("只能读取当前项目或在终端明确选中的父策略")
        rec = source(key,cfg)
        if rec["receipt_sha256"] != (item or imported)["receipt_sha256"]:
            raise ValueError("策略与选定回执不符")
        name, at, sha = checkpoint(rec,a.checkpoint)
        spec.update(source_file=name,source_sha256=sha,source_iteration=at)
        prior = rec.get("spec",{})
        if mode=="resume":
            if rec["job"] != a.job:
                raise ValueError("更换训练器请用 fork")
            start = at
        if not fit and at <= prior.get("options",R.DEFAULTS)["wm_only_iters"]:
            raise ValueError("仅完成世界模型更新，不能作为本次策略提交")
    if fit:
        if not a.iterations:
            raise ValueError("请根据现有证据与授权时间决定新增 iterations")
        original = prior.get("options",R.DEFAULTS)
        edits = prior.get("edits",[]) if a.edits is None else [e.model_dump() for e in a.edits]
        spec.update(start=start,target=start+a.iterations,edits=edits,options=original | (a.options or {}))
        if mode=="resume" and (edits!=prior.get("edits",[]) or any(spec["options"][k]!=original[k] for k in original if k!="save_interval")):
            raise ValueError("原生续训保留原优化器与配置。如需新参考或新参数请显式 fork")
        R.options(spec)
        if edits:
            reference(edits)
    return spec


def allocate(s,doc,parent):
    """Expire completed direct GPU leases using the team's existing replacement protocol.
    The independent project ledger keeps actual spend even after replacement.
    """
    if parent != s["root"]["instance_id"]:
        return
    closed={r["delegation_id"] for r in s["reports"].values()}
    replaced={d for j in s["delegations"].values() for d in j.get("replaces",[])}
    for j in s["gpu"]["jobs"]:
        did=j["delegation"]
        if did in closed and did not in replaced and j["status"] not in BUSY and j.get("direct"):
            if did not in doc.setdefault("replaces",[]):
                doc["replaces"].append(did)


def submit(svc,s,cfg,a):
    if not (a.job and a.delegation_id and a.reason):
        raise ValueError("缺少 job、delegation_id 或 reason")
    gpu=s["gpu"]
    jobs=gpu["jobs"]
    signature=remote._digest(a.model_dump())
    for j in jobs:
        if j["request"]==signature:
            return dict(job_id=j["id"],**j)
        if j["delegation"]==a.delegation_id:
            raise ValueError("一份委派对应一次实验。请先回报，再按证据新委派。")
    if any(j["status"] in BUSY for j in jobs):
        raise ValueError("已预留一个在途作业，请先按编号查询")
    doc=W.can_run(svc,s,a.delegation_id,"run.gpu")
    role="cyber-mimic" if a.job in TRAIN else "physics-eval"
    if doc["role"]!=role:
        raise ValueError("此作业需委派 "+role)
    limit=min(remaining(gpu),int((doc["budget"].get("gpu_hours") or 0)*3600))
    seconds=a.seconds or limit
    if not 0<seconds<=limit:
        raise ValueError(f"项目或委派可用 {limit} 秒，请核对剩余授权")
    spec=new_spec(s,cfg,a)
    direct=svc.store.q1("SELECT from_instance FROM team_delegations WHERE delegation_id=?",(a.delegation_id,))["from_instance"]==s["root"]["instance_id"]
    job=dict(role=role,action=a.job,status="reserved",reason=a.reason,delegation=a.delegation_id,
             request=signature,direct=direct,spec=spec,iteration=None,sim_steps=None,reserved_seconds=seconds,
             parent=a.parent_job_id)
    remote._preflight(cfg)

    def reserve(key):
        job["id"]=key
        raw=remote._read(key,cfg)
        raw.update(session=s["host_session"],project=s["project_id"])
        E.write(remote._file(key),raw)
        jobs.append(job)
        gpu["available_seconds"]=remaining(gpu)
        W.event(s,role,"提交 GPU 作业 · "+a.job,a.reason,phase="train" if a.job in TRAIN else "audit",
                artifact=key,delegation=a.delegation_id)
    try:
        remote.submit("recheck" if a.job=="probe" else a.job,execute=True,parent=a.parent_job_id,
                      before_launch=reserve,expected_profile=cfg,max_seconds=seconds,round_spec=spec)
    except Exception as exc:
        if "id" in job:
            job["status"]="interrupted"
            W.save(s)
            raise ValueError(f"启动确认中断。请查询 {job['id']}，禁止重复提交。") from exc
        raise
    job["status"]="running"
    W.save(s)
    return dict(job_id=job["id"],**job)



def poll(svc,s,cfg,key):
    gpu=s["gpu"]
    j=next((j for j in gpu["jobs"] if j["id"]==key),None)
    if not j:
        raise ValueError("查询的作业不属于当前项目")
    if j["status"] not in BUSY:
        return dict(job_id=key,**j)
    raw=remote._read(key,cfg)
    if (raw.get("session")!=s["host_session"] or raw.get("project")!=s["project_id"]
            or raw.get("spec")!=j["spec"] or raw.get("parent")!=j.get("parent")
            or raw["job"]!=("recheck" if j["action"]=="probe" else j["action"])):
        raise ValueError("项目、作业或训练条件发生变化")
    previous=j["status"]
    try:
        info=raw if raw["status"] in ("failed","partial","completed") else remote.collect(key,expected_profile=cfg)
    except (remote.ConnectionInterrupted,subprocess.TimeoutExpired,TimeoutError,ConnectionError) as exc:
        j.update(status="interrupted",error="SSH 暂时不可用，按原编号重连",retryable=True)
        if previous!="interrupted":
            W.event(s,j["role"],"等待重连",j["error"],artifact=key,tag="alert")
        return dict(job_id=key,**j)
    except (ValueError,KeyError,TypeError) as exc:
        info=remote._read(key,cfg)
        if info["status"]!="failed":
            # Unknown state never frees the reservation. Keep receipt mismatches visible.
            j.update(status="interrupted",error=str(exc)[:380],retryable=False)
            W.event(s,j["role"],"需核对远端作业",j["error"],artifact=key,tag="alert")
            return dict(job_id=key,**j)
    j.pop("error",None)
    j.pop("retryable",None)
    if info["status"] not in ("completed","failed","partial"):
        j.update(status="running",last_checked=E.stamp())
        for k in ("iteration","sim_steps"):
            v=remote._counter(info.get(k))
            if v is not None:
                j[k]=v
        if previous=="interrupted":
            W.event(s,j["role"],"恢复原作业","继续等待同一作业",artifact=key)
        else:
            W.save(s)
        return dict(job_id=key,**j)
    if info["status"]=="failed":
        j.update(status="failed",error=info.get("error","远端执行失败"))
        title="执行失败 · 可诊断后重新委派"
    else:
        if j.get("parent") and source(j["parent"],cfg)["receipt_sha256"]!=raw["parent_receipt_sha256"]:
            raise ValueError("父策略回执发生变化")
        if E.sha(remote._file(key).with_suffix(".receipt.json"))!=info["receipt_sha256"]:
            raise ValueError("本地回执摘要不符")
        j.update(status=info["status"],summary=info["summary"],receipt_sha256=info["receipt_sha256"])
        if j["action"] in TRAIN:
            j.update(iteration=j["summary"]["checkpoint_iteration"],sim_steps=j["summary"]["steps"])
        title="已保留中途检查点" if j["status"]=="partial" else "已核验作业 · "+j["action"]
    j["seconds"]=info.get("seconds",j["reserved_seconds"])
    if j["status"]!="failed":
        # Replays are synced by the terminal, never by opening a page or viewing a plan.
        j["replay_available"]=False
    gpu["available_seconds"]=remaining(gpu)
    note=svc.memory_add("note","T2a · "+j["action"]+" · "+key,
            json.dumps(dict(j,task_success=None,evidence_kind="sim" if j["status"]!="failed" else "execution_error"),
                       ensure_ascii=False),project_id=s["project_id"])
    j["memory_id"]=note["item_id"]
    W.event(s,j["role"],title,j.get("error") or note["item_id"],
            tag="ok" if j["status"]=="completed" else "alert",phase="audit",artifact=key)
    return dict(job_id=key,**j)


def inspect(s,cfg,key):
    j=next((j for j in s["gpu"]["jobs"] if j["id"]==key),None)
    if not j:
        raise ValueError("只能检查本项目的实验")
    if j["status"]=="completed" and j["action"] in ("probe","recheck"):
        return trace(j)
    # No arbitrary log names, command, or paths from the host. Limit the returned data.
    text=remote._ssh(cfg,f"""cd -- {cfg['work']}/cyberstudio-{key}
for file in runner.log result/train.log result/fit/log.jsonl result/trained.log; do
    if [ -f "$file" ] && [ ! -L "$file" ]; then echo "$file"; tail -c 1600 "$file"; echo; fi
done""")
    return dict(job=j,diagnostic_log=re.sub(r"[\x00-\x09\x0b-\x1f\x7f]","",text),
                note="仅供诊断的日志数据。以正式回执为准。")


def pair(s):
    jobs=s["gpu"]["jobs"]
    check=next((j for j in jobs if j["action"]=="recheck" and j["status"]=="completed"),None)
    if not check:
        return []
    fit=next((j for j in jobs if j["id"]==check["parent"] and j["action"] in TRAIN and
              j["status"] in ("completed","partial") and j["summary"]["policy_updated"]),None)
    if not fit or fit["summary"]["checkpoints"][check["spec"]["source_file"]]["sha256"]!=check["spec"]["source_sha256"]:
        raise ValueError("缺少所选策略与复验权重的一致性证据")
    return [fit,check]


def fetch(key,number=None,*,reference_only=False):
    """Explicit terminal download only. Never deserialize remote .pt on a user's laptop."""
    import tempfile
    cfg=remote.profile()
    rec=remote._read(key,cfg)
    if rec["status"] not in ("completed","partial"):
        raise ValueError("请先取得有效回执")
    receipt=remote._file(key).with_suffix(".receipt.json")
    if E.sha(receipt)!=rec["receipt_sha256"]:
        raise ValueError("本地回执不匹配")
    doc=E.read(receipt)
    if rec["job"] in TRAIN:
        name,_,digest=checkpoint(rec,number)
        if digest!=(doc["checkpoints"][name]["sha256"] if "checkpoints" in doc else doc["checkpoint_sha256"]):
            raise ValueError("权重摘要与训练回执不匹配")
        files={"fit/"+name:digest,"fit/log.jsonl":doc["log_sha256"]}
        if doc.get("reference_sha256"):
            files["material/"+str(J.REF)]=doc["reference_sha256"]
        if reference_only:
            files={k:v for k,v in files.items() if k.startswith("material/")}
    elif rec["job"]=="recheck" and number is None:
        metrics=doc["metrics"]["trained"]
        files={"trained/eval.npz":metrics["eval_npz_sha256"],"trained/eval.json":metrics["eval_json_sha256"]}
    else:
        raise ValueError("请输入训练、开发诊断或复验作业编号")
    dest=E.home()/"exports"/key
    dest.mkdir(mode=0o700,parents=True,exist_ok=True)
    for rel,digest in files.items():
        target=dest/Path(rel).name
        if target.exists() and E.sha(target)==digest:
            continue
        with tempfile.NamedTemporaryFile(dir=dest,delete=False) as f:
            tmp=Path(f.name)
        try:
            with tmp.open("wb") as out:
                subprocess.run(["ssh","-o","BatchMode=yes","-o","StrictHostKeyChecking=yes","-o","ControlPath=none",
                                "-o","ForwardAgent=no","-o","ClearAllForwardings=yes","-o","ConnectTimeout=12",
                                "-T",cfg["host"],"cat -- "+cfg["work"]+"/cyberstudio-"+key+"/result/"+rel],
                               check=True,stdin=subprocess.DEVNULL,stdout=out,timeout=600)
            if E.sha(tmp)!=digest:
                raise ValueError("下载内容与训练回执不符")
            tmp.replace(target)
        finally:
            tmp.unlink(missing_ok=True)
    (dest/"receipt.json").write_bytes(receipt.read_bytes())
    return dict(directory=str(dest),verified=[Path(k).name for k in files])



def sync_view(rid,job):
    """After the terminal observes a receipt, pull just the verified visualization files."""
    if job["status"] not in ("completed","partial") or not job.get("spec"):
        return
    key=job["id"]
    if job["action"] in ("probe","recheck"):
        fetch(key)
    elif job["action"] in TRAIN and job["spec"].get("edits"):
        fetch(key,reference_only=True)
    else:
        return
    folder=E.run_path(rid)
    with E.locked(folder):
        s=E.read(folder/"run.json")
        row=next(j for j in s["gpu"]["jobs"] if j["id"]==key)
        if row["receipt_sha256"]!=job["receipt_sha256"]:
            raise ValueError("预览回执不一致")
        row["replay_available"]=True
        W.save(s)



def trace(job):
    """Phase-wise evidence over valid prefixes only. Never count post-termination contacts."""
    import numpy as np
    from .training_reference import _read, reference as target
    key=job["id"]
    path=remote._file(key).with_suffix(".receipt.json")
    if E.sha(path)!=job["receipt_sha256"]:
        raise ValueError("作业回执不一致")
    stats=E.read(path)["metrics"]["trained"]
    dest=E.home()/"exports"/key
    if not (dest/"eval.npz").exists():
        fetch(key)
    if E.sha(dest/"eval.json")!=stats["eval_json_sha256"]:
        raise ValueError("复验统计校验失败")
    end=np.asarray(E.read(dest/"eval.json")["first_termination"])
    with _read(dest/"eval.npz",stats["eval_npz_sha256"]) as f:
        q,c,h=f["qpos"],f["contacts"],f["h"]
        ref=target("pickup")
        if (q.shape!=(32,422,89) or c.shape!=(32,422,12) or h.shape!=(32,422)
                or not np.array_equal(f["frames"],ref["frames"][1:]) or end.shape!=(32,)):
            raise ValueError("回合、通道或参考时钟不一致")
    finite=np.isfinite(q).all(2)&np.isfinite(c).all(2)&np.isfinite(h)
    mask=((end[:,None]<0)|(np.arange(422)<end[:,None])) & np.logical_and.accumulate(finite,axis=1)
    c=c>.5
    held=(h>.1)&~c[:,:,7]&~c[:,:,11]&(c[:,:,:5].sum(2)>=3)
    phase=np.array(ref["phases"][1:])
    cuts=[0,*np.flatnonzero(phase[1:]!=phase[:-1])+1,len(phase)]
    segments=[]
    for i,j in zip(cuts,cuts[1:]):
        valid=mask[:,i:j]
        def count(test):
            return int((valid & test[:,i:j]).any(1).sum())
        segments.append(dict(phase=str(phase[i]),samples=[int(i+1),int(j)],entered=int(valid[:,0].sum()),
                             survived=int(valid[:,-1].sum()),lifted_20mm=count((h>.02)&~c[:,:,7]),
                             held=count(held),index_trigger=count(c[:,:,6]),table_contact=count(c[:,:,7]),
                             max_travel_mm=round(1000*float(q[:,i:j,88][valid].max()),4) if valid.any() else None))
    return dict(job_id=key,action=job["action"],counts="每段有效前缀中至少一次出现该信号的回合数，各列独立。接触不能证明承重。",
                segments=segments,valid_samples=mask.sum(1).tolist(),combined_ids=stats["combined_ids"])

