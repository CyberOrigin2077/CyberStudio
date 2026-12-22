"""
Mimic backend: physics training and evaluation with CyberMimic (MuJoCo Warp + PPO, reference tracking).

Training needs Linux and an NVIDIA GPU, so version 0 of this backend does not launch anything. It does two things
that are safe to do anywhere: it writes down the exact commands for a skill (`plan`), and it reads the evaluator's
output back in (`parse_eval_log`) so a physics result can be recorded next to the skill with the right evidence label.
"""

import ast
import os
import platform
import re
import shutil
from pathlib import Path
from typing import List, Optional, Tuple

from ..engine import HUB, PracticeReport
from ..paths import PACKAGE_ROOT
from ..skillpack import sha256_file
from .base import BackendUnavailable, PracticeBackend, register

_SUMMARY_RE = re.compile(
    r"^(?P<mode>[A-Za-z_]+): n (?P<n>\d+) \| causes (?P<causes>\{.*?\}) \| success (?P<success>[0-9.]+) \| "
    r"obj err max median (?P<obj_med>[0-9.]+) mm p95 (?P<obj_p95>[0-9.]+) \| (?P<detail>.*) \| "
    r"return median (?P<ret>-?[0-9.]+) \| start k median (?P<k>-?[0-9.]+)\s*$"
)
_TERMS_RE = re.compile(r"^(?P<mode>[A-Za-z_]+) terms \(mean per episode\): (?P<terms>.*)$")


def mimic_root() -> Optional[Path]:
    """`CYBERSTUDIO_MIMIC_ROOT`, else the CyberMimic folder next to this checkout."""
    env = os.environ.get("CYBERSTUDIO_MIMIC_ROOT")
    candidates = [Path(env).expanduser()] if env else []
    candidates.append(PACKAGE_ROOT.parent.parent / "CyberMimic")
    for c in candidates:
        if (c / "pyproject.toml").exists() and (c / "scripts" / "cyberdex" / "eval_track.py").exists():
            return c.resolve()
    return None


def parse_eval_log(text: str) -> List[dict]:
    """Read the lines `scripts/cyberdex/eval_track.py` prints: one summary per mode, plus its reward terms."""
    modes: List[dict] = []
    by_mode = {}
    for raw in text.splitlines():
        line = raw.strip()
        m = _SUMMARY_RE.match(line)
        if m:
            causes = ast.literal_eval(m["causes"])
            n = int(m["n"])
            entry = {
                "mode": m["mode"], "n": n, "causes": causes,
                "success_rate_pct": round(100.0 * float(m["success"]), 1),
                "successes": int(causes.get("success", 0)),
                "obj_err_max_median_mm": float(m["obj_med"]), "obj_err_max_p95_mm": float(m["obj_p95"]),
                "detail": m["detail"], "return_median": float(m["ret"]), "start_k_median": float(m["k"]), "terms": {},
            }
            modes.append(entry)
            by_mode[entry["mode"]] = entry
            continue
        t = _TERMS_RE.match(line)
        if t and t["mode"] in by_mode:
            for part in t["terms"].split(", "):
                name, _, val = part.rpartition(" ")
                try:
                    by_mode[t["mode"]]["terms"][name] = float(val)
                except ValueError:
                    pass
    return modes


def training_plan(skill_id: str, num_envs: int = 2048, eval_n: int = 1024) -> dict:
    pkg = HUB.get(skill_id)
    if pkg is None:
        raise ValueError(f"Unknown skill '{skill_id}'. Available: {list(HUB)}")
    train = pkg.manifest.get("training")
    if not train or train.get("backend") != "mimic":
        raise ValueError(
            f"'{skill_id}' has no physics training task yet. Skills with one: "
            f"{[s for s, p in HUB.items() if (p.manifest.get('training') or {}).get('backend') == 'mimic']}"
        )
    task = train["task_id"]
    # Each line of tasks in CyberMimic keeps its own data folder, trainer and evaluator. The defaults are the tracking line.
    ref_dir = train.get("reference_dir", "tasks/track/data")
    train_script = train.get("train_script", "scripts/lunchbox/train.py")
    eval_script = train.get("eval_script", "scripts/cyberdex/eval_track.py")
    extra = "".join(f" {k}={v}" for k, v in (train.get("eval_env") or {}).items())
    kinematic = (pkg.manifest.get("reference") or {}).get("evidence") == "kinematic_reference"
    root = mimic_root()
    in_sync = None
    if root is not None and pkg.reference_path is not None:
        src = root / "src" / "dex_supermimic" / Path(ref_dir) / train["reference_file"]
        in_sync = src.exists() and sha256_file(src) == sha256_file(pkg.reference_path)
    log = f"eval_{task}.log"
    return {
        "skill_id": skill_id, "backend": "mimic", "task_id": task, "reference_file": train["reference_file"],
        "episode_s": train.get("episode_s"),
        "requires": "Linux, an NVIDIA GPU with CUDA, and uv. Not runnable on macOS or on a machine without a GPU.",
        "mimic_root": str(root) if root else None,
        "reference_in_sync": in_sync,
        "steps": [
            {"what": "Install CyberMimic", "cmd": "uv sync"},
            {"what": ("Run the reference with zero residual. It is motion only, so expect it to fall short: this is the baseline the policy has to beat"
                      if kinematic else "Check that the teacher reference tracks with zero residual"),
             "cmd": f"TASK={task}{extra} MODES=nominal N=256 uv run python {eval_script}"},
            {"what": "Train the tracking policy (PPO)",
             "cmd": f"uv run python {train_script} {task} --env.scene.num-envs {num_envs}"},
            {"what": "Evaluate the trained policy, nominal and randomized",
             "cmd": f"TASK={task} CKPT=<checkpoint.pt>{extra} MODES=nominal,train N={eval_n} uv run python {eval_script} | tee {log}"},
            {"what": "Record the result in the body's workspace", "cmd": f"cyberstudio ingest-eval --skill {skill_id} --log {log} --checkpoint <checkpoint.pt>"},
        ],
        "evidence_after_ingest": "policy_evaluation",
    }


class MimicBackend(PracticeBackend):
    name = "mimic"
    evidence = "policy_evaluation"
    summary = "CyberMimic physics training and evaluation on a CUDA machine. Version 0 plans the run and ingests its result."

    def available(self) -> Tuple[bool, str]:
        if mimic_root() is None:
            return False, "CyberMimic was not found (set CYBERSTUDIO_MIMIC_ROOT)."
        if platform.system() != "Linux" or shutil.which("nvidia-smi") is None:
            return False, "Training needs Linux and an NVIDIA GPU; this machine has neither or only one of them."
        return False, "Launching training jobs from here is not implemented yet; use the plan and ingest-eval."

    def estimate(self, skill_id: str, rounds: int, trials_per_round: int) -> dict:
        return {"sim_trials": 0, "cost_usd": 0.0, "note": "GPU time is not metered by this build."}

    def plan(self, skill_id: str) -> dict:
        return training_plan(skill_id)

    def run(self, skill_id: str, body_name: str, rounds: int, trials_per_round: int, budget_usd: float,
            human_demo_boost: float, seed: Optional[int]) -> PracticeReport:
        _, reason = self.available()
        raise BackendUnavailable(
            f"The mimic backend does not run practice from this machine. {reason} "
            f"Run `cyberstudio plan {skill_id}` for the exact commands, then `cyberstudio ingest-eval` with the evaluator's output."
        )


register(MimicBackend())
