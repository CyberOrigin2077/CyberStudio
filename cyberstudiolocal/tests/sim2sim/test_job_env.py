"""Sim2Sim 与作业环境的白名单：读封存参数的平台子进程用封存评测的环境；普通作业看不到封存参数在哪；适配器读的变量都带得过去。"""
from __future__ import annotations

import ast
import hashlib
import json
import re
import sys
from pathlib import Path

import pytest

from cyberstudio.ops import jobenv
from sim2sim import integrate as I
from sim2sim import provider as P

SRC = Path(__file__).resolve().parents[2] / "src"
SECRETS = {"CYBER_TOKEN": "fake-platform-token-7777", "MIMO_API_KEY": "fake-model-key-7777", "X_SERVICE_TOKEN": "fake-service-7777",
           "SSH_AUTH_SOCK": "/fake/agent-7777", "X_PLATFORM_ONLY": "fake-plain-7777"}


@pytest.fixture()
def upstream(tmp_path, monkeypatch):
    """一个假的上游检出：解释器就是现在这个。"""
    up = tmp_path / "upstream"
    (up / ".venv/bin").mkdir(parents=True)
    (up / "uv.lock").write_text("")
    (up / ".venv/bin/python").symlink_to(sys.executable)
    for k in ("SIM2SIM_PYTHON", "SIM2SIM_UPSTREAM", *P.PASS_ENV):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SIM2SIM_ROOT", str(tmp_path / "data"))
    return up.resolve()


def test_the_sealed_subprocess_sees_the_vault_and_nothing_else(tmp_path, monkeypatch):
    fake = tmp_path / "python"
    fake.write_text(f"#!{sys.executable}\nimport json, os, sys\nprint('前面的输出')\n"
                    "print(json.dumps({'args': sys.argv[1:], 'cwd': os.getcwd(), 'env': dict(os.environ)}))\n")
    fake.chmod(0o755)
    (tmp_path / "data").mkdir()
    for k, v in SECRETS.items():
        monkeypatch.setenv(k, v)
    given = {"SIM2SIM_ROOT": str((tmp_path / "data").resolve()), "SIM2SIM_VAULT": "/sealed/here", "SIM2SIM_UPSTREAM": "/up",
             "SIM2SIM_RUNS_DIR": "/runs", "MUJOCO_GL": "disable"}
    for k, v in given.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("SIM2SIM_PYTHON", str(fake))
    got = I._run_platform_subprocess(["hidden-probe", "--request", "x"])
    assert got["args"] == ["-m", "sim2sim.experiments", "hidden-probe", "--request", "x"] and got["cwd"] == given["SIM2SIM_ROOT"]
    env = {k: v for k, v in got["env"].items() if k not in (*jobenv.HOST_VARS, "__CF_USER_TEXT_ENCODING")}
    assert env == given | {"PYTHONPATH": str(SRC), "OMP_NUM_THREADS": "1"}
    assert env["SIM2SIM_VAULT"] and not {"CYBER_VAULT", "CYBER_TOKEN"} & set(env)


def test_only_the_sealed_evaluation_uses_the_sealed_profile():
    used = {str(p.relative_to(SRC)) for p in SRC.rglob("*.py") if p.name != "jobenv.py" and "sealed_env" in p.read_text()}
    assert used == {"sim2sim/integrate.py"}


PROBE = """
import hashlib, json, os, pathlib, sys
spec = json.loads(pathlib.Path(sys.argv[sys.argv.index("--input") + 1]).read_text())
out = pathlib.Path(spec["output_dir"])
(out / "seen.json").write_text(json.dumps({n: hashlib.sha256(v.encode()).hexdigest() for n, v in os.environ.items()}))
(out / "outputs.json").write_text(json.dumps({"outputs": {"seen": {"path": "seen.json"}}}))
"""


