"""Train a Dex lunchbox task with mjlab's standard PPO pipeline.

Usage: python scripts/lunchbox/train.py Dex-Lunchbox-Lift-Wuji2 --env.scene.num-envs 2048
"""
import dex_supermimic.tasks.lunchbox  # noqa: F401  (registers the tasks)
from mjlab.scripts.train import main

if __name__ == "__main__":
    main()
