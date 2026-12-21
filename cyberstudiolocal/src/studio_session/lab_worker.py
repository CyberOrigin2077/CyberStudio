"""Staged on the user's training server. Source kit + this trial's own policy or frozen controller only.

Jobs: baseline (one nominal episode), train (SB3 PPO/A2C on the device the request names), probe / verify.
probe and verify re-run a frozen object of this project from the task's initial state: a trained policy, a
python_controller snapshot with its parameter files and config, a gait / whole-body support config, or the plain
reference. probe uses fixed development perturbations. verify uses the perturbation seeds the platform drew for
this one job (in the request, so the receipt is bound to them; never chosen by the agent), the same number of
episodes and the same jitter every time, and also reports one unperturbed episode separately.
A GPU is taken only when the request needs one: the preferred card if idle, else any idle card, else wait
up to ``gpu.wait`` seconds and stop with the state of every card.
"""
from __future__ import annotations
import json
import math
import os
import signal
import subprocess
import sys
import fcntl
import time
from pathlib import Path
import hashlib

HERE=Path(__file__).resolve().parent
IDLE_MIB,IDLE_UTIL=200,3
PROBE_SEEDS,JITTER=(741,742,743),.003
# Formal verify: this many perturbed episodes, seeds drawn per job by the platform from [VERIFY_SEED_MIN, 2**31),
# so they never repeat the probe seeds or the unperturbed episode (seed 0).
VERIFY_EPISODES,VERIFY_SEED_MIN=5,1000


def holdout_seeds(job):
    """Seeds of a probe / verify job. A verify without exactly the platform-drawn seeds is not run."""
    if job["action"]=="probe":return PROBE_SEEDS
    got=(job.get("holdout") or {}).get("seeds")
    if (not isinstance(got,list) or len(got)!=VERIFY_EPISODES or len(set(got))!=len(got)
            or any(type(x) is not int or not VERIFY_SEED_MIN<=x<2**31 for x in got)
            or (job.get("holdout") or {}).get("jitter_rad")!=JITTER):
        raise ValueError("正式复验缺少平台为本次抽取的扰动种子")
    return tuple(got)


def _cards(query):
    rows=[]
    for line in query(["nvidia-smi","--query-gpu=index,memory.used,utilization.gpu","--format=csv,noheader,nounits"]).splitlines():
        if line.strip():
            idx,mem,util=[x.strip() for x in line.split(",")]
            rows.append((idx,int(float(mem)),int(float(util))))
    return rows


