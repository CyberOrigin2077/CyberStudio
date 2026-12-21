"""作业的环境变量：白名单、密钥的授权与引用、打码、文件权限（ops/jobenv.py）。

本机、本机后台（localhost）、ssh（假远程主机，tests/fake_remote.py）三条路径各跑一遍。密钥都是虚构的：放进平台进程的环境里，
作业只交回变量名与每个值的摘要，测试据此判断哪些到了作业手里。Sim2Sim 的封存评测子进程见 tests/sim2sim/test_job_env.py。
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import random
import secrets
import sqlite3
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from cyberstudio import cli, onboard
from cyberstudio.agent import models
from cyberstudio.ops import jobenv, jobs
from cyberstudio.ops.common import OpFailure
from cyberstudio.ops.jobenv import JobEnv, Mask
from cyberstudio.registry import validate_manifest
from cyberstudio.security import PermissionDenied
from cyberstudio.store import Store
from tests.fake_remote import HOST, kill_worker, reap, wait_for

ROOT = Path(__file__).resolve().parents[2]
WHERE = ["本机", "localhost", "ssh"]
# 平台进程里的密钥与位置：一个都不该到作业手里
FORBIDDEN = {"CYBER_TOKEN": "fake-platform-token-1111", "CYBER_VAULT": "/fake/vault-1111", "CYBER_HOME": "/fake/home-1111",
             "SIM2SIM_VAULT": "/fake/sealed-1111", "MIMO_API_KEY": "fake-model-key-1111", "X_SERVICE_TOKEN": "fake-service-token-1111",
             "SSH_AUTH_SOCK": "/fake/agent-1111.sock", "SSH_CONNECTION": "fake-ssh-1111", "X_PLATFORM_ONLY": "fake-plain-value-1111"}
KEY = "fake-job-key-2222-'\"$(id)\\ 密\n末行 x"      # 授权给作业的密钥：有引号、空格、反斜杠、中文与换行，考一考转义
SHELL_OWN = {"PWD", "OLDPWD", "SHLVL", "_", "__CF_USER_TEXT_ENCODING"}      # shell 与系统自己加的

PROBE = r"""
import hashlib, json, os, pathlib, sys, time
spec = json.loads(pathlib.Path(sys.argv[sys.argv.index("--input") + 1]).read_text())
cfg, out = spec["config"], pathlib.Path(spec["output_dir"])
said = " ".join(os.environ.get(n, "") for n in cfg["tell"] or [])
if said:
    print("标准输出", said, flush=True)
    print("标准错误", said, file=sys.stderr, flush=True)
    (out / "progress.jsonl").write_text(json.dumps({"fraction": 0.5, "message": said}) + "\n")
time.sleep(cfg["sleep"])
if cfg["fail"]:
    print(said + "." * 395, file=sys.stderr)
    sys.exit(7)
(out / "seen.json").write_text(json.dumps({n: hashlib.sha256(os.fsencode(v)).hexdigest() for n, v in os.environ.items()}))
(out / "outputs.json").write_text(json.dumps({
    "outputs": {"seen": {"path": "seen.json", "summary": {"note": said}}}, "evidence_kind": "sim",
    "metrics": {"m.said": said, "m." + said: 1.0}, "metric_units": {"m.said": said},
    "events": [{"seq": 1, "type": "log", "payload": {"message": said}}]}))