def test_jobs_in_this_environment(env, upstream, tmp_path, monkeypatch):
    """登记好的执行环境里起一个作业：要透传的设置都在，封存参数的位置与平台的密钥不在。"""
    plat, res = env.svc("platform"), env.svc()
    assert P.setup(plat, upstream=str(upstream))["runtime"]["action"] == "set"
    (tmp_path / "probe.py").write_text(PROBE)
    assert plat.register({"schema_version": "AlgorithmManifest.v1", "algorithm_id": "ext.test.s2s", "version": "0.1.0", "owner": "t",
                          "entrypoint": f"cmd:python {tmp_path / 'probe.py'}", "outputs": {"seen": "Seen"}, "runtime": {"env": P.RUNTIME},
                          "code_paths": [str(tmp_path / "probe.py")], "deterministic": False})["ok"]
    monkeypatch.setenv("SIM2SIM_VAULT", "/sealed/here")
    for k, v in SECRETS.items():
        monkeypatch.setenv(k, v)
    for k in P.PASS_ENV:
        monkeypatch.setenv(k, f"值-{k}")
    r = res.run({"nodes": [{"id": "n", "op": "ext.test.s2s"}]})["result"]
    assert r["status"] == "succeeded", r.get("failure")
    got = env.store.read_json(r["outputs"]["n.seen"])
    own = set(got) - set(jobenv.HOST_VARS) - {"__CF_USER_TEXT_ENCODING"}
    assert own == {"CYBER_ADAPTER", "CYBER_RUN_ID", "CYBER_ROLE", "PYTHONPATH", "SIM2SIM_ROOT", "SIM2SIM_UPSTREAM", *P.PASS_ENV}
    assert all(got[k] == hashlib.sha256(f"值-{k}".encode()).hexdigest() for k in P.PASS_ENV)


def test_an_older_registration_gets_the_names_it_lacks(env, upstream):
    """以前登记的执行环境没有要透传的变量名：再执行一次登记就补上，别的不动；人改过、登记不回去的不碰。"""
    plat = env.svc("platform")
    P.setup(plat, upstream=str(upstream))
    new = {e["name"]: e for e in plat.runtime_envs()}[P.RUNTIME]
    assert new["pass_env"] == list(P.PASS_ENV)
    key = jobenv.META_PREFIX + P.RUNTIME
    old = {k: new[k] for k in ("python", "pythonpath", "note")} | {"env": new["env"] | {"MINE": "1"}}
    env.store.meta(key, json.dumps(old))
    assert P.setup(plat)["runtime"]["action"] == "updated"
    got = {e["name"]: e for e in plat.runtime_envs()}[P.RUNTIME]
    assert got["pass_env"] == list(P.PASS_ENV) and got["env"] == old["env"] and (got["python"], got["note"]) == (old["python"], old["note"])
    assert P.setup(plat)["runtime"]["action"] == "kept"
    for odd in ({"env": {"PATH": "/mine"}}, {"host": "localhost", "workdir": "/w"}, {"python": "/没有了"},
                {"schema_version": jobenv.SCHEMA, "secret_env": {"K": "env:NOT_GRANTED"}}):
        raw = json.dumps(old | odd)
        env.store.meta(key, raw)
        assert P.setup(plat)["runtime"]["action"] == "kept" and env.store.meta(key) == raw


def test_every_variable_the_code_reads_is_accounted_for():
    """Sim2Sim 在作业里读的每个环境变量，都要么登记时给、要么透传、要么由平台给。新加一个却忘了登记，这里会失败。"""
    read = set()
    for p in sorted((SRC / "sim2sim").rglob("*.py")):
        for n in ast.walk(ast.parse(p.read_text())):
            owner, args = (n.func, n.args) if isinstance(n, ast.Call) else (n.value, [n.slice]) if isinstance(n, ast.Subscript) else (None, [])
            if owner is not None and re.match(r"os\.(environ|getenv)\b", ast.unparse(owner)) and args and isinstance(args[0], ast.Constant):
                read.add(args[0].value)
    registered = {*P.PASS_ENV, "SIM2SIM_ROOT", "SIM2SIM_UPSTREAM"}                       # 本机的登记
    remote = {"OMP_NUM_THREADS", "DEX_SUPERMIMIC_DIR", "CUDA_VISIBLE_DEVICES"}          # GPU 端的登记；没有时代码自己有默认值
    elsewhere = {"SIM2SIM_PYTHON", "SIM2SIM_VAULT"}                                      # 只在平台进程里读；只给封存评测
    assert set(P.PASS_ENV) <= read and read <= registered | remote | elsewhere, read - registered - remote - elsewhere
