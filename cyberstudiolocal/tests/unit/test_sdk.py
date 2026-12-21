"""Python SDK：公开的名字、身份与权限、经服务层完成探测、运行、对照与研究记忆。"""
from __future__ import annotations

import json

import pytest

from cyberstudio import sdk
from cyberstudio.config import AuthenticationError
from cyberstudio.schemas import ExperimentSpec, ProbeSpec, RunSpec
from cyberstudio.security import PermissionDenied
from tests.conftest import fixture_b

PUBLIC = {"connect", "probe", "pipelines", "Cyber", "RunSpec", "ExperimentSpec", "ProbeSpec",
          "standard_probe_library", "holdout_probe_set"}
BUILDERS = {"pipeline_a", "pipeline_b", "holdout_setup", "e15_experiment", "physics_experiment", "robustness_experiment"}


@pytest.fixture()
def cs(env):
    svc = sdk.connect(home=env.home, session="sdk-test")
    yield svc
    svc.close()


# ---------------------------------------------------------------------- 公开的名字
def test_public_names():
    assert set(sdk.__all__) == PUBLIC
    assert all(hasattr(sdk, n) for n in PUBLIC)
    assert BUILDERS <= set(dir(sdk.pipelines))


# ---------------------------------------------------------------------- 身份
def test_identity_comes_from_the_environment(env, monkeypatch):
    cs = sdk.connect(home=env.home)
    assert cs.whoami()["role"] == "researcher" and cs.whoami()["session"] == ""
    cs.close()
    monkeypatch.setenv("CYBER_SESSION", "s-42")
    cs = sdk.connect(home=env.home)
    assert cs.whoami()["session"] == "s-42"
    cs.close()
    cs = sdk.connect(home=env.home, role="viewer")
    assert cs.whoami()["role"] == "viewer"
    cs.close()


def test_privileged_identity_needs_a_token(env, monkeypatch):
    """要特权身份：读得到登记的 vault 时自动取令牌；严格令牌模式下要显式给，没给或给错就报错，不降成研究者继续。"""
    monkeypatch.setenv("CYBER_ROLE", "platform")
    cs = sdk.connect(home=env.home)
    assert cs.whoami()["role"] == "platform" and cs.whoami()["authenticated"]
    cs.close()
    monkeypatch.setenv("CYBER_STRICT_TOKENS", "1")
    with pytest.raises(AuthenticationError, match="没有给令牌"):
        sdk.connect(home=env.home)
    with pytest.raises(AuthenticationError, match="令牌不对"):
        sdk.connect(home=env.home, token="not-the-token")
    token = (env.vault / "tokens" / "platform.token").read_text().strip()
    cs = sdk.connect(home=env.home, token=token)
    assert cs.whoami()["role"] == "platform" and cs.whoami()["authenticated"]
    cs.close()


# ---------------------------------------------------------------------- 规格
def test_probe_builds_a_valid_spec():
    p = sdk.probe("my-step", "step", ["mcp"], amplitude=0.2, duration_s=2.0, purpose="fit")
    spec = ProbeSpec.model_validate(p)
    assert spec.probe_id == "my-step" and spec.params == {"amplitude": 0.2} and spec.purpose == "fit"
    with pytest.raises(ValueError):
        sdk.probe("bad", "no-such-kind", ["mcp"])


def test_pipeline_builders_make_valid_specs():
    runs = [sdk.pipelines.pipeline_a(), sdk.pipelines.pipeline_b(), sdk.pipelines.holdout_setup()]
    exps = [sdk.pipelines.e15_experiment("a-x"), sdk.pipelines.e15_experiment("a-x", control_eval=True),
            sdk.pipelines.physics_experiment("a-x"), sdk.pipelines.physics_experiment("a-x", holdout_obs_artifact="a-y"),
            sdk.pipelines.robustness_experiment("a-x"), sdk.pipelines.robustness_experiment("a-x", dimension="reference")]
    for r in runs:
        RunSpec.model_validate(r)
    for e in exps:
        ExperimentSpec.model_validate(e)
        RunSpec.model_validate(e["base"])
    with pytest.raises(ValueError):
        sdk.pipelines.robustness_experiment("a-x", dimension="other")


