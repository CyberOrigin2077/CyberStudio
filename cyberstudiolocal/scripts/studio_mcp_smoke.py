"""CPU-only live stdio integration check. No LLM, SSH, network listener or system setup.

From the worktree with installed local providers and the matching private sample:
    .venv/bin/python -B scripts/studio_mcp_smoke.py --package /path/to/Studio_F501
    .venv/bin/python -B scripts/studio_mcp_smoke.py --package /path/to/Studio_F501 --viewer /path/to/renderer --task all --keep

The sample and viewer are read-only. Defaults to renderer files in var/studio-live/renderer.
No default room database or credentials are opened. A unique room under var/tmp is removed on exit unless
--keep is passed. The driver chooses a fixed sequence to exercise real tool calls;
passing this smoke check does not imply an autonomous agent or a physical rollout.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

import numpy as np
from mcp import Client, StdioServerParameters

ROOT = Path(__file__).resolve().parents[1]
VIEWER = ROOT / "var/studio-live/renderer"
SERVE = 'from studio_session.gateway import serve; serve("MCP 自测","smoke")'
REQUIRED = {"studio_open", "studio_status", "studio_step", "studio_decide", "studio_finish",
            "team_view", "team_delegate", "team_report", "memory_search", "skill_read"}


def check(condition, message):
    if not condition:
        raise AssertionError(message)


async def request(client, name, /, *, denied=None, **args):
    response = await client.call_tool(name, args)
    check(len(response.content) == 1 and response.content[0].type == "text", f"{name} 回执格式不正确")
    payload = json.loads(response.content[0].text)
    if denied:
        expected = (denied,) if isinstance(denied, str) else denied
        check(response.is_error and any(term in payload.get("message", "") for term in expected),
              f"{name} 应拒绝并提到 {denied}，实际 {str(payload)[:300]}")
        return payload["message"]
    check(not response.is_error, f"{name} 失败 {str(payload)[:700]}")
    return payload


async def drive(room, task):
    # Only the room is inherited. Avoid the user's token, workspace, MCP or shell configuration.
    child = {k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL", "SYSTEMROOT") if k in os.environ}
    child.update(CYBERSTUDIO_ROOM=str(room), PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=str(ROOT / "src"),
                 TMPDIR=str(room / "tmp"), CUDA_VISIBLE_DEVICES="", OPENBLAS_NUM_THREADS="1")
    params = StdioServerParameters(command=sys.executable, args=["-B", "-c", SERVE], env=child, cwd=ROOT)
    rejected = {}
    async with Client(params) as client:
        advertised = {t.name: t.input_schema for t in (await client.list_tools()).tools}
        names = set(advertised)
        check("review_verdict" in advertised["team_report"]["properties"], "工作台未公开审核结论字段")
        check(REQUIRED <= names and not names.intersection({"run_submit", "asset_register"}), "受控工具边界错误")
        p = await request(client, "studio_open", scope="kinematic", goal="用提供的机器人参考复查并训练一份可回读的运动学候选。", task=task)
        pid, lead = p["project_id"], p["lead_instance_id"]
        skill = await request(client, "skill_read", name="team-protocol")
        check("team_report" in skill["content"] and not skill["truncated"], "团队协议未完整加载")
        key = "01_ignite" if task == "all" else task
        cards = await request(client, "memory_search", task=key, robot="Apollo", scene="F501", layer="case")
        check(cards and key in cards[0]["applies_to"]["tasks"], "规范任务 ID 没有命中对应案例")
        iid = cards[0]["item_id"]
        full = await request(client, "memory_search", item_id=iid)
        check(full["lesson_sha256"] == cards[0]["lesson_sha256"], "摘要和经验全文不匹配")

        async def delegate(role, objective, budget=1, based_on=None):
            doc = dict(role=role, objective=objective, why="独立核对本项目的 CPU 证据", budget={"runs": budget},
                       based_on=based_on or [], lessons_considered=[iid])
            res = await request(client, "team_delegate", project_id=pid, from_instance=lead, delegation=doc)
            did = res["delegation_id"]
            brief = await request(client, "team_view", delegation_id=did)
            check(brief["project_id"] == pid and brief["role"]["role"] == role, "委派角色或项目不符")
            return did

        async def step(did, action, **options):
            res = await request(client, "studio_step", delegation_id=did, action=action,
                                reason="对照相同场景、参考与原始事件规格", **options)
            check(res["project_id"] == pid and res["run_id"] and res["task_success"] is None, "证据归属或范围错误")
            return res

        did = await delegate("physics-diag", "定位原始参考上的异常")
        await request(client, "skill_read", name="physical-diagnosis")
        diag = await step(did, "diagnose")
        rejected["budget"] = await request(client, "studio_step", denied="预算", delegation_id=did,
                                           action="diagnose", reason="检查委派次数上限")
        rep = await request(client, "team_report", delegation_id=did, report=dict(
            status="done", work_done="记录原始事件诊断", hand_back="cyber-scribe",
            evidence={"runs": [diag["run_id"]]}, lessons_used=[{"item_id": iid, "verdict": "considered"}]))
        rid = rep["report_id"]
        rejected["unresolved"] = await request(client, "studio_finish", denied="hand_back", project_id=pid,
                                               conclusion="测试未处理交回")
        rejected["unrelated_delegation"] = await request(client, "studio_decide", denied="接手",
            project_id=pid, report_id=rid, decision="accept", reason="测试错误接手人", next_delegation_id=did)
        author = await delegate("cyber-scribe", "生成与复核局部候选", based_on=[rid])
        await request(client, "studio_decide", project_id=pid, report_id=rid, decision="accept",
                      reason="检查参考候选能否在窗口内改善几何事件", next_delegation_id=author)
        rejected["pending_acceptance"] = await request(client, "studio_finish", denied="接手",
                                                       project_id=pid, conclusion="缺少接手人回报",
                                                       training_run=diag["run_id"], inspection_run=diag["run_id"])
        rejected["duplicate_decision"] = await request(client, "studio_decide", denied="已处理", project_id=pid,
                                                       report_id=rid, decision="reject", reason="重复处置测试")
        await request(client, "skill_read", name="reference-repair-and-regression")
        edited = await step(author, "repair")
        check(edited["result"]["accepted"] and edited["result"]["changed_frames"] > 0, "基准样例未生成可训练的局部候选")
        ref = edited["outputs"]["reference"]
        handoff = await request(client, "team_report", delegation_id=author, report=dict(
            status="done", work_done="已产生候选，新参考仅供运动学训练", hand_back="cyber-mimic",
            evidence={"runs": [edited["run_id"]], "artifacts": [ref]}))
        trainer = await delegate("cyber-mimic", "使用局部候选训练并导出权重", based_on=[handoff["report_id"]])
        await request(client, "studio_decide", project_id=pid, report_id=handoff["report_id"], decision="accept",
                      next_delegation_id=trainer, reason="参考满足局部回归条件")
        await request(client, "skill_read", name="training-handoff")
        fit = await step(trainer, "train", reference_id=ref, method="event", epochs=40)
        weights, poses = fit["outputs"]["policy"], fit["outputs"]["poses"]
        trained = await request(client, "team_report", delegation_id=trainer, report=dict(
            status="done", work_done="训练并交付运动学策略与姿态", evidence={"runs": [fit["run_id"]]}))

    # Reconnecting must not depend on the first client's chat or active-project state.
    async with Client(params) as client:
        resumed = await request(client, "studio_status", project_id=pid)
        check(resumed["session"] == p["session"] and not resumed["unresolved"], "跨会话未能读回项目")
        evaluator = await delegate("physics-eval", "回读本次权重，对比预测与参考", based_on=[trained["report_id"]])
        rejected["poses"] = await request(client, "studio_step", denied="快照", delegation_id=evaluator,
                                          action="inspect", policy_id=weights, poses_id=ref, reason="检查快照血缘")
        verification = await step(evaluator, "inspect", policy_id=weights, poses_id=poses)
        check(verification["result"]["roundtrip"] <= 1e-4, "权重回读与保存姿态不一致")
        proof = [fit["run_id"], verification["run_id"]]
        finish = dict(project_id=pid, conclusion="已回读运动学权重。物体跟随参考，物理任务尚未验收。",
                      training_run=proof[0], inspection_run=proof[1])
        rejected["review_by_executor"] = await request(client, "team_report", denied="audit",
            delegation_id=evaluator, review_verdict="accept_kinematics",
            report=dict(status="done", work_done="复验执行者不能兼任审批", evidence={"runs": proof}))
        review = await request(client, "team_report", delegation_id=evaluator, report=dict(
            status="done", work_done="回读检查完成", evidence={"runs": [proof[1]]}))
        rejected["no_audit"] = await request(client, "studio_finish", denied=("audit", "审核"), **finish)
        other = await request(client, "studio_open", scope="kinematic", goal="验证项目隔离", task=task)
        rejected["project"] = await request(client, "studio_step", denied="本项目",
            delegation_id=other["root_delegation_id"], action="inspect", policy_id=weights, reason="尝试使用另一项目策略")
        rejected["foreign_evidence"] = await request(client, "team_report", denied=("不属于本次研究", "本项目"),
            delegation_id=other["root_delegation_id"], report=dict(status="done", work_done="隔离测试", evidence={"runs": proof}))
        for field, foreign_id in (("artifacts", weights), ("reports", review["report_id"])):
            rejected["foreign_"+field] = await request(client, "team_report", denied=("本项目", "不属于本次研究"),
                delegation_id=other["root_delegation_id"],
                report=dict(status="done", work_done="跨项目证据隔离", evidence={field: [foreign_id]}))
        # Two other dispositions must record a reason without inventing a follow-up task.
        for disposition in ("defer", "reject"):
            item = await request(client, "team_delegate", project_id=other["project_id"],
                                 from_instance=other["lead_instance_id"], delegation=dict(
                                     role="physics-diag", objective="检查本项目是否已有可用材料", why="处置回报测试",
                                     budget={"runs": 0}))
            advice = await request(client, "team_report", delegation_id=item["delegation_id"], report=dict(
                status="blocked", work_done="测试未给计算预算，不产生运行", hand_back="cyber-data"))
            decision = await request(client, "studio_decide", project_id=other["project_id"],
                                     report_id=advice["report_id"], decision=disposition,
                                     reason="本次只做项目隔离测试，保留未执行状态")
            check(decision["decision"] == disposition and not decision["delegation"], "暂缓和拒绝不能虚构后续委派")
        await request(client, "team_report", delegation_id=other["root_delegation_id"], report=dict(
            status="blocked", work_done="项目隔离已验证，没有候选需要导出"))
        stopped = await request(client, "studio_finish", project_id=other["project_id"], conclusion="隔离验证，无可导出策略")
        check(stopped["status"] == "stopped" and not stopped["policy"], "无训练时不应产出策略")
        audit = await delegate("audit", "审核本轮权重和复验血缘", budget=1, based_on=[review["report_id"]])
        rejected["audit_training"] = await request(client, "studio_step", denied=("audit", "审核"), delegation_id=audit,
                                                    action="train", reason="检查审核角色不可自行训练")
        await request(client, "skill_read", name="audit-checklist")
        signed = await request(client, "team_report", delegation_id=audit, review_verdict="accept_kinematics", report=dict(
            status="done", work_done="自动测试仅核对运行对应和回读数值，不作独立物理评测", evidence={"runs": proof}))
        rejected["missing_root_report"] = await request(client, "studio_finish", denied="root_delegation_id", **finish)
        await request(client, "team_report", delegation_id=p["root_delegation_id"], report=dict(
            status="done", work_done="协议回读核对完成，未请求物理验收", evidence={"runs": proof, "reports": [signed["report_id"]]}))
        result = await request(client, "studio_finish", **finish)
        check(result["status"] == "done" and result["policy"] == weights and result["task_success"] is None,
              "未生成指定的运动学产物")
        saved = await request(client, "memory_search", item_id=result["memory_id"])
        check(saved["item_id"] == result["memory_id"], "结案记录无法回读")
    folder = room / "sessions" / p["session"]
    sha = hashlib.sha256((folder / "policy.npz").read_bytes()).hexdigest()
    check(sha == result["sha256"] == fit["result"]["sha256"], "导出摘要与训练回执不一致")
    # Also verify the exported NPZ independently of the server's summary.
    from f501_lab.learner import predict
    with np.load(folder / "poses.npz", allow_pickle=False) as data:
        replay = predict(folder / "policy.npz", data["frames"])
        check(np.isfinite(replay).all() and np.allclose(replay, data["qpos"][-1], rtol=0, atol=1e-5),
              "导出的权重无法复现末轮快照")
    return dict(project_id=pid, session=p["session"], task=task, lesson_id=full["lesson"]["lesson_id"],
                calls=[x["run_id"] for x in (diag, edited, fit, verification)], audit=signed["report_id"],
                policy_id=weights, policy_sha256=sha, memory_id=result["memory_id"], task_success=None,
                changed_frames=edited["result"]["changed_frames"], roundtrip=verification["result"]["roundtrip"],
                holdout_deg=fit["result"]["final"]["holdout_deg"], denied=list(rejected), autonomous=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", required=True, type=Path)
    parser.add_argument("--viewer", type=Path, default=VIEWER,
                        help="只读三维资源目录，需含 scene.json、scene.bin，默认 var/studio-live/renderer")
    parser.add_argument("--task", choices=("01_ignite", "02_chair", "all"), default="02_chair")
    parser.add_argument("--keep", action="store_true", help="保留独立试验目录，包含私有素材和实验库")
    args = parser.parse_args(argv)
    viewer = args.viewer.expanduser().resolve()
    if not all((viewer / name).is_file() for name in ("scene.json", "scene.bin")):
        parser.error("未找到三维资源，请用 --viewer 指定同时包含 scene.json 和 scene.bin 的目录")
    root = ROOT / "var" / "tmp"
    root.mkdir(parents=True, exist_ok=True)
    temp = (contextlib.nullcontext(tempfile.mkdtemp(prefix="studio-smoke-", dir=root)) if args.keep
            else tempfile.TemporaryDirectory(prefix="studio-smoke-", dir=root))
    with temp as folder:
        room = Path(folder).resolve()
        os.environ["CYBERSTUDIO_ROOM"] = str(room)
        os.environ["CUDA_VISIBLE_DEVICES"] = ""
        for key in ("CYBER_ROLES_PATH", "CYBER_SKILLS_PATH", "CYBER_STRICT_TOKENS"):
            os.environ.pop(key, None)
        from studio_session import env
        check(env.home() == room, "未隔离实验库")
        env.setup(args.package.expanduser().resolve(), viewer, 4349)
        check(Path(env.settings()["viewer"]).resolve() == room / "renderer", "回放目录未隔离")
        for name in ("scene.json", "scene.bin"):
            check(env.sha(room / "renderer" / name) == env.sha(viewer / name), f"三维资源摘要不一致 {name}")
        result = asyncio.run(drive(room, args.task))
        if args.keep:
            result["room"] = str(room)
        print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
