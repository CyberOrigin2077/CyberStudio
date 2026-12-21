"""管线 A（人类经验 → 机器人技能）的算子。

数据、重定向与 Mimic 训练目前是 fixture/mock 实现，仅用于验证接口与数据流；
执行与评分在所选 Twin 后端上真实运行（finger-v1 → MuJoCo 仿真证据）。
真实 R/M 团队的算法通过 AlgorithmManifest 登记后替换对应节点（Python 入口或子进程适配器）。
"""
from __future__ import annotations

import numpy as np
from scipy.optimize import least_squares

from cyberstudio.bench import aggregate
from cyberstudio.ids import digest, utcnow
from cyberstudio.ops.common import OpContext, OpFailure
from cyberstudio.physics import SensorModel, get_template
from cyberstudio.physics.controllers import compatibility, package

from ..bench import run_t0_episode, score_t0, t0_reference
from ..physics.render import render_frames


# ---------------------------------------------------------------- data (fixture)

def human_episode(ctx: OpContext) -> None:
    c = ctx.config
    rng = np.random.default_rng([ctx.seed, int(c["episode_seed"])])
    T = float(c["duration_s"])
    t30 = np.arange(int(T * 30)) / 30.0
    cyc = float(c["curl_cycles"])
    phase = 0.5 * (1 - np.cos(2 * np.pi * cyc * t30 / T))
    mcp = 0.25 + 0.75 * phase + rng.normal(0, 0.01, t30.size)
    pip = 0.30 + 0.95 * phase ** 1.2 + rng.normal(0, 0.012, t30.size)
    dip = 0.66 * pip + rng.normal(0, 0.01, t30.size)
    pose = np.stack([mcp, pip, dip], 1)
    gap = (t30 > 2.10) & (t30 < 2.25)          # 模拟遮挡导致的手部姿态缺帧
    pose[gap] = np.nan
    t100 = np.arange(int(T * 100)) / 100.0
    curl100 = np.interp(t100, t30, phase)
    press = np.clip((curl100 - 0.65) / 0.25, 0, 1)
    tactile = np.zeros((t100.size, 22))
    missing = list(range(int(c["tactile_available"]), 22))
    for ch in range(22):
        if ch in missing:
            tactile[:, ch] = np.nan
        else:
            tactile[:, ch] = press * rng.uniform(0.6, 1.0) + rng.normal(0, 0.02, t100.size) + 0.03 * (ch % 3)
    ep = {"schema_version": "HumanEpisode.v1", "dataset_version": "fixture-ego-0.1",
          "episode_id": f"fixture-ep-{int(c['episode_seed']):03d}", "coordinate_frame": "hand-local (joint angles)",
          "calibration_version": "fixture-cal-0", "source": "fixture",
          "tracks": [{"name": "hand_pose", "modality": "hand_pose", "rate_hz": 30, "units": "rad",
                      "channels": ["mcp", "pip", "dip"]},
                     {"name": "tactile", "modality": "tactile", "rate_hz": 100, "units": "normalized",
                      "channels": [f"ch{i:02d}" for i in range(22)], "available": True,
                      "missing_reason": "22 通道布局与标定待数据/触觉团队确认，后半通道标记缺测"}],
          "quality_labels": {"pose_gap_s": [2.10, 2.25], "synthetic": True},
          "valid_intervals": [[0.0, 2.10], [2.25, T]],
          "missing_mask": {"tactile": missing, "hand_pose_frames": np.where(gap)[0].tolist()},
          "data": {"hand_pose": {"t": t30.round(5).tolist(), "values": np.where(np.isnan(pose), None, pose.round(5)).tolist()},
                   "tactile": {"t": t100.round(4).tolist(),
                               "values": np.where(np.isnan(tactile), None, tactile.round(4)).tolist()}},
          "pending": [{"field": "tracks.tactile.channels", "owner": "数据/触觉团队",
                       "question": "双手 22 通道的布局、标定与零点漂移处理"}]}
    ctx.put("episode", "HumanEpisode", ep, evidence_kind="fixture", content_schema="HumanEpisode.v1",
            summary={"episode_id": ep["episode_id"], "duration_s": T, "tactile_missing": len(missing)})