# ---------------------------------------------------------------------- 经服务层
def test_probing_a_hidden_target_costs_budget(cs):
    before = {b["ledger_id"]: b["used"] for b in cs.budget("hidden/fixture-h1")}
    out = cs.probe("hidden/fixture-h1", sdk.probe("q1", "step", ["mcp"], amplitude=0.2, duration_s=2.0),
                   template="fixture-linear-v1")
    assert out["status"] == "succeeded" and out["observations"]
    obs = cs.observation(out["observations"])
    assert len(obs) == 1 and any(k != "probe" for k in obs[0])
    after = {b["ledger_id"]: b["used"] for b in cs.budget("hidden/fixture-h1")}
    led = "target:hidden/fixture-h1/research:hidden_probes"
    assert after[led] == before[led] + 1                      # 记在研究者的额度上


def test_probe_defaults_come_from_the_target(cs, capsys):
    """不点名模板与初始姿态：用目标登记的那个模板，和它的默认姿态；开发仿真没有登记，用第一个模板。"""
    from cyberstudio.cli import main
    for target, template in (("hidden/fixture-h1", "fixture-linear-v1"), ("source", "finger-v1")):
        out = cs.probe(target, sdk.probe("q", "step", ["mcp"], amplitude=0.2, duration_s=1.0))
        assert out["status"] == "succeeded", out["failure"]
        config = cs.store.run(out["run_id"])["spec"]["nodes"][0]["config"]
        assert config["template"] == template and config["custom"][0]["q0"] == {"mcp": 0.55, "pip": 0.6}
    main(["--home", str(cs.store.home), "--json", "probe", "hidden/fixture-h1", "--duration", "1"])
    out = capsys.readouterr().out
    assert cs.store.run(json.loads(out)["run_id"])["spec"]["nodes"][0]["config"]["custom"][0]["channels"] == ["mcp"]
    assert sdk.probe("q", "step", ["没有这个通道"])["q0"] == {}, "哪个模板都没有的通道：不猜，目标侧会拒绝"


def test_run_compare_and_remember(cs):
    a = cs.run(fixture_b(control_eval=False))
    b = cs.run(fixture_b(control_eval=False, max_nfev=15))
    assert a["result"]["status"] == b["result"]["status"] == "succeeded"
    cmp = cs.compare(a["run_id"], b["run_id"], interventions=["fit.config.max_nfev"])
    assert cmp["valid"], cmp
    item = cs.memory_add("finding", "SDK 测试", links={"runs": [a["run_id"], b["run_id"]]})
    assert cs.memory(session="sdk-test")[0]["item_id"] == item["item_id"]
    assert cs.memory(session="sdk-test")[0]["links"]["runs"] == [a["run_id"], b["run_id"]]


def test_researcher_cannot_do_privileged_things(cs, env):
    led = "target:hidden/fixture-h1/research:hidden_probes"
    with pytest.raises(PermissionDenied):
        cs.grant(led, 10)
    base = {"schema_version": "AlgorithmManifest.v1", "algorithm_id": "builtin.sdk.forged", "version": "0.1.0",
            "owner": "sdk", "entrypoint": "cmd:python x.py", "code_paths": ["x.py"], "inputs": {}, "outputs": {"x": "Note"}}
    with pytest.raises(PermissionDenied):
        cs.register(base)
    art = env.store.put_artifact(kind="AuditDetail", payload={"x": 1}, run_id="", attempt=0, node="audit", output_name="d",
                                 evidence_kind="sim", provenance={}, visibility="auditor", emit_event=False)
    with pytest.raises(PermissionDenied):
        cs.read_artifact(art["artifact_id"])
    assert any(a["artifact_id"] == art["artifact_id"] and a.get("sealed") for a in cs.artifacts(kind="AuditDetail"))
    denied = {r["action"] for r in env.store.access_log(limit=50, denied_only=True)}
    assert {"budget.grant", "registry.register:builtin", "artifact.read"} <= denied        # 拒绝都留痕
