"""产物包导入 CyberAgent（幂等、血缘、资源账本）与 Research Case（版本化、专家反馈、报告四段）。"""
from __future__ import annotations

import numpy as np
import pytest

from cyberstudio.config import Principal
from cyberstudio.store import Store
from sim2sim import integrate as I
from sim2sim.analysis import report as R
from sim2sim.bundle import BundleWriter


def _bundle(root, experiment="S04", source_run=None):
    w = BundleWriter(root, experiment=experiment, title=f"{experiment} 测试", question="q",
                     config={"seed": 3}, lineage={"source_run": source_run} if source_run else {})
    w.put_json("profile.json", {"timing": {"control_dt": 0.02}})
    w.put_json("summary.json", {"arms": {"deploy": {"aggregate": {"n": 1, "goals_mean": 2.0}}}})
    w.add_arm("deploy", env="deploy")
    w.add_episode("deploy", 0, {"cmd": np.zeros((3, 8), np.int32)}, {"steps": 2, "end_reason": "timeout"})
    return w.finish(resources={"device": "cpu", "sim_seconds": 0.04})


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "home")
    yield s
    s.close()


def _who(role="researcher"):
    return Principal(role=role, session="t", authenticated=True)


def test_import_idempotent_with_lineage_and_ledger(store, tmp_path):
    p = _who()
    src = _bundle(tmp_path / "b", "S01")
    dep = _bundle(tmp_path / "b", "S04", source_run=src.name)
    r1 = I.import_bundle(store, p, src)
    r2 = I.import_bundle(store, p, dep)
    assert r1["episodes"] == 1 and r2["experiment"] == "S04"
    assert I.import_bundle(store, p, dep)["duplicate"] is True
    runs = I.imported_runs(store)
    assert [r["run_id"] for r in runs] == [src.name, dep.name]
    child = I.manifest_artifact(store, dep.name)
    assert I.manifest_artifact(store, src.name) in store.parents(child)
    led = store.ledgers("compute")
    assert any(l["resource"] == "wall_s" for l in led)
    assert {e["run_id"] for e in store.ledger_entries()} >= {src.name, dep.name}
    assert any(l["resource"] == "sim_s" and abs(l["used"] - 0.08) < 1e-9 for l in led)


def test_import_rejects_tampered_bundle(store, tmp_path):
    b = _bundle(tmp_path / "b")
    (b / "summary.json").write_text("{}")
    with pytest.raises(ValueError):
        I.import_bundle(store, _who(), b)


def test_case_versions_feedback_and_report(store, tmp_path):
    p = _who()
    b = _bundle(tmp_path / "b")
    I.import_bundle(store, p, b)
    doc = {"case_id": "demo", "title": "演示案例", "question": "能否迁移", "status": "open",
           "subject": {"robot": "Wuji Hand 2（公开参考手）", "task": "hand2-reorient"},
           "experiments": [{"id": "S04", "runs": [b.name]}],
           "results": [{"experiment": "S04", "metric": "平均目标数", "value": 2.0, "ci95": [1.0, 3.0], "n": 1,
                        "runs": [b.name]}],
           "findings": [{"text": "差异未检出", "evidence": [b.name]}],
           "candidate_causes": [{"cause": "接触点数差异", "status": "untested", "evidence": "", "test": "S03 单接触对照"}],
           "suggested_experiments": [{"title": "加大样本", "why": "区间过宽"}]}
    v1 = I.case_put(store, p, doc, reason="创建")
    v2 = I.case_feedback(store, p, "demo", "同事 A", "请补充 Kd 扫描", about="S05")
    assert (v1["version"], v2["version"]) == (1, 2)
    got = I.case_get(store, "demo")
    assert got["expert_feedback"][0]["author"] == "同事 A" and got["_version"] == 2
    assert any(m["kind"] == "note" for m in store.memory())
    md = R.markdown(got)
    for sec in ("## 1. 客观结果", "## 2. 分析发现", "## 3. 候选原因", "## 4. 建议实验", "未验证"):
        assert sec in md
    assert I.case_list(store)[0]["version"] == 2


def test_viewer_cannot_import(store, tmp_path):
    from cyberstudio.security import PermissionDenied
    with pytest.raises(PermissionDenied):
        I.import_bundle(store, Principal(role="viewer", session="t", authenticated=True),
                        _bundle(tmp_path / "b"))