def interaction(ctx: OpContext) -> None:
    ep = ctx.json("episode")
    tac = ep["data"]["tactile"]
    t = np.asarray(tac["t"])
    vals = np.array([[np.nan if v is None else v for v in row] for row in tac["values"]], dtype=float)
    avail = ~np.all(np.isnan(vals), axis=0)
    mean = np.nanmean(vals[:, avail], axis=1)
    on = mean > float(ctx.config["contact_threshold"])
    contacts, phases = [], []
    i = 0
    while i < len(on):
        if on[i]:
            j = i
            while j + 1 < len(on) and on[j + 1]:
                j += 1
            contacts.append({"part": "index_tip", "object_id": "fixture-object", "t0": float(t[i]), "t1": float(t[j]),
                             "confidence": float(avail.mean()), "region": "pad"})
            i = j + 1
        else:
            i += 1
    last = 0.0
    for k, cnt in enumerate(contacts):
        phases.append({"name": f"approach_{k}", "t0": last, "t1": cnt["t0"]})
        phases.append({"name": f"contact_{k}", "t0": cnt["t0"], "t1": cnt["t1"]})
        last = cnt["t1"]
    phases.append({"name": "release", "t0": last, "t1": float(t[-1])})
    spec = {"schema_version": "InteractionSpec.v1", "episode_id": ep["episode_id"], "object_id": "fixture-object",
            "frame": "hand-local", "phases": phases, "contacts": contacts, "confidence": float(avail.mean()),
            "reconstruction_source": "tactile-threshold (fixture)",
            "observation_mask": {"tactile_available_channels": int(avail.sum()), "object_pose": "missing"}}
    ctx.put("interaction", "InteractionSpec", spec, content_schema="InteractionSpec.v1",
            summary={"contacts": len(contacts), "confidence": spec["confidence"]})


def retarget(ctx: OpContext) -> None:
    """Mock 重定向：人手关节角 → 单指 MCP/PIP 参考（重采样、比例映射、平滑、限位裁剪、缺帧插补）。"""
    c = ctx.config
    ep = ctx.json("episode")
    hp = ep["data"]["hand_pose"]
    t = np.asarray(hp["t"])
    v = np.array([[np.nan if x is None else x for x in row] for row in hp["values"]], dtype=float)
    rate = 100.0
    T = float(t[-1])
    tt = np.arange(int(T * rate)) / rate
    out = np.zeros((tt.size, 2))
    gap_frames = 0
    for j in range(2):
        ok = ~np.isnan(v[:, j])
        gap_frames += int((~ok).sum())
        out[:, j] = np.interp(tt, t[ok], v[ok, j])
    out *= float(c["joint_scale"])
    w = float(c["smooth_weight"])
    if w > 0:
        alpha = 1.0 - 0.9 * w                      # 一阶低通：w=0 不平滑，w=1 强平滑
        sm = out.copy()
        for k in range(1, len(sm)):
            sm[k] = alpha * out[k] + (1 - alpha) * sm[k - 1]
        out = sm
    tpl = get_template(c["robot"])
    lim = np.array([tpl.command_limits[a] for a in tpl.actuators])
    clipped = int(np.sum((out < lim[:, 0] + 0.03) | (out > lim[:, 1] - 0.03)))
    out = np.clip(out, lim[:, 0] + 0.03, lim[:, 1] - 0.03)
    vel = np.max(np.abs(np.diff(out, axis=0))) * rate
    chans = [{"name": "joint_pos:mcp", "kind": "joint_pos", "units": "rad", "frame": "joint"},
             {"name": "joint_pos:pip", "kind": "joint_pos", "units": "rad", "frame": "joint"}]
    values = out
    if c.get("include_contact") and ctx.has("interaction"):
        inter = ctx.json("interaction")
        contact = np.zeros((tt.size, 1))
        for cnt in inter["contacts"]:
            contact[(tt >= cnt["t0"]) & (tt <= cnt["t1"])] = 1.0
        chans.append({"name": "contact:index_tip", "kind": "contact", "units": "bool", "frame": "object"})
        values = np.concatenate([out, contact], 1)
    ref = {"schema_version": "RobotReference.v1", "reference_id": f"ref-{ep['episode_id']}-{digest(c)[:8]}",
           "robot_version": c["robot"], "episode_id": ep["episode_id"], "artifact_kind": "reference",
           "dt": 1.0 / rate, "n": int(tt.size), "channels": chans, "values": values.round(6).tolist(),
           "producer": ctx.algo_ref, "split": "human",
           "quality_labels": {"clipped_samples": clipped, "gap_frames_interpolated": gap_frames,
                              "max_velocity_rad_s": float(vel), "smooth_weight": w}}
    ctx.put("reference", "RobotReference", ref, content_schema="RobotReference.v1",
            summary={"reference_id": ref["reference_id"], "n": ref["n"], "channels": [x["name"] for x in chans],
                     "clipped": clipped})


