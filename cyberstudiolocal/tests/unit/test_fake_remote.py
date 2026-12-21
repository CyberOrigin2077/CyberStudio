"""假远程主机（tests/fake_remote.py）：远程作业经它走平台的正式路径，登录环境与平台进程分得开，故障开得起、清得掉，收尾不误伤。"""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from cyberstudio.ops import jobs
from tests.fake_remote import HOST, FakeRemote, reap, wait_for

ROOT = Path(__file__).resolve().parents[2]
MAN = ROOT / "fixtures/manifests/ext_slow_job.json"
SCRIPT = ROOT / "fixtures/adapters/slow_job_cli.py"


def _register(remote, **kw):
    """执行环境登记到假主机，再登记慢作业的清单；返回提交运行的科研身份。"""
    remote.register(**kw)
    man = json.loads(MAN.read_text()) | {"entrypoint": f"cmd:python {SCRIPT}"}
    assert remote.env.svc("platform").register(man, base_dir=MAN.parent)["ok"]
    return remote.env.svc("researcher")


def _spec(inputs=None, **config):
    return {"schema_version": "RunSpec.v1", "title": "远程慢作业", "pipeline": "test",
            "nodes": [{"id": "job", "op": "ext.test.slow-job", "inputs": inputs or {}, "config": config}]}


def _events(env, run_id, type_):
    return [e for e in env.store.events(run_id) if e["type"] == type_]


# ------------------------------------------------------------------ 平台的正式路径
def test_a_remote_job_runs_to_the_end(env, fake_remote, tmp_path, monkeypatch):
    """登记执行环境 → 登记清单 → 提交运行：输入送过去，输出与日志取回来，每一次连接进的都是假 ssh。"""
    issued, run = [], subprocess.run

    def spy(cmd, *a, **kw):
        issued.append(cmd[0])
        return run(cmd, *a, **kw)

    monkeypatch.setattr(subprocess, "run", spy)
    code = tmp_path / "code"
    code.mkdir()
    (code / "provider.py").write_text("# 要同步到主机的代码\n")
    fake_remote.gpus("0, 9000\n1, 5\n")                 # 0 号卡别人在用
    res = _register(fake_remote, sync=[{"src": str(code), "dst": "code"}],
                    env={"JOB_GREETING": "你好", "CUDA_VISIBLE_DEVICES": "auto"})
    note = env.store.put_artifact(kind="HumanEpisode", payload={"text": "输入"}, run_id="", attempt=0, node="ext",
                                  output_name="note", evidence_kind="fixture", provenance={}, emit_event=False)
    r = res.run(_spec(steps=3, inputs={"note": f"artifact:{note['artifact_id']}"}))["result"]
    assert r["status"] == "succeeded", r.get("failure")

    job, work = fake_remote.work / "jobs" / r["run_id"] / "job-a1", env.store.run_dir(r["run_id"]) / "work" / "job-a1"
    doc = env.store.read_json(r["outputs"]["job.result"])
    assert doc["note_path"] == str(job / "inputs" / "note") and doc["note_bytes"] == note["byte_length"]
    assert doc["greeting"] == "你好" and doc["gpu"] == "1"
    assert (fake_remote.work / "code" / "provider.py").exists(), "提交前同步登记的代码目录"
    assert (work / "exit_code").read_text().strip() == "0" and (work / "out" / "outputs.json").exists()
    assert _events(env, r["run_id"], "job.launched")[0]["payload"]["host"] == HOST

    # 平台每执行一次 ssh 或 rsync，假 ssh 就记一行：没有一次漏到真的 ssh 去
    assert shutil.which("ssh") == str(fake_remote.bin / "ssh")
    calls = fake_remote.calls()
    assert len(calls) == sum(c in ("ssh", "rsync") for c in issued) > 0
    assert any("rsync" in c["argv"] for c in calls) and any(c["script"] for c in calls)
    assert [s["cwd"] for s in fake_remote.started()] == [str(job)]
    wait_for(lambda: not fake_remote.live_jobs(), "作业的进程退出")
    assert fake_remote.locks() == []


