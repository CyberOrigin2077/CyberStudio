"""子进程作业管理：进度、失败、超时、取消；登记了主机的执行环境上的后台作业与中断后的接回。

“主机”用 localhost（本机后台作业）：除了不经 ssh，启动、轮询、取消、取回的流程与远程主机相同。"""
from __future__ import annotations

import json
import os
import signal
import sys
import time
from pathlib import Path

import pytest

from cyberstudio.ops.jobenv import runtime_env_digest

ROOT = Path(__file__).resolve().parents[2]
MAN = ROOT / "fixtures/manifests/ext_slow_job.json"
SCRIPT = ROOT / "fixtures/adapters/slow_job_cli.py"
TERMINAL = ("succeeded", "failed", "cancelled")


def _man(**over):
    return json.loads(MAN.read_text()) | over


def _spec(op="ext.test.slow-job", inputs=None, **config):
    return {"schema_version": "RunSpec.v1", "title": "慢作业", "pipeline": "test",
            "nodes": [{"id": "job", "op": op, "inputs": inputs or {}, "config": config}]}


def _wait(pred, timeout=30.0, step=0.1):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = pred()
        if v:
            return v
        time.sleep(step)
    raise AssertionError("等待超时")


def _events(env, run_id, type_):
    return [e for e in env.store.events(run_id) if e["type"] == type_]


def _local(env):
    plat = env.svc("platform")
    assert plat.register(_man(), base_dir=MAN.parent)["ok"]
    plat.set_runtime_env("jobenv", sys.executable)
    return plat, env.svc("researcher")


def _hosted(env, tmp_path, **env_over):
    """执行环境登记到“主机” localhost：作业在 tmp_path/host 下后台运行。入口要用绝对路径（作业不在仓库目录里启动）。"""
    plat = env.svc("platform")
    assert plat.register(_man(entrypoint=f"cmd:python {SCRIPT}"), base_dir=MAN.parent)["ok"]
    code = tmp_path / "code"
    code.mkdir(exist_ok=True)
    (code / "provider.py").write_text("# 要同步到主机的代码\n")
    plat.set_runtime_env("jobenv", sys.executable, host="localhost", workdir=str(tmp_path / "host"), poll_s=0.1,
                         sync=[{"src": str(code), "dst": "code"}],
                         env={"JOB_GREETING": "你好", "CUDA_VISIBLE_DEVICES": "3"} | env_over)
    return plat, env.svc("researcher")


# ------------------------------------------------------------------ 本机前台
def test_local_job_forwards_progress(env):
    _, res = _local(env)
    r = res.run(_spec(steps=4, step_s=0.3))["result"]
    assert r["status"] == "succeeded", r.get("failure")
    msgs = [e["payload"]["message"] for e in _events(env, r["run_id"], "node.progress")]
    assert len(msgs) >= 2 and all("/ 4 步" in m for m in msgs)
    work = env.store.run_dir(r["run_id"]) / "work" / "job-a1"
    assert (work / "stdout.log").exists() and (work / "stderr.log").exists()


def test_local_job_failure_reports_exit_code_and_stderr(env):
    _, res = _local(env)
    r = res.run(_spec(steps=5, fail_at=2))["result"]
    assert r["status"] == "failed" and r["failure"]["category"] == "op_error"
    assert "退出码 7" in r["failure"]["message"] and "按配置在这一步失败" in r["failure"]["message"]


def test_local_job_timeout_interrupts_the_process(env):
    plat, res = _local(env)
    assert plat.register(_man(version="0.1.1", timeout_s=0.6), base_dir=MAN.parent)["ok"]
    t0 = time.time()
    r = res.run(_spec(op="ext.test.slow-job@0.1.1", steps=600, step_s=0.1))["result"]
    assert r["status"] == "failed" and "超时" in r["failure"]["message"] and time.time() - t0 < 15
    # 进程收到的是中断信号：适配器有机会先保存再退出
    assert (env.store.run_dir(r["run_id"]) / "work" / "job-a1" / "out" / "interrupted").exists()


