"""ego 线训练入口：先注册 tasks/ego 的任务，再原样运行 scripts/lunchbox/train.py（不改那边的文件）。
usage: python scripts/ego/train.py Dex-Ego-Spray --env.scene.num-envs 4096 ..."""
import runpy, sys
from pathlib import Path
import dex_supermimic.tasks.ego  # noqa: F401
sys.argv[0] = str(Path(__file__).resolve().parents[1] / "lunchbox" / "train.py")
runpy.run_path(sys.argv[0], run_name="__main__")
