"""优化研发线 P0 的平台能力：候选控制器、冻结基线比对、Hidden 黑盒探测与留出集评测的预算与去重、工具需求、
案例模板与报告、Source 侧扰动事件构造、跨平台相对敏感度。"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from cyberstudio.config import Principal
from cyberstudio.security import PermissionDenied
from cyberstudio.store import Store
from sim2sim import baseline as BL
from sim2sim import controllers as CT
from sim2sim import integrate as I
from sim2sim.analysis import metrics as M
from sim2sim.analysis import report as R
from sim2sim.bundle import BundleWriter


def _who(role="researcher", session="t"):
    return Principal(role=role, session=session, authenticated=True)


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "home")
    yield s
    s.close()


def _cand_file(tmp_path, cid="c1", params=None, rationale="依据 S05：执行延迟敏感", **extra):
    p = tmp_path / f"{cid}-{abs(hash(json.dumps(params, sort_keys=True))) % 10**6}.json"
    p.write_text(json.dumps({"schema_version": CT.SCHEMA, "candidate_id": cid, "rationale": rationale,
                             "params": params if params is not None else {"ema_alpha": 0.4}, **extra}))
    return p


# ------------------------------------------------------------------ 候选控制器
def test_validate_params_rejects_unknown_out_of_range_and_wrong_type():
    with pytest.raises(CT.CandidateError):
        CT.validate_params({"gain": 1.0})
    with pytest.raises(CT.CandidateError):
        CT.validate_params({"ema_alpha": 1.5})
    with pytest.raises(CT.CandidateError):
        CT.validate_params({"warmup_steps": 2.5})
    with pytest.raises(CT.CandidateError):
        CT.validate_params({"obs_extrapolate_steps": True})
    assert CT.validate_params({"rate_limit": None, "action_scale": 1}) == {"rate_limit": None, "action_scale": 1.0}


def test_load_candidate_requires_id_and_rationale_and_digest_ignores_formatting(tmp_path):
    a = tmp_path / "a.json"
    a.write_text(json.dumps({"schema_version": CT.SCHEMA, "candidate_id": "x y", "rationale": "r", "params": {}}))
    with pytest.raises(CT.CandidateError):
        CT.load_candidate(a)
    a.write_text(json.dumps({"schema_version": CT.SCHEMA, "candidate_id": "x", "params": {}}))
    with pytest.raises(CT.CandidateError):
        CT.load_candidate(a)
    doc = {"schema_version": CT.SCHEMA, "candidate_id": "x", "rationale": "r", "params": {"ema_alpha": 0.4}}
    a.write_text(json.dumps(doc))
    b = tmp_path / "b.json"
    b.write_text(json.dumps(dict(reversed(list(doc.items()))), indent=4))
    assert CT.load_candidate(a)["sha256"] == CT.load_candidate(b)["sha256"]


def test_effective_defaults_to_profile_values():
    base = {"action_scale": 0.5, "ema_alpha": 0.3, "warmup_steps": 20}
    eff = CT.effective(base, None)
    assert eff == {"action_scale": 0.5, "ema_alpha": 0.3, "warmup_steps": 20, "rate_limit": None,
                   "obs_extrapolate_steps": 0, "act_delay_assumed": 0}
    assert CT.effective(base, {"ema_alpha": 0.5})["ema_alpha"] == 0.5
    assert CT.describe(None)["candidate_id"] == "baseline"


# ------------------------------------------------------------------ Deploy 中的候选语义（合成小模型）
mujoco = pytest.importorskip("mujoco")


def _init(env):
    qpos = np.array(env.m.qpos0, dtype=np.float64)
    qpos[0:2] = env.default_q
    return {"qpos": qpos, "qvel": np.zeros(env.m.nv), "mocap_pos": [0.0, 0.0, 0.5], "mocap_quat": [1.0, 0, 0, 0]}


def _roll(env, actions):
    env.reset(_init(env), goals=np.array([[1.0, 0, 0, 0]]))
    out = []
    for a in actions:
        o, info = env.step(a)
        out.append((o.copy(), env.target.copy(), info["ctrl"].copy(), env.d.qpos.copy()))
    return out


def test_candidate_equal_to_baseline_is_bit_identical(toy):
    from sim2sim.deploy.env import DeployEnv
    path, prof = toy
    acts = np.random.default_rng(0).uniform(-1, 1, size=(12, 2))
    a = _roll(DeployEnv(path, prof), acts)
    b = _roll(DeployEnv(path, prof, controller={"ema_alpha": 0.3, "action_scale": 0.5, "warmup_steps": 3}), acts)
    for x, y in zip(a, b):
        for u, v in zip(x, y):
            assert np.array_equal(u, v)


def test_rate_limit_bounds_target_change_after_ema(toy):
    from sim2sim.deploy.env import DeployEnv
    path, prof = toy
    env = DeployEnv(path, prof, controller={"rate_limit": 0.01, "ema_alpha": 1.0})
    acts = np.random.default_rng(1).uniform(-1, 1, size=(15, 2))
    rows = _roll(env, acts)
    prev = env.default_q
    for k, (_, tgt, _, _) in enumerate(rows):
        if k >= 3:   # 预热期之后
            assert np.max(np.abs(tgt - prev)) <= 0.01 + 1e-12
        prev = tgt


def test_obs_extrapolation_changes_observation_not_physics_until_policy_reacts(toy):
    from sim2sim.deploy.env import DeployEnv
    path, prof = toy
    acts = np.zeros((6, 2))
    a = _roll(DeployEnv(path, prof), acts)
    b = _roll(DeployEnv(path, prof, controller={"obs_extrapolate_steps": 2}), acts)
    for x, y in zip(a, b):   # 动作固定为 0：物理轨迹不受观测处理影响
        assert np.array_equal(x[3], y[3])
    assert any(not np.array_equal(x[0], y[0]) for x, y in zip(a[2:], b[2:]))


# ------------------------------------------------------------------ 冻结基线比对与指标
def test_baseline_compare_reports_field_level_mismatches():
    ref = [{"episode": 0, "goals": 3, "end_reason": "drop", "steps": 10, "qpos_sha256": "a"},
           {"episode": 1, "goals": 5, "end_reason": "timeout", "steps": 20, "qpos_sha256": "b"}]
    same = BL.compare(ref, [dict(r) for r in ref])
    assert same["ok"] and same["identical"] == 2
    new = [dict(ref[0]), dict(ref[1], qpos_sha256="c", goals=6)]
    diff = BL.compare(ref, new)
    assert not diff["ok"] and diff["identical"] == 1
    assert set(diff["mismatches"][0]["fields"]) == {"goals", "qpos_sha256"}
    assert BL.compare(ref, new[:1])["mismatches"][0]["fields"] == ["缺回合"]


def test_paired_goals_drop_and_relative_sensitivity():
    r = M.paired_goals_drop([4, 4, 2], [5, 3, 2], [False, True, False], [False, False, True])
    assert r["goals_diff_mean"] == 0.0 and r["b_more"] == 1 and r["a_more"] == 1 and r["ties"] == 1
    assert r["drop_only_a"] == 1 and r["drop_only_b"] == 1
    s_nom, s_lvl = [10, 10, 10, 10], [5, 5, 5, 5]
    d_nom, d_lvl = [8, 8, 8, 8], [8, 8, 8, 8]
    x = M.relative_sensitivity(s_nom, s_lvl, d_nom, d_lvl)
    assert x["source_rel"] == 0.5 and x["deploy_rel"] == 1.0 and x["diff"] == 0.5
    z = M.relative_sensitivity([0, 0], [1, 1], [1, 1], [1, 1])
    assert z["source_rel"] is None and z["diff"] is None
    json.dumps(z, allow_nan=False)


# ------------------------------------------------------------------ 平台登记、预算与去重
def test_baseline_register_is_platform_only_and_immutable(store):
    with pytest.raises(PermissionDenied):
        I.baseline_register(store, _who("researcher"), "wuji-reorient-v1")
    a = I.baseline_register(store, _who("platform"), "wuji-reorient-v1")
    b = I.baseline_register(store, _who("platform"), "wuji-reorient-v1")
    assert a["artifact_id"] == b["artifact_id"] and b["version"] == a["version"]
    assert I.baseline_get(store, "wuji-reorient-v1")["reference"]["results_sha256"] == a["results_sha256"]


def test_candidate_register_immutable_per_id(store, tmp_path):
    p = _who("researcher", "res-01")
    r = I.candidate_register(store, p, _cand_file(tmp_path))
    assert r["params"] == {"ema_alpha": 0.4}
    assert I.candidate_register(store, p, _cand_file(tmp_path))["duplicate"]
    with pytest.raises(ValueError):
        I.candidate_register(store, p, _cand_file(tmp_path, params={"ema_alpha": 0.5}))
    with pytest.raises(PermissionDenied):
        I.candidate_register(store, _who("viewer"), _cand_file(tmp_path, cid="c2"))
    rows = I.candidate_list(store)
    assert [x["candidate_id"] for x in rows] == ["c1"] and rows[0]["session"] == "res-01"


def test_grant_platform_only_and_additional_grants(store):
    with pytest.raises(PermissionDenied):
        I.grant(store, _who("researcher"), "holdout-opt", 3)
    assert I.grant(store, _who("platform"), "holdout-opt", 3)["remaining"] == 3
    assert I.grant(store, _who("platform"), "holdout-opt", 2)["remaining"] == 5
    with pytest.raises(KeyError):
        I.grant(store, _who("platform"), "nope", 1)


def test_grant_needs_a_finite_positive_amount(store):
    """NaN 和任何数比都不成立，单看 <= 0 拦不住。"""
    for amount in (float("nan"), float("inf"), 0, -2):
        with pytest.raises(ValueError, match="有限的正数"):
            I.grant(store, _who("platform"), "holdout-opt", amount)
    assert store.ledger("budget:s2s:holdout-opt:evals") is None


def _fake_platform(tmp_path, calls, *, fail=False):
    """替身：代替上游虚拟环境里的平台子进程，产出与真实入口同样血缘字段的小产物包。"""
    def run(args):
        calls.append(list(args))
        if fail:
            raise RuntimeError("平台子进程失败（测试）")
        out = Path(args[args.index("--out") + 1])
        cfg = {}
        if args[0] == "hidden-probe":
            raw = Path(args[args.index("--request") + 1]).read_bytes()
            import hashlib
            req = json.loads(raw)
            ctl = req.get("controller") or {}
            # 与真实入口（experiments hidden-probe）写的血缘与配置字段一致
            lin = {"target": "hidden/wuji-reorient-h1", "request_sha256": hashlib.sha256(raw).hexdigest(),
                   "hidden_commitment": "c0ffee",
                   "controller": {"candidate_id": ctl.get("candidate_id", "baseline"), "params": ctl.get("params") or {}}}
            cfg = {"request_id": req.get("request_id"), "mode": req.get("mode"), "episodes": req.get("episodes")}
            exp = "PROBE"
        else:
            cid = "baseline"
            if "--controller" in args:
                cid = json.loads(Path(args[args.index("--controller") + 1]).read_text())["candidate_id"]
            lin = {"controller": {"candidate_id": cid}, "holdout_commitment": "beef"}
            if "--policy-bundle" in args:     # 与真实入口一致：记策略导出包、ONNX 摘要与研究版本
                import hashlib
                pdir = Path(args[args.index("--policy-bundle") + 1])
                plin = json.loads((pdir / "manifest.json").read_text())["lineage"]
                lin.update(policy_bundle=pdir.name, research_commit=plin.get("research_commit"),
                           policy_onnx_sha256=hashlib.sha256((pdir / "policy.onnx").read_bytes()).hexdigest())
            exp = "HOLDOUT"
        w = BundleWriter(out, experiment=exp, title=exp, question="", config=cfg, lineage=lin)
        w.put_json("summary.json", {"arms": {}})
        w.add_arm("hidden" if exp == "PROBE" else "nominal", env="hidden")
        if exp == "PROBE":
            w.add_episode("hidden", 0, {"cmd": np.zeros((3, 8), np.int32)}, {"steps": 2, "end_reason": "timeout"})
        b = w.finish()
        return {"bundle": str(b), "aggregate": {"n": 1}, "arms": {}, "overall_goals_mean": 1.0}
    return run


def _probe_req(tmp_path, name="r1", **kw):
    p = tmp_path / f"{name}.json"
    p.write_text(json.dumps({"schema_version": "HiddenProbeRequest.v1", "request_id": name,
                             "target": "hidden/wuji-reorient-h1", "mode": "closed_loop", "episodes": [0, 1, 2], **kw}))
    return p


def test_hidden_probe_budget_dedupe_refund_and_registered_only(store, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(I, "_run_platform_subprocess", _fake_platform(tmp_path, calls))
    res = _who("researcher")
    with pytest.raises(PermissionError):           # 尚未授予预算
        I.hidden_probe(store, res, _probe_req(tmp_path), out_root=tmp_path / "out")
    I.grant(store, _who("platform"), "hidden/wuji-reorient-h1", 5)
    with pytest.raises(PermissionDenied):
        I.hidden_probe(store, _who("viewer"), _probe_req(tmp_path), out_root=tmp_path / "out")
    with pytest.raises(ValueError):                # 临时参数不行，只接受已登记候选
        I.hidden_probe(store, res, _probe_req(tmp_path, "r2", controller={"params": {"ema_alpha": 0.4}}),
                       out_root=tmp_path / "out")
    with pytest.raises(KeyError):
        I.hidden_probe(store, res, _probe_req(tmp_path, "r3", controller_id="nope"), out_root=tmp_path / "out")
    I.candidate_register(store, res, _cand_file(tmp_path))
    r1 = I.hidden_probe(store, res, _probe_req(tmp_path, "r4", controller_id="c1"), out_root=tmp_path / "out")
    assert r1["charged"] == 3 and r1["remaining"] == 2
    again = I.hidden_probe(store, res, _probe_req(tmp_path, "r4", controller_id="c1"), out_root=tmp_path / "out")
    assert again["duplicate"] and again["charged"] == 0 and len(calls) == 1
    with pytest.raises(PermissionError):           # 预算不足（剩 2，要 3）
        I.hidden_probe(store, res, _probe_req(tmp_path, "r5"), out_root=tmp_path / "out")
    monkeypatch.setattr(I, "_run_platform_subprocess", _fake_platform(tmp_path, calls, fail=True))
    with pytest.raises(RuntimeError):              # 执行失败退回预算
        I.hidden_probe(store, res, _probe_req(tmp_path, "r6", episodes=[0]), out_root=tmp_path / "out")
    assert store.ledger(I.LEDGERS["hidden/wuji-reorient-h1"][0])["remaining"] == 2


def test_holdout_eval_once_per_candidate_and_limited(store, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(I, "_run_platform_subprocess", _fake_platform(tmp_path, calls))
    res = _who("researcher")
    with pytest.raises(PermissionError):
        I.holdout_eval(store, res, "baseline", out_root=tmp_path / "h")
    I.grant(store, _who("platform"), "holdout-opt", 2)
    a = I.holdout_eval(store, _who("platform"), "baseline", out_root=tmp_path / "h")
    assert a["remaining_evals"] == 1
    assert I.holdout_eval(store, res, "baseline", out_root=tmp_path / "h")["duplicate"]
    with pytest.raises(KeyError):
        I.holdout_eval(store, res, "c1", out_root=tmp_path / "h")
    I.candidate_register(store, res, _cand_file(tmp_path))
    assert I.holdout_eval(store, res, "c1", out_root=tmp_path / "h")["remaining_evals"] == 0
    I.candidate_register(store, res, _cand_file(tmp_path, cid="c2", params={"ema_alpha": 0.35}))
    with pytest.raises(PermissionError):
        I.holdout_eval(store, res, "c2", out_root=tmp_path / "h")
    assert len(calls) == 2


def test_tool_requests_and_case_template_report(store):
    r = I.tool_request(store, _who("researcher"), "多指系统辨识工具", "需要按手指分别估计 Kp/Kd", case_id="case-x",
                       priority="P0")
    rows = I.tool_requests(store)
    assert len(rows) == 1 and rows[0]["item_id"] == r["item_id"] and "[工具需求][P0]" in rows[0]["title"]
    doc = I.case_template("case-opt-1")
    assert doc["case_id"] == "case-opt-1" and doc["baseline"] == "wuji-reorient-v1"
    doc.update(title="t", decisions=[{"experiment": "E1", "why_first": "最便宜", "budget": "64 回合",
                                      "not_yet_excluded": ["摩擦"]}],
               candidates=[{"candidate_id": "c1", "status": "evaluated",
                            "evaluations": {"nominal_vs_baseline": -0.5, "holdout": None}}],
               negative_results=[{"what": "EMA 0.5 大幅变差", "runs": ["s2s-x"]}])
    md = R.markdown(doc)
    for heading in ("## 实验决策", "## 候选改进", "## 无效或有副作用的尝试"):
        assert heading in md
    assert "| c1 | evaluated | -0.50 |" in md
    blank = R.markdown(dict(I.case_template("b"), title="b"))
    assert "## 候选改进" not in blank and "## 实验决策" not in blank


# ------------------------------------------------------------------ Source 侧扰动事件（不需要上游环境）
class _Term:
    def __init__(self, params):
        self.params = params


class _Cfg:
    def __init__(self):
        self.events = {"robot_friction": _Term({"asset_cfg": "palm+fingers", "operation": "scale", "ranges": (0.7, 1.3)}),
                       "object_mass": _Term({"asset_cfg": "cube", "scale_range": (0.4, 1.6)}),
                       "pd_gains": _Term({"asset_cfg": "robot", "kp_range": (0.75, 1.5), "kd_range": (0.5, 2.0),
                                          "distribution": "log_uniform", "operation": "scale"})}


def test_source_perturb_events_are_degenerate_upstream_terms():
    from sim2sim.source import mjlab_env as S
    full = _Cfg()
    ev = S.perturb_events(full, {"friction": 0.55, "object_mass": 2.5})
    assert ev["s2s_friction"].params == {"asset_cfg": "palm+fingers", "operation": "scale", "ranges": (0.55, 0.55)}
    assert ev["s2s_object_mass"].params["scale_range"] == (2.5, 2.5)
    assert full.events["robot_friction"].params["ranges"] == (0.7, 1.3)    # 不改上游配置对象
    pd = S.perturb_events(full, {"kp": 1.25, "kd": 0.5})
    assert list(pd) == ["s2s_pd_gains"]
    assert pd["s2s_pd_gains"].params["kp_range"] == (1.25, 1.25) and pd["s2s_pd_gains"].params["kd_range"] == (0.5, 0.5)
    assert pd["s2s_pd_gains"].params["distribution"] == "uniform"
    assert S.perturb_events(full, {"kd": 2.0})["s2s_pd_gains"].params["kp_range"] == (1.0, 1.0)
    with pytest.raises(ValueError):
        S.perturb_events(full, {"obs_delay": 1})


# ------------------------------------------------------------------ 面板只读视图与预算列表
def _deploy_bundle(root, cid, vs):
    w = BundleWriter(root, experiment="S04", title="候选名义对基线", question="",
                     config={}, lineage={"controller": {"candidate_id": cid, "params": {}}})
    w.put_json("summary.json", {"arms": {"deploy": {"aggregate": {"n": 2, "goals_mean": 3.0}}}, "vs_baseline": vs})
    w.add_arm("deploy", env="deploy")
    return w.finish()


def test_optimization_view_collects_candidate_evaluations(store, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(I, "_run_platform_subprocess", _fake_platform(tmp_path, calls))
    plat, res = _who("platform"), _who("researcher", "res-01")
    empty = I.optimization_view(store)
    assert empty["baseline"] is None and empty["candidates"] == [] and empty["budgets"]["holdout-opt"] is None
    I.baseline_register(store, plat, "wuji-reorient-v1")
    I.grant(store, plat, "hidden/wuji-reorient-h1", 10)
    I.grant(store, plat, "holdout-opt", 3)
    I.holdout_eval(store, plat, "baseline", out_root=tmp_path / "h")
    I.candidate_register(store, res, _cand_file(tmp_path))
    vs = {"baseline": "wuji-reorient-v1", "n": 2, "goals_mean_a": 4.0, "goals_mean_b": 5.0, "goals_diff_mean": 1.0,
          "goals_diff_ci95": [0.5, 1.5], "drop_rate_a": 0.5, "drop_rate_b": 0.0, "trajectory_identical": 0}
    I.import_bundle(store, res, _deploy_bundle(tmp_path / "d", "c1", vs))
    I.hidden_probe(store, res, _probe_req(tmp_path, "p1", controller_id="c1"), out_root=tmp_path / "out")
    I.holdout_eval(store, res, "c1", out_root=tmp_path / "h")
    I.tool_request(store, res, "开环探测序列生成器", priority="P2")
    v = I.optimization_view(store)
    assert v["baseline"]["id"] == "wuji-reorient-v1" and v["baseline"]["n_episodes"] == 64
    assert v["baseline"]["controller"]["ema_alpha"] == 0.3
    assert v["holdout_baseline"]["candidate_id"] == "baseline"
    c = v["candidates"][0]
    assert c["candidate_id"] == "c1" and c["evaluations"]["nominal_vs_baseline"][0]["goals_diff_mean"] == 1.0
    assert len(c["evaluations"]["hidden_probes"]) == 1 and c["evaluations"]["hidden_probes"][0]["episodes"] == 3
    assert c["evaluations"]["holdout"]["candidate_id"] == "c1"
    assert v["budgets"]["hidden/wuji-reorient-h1"]["remaining"] == 7 and v["budgets"]["holdout-opt"]["remaining"] == 1
    assert len(v["tool_requests"]) == 1
    json.dumps(v, allow_nan=False)


def test_budget_listing_includes_sim2sim_ledgers(tmp_path, monkeypatch):
    from cyberstudio.seed import ensure_tokens
    from cyberstudio.service import Cyber
    monkeypatch.setenv("CYBER_VAULT", str(tmp_path / "vault"))      # 自带令牌：不依赖这台机器上已经初始化过的 vault
    ensure_tokens()
    cy = Cyber(home=tmp_path / "home", role="platform", session="t")
    try:
        I.grant(cy.store, cy.principal, "holdout-opt", 4)
        ids = [r["ledger_id"] for r in cy.budget()]
        assert "budget:s2s:holdout-opt:evals" in ids
        assert [r["ledger_id"] for r in cy.budget("holdout-opt")] == ["budget:s2s:holdout-opt:evals"]
    finally:
        cy.store.close()


def test_bundle_ids_unique_within_one_second_and_never_overwrite(tmp_path):
    a = BundleWriter(tmp_path, experiment="X", title="a", question="", config={}, lineage={})
    b = BundleWriter(tmp_path, experiment="X", title="b", question="", config={}, lineage={})
    assert a.run_id != b.run_id and a.dir != b.dir
    with pytest.raises(FileExistsError):
        BundleWriter(tmp_path, experiment="X", title="c", question="", config={}, lineage={}, run_id=a.run_id)



# ------------------------------------------------------------------ CyberResearch：研究版本血缘、科研策略的正式评测与面板
def _policy_export(root, onnx_bytes=b"onnx-a", commit="abc123"):
    w = BundleWriter(root, experiment="S02", title="导出", question="", config={"checkpoint_iteration": 8100},
                     lineage={"research_repo": "CyberResearch", "research_commit": commit, "research_dirty": False,
                              "checkpoint_sha256": "c" * 64})
    (w.dir / "policy.onnx").write_bytes(onnx_bytes)
    w.add_arm("export", env="none")
    return w.finish()


def test_research_lineage_only_inside_marked_repo(tmp_path):
    import subprocess
    from sim2sim.experiments import common as K
    assert K.research_lineage(tmp_path) == {}
    repo = tmp_path / "CyberResearch"
    (repo / "dex_supermimic").mkdir(parents=True)
    (repo / "dex_supermimic" / "a.py").write_text("x = 1\n")
    (repo / ".cyberresearch").write_text("upstream_commit=9d70d455\nupstream_tag=upstream-base\n")
    run = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)  # noqa: E731
    run("init", "-q"); run("add", "-A")
    run("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "base"); run("tag", "upstream-base")
    lin = K.research_lineage(repo / "dex_supermimic")
    assert lin["research_repo"] == "CyberResearch" and lin["research_dirty"] is False
    assert lin["upstream_base_commit"] == "9d70d455" and lin["research_changed_vs_upstream"] == []
    (repo / "dex_supermimic" / "a.py").write_text("x = 2\n")
    lin2 = K.research_lineage(repo / "dex_supermimic")
    assert lin2["research_dirty"] is True and lin2["research_diff_sha256"]


def test_find_bundle_accepts_directory(tmp_path):
    from sim2sim.experiments import common as K
    b = _policy_export(tmp_path / "x")
    assert K.find_bundle(str(b), []).run_id == b.name


def test_holdout_eval_research_policy_once_per_policy(store, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(I, "_run_platform_subprocess", _fake_platform(tmp_path, calls))
    res = _who("researcher")
    I.grant(store, _who("platform"), "holdout-opt", 3)
    pa = _policy_export(tmp_path / "p", b"onnx-a", "aaa")
    pb = _policy_export(tmp_path / "p", b"onnx-b", "bbb")
    r1 = I.holdout_eval(store, res, "baseline", policy_bundle=pa, out_root=tmp_path / "h")
    assert r1["remaining_evals"] == 2 and "--policy-bundle" in calls[-1]
    assert I.holdout_eval(store, res, "baseline", policy_bundle=pa, out_root=tmp_path / "h")["duplicate"]
    assert I.holdout_eval(store, res, "baseline", policy_bundle=pb, out_root=tmp_path / "h")["remaining_evals"] == 1
    assert I.holdout_eval(store, res, "baseline", out_root=tmp_path / "h")["remaining_evals"] == 0   # 基线策略另算
    assert len(calls) == 3
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "manifest.json").write_text("{}")
    with pytest.raises(Exception):
        I.holdout_eval(store, res, "baseline", policy_bundle=broken, out_root=tmp_path / "h")


def test_holdout_eval_refunds_on_failure(store, tmp_path, monkeypatch):
    monkeypatch.setattr(I, "_run_platform_subprocess", _fake_platform(tmp_path, [], fail=True))
    I.grant(store, _who("platform"), "holdout-opt", 2)
    with pytest.raises(RuntimeError):
        I.holdout_eval(store, _who("researcher"), "baseline", out_root=tmp_path / "h")
    assert store.ledger(I.LEDGERS["holdout-opt"][0])["remaining"] == 2


def test_optimization_view_groups_research_policies(store, tmp_path, monkeypatch):
    monkeypatch.setattr(I, "_run_platform_subprocess", _fake_platform(tmp_path, []))
    res = _who("researcher")
    I.baseline_register(store, _who("platform"), "wuji-reorient-v1")
    I.grant(store, _who("platform"), "holdout-opt", 2)
    pa = _policy_export(tmp_path / "p", b"onnx-a", "aaa")
    w = BundleWriter(tmp_path / "d", experiment="S04", title="ft-a：Deploy 名义条件对冻结基线", question="", config={},
                     lineage={"policy_bundle": pa.name, "research_commit": "aaa", "research_dirty": True,
                              "policy_checkpoint_iteration": 8100})
    w.put_json("summary.json", {"arms": {}, "vs_baseline": {"n": 64, "goals_mean_a": 13.97, "goals_mean_b": 14.5,
                                                            "goals_diff_mean": 0.53, "goals_diff_ci95": [-1.0, 2.0],
                                                            "trajectory_identical": 0}})
    w.add_arm("deploy", env="deploy")
    I.import_bundle(store, res, w.finish())
    I.holdout_eval(store, res, "baseline", policy_bundle=pa, out_root=tmp_path / "h")
    v = I.optimization_view(store)
    assert [p["policy_bundle"] for p in v["policies"]] == [pa.name]
    p = v["policies"][0]
    assert p["research_commit"] == "aaa" and p["iteration"] == 8100 and p["research_dirty"] is True
    assert p["nominal_vs_baseline"]["goals_diff_mean"] == 0.53 and p["holdout"]["research_commit"] == "aaa"
    assert v["candidates"] == []
    json.dumps(v, allow_nan=False)