def test_cancel_stops_a_running_local_job(env):
    _, res = _local(env)
    sub = res.run(_spec(steps=600, step_s=0.1), detach=True)
    rid = sub["run_id"]
    _wait(lambda: _events(env, rid, "node.progress"))
    assert res.cancel(rid)["status"] == "cancel_requested"
    _wait(lambda: env.store.run(rid)["status"] in TERMINAL)
    os.waitpid(sub["detached_pid"], 0)
    assert env.store.run(rid)["status"] == "cancelled"
    assert (env.store.run_dir(rid) / "work" / "job-a1" / "out" / "interrupted").exists()


# ------------------------------------------------------------------ 登记了主机的执行环境
def test_runtime_env_with_host_is_validated(env, tmp_path):
    plat = env.svc("platform")
    with pytest.raises(ValueError, match="workdir"):
        plat.set_runtime_env("jobenv", sys.executable, host="localhost", workdir="relative/dir")
    with pytest.raises(ValueError, match="本机目录不存在"):
        plat.set_runtime_env("jobenv", sys.executable, host="localhost", workdir=str(tmp_path / "h"),
                             sync=[{"src": str(tmp_path / "没有"), "dst": "code"}])
    with pytest.raises(ValueError, match="解释器"):
        plat.set_runtime_env("jobenv", "/没有/python", host="localhost", workdir=str(tmp_path / "h"))
    out = plat.set_runtime_env("jobenv", sys.executable, host="localhost", workdir=str(tmp_path / "h"))
    assert out["host"] == "localhost" and plat.runtime_envs()[0]["available"] is None


def test_hosted_job_runs_in_background_and_returns_outputs(env, tmp_path):
    _, res = _hosted(env, tmp_path)
    first = res.run(_spec(steps=2))["result"]
    assert first["status"] == "succeeded", first.get("failure")
    aid = first["outputs"]["job.result"]
    r = res.run(_spec(steps=3, step_s=0.2, inputs={"note": f"artifact:{aid}"}))["result"]
    assert r["status"] == "succeeded", r.get("failure")
    doc = env.store.read_json(r["outputs"]["job.result"])
    job_dir = tmp_path / "host" / "jobs" / r["run_id"] / "job-a1"
    # 输入产物被送到主机上的作业目录；环境变量来自登记的环境；平台的凭据没有带过去
    assert doc["note_path"] == str(job_dir / "inputs" / "note") and doc["note_bytes"] == env.store.artifact(aid)["byte_length"]
    assert doc["greeting"] == "你好" and doc["gpu"] == "3" and doc["has_token"] is False
    assert (tmp_path / "host" / "code" / "provider.py").exists(), "提交前同步登记的代码目录"
    assert _events(env, r["run_id"], "job.launched")[0]["payload"]["host"] == "localhost"
    assert _events(env, r["run_id"], "job.gpu")[0]["payload"]["gpu"] == "3"
    assert _events(env, r["run_id"], "node.progress")
    work = env.store.run_dir(r["run_id"]) / "work" / "job-a1"
    assert (work / "remote.json").exists() and (work / "stdout.log").exists() and (work / "exit_code").read_text().strip() == "0"


def test_hosted_job_failure_brings_back_logs(env, tmp_path):
    _, res = _hosted(env, tmp_path)
    r = res.run(_spec(steps=4, fail_at=1))["result"]
    assert r["status"] == "failed" and "退出码 7" in r["failure"]["message"]
    assert "按配置在这一步失败" in r["failure"]["message"]


def test_cancel_kills_the_hosted_job(env, tmp_path):
    _, res = _hosted(env, tmp_path)
    sub = res.run(_spec(steps=600, step_s=0.1), detach=True)
    rid = sub["run_id"]
    _wait(lambda: _events(env, rid, "node.progress"))
    res.cancel(rid)
    _wait(lambda: env.store.run(rid)["status"] in TERMINAL)
    os.waitpid(sub["detached_pid"], 0)
    assert env.store.run(rid)["status"] == "cancelled"
    assert _events(env, rid, "job.killed")
    job_dir = tmp_path / "host" / "jobs" / rid / "job-a1"
    assert (job_dir / "out" / "interrupted").exists() and (job_dir / "exit_code").exists()