"""


def sha(value: str) -> str:
    return hashlib.sha256(os.fsencode(value)).hexdigest()


def text_of(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def files_with(home: Path, *values: str) -> list[str]:
    """实验库目录里（库文件与 -wal 在内），哪些文件里有这些值。JSON 里转义过的样子也算。"""
    needles = {f.encode() for v in values for f in (v, json.dumps(v)[1:-1], json.dumps(v, ensure_ascii=False)[1:-1])}
    return [str(p.relative_to(home)) for p in sorted(home.rglob("*")) if p.is_file() and any(n in p.read_bytes() for n in needles)]


class World:
    """一个登记好探针实现的实验库。平台身份先取好：之后环境里的 CYBER_TOKEN 是虚构的。"""

    def __init__(self, env, fake, tmp_path):
        self.env, self.store, self.fake, self.tmp = env, env.store, fake, tmp_path
        self.plat, self.res = env.svc("platform"), env.svc("researcher")
        self.script = tmp_path / "probe.py"
        self.script.write_text(PROBE)
        self.manifest = {
            "schema_version": "AlgorithmManifest.v1", "algorithm_id": "ext.test.probe", "version": "0.1.0", "owner": "t",
            "entrypoint": f"cmd:python {self.script}", "outputs": {"seen": "Seen"}, "runtime": {"env": "jobenv"},
            "config": {"tell": {"type": "array", "default": []}, "sleep": {"type": "number", "default": 0},
                       "fail": {"type": "boolean", "default": False}},
            "deterministic": False, "code_paths": [str(self.script)]}
        assert self.plat.register(self.manifest)["ok"]

    def set(self, where="本机", **kw):
        """登记执行环境 jobenv。"""
        self.fake.check()
        over = {"本机": {}, "localhost": {"host": "localhost", "workdir": str(self.tmp / "host"), "poll_s": 0.1},
                "ssh": {"host": HOST, "workdir": str(self.fake.work), "poll_s": 0.1}}[where]
        return self.plat.set_runtime_env("jobenv", sys.executable, **(over | kw))

    def run(self, op="ext.test.probe", **config) -> dict:
        return self.res.run({"nodes": [{"id": "n", "op": op, "config": config}]})["result"]

    def seen(self, result) -> dict[str, str]:
        """作业看到的变量：名字 → 值的摘要。"""
        assert result["status"] == "succeeded", result.get("failure")
        return self.store.read_json(result["outputs"]["n.seen"])

    def work(self, run_id, attempt=1) -> Path:
        return self.store.run_dir(run_id) / "work" / f"n-a{attempt}"


@pytest.fixture()
def world(env, fake_remote, tmp_path, monkeypatch):
    w = World(env, fake_remote, tmp_path)
    for k, v in FORBIDDEN.items():
        monkeypatch.setenv(k, v)
    for k in ("MY_JOB_KEY", "X_PASSED", "X_ABSENT", "OPENAI_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    return w


@pytest.fixture()
def key(world, monkeypatch):
    """平台进程里有一把给作业用的密钥，也授权给了执行环境 jobenv。"""
    monkeypatch.setenv("MY_JOB_KEY", KEY)
    world.plat.grant_secret("MY_JOB_KEY", "jobenv")
    return world


# ---------------------------------------------------------------------------------------------- 白名单
def test_every_path_gives_the_job_the_same_list(world, monkeypatch):
    """三条路径：平台与主机的密钥一个都到不了；除了执行主机自己的几样，作业看到的名单一样。"""
    monkeypatch.setenv("X_PASSED", "平台进程的值")
    world.fake.login_env(X_PASSED="主机的值", X_HOST_ONLY="主机自己的别的变量")
    seen = {}
    for where in WHERE:
        world.set(where, env={"JOB_GREETING": "你 好'$HOME'\n第二行"}, pythonpath=["/a/b", "/c"], pass_env=["X_PASSED", "X_ABSENT"])
        seen[where] = world.seen(world.run())
    mine = {"CYBER_ADAPTER", "CYBER_RUN_ID", "CYBER_ROLE", "JOB_GREETING", "PYTHONPATH", "X_PASSED"}
    for where, got in seen.items():
        own = set(got) - set(jobenv.HOST_VARS) - SHELL_OWN
        assert own == mine, where
        assert not {sha(v) for v in FORBIDDEN.values()} & set(got.values()), f"{where}：密钥的值换了名字进来"
        assert not {sha(v) for k, v in world.fake.login_env().items() if k not in jobenv.HOST_VARS and k != "X_PASSED"} & set(got.values())
        assert got["JOB_GREETING"] == sha("你 好'$HOME'\n第二行") and got["PYTHONPATH"] == sha("/a/b:/c")
        assert got["CYBER_ROLE"] == sha("researcher") and got["CYBER_ADAPTER"] == sha("1")
        host = world.fake.login_env() if where == "ssh" else os.environ
        assert got["X_PASSED"] == sha(host["X_PASSED"]), "值取执行主机自己的"
        for n in jobenv.HOST_VARS:
            assert got.get(n) == (sha(host[n]) if n in host else None) or n == "LC_CTYPE", (where, n)
    for place in (world.env.home, world.fake.work, world.tmp / "host"):
        assert files_with(place, *FORBIDDEN.values()) == [], "实验库与主机的作业目录里都没有"


def test_without_a_runtime_env_the_list_is_the_same(world, monkeypatch):
    """清单没有点名执行环境（用平台自己的解释器）：也是白名单，不继承平台进程的 PYTHONPATH。"""
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(["/fake/inherited", os.environ.get("PYTHONPATH", "")]))
    man = world.manifest | {"algorithm_id": "ext.test.bare", "runtime": {}}
    assert world.plat.register(man)["ok"]
    got = world.seen(world.run(op="ext.test.bare"))
    assert set(got) - set(jobenv.HOST_VARS) - SHELL_OWN == {"CYBER_ADAPTER", "CYBER_RUN_ID", "CYBER_ROLE"}


def test_gpu_reaches_the_job(world):
    world.set("ssh", env={"CUDA_VISIBLE_DEVICES": "auto"})
    assert not {"CUDA_VISIBLE_DEVICES", "CYBER_GPU"} & set(world.seen(world.run())), "主机上没有显卡：auto 这个字样不交给作业"
    world.fake.gpus("0, 9000\n3, 5\n5, 2\n")
    got = world.seen(world.run())
    assert got["CUDA_VISIBLE_DEVICES"] == got["CYBER_GPU"] == sha("3"), "编号最小的空闲卡"
    world.set("本机", env={"CUDA_VISIBLE_DEVICES": "1"})
    got = world.seen(world.run())
    assert got["CUDA_VISIBLE_DEVICES"] == sha("1") and "CYBER_GPU" not in got


def test_odd_things_in_the_login_environment_stay_out(world):
    """unset 去不掉的：导出的函数、只读的变量、名字不是标识符的；还有带换行的值、会让 shell 改变行为的开关。"""
    hook = world.tmp / "hook.sh"
    hook.write_text("declare -rx X_READONLY=3\nexport X_FROM_HOOK=4\n")
    world.fake.login_env(**{"BASH_FUNC_shout%%": "() {  echo hi\n}", "a.b": "点", "a-b": "横", "X_LINES": "一\nPATH=/evil\n二",
                            "SHELLOPTS": "braceexpand:hashall:xtrace", "BASH_ENV": str(hook), "IFS": "x", "X TWO": "空格"})
    world.set("ssh", env={"JOB_GREETING": "好"})
    got = world.seen(world.run())
    assert set(got) - set(jobenv.HOST_VARS) - SHELL_OWN == {"CYBER_ADAPTER", "CYBER_RUN_ID", "CYBER_ROLE", "JOB_GREETING"}
    assert got["PATH"] == sha(world.fake.login_env()["PATH"])


def test_a_host_that_hides_its_environment_is_not_used(world):
    """看不到登录环境里有什么（env 不认 -0）：不启动，而不是当作没有要去掉的。"""
    world.fake.program("env", "sh -c 'echo env: unknown option -- 0 >&2; exit 1'")
    world.set("ssh")
    r = world.run()
    assert r["status"] == "failed" and "没法按白名单启动" in r["failure"]["message"] and world.fake.started() == []


@pytest.mark.parametrize("name", ["CYBER_TOKEN", "CYBER_ANYTHING", "SSH_AUTH_SOCK", "SSH_AGENT_PID", "SSH_CONNECTION", "SSH_CLIENT",
                                  "SIM2SIM_VAULT"])
def test_last_check_stops_what_slipped_through(monkeypatch, name):
    """登记与读取都拦过一遍；万一还是混了进来，启动之前再拦一次。"""
    monkeypatch.setenv(name, "x")
    ctx = type("Ctx", (), {"run_id": "r"})()
    for rt in ({"name": "e", "env": {name: "x"}}, {"name": "e", "pass_env": [name]}):
        env = JobEnv(ctx, rt)
        for build in (env.local, lambda: env.remote_script("true")):
            with pytest.raises(OpFailure, match=name) as e:
                build()
            assert e.value.category == "denied"


# ---------------------------------------------------------------------------------------------- 登记
@pytest.mark.parametrize("literal, passed, why", [
    ({"CYBER_TOKEN": "x"}, (), "CYBER_TOKEN 不能给作业"), ({}, ("CYBER_VAULT",), "CYBER_VAULT 不能给作业"),
    ({"SSH_AUTH_SOCK": "x"}, (), "SSH_AUTH_SOCK 不能给作业"), ({"SIM2SIM_VAULT": "x"}, (), "不能给作业"),
    ({"PATH": "x"}, (), "由平台决定"), ({}, ("HOME",), "由平台决定"), ({"PYTHONPATH": "x"}, (), "--pythonpath"),
    ({}, ("CUDA_VISIBLE_DEVICES",), "由平台决定"), ({"CYBER_GPU": "x"}, (), "由平台决定"),
    ({"a-b": "x"}, (), "不是合法的变量名"), ({"1A": "x"}, (), "不是合法的变量名"), ({}, ("X;id",), "不是合法的变量名"),
    ({"": "x"}, (), "不是合法的变量名"), ({"X\nY": "x"}, (), "不是合法的变量名"),
    ({"X_SERVICE_TOKEN": "x"}, (), "像是密钥"), ({"X_API_KEY": "x"}, (), "像是密钥"), ({"db_password": "x"}, (), "像是密钥"),
    ({"AWS_SECRET_ACCESS_KEY": "x"}, (), "像是密钥"), ({"X_SECRET": "x"}, (), "像是密钥"), ({"MYSQL_PWD": "x"}, (), "像是密钥"),
    ({"X": "sk-sentinel-value"}, (), "像是密钥"), ({"X": "ghp_sentinel"}, (), "像是密钥"), ({"X": "hf_sentinel"}, (), "像是密钥"),
    ({"X": "AKIAsentinel"}, (), "像是密钥"), ({"X": "-----BEGIN sentinel"}, (), "像是密钥"),
    ({"HTTPS_PROXY": "http://me:sentinel@proxy:3128"}, (), "像是密钥"),
    ({}, ("X_SERVICE_TOKEN",), "是密钥，不能写进 pass_env"), ({}, ("MY_MODEL",), "是密钥，不能写进 pass_env"),
    ({}, ("OPENAI_API_KEY",), "是密钥，不能写进 pass_env"), ({}, ("INNOCENT",), "是密钥，不能写进 pass_env"),
    ({"X": "1"}, ("X",), "不止一次")])
def test_registration_refuses(world, literal, passed, why):
    world.plat.set_model_profile("m", provider="openai-compatible", model="x", api_key_env="MY_MODEL")
    world.plat.grant_secret("INNOCENT", "other")
    with pytest.raises(ValueError, match=why) as e:
        world.plat.set_runtime_env("jobenv", sys.executable, env=literal, pass_env=passed)
    assert "sentinel" not in str(e.value), "报错只写变量名"
    assert world.plat.runtime_envs() == [] and not files_with(world.env.home, "sentinel")


def test_registration_keeps_ordinary_variables(world):
    env = {"TOKENIZERS_PARALLELISM": "false", "MAX_TOKENS": "64", "OMP_NUM_THREADS": "2", "CUDA_VISIBLE_DEVICES": "auto", "X": "task-1",
           "HTTP_PROXY": "http://proxy:3128", "no_proxy": "localhost"}
    out = world.plat.set_runtime_env("jobenv", sys.executable, env=env, pass_env=["LD_LIBRARY_PATH"])
    doc = world.plat.runtime_envs()[0]
    assert doc["env"] == out["env"] == env and doc["pass_env"] == ["LD_LIBRARY_PATH"] and doc["secret_env"] == {} and "dropped" not in doc


def test_model_profiles_do_not_take_keys(world):
    for kw in ({"base_url": "https://me:sentinel-pw@x/v1"}, {"options": {"extra_body": {"api_key": "sentinel"}}},
               {"options": {"headers": [{"x": "sk-sentinel"}]}}, {"api_key_env": "hf_sentinel"}):
        with pytest.raises(ValueError, match="密钥") as e:
            world.res.set_model_profile("m", provider="openai-compatible", model="x", **kw)
        assert "sentinel" not in str(e.value)
    assert world.res.model_profiles() == []
    assert world.res.set_model_profile("m", provider="openai-compatible", model="x", base_url="https://x/v1",
                                       options={"max_tokens": 64, "extra_body": {"thinking": {"type": "off"}}})["name"] == "m"


# ---------------------------------------------------------------------------------------------- 密钥的授权
def test_declaring_a_name_is_not_enough(world, monkeypatch):
    """登记里点了名，没有授权：登记不进去。授权按执行环境来，别的执行环境用不了。"""
    monkeypatch.setenv("MY_JOB_KEY", KEY)
    with pytest.raises(ValueError, match="没有得到 MY_JOB_KEY 的授权"):
        world.set(secret_env={"JOB_KEY": "env:MY_JOB_KEY"})
    world.plat.grant_secret("MY_JOB_KEY", "other")
    with pytest.raises(ValueError, match="没有得到 MY_JOB_KEY 的授权"):
        world.set(secret_env={"JOB_KEY": "env:MY_JOB_KEY"})
    for ref in ("MY_JOB_KEY", "vault:MY_JOB_KEY", "env:", "env:a-b", "sk-sentinel", "env:hf_sentinel"):
        with pytest.raises(ValueError, match="env:<环境变量名>") as e:
            world.set(secret_env={"JOB_KEY": ref})
        assert "sentinel" not in str(e.value)
    world.plat.grant_secret("MY_JOB_KEY", "jobenv")
    for name in ("CYBER_TOKEN", "SSH_AUTH_SOCK", "SIM2SIM_VAULT", "PATH", "a-b"):      # 作业里的名字也有规矩
        with pytest.raises(ValueError):
            world.set(secret_env={name: "env:MY_JOB_KEY"})
    assert world.set(secret_env={"JOB_KEY": "env:MY_JOB_KEY"})["secret_env"] == {"JOB_KEY": "env:MY_JOB_KEY"}
    rows = world.plat.secret_grants()
    assert [(g["name"], g["runtime"], g["by"], g["present"]) for g in rows] == [("MY_JOB_KEY", "jobenv", "platform@test", True),
                                                                                ("MY_JOB_KEY", "other", "platform@test", True)]


@pytest.mark.parametrize("name", ["CYBER_TOKEN", "CYBER_RUN_ID", "SSH_AUTH_SOCK", "SIM2SIM_VAULT", "MY_MODEL", "OPENAI_API_KEY", "hf_sentinel",
                                  "a-b", ""])
def test_some_variables_cannot_be_granted(world, name):
    world.plat.set_model_profile("m", provider="openai-compatible", model="x", api_key_env="MY_MODEL")
    with pytest.raises(ValueError) as e:
        world.plat.grant_secret(name, "jobenv")
    assert "sentinel" not in str(e.value) and world.plat.secret_grants() == []
    with pytest.raises(ValueError):
        world.plat.grant_secret("MY_JOB_KEY", "不合法的 名字")


def test_granting_is_a_separate_platform_permission(key):
    for who in ("researcher", "viewer"):
        with pytest.raises(PermissionDenied, match="secret.grant"):
            key.env.svc(who).grant_secret("X_KEY", "jobenv")
        with pytest.raises(PermissionDenied, match="secret.grant"):
            key.env.svc(who).revoke_secret("MY_JOB_KEY", "jobenv")
    assert [g["name"] for g in key.res.secret_grants()] == ["MY_JOB_KEY"], "谁都看得到授权了什么"
    with pytest.raises(KeyError):
        key.plat.revoke_secret("MY_JOB_KEY", "other")
    key.plat.revoke_secret("MY_JOB_KEY", "jobenv")
    assert key.plat.secret_grants() == []
    log = [(r["resource"], r["reason"]) for r in key.store.access_log() if r["action"] == "secret.grant" and r["allowed"]]
    assert log == [("jobenv:MY_JOB_KEY", "收回"), ("jobenv:MY_JOB_KEY", "授权")], "授权与收回都留痕"


@pytest.mark.parametrize("where", WHERE)
def test_launch_checks_the_grant_again(key, where):
    """登记之后授权收回了，或者这把密钥又被模型配置用上了：启动时拒绝，在主机上什么也没做。"""
    key.set(where, secret_env={"JOB_KEY": "env:MY_JOB_KEY"}, pass_env=["X_PASSED"])
    key.plat.revoke_secret("MY_JOB_KEY", "jobenv")
    r = key.run()
    assert (r["status"], r["failure"]["category"]) == ("failed", "denied") and "没有得到 MY_JOB_KEY 的授权" in r["failure"]["message"]
    assert key.store.access_log(limit=1)[0]["action"] == "secret.use" and key.store.access_log(limit=1)[0]["allowed"] == 0

    key.plat.grant_secret("MY_JOB_KEY", "jobenv")
    for var in ("MY_JOB_KEY", "X_PASSED"):
        key.plat.set_model_profile("m", provider="openai-compatible", model="x", api_key_env=var)
        r2 = key.run()
        assert r2["failure"]["category"] == "denied" and var in r2["failure"]["message"], var
        assert not key.fake.calls(r2["run_id"])
    key.plat.set_model_profile("m", provider="openai-compatible", model="x", api_key_env="SOMETHING_ELSE")
    assert key.seen(key.run())["JOB_KEY"] == sha(KEY)
    assert not key.fake.calls(r["run_id"]) and not files_with(key.env.home, KEY)


def test_a_granted_key_works_for_research_code_too(key):
    """用户把自己的科研接口授权给一个执行环境，科研会话自己登记的实现也能用；收回就不能用了，用没用过都留痕。"""
    man = key.manifest | {"algorithm_id": "research.test.probe"}
    assert key.res.register(man)["ok"]
    key.set(secret_env={"JOB_KEY": "env:MY_JOB_KEY"})
    assert key.seen(key.run(op="research.test.probe", tell=["JOB_KEY"]))["JOB_KEY"] == sha(KEY)
    assert not files_with(key.env.home, KEY)
    key.plat.revoke_secret("MY_JOB_KEY", "jobenv")
    assert key.run(op="research.test.probe")["failure"]["category"] == "denied"
    assert [x["allowed"] for x in key.store.access_log() if x["action"] == "secret.use"] == [0, 1]


@pytest.mark.parametrize("value, why", [(None, "没有设置"), ("", "没有设置"), ("short", "不到 8 个字符")])
def test_a_key_that_is_not_there_stops_the_launch(key, monkeypatch, value, why):
    """取不到值就在主机上动手之前报错；太短的也不给：打码会误伤正常内容，不打码会漏。"""
    key.set("ssh", secret_env={"JOB_KEY": "env:MY_JOB_KEY"})
    monkeypatch.delenv("MY_JOB_KEY")
    if value is not None:
        monkeypatch.setenv("MY_JOB_KEY", value)
    r = key.run()
    said = r["failure"]["message"]
    assert (r["status"], r["failure"]["category"]) == ("failed", "unavailable") and "MY_JOB_KEY" in said and why in said and "short" not in said
    assert not key.fake.calls(r["run_id"])


def test_a_plain_variable_holding_a_key_is_not_passed(world, monkeypatch):
    world.set(pass_env=["X_PASSED"])
    monkeypatch.setenv("X_PASSED", "sk-sentinel-1234")
    r = world.run()
    assert r["failure"]["category"] == "denied" and "X_PASSED" in r["failure"]["message"] and not files_with(world.env.home, "sk-sentinel")


# ---------------------------------------------------------------------------------------------- 密钥只到作业手里
@pytest.mark.parametrize("where", WHERE)
def test_a_granted_key_reaches_only_the_job(key, where):
    """作业拿得到；它自己打印出来的、写进交回的摘要与指标里的，入库的都只有 ***。"""
    key.set(where, secret_env={"JOB_KEY": "env:MY_JOB_KEY"})
    r = key.run(tell=["JOB_KEY"])
    got = key.seen(r)
    assert got["JOB_KEY"] == sha(KEY) and "MY_JOB_KEY" not in got
    work = key.work(r["run_id"])
    for name, head in (("stdout.log", "标准输出"), ("stderr.log", "标准错误")):
        assert (work / name).read_text() == f"{head} ***\n"
    events = key.store.events(r["run_id"])
    assert [e["payload"]["message"] for e in events if e["type"] in ("node.progress", "log")] == ["***", "***"]
    assert r["metrics"]["m.said"] == "***" and "m.***" in r["metrics"] and "***" in text_of(r["metric_units"])
    assert key.store.artifact(r["outputs"]["n.seen"])["summary"] == {"note": "***"}
    assert files_with(key.env.home, KEY, "MY_JOB_KEY=") == []
    (use,) = [x for x in key.store.access_log() if x["action"] == "secret.use"]
    assert (use["allowed"], use["resource"], use["reason"]) == (1, "jobenv", f"{r['run_id']} 用到 MY_JOB_KEY"), "用了哪把密钥要留痕"


@pytest.mark.parametrize("where", WHERE)
def test_a_failing_job_does_not_leak_either(key, where):
    key.set(where, secret_env={"JOB_KEY": "env:MY_JOB_KEY"})
    r = key.run(tell=["JOB_KEY"], fail=True)
    assert r["status"] == "failed" and "退出码 7" in r["failure"]["message"] and "***" in r["failure"]["message"]
    assert "末行 x" not in text_of(key.store.node_runs(r["run_id"])) + text_of(key.store.events(r["run_id"])), "截断的位置落在密钥中间也不漏"
    assert files_with(key.env.home, KEY) == []


def test_logs_are_masked_while_the_job_runs_and_after_it_is_cancelled(key):
    """本机作业的日志边跑边落盘：跑的时候就看得到，而且已经打过码；取消之后也一样。"""
    key.set(secret_env={"JOB_KEY": "env:MY_JOB_KEY"})
    sub = key.res.run({"nodes": [{"id": "n", "op": "ext.test.probe", "config": {"sleep": 60, "tell": ["JOB_KEY"]}}]}, detach=True)
    log = key.work(sub["run_id"]) / "stdout.log"
    wait_for(lambda: log.exists() and log.read_text() == "标准输出 ***\n", "跑的时候就有日志")
    key.res.cancel(sub["run_id"])
    reap(sub["detached_pid"])
    assert key.store.run(sub["run_id"])["status"] == "cancelled" and "标准错误 ***" in (log.parent / "stderr.log").read_text()
    leaked = files_with(key.env.home, KEY)
    assert leaked == [], leaked


def test_a_job_with_a_key_outlives_its_worker(key):
    """worker 被杀，用到密钥的作业照样打印得出去（不会一打印就出错退出），日志照样打码。"""
    key.script.write_text("""import json, os, pathlib, sys, time