# ---------------------------------------------------------------- physics replay / training / execution

def _twin(ctx: OpContext, name: str = "twin") -> tuple[dict, object]:
    tw = ctx.json(name)
    return tw, get_template(tw["template"])


def _sim_evidence(tpl) -> str:
    return tpl.evidence_kind


def reference_replay(ctx: OpContext) -> None:
    """参考的物理可行性回放：在 Source Twin 上用伺服直接执行，统计跟踪误差、限位与速度。"""
    ref = ctx.json("reference")
    tw, tpl = _twin(ctx)
    jp = [i for i, ch in enumerate(ref["channels"]) if ch["kind"] == "joint_pos"]
    if len(jp) != len(tpl.actuators):
        raise OpFailure("incompatible", "参考的关节通道与机器人执行器不匹配",
                        [{"field": "channels", "expected": list(tpl.actuators),
                          "got": [ref["channels"][i]["name"] for i in jp]}], return_to="retarget")
    vals = np.asarray(ref["values"])[:, jp]
    rj = dict(ref, values=vals.tolist(), channels=[ref["channels"][i] for i in jp])
    servo = package("replay-servo", "1.0.0", "servo", {}, robot=tpl.template_id, owner="platform")
    traj = run_t0_episode(tpl, tw["params"], servo, rj)
    err = np.abs(np.asarray(traj["q_obs"])[:, :2] - vals)
    feasible = bool(err[50:].max() < float(ctx.config["max_err_rad"]))
    report = {"reference_id": ref["reference_id"], "twin": ctx.inputs["twin"], "feasible": feasible,
              "max_err_rad": float(err[50:].max()), "rmse_rad": float(np.sqrt(np.mean(err[50:] ** 2))),
              "worst_t": float(traj["t"][50 + int(np.argmax(err[50:].max(1)))]),
              "note": "伺服直接回放；用于判定参考是否超出执行能力，不代表策略表现"}
    ev = _sim_evidence(tpl)
    ctx.put("replay", "ReplayReport", report, evidence_kind=ev, summary={"feasible": feasible,
                                                                         "max_err_rad": report["max_err_rad"]})
    q, qd, a = np.asarray(traj["q_true"]), np.asarray(traj["qd"]), np.asarray(traj["cmd"])
    state = np.concatenate([q, qd], 1)
    trans = {"state": state[:-1], "action": a[:-1], "next_state": state[1:], "contact": np.zeros((len(q) - 1, 1)),
             "dt": np.full(len(q) - 1, 0.01), "terminated": np.zeros(len(q) - 1, bool),
             "truncated": np.r_[np.zeros(len(q) - 2, bool), True]}
    ctx.put("transitions", "RobotTransition", trans, evidence_kind=ev, media_type="application/x-npz",
            content_schema="RobotTransition.v1", summary={"n": len(q) - 1, "source": "sim_executed"})
    ctx.metric("reference.replay_rmse_rad", report["rmse_rad"], "rad")


TUNE_BOUNDS = {"lead_s": (0.0, 0.08), "gain_mcp": (0.8, 1.3), "gain_pip": (0.8, 1.3), "bias_mcp": (-0.12, 0.12),
               "bias_pip": (-0.12, 0.12), "ki": (0.0, 3.0)}


def _pkg_from_x(x, tpl, trained_on, version):
    k = list(TUNE_BOUNDS)
    p = dict(zip(k, x))
    params = {"lead_s": round(p["lead_s"], 5), "gain": [round(p["gain_mcp"], 5), round(p["gain_pip"], 5)],
              "bias": [round(p["bias_mcp"], 5), round(p["bias_pip"], 5)], "ki": round(p["ki"], 5)}
    return package("t0-preview-ff", version, "preview_ff", params, robot=tpl.template_id, trained_on=trained_on,
                   limits=["只读可部署观测（关节编码器）", "参数在指定 Twin 版本上整定"])


