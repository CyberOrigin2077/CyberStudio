"""Test the GPU research path through the actual session gateway and workspace.

Only the transport is synthetic. No SSH, child processes, installed model clients,
training data, host credentials or user experiment library are needed.
"""
from __future__ import annotations

from contextlib import closing
import hashlib
import json
import re
import socket
import subprocess

import pytest

from cyberstudio.seed import ensure_tokens
from cyberstudio.service import Cyber
from studio_session import env as E, gateway, gpu_job as J, gpu_remote as G, recipes, selection as S
from tests.unit.test_studio_gpu_session import configured  # shared isolated room, profile and pinned stub bundle


class Transport:
    """Accept only the fixed staged commands, including their actual local receipt checks."""
    def __init__(self):
        self.launches = []
        self.polls = []
        self.checks = 0
        self.block = False
        self.fail = False
        self.timeout = False
        self.disconnect = False
        self.mismatch = False

    def __call__(self, cfg, script):
        assert cfg == G.profile() and cfg["host"] == "fixture-only"
        key = re.search(r"/cyberstudio-(\d{4}-\d{6}-[a-f0-9]{6})", script)[1]
        runner, manifest = G._package()
        hashes = json.loads(manifest)["assets"]
        if "run_t2a.py check" in script:
            assert "--execute" not in script
            self.checks += 1
            return json.dumps(dict(status="dry_run", action="check", executed=False, bundle=J.BUNDLE,
                                   assets=len(hashes), ready=not self.block, blockers=["fixture"] if self.block else []))
        rec = G._read(key, cfg)
        action = rec["job"]
        if "nohup" in script:
            assert "--authorized --execute" in script and "--gpu 7" in script
            assert f"timeout --kill-after=15s {7200 if action in J.TRAINERS else 1800}" in script
            if action == "recheck":
                assert "--training-run" in script
                assert rec["parent_receipt_sha256"] in script and rec["parent"] in script
            self.launches.append((key, action))
            if self.timeout:
                raise subprocess.TimeoutExpired("fixture", 1)
            return "1234"
        assert "exit.code" in script
        self.polls.append(key)
        if self.disconnect:
            raise G.ConnectionInterrupted("test connection interrupted")
        if self.fail:
            return "FAILED fixture only"
        if self.polls.count(key) == 1:
            return json.dumps(dict(iteration=25, sim_steps=2048))
        inputs = {name: hashes[str(path)] for name, path in J.WEIGHTS.items()}
        doc = dict(schema="T2aJob.v1", status="completed", action=action, bundle=J.BUNDLE,
                   task_success=None, environment={"cuda_verified": True},
                   input_checkpoints=inputs, runner_sha256=hashlib.sha256(runner).hexdigest())
        if action in J.TRAINERS:
            doc.update(training=J.TRAIN, checkpoint_sha256=G._digest(key), logged_sim_steps=4096)
        else:
            if action == "recheck":
                parent = G._read(rec["parent"], cfg)
                doc["parent_receipt_sha256"] = parent["receipt_sha256"]
                inputs = {"trained": G._digest("wrong") if self.mismatch else parent["summary"]["checkpoint_sha256"]}
            doc["protocol"] = J.EVAL
            doc["metrics"] = {key: dict(checkpoint_sha256=sha, n=32, completed=3, held=1,
                index_press_while_held=0, original_success=1, combined=0, combined_ids=[],
                initial_sha256=G._digest("fixture-reset")) for key, sha in inputs.items()}
        return json.dumps(doc)


def call(gw, tool, /, **kwargs):
    response = gw.call(tool, kwargs)
    assert response["ok"], (tool, response.get("error"))
    return response["result"]


def refused(gw, tool, /, **kwargs):
    response = gw.call(tool, kwargs)
    assert not response["ok"], (tool, response)
    assert response["error"]["message"]
    return response["error"]["message"]