out = pathlib.Path(json.loads(pathlib.Path(sys.argv[-1]).read_text())["output_dir"])
for i in range(15):
    print(i, os.environ["JOB_KEY"], flush=True)
    time.sleep(0.1)
(out / "seen.json").write_text("{}")
(out / "outputs.json").write_text(json.dumps({"outputs": {"seen": {"path": "seen.json"}}}))
""")
    assert key.plat.register(key.manifest | {"version": "0.1.1", "config": {}})["ok"]
    key.set(secret_env={"JOB_KEY": "env:MY_JOB_KEY"})
    rid = (sub := key.res.run({"nodes": [{"id": "n", "op": "ext.test.probe@0.1.1"}]}, detach=True))["run_id"]
    log, whole = key.work(rid) / "stdout.log", "".join(f"{i} ***\n" for i in range(15))
    wait_for(lambda: log.exists() and log.read_text().startswith("0 ***"), "作业打印")
    kill_worker(sub["detached_pid"])
    assert log.read_text() != whole
    wait_for((log.parent / "out" / "outputs.json").exists, "worker 没了，作业照样跑到底")
    wait_for(lambda: log.read_text() == whole, "日志全都打过码")
    assert files_with(key.env.home, KEY) == []
    assert [x["action"] for x in key.res.recover()] == ["resumed"] and key.store.run(rid)["status"] == "succeeded"


def test_the_key_is_on_no_command_line(key, monkeypatch):
    value = secrets.token_hex(16)                              # 随机的：看的是整台机器的进程表，别的进程碰巧不会有它
    monkeypatch.setenv("MY_JOB_KEY", value)
    key.set("ssh", secret_env={"JOB_KEY": "env:MY_JOB_KEY"})
    sub = key.res.run({"nodes": [{"id": "n", "op": "ext.test.probe", "config": {"sleep": 2}}]}, detach=True)
    (job,) = wait_for(key.fake.live_jobs, "作业起来")

    def ps():
        out = subprocess.run(["ps", "-Aww", "-o", "command="], capture_output=True, text=True, errors="replace").stdout
        return out if f"--input {job.dir}/" in out else ""
    argv = wait_for(ps, "看得到作业的命令行")
    assert stat.S_IMODE(job.dir.stat().st_mode) == 0o700, "主机上的日志没有打码，作业目录只有自己能进"
    wait_for(lambda: key.store.run(sub["run_id"])["status"] != "running", "运行结束")
    os.waitpid(sub["detached_pid"], 0)
    assert key.seen(key.store.run(sub["run_id"])["result"])["JOB_KEY"] == sha(value)
    said = argv + text_of(key.fake.started()) + text_of([c["argv"] for c in key.fake.calls()]) + (job.dir / "command.sh").read_text()
    assert value not in said and "JOB_KEY" in (job.dir / "command.sh").read_text(), "启动脚本里只有名字"


def test_a_platform_script_that_fails_does_not_leak(key):
    """启动脚本在主机上出错：带进运行记录的标准错误里有密钥的，换掉之后才截断、入库。"""
    key.set("ssh", secret_env={"JOB_KEY": "env:MY_JOB_KEY"})
    key.fake.program("env", """sh -c 'printf "%s%0570d" "$JOB_KEY" 0 >&2; exit 3'""")
    r = key.run()
    assert r["status"] == "failed" and "***0000" in r["failure"]["message"] and "没法按白名单启动" in r["failure"]["message"]
    assert "末行 x" not in text_of(r), "只留最后 600 个字，截断的位置落在密钥中间也不漏"
    key.fake.program("env", "sh -c 'exit 3'")                  # 登录环境开着 xtrace：shell 会把每条命令打到标准错误里
    key.fake.login_env(SHELLOPTS="braceexpand:hashall:xtrace")
    r = key.run()
    assert "没法按白名单启动" in r["failure"]["message"] and "set -e" in r["failure"]["message"], "确实开着"
    assert "fake-job-key" not in text_of(r) and files_with(key.env.home, KEY) == []


def test_what_the_job_hands_back_is_masked_too(key):
    """产物自己声明的 schema_version 会进产物记录；校验的报错会带着内容。产物文件的内容不改。"""
    key.script.write_text(PROBE.replace('{n: hashlib', '{"schema_version": os.environ["JOB_KEY"]} if cfg["tell"] else {n: hashlib'))
    key.script.write_text(key.script.read_text().replace('"path": "seen.json"', '"path": "seen.json", "kind": "Seen"'))
    man = key.manifest | {"version": "0.1.1", "outputs": {"seen": "Seen|RobotReference"}}
    assert key.plat.register(man)["ok"]
    key.set(secret_env={"JOB_KEY": "env:MY_JOB_KEY"})
    r = key.run(op="ext.test.probe@0.1.1", tell=["JOB_KEY"])
    assert r["status"] == "succeeded", r.get("failure")
    assert key.store.artifact(r["outputs"]["n.seen"])["content_schema"] == "***"
    product = key.store.artifact(r["outputs"]["n.seen"])["sha256"]
    assert {Path(f).name for f in files_with(key.env.home, KEY)} == {"seen.json", product}, "只剩产物文件本身"

    key.script.write_text(key.script.read_text().replace('"kind": "Seen"', '"kind": "RobotReference"'))
    assert key.plat.register(man | {"version": "0.1.2"})["ok"]
    r = key.run(op="ext.test.probe@0.1.2", tell=["JOB_KEY"])
    assert r["status"] == "failed" and "***" in text_of(r["failure"]) and "fake-job-key" not in text_of(r["failure"])


def test_reattaching_needs_no_key(key, monkeypatch):
    """平台进程中断之后接回作业：密钥不在这个终端里、授权也收回了，照样接得回来。"""
    key.set("ssh", secret_env={"JOB_KEY": "env:MY_JOB_KEY"})
    sub = key.res.run({"nodes": [{"id": "n", "op": "ext.test.probe", "config": {"sleep": 4}}]}, detach=True)
    rid = sub["run_id"]
    wait_for(lambda: any(e["type"] == "job.launched" for e in key.store.events(rid)), "作业起来")
    kill_worker(sub["detached_pid"])
    monkeypatch.delenv("MY_JOB_KEY")
    key.plat.revoke_secret("MY_JOB_KEY", "jobenv")
    assert [x["action"] for x in key.res.recover()] == ["resumed"]
    r = key.store.run(rid)["result"]
    assert r["status"] == "succeeded" and key.seen(r)["JOB_KEY"] == sha(KEY) and len(key.fake.started()) == 1
    notes = [e["payload"]["message"] for e in key.store.events(rid) if e["type"] == "log"]
    assert any("MY_JOB_KEY" in n and "没法按它打码" in n for n in notes), "说清楚这次没能打码"
    assert (key.work(rid, 2) / "exit_code").exists() and not (key.work(rid, 2) / "stdout.log").exists(), "没能打码的日志，不取回来"


def test_reattaching_still_masks_when_it_can(key):
    key.set("ssh", secret_env={"JOB_KEY": "env:MY_JOB_KEY"})
    sub = key.res.run({"nodes": [{"id": "n", "op": "ext.test.probe", "config": {"sleep": 4, "tell": ["JOB_KEY"]}}]}, detach=True)
    wait_for(lambda: any(e["type"] == "job.launched" for e in key.store.events(sub["run_id"])), "作业起来")
    kill_worker(sub["detached_pid"])
    key.res.recover()
    assert key.store.run(sub["run_id"])["status"] == "succeeded"
    assert (key.work(sub["run_id"], 2) / "stdout.log").read_text() == "标准输出 ***\n" and files_with(key.env.home, KEY) == []


# ---------------------------------------------------------------------------------------------- 打码
def test_mask_replaces_whole_values_only():
    m = Mask(["key-one-1234", "key-one-1234-longer", "two\nthree-long-line\n"])
    assert m.text("a key-one-1234 b key-one-1234-longer c") == "a *** b *** c"
    assert m.text("two three-long-line two") == "two *** two", "多行的值，每一行也认；太短的行不动"
    assert m.deep({"key-one-1234": ["x key-one-1234", {"n": 3, "ok": True, "none": None, "f": 0.5}]}) == {
        "***": ["x ***", {"n": 3, "ok": True, "none": None, "f": 0.5}]}
    assert Mask(["12345678"]).deep({"a": 12345678, "b": 123456789, "c": True}) == {"a": "***", "b": 123456789, "c": True}
    quoted = Mask(['p@ss "w\\rd/密钥'])
    for form in ('p@ss "w\\rd/密钥', json.dumps('p@ss "w\\rd/密钥'), json.dumps('p@ss "w\\rd/密钥', ensure_ascii=False),
                 "https://x/?k=p%40ss%20%22w%5Crd%2F%E5%AF%86%E9%92%A5", "k=p%40ss+%22w%5Crd%2F%E5%AF%86%E9%92%A5"):
        assert "***" in quoted.text(form) and "ss" not in quoted.text(form), form
    none = Mask()
    assert not none and none.text("x") == "x" and none.deep({"a": [1]}) == {"a": [1]}
    assert not Mask(["short"]), "太短的不打码（也就不许下发）"


class Pieces:
    """像管道那样，一次只给一块。"""

    def __init__(self, pieces):
        self.pieces = list(pieces)

    def read(self, n=-1):
        return self.pieces.pop(0) if self.pieces else b""


def test_mask_finds_values_split_across_reads():
    rnd = random.Random(0)
    keys = ["alpha-secret-0001", "alpha-secret-0001-more", "秘密的密钥-二"]
    m = Mask(keys)
    for _ in range(300):
        text = "".join(rnd.choice([*keys, "alpha-sec", "x", "密", "\n"]) for _ in range(rnd.randint(0, 12))).encode()
        cuts = sorted(rnd.sample(range(len(text)), min(len(text), rnd.randint(0, 9))))
        out = io.BytesIO()
        m.copy(Pieces(b for a, z in zip([0, *cuts], [*cuts, len(text)]) if (b := text[a:z])), out)
        assert out.getvalue() == m._bytes.sub(b"***", text)
    out = io.BytesIO()
    Mask().copy(Pieces([b"abc", b"def"]), out)
    assert out.getvalue() == b"abcdef"
    nested = Mask(["abcdabcd", "abcdabcdabcd", "cdabcdxy"])      # 一个是另一个的开头、首尾相接，怎么断都不漏
    for text in (b"abcdabcd", b"abcdabcdabcd", b"abcdabcdxy", b"xabcdabcdabcdabcdabcdy", b"abcdabc", b"cdabcdabcdxy"):
        for n in range(1, len(text)):
            out = io.BytesIO()
            nested.copy(Pieces([text[:n], text[n:]]), out)
            assert out.getvalue() == nested._bytes.sub(b"***", text), (text, n)


def test_the_log_pumps_end_with_the_job(tmp_path):
    """打码的小进程随作业结束，不拖着。"""
    with jobs._log_files(tmp_path, Mask(["a-key-12345678"])) as (so, se):
        subprocess.run([sys.executable, "-c", "import sys; print('甲 a-key-12345678 乙'); print('丙', file=sys.stderr)"], stdout=so, stderr=se)
    left = subprocess.run(["ps", "-Aww", "-o", "ppid=", "-o", "command="], capture_output=True, text=True, errors="replace").stdout
    assert not [ln for ln in left.splitlines() if ln.split()[:1] == [str(os.getpid())] and "mask.py" in ln]
    assert ((tmp_path / "stdout.log").read_text(), (tmp_path / "stderr.log").read_text()) == ("甲 *** 乙\n", "丙\n")


def test_masking_keeps_the_handback_readable(tmp_path):
    m = Mask(["12345678", "真的密钥-0001"])
    (tmp_path / "outputs.json").write_text(json.dumps({"metrics": {"loss": 0.123456789, "n": 12345678}, "s": "真的密钥-0001"}))
    (tmp_path / "progress.jsonl").write_text('{"message": "真的密钥-0001"}\n{"message": "好"}\n')
    m.tidy(tmp_path)
    assert json.loads((tmp_path / "outputs.json").read_text()) == {"metrics": {"loss": 0.123456789, "n": "***"}, "s": "***"}, "数字里碰巧有的不动"
    assert (tmp_path / "progress.jsonl").read_text() == '{"message": "***"}\n{"message": "好"}\n'
    before = (tmp_path / "outputs.json").stat().st_mtime_ns
    m.tidy(tmp_path)
    Mask().tidy(tmp_path)
    assert (tmp_path / "outputs.json").stat().st_mtime_ns == before, "没有密钥就不碰文件"


# ---------------------------------------------------------------------------------------------- 封存评测的配置
def test_ordinary_jobs_cannot_choose_the_sealed_profile(world):
    _, errs = validate_manifest(world.manifest | {"runtime": {"env": "jobenv", "profile": "sealed"}})
    assert errs, "清单里没有这个选项"
    with pytest.raises(TypeError):
        world.plat.set_runtime_env("jobenv", sys.executable, profile="sealed")
    doc = world.set() | {"profile": "sealed", "sealed": True}                      # 直接改登记也没有用
    world.store.meta("runtime_env:jobenv", json.dumps(doc))
    got = world.seen(world.run())
    assert not {"SIM2SIM_VAULT", "CYBER_VAULT", "CYBER_TOKEN"} & set(got)
    used = [p.name for p in (ROOT / "src/cyberstudio").rglob("*.py") if p.name != "jobenv.py" and "sealed_env" in p.read_text()]
    assert used == [], "核心里没有地方用它；用它的只有平台的封存评测（tests/sim2sim/test_job_env.py 核对）"


def test_sealed_profile_is_a_whitelist_too(world, monkeypatch):
    got = jobenv.sealed_env({"X_GIVEN": "1"}, ("SIM2SIM_VAULT", "X_ABSENT"))
    assert got["SIM2SIM_VAULT"] == FORBIDDEN["SIM2SIM_VAULT"] and got["X_GIVEN"] == "1" and "X_ABSENT" not in got
    assert set(got) - set(jobenv.HOST_VARS) == {"SIM2SIM_VAULT", "X_GIVEN"}
    for bad in ({"CYBER_TOKEN": "x"}, {"CYBER_VAULT": "x"}, {"SSH_AUTH_SOCK": "x"}):
        with pytest.raises(OpFailure):
            jobenv.sealed_env(bad)


# ---------------------------------------------------------------------------------------------- 旧格式的登记
OLD_DOC = {"python": sys.executable, "pythonpath": [], "note": "", "set_by": "platform", "set_at": "t",
           "env": {"JOB_GREETING": "好", "CYBER_TOKEN": "v1-platform-token-3333", "X_SERVICE_TOKEN": "v1-service-token-3333",
                   "X_INNOCENT": "sk-v1-innocent-3333", "SSH_AUTH_SOCK": "/v1/agent", "a-b": "x", "CYBER_GPU": "9"},
           "pass_env": ["MIMO_API_KEY", "CYBER_VAULT"], "secret_env": {"X_RAW": "sk-v1-raw-3333", "CYBER_X": "env:X_SERVICE_TOKEN"}}


@pytest.mark.parametrize("where", WHERE)
def test_old_registrations_do_not_hand_out_secrets(world, where, capsys):
    """没有迁移的、或者旧程序写进来的登记：像密钥的与 CYBER_ 变量不下发，也不显示出来。"""
    host = {"本机": {}, "localhost": {"host": "localhost", "workdir": str(world.tmp / "host")}, "ssh": {"host": HOST, "workdir": str(world.fake.work)}}
    world.store.meta("runtime_env:jobenv", json.dumps(OLD_DOC | host[where] | {"poll_s": 0.1}))
    r = world.run()
    got = world.seen(r)
    assert set(got) - set(jobenv.HOST_VARS) - SHELL_OWN == {"CYBER_ADAPTER", "CYBER_RUN_ID", "CYBER_ROLE", "JOB_GREETING"}
    notes = [e["payload"]["message"] for e in world.store.events(r["run_id"]) if e["type"] == "log"]
    assert any("X_SERVICE_TOKEN" in n and "不下发" in n for n in notes), "作业少了变量，运行记录里说得清为什么"
    cli.main(["--home", str(world.env.home), "--json", "runtime", "list"])
    shown = capsys.readouterr().out
    assert "v1-" not in shown and json.loads(shown)[0]["dropped"] == [
        "CYBER_GPU", "CYBER_TOKEN", "CYBER_VAULT", "CYBER_X", "MIMO_API_KEY", "SSH_AUTH_SOCK", "X_INNOCENT", "X_RAW", "X_SERVICE_TOKEN", "a-b"]
    assert any("X_SERVICE_TOKEN" in p for e in onboard.report(world.res, render=False)["runtime_envs"] for p in e["problems"])


# ---------------------------------------------------------------------------------------------- 摘要
def test_the_digest_covers_what_the_job_gets(key, monkeypatch):
    def now(**kw):
        key.plat.set_runtime_env("jobenv", sys.executable, **kw)
        return jobenv.runtime_env_digest(key.store, "jobenv")
    base = now()
    assert len(base) == 64 and now() == base and now(note="换个说明") == base and jobenv.runtime_env_digest(key.store, "没有") == ""
    other = {now(**kw) for kw in ({"env": {"X": "1"}}, {"env": {"X": "2"}}, {"pass_env": ["X"]}, {"pythonpath": ["/a"]},
                                  {"secret_env": {"X": "env:MY_JOB_KEY"}}, {"secret_env": {"Y": "env:MY_JOB_KEY"}})}
    other.add(jobenv.runtime_env_digest(key.store, "jobenv"))
    assert len(other) == 6 and base not in other
    was = now(secret_env={"X": "env:MY_JOB_KEY"})
    monkeypatch.setenv("MY_JOB_KEY", "换一把密钥-0000")
    assert jobenv.runtime_env_digest(key.store, "jobenv") == was, "不含密钥的值"
    kw = {"host": "localhost", "workdir": str(key.tmp / "h")}
    hosted = now(**kw)
    assert hosted != base and now(**kw, poll_s=3, max_gpus=2, gpu_idle_mib=5) == hosted, "只管调度的不算"
    key.store.meta("runtime_env:jobenv", json.dumps({"python": sys.executable, "pythonpath": []}))
    assert jobenv.runtime_env_digest(key.store, "jobenv") == base, "旧格式、内容一样的登记，摘要一样"


# ---------------------------------------------------------------------------------------------- 文件权限
def mode(p: Path) -> int:
    return stat.S_IMODE(p.stat().st_mode)


def test_a_new_library_is_private(tmp_path):
    old = os.umask(0o022)
    try:
        s = Store(tmp_path / "a" / "var")
        s.meta("x", "1")
        assert mode(tmp_path / "a" / "var") == 0o700
        files = {p.name: mode(p) for p in (tmp_path / "a" / "var").glob("cyber.db*")}
        assert set(files) == {"cyber.db", "cyber.db-wal", "cyber.db-shm"} and set(files.values()) == {0o600}
        s.close()

        home = tmp_path / "shared"                     # 已有的目录与库：打开时不改权限
        home.mkdir(mode=0o755)
        s = Store(home)
        assert mode(home) == 0o755 and mode(home / "cyber.db") == 0o600
        s.close()
        (home / "cyber.db").chmod(0o644)
        Store(home).close()
        assert mode(home / "cyber.db") == 0o644
    finally:
        os.umask(old)


def test_the_database_is_never_briefly_readable(tmp_path, monkeypatch):
    """先以 600 建好文件再连接：连接的那一刻权限已经对了。"""
    seen, connect = [], sqlite3.connect

    def spy(path, *a, **kw):
        if str(path).endswith("cyber.db"):
            seen.append(mode(Path(path)))
        return connect(path, *a, **kw)
    monkeypatch.setattr(sqlite3, "connect", spy)
    Store(tmp_path / "var").close()
    assert seen == [0o600]


# ---------------------------------------------------------------------------------------------- 命令行
@pytest.fixture()
def cyber(env, monkeypatch, capsys):
    def run(*args, rc=0):
        try:
            cli.main(["--home", str(env.home), *map(str, args)])
            code = 0
        except SystemExit as e:
            code = e.code or 0
        got = capsys.readouterr()
        assert code == rc, (args, code, got.err)
        return got.out + got.err
    return run


def test_commands(env, cyber, monkeypatch):
    monkeypatch.setattr(cli, "_research_guard_check", lambda store: {"status": "ok"})          # 慢，与这里无关
    monkeypatch.setenv("MY_JOB_KEY", KEY)
    plat = ("--as", "platform")
    assert "还没有授权任何密钥" in cyber("secret", "list")
    assert "secret.grant" in cyber("secret", "grant", "MY_JOB_KEY", "--runtime", "e", rc=3)
    assert "用法" in cyber(*plat, "secret", "grant", "MY_JOB_KEY", rc=2) and "用法" in cyber(*plat, "secret", "revoke", "--runtime", "e", rc=2)
    assert "没有得到 MY_JOB_KEY 的授权" in cyber(*plat, "runtime", "set", "e", "--python", sys.executable, "--secret-env", "MY_JOB_KEY", rc=2)
    assert "✓ 授权" in cyber(*plat, "secret", "grant", "MY_JOB_KEY", "--runtime", "e")
    cyber(*plat, "runtime", "set", "e", "--python", sys.executable, "--env", "A=1", "B=x=y", "--pass-env", "C", "D",
          "--secret-env", "MY_JOB_KEY", "OTHER=env:MY_JOB_KEY")
    doc = json.loads(cyber("--json", "runtime", "list"))[0]
    assert (doc["env"], doc["pass_env"], doc["secret_env"]) == ({"A": "1", "B": "x=y"}, ["C", "D"],
                                                               {"MY_JOB_KEY": "env:MY_JOB_KEY", "OTHER": "env:MY_JOB_KEY"})
    assert "名字=值" in cyber(*plat, "runtime", "set", "e", "--python", sys.executable, "--env", "sk-sentinel", rc=2)
    listed = cyber("secret", "list")
    assert "MY_JOB_KEY" in listed and "已设置" in listed and KEY not in listed
    assert "密钥" not in cyber("doctor").split("研究防护")[0].split("执行环境 e")[1]
    assert "✓ 收回授权" in cyber(*plat, "secret", "revoke", "MY_JOB_KEY", "--runtime", "e")
    assert "cyber --as platform secret grant MY_JOB_KEY --runtime e" in cyber("doctor"), "doctor 说出缺什么、怎么补"
    assert files_with(env.home, KEY) == []


def test_help_says_which_gpu_is_chosen(cyber):
    assert "编号最小的空闲卡" in "".join(cyber("runtime", "--help").split())


def test_model_profiles_are_where_the_agent_keeps_them():
    """jobenv 不依赖代理的包，前缀抄了一份：两边要一样。"""
    assert jobenv.MODEL_PREFIX == models.PROFILE_PREFIX
