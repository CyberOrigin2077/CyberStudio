"""Finger grasp-synergy action (v5).

Action = [closure, residual_1..residual_N]:
  target = open + (closure + 1) / 2 * (grasp - open) + residual_scale * residual
One closure dimension moves all finger joints together from the open pose to a
squeeze pose; the residuals let the policy adjust individual joints. With plain
absolute joint targets centred on the open pose (v1-v4), holding a grasp needed
large, precise outputs on all 20 dimensions at once (ISSUE-020).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import torch
from mjlab.envs.mdp.actions import JointPositionActionCfg
from mjlab.envs.mdp.actions.actions import JointPositionAction


@dataclass(kw_only=True)
class GraspSynergyActionCfg(JointPositionActionCfg):
    grasp_pose: dict[str, float] = field(default_factory=dict)
    residual_scale: float = 0.3

    def build(self, env):
        return GraspSynergyAction(self, env)


class GraspSynergyAction(JointPositionAction):
    def __init__(self, cfg: GraspSynergyActionCfg, env):
        super().__init__(cfg=cfg, env=env)
        missing = [n for n in self._target_names if n not in cfg.grasp_pose]
        if missing:
            raise KeyError(f"grasp_pose missing joints: {missing}")
        self._open = self._entity.data.default_joint_pos[:, self._target_ids].clone()
        self._grasp = torch.tensor([cfg.grasp_pose[n] for n in self._target_names], device=self.device).expand_as(self._open).clone()
        self._action_dim = 1 + self._num_targets
        self._raw_actions = torch.zeros(self.num_envs, self._action_dim, device=self.device)

    def process_actions(self, actions: torch.Tensor):
        self._raw_actions[:] = actions
        closure = (actions[:, :1].clamp(-1.0, 1.0) + 1.0) / 2.0
        residual = actions[:, 1:] * self.cfg.residual_scale
        self._processed_actions = self._open + closure * (self._grasp - self._open) + residual