def test_a_worker_rides_out_a_lost_connection_and_cancels(env, fake_remote):
    """worker 是另一个进程，同样走假主机：断线期间作业照跑，恢复之后接着收进度；取消能停掉主机上的作业。"""
    fake_remote.gpus("3, 5\n")
    res = _register(fake_remote, env={"CUDA_VISIBLE_DEVICES": "auto"})
    sub = res.run(_spec(steps=600, step_s=0.1), detach=True)
    rid = sub["run_id"]
    wait_for(lambda: _events(env, rid, "node.progress"), "第一条进度")
    (job,) = fake_remote.live_jobs()
    assert job.dir == fake_remote.work / "jobs" / rid / "job-a1" and fake_remote.locks() == ["gpu3"]
    assert {c["caller"] for c in fake_remote.calls("STATE")} == {sub["detached_pid"]}, "连主机的是 worker，不是测试进程"

    with fake_remote.down() as fault:
        wait_for(lambda: fault.hits >= 5, "连着几次连不上")
        assert env.store.run(rid)["status"] == "running" and fake_remote.live_jobs() == [job]
    seen = len(_events(env, rid, "node.progress"))
    wait_for(lambda: len(_events(env, rid, "node.progress")) > seen, "恢复之后的进度")

    assert res.cancel(rid)["status"] == "cancel_requested"
    reap(sub["detached_pid"])
    assert env.store.run(rid)["status"] == "cancelled" and _events(env, rid, "job.killed")
    assert (job.dir / "out" / "interrupted").exists(), "作业收到的是中断信号"
    assert fake_remote.live_jobs() == [] and fake_remote.locks() == []
    assert len(fake_remote.started()) == 1


def test_the_job_survives_a_platform_killed_right_after_launch(env, fake_remote):
    """启动脚本执行完，worker 就被杀：平台还不知道作业起来了，主机上的作业照样在跑。"""
    res = _register(fake_remote)
    fault = fake_remote.kill_platform_after()
    sub = res.run(_spec(steps=600, step_s=0.1), detach=True)
    assert reap(sub["detached_pid"]) in (-signal.SIGKILL, None)
    rid = sub["run_id"]
    assert env.store.run(rid)["status"] == "running" and not _events(env, rid, "job.launched")
    (job,) = fake_remote.live_jobs()
    assert job.dir == fake_remote.work / "jobs" / rid / "job-a1"
    progress = job.dir / "out" / "progress.jsonl"
    wait_for(progress.exists, "作业的进度文件")
    size = progress.stat().st_size
    wait_for(lambda: progress.stat().st_size > size, "作业继续往下跑")
    # 这时 recover 会接回它：见 test_recovery.py

    assert fault.hits == 1                              # 只生效一次，之后恢复正常
    assert res.run(_spec())["result"]["status"] == "succeeded"


def test_a_lost_reply_to_the_launch_does_not_launch_twice(fake_remote, monkeypatch):
    """启动成功而回执丢了：平台按断线重试，启动脚本执行了两次，作业只起一个。"""
    monkeypatch.setattr(jobs, "RETRY_WAIT_S", 0.0)
    res = _register(fake_remote)
    fake_remote.drop_reply_on("setsid -f", times=1)
    r = res.run(_spec())["result"]
    assert r["status"] == "succeeded", r.get("failure")
    assert [(c["exit"], c["faults"]) for c in fake_remote.calls("setsid -f")] == [(255, ["drop"]), (0, [])]
    assert len(fake_remote.started()) == 1


# ------------------------------------------------------------------ 主机
def test_the_login_environment_belongs_to_the_host(fake_remote, monkeypatch):
    for k in ("CYBER_TOKEN", "X_SERVICE_TOKEN", "SSH_AUTH_SOCK", "X_PLATFORM_ONLY"):
        monkeypatch.setenv(k, "平台进程的值")
    login = fake_remote.login_env(TZ="Asia/Shanghai")
    assert set(login) == {"HOME", "USER", "LOGNAME", "SHELL", "LANG", "PATH", "SSH_CONNECTION", "SSH_CLIENT",
                          "SSH_AUTH_SOCK", "X_SERVICE_TOKEN", "TZ"}
    assert login["PATH"].split(os.pathsep)[0] == str(fake_remote.bin)
    out = jobs.Remote(HOST).sh(f"{sys.executable} -I -c 'import json, os; print(json.dumps(dict(os.environ)))'").stdout
    seen = json.loads(out)
    assert {k: seen.get(k) for k in login} == login
    # 除了 shell 与系统自己加的几个，没有别的
    assert set(seen) - set(login) <= {"PWD", "OLDPWD", "SHLVL", "_", "__CF_USER_TEXT_ENCODING", "LC_CTYPE"}


