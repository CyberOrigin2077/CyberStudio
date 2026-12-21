"""Offline F501 MCP checks. A scripted client, no model calls or remote jobs.

From the worktree, opt in to the real CPU test by pointing F501_TRAINING_ROOT
at the private Training directory containing Flow15 and Studio_F501.
Optionally set CYBERSTUDIO_F501_VIEWER to the scene.json/scene.bin directory.

    mkdir -p var/tmp
    TMPDIR="$PWD/var/tmp" F501_TRAINING_ROOT=/path/to/CyberStudio_F501_Training \
      .venv/bin/python -B -m pytest -p no:cacheprovider -q tests/unit/test_dynamic_gateway.py

The server and setup subprocesses use a disposable room under var/tmp.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np
import pytest

gateway = pytest.importorskip("studio_session.gateway")
from studio_session import dynamics, work

ROOT = Path(__file__).resolve().parents[2]


def _job(action, delegation="dlg-fit", **kw):
    return dict(action=action, delegation=delegation, status="succeeded",
                run_id="run-" + action, outputs={}, **kw)


@pytest.fixture
def session():
    return dict(id="fixture", scope="dynamics", assets={"dynamics": "artifact:snapshot"},
                config=dict(iterations=3, mode="support"), reports={}, decisions={},
                root={"delegation_id": "dlg-root"}, jobs=[_job("baseline", "dlg-diag"),
                    _job("train") | dict(outputs={"policy": "art-good"})])


def _action(action, did="dlg-check", **kw):
    return gateway.Dynamic(delegation_id=did, action=action, reason="核对本次训练", **kw)


def test_project_lineage_and_frozen_holdout(session):
    spec = dynamics.spec_for(session, _action("evaluate", policy_id="art-good"))
    assert spec["seed"] == 911
    assert spec["nodes"][0]["inputs"]["policy"] == "artifact:art-good"
    with pytest.raises(ValueError, match="本项目"):
        dynamics.spec_for(session, _action("evaluate", policy_id="other"))
    with pytest.raises(ValueError, match="另行委派"):
        dynamics.spec_for(session, _action("evaluate", "dlg-fit", policy_id="art-good"))
    session["jobs"].append(_job("evaluate", "dlg-check", policy_id="art-good"))
    for action in ("baseline", "train", "evaluate"):
        with pytest.raises(ValueError, match="留出"):
            dynamics.spec_for(session, _action(action))


def test_scope_and_budget(session, monkeypatch):
    # Legacy on-disk projects without scope must still be treated as kinematic.
    old = dict(session, status="running", project_id="p", id="id", task_success=None,
               root={"instance_id": "i", "delegation_id": "d"},
               config=dict(task="all", prompt="旧项目"), reports={}, decisions={})
    old.pop("scope")
    monkeypatch.setattr(work.E, "url", lambda: "fixture")
    assert work.status(old)["scope"] == "kinematic"
    with pytest.raises(ValueError, match="scope"):
        dynamics.spec_for(old, _action("baseline"))
    with pytest.raises(ValueError, match="studio_dynamics"):
        work.step(None, session, None)
    with pytest.raises(ValueError, match="3 轮"):
        dynamics.spec_for(session, _action("train", iterations=4))
    assert dynamics.spec_for(session, _action("train"))["nodes"][0]["config"] == dict(iterations=3, mode="support")


@pytest.mark.parametrize("verdict", [None, "insufficient", "reject", "accept_kinematics"])
def test_dynamic_export_needs_explicit_matching_review(session, verdict):
    session["jobs"].append(_job("evaluate", "dlg-check", policy_id="art-good"))
    req = gateway.Finish(project_id="proj-self", training_run="run-train",
                         inspection_run="run-evaluate", conclusion="检查审核与导出")
    for did in ("root", "fit", "check", "audit"):
        session["reports"][did] = dict(delegation_id="dlg-" + did, role=did,
            status="done", runs=["run-train", "run-evaluate"])
    session["reports"]["audit"]["review_verdict"] = verdict
    with pytest.raises(ValueError, match="audit"):
        dynamics.finish(None, session, req)


async def _drive(room, child):
    from mcp import Client, StdioServerParameters
    from scripts.studio_mcp_smoke import request, SERVE

    params = StdioServerParameters(command=sys.executable, args=["-B", "-c", SERVE], env=child, cwd=ROOT)
    async with Client(params) as client:
        tools = {t.name: t.input_schema for t in (await client.list_tools()).tools}
        assert {"studio_dynamics", "studio_step", "studio_gpu"} <= tools.keys()
        assert "accept_dynamics" in tools["team_report"]["properties"]["review_verdict"]["enum"]
        assert (await request(client, "studio_status"))["dynamics_ready"]
        old = await request(client, "studio_open", scope="kinematic", task="02_chair", goal="核对旧版运动学入口")
        await request(client, "studio_dynamics", action="baseline", reason="核对项目隔离",
                      delegation_id=old["root_delegation_id"], denied="scope")
        p = await request(client, "studio_open", goal="实测局部反馈与原控制，配对复验", iterations=3, mode="both")
        pid = p["project_id"]
        assert p["scope"] == "dynamics" and p["task"] == "01_ignite"
        folder = room / "sessions" / p["session"]
        skill = await request(client, "skill_read", name="dynamics-research")
        assert "studio_dynamics" in skill["content"] and not skill["truncated"]
        cards = await request(client, "memory_search", task=p["task"], tags=["dynamics"], robot="Apollo", scene="F501")
        assert cards
        full = await request(client, "memory_search", item_id=cards[0]["item_id"])
        assert full["lesson_sha256"] == cards[0]["lesson_sha256"]

        async def delegate(role):
            brief = dict(role=role, objective="核验本项目短窗证据", why="独立检查实测运行",
                         lessons_considered=[cards[0]["item_id"]], budget={"runs": 3})
            r = await request(client, "team_delegate", project_id=pid, from_instance=p["lead_instance_id"],
                              delegation=brief)
            return r["delegation_id"]

        async def step(did, op, denied=None, **options):
            r = await request(client, "studio_dynamics", action=op, delegation_id=did, denied=denied,
                              reason="冻结控制、模型与测试扰动", **options)
            if not denied:
                assert r["project_id"] == pid and r["task_success"] is None and r["evidence_kind"] == "sim"
            return r

        async def report(did, runs, **options):
            return await request(client, "team_report", delegation_id=did, **options,
                                 report=dict(status="done", work_done="仅验证本地短窗证据", evidence={"runs": runs}))

        trainer = await delegate("cyber-mimic")
        await request(client, "studio_step", delegation_id=trainer, action="train",
                      reason="阻止旧路径混用", denied="studio_dynamics")
        await step(trainer, "train", "baseline")
        diag = await delegate("physics-diag")
        base = await step(diag, "baseline")
        await report(diag, [base["run_id"]])
        await step(trainer, "train", "3 轮", iterations=4)
        fit = await step(trainer, "train")
        policy = fit["outputs"]["policy"]
        await step(trainer, "evaluate", "另行委派", policy_id=policy)
        await report(trainer, [fit["run_id"]])
        evaluator = await delegate("physics-eval")
        await step(evaluator, "evaluate", "本项目", policy_id="foreign")
        test = await step(evaluator, "evaluate", policy_id=policy)
        await step(evaluator, "train", "留出")
        await step(evaluator, "evaluate", "留出", policy_id=policy)
        runs = [fit["run_id"], test["run_id"]]
        await report(evaluator, [test["run_id"]])
        finish = dict(project_id=pid, training_run=runs[0], inspection_run=runs[1], conclusion="仅核验短程反馈仿真")
        await request(client, "studio_finish", denied="负责人", **finish)
        await report(p["root_delegation_id"], runs)
        await request(client, "studio_finish", denied="audit", **finish)
        audit = await delegate("audit")
        await step(audit, "train", "audit")
        await report(audit, runs, review_verdict="accept_kinematics", denied="review_verdict")
        assert not (folder / "policy.npz").exists()
        await report(audit, runs, review_verdict="accept_dynamics")
        end = await request(client, "studio_finish", **finish)
        assert end["status"] == "done" and end["task_success"] is None
        assert (await request(client, "memory_search", item_id=end["memory_id"]))["item_id"] == end["memory_id"]
        await request(client, "team_report", delegation_id=old["root_delegation_id"], denied="本次研究",
                      report=dict(status="done", work_done="检查跨项目引用", evidence={"runs": runs}))
        assert end["artifacts"]["policy"] == policy
        assert end["sha256"] == fit["result"]["policy_sha256"] == test["result"]["policy_sha256"]
        print("sim", pid, p["session"], "baseline", base["run_id"], "train", runs[0], "evaluate", runs[1],
              "holdout", test["result"]["baseline"]["successes"], test["result"]["trained"]["successes"],
              "policy", end["sha256"], "memory", end["memory_id"])
        return folder, end["sha256"]


def _check_replay(folder, digest, sample, room):
    from f501_lab import dynamic_cpu

    # Load the exported file as an independent consumer. Compare its predictions
    # with the saved held-out rollout, without retraining or selecting on it.
    snapshot = room / "independent-snapshot"
    dynamic_cpu.prepare(sample.parent, snapshot)
    plant = dynamic_cpu.Plant(snapshot)
    policy = folder / "policy.npz"
    assert hashlib.sha256(policy.read_bytes()).hexdigest() == digest
    run = json.loads((folder / "run.json").read_text())
    assert [j["action"] for j in run["jobs"]] == ["baseline", "train", "evaluate"]
    assert len(json.loads((folder / "history.json").read_text())["history"]) == 4
    assert json.loads((folder / "memory.json").read_text())["task_success"] is None
    with np.load(policy, allow_pickle=False) as model, np.load(folder / "replay.npz", allow_pickle=False) as replay:
        assert model["gains"].shape == (12,) and np.isfinite(model["gains"]).all()
        assert not set(model["train_seeds"]) & set(replay["seed"])
        np.testing.assert_array_equal(model["gains"], run["dynamics"]["train"]["parameters"])
        np.testing.assert_array_equal(replay["seed"], np.repeat(np.arange(911, 916), 2))
        np.testing.assert_array_equal(replay["actuator_bias"][::2], replay["actuator_bias"][1::2])
        _, observed = plant.simulate(model["gains"], int(replay["seed"][1]))
        for field in ("qpos", "forces", "ctrl"):
            np.testing.assert_allclose(observed[field], replay[field][1], atol=1e-10, rtol=1e-10)
        for i in range(0, 10, 2):
            seed = int(replay["seed"][i])
            pair = json.loads((folder / f"trajectory-{seed}.json").read_text())
            assert pair["seed"] == seed and pair["dt"] == .002
            for j, key in enumerate(("baseline", "policy"), i):
                np.testing.assert_array_equal(pair[key], replay["qpos"][j])
                np.testing.assert_array_equal(pair["forces"][key], replay["forces"][j])


@pytest.mark.physics
@pytest.mark.slow
def test_real_dynamic_gateway_stdio(monkeypatch):
    raw = os.environ.get("F501_TRAINING_ROOT")
    if not raw:
        pytest.skip("需提供 F501_TRAINING_ROOT 才运行私有素材上的真实动力学 stdio 测试")
    sample = Path(raw).expanduser().resolve() / "Studio_F501"
    viewer = Path(os.environ.get("CYBERSTUDIO_F501_VIEWER", ROOT / "var/studio-live/renderer")).expanduser().resolve()
    monkeypatch.syspath_prepend(str(ROOT))
    temp = ROOT / "var/tmp"
    temp.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="dynamic-stdio-", dir=temp) as name:
        room = Path(name).resolve()
        scratch = room / "tmp"
        scratch.mkdir(mode=0o700)
        child = {key: os.environ[key] for key in ("LANG", "PATH", "LC_ALL", "SYSTEMROOT") if key in os.environ}
        child.update(CYBERSTUDIO_ROOM=str(room), PYTHONPATH=str(ROOT / "src"), PYTHONDONTWRITEBYTECODE="1",
                     CUDA_VISIBLE_DEVICES="", OPENBLAS_NUM_THREADS="1")
        for key in ("TMPDIR", "TMP", "TEMP", "XDG_CACHE_HOME", "npm_config_cache"):
            child[key] = str(scratch)
        setup = ("import sys; from studio_session import env; from pathlib import Path; "
                 "assert env.home() == Path(sys.argv[3]); env.setup(sys.argv[1],sys.argv[2],4349)")
        subprocess.run([sys.executable, "-B", "-c", setup, str(sample), str(viewer), str(room)],
                       check=True, timeout=180, env=child, cwd=ROOT)
        folder, digest = asyncio.run(asyncio.wait_for(_drive(room, child), timeout=180))
        _check_replay(folder, digest, sample, room)

