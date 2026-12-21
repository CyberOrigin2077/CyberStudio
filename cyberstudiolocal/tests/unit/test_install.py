"""只装包也能用：数据目录的解析、清单在自己的目录里执行、内容提供方的发现与约定、安装引导。

这些测试在源码检出里运行，用环境变量和打补丁模拟“装成包”的情形；真正装进干净环境的验证记录在 docs/STATUS.md。
"""
from __future__ import annotations

import fnmatch
import json
import shutil
import sys
import tomllib
import types
from pathlib import Path

import pytest

from cyberstudio import config, onboard, providers

ROOT = Path(__file__).resolve().parents[2]
SLOW_MAN = ROOT / "fixtures/manifests/ext_slow_job.json"
SLOW_CLI = ROOT / "fixtures/adapters/slow_job_cli.py"


# ------------------------------------------------------------------ 数据放在哪里
def test_data_root_in_source_checkout_and_overrides(monkeypatch, tmp_path):
    for k in ("CYBER_ROOT", "CYBER_HOME", "CYBER_VAULT"):
        monkeypatch.delenv(k, raising=False)
    assert config.install_mode() == "source" and config.SOURCE_ROOT == ROOT
    assert config.data_root() == ROOT and config.cyber_home() == ROOT / "var" and config.vault_dir() == ROOT / "vault"
    monkeypatch.setenv("CYBER_ROOT", str(tmp_path / "r"))
    assert config.cyber_home() == (tmp_path / "r" / "var").resolve() and config.vault_dir() == (tmp_path / "r" / "vault").resolve()
    monkeypatch.setenv("CYBER_HOME", str(tmp_path / "h"))          # 更具体的变量优先
    assert config.cyber_home() == (tmp_path / "h").resolve() and config.vault_dir() == (tmp_path / "r" / "vault").resolve()


