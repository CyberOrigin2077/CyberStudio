"""可视化控制中心 API 冒烟：独立临时实验库、随机端口；封存（auditor）产物不得泄露内容。"""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

import numpy as np
import pytest

from cyberstudio import registry
from cyberstudio.server import make_server
from tests.conftest import fixture_a, fixture_b


@pytest.fixture()
def server(env):
    srv = make_server(home=env.home, port=0, allow_cancel=True)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    yield base
    srv.shutdown()
    srv.server_close()


def _get(base, path):
    try:
        with urllib.request.urlopen(base + path, timeout=30) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read()


def _json(base, path, expect=200):
    code, ctype, body = _get(base, path)
    assert code == expect, (path, code, body[:300])
    assert ctype.startswith("application/json")
    return json.loads(body)


def test_api_smoke_and_sealed_artifacts(env, server):
    plat = env.svc("platform")
    run = plat.run(fixture_a())["result"]
    assert run["status"] == "succeeded"
    rid = run["run_id"]
    secret = {"episodes": [{"pair_key": "s1-e01", "secret_marker": "AUDIT-ONLY-7731"}]}
    sealed = env.store.put_artifact(kind="AuditDetail", payload=secret, run_id=rid, attempt=1, node="audit",
                                    output_name="audit_detail", evidence_kind="fixture", provenance={},
                                    visibility="auditor", emit_event=False)["artifact_id"]
    frames = env.store.put_artifact(kind="RenderFrames", payload={"frames": np.zeros((2, 6, 8, 3), np.uint8),
                                                                  "index": np.arange(2), "t": np.array([0.0, 0.5])},
                                    run_id=rid, attempt=1, node="execute", output_name="frames", evidence_kind="sim",
                                    provenance={}, media_type="application/x-npz", emit_event=False)["artifact_id"]

    assert _json(server, "/api/health")["ok"] is True
    ov = _json(server, "/api/overview")
    assert ov["whoami"]["role"] == "viewer" and ov["runs"]["total"] >= 1
    runs = _json(server, "/api/runs?limit=10")
    assert any(r["run_id"] == rid for r in runs["runs"])
    d = _json(server, f"/api/runs/{rid}")
    assert {n["id"] for n in d["dag"]} >= {"episode", "reference", "train", "execute", "score"}
    assert all(n["state"] in ("succeeded", "cache_hit") for n in d["dag"])
    ev = _json(server, "/api/events?after=-1")
    assert ev["events"] == [] and ev["last"] > 0
    assert _json(server, f"/api/events?after=0&run={rid}&limit=5")["events"]

    # 封存产物：列表只显示“sealed”，读取被拒，响应不含内容
    row = next(a for a in d["artifacts"] if a["artifact_id"] == sealed)
    assert row.get("sealed") is True and "sha256" not in row and "summary" not in row
    for path in (f"/api/artifacts/{sealed}", f"/api/artifacts/{sealed}/json", f"/api/artifacts/{sealed}/series"):
        code, _, body = _get(server, path)
        assert code == 403, path
        assert b"AUDIT-ONLY-7731" not in body and json.loads(body).get("sealed") is True
    assert all(p["artifact_id"] != sealed for p in d["playable"])
    assert any(x["action"].startswith("artifact.read") for x in env.store.access_log(denied_only=True))

    # 轨迹序列与渲染帧
    traj = run["outputs"]["execute.trajectory"]
    ser = _json(server, f"/api/artifacts/{traj}/series?max=100")
    g = ser["groups"][0]
    assert len(g["t"]) <= 100 and {s["key"] for s in g["series"]} >= {"q_obs", "reference", "cmd"}
    assert ser["evidence_kind"] == "fixture" and ser["fixture_lineage"] is True
    fr = _json(server, f"/api/artifacts/{frames}/series")
    assert fr["frames"]["n"] == 2
    code, ctype, png = _get(server, f"/api/artifacts/{frames}/frame/1.png")
    assert code == 200 and ctype == "image/png" and png[:8] == b"\x89PNG\r\n\x1a\n"
    assert _get(server, f"/api/artifacts/{frames}/frame/9.png")[0] == 404

    # 其余只读端点
    for p in ("/api/twins", "/api/tasks", "/api/tasks/T0", "/api/experiments", "/api/comparisons", "/api/memory",
              "/api/activity", "/api/modules", "/api/algorithms", "/api/budget", "/api/targets", "/api/pipelines",
              "/api/latest-playback", f"/api/lineage/{traj}", "/api/summary", "/api/evolution", "/api/pipeline-view",
              "/api/research", "/api/lab/T0", "/api/docs"):
        _json(server, p)
    assert _json(server, "/api/blueprint")["sections"], "应能从原型 HTML 抽取工程蓝图文档"
    assert _json(server, "/api/modules")["modules"][0]["id"] == "A01"
    pipes = _json(server, "/api/pipelines")
    assert pipes["a"]["retarget"]["last"]["run_id"] == rid
    assert pipes["b"]["real"]["target"]["status"] == "unavailable"

    # 错误处理与静态文件
    _json(server, "/api/runs/run-does-not-exist", expect=404)
    _json(server, "/api/nope", expect=404)
    code, ctype, body = _get(server, "/")
    assert code == 200 and ctype.startswith("text/html") and b"CyberStudio" in body
    assert _get(server, "/js/app.js")[0] == 200 and _get(server, "/css/base.css")[0] == 200
    assert _get(server, "/../pyproject.toml")[0] in (403, 404)
    assert _get(server, "/blueprint")[0] == 200


def test_cancel_endpoint_localhost_only_platform(env, server):
    plat = env.svc("platform")
    from cyberstudio import runner
    sub = runner.submit(env.store, plat.principal, fixture_a())
    url = f"{server}/api/runs/{sub['run_id']}/cancel"
    # 跨站防护：缺自定义头、外站 Origin、DNS 重绑定的 Host 都被拒绝
    for headers in ({}, {"X-CyberStudio": "1", "Origin": "http://evil.example"},
                    {"X-CyberStudio": "1", "Host": "evil.example:8765"}):
        with pytest.raises(urllib.error.HTTPError) as ei:
            urllib.request.urlopen(urllib.request.Request(url, method="POST", headers=headers), timeout=30)
        assert ei.value.code == 403, headers
    assert env.store.run(sub["run_id"])["status"] == "submitted"
    req = urllib.request.Request(url, method="POST", headers={"X-CyberStudio": "1", "Origin": server})
    with urllib.request.urlopen(req, timeout=30) as r:
        out = json.loads(r.read())
    assert out["status"] == "cancelled"
    assert env.store.run(sub["run_id"])["status"] == "cancelled"
    req = urllib.request.Request(f"{server}/api/runs/run-missing/cancel", method="POST",
                                 headers={"X-CyberStudio": "1"})
    with pytest.raises(urllib.error.HTTPError) as ei:
        urllib.request.urlopen(req, timeout=30)
    assert ei.value.code == 404


def test_dns_rebinding_host_rejected_for_reads(server):
    req = urllib.request.Request(server + "/api/overview", headers={"Host": "attacker.example:8765"})
    with pytest.raises(urllib.error.HTTPError) as ei:
        urllib.request.urlopen(req, timeout=30)
    assert ei.value.code == 403
    assert _json(server, "/api/health")["ok"] is True


def test_cancel_disabled_by_default(env):
    srv = make_server(home=env.home, port=0)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        assert _json(base, "/api/health")["allow_cancel"] is False
        req = urllib.request.Request(base + "/api/runs/run-x/cancel", method="POST", headers={"X-CyberStudio": "1"})
        with pytest.raises(urllib.error.HTTPError) as ei:
            urllib.request.urlopen(req, timeout=30)
        assert ei.value.code == 403
    finally:
        srv.shutdown()
        srv.server_close()


# ---------------------------------------------------------------------------- 评审修复回归（UI-3/6/7/8/10/11/12/13/14）

