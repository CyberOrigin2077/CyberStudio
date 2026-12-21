"""Deploy 评测作为平台能力：清单与代码范围一致、登记与执行环境、经通用运行器执行的结果与冻结基线逐回合一致。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from cyberstudio.registry import validate_manifest
from sim2sim import baseline as BL
from sim2sim import bundle as B
from sim2sim import integrate as I
from sim2sim import provider as P

REPO = Path(__file__).resolve().parents[2]
PKG = REPO / "src" / "sim2sim"
RUNS = REPO / "var" / "sim2sim" / "runs"
BASELINE = "wuji-reorient-v1"


def _real_inputs():
    """本机有上游虚拟环境和冻结基线引用的产物包时才跑真实评测；否则跳过（这些内容不进仓库）。"""
    if not P.default_python().exists():
        return None
    bl = BL.load(BASELINE)
    runs = [bl["model"]["bundle"], bl["policy"]["export_bundle"]]
    return bl if all((RUNS / r / "manifest.json").exists() for r in runs) else None


def test_manifests_are_valid_and_cover_all_result_affecting_code():
    docs = P.manifests()
    assert docs, "至少有一份能力清单"
    want = sorted(str(p.relative_to(PKG)) for p in PKG.rglob("*.py")
                  if "__pycache__" not in p.parts and p.name not in B.PRESENTATION)
    for doc in docs:
        m, errs = validate_manifest(doc)
        assert not errs, errs
        assert m.capability and m.runtime.env in (P.RUNTIME, P.REMOTE_RUNTIME)
        assert m.entrypoint.startswith("cmd:python -m sim2sim."), "按模块名启动：远程主机上没有仓库目录"
        got = sorted(str((P.CAP_DIR / rel).resolve().relative_to(PKG)) for rel in m.code_paths)
        if m.namespace == "builtin":
            assert got == want, "正式实现的 code_paths 要与产物包代码摘要覆盖的文件一致（新增模块后同步更新清单）"
        else:
            assert got and set(got) <= set(want)
    by_id = {d["algorithm_id"]: d for d in docs}
    assert by_id[P.DEPLOY_EVAL]["capability"] == "s2s/policy-evaluation"
    assert by_id[P.TRAIN]["capability"] == "s2s/policy-training" and by_id[P.TRAIN]["runtime"]["env"] == P.REMOTE_RUNTIME
    assert by_id[P.EXPORT]["capability"] == "s2s/policy-export" and by_id[P.EXPORT]["runtime"]["env"] == P.RUNTIME
    # 导出的输出类型就是评测的策略输入类型：两项能力靠产物类型对接，不靠彼此的内部约定
    assert by_id[P.EXPORT]["outputs"]["bundle"] == by_id[P.DEPLOY_EVAL]["inputs"]["policy"]
    assert by_id[P.TRAIN]["outputs"]["checkpoint"] == by_id[P.EXPORT]["inputs"]["checkpoint"]


def test_setup_registers_capability_and_reports_missing_runtime(env, monkeypatch, tmp_path):
    monkeypatch.setenv("SIM2SIM_PYTHON", str(tmp_path / "没有这个解释器"))
    plat = env.svc("platform")
    out = P.setup(plat)
    assert out["runtime"]["action"] == "missing" and "provider setup sim2sim" in out["runtime"]["hint"]
    caps = {c["algorithm_id"]: c for c in out["capabilities"]}
    assert all(c["ok"] for c in caps.values()), caps
    assert caps[P.DEPLOY_EVAL]["algo_ref"] == f"{P.DEPLOY_EVAL}@{caps[P.DEPLOY_EVAL]['version']}"
    assert caps[P.DEPLOY_EVAL]["capability"] == "s2s/policy-evaluation" and caps[P.TRAIN]["capability"] == "s2s/policy-training"
    # 训练的执行环境没有登记时，提交会说清楚缺什么
    r = env.svc("researcher").run(P.train_spec(max_iterations=5))["result"]
    assert r["status"] == "failed" and P.REMOTE_RUNTIME in r["failure"]["message"]
    # 规格需要已登记的基线与已导入的产物包；缺了要说清楚缺什么
    with pytest.raises(KeyError, match="基线"):
        P.deploy_eval_spec(env.store)


@pytest.mark.skipif(_real_inputs() is None, reason="本机没有上游虚拟环境或冻结基线的产物包")
def test_deploy_eval_through_runner_matches_frozen_baseline(env, monkeypatch, tmp_path):
    monkeypatch.setenv("SIM2SIM_RUNS_DIR", str(tmp_path / "bundles"))
    monkeypatch.delenv("SIM2SIM_PYTHON", raising=False)
    bl = BL.load(BASELINE)
    plat, res = env.svc("platform"), env.svc("researcher")
    for run in (bl["model"]["bundle"], bl["policy"]["export_bundle"], bl["reference"]["deploy_run"]):
        I.import_bundle(env.store, plat.principal, RUNS / run, with_episodes=False)
    I.baseline_register(env.store, plat.principal, BASELINE)
    out = P.setup(plat)
    assert out["runtime"]["action"] == "set" and all(c["ok"] for c in out["capabilities"])
    # 安装步骤顺带登记技能目录，并给基线补上命名引用：代理与人都可以写 ref:<名字>，不必知道产物 id
    assert out["refs"] == [f"s2s/protocol/{BASELINE}", f"s2s/policy/{BASELINE}"]
    assert [s_["name"] for s_ in res.skills()] == ["wuji-reorient-train-export-eval"]
    by_ref = {"schema_version": "RunSpec.v1", "nodes": [{
        "id": "eval", "op": P.DEPLOY_EVAL, "config": {"limit": 2},
        "inputs": {"source": f"ref:s2s/protocol/{BASELINE}", "policy": f"ref:s2s/policy/{BASELINE}"}}]}
    assert res.plan(by_ref)["ok"]
    desc = res.capability("s2s/policy-evaluation")["providers"][0]["inputs"]["source"]["available"]["refs"]
    assert f"s2s/protocol/{BASELINE}" in [x["ref"] for x in desc], "能力说明里能看到可用的命名引用"

    n = 6
    sub = res.run(P.deploy_eval_spec(env.store, limit=n))
    r = sub["result"]
    assert r["status"] == "succeeded", r.get("failure")
    summ = env.store.artifact(r["outputs"]["eval.bundle"])["summary"]
    assert summ["vs_baseline"]["n"] == n and summ["vs_baseline"]["trajectory_identical"] == n, "与基线逐回合轨迹一致"
    assert Path(summ["dir"]).parent == tmp_path / "bundles"
    rep = env.store.read_json(r["outputs"]["eval.evaluation"])
    ref = {e["episode"]: e for e in bl["reference"]["per_episode"]}
    assert [e["metrics"]["goals"] for e in rep["episodes"]] == [ref[e["episode"]]["goals"] for e in rep["episodes"]]
    assert rep["task_status"] == "draft" and rep["n_valid"] == n and rep["controller"] == "baseline"
    me = r["metric_evidence"]["control.goals_mean"]
    assert me["kind"] == "sim" and not me["fixture_lineage"] and me["algorithm"].startswith("builtin.sim2sim.")
    # 输入是实验库里的产物：进入血缘
    parents = set(env.store.parents(r["outputs"]["eval.evaluation"]))
    assert I.manifest_artifact(env.store, bl["model"]["bundle"]) in parents

    # 候选控制器走同一条路径，与基线运行可以做有效对照，并带逐回合配对统计
    cf = tmp_path / "cand.json"
    cf.write_text(json.dumps({"schema_version": "ControllerCandidate.v1", "candidate_id": "t-ema04",
                              "rationale": "测试：只检验对照是否成立", "params": {"ema_alpha": 0.4}}))
    I.candidate_register(env.store, res.principal, cf)
    r2 = res.run(P.deploy_eval_spec(env.store, candidate_id="t-ema04", limit=n))["result"]
    assert r2["status"] == "succeeded", r2.get("failure")
    assert env.store.read_json(r2["outputs"]["eval.evaluation"])["controller"] == "t-ema04"
    cmp_ = res.compare(r["run_id"], r2["run_id"], interventions=["eval.inputs.controller"])
    assert cmp_["valid"], (cmp_["undeclared_diffs"], cmp_["condition_mismatch"])
    row = next(x for x in cmp_["sections"]["control"] if x["metric"] == "control.goals_mean")
    assert row["paired"]["n"] == n and row["paired"]["episode_metric"] == "goals"

    # 扰动条件不与基线参考比对，协议摘要随条件变化
    r3 = res.run(P.deploy_eval_spec(env.store, perturb={"friction": 0.7}, limit=n))["result"]
    assert r3["status"] == "succeeded", r3.get("failure")
    rep3 = env.store.read_json(r3["outputs"]["eval.evaluation"])
    assert rep3["split"] == "perturbed" and rep3["task_digest"] != rep["task_digest"]
    assert env.store.artifact(r3["outputs"]["eval.bundle"])["summary"]["vs_baseline"] is None


def test_train_adapter_wraps_the_upstream_trainer(tmp_path, monkeypatch):
    """训练适配器只做协议转换：用一个假的训练入口检验参数传递、进度解析、检查点与报告。真实训练要 GPU，不在这里跑。"""
    import subprocess
    import sys

    bindir, upstream, job = tmp_path / "bin", tmp_path / "upstream", tmp_path / "job"
    (upstream / "src" / "dex_supermimic").mkdir(parents=True)
    (upstream / "src" / "dex_supermimic" / "__init__.py").write_text("")
    (upstream / "pyproject.toml").write_text("[project]\nname='x'\n")
    (upstream / "uv.lock").write_text("lock")
    bindir.mkdir()
    (job / "out").mkdir(parents=True)
    fake = bindir / "dex-supermimic-train"
    fake.write_text(f"""#!{sys.executable}
