"""运行器的失联与恢复（M1-3）：作业停没停说不准时不重新提交；确认停了才终结、才释放显卡；旧尝试迟到的结果不算数。

主机是假远程主机（tests/fake_remote.py），断线、丢回执、杀 worker 都由它注入。"""
from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from cyberstudio import cli, ops, runner
from cyberstudio.agent import session as S
from cyberstudio.agent.loop import follow
from cyberstudio.agent.tools import call_tool
from cyberstudio.ids import utcnow
from cyberstudio.ops import jobs
from cyberstudio.ops.common import JobUnconfirmed
from cyberstudio.security import PermissionDenied
from cyberstudio.service import Cyber
from cyberstudio.store import migrations
from tests.fake_remote import HOST, kill_worker, reap, wait_for

# 一直跑、一直写进度的作业，测试说第几次尝试起的可以结束（gate/go-<尝试>），它才交结果。每启动一次留一个文件
JOB = """
import json, os, pathlib, sys, time
spec = json.loads(pathlib.Path(sys.argv[sys.argv.index("--input") + 1]).read_text())
out, gate = pathlib.Path(spec["output_dir"]), pathlib.Path(spec["config"]["gate"])
(gate / f"ran-{spec['attempt']}-{os.getpid()}").touch()
try:
    while not (gate / f"go-{spec['attempt']}").exists():
        with open(out / "progress.jsonl", "a") as f:
            f.write(json.dumps({"fraction": 0.5, "message": "在跑"}) + chr(10))
        time.sleep(0.05)
except KeyboardInterrupt:
    (out / "interrupted").touch()
    sys.exit(130)
(out / "result.json").write_text(json.dumps({"attempt": spec["attempt"]}))
(out / "outputs.json").write_text(json.dumps({"outputs": {"result": {"path": "result.json"}}}))
"""


class Gate:
    """一个测试里的作业：什么时候结束，启动过几个。"""

    def __init__(self, path):
        self.path = path
        path.mkdir()

    def open(self, attempt=1):
        """这次尝试起的作业可以结束了。"""
        (self.path / f"go-{attempt}").touch()

    def ran(self):
        """启动过的作业各是第几次尝试的。"""
        return sorted(int(p.name.split("-")[1]) for p in self.path.glob("ran-*"))


@pytest.fixture()
def gate(tmp_path):
    return Gate(tmp_path / "gate")


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(jobs, "RETRY_WAIT_S", 0.0)          # 只对本进程有用；worker 子进程里照常等


def _register(env, tmp_path, **over):
    (script := tmp_path / "job.py").write_text(JOB)
    assert env.svc("platform").register({
        "schema_version": "AlgorithmManifest.v1", "algorithm_id": "ext.test.job", "version": "0.1.0", "owner": "t",
        "entrypoint": f"cmd:python {script}", "outputs": {"result": "JobResult"}, "runtime": {"env": "jobenv"},
        "config": {"gate": {"type": "string", "default": ""}}, "deterministic": False, "code_paths": [str(script)]} | over)["ok"]
    return env.svc("researcher")


@pytest.fixture()
def remote(env, fake_remote, tmp_path):
    """作业发到假主机，占一张显卡（3 号）。"""
    fake_remote.gpus("3, 5\n")
    fake_remote.register(env={"CUDA_VISIBLE_DEVICES": "auto"})
    fake_remote.res = _register(env, tmp_path)
    return fake_remote


@pytest.fixture()
def local(env, tmp_path):
    """作业在本机前台跑。"""
    env.svc("platform").set_runtime_env("jobenv", sys.executable)
    return _register(env, tmp_path)


def _spec(gate, cache="auto"):
    return {"nodes": [{"id": "job", "op": "ext.test.job", "config": {"gate": str(gate.path)}, "cache": cache}]}


def _events(env, run_id, type_):
    return [e for e in env.store.events(run_id, limit=5000) if e["type"] == type_]


def _start(env, res, gate, **kw):
    """起一个运行，等它的作业跑起来。返回运行编号与 worker 的进程号。"""
    sub = res.run(_spec(gate, **kw), detach=True)
    wait_for(lambda: _events(env, sub["run_id"], "node.progress"), "作业的进度")
    return sub["run_id"], sub["detached_pid"]


def _orphan(env, res, gate, **kw):
    """起一个运行，再杀掉它的 worker：作业还在跑，没有人管。"""
    rid, pid = _start(env, res, gate, **kw)
    kill_worker(pid)
    assert env.store.run(rid)["status"] == "running"
    return rid