def test_interrupted_worker_reattaches_to_the_hosted_job(env, tmp_path):
    """本机负责轮询的进程死了，主机上的作业不受影响；恢复运行时接回原来的作业，而不是重新提交。"""
    _, res = _hosted(env, tmp_path)
    markers = tmp_path / "markers"
    spec = _spec(steps=25, step_s=0.2, marker_dir=str(markers))
    spec["nodes"][0]["cache"] = "reuse"
    sub = res.run(spec, detach=True)
    rid = sub["run_id"]
    _wait(lambda: _events(env, rid, "job.launched") and list(markers.glob("start-*")))
    os.kill(sub["detached_pid"], signal.SIGKILL)
    os.waitpid(sub["detached_pid"], 0)
    assert env.store.run(rid)["status"] == "running", "本机进程被杀时运行还没结束"
    was = runtime_env_digest(env.store, "jobenv")
    _hosted(env, tmp_path, JOB_GREETING="作业跑着的时候，执行环境改了登记")
    out = res.recover()
    assert [x["action"] for x in out if x["run_id"] == rid] == ["resumed"]
    run = env.store.run(rid)
    assert run["status"] == "succeeded" and run["result"]["attempt"] == 2
    assert _events(env, rid, "job.attached"), "第二次尝试接回了作业"
    assert len(_events(env, rid, "job.launched")) == 1 and len(list(markers.glob("start-*"))) == 1, "没有重新启动"
    assert env.store.read_json(run["result"]["outputs"]["job.result"])["steps"] == 25
    prov = env.store.artifact(run["result"]["outputs"]["job.result"])["provenance"]
    assert prov["adapter"] == "cmd-remote" and prov["runtime_digest"] == was != runtime_env_digest(env.store, "jobenv")
    assert env.store.q("SELECT * FROM cache") == [], "恢复归恢复：接回的结果不给以后的运行当缓存"


# ------------------------------------------------------------------ 共用主机上的最小约定：显卡预留、作业目录
def _fake_smi(tmp_path, monkeypatch, rows: str):
    """假的 nvidia-smi：按文件内容回答“卡号, 已用显存”，测试可以随时改写这个文件。"""
    bindir, state = tmp_path / "bin", tmp_path / "smi.txt"
    bindir.mkdir(exist_ok=True)
    state.write_text(rows)
    smi = bindir / "nvidia-smi"
    smi.write_text(f"#!/bin/sh\ncat {state}\n")
    smi.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    return state