def test_commands_go_through_a_shell_and_every_call_is_logged(fake_remote):
    """跟真 ssh 一样，命令行参数用空格拼起来交给主机上的 shell；每次调用记一行。"""
    p = subprocess.run(["ssh", "-T", "-oBatchMode=yes", "-o", "ConnectTimeout=15", HOST, "echo", "a  b", "$HOME;", "exit", "5"],
                       stdin=subprocess.DEVNULL, capture_output=True, text=True)
    assert (p.returncode, p.stdout) == (5, f"a b {fake_remote.home}\n")
    assert jobs.Remote(HOST).sh("pwd; exit 3").returncode == 3
    first, second = fake_remote.calls()
    assert first["argv"][-4:] == ["a  b", "$HOME;", "exit", "5"] and first["script"] is None and first["exit"] == 5
    assert second["argv"][-2:] == ["bash", "-s"] and second["script"] == "pwd; exit 3" and second["exit"] == 3
    assert first["caller"] == second["caller"] == os.getpid() and first["at"] <= second["at"]


def test_setsid_detaches_with_default_signals(fake_remote):
    """立刻返回，另起会话与进程组；启动它的 shell 就算忽略中断信号（测试在后台跑时会这样），作业也不忽略。"""
    job = fake_remote.work / "jobs" / "run_x" / "job-a1"
    job.mkdir(parents=True)
    probe = ("import json, os, signal, time; "
             "row = [os.getpid(), os.getpgid(0), os.getsid(0), signal.getsignal(signal.SIGINT) is signal.default_int_handler]; "
             "open('tmp', 'w').write(json.dumps(row)); os.rename('tmp', 'probe'); time.sleep(120)")
    p = jobs.Remote(HOST).sh(f"cd {job}; trap '' INT; setsid -f {sys.executable} -I -c \"{probe}\" > log 2>&1 < /dev/null")
    assert p.returncode == 0, p.stderr
    wait_for((job / "probe").exists, "作业起来")
    pid, pgid, sid, interruptible = json.loads((job / "probe").read_text())
    assert pid == pgid == sid == fake_remote.started()[0]["pid"] and interruptible
    (job / "pid").write_text(f"{pid}\n")
    assert [j.pgid for j in fake_remote.live_jobs()] == [pid], "启动它的 ssh 返回之后，作业还活着"


# ------------------------------------------------------------------ 故障
def test_faults_take_effect_and_clear(fake_remote, tmp_path):
    host, mark = jobs.Remote(HOST), tmp_path / "mark"

    def sh(text=""):
        mark.unlink(missing_ok=True)
        p = host.sh(f"touch {mark}; echo 回执 {text}")
        return p.returncode, bool(p.stdout), mark.exists()

    ok, not_run, unheard = (0, True, True), (255, False, False), (255, False, True)
    assert sh() == ok
    fault = fake_remote.down()                          # 全部失败：不执行，rsync 也一样
    assert sh() == not_run and fault.hits == 1
    (tmp_path / "f").write_text("x")
    p = subprocess.run(["rsync", "-a", "-e", "ssh", str(tmp_path / "f"), f"{HOST}:{fake_remote.work}/f"], capture_output=True)
    assert p.returncode in jobs.RSYNC_TRANSIENT and not (fake_remote.work / "f").exists() and fault.hits == 2
    fault.clear()
    assert sh() == ok and fault.hits == 2

    with fake_remote.fail_on("甲", "乙"):               # 命中即失败：没命中的照常
        assert [sh("甲"), sh("乙"), sh("丙")] == [not_run, not_run, ok]
    assert sh("甲") == ok

    with fake_remote.drop_reply_on("甲"):               # 丢回执：做了，但没有回音
        assert [sh("甲"), sh("丙")] == [unheard, ok]
    assert sh("甲") == ok

    fake_remote.down(times=2)                           # 只生效 N 次
    assert [sh(), sh(), sh()] == [not_run, not_run, ok]

    fake_remote.down()
    fake_remote.drop_reply_on("甲")
    fake_remote.heal()                                  # 一次全清
    assert sh("甲") == ok
    with pytest.raises(ValueError, match="字样"):
        fake_remote.fail_on()