def _actions(rows):
    return {r["run_id"]: r["action"] for r in rows}


def _states(env, rid):
    """运行、最近一次尝试、它的节点各是什么状态。"""
    run = env.store.run(rid)
    att = [a for a in env.store.attempts(rid) if a["attempt"] == run["current_attempt"]][0]
    nodes = env.store.node_runs(rid, run["current_attempt"])
    return run["status"], att["status"], nodes[-1]["status"] if nodes else None


def _work(env, rid, attempt=1):
    return env.store.run_dir(rid) / "work" / f"job-a{attempt}"


def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


# ---------------------------------------------------------------------------------------------- 主机上的作业
def test_killed_after_the_launch_and_before_recording_it(env, remote, gate):
    """启动脚本执行完，worker 还没记下来就被杀：恢复时接回那个作业，主机上只有它一个。"""
    remote.kill_platform_after()
    sub = remote.res.run(_spec(gate), detach=True)
    reap(sub["detached_pid"])
    rid = sub["run_id"]
    assert json.loads((_work(env, rid) / "remote.json").read_text())["phase"] == "preparing" and not _events(env, rid, "job.launched")
    gate.open()
    assert _actions(remote.res.recover()) == {rid: "resumed"}
    assert _states(env, rid) == ("succeeded", "succeeded", "succeeded") and _events(env, rid, "job.attached")
    assert len(remote.started()) == 1 and gate.ran() == [1]
    assert [a["status"] for a in env.store.attempts(rid)] == ["interrupted", "succeeded"]
    wait_for(lambda: remote.locks() == [], "显卡释放")


def test_a_launch_script_that_arrives_late_starts_nothing(env, remote, gate):
    """启动脚本没送到，worker 就被杀了：另起一个。那个脚本后来又送到了，也起不来旧的作业。"""
    with remote.fail_on("setsid -f") as fault:
        sub = remote.res.run(_spec(gate), detach=True)
        wait_for(lambda: fault.hits, "启动脚本没送到")
        kill_worker(sub["detached_pid"])
    script = remote.calls("setsid -f")[0]["script"]
    gate.open(2)
    assert remote.started() == [] and _actions(remote.res.recover()) == {sub["run_id"]: "resumed"}
    assert _states(env, sub["run_id"])[0] == "succeeded" and not _events(env, sub["run_id"], "job.attached")
    assert jobs.Remote(HOST).sh(script).returncode == jobs.NOT_SEEN
    assert len(remote.started()) == 1 and gate.ran() == [2]


def test_an_unknown_state_is_lost_and_never_resubmitted(env, remote, gate):
    """查不到作业的状态：记成失联，运行不终结，也不另起一个，显卡还占着。查得到了，接回来。"""
    rid = _orphan(env, remote.res, gate)
    with remote.fail_on("STATE"):
        for _ in range(2):                                  # 再核对一次还是查不到：一样，不多开一次尝试
            (row,) = remote.res.recover()
            assert row["action"] == "lost" and "连不上" in row["reason"] and row["reason"].endswith("cyber --session test recover")
            assert _states(env, rid) == ("running", "lost", "lost") and env.store.run(rid)["current_attempt"] == 1
    assert _events(env, rid, "attempt.lost") and _events(env, rid, "job.stop_unconfirmed")[0]["payload"]["host"] == HOST
    assert remote.locks() == ["gpu3"] and len(remote.live_jobs()) == len(remote.started()) == 1
    gate.open()
    assert _actions(remote.res.recover()) == {rid: "resumed"}
    assert _states(env, rid)[0] == "succeeded" and len(remote.started()) == 1
    assert env.store.read_json(env.store.run(rid)["result"]["outputs"]["job.result"]) == {"attempt": 1}, "第一次尝试起的作业的结果"


def test_not_seeing_the_processes_is_not_seeing_it_gone(env, remote, gate):
    """主机的进程表看不到：不能当成作业停了。"""
    rid = _orphan(env, remote.res, gate)
    remote.program("ps", "sh -c 'exit 1'")
    try:
        assert _actions(remote.res.recover()) == {rid: "unknown"}, "主机连得上，只是认不清：不是失联"
    finally:
        (remote.bin / "ps").unlink()
    assert len(remote.live_jobs()) == len(remote.started()) == 1 and remote.locks() == ["gpu3"]