def test_auto_gpu_picks_idle_cards_and_reserves_them(env, tmp_path, monkeypatch):
    state = _fake_smi(tmp_path, monkeypatch, "0, 9000\n1, 5\n2, 3\n")       # 0 号卡别人在用
    plat, res = _hosted(env, tmp_path, CUDA_VISIBLE_DEVICES="auto")
    locks = tmp_path / "host" / "locks"
    a = res.run(_spec(steps=40, step_s=0.1), detach=True)
    _wait(lambda: _events(env, a["run_id"], "job.gpu"))
    b = res.run(_spec(steps=40, step_s=0.1), detach=True)
    _wait(lambda: _events(env, b["run_id"], "job.gpu"))
    got = [_events(env, x["run_id"], "job.gpu")[0]["payload"]["gpu"] for x in (a, b)]
    assert got == ["1", "2"], "只挑空闲的卡，同时启动的两个作业各占一张"
    assert sorted(p.name for p in locks.iterdir()) == ["gpu1", "gpu2"]
    for x in (a, b):
        _wait(lambda: env.store.run(x["run_id"])["status"] in TERMINAL)
        os.waitpid(x["detached_pid"], 0)
        run = env.store.run(x["run_id"])
        assert run["status"] == "succeeded", run["result"].get("failure")
    assert env.store.read_json(env.store.run(b["run_id"])["result"]["outputs"]["job.result"])["gpu"] == "2"
    assert not list(locks.iterdir()), "作业结束后释放预留"

    state.write_text("0, 9000\n1, 8000\n2, 7000\n")                         # 全被占用：明确失败，不去挤别人的卡
    r = res.run(_spec(steps=1))["result"]
    assert r["status"] == "failed" and "没有空闲的显卡" in r["failure"]["message"]

    state.write_text("0, 1\n1, 1\n2, 1\n")                                  # 登记了上限：超过就不再启动
    plat.set_runtime_env("jobenv", sys.executable, host="localhost", workdir=str(tmp_path / "host"), poll_s=0.1,
                         env={"CUDA_VISIBLE_DEVICES": "auto"}, max_gpus=1)
    c = res.run(_spec(steps=600, step_s=0.1), detach=True)
    _wait(lambda: _events(env, c["run_id"], "job.gpu"))
    r = res.run(_spec(steps=1))["result"]
    assert r["status"] == "failed" and "上限 1" in r["failure"]["message"]
    res.cancel(c["run_id"])
    _wait(lambda: env.store.run(c["run_id"])["status"] in TERMINAL)
    os.waitpid(c["detached_pid"], 0)
    assert not list(locks.iterdir()), "取消后也释放预留"
    assert res.run(_spec(steps=1))["result"]["status"] == "succeeded"


def test_job_directories_can_be_listed_and_cleaned(env, tmp_path):
    from cyberstudio.security import PermissionDenied
    plat, res = _hosted(env, tmp_path)
    ok = res.run(_spec(steps=2))["result"]
    bad = res.run(_spec(steps=3, fail_at=1))["result"]
    live = res.run(_spec(steps=600, step_s=0.1), detach=True)
    _wait(lambda: _events(env, live["run_id"], "node.progress"))
    out = plat.runtime_jobs("jobenv")
    by = {j["run_id"]: j for j in out["jobs"]}
    assert out["host"] == "localhost" and out["running"] == 1 and out["total_kb"] > 0
    assert (by[ok["run_id"]]["state"], by[ok["run_id"]]["exit_code"], by[ok["run_id"]]["collected"]) == ("done", 0, True)
    assert (by[bad["run_id"]]["state"], by[bad["run_id"]]["exit_code"]) == ("done", 7)
    assert by[live["run_id"]]["state"] == "running" and by[live["run_id"]]["gpu"] == "3"

    with pytest.raises(PermissionDenied):
        res.runtime_gc("jobenv", older_than_days=0)
    assert plat.runtime_gc("jobenv", older_than_days=1, dry_run=True)["would_remove"] == [], "还没到期限"
    dry = plat.runtime_gc("jobenv", older_than_days=0, dry_run=True)
    assert {j["run_id"] for j in dry["would_remove"]} == {ok["run_id"], bad["run_id"]} and dry["removed"] == []
    jobs = tmp_path / "host" / "jobs"
    assert (jobs / ok["run_id"]).exists(), "只是预演，什么都没删"
    done = plat.runtime_gc("jobenv", older_than_days=0)
    assert {j["run_id"] for j in done["removed"]} == {ok["run_id"], bad["run_id"]} and done["freed_kb"] > 0
    assert sorted(p.name for p in jobs.iterdir()) == [live["run_id"]], "正在运行的作业不动"
    res.cancel(live["run_id"])
    _wait(lambda: env.store.run(live["run_id"])["status"] in TERMINAL)
    os.waitpid(live["detached_pid"], 0)

    plat.set_runtime_env("localenv", sys.executable)
    with pytest.raises(ValueError, match="本机前台"):
        plat.runtime_jobs("localenv")
    with pytest.raises(KeyError):
        plat.runtime_jobs("没有登记")