def choose_gpu(prefer,wait,lockdir,query=None,sleep=time.sleep,clock=time.time,log=None):
    """Return (index, held lock file, notes). The lock keeps two of our own jobs off the same card."""
    query=query or (lambda cmd:subprocess.check_output(cmd,text=True,timeout=60))
    log=log or (lambda row:print(json.dumps(row,ensure_ascii=False),flush=True))
    t0=clock()
    while True:
        notes=[]
        for idx,mem,util in sorted(_cards(query),key=lambda r:(r[0]!=prefer,int(r[0]))):
            guard=(Path(lockdir)/(".t2a-"+idx+".lock")).open("a")
            try:
                fcntl.flock(guard.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                guard.close()
                notes.append(f"卡 {idx} 本平台其他作业在用")
                continue
            apps=query(["nvidia-smi","--id="+idx,"--query-compute-apps=pid","--format=csv,noheader,nounits"]).strip()
            if apps or mem>IDLE_MIB or util>IDLE_UTIL:
                guard.close()
                notes.append(f"卡 {idx} 显存 {mem} MiB、利用率 {util}%"+("、有计算进程" if apps else ""))
                continue
            if idx!=prefer and prefer!="auto":notes.insert(0,f"首选卡 {prefer} 不空闲，改用卡 {idx}")
            return idx,guard,notes
        waited=clock()-t0
        if waited>=wait:
            raise RuntimeError("没有空闲的 GPU，未启动"+(f"（已排队 {int(waited)} 秒）" if wait else "")+"："+"；".join(notes or ["未检测到显卡"]))
        log(dict(waiting_gpu=True,waited=int(waited),cards=notes))
        sleep(min(30.,max(1.,wait-waited)))


class Curve:
    """One train_log.jsonl line per rollout: progress, episode statistics, reward terms and SB3 losses.

    Episodes are counted from the vectorised env's ``dones`` (SB3's ``_episode_num`` is only kept by off-policy
    algorithms, so it stays 0 for PPO / A2C). A fall is a termination that was not a time-limit truncation.
    """
    def __init__(self,terms,path="train_log.jsonl",clock=time.time):
        self.path=Path(path)
        self.path.write_text("")
        self.terms=list(terms)
        self.clock=clock
        self.started=clock()
        self.rows=self.total=0
        self.pending=None
        self._open()

    def _open(self):
        self.returns,self.lengths,self.ended,self.falls,self.n=[],[],0,0,0
        self.sums=dict.fromkeys(self.terms,0.)

    def add(self,values):
        for k,v in values.items():self.sums[k]=self.sums.get(k,0.)+float(v)
        self.n+=1

    def step(self,dones,infos):
        for done,info in zip(dones,infos):
            if not done:continue
            self.ended+=1
            self.total+=1
            ep=info.get("episode") or {}
            if "r" in ep:
                self.returns.append(float(ep["r"]))
                self.lengths.append(int(ep["l"]))
            self.falls+=not info.get("TimeLimit.truncated",False)

    def close(self,steps):
        mean=lambda v:round(sum(v)/len(v),6) if v else None
        self.pending=dict(rollout=self.rows+1,steps=int(steps),episodes=self.ended,episodes_total=self.total,
                          ep_return=mean(self.returns),ep_len=mean(self.lengths),
                          fall_rate=round(self.falls/self.ended,4) if self.ended else None,
                          reward_terms={k:round(v/self.n,6) for k,v in self.sums.items()} if self.n else {})
        self._open()

    def flush(self,updates,logged):
        """Write the closed rollout once its policy update has run, with that update's losses."""
        if not self.pending:return False
        losses={k.split("/",1)[1]:float(v) for k,v in logged.items()
                if k.startswith("train/") and isinstance(v,(int,float)) and math.isfinite(float(v))}
        row=dict(self.pending,updates=int(updates),losses=losses,wall_s=round(self.clock()-self.started,2))
        with self.path.open("a") as f:f.write(json.dumps(row,allow_nan=False,sort_keys=True)+"\n")
        self.rows+=1
        self.pending=None
        return True


def run(root,job,gpu=None,base=None):
    import numpy as np
    import torch
    import lab_physics as P
    from lab_program import FIELDS
    kit=json.loads((root/"kit.json").read_bytes())
    if job["kit"]!=kit["digest"] or hashlib.sha256(json.dumps(kit["files"],sort_keys=True,separators=(",",":")).encode()).hexdigest()!=job["kit"]:
        raise ValueError("素材摘要不一致")
    for path, digest in kit["files"].items():
        f=root/path
        if f.resolve()!=f or not f.is_relative_to(root) or P.sha(f)!=digest:
            raise ValueError("服务器素材缺失或已变化 "+path)
    action=job["action"]
    if action in ("probe","verify"):holdout_seeds(job)
    cfg=job["config"]
    spec=job["plan"]
    target=job.get("target") or {}
    device=job.get("device") or ("cpu" if action=="baseline" else "cuda")
    neural=action=="train" or target.get("kind","policy")=="policy" and action in ("probe","verify")
    if device=="cuda" and not torch.cuda.is_available():raise RuntimeError("所选 GPU 不可用，未切换到 CPU")
    torch.set_num_threads(2)
    model,task,q=P.reference(root,job["task"],cfg["edits"])
    refhash=hashlib.sha256(q.tobytes()).hexdigest()
    if not cfg["edits"] and refhash!=job["raw_sha"]:
        raise ValueError("参考与提交时绑定的不一致")
    # probe / verify run under the frozen formal protocol: task start state, success stop, formal time cap.
    env=P.Episode(model,task,q,cfg,**({"formal":True} if action in ("probe","verify") else {}))
    for name,digest in job["code"].items():
        if P.sha(HERE/name)!=digest:raise ValueError("实验程序版本变化")
    for name,digest in job.get("controller_files",{}).items():
        if P.sha(HERE/"experiments"/name)!=digest:raise ValueError("自编代码或参数与提交快照不一致")
    if cfg.get("python_controller"):
        from lab_pyctrl import Remote
        env.plugin=Remote(base,HERE,cfg["python_controller"],[model.actuator(i).name for i in range(model.nu)])
    shape=env.reset().shape

    def replay(policy,seed,noise=0.,out="replay.npz"):
        x=env.reset(seed,noise)
        states=[env.initial]
        while True:
            u=policy.predict(x,deterministic=True)[0] if policy else np.zeros(74)
            x,r,done,fall=env.step(u)
            states.append(env.d.qpos.copy())
            if done:break
        if out:
            np.savez_compressed(out,qpos=np.array(states),hz=50,
                 signals=np.array([[s[k] for k in FIELDS] for s,*_ in env.flags]),names=np.array(FIELDS))
        return env.report()

    def holdout(policy):
        seeds=holdout_seeds(job)
        rows=[replay(policy,s,JITTER,"replay.npz" if i==0 else None) for i,s in enumerate(seeds)]
        out=dict(metrics=rows[0],episodes=len(rows),conditions=rows,protocol_kind=action,seeds=list(seeds),
                 jitter_rad=JITTER,replay_sha=P.sha("replay.npz"))
        if action=="verify":
            out.update(nominal=replay(policy,0,0.,"nominal.npz"),nominal_sha=P.sha("nominal.npz"))
        return out

    record=dict(schema="StudioRL.v2",protocol=P.PROTOCOL,id=job["id"],session=job["session"],
                task=job["task"],action=action,kit=job["kit"],reference=refhash,device=device,target=target or None,
                config_sha=hashlib.sha256(json.dumps(cfg,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest(),
                controller_files=job.get("controller_files",{}),controller_image=getattr(env.plugin,"image",None),
                window_seconds=env.duration,control_ms=env.support.every if env.support else 20,
                request=P.sha(HERE/"job.json"),evidence="sim",initial=task["keyframe"],native_dt=model.opt.timestep,
                actions=74,observations=shape[0],physics="MuJoCo "+P.mj.__version__+" CPU",
                policy_device="none",torch=str(torch.__version__),parent=job["parent"],
                task_success=None,created=time.time())
    if gpu:record.update(gpu_index=gpu["index"],gpu_notes=gpu["notes"])

    def save(rec):
        Path("receipt.tmp").write_text(json.dumps(rec,sort_keys=True,allow_nan=False))
        Path("receipt.tmp").replace("receipt.json")
    if action=="baseline":
        record.update(metrics=replay(None,0),replay_sha=P.sha("replay.npz"))
    elif not neural:
        # Frozen controller / gait / reference: the zero residual goes through the frozen feedback path.
        if not job["parent"] or target.get("kind") not in ("controller","gait","reference"):
            raise ValueError("复验对象不明")
        record.update(**holdout(None))
    else:
        import gymnasium as gym
        import stable_baselines3 as sb
        from stable_baselines3.common.callbacks import BaseCallback
        record["library"]=sb.__version__

        class World(gym.Env):
            observation_space=gym.spaces.Box(-np.inf,np.inf,shape=shape,dtype=np.float32)
            action_space=gym.spaces.Box(-1.,1.,shape=(74,),dtype=np.float32)
            curve=None
            def reset(self,seed=None,options=None):
                super().reset(seed=seed)
                return env.reset(int(self.np_random.integers(0,2**31)),cfg["reset_noise"]),{}
            def step(self,act):
                x,r,done,fall=env.step(act)
                if self.curve:self.curve.add({k:v*env.s[k] for k,v in cfg["reward"].items()})
                return x,r,fall,done and not fall,{}
        kind=cfg["algorithm"]
        where="cuda:0" if device=="cuda" else "cpu"
        opts=dict(n_steps=cfg["rollout"],learning_rate=cfg["learning_rate"],gamma=cfg["gamma"],
                  seed=cfg["seed"],device=where,verbose=0,policy_kwargs=dict(net_arch=cfg["hidden"]))
        if kind=="PPO":opts.update(batch_size=cfg["batch"],n_epochs=cfg["epochs"])
        world=World()
        trainer=getattr(sb,kind)("MlpPolicy",world,**opts)
        if next(trainer.policy.parameters()).is_cuda!=(device=="cuda"):raise ValueError("策略没有在请求的设备上运行")
        def state_digest():
            h=hashlib.sha256()
            for key,t in sorted(trainer.policy.state_dict().items()):
                if "value_net" not in key:
                    h.update(key.encode())
                    h.update(t.detach().cpu().numpy().tobytes())
            return h.hexdigest()
        start=0
        cp=None
        if job["parent"]:
            cp=HERE.parent/job["parent"]/"policy.pt"
            if not cp.is_file() or cp.is_symlink() or P.sha(cp)!=job["parent_sha"]:
                raise ValueError("父检查点无法验证")
            prev=torch.load(cp,map_location=where,weights_only=True)
            if prev["session"]!=job["session"] or prev["kit"]!=job["kit"] or prev["task"]!=job["task"]:
                raise ValueError("禁止跨研究加载策略")
            if prev.get("controller_files",{})!=job.get("controller_files",{}) and spec["lineage"]!="fork":
                raise ValueError("复验或续训时必须使用相同控制器")
            if prev["config"]!=cfg and spec["lineage"]!="fork":
                raise ValueError("复验和原生续训要求配置与父策略相同")
            trainer.policy.load_state_dict(prev["policy"])
            if spec["lineage"]!="fork":
                trainer.policy.optimizer.load_state_dict(prev["optimizer"])
                start=prev["steps"]
                trainer.num_timesteps=start
        before=state_digest()
        record.update(policy_device=str(trainer.device),gpu=torch.cuda.get_device_name(0) if device=="cuda" else None,
                      algorithm=kind,origin=spec["lineage"],start=start,initial_actor=before)
        if action=="train":
            curve=Curve(cfg["reward"])
            def backup(steps):
                if steps<=start or state_digest()==before:return
                item=dict(schema="CyberStudio.NativeRL.v1",task=job["task"],kit=job["kit"],session=job["session"],
                          config=cfg,steps=steps,controller_files=job.get("controller_files",{}),policy=trainer.policy.state_dict(),optimizer=trainer.policy.optimizer.state_dict())
                torch.save(item,"policy.tmp")
                Path("policy.tmp").replace("policy.pt")
                state=dict(record,status="partial",steps=steps,policy_sha=P.sha("policy.pt"),
                           actor_sha=state_digest(),updates=trainer._n_updates,episodes=curve.total,
                           train_log_rows=curve.rows,train_log_sha=P.sha(curve.path))
                if not Path("initial.npz").exists():raise ValueError("缺少训练起点")
                state["initial_sha"]=P.sha("initial.npz")
                save(state)
            class Events(BaseCallback):
                def _on_step(self):
                    curve.step(self.locals["dones"],self.locals["infos"])
                    if self.num_timesteps % cfg["rollout"]==0:
                        print(json.dumps(dict(steps=self.num_timesteps,episodes=curve.total)),flush=True)
                    return True
                def _on_rollout_start(self):
                    curve.flush(trainer._n_updates,trainer.logger.name_to_value)
                    if self.num_timesteps>start:
                        backup(self.num_timesteps)
                def _on_rollout_end(self):
                    curve.close(self.num_timesteps)
            world.curve=None
            record["before"]=replay(trainer,0)
            Path("replay.npz").replace("initial.npz")
            world.curve=curve
            trainer.learn(total_timesteps=spec["steps"],reset_num_timesteps=start==0,callback=Events())
            world.curve=None
            curve.flush(trainer._n_updates,trainer.logger.name_to_value)
            backup(trainer.num_timesteps)
            if trainer.num_timesteps!=start+spec["steps"] or before==state_digest():
                raise RuntimeError("实际步数与计划不符或 actor 未更新")
            record=json.loads(Path("receipt.json").read_bytes())
            record.update(metrics=replay(trainer,0),replay_sha=P.sha("replay.npz"))
        else:
            if not job["parent"] or not start:raise ValueError("必须重载本项目训练出的策略")
            record.update(**holdout(trainer),actor_sha=state_digest(),policy_sha=P.sha(cp),steps=start)
    record.update(status="completed",finished=time.time())
    save(record)


if __name__=="__main__":
    sys.path.insert(0,str(HERE))
    root=Path(sys.argv[1]).resolve()
    deps=Path(sys.argv[2]).resolve()
    sys.path.insert(1,str(deps))
    seconds=int(sys.argv[3]) if len(sys.argv)>3 else 0
    doc=json.loads((HERE/"job.json").read_text())
    os.chdir(HERE)
    info=None
    if (doc.get("device") or ("cpu" if doc["action"]=="baseline" else "cuda"))=="cuda":
        want=doc.get("gpu") or {}
        t0=time.time()
        try:
            idx,guard,notes=choose_gpu(str(want.get("prefer") or "auto"),int(want.get("wait") or 0),HERE.parent.parent)
        finally:
            Path("queued").write_text(str(int(time.time()-t0)))
        os.environ["CUDA_VISIBLE_DEVICES"]=idx
        info=dict(index=idx,notes=notes)
    else:os.environ["CUDA_VISIBLE_DEVICES"]=""
    if seconds:signal.alarm(seconds)
    run(root,doc,info,deps.parent)