def mimic_train(ctx: OpContext) -> None:
    """Mock Mimic：在 Source Twin 上整定预瞄前馈控制器（真实优化，但不是 SuperMimic/PPO）。"""
    c = ctx.config
    tw, tpl = _twin(ctx)
    refs = [t0_reference("train", s, 0) for s in range(int(c["n_train_refs"]))]
    if ctx.has("reference") and c.get("include_reference", True):
        r = ctx.json("reference")
        jp = [i for i, ch in enumerate(r["channels"]) if ch["kind"] == "joint_pos"]
        refs.append(dict(r, values=np.asarray(r["values"])[:, jp].tolist(),
                         channels=[r["channels"][i] for i in jp]))
    trained_on = {"twin": ctx.inputs.get("twin"), "twin_label": tw.get("label"), "n_refs": len(refs),
                  "split": "train", "template": tpl.template_id}
    if c["kind"] == "servo":
        pkg = package("t0-servo", "1.0.0", "servo", {}, robot=tpl.template_id, trained_on=trained_on)
        ctx.put("controller", "ControllerPackage", pkg, evidence_kind=_sim_evidence(tpl),
                content_schema="ControllerPackage.v1", summary={"kind": "servo"})
        return
    ctx.emit("train.started", {"algorithm": ctx.algo_ref, "n_refs": len(refs), "budget_nfev": c["max_nfev"]})
    ctx.train_calls += 1
    keys = list(TUNE_BOUNDS)
    lo = np.array([TUNE_BOUNDS[k][0] for k in keys])
    hi = np.array([TUNE_BOUNDS[k][1] for k in keys])
    x0 = np.array([0.02, 1.0, 1.0, 0.0, 0.0, 0.5])
    w0, w1 = 50, None
    calls = {"n": 0}

    def resid(x):
        calls["n"] += 1
        if calls["n"] % 10 == 0:
            ctx.check_cancel()
            ctx.progress(min(0.95, calls["n"] / (c["max_nfev"] * 8)), f"整定评估 {calls['n']}")
        pkg = _pkg_from_x(x, tpl, trained_on, "tmp")
        parts = []
        for r in refs:
            tr = run_t0_episode(tpl, tw["params"], pkg, r)
            parts.append((np.asarray(tr["q_obs"])[w0:w1, :2] - np.asarray(r["values"])[w0:w1]).ravel())
        return np.concatenate(parts)

    res = least_squares(resid, x0, bounds=(lo, hi), method="trf", diff_step=1e-2, max_nfev=int(c["max_nfev"]))
    r0 = resid(x0)
    version = "0.1." + digest([ctx.inputs.get("twin"), res.x.round(6).tolist()])[:6]
    pkg = _pkg_from_x(res.x, tpl, trained_on | {"train_rmse_rad": float(np.sqrt(np.mean(res.fun ** 2))),
                                                "init_rmse_rad": float(np.sqrt(np.mean(r0 ** 2))),
                                                "sim_evals": calls["n"]}, version)
    ctx.add_cost("sim_seconds", calls["n"] * len(refs) * 4.5)
    ctx.emit("train.finished", {"train_rmse_rad": pkg["trained_on"]["train_rmse_rad"], "evals": calls["n"]})
    ctx.metric("mimic.train_rmse_rad", pkg["trained_on"]["train_rmse_rad"], "rad")
    ctx.put("controller", "ControllerPackage", pkg, evidence_kind=_sim_evidence(tpl),
            content_schema="ControllerPackage.v1",
            summary={"kind": "preview_ff", "params": pkg["params"], "train_rmse_rad": pkg["trained_on"]["train_rmse_rad"]})


