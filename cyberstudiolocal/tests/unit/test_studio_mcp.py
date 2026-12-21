"""Scope checks and a private-data opt-in smoke test.

Run from the active worktree (with providers installed):

    TMPDIR="$PWD/var/tmp" CYBERSTUDIO_F501_SAMPLE=/path/to/Studio_F501 \
      .venv/bin/python -B -m pytest -q -p no:cacheprovider tests/unit/test_studio_mcp.py

Optionally set CYBERSTUDIO_F501_VIEWER to the directory containing scene.bin and scene.json.
A private, fresh room is always created under var/tmp. No raw sample or real
model call is needed for the synthetic negative cases.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

gateway = pytest.importorskip("studio_session.gateway")
work = pytest.importorskip("studio_session.work")

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def project(monkeypatch, tmp_path):
    monkeypatch.setenv("CYBERSTUDIO_ROOM", str(tmp_path))
    monkeypatch.setattr(work.E, "url", lambda: "fixture")
    return dict(id="fixture", project_id="proj-fixture", status="running", config={"task": "02_chair", "prompt": "只验证接口"},
                assets={"02_chair": "artifact:task", "package": "artifact:package"},
                reports={}, decisions={}, events=[], conclusion=None,
                root={"instance_id": "agt-root", "delegation_id": "dlg-root"},
                jobs=[dict(action="repair", status="succeeded", run_id="run-repair", delegation="dlg-author",
                           accepted=False, outputs={"reference": "candidate"}),
                      dict(action="train", status="succeeded", run_id="run-fit", delegation="dlg-fit",
                           outputs={"policy": "own-policy", "poses": "own-poses"})])


def step(action, **args):
    return gateway.Step(delegation_id="dlg-test", action=action, reason="核对输入血缘", **args)


def test_inspect_requires_local_lineage(project):
    with pytest.raises(ValueError, match="本项目"):
        work.spec_for(project, step("inspect", policy_id="foreign"))
    with pytest.raises(ValueError, match="快照"):
        work.spec_for(project, step("inspect", policy_id="own-policy", poses_id="foreign"))
    spec = work.spec_for(project, step("inspect", policy_id="own-policy"))
    node, = spec["nodes"]
    assert node["inputs"]["poses"] == "artifact:own-poses"
    assert node["inputs"]["policy"] == "artifact:own-policy"


def test_train_rejects_vetoed_or_cross_project_reference(project):
    with pytest.raises(ValueError, match="本项目"):
        work.spec_for(project, step("train", reference_id="foreign"))
    with pytest.raises(ValueError, match="通过"):
        work.spec_for(project, step("train", reference_id="candidate"))
    # The host can still choose a baseline; no implicit use of the last candidate.
    node, = work.spec_for(project, step("train"))["nodes"]
    assert "reference" not in node["inputs"]


@pytest.mark.parametrize("role,status,proof", [
    ("audit", "done", ["run-fit"]), ("audit", "partial", ["run-fit", "run-inspect"]),
    ("cyber-mimic", "done", ["run-fit", "run-inspect"]),
])
def test_export_requires_a_completed_audit_of_both_runs(project, role, status, proof):
    project["reports"]["rpt-test"] = dict(role=role, status=status, runs=proof, delegation_id="dlg-audit",
                                          review_verdict="accept_kinematics")
    request = gateway.Finish(project_id="proj-fixture", conclusion="测试",
                             training_run="run-fit", inspection_run="run-inspect")
    with pytest.raises(ValueError, match="审核|audit"):
        work.finish(None, project, request)
    if role == "audit" and status == "done":
        for verdict in ("reject", "insufficient", None):
            project["reports"]["rpt-test"].update(runs=["run-fit", "run-inspect"], review_verdict=verdict)
            with pytest.raises(ValueError, match="审核|audit"):
                work.finish(None, project, request)


def test_open_handback_blocks_finish(project):
    project["reports"]["rpt-test"] = {"hand_back": "cyber-data", "delegation_id": "dlg-original", "status": "done"}
    with pytest.raises(ValueError, match="hand_back"):
        work.finish(None, project, gateway.Finish(project_id="proj-fixture", conclusion="测试"))
    project["decisions"]["rpt-test"] = dict(decision="accept", delegation="dlg-receiver")
    with pytest.raises(ValueError, match="接手"):
        work.finish(None, project, gateway.Finish(project_id="proj-fixture", conclusion="测试",
                                                  training_run="run-fit", inspection_run="run-inspect"))
    project["reports"]["rpt-receiver"] = dict(delegation_id="dlg-receiver", status="blocked")
    assert work.pending_handoffs(project)
    project["reports"]["rpt-receiver"]["status"] = "partial"
    assert not work.pending_handoffs(project)


@pytest.mark.slow
def test_real_studio_mcp_stdio():
    sample = os.environ.get("CYBERSTUDIO_F501_SAMPLE")
    if not sample:
        pytest.skip("需明确指定 CYBERSTUDIO_F501_SAMPLE 才读取未随仓库发布的示范包")
    script = ROOT / "scripts" / "studio_mcp_smoke.py"
    child = {k: v for k, v in os.environ.items() if not k.startswith("CYBER")}
    child.update(PYTHONDONTWRITEBYTECODE="1", TMPDIR=str(ROOT / "var/tmp"))
    args = [sys.executable, "-B", str(script), "--package", str(Path(sample).expanduser().resolve()), "--task", "all"]
    viewer = os.environ.get("CYBERSTUDIO_F501_VIEWER")
    if viewer:
        args.extend(["--viewer", str(Path(viewer).expanduser().resolve())])
    res = subprocess.run(args,
                         cwd=ROOT, env=child, capture_output=True, text=True, timeout=240)
    assert res.returncode == 0, res.stderr[-3000:]
    report = json.loads(res.stdout.strip().splitlines()[-1])
    assert len(set(report["calls"])) == 4
    assert report["task_success"] is None and report["autonomous"] is False
    assert report["roundtrip"] <= 1e-4 and report["changed_frames"] > 0
    assert set(report["denied"]) >= {"budget", "no_audit", "unresolved", "project", "foreign_evidence",
                                      "foreign_reports", "foreign_artifacts", "pending_acceptance", "audit_training",
                                      "missing_root_report", "review_by_executor"}
    assert report["memory_id"].startswith("mem-")
    assert report["audit"].startswith("rpt-")
    assert len(report["policy_sha256"]) == 64



def test_offline_handoff_is_not_a_research_project(project, monkeypatch):
    import itertools
    projects = [project | dict(origin='mcp', project_id='proj-1')]
    packages = [dict(id='offline', origin='bundle', status='prepared')] * 22
    monkeypatch.setattr(work.E, 'records', lambda: itertools.chain(packages, projects))
    monkeypatch.setattr(gateway, 'install', lambda: None)  # keep the process-wide MCP registry isolated
    gw = gateway.SessionGateway('测试', 'test-status')
    res = gw.dispatch(None, 'studio_status', {})
    assert [row['project_id'] for row in res['projects']] == ['proj-1']


def test_honor_project_training_defaults_and_ceiling(project):
    project['config'].update(epochs=40, method='bc')
    node, = work.spec_for(project, step('train'))['nodes']
    assert node['config'] == dict(epochs=40, method='bc', refine=False)
    node, = work.spec_for(project, step('train', epochs=20, method='event'))['nodes']
    assert node['config'] == dict(epochs=20, method='event', refine=False)
    with pytest.raises(ValueError, match='40 轮'):
        work.spec_for(project, step('train', epochs=41))
