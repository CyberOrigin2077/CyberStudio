"""Train a Dex lunchbox task with mjlab's standard PPO pipeline.

Usage: python scripts/lunchbox/train.py Dex-Lunchbox-Lift-Wuji2 --env.scene.num-envs 2048

Warm start (M3 "-b"): DEX_INIT_ACTOR=<model.pt> copies that checkpoint's actor
(weights + observation normaliser) into the new run before training; the critic,
optimiser and iteration count start fresh, and the action noise is reset to the
run's init_std so the policy can still explore the new behaviour.
DEX_CRITIC_WARMUP=N freezes the actor for the first N PPO updates so the fresh critic
can learn values first (2026-12-08: without it a warm-started actor loses its grasp
within ~50 iterations, even on its own task).
DEX_KEEP_STD=1 keeps the checkpoint's learned action std instead. (M3c believed a reset
destroyed the grasp; that was wrong -- the cause was the fresh critic. Keeping the std over four
warm starts let it grow to 1.5-2.6 on actions clipped to [-1, 1]: M3g, 2026-12-08. Do not use.)
DEX_STD_MAX=x clamps every action std to <= x after each PPO update (M3g).
"""
import os

import torch

import dex_supermimic.tasks.lunchbox  # noqa: F401  (registers the tasks)
import dex_supermimic.tasks.unbox  # noqa: F401  (unbox / tape-cut tasks)
import dex_supermimic.tasks.track  # noqa: F401  (route A generic tracking tasks)
import mjlab.scripts.train as mjtrain
from mjlab.rl import MjlabOnPolicyRunner

INIT_ACTOR = os.environ.get("DEX_INIT_ACTOR")
KEEP_STD = os.environ.get("DEX_KEEP_STD") == "1"
CRITIC_WARMUP = int(os.environ.get("DEX_CRITIC_WARMUP", "0"))
STD_MAX = float(os.environ.get("DEX_STD_MAX", "0"))


class WarmStartRunner(MjlabOnPolicyRunner):
    def __init__(self, env, train_cfg, log_dir=None, device="cpu", **kw):
        super().__init__(env, train_cfg, log_dir, device, **kw)
        if STD_MAX > 0:
            self._clamp_std_after_update(STD_MAX)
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
        n_reset = 0
        with torch.no_grad():
            for name, p in self.alg.actor.named_parameters():
                if name.endswith("std_param"):
                    p.fill_(init_std); n_reset += 1
        assert n_reset == 1, f"expected one std_param in the actor, found {n_reset}"  # M3g: the old path silently did nothing
        print(f"[INFO] warm start: actor from {INIT_ACTOR}, action std reset to {init_std} "
              f"(now {self.alg.actor.distribution.std_param.min().item():.3f}-{self.alg.actor.distribution.std_param.max().item():.3f})")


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


def _clamp_std_after_update(self, std_max):
    orig_update = self.alg.update
    sp = self.alg.actor.distribution.std_param

    def update(*a, **k):
        out = orig_update(*a, **k)
        with torch.no_grad():
            sp.clamp_(max=std_max)
        return out

    self.alg.update = update
    print(f"[INFO] action std clamped to <= {std_max} after every update")


WarmStartRunner._freeze_actor_for = _freeze_actor_for
WarmStartRunner._clamp_std_after_update = _clamp_std_after_update

if INIT_ACTOR or STD_MAX > 0:
    mjtrain.MjlabOnPolicyRunner = WarmStartRunner

if __name__ == "__main__":
    mjtrain.main()
