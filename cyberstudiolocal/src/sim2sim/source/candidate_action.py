"""Source 侧的候选控制执行层：上游偏移 + EMA 动作项的子类，增加执行器目标限幅与执行延迟。

只在上游虚拟环境里导入（依赖 dex_supermimic / mjlab / torch）。语义与 Deploy（sim2sim.deploy.env.DeployEnv.step）逐条一致：
  raw = clip(default + clip(a,−1,1)·scale, 软限位)
  c = α·raw + (1−α)·c_prev
  限幅（可选，EMA 之后）：c = c_prev + clip(c − c_prev, −r, r)
  预热期（episode 步数 < warmup_steps）c = default；c_prev ← c
  执行延迟 k 步：送到执行器的是 k 步之前的 c（重置时队列填默认姿态）；processed_action 仍是未延迟的 c

移植说明：process_actions 的主体移植自 Dex-SuperMimic ``mdp/actions.py`` 的 JointPositionOffsetEMAAction
（Apache-2.0，Copyright 2026 Wuji Technology Co., Ltd.），只增加限幅与延迟两处。
"""
from __future__ import annotations

from dataclasses import dataclass

import torch
from dex_supermimic.tasks.dex_reorient.mdp.actions import JointPositionOffsetEMAAction, JointPositionOffsetEMAActionCfg


class CandidateEMAAction(JointPositionOffsetEMAAction):
    cfg: "CandidateEMAActionCfg"

    def __init__(self, cfg: "CandidateEMAActionCfg", env):
        super().__init__(cfg, env)
        self._rate_limit = None if cfg.rate_limit is None else float(cfg.rate_limit)
        self._delay = int(cfg.act_delay)
        self._fifo = self._default_joint_pos.unsqueeze(0).repeat(self._delay + 1, 1, 1)
        self._applied = self._default_joint_pos.clone()

    def process_actions(self, actions: torch.Tensor):
        self._raw_actions[:] = actions
        clamped = torch.clamp(actions, -1.0, 1.0)
        raw_target = torch.clamp(self._default_joint_pos + clamped * self._action_scale,
                                 self._lower_limits, self._upper_limits)
        smoothed = self._ema_alpha * raw_target + (1.0 - self._ema_alpha) * self._prev_target
        if self._rate_limit is not None:
            smoothed = self._prev_target + torch.clamp(smoothed - self._prev_target, -self._rate_limit, self._rate_limit)
        in_warmup = (self._env.episode_length_buf < self._warmup_steps).unsqueeze(-1)
        self._processed_actions = torch.where(in_warmup, self._default_joint_pos, smoothed)
        self._prev_target = self._processed_actions.clone()
        if self._delay:
            self._fifo = torch.roll(self._fifo, shifts=-1, dims=0)
            self._fifo[-1] = self._processed_actions
            self._applied = self._fifo[0].clone()
        else:
            self._applied = self._processed_actions

    def apply_actions(self) -> None:
        encoder_bias = self._entity.data.encoder_bias[:, self._target_ids]
        self._entity.set_joint_position_target(self._applied - encoder_bias, joint_ids=self._target_ids)

    def reset(self, env_ids: torch.Tensor) -> None:
        super().reset(env_ids)
        self._fifo[:, env_ids] = self._default_joint_pos[env_ids]
        if self._delay:
            self._applied[env_ids] = self._default_joint_pos[env_ids]
        else:
            self._applied = self._processed_actions


@dataclass(kw_only=True)
class CandidateEMAActionCfg(JointPositionOffsetEMAActionCfg):
    rate_limit: float | None = None
    act_delay: int = 0

    def build(self, env) -> CandidateEMAAction:
        return CandidateEMAAction(self, env)
