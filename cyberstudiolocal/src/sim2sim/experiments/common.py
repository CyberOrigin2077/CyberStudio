"""实验入口共用的小工具：上游检出定位、血缘信息、目标序列、初态提取、并行 Deploy 回合。"""
from __future__ import annotations

import json
import os
import subprocess
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from .. import paths, rot
from ..bundle import Bundle, sha256_file

REPO = paths.root()                    # 数据根目录：源码检出里是仓库根目录，装成包时是平台的数据目录（见 sim2sim/paths.py）
DEFAULT_CHECKOUT = paths.upstream()
DEFAULT_CKPT = paths.third_party() / "weights" / "model_hand2_reorient_8000.pt"
SOURCE_JSON = paths.source_json()


def checkout_dir(arg: str | None = None) -> Path:
    return Path(arg or os.environ.get("SIM2SIM_UPSTREAM") or DEFAULT_CHECKOUT)


def research_lineage(path: Path) -> dict:
    """path 在 CyberResearch 仓库（根目录有 .cyberresearch 标记）里时，记录研究仓库的版本：commit、是否有未提交改动、
    未提交改动的摘要与相对上游原样版本改了哪些文件。不在研究仓库里时返回空。"""
    import hashlib

    def git(*a):
        try:
            r = subprocess.run(["git", "-C", str(path), *a], capture_output=True, text=True)
            return r.stdout if r.returncode == 0 else None
        except Exception:  # noqa: BLE001
            return None
    top = (git("rev-parse", "--show-toplevel") or "").strip()
    marker = Path(top) / ".cyberresearch" if top else None
    if not marker or not marker.exists():
        return {}
    meta = dict(ln.split("=", 1) for ln in marker.read_text().splitlines() if "=" in ln and not ln.startswith("#"))
    diff = git("diff", "HEAD") or ""
    untracked = [ln[3:] for ln in (git("status", "--porcelain") or "").splitlines() if ln.startswith("??")]
    changed = (git("diff", "--name-only", meta.get("upstream_tag", ""), "HEAD") or "").split()
    return {"research_repo": "CyberResearch", "research_commit": (git("rev-parse", "HEAD") or "").strip(),
            "research_dirty": bool(diff.strip() or untracked),
            "research_diff_sha256": hashlib.sha256(diff.encode()).hexdigest() if diff.strip() else None,
            "research_untracked": untracked[:20],
            "research_changed_vs_upstream": changed[:50],
            "upstream_base_commit": meta.get("upstream_commit")}


def upstream_lineage(checkout: Path, ckpt: Path) -> dict:
    def git(*a):
        try:
            return subprocess.run(["git", "-C", str(checkout), *a], capture_output=True, text=True).stdout.strip()
        except Exception:  # noqa: BLE001
            return None
    src = json.loads(SOURCE_JSON.read_text()) if SOURCE_JSON.exists() else {}
    out = {"upstream_repo": "CumulusAlpha/Dex-Supermimic", "upstream_commit": git("rev-parse", "HEAD"),
           "upstream_dirty": bool(git("status", "--porcelain", "--untracked-files=no")),
           "checkpoint": ckpt.name, "checkpoint_sha256": sha256_file(ckpt),
           "source_json_sha256": sha256_file(SOURCE_JSON) if SOURCE_JSON.exists() else None,
           "release_tag": src.get("checkpoint", {}).get("release_tag")}
    res = research_lineage(checkout)
    if res:    # 代码来自 CyberResearch：上游版本记原样基线，研究改动另记
        out.update(upstream_commit=res["upstream_base_commit"], upstream_dirty=None, **res)
    return out


def goal_lists(n_episodes: int, k: int, seed: int) -> np.ndarray:
    """每回合 k 个世界系均匀随机目标（SO(3) 均匀；与上游“标签系均匀”同分布）。"""
    rng = np.random.default_rng(seed)
    return np.stack([rot.random_quat_uniform(rng, k) for _ in range(n_episodes)])


