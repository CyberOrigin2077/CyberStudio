"""默认拒绝、认证失败就报错、写操作都查权限、授予的数额要合法。"""
from __future__ import annotations

import ast
import math
from pathlib import Path

import pytest

from cyberstudio import cli
from cyberstudio.config import ROLES, AuthenticationError, Principal, resolve_principal
from cyberstudio.schemas.core import NAMESPACES
from cyberstudio.security import PERMISSIONS, PermissionDenied, allowed, check
from tests.conftest import fixture_b

SRC = Path(__file__).resolve().parents[2] / "src"
LEDGER = "target:hidden/fixture-h1/research:hidden_probes"


def _who(role):
    return Principal(role=role, session="t", authenticated=True)


# ---------------------------------------------------------------------- 默认拒绝
def test_unlisted_actions_are_denied_to_everyone(env):
    for role in ROLES:
        assert not allowed(_who(role), "没有登记.的操作")
    with pytest.raises(PermissionDenied, match="默认拒绝"):
        check(env.store, _who("platform"), "没有登记.的操作", "x")
    row = env.store.access_log(limit=1, denied_only=True)[0]
    assert row["action"] == "没有登记.的操作" and "默认拒绝" in row["reason"], "拒绝要留痕"


def _actions() -> dict[str, list[str]]:
    """src 里每一处 check(store, principal, 操作, …) 与 allowed(principal, 操作) 用到的操作名 → 出现的位置。
    f 字符串展开成它可能的取值（只认 registry.register:{命名空间}）。"""
    out: dict[str, list[str]] = {}
    for p in sorted(SRC.rglob("*.py")):
        tree = ast.parse(p.read_text())
        names = {a.asname or a.name: a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
                 and (n.module or "").endswith("security") for a in n.names}
        if p.name == "security.py":
            names = {}
        for n in ast.walk(tree):
            if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and names.get(n.func.id) in ("check", "allowed")):
                continue
            arg = n.args[2 if names[n.func.id] == "check" else 1]
            where = f"{p.relative_to(SRC)}:{n.lineno}"
            if isinstance(arg, ast.Constant):
                found = [arg.value]
            elif isinstance(arg, ast.JoinedStr) and arg.values[0].value == "registry.register:" and len(arg.values) == 2:
                found = [f"registry.register:{ns}" for ns in NAMESPACES]
            else:
                found = [f"（看不出操作名）{ast.unparse(arg)}"]
            for a in found:
                out.setdefault(a, []).append(where)
    return out


def test_every_checked_action_is_listed():
    found = _actions()
    assert len(found) > 15, "扫描没有找到权限检查，规则可能失效了"
    missing = {a: where for a, where in found.items() if a not in PERMISSIONS}
    assert not missing, f"这些操作没有登记进权限表，会一律被拒：{missing}"