def test_the_platform_retries_a_connection_that_comes_back(fake_remote, tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "RETRY_WAIT_S", 0.0)
    host = jobs.Remote(HOST)
    fake_remote.down(times=2)
    assert host.must("echo ok") == "ok\n" and [c["exit"] for c in fake_remote.calls()] == [255, 255, 0]
    fake_remote.heal()
    fake_remote.fail_on("rsync --server", times=1)      # rsync 没有脚本，按它的远程命令行认
    (tmp_path / "f").write_text("x")
    host.push_file(tmp_path / "f", f"{fake_remote.work}/f")
    assert (fake_remote.work / "f").read_text() == "x" and [c["exit"] for c in fake_remote.calls("rsync")] == [255, 0]
    fake_remote.down()
    with pytest.raises(jobs.JobError, match="退出码 255"):
        host.must("echo ok")
    assert len(fake_remote.calls()) == 5 + jobs.RETRIES


# ------------------------------------------------------------------ 保护与收尾
@pytest.fixture()
def other(env, tmp_path, monkeypatch):
    """再装一台，由测试自己收尾：看它该失败的时候会不会失败。"""
    fr = FakeRemote(tmp_path / "other", env)
    fr.install(monkeypatch)
    yield fr
    with contextlib.suppress(pytest.fail.Exception):    # 测试中途失败时，也不留下进程
        fr.close(patience=1.0)


def test_without_the_fake_ssh_the_test_fails_at_once(env, tmp_path):
    fr = FakeRemote(tmp_path / "not-installed", env)
    with pytest.raises(pytest.fail.Exception, match="假 ssh 没有装好"):
        fr.register()
    assert env.svc().runtime_envs() == []


def test_the_test_process_is_never_killed(other):
    res = _register(other)
    other.kill_platform_after()
    r = res.run(_spec())["result"]                      # 没有 detach：调 ssh 的就是 pytest 自己
    assert r["status"] == "failed" and "不是平台的 worker" in r["failure"]["message"]
    assert other.started() == []
    with pytest.raises(pytest.fail.Exception, match="不是平台的 worker"):
        other.close()


def test_a_real_looking_host_is_refused(other):
    p = jobs.Remote("gpu-server.test").sh("echo hi")
    assert p.returncode not in (0, 255) and p.stdout == ""
    with pytest.raises(pytest.fail.Exception, match="不是虚构的主机名"):
        other.close()


def test_closing_stops_what_the_test_left_and_nothing_else(env, other):
    """收尾停掉留下的 worker 与作业；认不出来的进程、没执行完的 ssh 不动，让测试失败。"""
    res, host = _register(other), jobs.Remote(HOST)
    sub = res.run(_spec(steps=600, step_s=0.1), detach=True)
    wait_for(lambda: _events(env, sub["run_id"], "node.progress"), "第一条进度")
    os.kill(sub["detached_pid"], signal.SIGSTOP)        # 停住的 worker 不会自己退出
    orphan, unlisted, foreign = (other.work / "jobs" / "run_x" / f"job-a{i}" for i in (1, 2, 3))
    for d in (orphan, unlisted, foreign):
        d.mkdir(parents=True)
    # 组长退出了、组里还有成员：成员的工作目录在作业目录里，认得出
    host.sh(f"cd {orphan}; setsid -f sh -c 'echo $$ > pid; sleep 120 & exit 0' > log 2>&1 < /dev/null")
    wait_for(lambda: len(other.live_jobs()) == 2, "两个作业")
    # 下面三样认不出，或说不清
    host.sh(f"cd {unlisted}; setsid -f sleep 120 > log 2>&1 < /dev/null")                      # 起了作业，没有 pid 文件
    stranger = subprocess.Popen(["sleep", "120"], cwd="/", start_new_session=True)             # pid 文件指着不相干的进程
    (foreign / "pid").write_text(f"{stranger.pid}\n")
    pending = subprocess.Popen(["ssh", HOST, "bash", "-s"], stdin=subprocess.PIPE)             # 还在等脚本
    try:
        with pytest.raises(pytest.fail.Exception) as e:
            other.close(patience=1.0)
        for said in (f"进程组 {stranger.pid} 不像是本测试的", f"作业 {other.started()[-1]['pid']} 还活着，但没有 pid 文件", "ssh 还没执行完"):
            assert said in str(e.value)
        assert stranger.poll() is None and pending.poll() is None, "认不出来的不动"
    finally:
        stranger.kill()
        stranger.wait()
        pending.communicate(b"exit 0\n")
    wait_for(lambda: not other.live_jobs(), "留下的作业结束")
    with pytest.raises(ProcessLookupError):             # worker 停了，也收了尸
        os.kill(sub["detached_pid"], 0)
    (unlisted / "pid").write_text(f"{other.started()[-1]['pid']}\n")
    other.close()                                       # 都说得清了，收尾通过
    assert other.live_jobs() == []