def test_a_launch_without_an_answer_is_lost_not_failed(env, remote, gate):
    """启动的回执一次也没收到：作业其实起来了。不能记成失败，也不能再起一个。"""
    with remote.drop_reply_on("setsid -f"):
        r = remote.res.run(_spec(gate))["result"]
    assert r["status"] == "running" and r["unconfirmed"] == "lost" and "没有收到启动作业的回执" in r["failure"]["message"]
    rid = r["run_id"]
    assert _states(env, rid) == ("running", "lost", "lost") and remote.locks() == ["gpu3"] and len(remote.started()) == 1
    gate.open()
    assert _actions(remote.res.recover()) == {rid: "resumed"}
    assert _states(env, rid)[0] == "succeeded" and len(remote.started()) == 1


def test_an_error_while_watching_is_not_a_failed_job(env, remote, gate, monkeypatch):
    """跟踪作业的时候平台自己出了错：作业还在跑，不能记成失败。"""
    with monkeypatch.context() as m:
        m.setattr(jobs, "_emit_progress", lambda *a: 1 / 0)
        r = remote.res.run(_spec(gate))["result"]
    assert r["unconfirmed"] == "unknown" and "ZeroDivisionError" in r["failure"]["message"] and len(remote.live_jobs()) == 1
    gate.open()
    assert _actions(remote.res.recover()) == {r["run_id"]: "resumed"} and _states(env, r["run_id"])[0] == "succeeded"
    assert len(remote.started()) == 1


def test_a_finished_job_waits_for_its_result_to_be_taken(env, remote, gate):
    """作业成功结束了，结果没取回来：主机连不上的时候不能另起一个，连得上了接回来取。"""
    gate.open()
    with remote.fail_on("--sender"):                        # 取不回来
        r = remote.res.run(_spec(gate))["result"]
    assert r["status"] == "failed" and "没能从" in r["failure"]["message"]
    rid = r["run_id"]
    with remote.fail_on("STATE"):
        assert remote.res.retry(rid)["unconfirmed"] == "lost"
    assert migrations.unsettled_runs(env.store.conn) != [] and remote.res.retry(rid)["status"] == "succeeded"
    assert gate.ran() == [1] and migrations.unsettled_runs(env.store.conn) == []


def test_recovering_in_the_background(env, remote, gate):
    """恢复可以放到后台：核对完就返回，接着等作业的是另一个进程。"""
    rid = _orphan(env, remote.res, gate)
    (row,) = remote.res.recover(detach=True)
    assert row["action"] == "resumed_in_worker" and env.store.run(rid)["status"] == "running"
    gate.open()
    wait_for(lambda: env.store.run(rid)["status"] == "succeeded", "后台接着做完")
    assert _events(env, rid, "job.attached") and len(remote.started()) == 1


def test_losing_the_host_for_too_long(env, remote, gate):
    """连不上主机太久：worker 不再等，运行停在失联；连得上了，接回来接着做。"""
    remote.register(env={"CUDA_VISIBLE_DEVICES": "auto"}, lost_after_s=0.5)
    rid, pid = _start(env, remote.res, gate)
    with remote.down():
        assert reap(pid) in (0, None)
        assert _states(env, rid) == ("running", "lost", "lost") and len(remote.live_jobs()) == 1
    gate.open()
    assert _actions(remote.res.recover()) == {rid: "resumed"}
    assert _states(env, rid)[0] == "succeeded" and len(remote.started()) == 1


def test_cancelling_without_a_connection(env, remote, gate):
    """取消的时候断线了：不说作业停了，显卡也不放；连得上之后 recover 停掉它，才算取消。"""
    def cancel_later():              # 运行在本进程里执行（worker 子进程里，断线重试的等待改不了），取消从另一个线程来
        svc = Cyber(home=env.home, role="researcher", session="test")
        rid = wait_for(lambda: [e["run_id"] for e in svc.store.events() if e["type"] == "node.progress"], "作业的进度")[0]
        remote.down()
        svc.cancel(rid)
        svc.close()
    t = threading.Thread(target=cancel_later)
    t.start()
    r = remote.res.run(_spec(gate))["result"]
    t.join()
    rid = r["run_id"]
    assert r["unconfirmed"] == "cancelling" and _states(env, rid) == ("running", "cancelling", "cancelling")
    (job,) = remote.live_jobs()
    assert not _events(env, rid, "job.killed") and not _events(env, rid, "attempt.lost") and remote.locks() == ["gpu3"]
    assert _actions(remote.res.recover()) == {rid: "cancelling"} and len(remote.live_jobs()) == 1
    remote.heal()
    assert _actions(remote.res.recover()) == {rid: "cancelled"}
    assert _states(env, rid) == ("cancelled", "interrupted", "cancelled") and remote.live_jobs() == [] and remote.locks() == []
    assert (job.dir / "out" / "interrupted").exists(), "作业收到的是中断信号"
    assert [e["payload"]["reason"] for e in _events(env, rid, "job.killed")] == ["cancelled"]
    assert len(_events(env, rid, "run.finished")) == 1 and env.store.run(rid)["result"]["status"] == "cancelled"