@pytest.fixture
def wire(configured, monkeypatch, tmp_path):
    def denied(*args, **kwargs):
        pytest.fail("unexpected subprocess, socket or network call")
    monkeypatch.setattr(subprocess, "Popen", denied)
    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket, "create_connection", denied)
    monkeypatch.setattr(socket, "getaddrinfo", denied)
    monkeypatch.setenv("HOME", str(tmp_path))
    for key in ("CYBER_ROLE", "CYBER_TOKEN", "CYBER_SESSION", "CYBER_TEAM", "CYBER_STRICT_TOKENS",
                "CYBER_ROLES_PATH", "CYBER_SKILLS_PATH"):
        monkeypatch.delenv(key, raising=False)
    for key, value in E.temporary_environment().items():
        monkeypatch.setenv(key, value)
    for key, rel in (("CYBER_ROOT","lab"), ("CYBER_HOME","lab/var"), ("CYBER_VAULT","lab/vault")):
        monkeypatch.setenv(key, str(E.home()/rel))
    # SessionGateway installs studio tools inside an MCP process. Keep them local to this test.
    tools = dict(gateway.T.TOOLS)
    monkeypatch.setattr(gateway.T, "TOOLS", tools)
    monkeypatch.setattr(gateway.M, "TOOLS", tools)
    E.write(E.home()/"room.json", E.settings() | {"port": 4343})
    ensure_tokens()
    with closing(Cyber(role="platform", session="fixture")) as platform:
        platform.init(seed=7)
        platform.provider_setup("research_team")
    stub = Transport()
    monkeypatch.setattr(G, "_ssh", stub)
    return stub


def new_workspace():
    return S.create("Codex", "Apollo", "CyberHand", "server",
                    recipes.BY_ID["pickup"].option, G.profile(), recipe="pickup", gpu_seconds=None)["id"]  # pre-upgrade grant


def connect(sid):
    return gateway.SessionGateway("Codex", sid)


class Research:
    def __init__(self):
        self.sid = new_workspace()
        S.approve(self.sid)
        S.update(self.sid, state="active")
        self.gw = connect(self.sid)
        self.project = call(self.gw, "studio_open", goal="测试任务")
        self.pid = self.project["project_id"]

    def delegate(self, role, hours, **overrides):
        doc = dict(role=role, objective="核对测试回执", why="验证会话边界和复验依赖",
                   budget={"runs": int(hours > 0), "gpu_hours": hours})
        doc.update(overrides)
        return call(self.gw, "team_delegate", project_id=self.pid,
                    from_instance=self.project["lead_instance_id"], delegation=doc)["delegation_id"]

    def submit(self, did, job):
        return call(self.gw, "studio_gpu", action="submit", delegation_id=did,
                    job=job, reason="执行已授权的一步任务")["job_id"]

    def poll(self, job):
        return call(self.gw, "studio_gpu", action="poll", job_id=job)

    def complete(self, job):
        for _ in range(3):
            status = self.poll(job)
            if status.get("memory_id"):
                return status["memory_id"]
        raise AssertionError(status)

    def receipt(self, did, notes=(), *, verdict=None):
        return call(self.gw, "team_report", delegation_id=did, report=report(*notes),
                    **({"review_verdict": verdict} if verdict else {}))

    def finish(self):
        return call(self.gw, "studio_finish", project_id=self.pid, conclusion="仅测试证据归档，无物理通关结论。")


def report(*notes):
    return dict(status="done", work_done="核对测试回执", results=["只验证接口"],
                evidence={"memory":list(notes)})


def reject_job(gw, did, job):
    return refused(gw, "studio_gpu", action="submit", delegation_id=did,
                   job=job, reason="尝试无效委派")


def test_requires_confirmed_workspace(wire):
    sid = new_workspace()
    gw = connect(sid)
    refused(gw, "studio_open", goal="测试任务")
    reject_job(gw, "dlg-unknown", "train-contact")
    assert not S.read(sid)["active_run"] and not wire.launches and not wire.checks
    S.approve(sid)
    with pytest.raises(ValueError):
        S.approve(sid)
    S.update(sid, state="active")
    gw = connect(sid)
    assert "studio_gpu" in {t["name"] for t in gw.tool_specs()}
    first = call(gw, "studio_open", goal="测试任务")
    resumed = call(connect(sid), "studio_open", goal="继续")
    assert first["project_id"] == resumed["project_id"] and resumed["reused"]
    assert not wire.launches and not wire.checks


