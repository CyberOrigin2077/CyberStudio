"""Train a Dex lunchbox task with mjlab's standard PPO pipeline.

Usage: python scripts/lunchbox/train.py Dex-Lunchbox-Lift-Wuji2 --env.scene.num-envs 2048

Warm start (M3 "-b"): DEX_INIT_ACTOR=<model.pt> copies that checkpoint's actor
(weights + observation normaliser) into the new run before training; the critic,
optimiser and iteration count start fresh, and the action noise is reset to the
run's init_std so the policy can still explore the new behaviour.
DEX_CRITIC_WARMUP=N freezes the actor for the first N PPO updates so the fresh critic
can learn values first (2026-12-08: without it a warm-started actor loses its grasp
within ~50 iterations, even on its own task).
DEX_KEEP_STD=1 keeps the checkpoint's learned action std instead (M3c: resetting
a 0.1-0.5 learned std to 0.5 destroyed the warm-started grasp in iteration 1).
"""
import os

import torch

import dex_supermimic.tasks.lunchbox  # noqa: F401  (registers the tasks)
import mjlab.scripts.train as mjtrain
from mjlab.rl import MjlabOnPolicyRunner

INIT_ACTOR = os.environ.get("DEX_INIT_ACTOR")
KEEP_STD = os.environ.get("DEX_KEEP_STD") == "1"
CRITIC_WARMUP = int(os.environ.get("DEX_CRITIC_WARMUP", "0"))


class WarmStartRunner(MjlabOnPolicyRunner):
    def __init__(self, env, train_cfg, log_dir=None, device="cpu", **kw):
        super().__init__(env, train_cfg, log_dir, device, **kw)
        if not INIT_ACTOR:
            return
        self.load(INIT_ACTOR, load_cfg={"actor": True}, strict=True, map_location=device)
        self.current_learning_iteration = 0
        if CRITIC_WARMUP > 0:
            self._freeze_actor_for(CRITIC_WARMUP)
        if KEEP_STD:
            print(f"[INFO] warm start: actor from {INIT_ACTOR}, learned action std kept")
            return
        init_std = float(train_cfg.get("actor", {}).get("distribution_cfg", {}).get("init_std", 0)
                         or train_cfg.get("policy", {}).get("init_noise_std", 0) or 0.5)
        with torch.no_grad():
            for name, p in self.alg._raw_actor.named_parameters() if hasattr(self.alg, "_raw_actor") else []:
                if name.endswith("std_param"):
                    p.fill_(init_std)
        print(f"[INFO] warm start: actor from {INIT_ACTOR}, action std reset to {init_std}")


def _freeze_actor_for(self, n_updates):
    actor = self.alg.actor
    params = [p for p in actor.parameters()]
    saved = [p.requires_grad for p in params]
    for p in params:
        p.requires_grad_(False)
    orig_update = self.alg.update
    count = {"n": 0}

    def update(*a, **k):
        out = orig_update(*a, **k)
        count["n"] += 1
        if count["n"] == n_updates:
            for p, r in zip(params, saved):
                p.requires_grad_(r)
            self.alg.update = orig_update
            print(f"[INFO] critic warm-up done after {n_updates} updates: actor unfrozen")
        return out

    self.alg.update = update
    print(f"[INFO] warm start: actor frozen for the first {n_updates} updates (critic warm-up)")


WarmStartRunner._freeze_actor_for = _freeze_actor_for

if INIT_ACTOR:
    mjtrain.MjlabOnPolicyRunner = WarmStartRunner

if __name__ == "__main__":
    mjtrain.main()
