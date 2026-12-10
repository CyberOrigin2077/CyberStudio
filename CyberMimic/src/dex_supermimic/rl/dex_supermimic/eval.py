"""Batch evaluation for Dex SuperMimic in-hand reorientation checkpoints.

One episode per parallel environment (auto-reset disabled), fixed per-env goal
sequences drawn from a dedicated RNG so every checkpoint faces the same goals,
initial states, and domain-randomization draws for a given seed.

Runs are statistically, not bitwise, reproducible: MuJoCo Warp's GPU contact
solve is not bit-deterministic (zero-action reruns differ by <0.01 rad), and
contact-rich manipulation amplifies that. Compare runs via the reported CIs.

Conditions:
  nominal   DR, observation noise and pushes disabled (same as play mode).
  train_dr  Training-time DR, observation noise/injection and full-strength pushes.
  sweep     train_dr with one factor pinned to --value (see SWEEPS).
"""

from __future__ import annotations

import csv
import dataclasses
import hashlib
import json
import math
import random
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

import numpy as np
import torch
import tyro

SWEEPS = ("friction", "mass", "size", "push", "obs_noise")


@dataclass
class EvalConfig:
    checkpoint: str
    """Checkpoint path (reorientation tasks only)."""
    condition: Literal["nominal", "train_dr", "sweep"] = "nominal"
    sweep: Literal["friction", "mass", "size", "push", "obs_noise"] | None = None
    """Factor to pin when --condition sweep."""
    value: float | None = None
    """Pinned value for the sweep factor (scale factor, or m/s for push)."""
    success_threshold: float | None = None
    """Override the success orientation threshold in rad (default: task value 0.2)."""
    num_envs: int = 1024
    seed: int = 0
    device: str = "cuda:0"
    out_root: str = "eval"
    name: str | None = None
    """Run directory name (default: derived from checkpoint/condition/seed)."""
    policy: Literal["checkpoint", "zero", "random"] = "checkpoint"
    """'zero'/'random' replace the actor for sanity checks."""
    max_goals: int = 512
    episode_s: float = 50.0
    """Episode length in seconds for every condition (training uses 50 s; play mode 60 s)."""


# ----------------------------------------------------------------------------- loading


def _upgrade_legacy_norm(state: dict) -> dict:
    """Map pre-rename EmpiricalNorm buffers (norm.mean/var) to the current names.

    Released checkpoints predate the rename to norm._mean/_var/_std; the forward
    pass is unchanged: (x - mean) / (sqrt(var) + eps).
    """
    if "norm.mean" not in state or "norm._mean" in state:
        return state
    state = dict(state)
    mean = state.pop("norm.mean").reshape(1, -1)
    var = state.pop("norm.var").reshape(1, -1)
    state["norm._mean"] = mean
    state["norm._var"] = var
    state["norm._std"] = torch.sqrt(var)
    return state