def test_a_timeout_that_cannot_stop_the_job(env, remote, gate, tmp_path):
    _register(env, tmp_path, version="0.1.1", timeout_s=1.0)
    with remote.fail_on("kill -INT"):
        r = remote.res.run(_spec(gate))["result"]
        assert r["unconfirmed"] == "lost" and len(remote.live_jobs()) == 1
    assert _actions(remote.res.recover()) == {r["run_id"]: "resumed"}
    assert _states(env, r["run_id"])[0] == "failed" and "超时" in env.store.run(r["run_id"])["result"]["failure"]["message"]
    assert remote.live_jobs() == [] and remote.locks() == []


def test_recover_stops_the_job_of_a_cancelled_run(env, remote, gate):
    """worker 没了之后才取消：取消时说清楚还要做什么；recover 停掉作业。不续跑的也一样。"""
    rid = _orphan(env, remote.res, gate)
    assert remote.res.cancel(rid)["note"].endswith("cyber --session test recover")
    with remote.fail_on("kill -INT"):
        assert _actions(remote.res.recover()) == {rid: "cancelling"} and len(remote.live_jobs()) == 1
    assert _actions(remote.res.recover()) == {rid: "cancelled"} and remote.live_jobs() == [] and remote.locks() == []

    rid = _orphan(env, remote.res, gate)
    assert _actions(remote.res.recover(resume=False)) == {rid: "terminated"}
    assert _states(env, rid) == ("failed", "interrupted", "failed") and remote.live_jobs() == [] and remote.locks() == []


def test_recovery_looks_at_the_job_only(env, remote, gate, monkeypatch):
    """恢复只看作业还在不在：平台的代码换了、还没登记，缓存里有了一样的结果，都不影响接回来。"""
    one = _orphan(env, remote.res, gate, cache="reuse")
    remote.gpus("3, 5\n4, 5\n")
    gate.open()
    assert remote.res.run(_spec(gate, cache="reuse"))["result"]["status"] == "succeeded"
    monkeypatch.setattr(ops, "core_build", lambda: "changed")
    assert remote.res.run(_spec(gate))["result"]["failure"]["category"] == "integrity", "新的运行要等平台登记"
    assert _actions(remote.res.recover()) == {one: "resumed"}
    assert _states(env, one)[0] == "succeeded" and _events(env, one, "job.attached") and not _events(env, one, "node.cache_hit")
    assert len(remote.started()) == 2


def test_the_runtime_env_moved_but_the_job_did_not(env, remote, gate):
    """作业在跑的时候，执行环境改登记到了别处：接回的还是原来那个，不在新的地方另起一个。"""
    rid = _orphan(env, remote.res, gate)
    env.svc("platform").set_runtime_env("jobenv", sys.executable)
    gate.open()
    assert _actions(remote.res.recover()) == {rid: "resumed"}
    assert _states(env, rid)[0] == "succeeded" and _events(env, rid, "job.attached") and gate.ran() == [1]