def execute(ctx: OpContext) -> None:
    """冻结策略执行：先做兼容性检查，再在指定域执行，保存轨迹、实际转移与（Source 域）渲染帧。"""
    from cyberstudio import targets
    c = ctx.config
    pkg = ctx.json("controller")
    ref = ctx.json("reference")
    domain = c["domain"]
    tw, tpl = _twin(ctx) if ctx.has("twin") else (None, get_template(pkg["robot"]))
    if domain == "hidden":   # 隐藏域：兼容性与证据按目标自身的模板判定，而不是控制器声明或开发 Twin
        tinfo = ctx.store.target(c["target"])
        if tinfo is None:
            raise OpFailure("unavailable", f"目标 {c['target']} 未登记")
        tpl = get_template(tinfo["template"])
    jp = [i for i, ch in enumerate(ref["channels"]) if ch["kind"] == "joint_pos"]
    ref_channels = [ch["name"] for ch in ref["channels"]]
    # Source 开发仿真可提供特权观测（例如教师策略）；Hidden/Real 只提供真实机器人可观测量
    errs = compatibility(pkg, robot=tpl.template_id, actuators=list(tpl.actuators), rate_hz=1.0 / ref["dt"],
                         reference_channels=ref_channels,
                         available_obs_set="privileged" if domain == "source" else "deployable")
    if errs:
        owners = sorted({e.get("return_to", "") for e in errs})
        ctx.emit("log", {"message": "兼容性检查失败，未执行", "fields": errs})
        raise OpFailure("incompatible", f"策略与参考/机器人不兼容，请交回 {', '.join(owners)}", errs,
                        return_to=",".join(owners))
    rj = dict(ref, values=np.asarray(ref["values"])[:, jp].tolist(), channels=[ref["channels"][i] for i in jp])
    if domain == "source":
        if tw is None:
            raise OpFailure("invalid_input", "Source 域执行需要 twin 输入", [{"field": "inputs.twin"}])
        traj = run_t0_episode(tpl, tw["params"], pkg, rj, cancel=ctx.check_cancel)
        ev = tpl.evidence_kind
        keep = traj
    elif domain == "hidden":
        allowed, receipt = targets.episode_hidden(ctx.store, ctx.principal, c["target"], pkg, rj, run_id=ctx.run_id,
                                                  node=ctx.node, attempt=ctx.attempt, index=0)
        ctx.emit("budget.debit", receipt)
        keep, traj = allowed, allowed
        ev = tpl.evidence_kind
    else:
        raise OpFailure("invalid_input", f"execute 不支持域 {domain}（Audit 请走冻结候选 + audit 算子）",
                        [{"field": "config.domain", "got": domain}])
    arrays = {k: np.asarray(v) for k, v in keep.items()}
    ctx.put("trajectory", "Trajectory", arrays, evidence_kind=ev, media_type="application/x-npz",
            summary={"domain": domain, "n": int(len(arrays["t"])), "reference_id": ref["reference_id"],
                     "controller": pkg["controller_id"] + "@" + pkg["version"], "privileged": domain == "source",
                     "target": c.get("target") if domain == "hidden" else "source"})
    if domain == "source":
        q, qd, a = np.asarray(traj["q_true"]), np.asarray(traj["qd"]), np.asarray(traj["cmd"])
        state = np.concatenate([q, qd], 1)
        ctx.put("transitions", "RobotTransition",
                {"state": state[:-1], "action": a[:-1], "next_state": state[1:], "contact": np.zeros((len(q) - 1, 1)),
                 "dt": np.full(len(q) - 1, 0.01), "terminated": np.zeros(len(q) - 1, bool),
                 "truncated": np.r_[np.zeros(len(q) - 2, bool), True]},
                evidence_kind=ev, media_type="application/x-npz", content_schema="RobotTransition.v1",
                summary={"n": len(q) - 1, "source": "sim_executed"})
        if c.get("render") and tpl.backend == "mujoco":
            frames, idx = render_frames(tw["params"], np.asarray(traj["qpos_full"]), every=4)
            if frames is not None:
                ctx.put("frames", "RenderFrames", {"frames": frames, "index": idx, "t": np.asarray(traj["t"])[idx]},
                        evidence_kind=ev, media_type="application/x-npz",
                        summary={"n_frames": int(len(idx)), "every": 4, "size": [240, 320], "camera": "side"})
            else:
                ctx.log("渲染不可用，回放将显示画面缺失", error=idx)