import json, pathlib, sys
a = sys.argv[1:]
opt = dict(zip(a[::2], a[1::2]))
n = int(opt["--max-iterations"])
run = pathlib.Path(opt["--log-dir"]) / "2026-01-01_00-00-00"
run.mkdir(parents=True)
(run / "args.json").write_text(json.dumps(opt))
for i in range(0, n + 1, 5):
    print("=" * 20)
    print(f"Iteration {{i}} / {{n:,}}  |  Time 00:00:0{{i % 10}}  |  Steps {{i * 1024:,}}")
    print(f"  task/drop_rate=0.01  |  task/rot_error={{2.0 - i / 100}}")
(run / "config.json").write_text(json.dumps({{"task": opt["--task"]}}))
(run / "model_final.pt").write_bytes(b"weights" * 10)
""")
    fake.chmod(0o755)
    py = bindir / "python"
    py.symlink_to(sys.executable)          # 适配器在解释器旁边找训练入口
    (job / "input.json").write_text(json.dumps({
        "schema_version": "AdapterInput.v1", "run_id": "run-x", "attempt": 1, "node": "train", "seed": 1,
        "config": {"upstream_task": "hand2-reorient", "seed": 7, "max_iterations": 20, "wm_only_iters": None,
                   "save_interval": None, "log_interval": 5, "num_envs": None},
        "inputs": {}, "output_dir": str(job / "out"), "declared_outputs": {}}))
    p = subprocess.run([str(py), "-m", "sim2sim.adapters.cyber_train", "--input", str(job / "input.json")],
                       env={"PYTHONPATH": str(REPO / "src"), "DEX_SUPERMIMIC_DIR": str(upstream), "PATH": "/usr/bin:/bin"},
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    out = json.loads((job / "out" / "outputs.json").read_text())
    assert out["outputs"]["checkpoint"]["kind"] == "PolicyCheckpoint" and out["evidence_kind"] == "sim"
    assert (job / "out" / "checkpoint.pt").read_bytes() == b"weights" * 10
    rep = json.loads((job / "out" / "training_report.json").read_text())
    assert rep["max_iterations"] == 20 and rep["last_logged_iteration"] == 20 and rep["seed"] == 7
    assert rep["last_log_metrics"]["task/rot_error"] == pytest.approx(1.8) and rep["upstream"]["uv_lock_sha256"]
    args = json.loads((job / "logs" / "2026-01-01_00-00-00" / "args.json").read_text())
    assert args["--seed"] == "7" and args["--log-interval"] == "5", "给了的参数传下去"
    assert "--wm-only-iters" not in args and "--num-envs" not in args, "没给的参数用上游默认值"
    prog = [json.loads(x) for x in (job / "out" / "progress.jsonl").read_text().splitlines()]
    assert prog[-1]["fraction"] == 1.0 and len(prog) == 5
    assert out["metrics"]["cost.train_iterations"] == 20


WEIGHTS = REPO / "third_party" / "dex_supermimic" / "weights" / "model_hand2_reorient_8000.pt"


@pytest.mark.skipif(_real_inputs() is None or not WEIGHTS.exists(), reason="本机没有上游虚拟环境、基线产物包或公开权重")
def test_export_then_eval_composes_two_capabilities(env, monkeypatch, tmp_path):
    """公开权重 → 导出 → 评测，写成一份运行规格：导出的 ONNX 与冻结基线登记的逐字节相同，评测结果与基线一致。"""
    monkeypatch.setenv("SIM2SIM_RUNS_DIR", str(tmp_path / "bundles"))
    monkeypatch.delenv("SIM2SIM_PYTHON", raising=False)
    bl = BL.load(BASELINE)
    plat, res = env.svc("platform"), env.svc("researcher")
    for run in (bl["model"]["bundle"], bl["policy"]["export_bundle"], bl["reference"]["deploy_run"]):
        I.import_bundle(env.store, plat.principal, RUNS / run, with_episodes=False)
    I.baseline_register(env.store, plat.principal, BASELINE)
    assert all(c["ok"] for c in P.setup(plat)["capabilities"])
    ck = P.import_checkpoint(env.store, res.principal, WEIGHTS)
    assert P.import_checkpoint(env.store, res.principal, WEIGHTS) == ck | {"duplicate": True}, "内容相同只登记一次"
    spec = P.export_eval_spec(env.store, ck["artifact_id"])
    spec["nodes"][1]["config"]["limit"] = 4
    spec["nodes"][1]["config"]["baseline"] = BASELINE
    r = res.run(spec)["result"]
    assert r["status"] == "succeeded", r.get("failure")
    onnx = env.store.artifact(r["outputs"]["export.policy"])
    assert onnx["kind"] == "PolicyOnnx" and onnx["sha256"] == bl["policy"]["onnx_sha256"], "导出结果与基线登记的 ONNX 相同"
    summ = env.store.artifact(r["outputs"]["eval.bundle"])["summary"]
    assert summ["vs_baseline"]["trajectory_identical"] == 4
    # 血缘：评测报告 ← 导出包 ← 检查点
    anc = set(env.store.ancestors(r["outputs"]["eval.evaluation"]))
    assert r["outputs"]["export.bundle"] in anc and ck["artifact_id"] in anc


def test_train_export_eval_spec_links_nodes_by_artifacts(env, monkeypatch, tmp_path):
    """三项能力、两个执行环境的运行规格：能通过预演（节点之间的输入输出对得上）；没登记的执行环境在执行时才报错。"""
    plat = env.svc("platform")
    monkeypatch.setenv("SIM2SIM_PYTHON", str(tmp_path / "没有"))
    P.setup(plat)
    with pytest.raises(KeyError, match="基线"):
        P.train_export_eval_spec(env.store, max_iterations=5)
    # 用一个最小的登记代替真实基线：规格只需要基线指向一个已导入的 Source 产物包
    from sim2sim.bundle import BundleWriter
    w = BundleWriter(tmp_path / "b", experiment="S04", title="t", question="", config={}, lineage={})
    I.import_bundle(env.store, plat.principal, w.finish(), with_episodes=False)
    a = env.store.put_artifact(kind="Sim2SimBaseline", payload={"model": {"bundle": w.run_id}, "policy": {"export_bundle": w.run_id}},
                               run_id="", attempt=0, node="baseline", output_name="b", evidence_kind="sim", provenance={},
                               emit_event=False)
    env.store.set_ref("s2s/baseline/t-base", a["artifact_id"], "test")
    spec = P.train_export_eval_spec(env.store, baseline_id="t-base", max_iterations=5, seed=3)
    assert [n["id"] for n in spec["nodes"]] == ["train", "export", "eval"]
    assert spec["nodes"][1]["inputs"] == {"checkpoint": "train.checkpoint"} and spec["nodes"][2]["inputs"]["policy"] == "export.bundle"
    plan = env.svc("researcher").plan(spec)
    assert plan["ok"], plan["errors"]
    assert plan["order"] == ["train", "export", "eval"] and plan["summary"]["train_nodes_executed"] == ["train"]


def test_paths_follow_the_platform_data_root_and_keep_upstream_interpreter_clean(monkeypatch, tmp_path):
    """装成包之后：数据根目录跟平台走；交给上游解释器的搜索路径里只有 sim2sim，不把平台的 site-packages 带过去。"""
    from sim2sim import paths
    for k in ("SIM2SIM_ROOT", "SIM2SIM_UPSTREAM", "SIM2SIM_PYTHON", "SIM2SIM_RUNS_DIR", "CYBER_ROOT"):
        monkeypatch.delenv(k, raising=False)
    from cyberstudio import config
    assert paths.root() == REPO == config.data_root() and paths.pythonpath() == REPO / "src"   # 源码检出：与以前一样
    monkeypatch.setenv("CYBER_ROOT", str(tmp_path / "data"))                     # 平台换了数据根目录，sim2sim 跟着换
    assert paths.root() == (tmp_path / "data").resolve() == config.data_root()
    assert paths.upstream() == (tmp_path / "data").resolve() / "third_party" / "dex_supermimic" / "checkout"
    monkeypatch.setenv("SIM2SIM_ROOT", str(tmp_path / "s"))                      # 上游解释器里靠这个变量
    assert paths.root() == (tmp_path / "s").resolve() and paths.runs() == (tmp_path / "s").resolve() / "var" / "sim2sim" / "runs"
    monkeypatch.setattr(paths, "source_root", lambda: None)                      # 模拟装成包
    monkeypatch.setattr(config, "SOURCE_ROOT", None)
    monkeypatch.delenv("SIM2SIM_ROOT")
    monkeypatch.delenv("CYBER_ROOT")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert paths.root() == config.data_root() == tmp_path / "home" / ".cyberstudio", "两边的默认位置是同一条规则"
    monkeypatch.setenv("SIM2SIM_ROOT", str(tmp_path / "s"))
    d = paths.ensure_pythonpath()
    assert d == (tmp_path / "s").resolve() / "runtime" / "sim2sim-pythonpath"
    assert [x.name for x in d.iterdir()] == ["sim2sim"] and (d / "sim2sim").resolve() == PKG
    assert paths.ensure_pythonpath() == d, "重复执行是安全的"
    assert paths.source_json().is_file(), "来源记录随包提供"


def test_provider_status_tells_what_is_missing_and_setup_never_downloads_by_default(env, monkeypatch, tmp_path):
    monkeypatch.setenv("SIM2SIM_PYTHON", str(tmp_path / "没有这个解释器"))
    monkeypatch.setenv("SIM2SIM_RUNS_DIR", str(tmp_path / "bundles"))
    plat = env.svc("platform")
    before = P.status(plat)
    names = [c["name"] for c in before["checks"]]
    assert before["ready"] is False and names[0] == "上游检出" and "能力清单" in names
    assert all(c["hint"] for c in before["checks"] if not c["ok"]), "每一项缺口都给出要执行的命令"
    assert [c["optional"] for c in before["checks"]][-1] is True, "训练用的执行环境缺了不影响评测与导出"
    monkeypatch.setattr(P, "_fetch", lambda: pytest.fail("没有要求下载却去下载了"))
    out = P.setup(plat)
    assert "fetch" not in out and "content" not in out
    after = {c["name"]: c for c in P.status(plat)["checks"]}
    assert after["能力清单"]["ok"] and not after["冻结基线与评测协议"]["ok"]
    with pytest.raises(ValueError, match="不认识的选项"):
        P.setup(plat, upsteam="拼错了")
    with pytest.raises(FileNotFoundError, match="uv.lock"):
        P.setup(plat, upstream=str(tmp_path))
    # 基线数据不全：说清楚缺哪个产物包，不登记半截的基线
    (tmp_path / "pack").mkdir()
    got = P.setup(plat, content=str(tmp_path / "pack"))["content"]
    bl = BL.load(BASELINE)
    assert got == [{"baseline": BASELINE, "ok": False, "missing": [bl["model"]["bundle"], bl["policy"]["export_bundle"]]}]
    assert env.store.get_ref(f"s2s/baseline/{BASELINE}") is None


@pytest.mark.skipif(_real_inputs() is None, reason="本机没有上游虚拟环境或冻结基线的产物包")
def test_provider_setup_installs_baseline_content_and_becomes_ready(env, monkeypatch, tmp_path):
    """一条登记命令把内容装齐：指到已有的上游检出、从一个目录安装基线的产物包；之后现状是“可以用了”。"""
    monkeypatch.setenv("SIM2SIM_RUNS_DIR", str(tmp_path / "bundles"))
    monkeypatch.delenv("SIM2SIM_PYTHON", raising=False)
    plat = env.svc("platform")
    out = P.setup(plat, upstream=str(P.paths.upstream()), content=str(RUNS))
    assert out["runtime"]["action"] == "set" and out["runtime"]["env"]["SIM2SIM_UPSTREAM"] == str(P.paths.upstream().resolve())
    assert out["content"] == [{"baseline": BASELINE, "ok": True}]
    bl = BL.load(BASELINE)
    assert (tmp_path / "bundles" / bl["model"]["bundle"] / "manifest.json").is_file(), "产物包复制到了本机的产物包目录"
    st = P.status(plat)
    assert st["ready"] is True, st["checks"]
    assert P.setup(plat, content=str(RUNS))["content"] == [{"baseline": BASELINE, "ok": True}], "重复执行不重复导入"