# ---------------------------------------------------------------------------------------------- 人工确认
def test_confirming_by_hand(env, remote, gate):
    """说不清的作业，由平台身份说它停了：这时才释放显卡、终结运行。看得见它还在跑的，说了也不算。"""
    plat, rid = env.svc("platform"), _orphan(env, remote.res, gate)
    (job,) = remote.live_jobs()
    with pytest.raises(PermissionDenied, match="run.recover:confirm"):
        remote.res.confirm_stopped(rid, "我看过了")
    with pytest.raises(ValueError, match="--reason"):
        plat.confirm_stopped(rid, " ")
    with pytest.raises(ValueError, match="还在跑"):
        plat.confirm_stopped(rid, "我看过了")
    (job.dir / "ident").unlink()                            # 认不出来了：连得上，也说不清是不是它
    assert remote.res.recover()[0]["reason"].endswith(f'cyber --as platform recover --confirm-stopped {rid} --reason "怎么确认的"')
    assert _states(env, rid)[1] == "unknown" and remote.locks() == ["gpu3"] and len(remote.live_jobs()) == 1
    assert {j["state"] for j in plat.runtime_jobs("jobenv")["jobs"]} == {"unsure"}
    assert plat.runtime_gc("jobenv", older_than_days=0)["removed"] == [], "说不准的，目录不清"
    assert plat.confirm_stopped(rid, "登上去看过，没有这个进程了")["status"] == "failed"
    assert _states(env, rid) == ("failed", "interrupted", "failed") and remote.locks() == []
    assert "没有这个进程了" in env.store.run(rid)["result"]["failure"]["message"]
    assert [x["reason"] for x in env.store.access_log() if x["action"] == "run.recover:confirm" and x["allowed"]] == ["登上去看过，没有这个进程了"]
    with pytest.raises(ValueError, match="已经了结"):
        plat.confirm_stopped(rid, "再说一遍")


def test_confirming_while_the_host_is_gone(env, remote, gate):
    """主机再也连不上：确认之后运行终结，重试会另起一个。"""
    rid = _orphan(env, remote.res, gate)
    (job,) = remote.live_jobs()
    with remote.down():
        assert _actions(remote.res.recover()) == {rid: "lost"}
        os.killpg(job.pgid, signal.SIGKILL)                 # 它其实停了，只是从这里看不到
        assert env.svc("platform").confirm_stopped(rid, "那台机器报废了")["status"] == "failed"
        assert remote.locks() == ["gpu3"], "连不上，放不掉；下次在那里挑卡时清掉"
    gate.open(2)
    r = remote.res.retry(rid)
    assert r["status"] == "succeeded" and r["attempt"] == 2 and gate.ran() == [1, 2]


# ---------------------------------------------------------------------------------------------- 本机的作业
def test_a_local_orphan_is_stopped_before_running_again(env, local, gate, monkeypatch):
    """worker 被杀，它起的子进程还在跑：先停掉、确认退出，再重跑，只有一份结果。"""
    rid = _orphan(env, local, gate)
    pid = int((_work(env, rid) / "pid").read_text())
    assert _alive(pid) and json.loads((_work(env, rid) / "job.json").read_text())["phase"] == "launched"
    gate.open(2)
    monkeypatch.setenv("TZ", "America/New_York")            # 换一个时区的终端来恢复：启动时刻照样对得上
    assert _actions(local.recover()) == {rid: "resumed"}
    assert not _alive(pid) and (_work(env, rid) / "out" / "interrupted").exists(), "原来的收到中断信号，停了"
    assert _states(env, rid) == ("succeeded", "succeeded", "succeeded") and gate.ran() == [1, 2]
    assert [n["attempt"] for n in env.store.node_runs(rid) if n["status"] == "succeeded"] == [2]
    (result,) = env.store.artifacts(run_id=rid, kind="JobResult")
    assert env.store.read_json(result["artifact_id"]) == {"attempt": 2}
    assert jobs.handles(env.store.run_dir(rid))["job"]["phase"] == "ended"


@pytest.mark.parametrize("tamper", ["启动时刻对不上", "没有身份"])
def test_a_process_that_cannot_be_identified_is_left_alone(env, local, gate, tamper):
    """命令行像是那个作业，身份却核对不上：不发信号、不重跑，记成状态未知。它自己没了，才接着做。"""
    rid = _orphan(env, local, gate)
    ident, pid = _work(env, rid) / "ident", int((_work(env, rid) / "pid").read_text())
    boot, born = ident.read_text().splitlines()
    ident.unlink()
    if tamper == "启动时刻对不上":
        ident.write_text(f"{boot}\n{born}0\n")
    try:
        for _ in range(2):
            assert _actions(local.recover()) == {rid: "unknown"}
        assert _alive(pid) and not (_work(env, rid) / "out" / "interrupted").exists()
        assert _states(env, rid) == ("running", "unknown", "unknown") and env.store.run(rid)["current_attempt"] == 1 and gate.ran() == [1]
        assert not _events(env, rid, "attempt.lost") and _events(env, rid, "job.stop_unconfirmed")[-1]["payload"]["state"] == "unknown"
    finally:
        os.killpg(pid, signal.SIGKILL)
    wait_for(lambda: not _alive(pid), "作业没了")
    gate.open(2)
    assert _actions(local.recover()) == {rid: "resumed"} and _states(env, rid)[0] == "succeeded"