# ---------------------------------------------------------------------- 写操作都查权限
WRITES = {
    "登记模型配置": ("model.configure", lambda c, x: c.set_model_profile("m", provider="openai-compatible", model="x")),
    "设默认模型": ("model.configure", lambda c, x: c.set_default_model("m")),
    "登记算法": ("registry.register:ext", lambda c, x: c.register({
        "algorithm_id": "ext.t.x", "version": "0.1.0", "owner": "t", "entrypoint": "cmd:python x.py", "outputs": {"o": "Note"}})),
    "登记技能": ("runtime.configure", lambda c, x: c.register_skills_dir("s", x["dir"])),
    "登记执行环境": ("runtime.configure", lambda c, x: c.set_runtime_env("e", "/bin/sh")),
    "授权密钥": ("secret.grant", lambda c, x: c.grant_secret("X_KEY", "e")),
    "收回密钥的授权": ("secret.grant", lambda c, x: c.revoke_secret("X_KEY", "e")),
    "看远程作业": ("runtime.inspect", lambda c, x: c.runtime_jobs("e")),
    "清远程作业": ("runtime.configure", lambda c, x: c.runtime_gc("e")),
    "提交运行": ("run.submit", lambda c, x: c.run(fixture_b(control_eval=False))),
    "重试": ("run.submit", lambda c, x: c.retry(x["a"])),
    "恢复": ("run.recover", lambda c, x: c.recover()),
    "确认失联的作业停了": ("run.recover:confirm", lambda c, x: c.confirm_stopped(x["a"], "x")),
    "做实验": ("run.submit", lambda c, x: c.experiment(x["experiment"])),
    "记对照": ("record.write", lambda c, x: c.compare(x["a"], x["b"])),
    "记实验报告": ("record.write", lambda c, x: c.experiment_report(x["eid"])),
    "记反馈": ("record.write", lambda c, x: c.feedback_export(x["a"])),
    "记研究记忆": ("memory.write", lambda c, x: c.memory_add("note", "x")),
    "写组织观测": ("org.observe", lambda c, x: c.observe({"kind": "call.started"})),
    "建研究项目": ("project.create", lambda c, x: c.create_project("x", "x")),
    "改研究项目": ("project.revise", lambda c, x: c.revise_project(x["pid"], base_revision=1, reason="x", goal="y")),
    "往项目里挂": ("project.link", lambda c, x: c.link_project(x["pid"], "run", x["a"])),
    "带着项目提交运行": ("project.link", lambda c, x: c.run(fixture_b(control_eval=False), project_id=x["pid"])),
    "作废产物": ("invalidate", lambda c, x: c.invalidate(x["artifact"], "x")),
    "补血缘": ("lineage.backfill", lambda c, x: c.lineage_backfill(apply=True)),
    "晋升孪生": ("twin.promote", lambda c, x: c.promote_twin(x["artifact"], "x")),
    "授予预算": ("budget.grant", lambda c, x: c.grant(LEDGER, 1)),
    "冻结任务": ("task.freeze", lambda c, x: c.freeze_task("T0")),
    "改任务": ("task.edit", lambda c, x: c.propose_task_version("T0", {})),
}


def _experiment():
    base = fixture_b(control_eval=False)
    return {"schema_version": "ExperimentSpec.v1", "title": "x", "kind": "physics", "hypothesis": "x", "base": base,
            "arms": [{"name": "a", "role": "control"}, {"name": "b", "overrides": {"fit.config.max_nfev": 15}}],
            "interventions": ["fit.config.max_nfev"], "seeds": [0]}


@pytest.fixture()
def world(env, tmp_path):
    """一个做过两次运行与一组实验的实验库，供下面逐项尝试。"""
    res = env.svc()
    a, b = (res.run(fixture_b(control_eval=False, max_nfev=n))["run_id"] for n in (25, 15))
    eid = res.experiment(_experiment(), run=False)["experiment_id"]
    return {"a": a, "b": b, "eid": eid, "artifact": res.artifacts(run_id=a)[0]["artifact_id"], "dir": tmp_path,
            "experiment": _experiment(), "pid": res.create_project("x", "x")["project_id"]}


def test_viewer_cannot_write_anything(env, world):
    tables = ("experiments", "comparisons", "artifacts", "feedback", "memory_items", "runs", "meta", "ledger_entries",
              "org_observations", "research_projects", "research_project_revisions", "research_links")

    def rows():
        return {t: env.store.q1(f"SELECT COUNT(*) n FROM {t}")["n"] for t in tables}
    viewer, before = env.svc("viewer"), rows()
    for name, (action, do) in WRITES.items():
        with pytest.raises(PermissionDenied) as e:
            do(viewer, world)
        assert e.value.action == action, name
        assert env.store.access_log(limit=1, denied_only=True)[0]["action"] == action, f"{name}：拒绝要留痕"
    assert rows() == before, "被拒的操作不留下任何记录"