def test_profile_and_task_isolation(wire):
    r = Research()
    refused(r.gw, "studio_open", goal="模拟越界", task="02_chair")
    refused(r.gw, "studio_dynamics", action="baseline", delegation_id=r.project["root_delegation_id"],reason="越界试验")
    E.write(G._profile_path(), G.profile() | {"gpu": "0"})
    reject_job(r.gw, r.project["root_delegation_id"], "train-contact")
    assert not wire.launches and not wire.checks


def test_train_delegated_recheck_and_audit(wire):
    r = Research()
    d = r.delegate("cyber-mimic", 2.)
    job = r.submit(d, "train-contact")
    assert r.submit(d, "train-contact") == job
    assert wire.launches == [(job, "train-contact")] and wire.checks == 1
    reject_job(r.gw, d, "train-base")
    refused(r.gw, "team_report", delegation_id=d, report=report())
    refused(r.gw, "studio_finish", project_id=r.pid, conclusion="尚在运行")
    pending = r.poll(job)
    assert pending["status"] == "running" and pending["iteration"] == 25 and pending["sim_steps"] == 2048
    # A fresh host connection reuses the project and its exact submitted ID.
    r.gw = connect(r.sid)
    train_note = r.complete(job)
    npolls = len(wire.polls)
    assert r.complete(job) == train_note and len(wire.polls) == npolls
    r.receipt(d, [train_note])
    evaluate = r.delegate("physics-eval", .5)
    check = r.submit(evaluate, "recheck")
    assert G._read(check, G.profile())["parent"] == job
    assert r.submit(evaluate, "recheck") == check
    check_note = r.complete(check)
    r.receipt(evaluate, [check_note])
    audit = r.delegate("audit", 0)
    refused(r.gw, "team_report", delegation_id=audit, report=report(train_note),
            review_verdict="accept_dynamics")
    refused(r.gw, "team_report", delegation_id=r.project["root_delegation_id"],
            report=report(train_note, check_note), review_verdict="accept_dynamics")
    r.receipt(r.project["root_delegation_id"], [train_note, check_note])
    refused(r.gw, "studio_finish", project_id=r.pid, conclusion="尚未独立核验")
    r.receipt(audit, [train_note, check_note], verdict="accept_dynamics")
    final = r.finish()
    assert final["status"] == "done" and final["task_success"] is None
    result = E.read(E.run_path(r.project["session"]) / "memory.json")
    assert result["receipts"] == [train_note, check_note] and result["item_id"] == final["memory_id"]
    assert wire.launches == [(job, "train-contact"), (check, "recheck")]
    reject_job(r.gw, d, "train-base")


def test_permissions_and_budget(wire):
    r = Research()
    reject_job(r.gw, r.project["root_delegation_id"], "train-contact")
    d = r.delegate("cyber-mimic", 1.)
    reject_job(r.gw, d, "train-contact")
    reject_job(r.gw, d, "eval")
    other = r.delegate("physics-eval", .5)
    reject_job(r.gw, other, "recheck")
    denied = r.delegate("physics-eval", .5, permissions={"may":["read"]})
    reject_job(r.gw, denied, "eval")
    assert not wire.checks and not wire.launches


def test_cross_session_job_isolation(wire):
    owner, other = Research(), Research()
    did = owner.delegate("cyber-mimic", 2.)
    job = owner.submit(did, "train-contact")
    reject_job(other.gw, did, "train-contact")
    refused(other.gw, "studio_gpu", action="poll", job_id=job)
    refused(other.gw, "team_report", delegation_id=did, report=report())
    assert job not in json.dumps(call(other.gw, "studio_gpu", action="results"))
    assert not wire.polls
    assert len(wire.launches) == 1


def test_optional_eval_is_separate_and_cannot_reuse_its_budget(wire):
    r = Research()
    first = r.delegate("physics-eval", .5)
    eval_job = r.submit(first, "eval")
    train = r.delegate("cyber-mimic", 2.)
    reject_job(r.gw, train, "train-base")  # no simultaneous submissions
    r.complete(eval_job)
    assert set(r.poll(eval_job)["summary"]) == set(J.WEIGHTS)
    fit = r.submit(train, "train-base")
    r.complete(fit)
    reject_job(r.gw, first, "recheck")
    fresh = r.delegate("physics-eval", .5)
    reject_job(r.gw, fresh, "eval")
    check = r.submit(fresh, "recheck")
    r.complete(check)
    assert [name for key, name in wire.launches] == ["eval", "train-base", "recheck"]
    assert wire.checks == 3