def test_the_host_changed_its_name(env, local, gate):
    """主机名会变（换个网络就可能变）：启动标识没变，就是同一台机器。两样都变了，也许是另一台机器上起的，说不准。"""
    rid = _orphan(env, local, gate)
    work = _work(env, rid)
    h = jobs.handles(env.store.run_dir(rid))["job"] | {"machine": "以前的主机名"}
    assert jobs.reconcile(h) == "running"
    born = (work / "ident").read_text().splitlines()[1]
    (work / "ident").write_text(f"另一次开机\n{born}\n")
    for look in (jobs.reconcile, jobs.stop):
        with pytest.raises(JobUnconfirmed, match=f"{(work / 'pid').read_text().strip()} 说不清"):
            look(h)
    os.killpg(int((work / "pid").read_text()), signal.SIGKILL)


def test_a_reused_process_number_is_not_the_job(env, local, gate):
    """作业早就没了，它的进程号给了别的进程（或者主机重启过）：那个进程不动，接着做。"""
    rid = _orphan(env, local, gate)
    work = _work(env, rid)
    pid, (boot, born) = int((work / "pid").read_text()), (work / "ident").read_text().splitlines()
    os.killpg(pid, signal.SIGKILL)
    time.sleep(1.1)                                         # macOS 上启动时刻只精确到秒
    stranger = subprocess.Popen(["sleep", "120"], cwd="/", start_new_session=True)
    try:
        (work / "pid").write_text(f"{stranger.pid}\n")
        h = jobs.handles(env.store.run_dir(rid))["job"]
        assert jobs.reconcile(h) == "stopped", "启动时刻不一样"
        (work / "ident").write_text(f"另一次开机\n{born}\n")
        assert jobs.reconcile(h) == "stopped", "主机重启过"
        gate.open(2)
        assert _actions(local.recover()) == {rid: "resumed"} and _states(env, rid)[0] == "succeeded"
        assert stranger.poll() is None
    finally:
        stranger.kill()
        stranger.wait()


# 一个作业：组长先退出，留下的成员工作目录在作业目录里，或者不在；还有不理会中断信号的
GROUP = jobs._BEGIN + 'begin "$0"; cd "$1"; sh -c \'trap "" INT; sleep 60\' & sleep "$2"'


@pytest.fixture()
def group(tmp_path):
    """在 tmp_path/job 里起一个作业的进程组，返回 (句柄, 进程组号)。"""
    made = []

    def start(where, leader_s):
        job = tmp_path / "job"
        job.mkdir()
        p = subprocess.Popen(["sh", "-c", GROUP, str(job), str(where or job), str(leader_s)], cwd="/", start_new_session=True)
        made.append(p)
        wait_for((job / "pid").exists, "作业报出进程号")
        if not leader_s:
            p.wait()
        return {"host": "localhost", "machine": socket.gethostname(), "job": str(job), "path": job / "remote.json"}, p.pid
    yield start
    for p in made:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        p.wait()


def test_the_whole_group_must_be_gone(group, tmp_path, monkeypatch):
    """组长听话退出了，组里还有不理会中断信号的：等到宽限期，强制，一个不剩了才算停。显卡这时才放，而且只放自己占的。"""
    monkeypatch.setattr(jobs, "KILL_GRACE_S", 1.0)
    h, pid = group(None, 60)
    locks = [tmp_path / "gpu0", tmp_path / "gpu1"]
    for lock, owner in zip(locks, (h["job"], "/别的作业")):
        lock.mkdir()
        (lock / "job").write_text(f"{owner}\n")
    (tmp_path / "job" / "gpu_lock").write_text(f"{locks[0]}\n")
    assert jobs.reconcile(h) == "running"
    jobs.stop(h)
    os.waitpid(pid, 0)
    with pytest.raises(ProcessLookupError):
        os.killpg(pid, 0)
    assert (tmp_path / "job" / "exit_code").read_text() == "137\n" and [x.exists() for x in locks] == [False, True]
    (tmp_path / "job" / "gpu_lock").write_text(f"{locks[1]}\n")
    jobs.stop(h)
    assert locks[1].exists(), "预留标记已经是别的作业的了"


