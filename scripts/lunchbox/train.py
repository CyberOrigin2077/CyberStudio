"""Train a Dex lunchbox task with mjlab's standard PPO pipeline.

Usage: python scripts/lunchbox/train.py Dex-Lunchbox-Lift-Wuji2 --env.scene.num-envs 2048

Warm start (M3 "-b"): DEX_INIT_ACTOR=<model.pt> copies that checkpoint's actor
(weights + observation normaliser) into the new run before training; the critic,
optimiser and iteration count start fresh, and the action noise is reset to the
run's init_std so the policy can still explore the new behaviour.
"""
import os

import torch

import dex_supermimic.tasks.lunchbox  # noqa: F401  (registers the tasks)
import mjlab.scripts.train as mjtrain
from mjlab.rl import MjlabOnPolicyRunner

INIT_ACTOR = os.environ.get("DEX_INIT_ACTOR")


class WarmStartRunner(MjlabOnPolicyRunner):
    def __init__(self, env, train_cfg, log_dir=None, device="cpu", **kw):
        super().__init__(env, train_cfg, log_dir, device, **kw)
        if not INIT_ACTOR:
            return
        self.load(INIT_ACTOR, load_cfg={"actor": True}, strict=True, map_location=device)
        self.current_learning_iteration = 0
        init_std = float(train_cfg.get("actor", {}).get("distribution_cfg", {}).get("init_std", 0)
                         or train_cfg.get("policy", {}).get("init_noise_std", 0) or 0.5)
        with torch.no_grad():
            for name, p in self.alg._raw_actor.named_parameters() if hasattr(self.alg, "_raw_actor") else []:
                if name.endswith("std_param"):
                    p.fill_(init_std)
        print(f"[INFO] warm start: actor from {INIT_ACTOR}, action std reset to {init_std}")


if INIT_ACTOR:
    mjtrain.MjlabOnPolicyRunner = WarmStartRunner

if __name__ == "__main__":
    mjtrain.main()