def test_preflight_failure_then_recover(wire):
    r = Research()
    did = r.delegate("cyber-mimic", 2.)
    assert call(r.gw, "studio_gpu", action="plan")["executed"] is False
    assert call(r.gw, "studio_gpu", action="check")["executed"] is False
    assert wire.checks == 0
    wire.block = True
    reject_job(r.gw, did, "train-contact")
    assert wire.checks == 1 and not wire.launches
    assert not call(r.gw, "studio_gpu", action="results")["jobs"]
    wire.block = False
    job = r.submit(did, "train-contact")
    assert wire.launches == [(job, "train-contact")] and wire.checks == 2


def test_lost_ack_and_poll_disconnect_resume_same_job(wire):
    r = Research()
    did = r.delegate("cyber-mimic", 2.)
    wire.timeout = True
    reject_job(r.gw, did, "train-contact")
    job_id, action = wire.launches[0]
    r.gw = connect(r.sid)
    jobs = call(r.gw, "studio_gpu", action="results")["jobs"]
    assert len(jobs) == 1 and jobs[0]["status"] == "interrupted" and jobs[0]["id"] == job_id
    wire.timeout = False
    assert r.submit(did, action) == job_id
    wire.disconnect = True
    refused(r.gw, "studio_gpu", action="poll", job_id=job_id)
    refused(r.gw, "studio_finish", project_id=r.pid, conclusion="等待恢复")
    wire.disconnect = False
    r.gw = connect(r.sid)
    memory = r.complete(job_id)
    assert memory.startswith("mem-") and r.complete(job_id) == memory
    assert len(wire.launches) == 1 and wire.checks == 1


def test_failed_training_stops_without_reporting_success(wire):
    r = Research()
    did = r.delegate("cyber-mimic", 2.)
    job = r.submit(did, "train-contact")
    wire.fail = True
    refused(r.gw, "studio_gpu", action="poll", job_id=job)
    assert r.poll(job)["status"] == "failed"
    other = r.delegate("physics-eval", .5)
    reject_job(r.gw, other, "recheck")
    reject_job(r.gw, did, "train-base")
    assert len(wire.launches) == 1 and wire.checks == 1
    refused(r.gw, "studio_finish", project_id=r.pid, conclusion="无负责人回报")
    call(r.gw, "team_report", delegation_id=did, report=dict(status="failed", work_done="作业未成功"))
    call(r.gw, "team_report", delegation_id=r.project["root_delegation_id"],
         report=dict(status="blocked", work_done="记录阻塞，未取得任何有效回执"))
    assert r.finish()["status"] == "stopped"


def test_mismatched_checkpoint_blocks_receipts_and_audit(wire):
    r = Research()
    did = r.delegate("cyber-mimic", 2.)
    job = r.submit(did, "train-base")
    note = r.complete(job)
    r.receipt(did, [note])
    eval_did = r.delegate("physics-eval", .5)
    recheck = r.submit(eval_did, "recheck")
    assert r.poll(recheck)["status"] == "running"
    wire.mismatch = True
    refused(r.gw, "studio_gpu", action="poll", job_id=recheck)
    view = call(r.gw, "studio_gpu", action="results")["jobs"][-1]
    assert view["status"] == "interrupted" and not view.get("memory_id")
    refused(r.gw, "team_report", delegation_id=eval_did, report=report(note))
    wire.mismatch = False
    receipt = r.complete(recheck)
    assert receipt and receipt != note and len(wire.launches) == 2


def test_host_approval_and_profile_are_rechecked_for_each_call(wire):
    r = Research()
    did = r.delegate("cyber-mimic", 2.)
    S.update(r.sid, state="ready")
    reject_job(r.gw, did, "train-contact")
    S.update(r.sid, state="active")
    job = r.submit(did, "train-contact")
    E.write(G._profile_path(), G.profile() | {"gpu": "1"})
    refused(r.gw, "studio_gpu", action="poll", job_id=job)
    assert not wire.polls
    assert len(wire.launches) == 1 and wire.checks == 1