def test_a_job_is_interrupted_only_once(tmp_path):
    """断线重试、再执行一次 recover，都会再停它一遍：中断信号只发一次，不打断它正在保存的检查点。"""
    script = jobs._BEGIN + 'begin "$0"; cd "$0"; trap "echo x >> ints" INT; for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do sleep 0.1; done'
    p = subprocess.Popen(["sh", "-c", script, str(tmp_path)], start_new_session=True)
    wait_for((tmp_path / "pid").exists, "作业报出进程号")
    h = {"host": "localhost", "machine": socket.gethostname(), "job": str(tmp_path)}
    first = threading.Thread(target=jobs.stop, args=(h,))
    first.start()
    wait_for((tmp_path / "ints").exists, "收到中断信号")
    jobs.stop(h)
    first.join()
    p.wait()
    assert (tmp_path / "ints").read_text() == "x\n" and (tmp_path / "exit_code").exists()


def test_members_left_behind_by_the_leader(group):
    """组长退出了，组里还有成员：它们的工作目录在作业目录里，就是它；不在，就说不准。"""
    h, pid = group(None, 0)
    assert jobs.reconcile(h) == "running"


def test_members_that_do_not_look_like_the_job(group):
    h, pid = group("/", 0)
    for look in (jobs.reconcile, jobs.stop):
        with pytest.raises(JobUnconfirmed, match="说不清") as e:
            look(h)
        assert not e.value.again
    os.killpg(pid, 0)                                       # 没有动它


# ---------------------------------------------------------------------------------------------- 谁在执行
def test_a_lease_held_on_another_host(env, local, gate):
    """别的主机上的 worker 看不到进程，看租约：没过期就不碰，过期了才接手。"""
    gate.open(2)
    rid = runner.submit(env.store, local.principal, _spec(gate))["run_id"]
    env.store.update_run(rid, status="running")
    env.store.upsert_attempt(rid, 1, status="running", worker_pid=4242, host="另一台主机", heartbeat_at=utcnow())
    assert local.recover() == []
    for again in (local.retry, lambda r: runner.execute(env.store, local.principal, r),
                  lambda r: env.svc("platform").confirm_stopped(r, "它停了")):
        with pytest.raises(runner.RunBusy, match="另一台主机"):
            again(rid)
    env.store.upsert_attempt(rid, 1, heartbeat_at="2026-12-10T00:00:00.000Z")
    assert _actions(local.recover()) == {rid: "resumed"} and env.store.run(rid)["status"] == "succeeded"


def test_only_the_worker_renews_its_lease(env, local, gate, monkeypatch):
    """写事件不算续租：取消、恢复这些是别的进程写的。执行的时候一直在续，别的进程续不了。"""
    old = "2026-12-10T00:00:00.000Z"
    env.store.upsert_attempt("r", 1, status="running", worker_pid=os.getpid() + 1, host=socket.gethostname(), heartbeat_at=old)
    env.store.add_event("r", 1, "run.cancel_requested")
    env.store.renew_lease("r", 1)
    assert env.store.attempts("r")[0]["heartbeat_at"] == old
    monkeypatch.setattr(runner, "RENEW_S", 0.05)
    beats = set()

    def renew(run_id, attempt, real=env.store.renew_lease):
        real(run_id, attempt)
        beats.add(env.store.attempts(run_id)[0]["heartbeat_at"])
        if len(beats) == 3:
            gate.open()
    monkeypatch.setattr(env.store, "renew_lease", renew)
    assert local.run(_spec(gate))["result"]["status"] == "succeeded" and len(beats) >= 3


def test_a_worker_nobody_reaped_is_not_alive():
    p = subprocess.Popen(["true"])
    wait_for(lambda: subprocess.run(["ps", "-o", "stat=", "-p", str(p.pid)], capture_output=True, text=True).stdout.startswith("Z"), "成了僵尸")
    assert _alive(p.pid) and not runner._pid_alive(p.pid)
    p.wait()
    assert runner._pid_alive(os.getpid())