def _start(home):
    srv = make_server(home=home, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def _eval_report(task_id="T0", evidence="sim"):
    return {"schema_version": "EvaluationReport.v1", "task_id": task_id, "task_version": 1, "task_status": "draft",
            "domain": "source", "split": "dev", "controller": "ctl@1", "evidence_kind": evidence, "n_valid": 1,
            "n_success": 1, "success_rate": 1.0, "metrics": {"mean_rmse_rad": 0.01}, "episodes": [], "notes": []}


def test_fixture_lineage_on_evaluation_rows(env, server):
    """UI-3：评测行带 fixture 血缘（合成输入），纯 sim 报告不带。"""
    run = env.svc("platform").run(fixture_a())["result"]
    rid = run["run_id"]
    aid = env.store.put_artifact(kind="EvaluationReport", payload=_eval_report(), run_id=rid, attempt=1,
                                 node="sim_eval", output_name="evaluation", evidence_kind="sim",
                                 provenance={"fixture_lineage": False}, emit_event=False)["artifact_id"]
    env.store.put_evaluation({"eval_id": aid, "run_id": rid, "node": "sim_eval", "task_id": "T0", "task_version": 1,
                              "task_status": "draft", "domain": "source", "split": "dev", "controller": "ctl@1",
                              "twin": "", "n_valid": 1, "n_success": 1, "success_rate": 1.0,
                              "metrics_json": {"mean_rmse_rad": 0.01}, "evidence_kind": "sim",
                              "report_artifact": aid, "created_at": "2026-12-06T00:00:00Z"})
    by = {e["node"]: e for e in _json(server, f"/api/runs/{rid}")["evaluations"]}
    assert by["score"]["fixture_lineage"] is True and by["evaluate"]["fixture_lineage"] is True
    assert by["sim_eval"]["fixture_lineage"] is False
    flags = {e["node"]: e["fixture_lineage"] for e in _json(server, "/api/tasks/T0")["evaluations"]
             if e["run_id"] == rid}
    assert flags == {"score": True, "evaluate": True, "sim_eval": False}


def test_experiment_phase_and_metric_lineage(env, server):
    """UI-8：被拒绝 / 运行中 / 未完成（无报告）/ 完成 如实区分；UI-3：实验指标带 fixture 血缘。"""
    from cyberstudio import runner
    from cyberstudio.server import Api
    plat = env.svc("platform")
    spec = {"schema_version": "ExperimentSpec.v1", "title": "smooth", "kind": "retarget", "hypothesis": "h",
            "base": fixture_a(), "arms": [{"name": "w05", "role": "control"},
                                          {"name": "w09", "overrides": {"reference.config.smooth_weight": 0.9}}],
            "interventions": ["reference.config.smooth_weight"], "seeds": [0],
            "metrics": {"model": [], "control": ["evaluate/control.success_rate", "score/control.rmse_rad"],
                        "cost": []}}
    bad = json.loads(json.dumps(spec))
    bad["base"]["nodes"][0]["op"] = "builtin.does.not.exist"
    rej = plat.experiment(bad)
    assert rej["status"] == "rejected"
    e = _json(server, f"/api/experiments/{rej['experiment_id']}")
    assert e["experiment"]["phase"] == "rejected" and e["experiment"]["summary"]["errors"]
    assert e["report"] is None and e["runs"] == []

    sub = plat.experiment(spec, run=False)            # 已提交、未执行（等价于 --detach 后 worker 尚未结束）
    eid = sub["experiment_id"]
    e = _json(server, f"/api/experiments/{eid}")["experiment"]
    assert e["phase"] == "running" and e["active_runs"] == 2
    for r in sub["runs"]:
        runner.execute(env.store, plat.principal, r["run_id"])
    e = _json(server, f"/api/experiments/{eid}")
    assert e["experiment"]["phase"] == "incomplete" and e["report"] is None, "运行全部结束但没人生成报告 → 未完成"
    lst = {x["experiment_id"]: x for x in _json(server, "/api/experiments")["experiments"]}
    assert lst[eid]["phase"] == "incomplete" and lst[rej["experiment_id"]]["phase"] == "rejected"

    plat.experiment_report(eid)
    e = _json(server, f"/api/experiments/{eid}")
    assert e["experiment"]["phase"] == "complete" and e["experiment"]["report_stale"] is False
    ms = e["report"]["arms"][0]["metrics"]
    assert ms and all(m["fixture_lineage"] is True for m in ms), ms
    # S2：摘要（科研中心 / 性能演进 / 总览动态共用）带逐配对有效性、逐指标合成血缘、研究对象与所用任务的状态
    brief = next(x for x in _json(server, "/api/evolution")["experiments"] if x["experiment_id"] == eid)
    rp = e["report"]["arms"][0]["pairs"]
    assert brief["result"]["pairs"] == [{"seed": p["seed"], "valid": p.get("valid"), "status": p.get("status")}
                                        for p in rp] and [p["seed"] for p in rp] == [0]
    assert brief["result"]["metrics"] and all(m["fixture_lineage"] is True for m in brief["result"]["metrics"])
    assert brief["templates"] == ["fixture-linear-v1"] and brief["targets"] == []
    assert brief["task_status"] == "draft" and brief["claims"] == []
    rej_brief = next(x for th in _json(server, "/api/research")["threads"] for x in th["experiments"]
                     if x["experiment_id"] == rej["experiment_id"])
    assert rej_brief["result"] is None and rej_brief["task_status"] == "draft", "无运行时按规格声明的任务取当前状态"
    assert Api._metric_lineage({"result": {"metric_evidence": {
        "evaluate/control.success_rate": {"kind": "sim", "fixture_lineage": False}}}}, "control.success_rate") is False
    assert Api._metric_lineage({"result": {"metric_evidence": {}}}, "control.success_rate") is None


def test_missing_or_corrupt_artifact_degrades_inline(env, server, monkeypatch):
    """UI-6：产物文件缺失/损坏只降级对应行（410 + 完整性详情），运行详情、任务、资产页不 500，也不回显服务器路径。"""
    run = env.svc("platform").run(fixture_a())["result"]
    rid = run["run_id"]
    score = run["outputs"]["score.evaluation"]
    p = env.store.cas.path_for(env.store.artifact(score)["sha256"])
    p.rename(p.with_name(p.name + ".moved"))
    d = _json(server, f"/api/runs/{rid}")
    row = next(e for e in d["evaluations"] if e["node"] == "score")
    assert row["unavailable"] is True and row["integrity"] == {"ok": False, "detail": "文件缺失"}
    assert row["n_valid"] == 1 and row["episodes"] == []
    assert next(e for e in d["evaluations"] if e["node"] == "evaluate")["episodes"], "其他评测行不受影响"
    art = next(a for a in d["artifacts"] if a["artifact_id"] == score)
    assert art["integrity"]["ok"] is False
    code, _, body = _get(server, f"/api/artifacts/{score}/json")
    assert code == 410 and json.loads(body)["integrity"]["detail"] == "文件缺失"
    assert str(env.home).encode() not in body
    assert any(e.get("integrity") for e in _json(server, "/api/tasks/T0")["evaluations"]
               if e["report_artifact"] == score)
    drawer = _json(server, f"/api/artifacts/{score}")
    assert drawer["integrity"]["ok"] is False
    # 评测索引指向的报告产物连索引都不存在：无从判断可见性 → 只给身份字段，不给数值
    env.store.put_evaluation({"eval_id": "a-ffffffffffffffff", "run_id": rid, "node": "ghost", "task_id": "T0",
                              "task_version": 1, "task_status": "draft", "domain": "source", "split": "dev",
                              "controller": "c", "twin": "", "n_valid": 3, "n_success": 3, "success_rate": 1.0,
                              "metrics_json": {}, "evidence_kind": "sim", "report_artifact": "a-ffffffffffffffff",
                              "created_at": "2026-12-06T00:00:00Z"})
    ghost = next(e for e in _json(server, f"/api/runs/{rid}")["evaluations"] if e["node"] == "ghost")
    assert ghost["unavailable"] is True and ghost["integrity"]["detail"] == "索引缺失"
    assert "n_valid" not in ghost and "success_rate" not in ghost

    # 同大小篡改（stat 查不出）：读取时核对 sha256 → 410 摘要不符
    traj = run["outputs"]["execute.trajectory"]
    tp = env.store.cas.path_for(env.store.artifact(traj)["sha256"])
    raw = bytearray(tp.read_bytes())
    raw[len(raw) // 2] ^= 0xFF
    tp.write_bytes(bytes(raw))
    code, _, body = _get(server, f"/api/artifacts/{traj}/series")
    assert code == 410 and json.loads(body)["integrity"]["detail"] == "摘要不符"

    # TwinSpec 缺失：资产页仍 200，只把该版本标为完整性失败
    tw = env.store.artifacts(kind="TwinSpec", limit=1)[0]
    p3 = env.store.cas.path_for(tw["sha256"])
    p3.rename(p3.with_name(p3.name + ".moved"))
    v = next(v for t in _json(server, "/api/twins")["twins"] for v in t["versions"]
             if v["artifact_id"] == tw["artifact_id"])
    assert v["integrity"]["ok"] is False and v["params"] is None and v["fit_summary"] == {}

    # 兜底 500：只给通用消息与异常类型，路径只进服务端日志
    from cyberstudio.service import Cyber

    def boom(self):
        raise FileNotFoundError(f"No such file: '{env.home}/assets/sha256/00/00'")
    monkeypatch.setattr(Cyber, "overview", boom)
    code, _, body = _get(server, "/api/overview")
    assert code == 500 and json.loads(body)["type"] == "FileNotFoundError"
    assert str(env.home).encode() not in body


def test_api_inputs_validated_and_bounded(env, server):
    """UI-11：非法整数/ID → 400，不存在 → 404，越界的 limit/max 夹到上下限，不再 500 或不限量。"""
    from cyberstudio import runner
    plat = env.svc("platform")
    run = plat.run(fixture_a())["result"]
    runner.submit(env.store, plat.principal, fixture_a(max_nfev=7))     # 第二个运行（未执行）
    traj = run["outputs"]["execute.trajectory"]
    frames = env.store.put_artifact(kind="RenderFrames", payload={"frames": np.zeros((2, 6, 8, 3), np.uint8),
                                                                  "index": np.arange(2), "t": np.array([0.0, 0.5])},
                                    run_id=run["run_id"], attempt=1, node="execute", output_name="frames",
                                    evidence_kind="sim", provenance={}, media_type="application/x-npz",
                                    emit_event=False)["artifact_id"]
    for path, want in [(f"/api/artifacts/{traj}/series?max=abc", 400), ("/api/runs?limit=abc", 400),
                       ("/api/events?after=abc", 400), ("/api/events?after=0&limit=x", 400),
                       ("/api/events?run=bad%20id", 400), (f"/api/artifacts/{frames}/frame/abc.png", 400),
                       (f"/api/artifacts/{frames}/frame/-1.png", 400), (f"/api/artifacts/{frames}/frame/2.png", 404),
                       ("/api/lineage/x", 404), ("/api/lineage/a-0000000000000000", 404),
                       ("/api/runs/bad%20id", 400), ("/api/artifacts/..%2Fetc", 400), ("/api/tasks/T9", 404),
                       ("/api/experiments/exp-missing", 404), ("/api/comparisons/cmp-missing", 404)]:
        code, ctype, body = _get(server, path)
        assert code == want, (path, code, body[:200])
        assert ctype.startswith("application/json") and "error" in json.loads(body)
    for m in ("0", "-1", "2"):
        assert 1 <= len(_json(server, f"/api/artifacts/{traj}/series?max={m}")["groups"][0]["t"]) <= 2
    assert len(_json(server, f"/api/artifacts/{traj}/series?max=99999999")["groups"][0]["t"]) <= 5000
    assert _json(server, "/api/runs?limit=1000000")["runs"] and len(_json(server, "/api/runs?limit=-1")["runs"]) == 1
    assert len(_json(server, "/api/events?after=0&limit=-5")["events"]) == 1
    assert len(_json(server, "/api/events?after=0&limit=99999")["events"]) <= 2000
    assert _json(server, f"/api/lineage/{traj}")["root"] == traj


def test_run_detail_events_tail_and_paging(env, server):
    """UI-7：运行详情给“最近”的事件（含最新的 run.finished），总数单独给出，更早的经 before 游标翻页。"""
    plat = env.svc("platform")
    rid = plat.run(fixture_a())["result"]["run_id"]
    with env.store.tx() as c:
        base = c.execute("SELECT COALESCE(MAX(seq),0) FROM events WHERE run_id=? AND attempt=1", (rid,)).fetchone()[0]
        c.executemany("INSERT INTO events(event_id,run_id,attempt,seq,node,ts,type,payload_json) VALUES(?,?,?,?,?,?,?,?)",
                      [(f"{rid}:1:{base + i + 1}", rid, 1, base + i + 1, "x", "2026-12-06T00:00:00Z", "log",
                        json.dumps({"message": f"m{i}"})) for i in range(2100)])
    env.store.add_event(rid, 1, "run.finished", "", {"marker": "TAIL-MARK"})
    total = env.store.q1("SELECT COUNT(*) n FROM events WHERE run_id=?", (rid,))["n"]
    d = _json(server, f"/api/runs/{rid}")
    evs = d["events"]
    assert d["events_total"] == total and len(evs) == 500
    assert evs[-1]["payload"].get("marker") == "TAIL-MARK"
    assert [e["gseq"] for e in evs] == sorted(e["gseq"] for e in evs)
    assert plat.status(rid)["events"][-1]["payload"].get("marker") == "TAIL-MARK", "CLI status 同样取尾部"
    seen, before, more = len(evs), evs[0]["gseq"], True
    while more:
        page = _json(server, f"/api/events?run={rid}&before={before}&limit=700")
        assert page["events"] and page["events"][-1]["gseq"] < before
        seen += len(page["events"])
        before, more = page["events"][0]["gseq"], page["more"]
    assert seen == total


def test_activity_spend_by_resource_and_residual_legend(env, server):
    """UI-13：预算消耗按（身份, 目标账本, 资源）分列，与账本已用量一致；UI-12：残差序列带实际比较的 a/b 目标。"""
    b = env.svc("platform").run(fixture_b())["result"]
    assert b["status"] == "succeeded", b.get("failure")
    rows = _json(server, "/api/activity")["spend"]
    mine = [s for s in rows if s["target"] == "hidden/fixture-h1"]
    assert {s["resource"] for s in mine} >= {"hidden_probes", "hidden_episodes"}
    for s in mine:
        led = env.store.ledger(s["ledger_id"])
        assert led["resource"] == s["resource"] and s["debit"] == pytest.approx(led["used"]) and s["account"]
    resid = env.store.artifacts(run_id=b["run_id"], kind="Residuals")[0]["artifact_id"]
    ro = _json(server, f"/api/artifacts/{resid}/series")["residual_of"]
    assert ro["a"]["target"] == "source" and ro["b"]["target"] == "hidden/fixture-h1"


def test_sealed_refs_flagged_and_viewer_denials_kept_out_of_research(env, server):
    """UI-14：抽屉里的封存子产物带 sealed 标记（前端不可点击、不触发被拒读取）；viewer 的被拒读取不混入科研拒绝记录。"""
    from cyberstudio.security import PermissionDenied
    run = env.svc("platform").run(fixture_a())["result"]
    rid = run["run_id"]
    parent = run["outputs"]["score.evaluation"]
    sealed = env.store.put_artifact(kind="AuditDetail", payload={"x": 1}, run_id=rid, attempt=1, node="audit",
                                    output_name="audit_detail", evidence_kind="fixture", provenance={},
                                    visibility="auditor", parents={"report": parent}, emit_event=False)["artifact_id"]
    n_denied = len(env.store.access_log(denied_only=True))
    a = _json(server, f"/api/artifacts/{parent}")
    kids = {x["artifact_id"]: x for x in a["children_info"]}
    assert kids[sealed] == {"artifact_id": sealed, "kind": "AuditDetail", "sealed": True}
    assert a["parents_info"] and all(p["sealed"] is False for p in a["parents_info"])
    assert len(env.store.access_log(denied_only=True)) == n_denied, "浏览父产物不产生被拒读取"
    dag = {n["id"]: n for n in _json(server, f"/api/runs/{rid}")["dag"]}
    assert dag["score"]["outputs_info"]["evaluation"]["sealed"] is False
    assert _get(server, f"/api/artifacts/{sealed}")[0] == 403          # 仍留痕（viewer）
    with pytest.raises(PermissionDenied):
        env.svc("researcher", "r1").artifact(sealed)
    act = _json(server, "/api/activity")
    assert act["viewer_denials"] >= 1
    assert all(x["role"] != "viewer" for x in act["denials"])
    assert any(x["role"] == "researcher" and x["resource"] == sealed for x in act["denials"])


def test_uninitialized_store_serves_empty_state(env, tmp_path):
    """UI-10：未初始化的实验库：接口返回空列表而不是 500（前端据此显示“实验库尚未初始化”）。"""
    srv, base = _start(tmp_path / "empty-home")
    try:
        assert _json(base, "/api/tasks")["tasks"] == []
        _json(base, "/api/tasks/T0", expect=404)
        for p in ("/api/overview", "/api/runs", "/api/twins", "/api/targets", "/api/pipelines", "/api/activity",
                  "/api/experiments", "/api/comparisons", "/api/budget", "/api/latest-playback", "/api/algorithms"):
            _json(base, p)
    finally:
        srv.shutdown()
        srv.server_close()


# ---------------------------------------------------------------- 研究者视图汇总（总览 / 仿真实验 / 性能演进 / 科研中心）

def _put_eval(env, rid, node, *, n_success, lag, rmse, lineage=False, evidence="sim", domain="hidden/finger-h1",
              code="c0de"):
    rep = _eval_report() | {"domain": domain, "evidence_kind": evidence, "n_valid": 15, "n_success": n_success,
                            "success_rate": n_success / 15, "controller": f"ctl-{node}",
                            "metrics": {"mean_rmse_rad": rmse, "mean_lag_ms": lag, "mean_max_err_rad": 0.03},
                            "episodes": [{"pair_key": "s11-e01", "seed": 11, "episode": 1, "result": "success",
                                          "terminal_reason": "goal_reached", "metrics": {}, "failure_windows": []}]}
    aid = env.store.put_artifact(kind="EvaluationReport", payload=rep, run_id=rid, attempt=1, node=node,
                                 output_name="evaluation", evidence_kind=evidence,
                                 provenance={"fixture_lineage": lineage, "code_digest": code,
                                             "algorithm": "builtin.bench.evaluate@1.0.0"}, emit_event=False)["artifact_id"]
    env.store.put_evaluation({"eval_id": aid, "run_id": rid, "node": node, "task_id": "T0", "task_version": 1,
                              "task_status": "draft", "domain": domain, "split": "dev", "controller": f"ctl-{node}",
                              "twin": "", "n_valid": 15, "n_success": n_success, "success_rate": n_success / 15,
                              "metrics_json": rep["metrics"], "evidence_kind": evidence, "report_artifact": aid,
                              "created_at": "2026-12-06T00:00:00Z"})
    return aid


def test_summary_headline_rules(env, server):
    """总览主结果：只取管线 B 同一运行内的校准前/后两条评测（仿真、无合成血缘、同任务/版本/目标/划分）；
    合成证据或合成血缘不得成为主结果；同设置的上一轮如实带出。"""
    plat = env.svc("platform")
    assert _json(server, "/api/summary")["headline"] is None
    r_fix = plat.run(fixture_b())["result"]                       # 合成夹具的完整管线 B：评测是 fixture 证据
    assert r_fix["status"] == "succeeded"
    s = _json(server, "/api/summary")
    assert s["headline"] is None, "fixture 证据的评测不能成为总览主结果"
    lab = _json(server, "/api/lab/T0")
    assert lab["counts"]["research"] == 0 and lab["counts"]["synthetic"] >= 2 and lab["pairs"] == []
    # S3：真实评测报告——终止原因计数与报告逐回合一致；新写法 domain 就是目标
    rows = [c for c in _json(server, "/api/evolution")["control"] if c["run_id"] == r_fix["run_id"]]
    assert {c["node"] for c in rows} == {"eval_nominal", "eval_fit"}
    for c in rows:
        rep = _json(server, f"/api/artifacts/{c['report']}/json")
        want: dict = {}
        for ep in rep["episodes"]:
            want[ep["terminal_reason"]] = want.get(ep["terminal_reason"], 0) + 1
        assert c["terminal_counts"] == want and sum(want.values()) == len(rep["episodes"]) > 0
        assert c["target"] == c["domain"] == "hidden/fixture-h1"

    old = plat.run(fixture_b(control_eval=False))["result"]["run_id"]
    _put_eval(env, old, "eval_nominal", n_success=14, lag=12.0, rmse=0.0142, code="old0")
    _put_eval(env, old, "eval_fit", n_success=15, lag=3.2, rmse=0.0051, code="old0")
    new = plat.run(fixture_b(control_eval=False))["result"]["run_id"]
    _put_eval(env, new, "eval_nominal", n_success=6, lag=20.2, rmse=0.0142, code="new0")
    _put_eval(env, new, "eval_fit", n_success=15, lag=4.1, rmse=0.0051, code="new0")
    h = _json(server, "/api/summary")["headline"]
    assert h["run_id"] == new and h["before"]["n_success"] == 6 and h["after"]["n_success"] == 15
    assert h["before"]["role"] == "before" and h["after"]["role"] == "after" and h["after"]["bundle"] is None
    assert h["previous"]["run_id"] == old and h["previous"]["before"]["n_success"] == 14
    assert h["task"]["task_id"] == "T0" and h["code"] == "new0"
    assert h["fit"] is not None and h["fit"]["params"], "拟合候选的参数变化应随主结果给出"
    s = _json(server, "/api/summary")
    assert s["code"]["fresh"] is False, "评测代码与当前登记不同 → 首页提示尚未重跑"

    # 最新一轮的“校准后”含合成血缘 → 退回到上一轮完整合格的配对
    newer = plat.run(fixture_b(control_eval=False))["result"]["run_id"]
    _put_eval(env, newer, "eval_nominal", n_success=5, lag=21.0, rmse=0.0150)
    _put_eval(env, newer, "eval_fit", n_success=15, lag=4.0, rmse=0.0050, lineage=True)
    h = _json(server, "/api/summary")["headline"]
    assert h["run_id"] == new, "含合成血缘的配对被跳过"

    lab = _json(server, "/api/lab/T0")
    assert {p["run_id"] for p in lab["pairs"]} == {new, old}
    pair = next(p for p in lab["pairs"] if p["run_id"] == new)
    assert pair["before"]["episodes"][0]["pair_key"] == "s11-e01"
    assert all(e["evidence_kind"] == "sim" and not e["fixture_lineage"] for e in lab["evaluations"])
    ev = _json(server, "/api/evolution")
    roles = {(e["run_id"], e["role"]) for e in ev["control"]}
    assert (new, "before") in roles and (old, "after") in roles
    assert any(g["algorithm"] == "builtin.bench.evaluate" and {v["code"] for v in g["versions"]} >= {"old0", "new0"}
               for g in ev["codes"])


def test_activity_subjects_progress_and_pipeline_view(env, server):
    """动态区分软件自检（只有合成/替身证据）与辅助运行；研究对象分级；进度含 PENDING 归类；管线视图取代表运行的真实步骤。"""
    from singlefinger import pipelines
    plat = env.svc("platform")
    plat.run(fixture_a())
    plat.run(pipelines.holdout_setup(template="fixture-linear-v1", hidden="hidden/fixture-h1"))
    s = _json(server, "/api/summary")
    runs = [a["run"] for a in s["activity"] if a["kind"] == "run"]
    assert runs and all(r["self_test"] for r in runs if r["evidence_kind"] == "fixture")
    assert any(r["purpose"] == "holdout-setup" for r in runs)
    assert s["activity_counts"]["self_test_runs"] >= 1
    cls = {x["key"]: x for x in s["subjects"]}
    assert cls["fixture-linear-v1"]["class"] == "synthetic" and cls["finger-v1"]["class"] == "reference"
    assert cls["cyberhand-real"]["status"] == "unavailable" and cls["public-hand"]["status"] == "not_connected"
    assert {p["key"] for p in s["progress"]} == {"A", "R", "M", "S"}
    assert all(p["total"] > 0 for p in s["progress"])
    if s["pending"]:
        assert all(not p["resolved"] for p in s["pending"])
    pv = _json(server, "/api/pipeline-view")
    assert pv["A"]["nodes"] and pv["A"]["run"]["template"] == "fixture-linear-v1"
    assert {n["id"] for n in pv["A"]["nodes"]} >= {"episode", "reference", "train", "execute", "score"}
    assert pv["B"]["run"] is None, "只有辅助运行（共享留出观测）时，B 线没有代表运行"
    # S7：节点带算法清单的输入（含可选项）、本次实际接上的输入与待确认问题；没有代表运行时也给验收与真机状态
    algos = {a["algo_ref"]: a for a in _json(server, "/api/algorithms")["algorithms"]}
    assert all(n["inputs"] == algos[n["op"]]["inputs"] and n["pending"] == algos[n["op"]]["pending"]
               for n in pv["A"]["nodes"])
    an = {n["id"]: n for n in pv["A"]["nodes"]}
    assert an["score"]["inputs"] == {"trajectory": "Trajectory"} and an["score"]["inputs_wired"] == ["trajectory"]
    assert an["episode"]["pending"], "占位/夹具算法登记了待确认问题"
    assert an["execute"]["optional_inputs"] == ["twin"] and "twin" in an["execute"]["inputs_wired"]
    assert pv["B"]["audit"]["ran"] is False and pv["B"]["audit"]["last_run"] is None
    assert pv["A"]["real"]["status"] == pv["B"]["real"]["status"] == "unavailable"


def test_research_threads_and_docs_whitelist(env, server):
    """科研中心按实验标签聚合研究线，记忆条目带状态历史；文档接口只读白名单。"""
    plat = env.svc("platform")
    spec = {"schema_version": "ExperimentSpec.v1", "title": "smooth", "kind": "retarget", "hypothesis": "h",
            "base": fixture_a() | {"tags": {"experiment": "E99"}}, "arms": [{"name": "w05", "role": "control"},
                                          {"name": "w09", "overrides": {"reference.config.smooth_weight": 0.9}}],
            "interventions": ["reference.config.smooth_weight"], "seeds": [0],
            "metrics": {"model": [], "control": ["evaluate/control.success_rate"], "cost": []}}
    eid = plat.experiment(spec)["experiment_id"]
    plat.memory_add("hypothesis", "平滑更好", links={"experiments": [eid]})
    r = _json(server, "/api/research")
    th = next(t for t in r["threads"] if t["key"] == "E99")
    assert [x["experiment_id"] for x in th["experiments"]] == [eid]
    assert th["memory"] and th["memory"][0]["history"], "记忆条目应带状态历史"
    assert r["denials"] == 0
    docs = _json(server, "/api/docs")["docs"]
    assert {"status", "pending"} <= {d["name"] for d in docs}
    assert "待确认事项" in _json(server, "/api/docs/pending")["markdown"]
    for bad in ("STATUS.md", "..%2Fvault", "secrets"):
        _json(server, f"/api/docs/{bad}", expect=404 if bad != "..%2Fvault" else 404)


# ---------------------------------------------------------------- 页面所需的接口字段（S1–S9）

def _mk_run(env, run_id, **kw):
    """手工登记一条运行记录（不执行）：只用来给摘要接口提供实验臂、运行锁与指标证据。"""
    row = {"run_id": run_id, "experiment_id": None, "arm": None, "seed": None, "title": run_id, "pipeline": None,
           "mode": "full", "status": "succeeded", "spec_json": {"schema_version": "RunSpec.v1", "nodes": []},
           "spec_sha": run_id, "lock_json": {}, "result_json": {}, "created_at": "2026-12-06T00:00:00.000Z",
           "evidence_kind": "sim"}
    env.store.create_run(row | kw)


def test_research_denials_is_true_count(env, server):
    """S1：科研中心的被拒次数是真实总数（不含面板 viewer 的只读浏览），不受活动列表 50 条上限影响。"""
    from cyberstudio.config import resolve_principal
    res = resolve_principal("researcher", "r1", store=env.store)
    viewer = resolve_principal("viewer", "dashboard", store=env.store)
    for i in range(55):
        env.store.log_access(res, "target.audit.run", f"x{i}", False, "需要角色 auditor")
    for i in range(3):
        env.store.log_access(viewer, "artifact.read:auditor", f"v{i}", False, "封存")
    env.store.log_access(res, "run.submit", "ok", True)
    r = _json(server, "/api/research")
    assert r["denials"] == 55 and r["viewer_denials"] == 3
    assert len(_json(server, "/api/activity")["denials"]) == 50, "活动列表仍只列最近 50 条"


def test_experiment_brief_scope_pairs_lineage_task_and_claims(env, server):
    """S2：实验摘要带研究对象（目标环境 / 模型模板）、逐配对有效性、只看有效配对的逐指标合成血缘、
    控制指标所用任务（版本）的当前状态，以及指向本实验的研究记忆条目（主张是否先于实验登记）。"""
    plat = env.svc("platform")
    eid, created = "exp-20261206-000000-s2test0", "2026-12-06T00:00:00.000Z"
    ev = lambda lin: {"kind": "sim", "fixture_lineage": lin, "algorithm": "builtin.sysid.holdout@1.0.0"}  # noqa: E731
    lock = {"eval": {"op": "builtin.bench.evaluate@1.0.0", "action": "execute",
                     "config": {"task": "T0", "task_version": 1, "domain": "hidden"}}}
    for rid, arm, seed, lin in (("run-s2-a0", "a", 0, False), ("run-s2-b0", "b", 0, False),
                                ("run-s2-a1", "a", 1, True), ("run-s2-b1", "b", 1, True)):
        _mk_run(env, rid, experiment_id=eid, arm=arm, seed=seed, lock_json=lock,
                result_json={"metric_evidence": {"holdout/model.x": ev(lin), "eval/control.success_rate": ev(lin)}})
    spec = {"schema_version": "ExperimentSpec.v1", "title": "S2", "kind": "physics", "hypothesis": "h",
            "seeds": [0, 1, 2], "interventions": ["eval.config.target", "src.inputs.twin"], "fixed": [],
            "base": {"schema_version": "RunSpec.v1", "budget": {}, "nodes": [
                {"id": "obs", "op": "builtin.target.probe", "inputs": {"probes": "probes.probes"},
                 "config": {"target": "hidden/finger-h1"}},
                {"id": "src", "op": "builtin.target.probe", "inputs": {"twin": "ref:twin/finger-v1"},
                 "config": {"target": "source"}},
                {"id": "eval", "op": "builtin.bench.evaluate", "inputs": {"controller": "artifact:a-0000000000000000"},
                 "config": {"task": "T0", "domain": "hidden", "target": "hidden/finger-h1"}}]},
            "arms": [{"name": "a", "role": "control", "overrides": {}},
                     {"name": "b", "role": "treatment",
                      "overrides": {"eval.config.target": "hidden/finger-h1-perturbed",
                                    "src.inputs.twin": "ref:twin/fixture-linear-v1@1"}}],
            "metrics": {"model": ["model.x", "model.y"], "control": ["control.success_rate"], "cost": []}}

    def metric(name, cat, a, b, lin):
        d = [y - x for x, y in zip(a, b)]
        return {"category": cat, "metric": name, "unit": "", "a": a, "b": b, "delta": d, "evidence": "sim", "n": 2,
                "mean_delta": sum(d) / 2, "positive": sum(x > 0 for x in d), "negative": sum(x < 0 for x in d),
                "fixture_lineage": lin}
    report = {"kind": "ExperimentReport", "experiment_id": eid, "complete": True, "arms": [{
        "arm": "b", "vs": "a", "valid_pairs": 1,
        "pairs": [{"seed": 0, "run_a": "run-s2-a0", "run_b": "run-s2-b0", "valid": True},
                  {"seed": 1, "run_a": "run-s2-a1", "run_b": "run-s2-b1", "valid": False},
                  {"seed": 2, "status": "missing"}],
        # 报告的血缘覆盖全部凑齐的配对（含无效配对）；model.y 在运行里没有登记证据
        "metrics": [metric("model.x", "model", [1.0, 2.0], [0.5, 2.5], True),
                    metric("model.y", "model", [1.0, 1.0], [0.9, 0.8], True),
                    metric("control.success_rate", "control", [0.4, 0.5], [1.0, 1.0], False),
                    metric("cost.hidden_probes", "cost", [3, 3], [3, 3], False)]}]}
    rep = env.store.put_artifact(kind="ExperimentReport", payload=report, run_id="", attempt=0, node="experiment",
                                 output_name=eid, evidence_kind="sim", provenance={}, emit_event=False)["artifact_id"]
    env.store.put_experiment({"experiment_id": eid, "title": "S2", "kind": "physics", "spec_json": spec,
                              "spec_sha": "s2", "created_at": created, "created_by": "platform", "session": "",
                              "status": "complete", "summary_json": {}, "report_artifact": rep})

    def mem(item_id, links, title):
        env.store.put_memory({"item_id": item_id, "kind": "hypothesis", "title": title, "status": "hypothesis",
                              "links": links, "tags": [], "created_at": created}, "platform")
    claim = lambda at: {"metric": "model.x", "direction": "decrease", "registered_at": at}  # noqa: E731
    mem("mem-s2-pre", {"claim": claim("2026-12-05T23:59:59.500Z"), "experiments": [eid]}, "先登记主张再做实验")
    mem("mem-s2-post", {"claim": claim("2026-12-06T00:00:00.500Z"),
                        "evidence": [{"experiment_id": eid, "deltas": [-0.5]}]}, "实验之后才登记")
    mem("mem-s2-note", {"experiments": [eid]}, "没有声明主张")
    mem("mem-s2-other", {"experiments": ["exp-someone-else"]}, "别的实验")

    def brief():
        return next(x for x in _json(server, "/api/evolution")["experiments"] if x["experiment_id"] == eid)
    b = brief()
    assert b["targets"] == ["hidden/finger-h1", "source", "hidden/finger-h1-perturbed"]
    assert b["templates"] == ["finger-v1", "fixture-linear-v1"], "版本后缀 @1 不属于模板名"
    r = b["result"]
    assert r["pairs"] == [{"seed": 0, "valid": True, "status": None}, {"seed": 1, "valid": False, "status": None},
                          {"seed": 2, "valid": None, "status": "missing"}]
    assert r["n_pairs"] == 3 and r["valid_pairs"] == 1
    lin = {m["metric"]: m["fixture_lineage"] for m in r["metrics"]}
    assert lin == {"model.x": False, "model.y": True, "control.success_rate": False}, \
        "只看有效配对；有效配对没登记该指标证据时沿用报告标记"
    det = _json(server, f"/api/experiments/{eid}")["report"]["arms"][0]["metrics"]
    assert next(m for m in det if m["metric"] == "model.x")["fixture_lineage"] is True, "详情仍按全部配对取 OR"
    assert b["task_status"] == "draft"
    cl = {c["item_id"]: c for c in b["claims"]}
    assert list(cl) == ["mem-s2-pre", "mem-s2-note", "mem-s2-post"], "按主张登记时间；没有主张的按条目创建时间"
    assert cl["mem-s2-pre"] == {"item_id": "mem-s2-pre", "kind": "hypothesis", "title": "先登记主张再做实验",
                                "status": "hypothesis", "registered_at": "2026-12-05T23:59:59.500Z",
                                "preregistered": True, "claim": {"metric": "model.x", "direction": "decrease"}}
    assert cl["mem-s2-post"]["preregistered"] is False, "经 evidence 链接到本实验，但主张晚于实验"
    assert cl["mem-s2-note"]["registered_at"] is None and cl["mem-s2-note"]["preregistered"] is False
    assert cl["mem-s2-note"]["claim"] is None
    same = next(x for th in _json(server, "/api/research")["threads"] for x in th["experiments"]
                if x["experiment_id"] == eid)
    assert same["claims"] == b["claims"] and same["result"]["pairs"] == r["pairs"]
    # 任务状态取实验所用版本的当前状态：冻结 v1 → frozen；之后另开 v2 草案不影响（实验用的是 v1）
    plat.freeze_task("T0")
    assert brief()["task_status"] == "frozen"
    plat.propose_task_version("T0", {"thresholds": [{"metric": "lag_ms", "op": "<", "value": 25.0, "unit": "ms"}]})
    assert _json(server, "/api/tasks/T0")["status"] == "draft"
    assert brief()["task_status"] == "frozen"


def test_eval_target_terminal_counts_and_lab_fields(env, server):
    """S3：评测带目标环境（旧写法只记 hidden 时从运行锁 / 规格解析，解析不到为 None）与终止原因计数（报告读不到为 None）；
    S4：仿真实验页的配对带运行创建时间与目标，目标列表补证据类型与接入计划，返回当前评测代码版本，回放带同一运行的单条判定。"""
    plat = env.svc("platform")
    ra = plat.run(fixture_a())["result"]
    rid_a = ra["run_id"]
    frames = env.store.put_artifact(kind="RenderFrames", payload={"frames": np.zeros((2, 6, 8, 3), np.uint8),
                                                                  "index": np.arange(2), "t": np.array([0.0, 0.5])},
                                    run_id=rid_a, attempt=1, node="execute", output_name="frames", evidence_kind="sim",
                                    provenance={}, media_type="application/x-npz", emit_event=False)["artifact_id"]
    old = plat.run(fixture_b(control_eval=False))["result"]["run_id"]          # 规格 tags.target = hidden/fixture-h1
    _put_eval(env, old, "eval_nominal", n_success=6, lag=20.2, rmse=0.0142, domain="hidden")
    _put_eval(env, old, "eval_fit", n_success=15, lag=4.1, rmse=0.0051, domain="hidden")
    new = plat.run(fixture_b(control_eval=False))["result"]["run_id"]
    _put_eval(env, new, "eval_nominal", n_success=6, lag=20.2, rmse=0.0142)    # 新写法 hidden/finger-h1
    _put_eval(env, new, "eval_fit", n_success=15, lag=4.1, rmse=0.0051)
    lost = _put_eval(env, rid_a, "eval_lost", n_success=1, lag=1.0, rmse=0.01, domain="hidden")  # 管线 A：无目标可解析
    p = env.store.cas.path_for(env.store.artifact(lost)["sha256"])
    p.rename(p.with_name(p.name + ".moved"))
    # 目标解析顺序：评测节点自己的配置（运行锁 / 规格）先于运行级 tags；都没有时取各节点 config.target 中唯一的那个
    _mk_run(env, "run-s3-spec", spec_json={"schema_version": "RunSpec.v1", "tags": {"target": "hidden/finger-h1"},
                                            "nodes": [{"id": "eval", "config": {"domain": "hidden",
                                                                                 "target": "hidden/finger-h1-perturbed"}}]})
    _mk_run(env, "run-s3-lock", spec_json={"schema_version": "RunSpec.v1", "tags": {"target": "hidden/finger-h1"},
                                            "nodes": [{"id": "eval", "config": {"domain": "hidden"}}]},
            lock_json={"eval": {"config": {"domain": "hidden", "target": "hidden/finger-h1-perturbed"}}})
    _mk_run(env, "run-s3-uniq", spec_json={"schema_version": "RunSpec.v1", "nodes": [
        {"id": "obs", "config": {"target": "hidden/finger-h1"}}, {"id": "src", "config": {"target": "source"}}]})
    for rid in ("run-s3-spec", "run-s3-lock", "run-s3-uniq"):
        _put_eval(env, rid, "eval", n_success=1, lag=1.0, rmse=0.01, domain="hidden", code=rid)

    ctl = {(c["run_id"], c["node"]): c for c in _json(server, "/api/evolution")["control"]}
    assert ctl[(old, "eval_nominal")]["target"] == ctl[(old, "eval_fit")]["target"] == "hidden/fixture-h1"
    assert ctl[(new, "eval_fit")]["target"] == "hidden/finger-h1"
    assert ctl[(new, "eval_fit")]["terminal_counts"] == {"goal_reached": 1}
    assert ctl[("run-s3-spec", "eval")]["target"] == ctl[("run-s3-lock", "eval")]["target"] == "hidden/finger-h1-perturbed"
    assert ctl[("run-s3-uniq", "eval")]["target"] == "hidden/finger-h1"
    gone = ctl[(rid_a, "eval_lost")]
    assert gone["target"] is None and gone["terminal_counts"] is None and gone["integrity"]["ok"] is False
    assert ctl[(rid_a, "score")]["target"] is None, "开发仿真（source）不是目标环境"
    rep = _json(server, f"/api/artifacts/{ctl[(rid_a, 'evaluate')]['report']}/json")
    want: dict = {}
    for ep in rep["episodes"]:
        want[ep["terminal_reason"]] = want.get(ep["terminal_reason"], 0) + 1
    assert ctl[(rid_a, "evaluate")]["terminal_counts"] == want and sum(want.values()) == len(rep["episodes"]) > 0

    lab = _json(server, "/api/lab/T0")
    pairs = {x["run_id"]: x for x in lab["pairs"]}
    assert set(pairs) == {old, new}
    assert pairs[old]["target"] == "hidden/fixture-h1" and pairs[new]["target"] == "hidden/finger-h1"
    assert all(pairs[r]["run_created_at"] == env.store.run(r)["created_at"] for r in (old, new))
    assert pairs[old]["before"]["terminal_counts"] == {"goal_reached": 1}
    assert all("target" in e and "terminal_counts" in e for e in lab["evaluations"])
    assert lab["code_now"] == registry.code_id(registry.load(env.store, "builtin.bench.evaluate"))
    assert lab["code_now"] == _json(server, "/api/summary")["code"]["current"]
    tg = {t["target_id"]: t for t in lab["targets"]}
    real = env.store.target("real/cyberhand")
    assert tg["real/cyberhand"]["evidence_kind"] == "real" and tg["real/cyberhand"]["plan"] == real["capabilities"]["notes"]
    assert tg["real/cyberhand"]["notes"] == real["notes"] and tg["real/cyberhand"]["status"] == "unavailable"
    assert tg["hidden/finger-h1"]["evidence_kind"] == "sim" and tg["mock/cyberhand-protocol"]["evidence_kind"] == "mock"
    pb = lab["playback"]
    score = next(e for e in env.store.evaluations(run_id=rid_a) if e["node"] == "score")
    assert pb["run_id"] == rid_a and pb["frames"] == frames
    # 时间一律用运行创建时间：回放与每条研究用评测都带所属运行的创建时间（不是帧 / 评测的生成时间）
    assert pb["run_created_at"] == env.store.run(rid_a)["created_at"]
    assert {e["run_id"] for e in lab["evaluations"]} >= {old, new}
    assert all(e["run_created_at"] == env.store.run(e["run_id"])["created_at"] for e in lab["evaluations"])
    assert all(e["run_created_at"] != e["created_at"] for e in lab["evaluations"] if e["run_id"] in (old, new)), \
        "评测登记时间（2026-12-06）不是运行创建时间"
    assert all(p[s]["run_created_at"] == p["run_created_at"] for p in lab["pairs"] for s in ("before", "after"))
    assert pb["score"] == {"n_valid": score["n_valid"], "n_success": score["n_success"],
                           "success_rate": score["success_rate"], "task_status": score["task_status"],
                           "metrics": score["metrics"]}
    assert pb["score"] == _json(server, "/api/latest-playback")["score"], "与总览回放的判定一致"


def test_evolution_audit_probes_twin_diagnostics_and_pipeline_status(env, server):
    """S5：留出验证带探测段数、独立验收报告计数、Twin 版本带拟合诊断；S6：资产页版本带运行信息；
    S7：B 线带独立验收状态（任务是否冻结、验收环境、是否已有结果、最近一次验收运行），A/B 带真机接入计划。"""
    plat, aud = env.svc("platform"), env.svc("auditor")
    assert _json(server, "/api/evolution")["audit"] == {"count": 0, "last": None}
    pv = _json(server, "/api/pipeline-view")
    real = env.store.target("real/cyberhand")
    want_real = {"target_id": "real/cyberhand", "status": real["status"], "notes": real["notes"],
                 "plan": real["capabilities"]["notes"]}
    assert pv["A"]["real"] == pv["B"]["real"] == want_real
    a0 = pv["B"]["audit"]
    assert a0 == {"task_id": "T0", "task_version": 1, "task_status": "draft", "target_id": "audit/finger-a1",
                  "target_status": "sealed", "ran": False, "last_run": None, "result": None}

    rb = plat.run(fixture_b(control_eval=False))["result"]
    assert rb["status"] == "succeeded", rb.get("failure")
    rid_b = rb["run_id"]
    cand = rb["outputs"]["fit.twin_candidate"]
    nominal = env.store.get_ref("twin/fixture-linear-v1")["artifact_id"]
    active = env.store.put_artifact(      # 主动探测的候选登记了激励策略（只造 TwinSpec，不跑主动探测）
        kind="TwinSpec", payload={"schema_version": "TwinSpec.v1", "template": "fixture-linear-v1",
                                  "label": "fixture-linear-v1/fit-active", "params": {}, "parent": nominal,
                                  "origin": "fit", "fit_summary": {"fitted": {}, "std": {}, "residual_scale": 1.25,
                                                                   "flags": ["coupled"], "strategy": "dopt"}},
        run_id="run-s6-exp", attempt=1, node="fit", output_name="twin_candidate", evidence_kind="fixture",
        provenance={"fixture_lineage": True}, content_schema="TwinSpec.v1",
        summary={"label": "fixture-linear-v1/fit-active", "fitted": {}, "origin": "fit"}, emit_event=False)["artifact_id"]
    _mk_run(env, "run-s6-exp", experiment_id="exp-s6", arm="active", seed=2, title="E15 · active · seed 2")

    ev = _json(server, "/api/evolution")
    m = next(x for x in ev["model"] if x["run_id"] == rid_b)
    obs = env.store.artifact(rb["outputs"]["holdout_obs.observations"])
    assert m["probes"] == len(obs["summary"]["probe_ids"]) > 0
    fs = env.store.read_json(cand)["fit_summary"]
    tw = {v["artifact_id"]: v for t in ev["twins"] for v in t["versions"]}
    assert tw[cand]["flags"] == fs["flags"] and tw[cand]["residual_scale"] == pytest.approx(fs["residual_scale"])
    assert tw[cand]["strategy"] is None, "普通拟合不登记激励策略"
    assert (tw[active]["flags"], tw[active]["strategy"], tw[active]["residual_scale"]) == (["coupled"], "dopt", 1.25)
    assert (tw[nominal]["flags"], tw[nominal]["strategy"], tw[nominal]["residual_scale"]) == (None, None, None)

    twins = {v["artifact_id"]: v for t in _json(server, "/api/twins")["twins"] for v in t["versions"]}
    run_b = env.store.run(rid_b)
    assert (twins[cand]["experiment_id"], twins[cand]["arm"], twins[cand]["seed"], twins[cand]["run_title"]) == \
        (None, None, run_b["seed"], run_b["title"])
    assert (twins[active]["experiment_id"], twins[active]["arm"], twins[active]["seed"], twins[active]["run_title"]) == \
        ("exp-s6", "active", 2, "E15 · active · seed 2")
    assert twins[nominal]["run_title"] is None and twins[nominal]["experiment_id"] is None, "名义版本没有产出运行"

    nodes = {n["id"]: n for n in _json(server, "/api/pipeline-view")["B"]["nodes"]}
    assert nodes["fit"]["inputs"] == {"twin": "TwinSpec", "observations": "ObservationSet"}
    assert nodes["hidden_obs"]["optional_inputs"] == ["twin"] and nodes["hidden_obs"]["inputs_wired"] == ["probes"]
    assert all(isinstance(n["pending"], list) for n in nodes.values())

    # 独立验收：冻结 T0 → 平台整定并封存候选 → auditor 在验收环境执行（只给汇总）
    plat.freeze_task("T0")
    tune = {"schema_version": "RunSpec.v1", "title": "cand", "nodes": [
        {"id": "ctrl", "op": "builtin.controller.tune", "inputs": {"twin": "ref:twin/fixture-linear-v1"},
         "config": {"max_nfev": 5}},
        {"id": "freeze", "op": "builtin.candidate.freeze", "inputs": {"controller": "ctrl.controller",
                                                                       "twin": "ref:twin/fixture-linear-v1"}}]}
    frozen = plat.run(tune)["result"]["outputs"]["freeze.candidate"]
    out = aud.audit(frozen, audit_target="audit/fixture-a1", episodes_per_seed=1)
    assert out["result"]["status"] == "succeeded", out["result"].get("failure")
    audit_run, report = out["run_id"], out["result"]["outputs"]["audit.audit_report"]
    env.store.put_artifact(kind="AuditReport", payload={"x": 1}, run_id=audit_run, attempt=1, node="audit_sealed",
                           output_name="audit_report", evidence_kind="fixture", provenance={}, visibility="auditor",
                           emit_event=False)
    ev = _json(server, "/api/evolution")
    summ = env.store.artifact(report)["summary"]
    assert ev["audit"]["count"] == 1, "只计公开的验收报告"
    assert ev["audit"]["last"] == {"artifact_id": report, "run_id": audit_run,
                                   "created_at": env.store.artifact(report)["created_at"], "split": "dev",
                                   "task_version": 1, "n_valid": summ["n_valid"], "success_rate": summ["success_rate"]}
    au = next(c for c in ev["control"] if c["run_id"] == audit_run)
    assert au["domain"] == "audit" and au["target"] is None and au["terminal_counts"] == {}, "验收报告不含逐例明细"
    b = _json(server, "/api/pipeline-view")["B"]["audit"]
    assert b["ran"] is True and b["task_status"] == "frozen" and b["target_status"] == "sealed"
    assert b["last_run"]["run_id"] == audit_run and b["last_run"]["status"] == "succeeded"
    assert b["last_run"]["failure"] is None
    assert b["result"]["run_id"] == audit_run and b["result"]["n_valid"] == summ["n_valid"]


def test_artifact_children_kinds_beyond_listing_cap(env, server):
    """S8：产物详情按类型统计全部子产物（不受 children_info 50 条限制）；同一子产物以多个角色引用时只计一次。"""
    run = env.svc("platform").run(fixture_a())["result"]
    rid = run["run_id"]
    parent = run["outputs"]["score.evaluation"]
    before = _json(server, f"/api/artifacts/{parent}")
    assert sum(before["children_kinds"].values()) == before["children_distinct"] == before["children_total"]
    for i in range(55):
        env.store.put_artifact(kind="Note", payload={"i": i}, run_id=rid, attempt=1, node=f"n{i}", output_name="note",
                               evidence_kind="fixture", provenance={}, parents={"src": parent}, emit_event=False)
    env.store.put_artifact(kind="HoldoutReport", payload={"dup": 1}, run_id=rid, attempt=1, node="dup",
                           output_name="holdout_report", evidence_kind="fixture", provenance={},
                           parents={"twin_base": parent, "twin_candidate": parent}, emit_event=False)
    a = _json(server, f"/api/artifacts/{parent}")
    assert len(a["children_info"]) == 50
    assert a["children_kinds"]["Note"] == 55
    assert a["children_kinds"]["HoldoutReport"] == before["children_kinds"].get("HoldoutReport", 0) + 1
    assert a["children_total"] == before["children_total"] + 57, "血缘边数：重复角色计两次（原有字段不变）"
    assert a["children_distinct"] == before["children_distinct"] + 56 == sum(a["children_kinds"].values())


def test_run_evaluations_carry_thresholds_of_their_task_version(env, server):
    """S9：运行详情的每条可见评测带所依据任务版本的阈值；任务开新版本后旧评测仍显示原版本阈值；
    报告文件缺失的公开评测按评测索引的版本带阈值；封存评测只给身份字段。"""
    plat = env.svc("platform")
    run = plat.run(fixture_a())["result"]
    rid = run["run_id"]
    v1 = _json(server, "/api/tasks/T0")["thresholds"]
    assert v1
    by = {e["node"]: e for e in _json(server, f"/api/runs/{rid}")["evaluations"]}
    assert by["score"]["thresholds"] == by["evaluate"]["thresholds"] == v1
    assert by["score"]["thresholds_version"] == by["evaluate"]["thresholds_version"] == 1
    plat.propose_task_version("T0", {"thresholds": [{"metric": "lag_ms", "op": "<", "value": 25.0, "unit": "ms"}]})
    assert _json(server, "/api/tasks/T0")["version"] == 2
    by = {e["node"]: e for e in _json(server, f"/api/runs/{rid}")["evaluations"]}
    assert by["score"]["thresholds"] == v1 and by["score"]["thresholds_version"] == 1, "评测按其所用版本的阈值判定"
    p = env.store.cas.path_for(env.store.artifact(run["outputs"]["score.evaluation"])["sha256"])
    p.rename(p.with_name(p.name + ".moved"))
    sealed = env.store.put_artifact(kind="EvaluationReport", payload=_eval_report() | {"marker": "SEALED-9"},
                                    run_id=rid, attempt=1, node="sealed_eval", output_name="evaluation",
                                    evidence_kind="sim", provenance={}, visibility="auditor",
                                    emit_event=False)["artifact_id"]
    env.store.put_evaluation({"eval_id": sealed, "run_id": rid, "node": "sealed_eval", "task_id": "T0",
                              "task_version": 1, "task_status": "draft", "domain": "source", "split": "dev",
                              "controller": "c", "twin": "", "n_valid": 1, "n_success": 1, "success_rate": 1.0,
                              "metrics_json": {}, "evidence_kind": "sim", "report_artifact": sealed,
                              "created_at": "2026-12-06T00:00:00Z"})
    by = {e["node"]: e for e in _json(server, f"/api/runs/{rid}")["evaluations"]}
    assert by["score"]["unavailable"] is True and by["score"]["thresholds"] == v1
    assert by["sealed_eval"] == {"eval_id": sealed, "node": "sealed_eval", "task_id": "T0", "domain": "source",
                                 "sealed": True}


def test_run_evaluations_carry_scoring_window_of_their_task_version(env, server):
    """运行详情的评测同时带所依据任务版本的计分时段（叠加回放在误差图上标出“起计分”）；任务开新版本改了计分时段后，
    旧评测仍给原版本的时段。"""
    plat = env.svc("platform")
    rid = plat.run(fixture_a())["result"]["run_id"]
    w1 = _json(server, "/api/tasks/T0")["scoring_window_s"]
    assert w1 and len(w1) == 2
    by = {e["node"]: e for e in _json(server, f"/api/runs/{rid}")["evaluations"]}
    assert by["evaluate"]["scoring_window_s"] == w1 and by["score"]["scoring_window_s"] == w1
    plat.propose_task_version("T0", {"scoring_window_s": [1.0, w1[1]]})
    assert _json(server, "/api/tasks/T0")["scoring_window_s"] == [1.0, w1[1]]
    by = {e["node"]: e for e in _json(server, f"/api/runs/{rid}")["evaluations"]}
    assert by["evaluate"]["scoring_window_s"] == w1, "按评测所用的任务版本，不按当前版本"


def test_runs_list_carries_template_and_target(env, server):
    """运行列表项带模型模板与目标环境（页面按它们判断“同样设置”）：取规格 tags / conditions，没有时从节点推断；
    推断不出（或不唯一）时为 None。"""
    plat = env.svc("platform")
    ra = plat.run(fixture_a())["result"]["run_id"]
    rb = plat.run(fixture_b(control_eval=False))["result"]["run_id"]
    by = {r["run_id"]: r for r in _json(server, "/api/runs?limit=50")["runs"]}
    spec_b = env.store.run(rb)["spec"]
    want_b = (spec_b.get("tags") or {}).get("target") or (spec_b.get("conditions") or {}).get("target")
    assert by[rb]["target"] == want_b and want_b and "/" in want_b
    assert by[rb]["template"] and by[ra]["template"], "两条管线都登记了模型模板"
    assert by[ra]["target"] is None or "/" in by[ra]["target"]
    from cyberstudio.server import Api
    scope = Api._run_scope
    assert scope({}) == {"template": None, "target": None}
    nodes = [{"id": "a", "config": {"domain": "source", "target": "source"}, "inputs": {"twin": "ref:twin/finger-v1@3"}},
             {"id": "b", "config": {"target": "hidden/h1"}}, {"id": "c", "config": {"domain": "hidden", "target": "hidden/h1"}}]
    assert scope({"nodes": nodes}) == {"template": "finger-v1", "target": "hidden/h1"}, "从节点推断"
    nodes.append({"id": "d", "config": {"target": "mock/proto"}, "inputs": {"twin": "ref:twin/other"}})
    assert scope({"nodes": nodes}) == {"template": None, "target": None}, "不唯一时不猜"
    assert scope({"nodes": nodes, "tags": {"template": "t", "target": "hidden/x"}}) == {"template": "t", "target": "hidden/x"}


def test_headline_rounds_code_versions_and_episode_stats(env, server):
    """评审后补充：同设置的全部轮次（最新在前）带评测代码版本序号；评测带逐回合离散度；合成模板的运行算自检。"""
    plat = env.svc("platform")
    runs = []
    for i, code in enumerate(("c0de1", "c0de2", "c0de3")):
        rid = plat.run(fixture_b(control_eval=False))["result"]["run_id"]
        _put_eval(env, rid, "eval_nominal", n_success=14 - 4 * i, lag=12.0 + 4 * i, rmse=0.0142, code=code)
        _put_eval(env, rid, "eval_fit", n_success=15, lag=4.0, rmse=0.0051, code=code)
        runs.append(rid)
    h = _json(server, "/api/summary")["headline"]
    assert [r["run_id"] for r in h["rounds"]] == runs[::-1], "全部轮次、最新在前"
    # 科研中心“对 B 线的影响”取同一次运行的校准：探测次数、模板与目标环境与首页主结果一致
    assert h["fit"] and _json(server, "/api/research")["b_latest_fit"] == {
        "run_id": h["run_id"], "probes": h["fit"]["probes"], "template": h["fit"]["template"],
        "target": h["target"]["target_id"]}
    assert [r["code_version"] for r in h["rounds"]] == [3, 2, 1], "评测代码按首次出现编号"
    assert h["previous"]["run_id"] == runs[1] and "controllers" in h
    st = h["before"]["episode_stats"]
    assert st is None or st["rmse_rad"]["n"] >= 1          # 夹具报告的回合没有逐回合指标时为 None
    lab = _json(server, "/api/lab/T0")
    assert {p["run_id"]: p["after"]["code_version"] for p in lab["pairs"]} == dict(zip(runs, (1, 2, 3)))
    s = _json(server, "/api/summary")
    assert all(a["run"]["self_test"] for a in s["activity"] if a["kind"] == "run"), "fixture 模板的运行都算软件自检"


def test_episode_stats_from_report_episodes(env, server):
    """评测带逐回合离散度（n、均值、样本标准差、最小、最大），页面据此标出波动范围。"""
    plat = env.svc("platform")
    rid = plat.run(fixture_b(control_eval=False))["result"]["run_id"]
    rep = _eval_report() | {"domain": "hidden/finger-h1", "n_valid": 3, "n_success": 2, "success_rate": 2 / 3,
                            "episodes": [{"pair_key": f"s1-e0{i}", "seed": 1, "episode": i, "result": "success",
                                          "terminal_reason": "goal_reached",
                                          "metrics": {"rmse_rad": 0.01 * i, "lag_ms": 10.0 * i, "max_err_rad": 0.02}}
                                         for i in (1, 2, 3)]}
    aid = env.store.put_artifact(kind="EvaluationReport", payload=rep, run_id=rid, attempt=1, node="eval_fit",
                                 output_name="evaluation", evidence_kind="sim",
                                 provenance={"fixture_lineage": False, "code_digest": "abc", "algorithm": "builtin.bench.evaluate@1.0.0"},
                                 emit_event=False)["artifact_id"]
    env.store.put_evaluation({"eval_id": aid, "run_id": rid, "node": "eval_fit", "task_id": "T0", "task_version": 1,
                              "task_status": "draft", "domain": "hidden/finger-h1", "split": "dev", "controller": "c",
                              "twin": "", "n_valid": 3, "n_success": 2, "success_rate": 2 / 3,
                              "metrics_json": {"mean_rmse_rad": 0.02, "mean_lag_ms": 20.0}, "evidence_kind": "sim",
                              "report_artifact": aid, "created_at": "2026-12-06T00:00:00Z"})
    ev = next(e for e in _json(server, "/api/evolution")["control"] if e["report"] == aid)
    lag = ev["episode_stats"]["lag_ms"]
    assert lag["n"] == 3 and lag["mean"] == 20.0 and lag["min"] == 10.0 and lag["max"] == 30.0 and abs(lag["std"] - 10.0) < 1e-9
    # 运行详情用同一算法；基础设施失败的回合不计入离散度（与报告均值同口径），但计入终止原因
    infra = dict(rep, episodes=rep["episodes"] + [{"pair_key": "s1-e04", "seed": 1, "episode": 4, "result": "infra_failure",
                                                   "terminal_reason": "infra_error", "metrics": {"lag_ms": 999.0}}])
    aid2 = env.store.put_artifact(kind="EvaluationReport", payload=infra, run_id=rid, attempt=1, node="eval_infra",
                                  output_name="evaluation", evidence_kind="sim",
                                  provenance={"fixture_lineage": False, "code_digest": "abc",
                                              "algorithm": "builtin.bench.evaluate@1.0.0"}, emit_event=False)["artifact_id"]
    env.store.put_evaluation({"eval_id": aid2, "run_id": rid, "node": "eval_infra", "task_id": "T0", "task_version": 1,
                              "task_status": "draft", "domain": "hidden/finger-h1", "split": "dev", "controller": "c",
                              "twin": "", "n_valid": 3, "n_success": 2, "success_rate": 2 / 3,
                              "metrics_json": {"mean_rmse_rad": 0.02, "mean_lag_ms": 20.0}, "evidence_kind": "sim",
                              "report_artifact": aid2, "created_at": "2026-12-06T00:00:00Z"})
    ev2 = next(e for e in _json(server, "/api/evolution")["control"] if e["report"] == aid2)
    assert ev2["episode_stats"] == ev["episode_stats"]
    assert ev2["terminal_counts"] == {"goal_reached": 3, "infra_error": 1}
    by = {e["artifact_id"]: e for e in _json(server, f"/api/runs/{rid}")["evaluations"] if e.get("artifact_id")}
    assert by[aid]["episode_stats"] == by[aid2]["episode_stats"] == ev["episode_stats"]
    assert by[aid]["code_version"] == by[aid2]["code_version"] == ev["code_version"] == 1


# ---------------------------------------------------------------- 页面修复后补充的接口字段（运行详情 / 研发管线 / 性能演进）

def _controller_of(env, aid):
    """按产物 JSON 直接取控制器的关键参数（期望值）。"""
    pkg = env.store.read_json(aid)
    prm, tr = pkg.get("params") or {}, pkg.get("trained_on") or {}
    return {"kind": pkg["kind"], "controller_id": pkg["controller_id"], "lead_s": prm.get("lead_s"),
            "gain": prm.get("gain"), "ki": prm.get("ki"), "twin_label": tr.get("twin_label")}


def test_run_detail_and_pipeline_view_eval_versions_stats_and_controllers(env, server):
    """运行详情的每条可见评测带评测代码版本与逐回合离散度（与 _eval_brief 同一算法；报告文件缺失时版本照给、离散度为 None，
    封存评测仍只给身份字段）；研发管线视图的评测另带终止原因计数，产出控制器的步骤带控制器类型与关键参数（读不到为 None）。"""
    plat = env.svc("platform")
    ra = plat.run(fixture_a())["result"]
    rb = plat.run(fixture_b())["result"]
    assert ra["status"] == rb["status"] == "succeeded", (ra.get("failure"), rb.get("failure"))
    rid = rb["run_id"]
    _put_eval(env, rid, "eval_extra", n_success=15, lag=4.0, rmse=0.005, code="c0de-new")      # 新一版评测代码
    sealed = env.store.put_artifact(kind="EvaluationReport", payload=_eval_report() | {"marker": "SEALED-PV-5"},
                                    run_id=rid, attempt=1, node="sealed_eval", output_name="evaluation",
                                    evidence_kind="sim", visibility="auditor", emit_event=False,
                                    provenance={"algorithm": "builtin.bench.evaluate@1.0.0",
                                                "code_digest": "c0de-sealed"})["artifact_id"]
    env.store.put_evaluation({"eval_id": sealed, "run_id": rid, "node": "sealed_eval", "task_id": "T0",
                              "task_version": 1, "task_status": "draft", "domain": "hidden/fixture-h1", "split": "dev",
                              "controller": "c", "twin": "", "n_valid": 1, "n_success": 1, "success_rate": 1.0,
                              "metrics_json": {}, "evidence_kind": "sim", "report_artifact": sealed,
                              "created_at": "2026-12-06T00:00:00Z"})
    brief = {c["report"]: c for c in _json(server, "/api/evolution")["control"]}

    # 1. 运行详情：与 _eval_brief 同一算法（评测代码按算法、按代码摘要首次出现的先后编号）
    by = {e["node"]: e for e in _json(server, f"/api/runs/{rid}")["evaluations"]}
    for node in ("eval_nominal", "eval_fit", "eval_extra"):
        b = brief[by[node]["artifact_id"]]
        assert (by[node]["code_version"], by[node]["episode_stats"]) == (b["code_version"], b["episode_stats"]), node
    assert by["eval_nominal"]["code_version"] == by["eval_fit"]["code_version"] == 1
    assert by["eval_extra"]["code_version"] == 2 and by["eval_extra"]["episode_stats"] is None, "回合没有逐回合指标"
    rep = env.store.read_json(rb["outputs"]["eval_fit.evaluation"])
    rm = [ep["metrics"]["rmse_rad"] for ep in rep["episodes"]]
    st = by["eval_fit"]["episode_stats"]["rmse_rad"]
    assert st["n"] == len(rm) > 0 and st["mean"] == pytest.approx(sum(rm) / len(rm), abs=1e-6)
    assert (st["min"], st["max"]) == (pytest.approx(min(rm), abs=1e-6), pytest.approx(max(rm), abs=1e-6))
    assert by["sealed_eval"] == {"eval_id": sealed, "node": "sealed_eval", "task_id": "T0",
                                 "domain": "hidden/fixture-h1", "sealed": True}
    da = {e["node"]: e for e in _json(server, f"/api/runs/{ra['run_id']}")["evaluations"]}
    assert {k: e["code_version"] for k, e in da.items()} == {"score": 1, "evaluate": 1}, "各算法分别编号"
    assert da["evaluate"]["episode_stats"] == brief[da["evaluate"]["artifact_id"]]["episode_stats"]

    # 4. 研发管线视图：评测带离散度、终止原因计数与评测代码版本（同 _eval_brief）；控制器步骤带控制器参数
    pv = _json(server, "/api/pipeline-view")
    assert pv["B"]["run"]["run_id"] == rid and pv["A"]["run"]["run_id"] == ra["run_id"]
    keys = ("episode_stats", "terminal_counts", "code_version")
    pe = {e["node"]: e for e in pv["B"]["evaluations"]}
    for node in ("eval_nominal", "eval_fit", "eval_extra"):
        b = brief[by[node]["artifact_id"]]
        assert {k: pe[node][k] for k in keys} == {k: b[k] for k in keys}, node
    assert sum(pe["eval_fit"]["terminal_counts"].values()) == len(rep["episodes"])
    assert pe["eval_extra"]["terminal_counts"] == {"goal_reached": 1}
    # 产出公开报告的步骤带代码版本（与评测记录同一编号）与“是否当前登记的代码”；其余步骤为 None
    nb = {n["id"]: n for n in pv["B"]["nodes"]}
    for node in ("eval_nominal", "eval_fit"):
        assert nb[node]["code_version"] == by[node]["code_version"] == 1, node
        assert nb[node]["code_current"] is True, "演示运行刚用当前登记的评测代码跑过"
    hold = env.store.artifact(rb["outputs"]["holdout.holdout_report"])
    want = 1 if hold["visibility"] == "public" else None
    assert nb["holdout"]["code_version"] == want and (want is None or nb["holdout"]["code_current"] is True)
    assert all(nb[k]["code_version"] is None and nb[k]["code_current"] is None for k in ("probes", "fit", "ctrl_fit")), \
        "不产出报告的步骤不给版本"
    na = {n["id"]: n for n in pv["A"]["nodes"]}
    assert na["evaluate"]["code_version"] == 1 and na["score"]["code_version"] == 1
    assert pe["sealed_eval"]["sealed"] is True and all(pe["sealed_eval"][k] is None for k in keys)
    assert "SEALED-PV-5" not in json.dumps(pv) and "c0de-sealed" not in json.dumps(pv)
    nodes = {n["id"]: n for n in pv["B"]["nodes"]}
    for node in ("ctrl_nominal", "ctrl_fit"):
        assert nodes[node]["controller"] == _controller_of(env, rb["outputs"][f"{node}.controller"]), node
    c0, c1 = nodes["ctrl_nominal"]["controller"], nodes["ctrl_fit"]["controller"]
    assert c1["kind"] == "preview_ff" and isinstance(c1["lead_s"], float) and len(c1["gain"]) == 2
    assert c0["twin_label"].endswith("/nominal") and c1["twin_label"] != c0["twin_label"], "分别在名义模型与校准后模型上整定"
    assert all(n["controller"] is None for k, n in nodes.items() if k not in ("ctrl_nominal", "ctrl_fit"))
    an = {n["id"]: n for n in pv["A"]["nodes"]}
    assert an["train"]["controller"] == _controller_of(env, ra["outputs"]["train.controller"])
    assert all(n["controller"] is None for k, n in an.items() if k != "train")

    # 报告 / 控制器文件缺失：评测版本照给（取自产物索引），离散度与终止原因计数为 None；该步骤的 controller 为 None
    want_nominal = _controller_of(env, rb["outputs"]["ctrl_nominal.controller"])
    for aid in (rb["outputs"]["eval_fit.evaluation"], rb["outputs"]["ctrl_fit.controller"]):
        p = env.store.cas.path_for(env.store.artifact(aid)["sha256"])
        p.rename(p.with_name(p.name + ".moved"))
    row = next(e for e in _json(server, f"/api/runs/{rid}")["evaluations"] if e["node"] == "eval_fit")
    assert row["unavailable"] is True and row["code_version"] == 1 and row["episode_stats"] is None
    pv = _json(server, "/api/pipeline-view")
    pe = {e["node"]: e for e in pv["B"]["evaluations"]}
    assert pe["eval_fit"]["unavailable"] is True and pe["eval_fit"]["code_version"] == 1
    assert pe["eval_fit"]["episode_stats"] is None and pe["eval_fit"]["terminal_counts"] is None
    nodes = {n["id"]: n for n in pv["B"]["nodes"]}
    assert nodes["ctrl_fit"]["controller"] is None and nodes["ctrl_nominal"]["controller"] == want_nominal


def test_evolution_model_code_versions_and_experiment_completion(env, server):
    """性能演进：模型检验带代码版本序号（builtin.sysid.holdout 按代码摘要首次出现的先后编号）；实验摘要带完成时间
    （实验内运行的最晚结束时间，仍有运行未结束时为 None）与实验内留出检验所用代码版本（唯一给整数，不唯一给升序列表，
    没有为 None；只计公开的 builtin.sysid.holdout 报告）。科研中心与总览动态共用同一实验摘要。"""
    hold_algo = "builtin.sysid.holdout@1.0.0"

    def experiment(eid, status="complete"):
        env.store.put_experiment({"experiment_id": eid, "title": eid, "kind": "physics",
                                  "spec_json": {"schema_version": "ExperimentSpec.v1", "title": eid, "hypothesis": "h",
                                                "base": {"nodes": []}, "arms": [], "seeds": [0, 1]},
                                  "spec_sha": eid, "created_at": "2026-12-06T00:00:00.000Z", "created_by": "platform",
                                  "session": "", "status": status, "summary_json": {}, "report_artifact": None})

    def holdout(rid, code, at, algorithm=hold_algo, visibility="public", core=""):
        aid = env.store.put_artifact(kind="HoldoutReport", payload={"rid": rid, "code": code, "algorithm": algorithm},
                                     run_id=rid, attempt=1, node="holdout", output_name="holdout_report",
                                     evidence_kind="sim", visibility=visibility, emit_event=False,
                                     provenance={"algorithm": algorithm, "code_digest": code, "core_build": core},
                                     summary={"base_rmse": 0.02, "candidate_rmse": 0.01, "relative_improvement": 0.5,
                                              "accept": True})["artifact_id"]
        with env.store.tx() as c:      # 固定登记时间，代码版本按首次出现的先后编号
            c.execute("UPDATE artifacts SET created_at=? WHERE artifact_id=?", (at, aid))
        return aid

    t = "2026-12-06T00:{:02d}:00.000Z".format
    experiment("exp-cv-one"), experiment("exp-cv-two"), experiment("exp-cv-busy", status="running")
    _mk_run(env, "run-cv-1a", experiment_id="exp-cv-one", arm="a", seed=0, ended_at=t(10))
    _mk_run(env, "run-cv-1b", experiment_id="exp-cv-one", arm="b", seed=0, ended_at=t(20))
    _mk_run(env, "run-cv-2a", experiment_id="exp-cv-two", arm="a", seed=0, ended_at=t(30))
    _mk_run(env, "run-cv-2b", experiment_id="exp-cv-two", arm="b", seed=0, ended_at=t(40))
    _mk_run(env, "run-cv-3a", experiment_id="exp-cv-busy", arm="a", seed=0, ended_at=t(50))
    _mk_run(env, "run-cv-3b", experiment_id="exp-cv-busy", arm="b", seed=0, status="running")
    h1a, h1b = holdout("run-cv-1a", "hold-one", t(1)), holdout("run-cv-1b", "hold-one", t(2))
    h2a, h2b = holdout("run-cv-2a", "hold-one", t(3)), holdout("run-cv-2b", "hold-two", t(4))
    alt = holdout("run-cv-1b", "hold-alt", t(5), algorithm="research.alt.holdout@0.1.0")   # 其他算法：不计入实验
    sealed = holdout("run-cv-1a", "hold-sealed", t(6), visibility="auditor")             # 封存：不计入、不列出

    ev = _json(server, "/api/evolution")
    ver = {m["artifact_id"]: m["code_version"] for m in ev["model"]}
    assert (ver[h1a], ver[h1b], ver[h2a], ver[h2b]) == (1, 1, 1, 2)
    assert ver[alt] == 1 and sealed not in ver, "其他算法按自己的代码摘要编号；封存报告不列出"
    xs = {x["experiment_id"]: x for x in ev["experiments"]}
    assert xs["exp-cv-one"]["holdout_code_version"] == 1, "封存的与其他算法的留出检验不计入"
    assert xs["exp-cv-two"]["holdout_code_version"] == [1, 2], "不唯一时给升序列表"
    assert xs["exp-cv-busy"]["holdout_code_version"] is None
    assert (xs["exp-cv-one"]["ended_at"], xs["exp-cv-two"]["ended_at"]) == (t(20), t(40))
    assert xs["exp-cv-busy"]["ended_at"] is None and xs["exp-cv-busy"]["phase"] == "running", "仍有运行未结束"
    env.store.update_run("run-cv-3b", status="succeeded", ended_at=t(59))
    xs = {x["experiment_id"]: x for x in _json(server, "/api/evolution")["experiments"]}
    assert xs["exp-cv-busy"]["ended_at"] == t(59) and xs["exp-cv-busy"]["phase"] == "incomplete"
    pick = lambda x: (x["ended_at"], x["holdout_code_version"])  # noqa: E731
    same = {x["experiment_id"]: x for th in _json(server, "/api/research")["threads"] for x in th["experiments"]}
    assert all(pick(same[k]) == pick(xs[k]) for k in xs)
    act = {a["id"]: a["experiment"] for a in _json(server, "/api/summary")["activity"] if a["kind"] == "experiment"}
    assert act and all(pick(act[k]) == pick(xs[k]) for k in act)

    # 科研中心：当前登记的模型检验代码是第几版（编号与上面一致）；当前代码还没产出过检验报告时为 None
    rs = _json(server, "/api/research")
    assert rs["holdout_code"] == {"algorithm": "builtin.sysid.holdout", "current": None}
    assert _json(server, "/api/evolution")["holdout_code"] == rs["holdout_code"]
    cur = registry.load(env.store, "builtin.sysid.holdout")
    holdout("run-cv-2b", cur["code_digest"], t(7), core=cur["core_build"])
    assert _json(server, "/api/research")["holdout_code"]["current"] == 3, "hold-one、hold-two 之后的第 3 版"
    other = holdout("run-cv-2a", cur["code_digest"], t(8), core="别的核心构建")
    versions = {m["artifact_id"]: m["code_version"] for m in _json(server, "/api/evolution")["model"]}
    assert versions[other] == 4, "实现的内容一样、核心构建不同，也是另一版代码"
    ev = _json(server, "/api/evolution")
    assert ev["holdout_code"]["current"] == 3 and ev["eval_code"]["algorithm"] == "builtin.bench.evaluate"
    assert ev["eval_code"]["current"] is None, "当前评测代码还没有产出过公开评测报告"
    assert rs["b_latest_fit"] is None, "没有满足主结果条件的 B 线运行时不给"


def test_a_taken_port_is_said_plainly(env):
    """端口被占用：一句话说清、给出换哪个，不是一串堆栈。"""
    import socket

    from cyberstudio.server import serve
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        with pytest.raises(ValueError, match="已经被占用，换一个：cyber serve --port"):
            serve(home=env.home, port=s.getsockname()[1])