def score(ctx: OpContext) -> None:
    c = ctx.config
    spec = ctx.store.task(c["task"], c.get("task_version"))
    if spec is None:
        raise OpFailure("invalid_input", f"任务 {c['task']} 未登记")
    if not spec.get("runnable"):
        raise OpFailure("unavailable", f"{c['task']} 尚不可执行：{'; '.join(spec.get('blocked_by', []))}")
    traj = ctx.npz("trajectory")
    a = ctx.art("trajectory")
    ep = score_t0(traj, spec)
    ep_row = {"pair_key": "single", "seed": ctx.seed, "episode": 0, **ep, "trajectory_artifact": ctx.inputs["trajectory"]}
    agg = aggregate([ep_row])
    report = {"schema_version": "EvaluationReport.v1", "task_id": spec["task_id"], "task_version": spec["version"],
              "task_status": spec["status"], "task_digest": spec["_digest"], "domain": a["summary"].get("domain", ""),
              "split": "human", "controller": a["summary"].get("controller", ""), "evidence_kind": a["evidence_kind"],
              "n_valid": agg["n_valid"], "n_success": agg["n_success"], "n_infra_failures": agg["n_infra_failures"],
              "success_rate": agg["success_rate"], "metrics": {k: v for k, v in agg.items() if k.startswith("mean_")},
              "episodes": [ep_row], "notes": ["单条参考执行；正式成功率见 bench.evaluate（多种子）"]}
    aid = ctx.put("evaluation", "EvaluationReport", report, evidence_kind=a["evidence_kind"],
                  content_schema="EvaluationReport.v1",
                  summary={"success_rate": report["success_rate"], "n_valid": report["n_valid"],
                           "terminal": ep["terminal_reason"], "task_status": spec["status"]})
    _record_eval(ctx, report, aid)
    ctx.metric("control.success_rate", report["success_rate"])
    ctx.metric("control.rmse_rad", ep["metrics"]["rmse_rad"], "rad")
    ctx.metric("control.lag_ms", ep["metrics"]["lag_ms"], "ms")


def _record_eval(ctx: OpContext, report: dict, aid: str, twin: str = "") -> None:
    ctx.store.put_evaluation({"eval_id": aid, "run_id": ctx.run_id, "node": ctx.node, "task_id": report["task_id"],
                              "task_version": report["task_version"], "task_status": report["task_status"],
                              "domain": (report.get("target") if report["domain"] == "hidden" and report.get("target")
                                         else report["domain"]),
                              "split": report["split"], "controller": report["controller"],
                              "twin": twin, "n_valid": report["n_valid"], "n_success": report["n_success"],
                              "success_rate": report["success_rate"], "metrics_json": report["metrics"],
                              "evidence_kind": report["evidence_kind"], "report_artifact": aid,
                              "created_at": utcnow()})


def skill_register(ctx: OpContext) -> None:
    ev = ctx.json("evaluation")
    pkg = ctx.json("controller")
    ea = ctx.art("evaluation")
    passed = ev["success_rate"] is not None and ev["success_rate"] >= float(ctx.config["min_success_rate"])
    if passed:
        skill = {"schema_version": "SkillPackage.v1", "skill_id": f"skill-{ev['task_id']}-{pkg['controller_id']}",
                 "task_id": ev["task_id"], "controller_artifact": ctx.inputs["controller"],
                 "weights_digest": pkg.get("weights_digest", ""), "action": pkg["action"],
                 "observation": pkg["observation"], "rate_hz": pkg["rate_hz"],
                 "reference_channels": pkg["reference_channels"], "robot_compat": [pkg["robot"]],
                 "limitations": pkg.get("limits", []) + ([f"协议 {ev['task_status']}：草案阈值下通过"]
                                                         if ev["task_status"] != "frozen" else []),
                 "evaluation_reports": [ctx.inputs["evaluation"]], "evidence_kind": ea["evidence_kind"]}
        ctx.put("record", "SkillPackage", skill, evidence_kind=ea["evidence_kind"], content_schema="SkillPackage.v1",
                summary={"registered": True, "task": ev["task_id"]})
    else:
        eps = ev.get("episodes", [])
        fb = {"kind": "FailureReport", "task_id": ev["task_id"], "success_rate": ev["success_rate"],
              "terminal_reasons": sorted({e["terminal_reason"] for e in eps}),
              "failure_windows": [w for e in eps for w in e.get("failure_windows", [])][:10],
              "candidate_causes": ["参考超出执行能力（回 R）", "控制器整定/时延补偿不足（回 M）", "Twin 与目标动力学偏差（转管线 B）"],
              "next": "固定其余条件做单因素替换以区分原因；结论需经对照"}
        ctx.put("record", "FailureReport", fb, evidence_kind=ea["evidence_kind"],
                summary={"registered": False, "reasons": fb["terminal_reasons"]})
    ctx.metric("skill.registered", bool(passed))


__all__ = ["human_episode", "interaction", "retarget", "reference_replay", "mimic_train", "execute", "score",
           "skill_register", "aggregate", "SensorModel"]