@pytest.mark.parametrize("retried", [True, False])
def test_a_late_result_is_not_taken(env, local, gate, retried):
    """旧尝试的 worker 没有死，只是停住了；人工确认之后（也许又重跑了一遍）它醒过来交结果：不收，留痕。"""
    rid, pid = _start(env, local, gate)
    os.kill(pid, signal.SIGSTOP)
    gate.open(1)
    with env.store.tx() as c:                               # 当它在另一台主机上：租约早就过期了
        c.execute("UPDATE attempts SET host='另一台主机', heartbeat_at='2026-12-10T00:00:00.000Z' WHERE run_id=?", (rid,))
    wait_for(lambda: jobs.reconcile(jobs.handles(env.store.run_dir(rid))["job"]) == "stopped", "作业自己跑完")
    assert env.svc("platform").confirm_stopped(rid, "那台机器关了")["status"] == "failed"
    if retried:
        gate.open(2)
        assert local.retry(rid)["status"] == "succeeded"
    before, nodes = env.store.run(rid), env.store.node_runs(rid)
    os.kill(pid, signal.SIGCONT)
    assert reap(pid) in (0, None)
    assert env.store.run(rid) == before and env.store.node_runs(rid) == nodes
    (late,) = _events(env, rid, "attempt.late_result")
    assert late["attempt"] == 1 and late["payload"] == {"current_attempt": 2 if retried else 1, "status": before["status"]}
    assert [n["attempt"] for n in nodes if n["status"] == "succeeded"] == ([2] if retried else [])


# ---------------------------------------------------------------------------------------------- 迁移前的检查，与给人看的话
def test_migration_looks_at_the_jobs(env, remote, gate, tmp_path):
    """运行已经记成失败，作业却还没有确认停止：迁移之前也要先弄清楚。确认停了的不算。"""
    rid, other = _orphan(env, remote.res, gate), Gate(tmp_path / "other")
    remote.gpus("3, 5\n4, 5\n")
    other.open()
    assert remote.res.run(_spec(other))["result"]["status"] == "succeeded"
    with env.store.tx() as c:
        c.execute("UPDATE runs SET status='failed' WHERE run_id=?", (rid,))
    (row,) = migrations.unsettled_runs(env.store.conn)
    assert (row["run_id"], row["state"]) == (rid, "unknown") and HOST in row["why"]
    with pytest.raises(ValueError, match=f"还在跑.*cyber retry {rid}"):
        env.svc("platform").confirm_stopped(rid, "看过了")
    jobs.stop(jobs.handles(env.store.run_dir(rid))["job"])
    assert env.svc("platform").confirm_stopped(rid, "看过了")["status"] == "failed"
    assert migrations.unsettled_runs(env.store.conn) == []


def test_everyone_says_what_to_do_next(env, remote, gate, capsys):
    """一个运行失联了：命令行、代理的工具都说清楚怎么回事、下一步执行什么。"""
    rid = _orphan(env, remote.res, gate)

    def cyber(*args):
        cli.main(["--home", str(env.home), "--session", "test", *args])
        return capsys.readouterr().out
    with remote.down():
        assert f"{rid}  失联：" in (said := cyber("recover")) and said.strip().endswith("cyber --session test recover")
        assert said.strip().split("：", 1)[1] in cyber("status", rid)
        t0 = time.monotonic()
        out = call_tool(remote.res, "run_wait", {"run_id": rid, "timeout_s": 60})["result"]
        assert time.monotonic() - t0 < 30 and out["timed_out"] is False and out["status"] == "running"
        assert out["needs_action"].endswith("cyber --session test recover")
        assert call_tool(remote.res, "run_status", {"run_id": rid})["result"]["needs_action"] == out["needs_action"]
        sid = S.create(env.store, remote.res.principal, "训练", "m")
        S.update(env.store, sid, meta={"runs": [rid]})
        assert follow(remote.res, None, sid)["text"] == out["needs_action"], "自带代理也不一直等"
    gate.open()
    assert f"{rid}  接着做了（succeeded）" in cyber("recover")
    assert cyber("recover") == "没有要恢复的运行\n"
    assert "needs_action" not in call_tool(remote.res, "run_status", {"run_id": rid})["result"]


def test_the_command_to_confirm(env, remote, gate, capsys):
    rid = _orphan(env, remote.res, gate)
    with remote.down():
        cli.main(["--home", str(env.home), "--as", "platform", "recover", "--confirm-stopped", rid, "--reason", "那台机器报废了"])
    assert f"cyber retry {rid}" in capsys.readouterr().out and env.store.run(rid)["status"] == "failed"
    with pytest.raises(SystemExit) as e:
        cli.main(["--home", str(env.home), "recover", "--confirm-stopped", rid, "--reason", "x"])
    assert e.value.code == 3