def init_from_source(row_arrays: dict, row_meta: dict) -> dict:
    return {"qpos": row_arrays["qpos"][0], "qvel": row_arrays["qvel"][0],
            "mocap_pos": np.asarray(row_meta["mocap_pos"], dtype=np.float64).reshape(3),
            "mocap_quat": np.asarray(row_meta["mocap_quat"], dtype=np.float64).reshape(4)}


def load_source_pairs(src: Bundle, arm: str = "source", limit: int | None = None) -> list[dict]:
    """从 Source 产物包取每回合的初态与目标序列（目标优先用包里的 goals.npz）。"""
    goals = None
    gp = src.dir / "goals.npz"
    if gp.exists():
        with np.load(gp) as z:
            goals = z["goals"]
    out = []
    for row in src.episodes(arm)[:limit]:
        arr = src.arrays(row)
        g = goals[row["episode"]] if goals is not None else arr["goal"][[0]]
        out.append({"episode": row["episode"], "init": init_from_source(arr, row), "goals": g,
                    "source_meta": row})
    return out


# ------------------------------------------------------------------ Deploy 并行回合
_W: dict = {}


def _worker_init(model_path: str, profile: dict, perturb: dict | None, obs_delay: int, act_delay: int,
                 policy_kind: str, policy_path: str, threads: int, controller: dict | None = None):
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    from ..deploy.env import DeployEnv
    from ..deploy.policy import NumpyPolicy, OnnxPolicy
    _W["env"] = DeployEnv(model_path, profile, perturb=perturb, obs_delay=obs_delay, act_delay=act_delay,
                          controller=controller)
    _W["pol"] = OnnxPolicy(policy_path, threads=threads) if policy_kind == "onnx" else NumpyPolicy.from_npz(policy_path)


def _worker_run(job: dict) -> dict:
    from ..deploy.env import run_episode
    env = _W["env"]
    if job.get("seed") is not None:
        env.rng = np.random.default_rng(job["seed"])
    r = run_episode(env, _W["pol"], init=job.get("init"), goals=job.get("goals"), max_steps=job.get("max_steps"),
                    actions=job.get("actions"), ctrls=job.get("ctrls"), record_obs=job.get("record_obs", False))
    r["meta"]["episode"] = job["episode"]
    r["meta"]["perturbation"] = env.perturbation
    r["meta"]["controller"] = env.controller
    return r


def run_deploy_jobs(jobs: list[dict], *, model_path: Path, profile: dict, perturb: dict | None = None,
                    obs_delay: int = 0, act_delay: int = 0, policy_kind: str = "onnx", policy_path: Path,
                    workers: int = 4, threads: int = 1, controller: dict | None = None) -> list[dict]:
    """controller：候选控制器参数（controllers.ControllerCandidate.v1 的 params），None 即基线。"""
    if workers <= 1:
        _worker_init(str(model_path), profile, perturb, obs_delay, act_delay, policy_kind, str(policy_path), threads,
                     controller)
        return [_worker_run(j) for j in jobs]
    import multiprocessing as mp
    ctx = mp.get_context("spawn")
    with ProcessPoolExecutor(max_workers=workers, mp_context=ctx, initializer=_worker_init,
                             initargs=(str(model_path), profile, perturb, obs_delay, act_delay, policy_kind,
                                       str(policy_path), threads, controller)) as ex:
        return list(ex.map(_worker_run, jobs))


def find_bundle(run_id: str, roots: list[Path]) -> Bundle:
    """按 run_id 在若干根目录里找产物包（基线、候选比较等按 id 引用产物包时用）；也接受产物包目录路径。"""
    if (Path(run_id) / "manifest.json").exists():
        return Bundle(Path(run_id))
    for root in roots:
        p = Path(root) / run_id
        if (p / "manifest.json").exists():
            return Bundle(p)
    raise FileNotFoundError(f"找不到产物包 {run_id}（查找过：{', '.join(str(r) for r in roots)}）")