def test_researcher_keeps_its_everyday_writes(env, world):
    res = env.svc()
    assert res.set_model_profile("m", provider="openai-compatible", model="x")["name"] == "m"
    assert res.set_default_model("m")
    assert res.compare(world["a"], world["b"], interventions=["fit.config.max_nfev"])["comparison_id"]
    assert res.experiment_report(world["eid"])["artifact_id"] and res.feedback_export(world["a"])["artifact_id"]


# ---------------------------------------------------------------------- 认证失败就报错
def test_wrong_token_is_an_error_not_a_downgrade(env, monkeypatch):
    monkeypatch.setenv("CYBER_TOKEN", "不是这个")
    for role in ("platform", "auditor", "owner:mimic"):
        with pytest.raises(AuthenticationError, match="令牌不对"):
            resolve_principal(role, "s", store=env.store)
    row = env.store.access_log(limit=1, denied_only=True)[0]
    assert (row["action"], row["resource"], row["session"]) == ("auth", "role:owner", "s")
    assert "不是这个" not in str(row), "令牌不进日志"
    assert resolve_principal("researcher", "s", store=env.store).role == "researcher", "不要特权身份的照常"


@pytest.mark.parametrize("argv", [["whoami"], ["runs"], ["budget"]])
@pytest.mark.parametrize("how", ["--as", "CYBER_ROLE"])
def test_cli_exits_when_the_requested_identity_fails(env, monkeypatch, capsys, argv, how):
    """只读的命令也一样：要了平台身份又没通过认证，就不以研究者身份继续。"""
    monkeypatch.setenv("CYBER_TOKEN", "不是这个")
    if how == "CYBER_ROLE":
        monkeypatch.setenv("CYBER_ROLE", "platform")
    with pytest.raises(SystemExit) as e:
        cli.main(["--home", str(env.home)] + (["--as", "platform"] if how == "--as" else []) + argv)
    out = capsys.readouterr()
    assert e.value.code == 3 and "不能以 platform 身份执行" in out.err and not out.out


def test_onboarding_explains_a_failed_identity(env, monkeypatch):
    from cyberstudio import onboard
    monkeypatch.setenv("CYBER_TOKEN", "不是这个")
    with pytest.raises(PermissionError, match="取不到平台身份"):
        onboard.run(str(env.home), skip_model=True, skip_providers=True, say=lambda s: None)


# ---------------------------------------------------------------------- 授予预算
@pytest.mark.parametrize("amount", [0, -1, math.nan, math.inf, -math.inf, "nan"])
def test_grant_needs_a_finite_positive_amount(env, amount):
    plat, before = env.svc("platform"), env.store.ledger(LEDGER)
    entries = len(env.store.ledger_entries())
    with pytest.raises(ValueError, match="有限的正数"):
        plat.grant(LEDGER, amount)
    assert env.store.ledger(LEDGER) == before and len(env.store.ledger_entries()) == entries


def test_grant_needs_an_existing_ledger(env):
    plat = env.svc("platform")
    with pytest.raises(KeyError, match="没有这个预算账本"):
        plat.grant("target:没有/research:hidden_probes", 5)
    assert not env.store.ledger_entries("target:没有/research:hidden_probes"), "不留下没有账本的流水"
    got = plat.grant(LEDGER, 2)
    assert got["granted"] == env.store.ledger(LEDGER)["granted"] and env.store.ledger_entries(LEDGER)[-1]["kind"] == "grant"


@pytest.mark.parametrize("argv", [["budget", "grant"], ["budget", "grant", LEDGER], ["budget", "grant", LEDGER, "nan"],
                                  ["budget", "grant", LEDGER, "很多"], ["budget", "grant", "没有的账本", "1"]])
def test_cli_grant_reports_bad_arguments(env, capsys, argv):
    with pytest.raises(SystemExit) as e:
        cli.main(["--home", str(env.home), "--as", "platform", *argv])
    assert e.value.code == 2 and capsys.readouterr().err.startswith("✗")