def load_policy(path: str, device: str):
    from dex_supermimic.tasks.dex_reorient.config.task import checkpoint_task

    from .networks import Actor, GaussianPPOActor

    checkpoint = torch.load(path, map_location=device, weights_only=False)
    task = checkpoint_task(checkpoint["config"])
    fmt = checkpoint.get("format_version")
    if fmt not in (1, 2, 3, 4):
        raise ValueError(f"Unsupported checkpoint format: {fmt!r}")
    state = _upgrade_legacy_norm(checkpoint["modules"]["actor"])
    if fmt == 4:
        actor = GaussianPPOActor(state["norm._mean"].shape[-1], state["net.6.bias"].numel() // 2)
    else:
        actor = Actor(state["norm._mean"].shape[-1])
    actor.load_state_dict(state)
    actor = actor.to(device).eval()
    return checkpoint, task, (actor.mean if fmt == 4 else actor)


# ----------------------------------------------------------------------------- env config


def _event(env_cfg, name: str):
    if name not in env_cfg.events:
        raise KeyError(f"Event {name!r} not found; available: {sorted(env_cfg.events)}")
    return env_cfg.events[name]


def _disturbance_events(env_cfg) -> list[str]:
    return [
        name
        for name, ev in env_cfg.events.items()
        if getattr(ev.func, "__name__", "") == "apply_velocity_disturbance"
    ]


def apply_sweep(env_cfg, factor: str, value: float) -> None:
    if factor == "friction":
        _event(env_cfg, "robot_friction").params["ranges"] = (value, value)
    elif factor == "mass":
        _event(env_cfg, "object_mass").params["scale_range"] = (value, value)
    elif factor == "size":
        _event(env_cfg, "object_size").params["scale_range"] = (value, value)
    elif factor == "push":
        names = _disturbance_events(env_cfg)
        if not names:
            raise KeyError("No velocity-disturbance event to sweep")
        for name in names:
            if value <= 0.0:
                env_cfg.events.pop(name)
            else:
                env_cfg.events[name].params["min_speed"] = value
                env_cfg.events[name].params["max_speed"] = value
    elif factor == "obs_noise":
        terms = env_cfg.observations["policy"].terms
        pos = terms["cube_pos_in_tag"]
        pos.noise = dataclasses.replace(pos.noise, n_min=pos.noise.n_min * value, n_max=pos.noise.n_max * value)
        ori = terms["cube_ori_error"]
        ori.noise = dataclasses.replace(ori.noise, std=ori.noise.std * value)
    else:
        raise ValueError(f"Unknown sweep factor {factor!r}")


def build_env_cfg(cfg: EvalConfig, checkpoint, task: str):
    from dex_supermimic.tasks.dex_reorient.config.task import make_env_cfg

    if task not in ("hand1-reorient", "hand2-reorient"):
        raise ValueError(f"eval supports reorientation tasks only, got {task!r}")
    play = cfg.condition == "nominal"
    env_cfg = make_env_cfg(cfg.num_envs, checkpoint["config"]["control_hz"], play=play, task=task)
    env_cfg.scene.num_envs = cfg.num_envs
    env_cfg.seed = cfg.seed
    env_cfg.auto_reset = False
    env_cfg.episode_length_s = cfg.episode_s
    env_cfg.curriculum.clear()
    command = env_cfg.commands["reorient_command"]
    command.debug_vis = False
    if cfg.success_threshold is not None:
        command.success_threshold = cfg.success_threshold
    if not play:
        # Training ramps push strength with training progress; evaluate at full strength.
        for name in _disturbance_events(env_cfg):
            env_cfg.events[name].params["use_time_ramp"] = False
            env_cfg.events[name].params["adaptive_curriculum_term"] = ""
    if cfg.condition == "sweep":
        if cfg.sweep is None or cfg.value is None:
            raise ValueError("--condition sweep requires --sweep and --value")
        apply_sweep(env_cfg, cfg.sweep, cfg.value)
    elif cfg.sweep is not None:
        raise ValueError("--sweep is only valid with --condition sweep")
    return env_cfg


# ----------------------------------------------------------------------------- fixed goals


def install_fixed_goals(env, seed: int, max_goals: int) -> None:
    """Replace goal sampling with a per-env precomputed sequence (policy-independent RNG)."""
    from mjlab.utils.lab_api.math import quat_mul

    command = env.command_manager.get_term("reorient_command")
    n = env.num_envs
    gen = torch.Generator(device=env.device)
    gen.manual_seed(1_000_003 * (seed + 1))
    u1, u2, u3 = torch.rand(3, n * max_goals, generator=gen, device=env.device)
    a, b = 2.0 * math.pi * u2, 2.0 * math.pi * u3
    s1, s2 = torch.sqrt(1.0 - u1), torch.sqrt(u1)
    table = torch.stack([s1 * torch.sin(a), s1 * torch.cos(a), s2 * torch.sin(b), s2 * torch.cos(b)], dim=-1)
    table = table.view(n, max_goals, 4)
    index = torch.zeros(n, dtype=torch.long, device=env.device)

    def sample(env_ids: torch.Tensor) -> None:
        k = index[env_ids].clamp(max=max_goals - 1)
        tag_quat_w = command.robot.data.site_pose_w[env_ids, command.tag_site_id, 3:7]
        command.goal_quat_w[env_ids] = quat_mul(tag_quat_w, table[env_ids, k])
        index[env_ids] += 1

    command._sample_goal_in_world = sample
    env._eval_goal_index = index


# ----------------------------------------------------------------------------- helpers


def _git_rev() -> str:
    try:
        root = Path(__file__).resolve().parents[3]
        rev = subprocess.run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=no"], capture_output=True, text=True).stdout.strip()
        return rev + ("-dirty" if dirty else "")
    except Exception:
        return "unknown"


def _sha12(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:12]


def _default_name(cfg: EvalConfig) -> str:
    ckpt = Path(cfg.checkpoint)
    stem = f"{ckpt.parent.name}_{ckpt.stem}" if ckpt.parent.name else ckpt.stem
    cond = cfg.condition if cfg.condition != "sweep" else f"sweep-{cfg.sweep}-{cfg.value:g}"
    thr = "" if cfg.success_threshold is None else f"_thr{cfg.success_threshold:g}"
    pol = "" if cfg.policy == "checkpoint" else f"_{cfg.policy}"
    return f"{stem}{pol}__{cond}{thr}__s{cfg.seed}"


# ----------------------------------------------------------------------------- main loop


def evaluate(cfg: EvalConfig) -> dict:
    random.seed(cfg.seed)
    np.random.seed(cfg.seed)
    torch.manual_seed(cfg.seed)

    from mjlab.envs import ManagerBasedRlEnv
    from mjlab.utils.lab_api.math import quat_error_magnitude

    checkpoint, task, actor = load_policy(cfg.checkpoint, cfg.device)
    env_cfg = build_env_cfg(cfg, checkpoint, task)
    env = ManagerBasedRlEnv(env_cfg, device=cfg.device)
    env.max_common_steps = 1  # only read by training-time ramps, which are disabled here
    install_fixed_goals(env, cfg.seed, cfg.max_goals)

    command = env.command_manager.get_term("reorient_command")
    obj = env.scene["object"]
    robot = env.scene["robot"]
    ctrl_ids = robot.indexing.ctrl_ids
    force_limit = env.sim.model.actuator_forcerange[:, ctrl_ids, :].abs().amax(dim=-1)  # (W|1, A)
    has_limit = force_limit > 0

    n, horizon, dt = env.num_envs, int(env.max_episode_length), float(env.step_dt)
    dev = env.device
    active = torch.ones(n, dtype=torch.bool, device=dev)
    dropped = torch.zeros_like(active)
    nan_end = torch.zeros_like(active)
    end_step = torch.full((n,), horizon, dtype=torch.long, device=dev)
    goals = torch.zeros(n, dtype=torch.long, device=dev)
    succ_steps = torch.full((n, cfg.max_goals), -1, dtype=torch.long, device=dev)
    ori_sum = torch.zeros(n, device=dev)
    steps_alive = torch.zeros(n, device=dev)
    jerk_sum = torch.zeros(n, device=dev)
    sat_sum = torch.zeros(n, device=dev)
    prev_action = prev_delta = None

    env._eval_goal_index.zero_()
    obs, _ = env.reset()  # first goal of every env comes from the fixed table

    action_dim = env.action_manager.total_action_dim
    gen = torch.Generator(device=dev)
    gen.manual_seed(cfg.seed)
    t0 = time.time()
    with torch.no_grad():
        for t in range(horizon):
            if cfg.policy == "zero":
                action = torch.zeros(n, action_dim, device=dev)
            elif cfg.policy == "random":
                action = torch.rand(n, action_dim, generator=gen, device=dev) * 2 - 1
            else:
                action = actor(obs["policy"])
            obs, _, _, _, _ = env.step(action)
            # Ended envs are frozen in their terminal state and excluded from stats.
            # Resetting them would fire reset events and consume policy-dependent RNG,
            # breaking the same-seed comparability between checkpoints.
            env._manual_reset_pending.zero_()

            alive = active.clone()
            succ = command.success_achieved & alive
            if succ.any():
                ids = succ.nonzero(as_tuple=False).squeeze(-1)
                slot = goals[ids].clamp(max=cfg.max_goals - 1)
                succ_steps[ids, slot] = t + 1
                goals[ids] += 1

            ori_err = quat_error_magnitude(obj.data.root_link_quat_w, command.goal_quat_w)
            ori_sum += torch.where(alive, ori_err, torch.zeros_like(ori_err))
            steps_alive += alive.float()

            if prev_action is not None:
                delta = action - prev_action
                if prev_delta is not None:
                    jerk = (delta - prev_delta).pow(2).mean(dim=-1).sqrt()
                    jerk_sum += torch.where(alive, jerk, torch.zeros_like(jerk))
                prev_delta = delta
            prev_action = action

            torque = robot.data.actuator_force.abs()
            sat = ((torque > 0.9 * force_limit) & has_limit).float().mean(dim=-1)
            sat_sum += torch.where(alive, sat, torch.zeros_like(sat))

            drop = env.termination_manager.get_term("cage_drop") & alive
            bad = env.termination_manager.get_term("nan_guard") & alive
            ended = drop | bad
            if ended.any():
                dropped |= drop
                nan_end |= bad
                end_step = torch.where(ended, torch.full_like(end_step, t + 1), end_step)
                active &= ~ended
            if not active.any():
                break
    wall = time.time() - t0
    env.close()

    # ------------------------------------------------------------------ per-episode table
    goals_c, dropped_c, nan_c = goals.cpu(), dropped.cpu(), nan_end.cpu()
    end_c, succ_c = end_step.cpu(), succ_steps.cpu()
    alive_c = steps_alive.clamp_min(1).cpu()
    ori_c, jerk_c, sat_c = (ori_sum.cpu() / alive_c), (jerk_sum.cpu() / alive_c), (sat_sum.cpu() / alive_c)
    rows, intervals = [], []
    for i in range(n):
        s = succ_c[i][succ_c[i] >= 0].tolist()
        gaps = [b - a for a, b in zip([0] + s[:-1], s)]
        intervals.extend(gaps[1:])  # exclude time-to-first-goal (includes settling)
        rows.append(
            dict(
                env=i,
                goals=int(goals_c[i]),
                dropped=bool(dropped_c[i]),
                nan=bool(nan_c[i]),
                episode_s=round(float(end_c[i]) * dt, 3),
                first_goal_s=round(s[0] * dt, 3) if s else None,
                median_goal_s=round(float(np.median(gaps[1:])) * dt, 3) if len(gaps) > 1 else None,
                mean_ori_err=round(float(ori_c[i]), 4),
                action_jerk_rms=round(float(jerk_c[i]), 5),
                torque_sat_ratio=round(float(sat_c[i]), 5),
            )
        )

    g = goals_c.float().numpy()
    summary = dict(
        goals_mean=float(g.mean()),
        goals_median=float(np.median(g)),
        goals_std=float(g.std()),
        goals_mean_ci95=float(1.96 * g.std(ddof=1) / math.sqrt(len(g))) if len(g) > 1 else None,
        goals_ge1=float((g >= 1).mean()),
        goals_ge5=float((g >= 5).mean()),
        goals_ge10=float((g >= 10).mean()),
        goals_ge20=float((g >= 20).mean()),
        drop_rate=float(dropped_c.float().mean()),
        drop_rate_ci95=float(1.96 * math.sqrt(max(float(dropped_c.float().mean()) * (1 - float(dropped_c.float().mean())), 0.0) / n)),
        nan_rate=float(nan_c.float().mean()),
        survival_s_mean=float(end_c.float().mean() * dt),
        goal_time_s_median=float(np.median(intervals) * dt) if intervals else None,
        first_goal_s_median=float(np.median([r["first_goal_s"] for r in rows if r["first_goal_s"] is not None]))
        if any(r["first_goal_s"] is not None for r in rows)
        else None,
        mean_ori_err=float(ori_c.mean()),
        action_jerk_rms=float(jerk_c.mean()),
        torque_sat_ratio=float(sat_c.mean()),
        goal_table_overflow=int((goals_c >= cfg.max_goals).sum()),
        episode_horizon_s=horizon * dt,
        wall_s=round(wall, 1),
        env_steps_per_s=round(n * (t + 1) / max(wall, 1e-6)),
    )
    meta = dict(
        config=dataclasses.asdict(cfg),
        task=task,
        control_hz=checkpoint["config"]["control_hz"],
        checkpoint_iteration=checkpoint.get("iteration"),
        checkpoint_sha12=_sha12(cfg.checkpoint),
        git_rev=_git_rev(),
        timestamp=datetime.now().isoformat(timespec="seconds"),
    )
    out = Path(cfg.out_root) / (cfg.name or _default_name(cfg))
    out.mkdir(parents=True, exist_ok=True)
    (out / "config.json").write_text(json.dumps(meta, indent=2))
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    with open(out / "episodes.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(dict(out=str(out), **summary), indent=2))
    return summary


def main() -> None:
    evaluate(tyro.cli(EvalConfig))


if __name__ == "__main__":
    main()
