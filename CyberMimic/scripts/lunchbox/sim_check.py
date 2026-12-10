"""Simulation sanity check for the lunchbox tasks. Run after ANY change to the
scene, robot, actions or reset events, and before training (PLAN.md, 饭盒任务复盘).

Checks (each PASS / WARN / FAIL):
  C1 joint ranges   compiled wrist/finger ranges equal the intended values (radians)    [ISSUE-027]
  C2 wrist servo    per-DoF tracking of a constant action (achieved / commanded) and
                    cross-coupling into the other DoFs
  C3 hold still     zero action: the hand does not drift
  C4 box at rest    box alone on the table (all DR) does not move                         [ISSUE-026]
  C5 pregrasp reset hand placed around the box without hitting it; wrist yaw reached
  C6 scripted grasp plain-MuJoCo M0 top-down grasp lifts the box with box+wrist yawed

Usage: python scripts/lunchbox/sim_check.py [--variant ""] [--num-envs 256] [--out eval/sim_check/NAME]
Exit code 1 if any check FAILs.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import torch
from mjlab.envs import ManagerBasedRlEnv

import dex_supermimic.assets.lunchbox_scene as scene
import dex_supermimic.tasks.lunchbox as task
from dex_supermimic.tasks.lunchbox import mdp

RESULTS: list[dict] = []


def report(cid, name, status, detail, **values):
    RESULTS.append(dict(id=cid, name=name, status=status, detail=detail, **values))
    print(f"[{status:4s}] {cid} {name}: {detail}", flush=True)


def make_env(variant, n, pregrasp_prob=None):
    v = {**task.TRANSPORT_VARIANTS, **{f"place{k}": x for k, x in task.PLACE_VARIANTS.items()}}[variant]  # e.g. --variant=place-a
    cfg = task.lunchbox_lift_env_cfg(**v["env"])  # training config: all DR on
    cfg.scene.num_envs = n
    cfg.auto_reset = False
    if pregrasp_prob is None:
        cfg.events.pop("reset_pregrasp", None)
    else:
        cfg.events["reset_pregrasp"].params["prob"] = pregrasp_prob
        cfg.events["reset_pregrasp"].params["inair_prob"] = 0.0
    env = ManagerBasedRlEnv(cfg, device="cuda:0")
    env.reset()
    return env


def step(env, A, k=1):
    for _ in range(k):
        env.step(A)
        env._manual_reset_pending.zero_()


def c1_joint_ranges(env):
    m = env.sim.mj_model
    rng = {m.joint(i).name.split("/")[-1]: m.jnt_range[i].copy() for i in range(m.njnt)}
    want = {j: (-scene.WRIST_SLIDE_RANGE, scene.WRIST_SLIDE_RANGE) for j in scene.WRIST_SLIDE_JOINTS}
    want.update({j: (-r, r) for j, r in scene.WRIST_HINGE_RANGE.items()})
    from dex_supermimic.assets.wuji_hand2 import get_wuji_hand2_cfg
    mh = get_wuji_hand2_cfg("right").spec_fn().compile()
    want.update({mh.joint(i).name: tuple(mh.jnt_range[i]) for i in range(mh.njnt)})
    bad = {j: (rng.get(j), w) for j, w in want.items() if j not in rng or np.abs(np.array(rng[j]) - np.array(w)).max() > 1e-4}
    wr = {j: [round(float(x), 3) for x in rng[j]] for j in list(scene.WRIST_SLIDE_JOINTS) + list(scene.WRIST_HINGE_RANGE)}
    if bad:
        report("C1", "joint ranges", "FAIL", f"{len(bad)} joints differ, e.g. {list(bad.items())[:3]}", wrist=wr)
    else:
        report("C1", "joint ranges", "PASS", f"{len(want)} joints as intended; wrist {wr}", wrist=wr)


def c2_c3_wrist(env):
    robot = env.scene["robot"]
    wterm = env.action_manager._terms["wrist"]
    nw = wterm.action_dim
    wids, _ = robot.find_joints(tuple(wterm._target_names), preserve_order=True)
    scale = [0.006] * 3 + [0.03] * 3  # env_cfg wrist action scale (per 20 ms step at |a| = 1)
    names = list(wterm._target_names)
    A = torch.zeros(env.num_envs, env.action_manager.total_action_dim, device=env.device)
    A[:, nw] = -1.0  # fingers open
    # C3: zero wrist action, hand in the air
    step(env, A, 25)
    q0 = robot.data.joint_pos[:, wids].clone()
    step(env, A, 100)
    drift = (robot.data.joint_pos[:, wids] - q0).abs().max(0).values.cpu().numpy()
    lim = np.array([0.002] * 3 + [0.01] * 3)
    st = "PASS" if (drift <= lim).all() else "FAIL"
    report("C3", "hold still (2 s, zero action)", st, "max drift " + ", ".join(f"{n} {d:.4f}" for n, d in zip(names, drift)),
           drift=drift.tolist())
    # C2: one DoF at a time, a = 0.5 for 25 steps (0.5 s), then back to 0 for 25 steps
    ratios, coupling = {}, {}
    for k, n in enumerate(names):
        q0 = robot.data.joint_pos[:, wids].clone()
        A[:, :nw] = 0.0
        A[:, k] = 0.5
        step(env, A, 25)
        A[:, k] = 0.0
        step(env, A, 25)  # let it settle: relative targets accumulate
        dq = (robot.data.joint_pos[:, wids] - q0)
        cmd = 0.5 * scale[k] * 25
        ratios[n] = float(dq[:, k].median() / cmd)
        others = [j for j in range(nw) if j != k]
        coupling[n] = float((dq[:, others].abs() / torch.tensor([scale[j] for j in others], device=env.device)).max() / (0.5 * 25))
        A[:, k] = -0.5  # move back
        step(env, A, 25)
        A[:, k] = 0.0
        step(env, A, 25)
    worst = min(ratios.values())
    # The wrist action is relative to the CURRENT joint position (RelativeJointPosition), so the
    # servo always lags and only ~18% of a*scale per step is realised (measured 2026-12-07, all
    # six DoFs alike). That is a property of the action design, not a bug: WARN. A DoF far below
    # the others (e.g. 0.04 for rx/ry under ISSUE-027) means it is blocked: FAIL.
    st = "PASS" if worst >= 0.7 and max(coupling.values()) < 0.1 else ("WARN" if worst >= 0.1 and max(coupling.values()) < 0.1 else "FAIL")
    report("C2", "wrist servo tracking", st,
           "achieved/commanded " + ", ".join(f"{n} {r:.2f}" for n, r in ratios.items())
           + f"; max cross-coupling {max(coupling.values()):.2f}"
           + ("" if st == "PASS" else " (scripted motions must be scaled; RL sees the real response)"),
           ratios=ratios, coupling=coupling)


def c4_box_rest(env):
    box = env.scene["lunchbox"]
    nw = env.action_manager._terms["wrist"].action_dim
    A = torch.zeros(env.num_envs, env.action_manager.total_action_dim, device=env.device)
    A[:, nw] = -1.0
    step(env, A, 50)
    p0 = box.data.root_link_pos_w[:, :2].clone()
    vmax = torch.zeros(env.num_envs, device=env.device)
    for _ in range(250):  # 5 s
        step(env, A)
        vmax = torch.maximum(vmax, torch.linalg.norm(box.data.root_link_lin_vel_w, dim=-1))
    drift = torch.linalg.norm(box.data.root_link_pos_w[:, :2] - p0, dim=-1)
    tilt = mdp.box_tilt_deg(env)
    frac = float((drift > 0.005).float().mean())
    st = "PASS" if frac < 0.01 and float(tilt.max()) < 2.0 else "FAIL"
    report("C4", "box at rest (5 s, all DR)", st,
           f"drift > 5 mm: {frac:.1%}, median drift {float(drift.median())*1000:.2f} mm, max tilt {float(tilt.max()):.2f} deg, median max speed {float(vmax.median()):.4f} m/s",
           drift_gt5mm=frac)


def c5_pregrasp(env):
    robot, box = env.scene["robot"], env.scene["lunchbox"]
    wids, _ = robot.find_joints(("wrist_rz",))
    q = box.data.root_link_quat_w
    theta = 2 * torch.atan2(q[:, 3], q[:, 0])
    psi = torch.remainder(theta, math.pi) - math.pi / 2  # same convention as mdp.reset_pregrasp
    rz_err = (robot.data.joint_pos[:, wids[0]] - psi).abs()
    rz_err = torch.minimum(rz_err, (rz_err - math.pi).abs())  # box is 180-deg symmetric
    nw = env.action_manager._terms["wrist"].action_dim
    A = torch.zeros(env.num_envs, env.action_manager.total_action_dim, device=env.device)
    vmax = torch.zeros(env.num_envs, device=env.device)
    p0 = box.data.root_link_pos_w.clone()
    rz0 = robot.data.joint_pos[:, wids[0]].clone()
    for _ in range(10):  # 0.2 s, zero action (fingers hold the pre-grasp pose)
        step(env, A)
        vmax = torch.maximum(vmax, torch.linalg.norm(box.data.root_link_lin_vel_w, dim=-1))
    moved = torch.linalg.norm(box.data.root_link_pos_w - p0, dim=-1)
    rz_drift = (robot.data.joint_pos[:, wids[0]] - rz0).abs()
    v_med, v_p90 = float(vmax.median()), float(vmax.quantile(0.9))
    st = "PASS" if v_p90 < 0.1 and float(rz_err.quantile(0.9)) < 0.05 and float(rz_drift.quantile(0.9)) < 0.05 else "FAIL"
    report("C5", "pregrasp reset (prob 1)", st,
           f"box speed in first 0.2 s median {v_med:.3f} / p90 {v_p90:.3f} m/s, box moved p90 {float(moved.quantile(0.9))*1000:.1f} mm; "
           f"wrist yaw error after reset p90 {float(rz_err.quantile(0.9)):.3f} rad, yaw drift in 0.2 s p90 {float(rz_drift.quantile(0.9)):.3f} rad",
           box_speed_p90=v_p90)


def c6_scripted_grasp():
    script = Path(__file__).with_name("m0_scripted_grasp.py")
    res = {}
    for yaw in (0.0, 0.785, -0.785, 1.571):
        out = subprocess.run([sys.executable, str(script), "0.8", "0.15"], env={**os.environ, "YAW": str(yaw), "RENDER": "0"},
                             capture_output=True, text=True)
        try:
            d = json.loads(out.stdout.strip().splitlines()[-1])
            res[yaw] = d["box_height_end_cm"]
        except Exception:
            res[yaw] = None
    ok = all(h is not None and h > 7.0 for h in res.values())
    report("C6", "scripted top-down grasp (M0, box+wrist yawed)", "PASS" if ok else "FAIL",
           "lift height cm by yaw " + ", ".join(f"{y:+.2f} rad: {h}" for y, h in res.items()), lift_cm=res)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--variant", default="")
    p.add_argument("--num-envs", type=int, default=256)
    p.add_argument("--out", default=None)
    a = p.parse_args()
    torch.manual_seed(0)
    env = make_env(a.variant, a.num_envs)
    c1_joint_ranges(env)
    c2_c3_wrist(env)
    env.close()
    env = make_env(a.variant, a.num_envs)
    c4_box_rest(env)
    env.close()
    env = make_env(a.variant, a.num_envs, pregrasp_prob=1.0)
    c5_pregrasp(env)
    env.close()
    c6_scripted_grasp()
    n_fail = sum(r["status"] == "FAIL" for r in RESULTS)
    n_warn = sum(r["status"] == "WARN" for r in RESULTS)
    print(f"\nSIM CHECK: {len(RESULTS) - n_fail - n_warn} PASS, {n_warn} WARN, {n_fail} FAIL")
    if a.out:
        Path(a.out).mkdir(parents=True, exist_ok=True)
        (Path(a.out) / "result.json").write_text(json.dumps(dict(variant=a.variant, results=RESULTS), indent=2, default=float))
    sys.exit(1 if n_fail else 0)


if __name__ == "__main__":
    main()