def test_data_root_when_installed_as_package(monkeypatch, tmp_path):
    for k in ("CYBER_ROOT", "CYBER_HOME", "CYBER_VAULT"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(config, "SOURCE_ROOT", None)               # 装成包：没有仓库根目录
    monkeypatch.setenv("HOME", str(tmp_path))
    assert config.install_mode() == "package"
    assert config.data_root() == tmp_path / ".cyberstudio"
    assert config.cyber_home() == (tmp_path / ".cyberstudio" / "var").resolve()
    assert str(config.PACKAGE_DIR) not in str(config.cyber_home())  # 数据不落在安装目录里


def test_cyber_and_cyberstudio_are_the_same_command():
    """装好后有两个命令：简写 cyber 和与包同名的 cyberstudio（官网用后者），都指向同一个入口。"""
    scripts = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["scripts"]
    assert scripts["cyber"] == scripts["cyberstudio"] == "cyberstudio.cli:main"


def check_package_data(pkg: str, subdirs: list[str]) -> None:
    """这些目录里的文件都要随包安装：新增了子目录或文件类型却没写进 package-data 时，这里会失败。"""
    spec = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["setuptools"]["package-data"]
    base = ROOT / "src" / pkg
    for sub in subdirs:
        files = [p for p in (base / sub).rglob("*") if p.is_file() and p.name != ".DS_Store" and "__pycache__" not in p.parts]
        assert files, f"{pkg}/{sub} 是空的"
        for f in files:
            rel = f.relative_to(base).as_posix()
            assert any(fnmatch.fnmatchcase(rel, pat) and rel.count("/") == pat.count("/") for pat in spec[pkg]), \
                f"{pkg}/{rel} 没有被 pyproject.toml 的 package-data 覆盖，装成包后会缺这个文件"


def test_shipped_files_are_covered_by_package_data():
    check_package_data("cyberstudio", ["web", "catalog/data"])          # 面板与能力目录的数据


# ------------------------------------------------------------------ 清单在哪登记，就在哪执行
def _slow_spec(**config_):
    return {"schema_version": "RunSpec.v1", "title": "慢作业", "pipeline": "test",
            "nodes": [{"id": "job", "op": "ext.test.slow-job", "inputs": {}, "config": config_}]}


def test_manifest_runs_from_its_own_directory(env, tmp_path):
    """第三方把清单和脚本放在任何目录里都能登记、能运行：入口命令里的相对路径按清单所在目录解析，不依赖仓库根目录。"""
    ext = tmp_path / "别处的 提供方"                       # 路径里有空格和中文
    ext.mkdir()
    shutil.copy(SLOW_CLI, ext / "run.py")
    man = json.loads(SLOW_MAN.read_text()) | {"entrypoint": "cmd:python run.py", "code_paths": ["run.py"]}
    plat, res = env.svc("platform"), env.svc("researcher")
    assert plat.register(man, base_dir=ext)["ok"]
    plat.set_runtime_env("jobenv", sys.executable)
    r = res.run(_slow_spec(steps=1, step_s=0.0))["result"]
    assert r["status"] == "succeeded", r.get("failure")
    from cyberstudio.registry import base_dir_of
    assert base_dir_of(env.store, "ext.test.slow-job@0.1.0") == ext.resolve()


def test_local_runtime_env_vars_reach_adapter_but_platform_ones_do_not(env):
    plat, res = env.svc("platform"), env.svc("researcher")
    assert plat.register(json.loads(SLOW_MAN.read_text()), base_dir=SLOW_MAN.parent)["ok"]
    with pytest.raises(ValueError, match="CYBER_TOKEN 不能给作业"):
        plat.set_runtime_env("jobenv", sys.executable, env={"JOB_GREETING": "本机", "CYBER_TOKEN": "不该传过去"})
    assert plat.runtime_envs() == [], "被拒的登记没有留下"
    out = plat.set_runtime_env("jobenv", sys.executable, env={"JOB_GREETING": "本机"})
    assert out["env"]["JOB_GREETING"] == "本机"
    r = res.run(_slow_spec(steps=1, step_s=0.0))["result"]
    assert r["status"] == "succeeded", r.get("failure")
    art = next(a for a in env.store.artifacts(run_id=r["run_id"]) if a["kind"] == "SlowJobResult")
    doc = env.store.read_json(art["artifact_id"])
    assert doc["greeting"] == "本机" and doc["has_token"] is False


# ------------------------------------------------------------------ 内容提供方（随平台发行的；第三方的见 test_decoupling.py）
OWN_DIST = types.SimpleNamespace(name="cyberstudio", version="0")


def _fake_provider(calls, *, ready=True, boom=False):
    mod = types.SimpleNamespace()
    mod.PROVIDER = {"title": "假内容", "summary": "测试用", "capabilities": ["shared/test-job"], "options": {"where": "放哪"}}

    def status(svc):
        if boom:
            raise RuntimeError("自检坏了")
        return {"ready": ready, "checks": [{"name": "数据", "ok": ready, "detail": "有" if ready else "没有",
                                            "hint": "" if ready else "cyber provider setup fake --opt where=…", "optional": False}]}

    def setup(svc, **options):
        calls.append(options)
        return {"did": sorted(options)}
    mod.status, mod.setup = status, setup
    return types.SimpleNamespace(name="fake", value="fake_pkg.provider", dist=OWN_DIST, load=lambda: mod)


def test_provider_contract_setup_options_and_error_isolation(env, monkeypatch):
    calls: list[dict] = []
    monkeypatch.setattr(providers, "discover", lambda: {"fake": _fake_provider(calls, ready=False)})
    plat = env.svc("platform")
    rows = plat.providers()
    assert [r["name"] for r in rows] == ["fake"] and rows[0]["ready"] is False and rows[0]["checks"][0]["hint"]
    out = plat.provider_setup("fake", where="/data/x")
    assert calls == [{"where": "/data/x"}] and out["result"] == {"did": ["where"]} and out["status"]["name"] == "fake"
    with pytest.raises(KeyError, match="没有装这个内容提供方"):
        plat.provider_setup("别的")
    # 提供方自己出错不影响列表：错误如实带回
    monkeypatch.setattr(providers, "discover", lambda: {"fake": _fake_provider(calls, boom=True)})
    bad = plat.providers()[0]
    assert bad["ready"] is False and "自检坏了" in bad["error"]
    # 不符合约定的模块说清楚缺什么
    broken = types.SimpleNamespace(name="x", value="x.mod", dist=OWN_DIST, load=lambda: types.SimpleNamespace(PROVIDER={}))
    monkeypatch.setattr(providers, "discover", lambda: {"x": broken})
    assert "缺少 status" in plat.providers()[0]["error"]


# ------------------------------------------------------------------ 安装引导
def _onboard(tmp_path, monkeypatch, **kw):
    monkeypatch.setenv("CYBER_ROOT", str(tmp_path / "root"))
    for k in ("CYBER_HOME", "CYBER_VAULT", "CYBER_ROLE", "CYBER_TOKEN", "CYBER_STRICT_TOKENS"):
        monkeypatch.delenv(k, raising=False)
    said: list[str] = []
    out = onboard.run(None, say=said.append, **kw)
    return out, "\n".join(said)


def test_onboard_from_nothing_is_repeatable_and_gives_next_steps(tmp_path, monkeypatch):
    monkeypatch.setattr(providers, "discover", lambda: {})
    monkeypatch.delenv("DEMO_KEY", raising=False)
    model = {"profile": "demo", "model": "m-1", "base_url": "http://127.0.0.1:9/v1", "api_key_env": "DEMO_KEY"}
    out, text = _onboard(tmp_path, monkeypatch, model=model)
    root = (tmp_path / "root").resolve()
    assert out["first_time"] is True and out["install"]["home"] == str(root / "var") and (root / "vault" / "tokens").is_dir()
    assert out["models"]["default"] == "demo" and out["models"]["profiles"][0]["key_present"] is False
    assert out["next"][0]["command"] == "cyber mcp config", "先给出外部代理的接入方法：这是主要的入口"
    assert out["next"][1]["command"] == "export DEMO_KEY=…"            # 只告诉使用者变量名，不经手密钥
    assert "① 数据目录" in text and "⑤ 下一步" in text and "没有装内容提供方" in text
    # 再来一次：不重建、不丢配置；密钥放进环境后，下一步变成下任务
    monkeypatch.setenv("DEMO_KEY", "k-for-test")
    again, text2 = _onboard(tmp_path, monkeypatch)
    assert again["first_time"] is False and again["models"]["default"] == "demo"
    assert again["models"]["profiles"][0]["key_present"] is True and "k-for-test" not in json.dumps(again, ensure_ascii=False) + text2
    assert any(s["command"].startswith("cyber agent run") for s in again["next"])


def test_onboard_interactive_asks_for_variable_name_never_the_key(tmp_path, monkeypatch):
    monkeypatch.setattr(providers, "discover", lambda: {})
    prompts: list[str] = []
    answers = iter(["y", "https://api.example.com/v1", "some-model", "MY_KEY", "mine"])

    def ask(prompt):
        prompts.append(prompt)
        return next(answers)
    out, _ = _onboard(tmp_path, monkeypatch, interactive=True, ask=ask)
    assert out["models"]["default"] == "mine" and out["models"]["profiles"][0]["api_key_env"] == "MY_KEY"
    assert len(prompts) == 5 and "只要名字，不要密钥" in prompts[3]
    # 把密钥本身当成变量名填进来会被拒绝
    with pytest.raises(ValueError, match="不是密钥本身"):
        _onboard(tmp_path, monkeypatch, model={"model": "m", "base_url": "https://x/v1", "api_key_env": "sk-abcdefghijklmnop"})


def test_onboard_registers_providers_without_downloading_and_survives_a_bad_one(tmp_path, monkeypatch):
    calls: list[dict] = []
    good = _fake_provider(calls, ready=False)
    bad = _fake_provider([], ready=True)
    bad.load().setup = lambda svc, **o: (_ for _ in ()).throw(RuntimeError("登记失败"))
    monkeypatch.setattr(providers, "discover", lambda: {"fake": good, "bad": bad})
    out, text = _onboard(tmp_path, monkeypatch, skip_model=True)
    assert calls == [{}]                                   # 默认只做登记：不带任何会触发下载的选项
    assert out["provider_setup"]["fake"]["ok"] and "登记失败" in out["provider_setup"]["bad"]["error"]
    assert any("cyber provider setup fake" in s["command"] for s in out["next"]) and "登记时出错" in text
    with pytest.raises(KeyError, match="没有装这些内容提供方"):
        _onboard(tmp_path, monkeypatch, skip_model=True, provider_names=["不存在"])


def test_default_model_resolution(env):
    svc = env.svc("platform")
    assert svc.default_model() is None
    svc.set_model_profile("a", provider="openai-compatible", model="m1", base_url="https://x/v1", api_key_env="A_KEY")
    assert svc.default_model() == "a"                      # 只有一个配置时就是它
    svc.set_model_profile("b", provider="openai-compatible", model="m2", base_url="https://y/v1", api_key_env="B_KEY")
    assert svc.default_model() is None                     # 两个配置且没选过：不猜
    assert svc.set_default_model("b") == {"default_model": "b"} and svc.default_model() == "b"
    with pytest.raises(KeyError):
        svc.set_default_model("没有这个")


def test_doctor_reports_install_state(env, capsys):
    from cyberstudio.cli import main
    main(["--home", str(env.home), "--json", "doctor"])
    rep = json.loads(capsys.readouterr().out)
    assert rep["install"]["mode"] == "source" and rep["install"]["home"] == str(env.home)
    assert rep["integrity_failures"] == [] and isinstance(rep["providers"], list) and rep["next"]
    assert rep["research_guard"]["status"]                 # 源码检出里照常自检；装成包时报告“不适用”