@pytest.mark.parametrize("choice",["train-contact","train-base"])
def test_one_start_delegates_training_then_recheck_without_second_confirmation(wire,monkeypatch,choice):
    """Drive the actual terminal loop. Substitute only the model's decisions and SSH."""
    from studio_session import conversation as C
    sid=new_workspace()
    S.approve(sid)
    setup=S.update(sid,state="active")
    turns=[]
    notes=[]
    def model(host,cmd,prompt,path,env,current):
        turns.append(prompt)
        g=connect(sid)
        p=call(g,"studio_status")["project"]
        def assign(role):
            return call(g,"team_delegate",project_id=p["project_id"],from_instance=p["lead_instance_id"],
                        delegation=dict(role=role,objective="验收测试",why="核对本轮绑定",budget={"runs":1}))["delegation_id"]
        jobs=p["gpu"]["jobs"]
        if jobs:
            last=jobs[-1]
            assert last["status"]=="completed" and last["memory_id"] in prompt
            notes.append(last["memory_id"])
            call(g,"team_report",delegation_id=last["delegation"],report=report(last["memory_id"]))
        if len(jobs)<2:
            did=assign("cyber-mimic" if not jobs else "physics-eval")
            call(g,"studio_gpu",action="submit",job=choice if not jobs else "recheck",
                 delegation_id=did,reason="测试模型选择单项作业")
        else:
            call(g,"team_report",delegation_id=assign("audit"),report=report(*notes),review_verdict="accept_dynamics")
            call(g,"team_report",delegation_id=p["root_delegation_id"],report=report(*notes))
            call(g,"studio_finish",project_id=p["project_id"],conclusion="仅测试，不是实测数据")
        return 0
    monkeypatch.setattr(C,"run",model)
    monkeypatch.setattr(C.time,"sleep",lambda s:None)
    assert C.research("codex",[],recipes.mission(setup),None,{},setup)==0
    assert len(turns)==3 and [action for _,action in wire.launches]==[choice,"recheck"]
    assert call(connect(sid),"studio_status")["project"]["status"]=="done"



@pytest.mark.parametrize("body,expected", [
    ("PROGRESS", None),
    ("PROGRESS\n  ", None),
    ('PROGRESS\n{"iteration":', None),
    ('PROGRESS\n{"iteration":0,"sim_steps":4096}', 0),
    ('PROGRESS\n{"iteration":25,"sim_steps":53760}\n{"iteration":', 25),
])
def test_gpu_log_may_be_empty_or_partial_during_compile(wire, monkeypatch, body, expected):
    r = Research()
    did = r.delegate("cyber-mimic", 2.)
    key = r.submit(did, "train-base")
    def partial(cfg,script):
        assert "echo PROGRESS" in script and "tail -n 2" in script
        return body
    monkeypatch.setattr(G,"_ssh",partial)
    row = r.poll(key)
    assert row["status"]=="running" and row["iteration"]==expected
    monkeypatch.setattr(G,"_ssh",wire)
    assert r.complete(key).startswith("mem-")
    assert len(wire.launches)==1


def test_no_partial_or_empty_receipt_treated_as_live_log(wire, monkeypatch):
    r = Research()
    key = r.submit(r.delegate("cyber-mimic", 2.), "train-base")
    for end in ('RECEIPT\n{}', 'RECEIPT\n{"iteration":25}', 'RECEIPT\n{"schema":'):
        monkeypatch.setattr(G,"_ssh",lambda *_:end)
        refused(r.gw,"studio_gpu",action="poll",job_id=key)
    assert len(wire.launches)==1
    assert not call(r.gw,"studio_gpu",action="results")["jobs"][0].get("memory_id")


def test_returned_session_only_watches_existing_job(wire):
    from studio_session import research_gpu as watcher
    r=Research()
    key=r.submit(r.delegate("cyber-mimic", 2.),"train-base")
    S.update(r.sid,state='returned')
    watcher.follow_existing(r.sid,key)
    assert S.read(r.sid)['state']=='returned'
    job=call(r.gw,"studio_gpu",action="results")["jobs"][0]
    assert job['status']=='completed' and job['memory_id'].startswith('mem-')
    assert wire.launches==[(key,'train-base')]

