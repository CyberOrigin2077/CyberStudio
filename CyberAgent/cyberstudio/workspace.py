"""
Hackable Physical Workspace manager:
  workspaces/<name>/
    BODY.yaml
    MEMORY.md
    state.json
    skills/<skill_id>/{SKILL.md, policy.json, eval_cert.json, chain_report.json, physics_eval.json}
    clips/<timestamp>-<label>.webm
"""

import hashlib
import json
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional

from .backends import get_backend
from .backends.mimic import parse_eval_log
from .certs import ATTRIBUTION_NOTE, agent_block
from .engine import (
    CYBERHUB_SKILLS, HUB, POLICY_ORDER, POSES, STAGE_BY_ID, STAGE_IDS, STAGES, SURROGATE_GATE_PCT, TASK_ID,
    BudgetExceeded, PracticeReport, build_stage_trajectory, clamp_joints, simulate_tactile_raw_adc,
)
from .paths import HOME, REAL_QUEUE_ROOT, WORKSPACES_ROOT
from . import vocab
from .skillpack import EVIDENCE_LEVELS

PROJECT_ROOT = HOME
MAX_CLIP_BYTES = 64 * 1024 * 1024

EMBODIMENT = "2 x CyberDex v1 (23-DoF per hand)"


def default_body_yaml(name: str) -> str:
    return f"""# CyberStudio Physical Body Specification
name: {name}
embodiment: {EMBODIMENT}
hands: [left, right]
dof_per_hand: 23  # 21 finger DoF + 2-DoF wrist (q in R^23 per hand, J0-J22)
actuation: tendon-driven
runtime_mode: Virtual CyberDex (Simulation)
real_eval: local ticket only  # no remote lab is connected in this build

roles:
  right: tool hand (utility knife, glue gun, tree)
  left: support hand (steadies the box and the base)

tactile_interface:
  device: CyberGlove
  channels_per_hand: 11  # 5 fingertips + 6 palm regions
  sampling_hz: 200
  signal_type: raw_24bit_signed_adc
  tactile_calibrated_force: false

safety_constraints:
  local_safety_authority: true
  thumb_cmc_j2_range_deg: [-90.0, 0.0]
  thumb_cmc_j3_range_deg: [-55.0, 5.0]
  max_joint_velocity_deg_s: 360.0
  tool_interlock: check tool state, power and temperature before any tool action
"""


def default_memory_md(name: str) -> str:
    ts = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
    return f"""# Physical Memory — {name} ({EMBODIMENT})

> Living physical experience log maintained by CyberAgent and CyberPhysics-Diag.
> Human-readable, git-friendly, and directly editable.

## Identity & Baseline
- **Adopted:** {ts}
- **Body:** two Virtual CyberDex v1 hands, 23-DoF each (J0–J1 wrist, J2–J6 thumb, J7–J22 four fingers)
- **Tactile Semantics:** 11-ch/hand 200 Hz raw 24-bit ADC contact observations (`tactile_calibrated_force: false`)
- **Current task:** Assembling Christmas — sealed carton to standing tree, 12 stages, no reset

## Learned Physical Lessons & Failure Memories
- **[{ts}] Initialization:** Both hands calibrated within safe joint limits. No practice yet.
"""


def skill_markdown(skill: dict, installed_at: str) -> str:
    fails = "\n".join(f"- {m}" for m in skill["failure_modes"])
    chs = ", ".join(skill["tactile_focus"])
    stage_lines = "\n".join(
        f"{STAGE_BY_ID[sid]['idx']:02d}. **{STAGE_BY_ID[sid]['label']}** ({STAGE_BY_ID[sid]['group']}) — "
        f"right: `{' → '.join(STAGE_BY_ID[sid]['right'])}`, left: `{' → '.join(STAGE_BY_ID[sid]['left'])}`"
        for sid in skill["stages"]
    )
    policies = ""
    if skill["kind"] == "task":
        policies = "\n## Policies (run back to back, no reset)\n" + "\n".join(
            f"{i + 1}. `{sid}` — {CYBERHUB_SKILLS[sid]['description']}" for i, sid in enumerate(skill["policies"])
        ) + "\n"
    evidence_lines = "\n".join(f"- `{lvl}`: {EVIDENCE_LEVELS[lvl]}" for lvl in skill.get("evidence", []))
    ref = skill.get("reference")
    if ref:
        evidence_lines += (
            f"\n\nThe reference covers stages: {', '.join(ref.get('covers_stages', [])) or 'none of the 12'}. {ref.get('note', '')}"
        )
    train = skill.get("training")
    training = (
        f"Backend `{train['backend']}`, task `{train['task_id']}`. Run `cyberstudio plan {skill['id']}` for the exact commands."
        if train else "No physics training task is attached to this skill yet."
    )
    return f"""# Physical Skill: {skill['name']} (`{skill['id']}`)

- **Category:** {skill['category']}
- **Embodiment:** {skill['embodiment']}
- **Mode:** {skill['reset_mode']}
- **Installed:** {installed_at}
- **Primary Tactile Channels (raw ADC, 200 Hz):** `{chs}`

## Task Objective
{skill['description']}

## Stages
{stage_lines or "None of the 12 stages of the task. This skill stands alone."}
{policies}
## Known Physical Failure Modes (CyberPhysics-Diag Watchlist)
{fails}

## Evidence This Package Carries
{evidence_lines}

## Physics Training
{training}

## Verification Protocol (CyberPhysics-Eval)
1. Surrogate gate: at least {SURROGATE_GATE_PCT:.0f}% over at least 200 practice runs from a fixed start. This shows the loop works, nothing more.
2. Physics evaluation: train and evaluate the policy in simulation, then record it with `cyberstudio ingest-eval`.
3. Real hardware: only a run on a physical CyberDex counts. A real-robot test package is a request, not a result.
"""


class PhysicalWorkspace:
    def __init__(self, name: str = "adam") -> None:
        self.slug = "".join(c for c in name.lower().strip() if c.isalnum() or c in "-_") or "adam"
        self.display_name = name.strip() or "Adam"
        self.dir = WORKSPACES_ROOT / self.slug
        self.skills_dir = self.dir / "skills"
        self.body_path = self.dir / "BODY.yaml"
        self.memory_path = self.dir / "MEMORY.md"
        self.state_path = self.dir / "state.json"

    def ensure_initialized(self) -> Dict[str, Any]:
        self.skills_dir.mkdir(parents=True, exist_ok=True)
        REAL_QUEUE_ROOT.mkdir(parents=True, exist_ok=True)
        if not self.body_path.exists():
            self.body_path.write_text(default_body_yaml(self.display_name), encoding="utf-8")
        if not self.memory_path.exists():
            self.memory_path.write_text(default_memory_md(self.display_name), encoding="utf-8")
        if not self.state_path.exists():
            init_q = POSES["open"]
            state = {
                "name": self.display_name,
                "slug": self.slug,
                "embodiment": EMBODIMENT,
                "status": "online",
                "active_skill": None,
                "current_pose_name": "open",
                "joints_deg": init_q,
                "joints_deg_left": init_q,
                "trajectory": [init_q],
                "trajectory_left": [init_q],
                "stage_track": [],
                "trajectory_id": 1,
                "glove_visible": True,
                "tactile_adc": simulate_tactile_raw_adc(init_q),
                "tactile_adc_left": simulate_tactile_raw_adc(init_q),
                "tactile_calibrated_force": False,
                "installed_skills": [],
                "saved_methods": [],
                "practice_runs": 0,
                "total_sim_trials": 0,
                "budget_used_usd": 0.0,
                "budget_limit_usd": 30.0,
                "last_report": None,
                "real_eval_tickets": [],
                "chat_log": [
                    {
                        "role": "agent",
                        "ts": time.strftime("%H:%M", time.localtime()),
                        "text": (
                            f"Hi, I'm {self.display_name}: two Virtual CyberDex v1 hands, 23-DoF each. "
                            "My task is Assembling Christmas: take a sealed carton, cut the tape, open the flaps, "
                            "pour the parts, glue the base and stand the tree up. 12 stages, no reset. "
                            "Tell me to practice it overnight and I will show you where the chain breaks."
                        ),
                    }
                ],
                "updated_at": time.time(),
            }
            self.save_state(state)
            self.install_skill(TASK_ID)
        return self.load_state()

    def load_state(self) -> Dict[str, Any]:
        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        # Workspaces created by an earlier version have a single hand and other skills.
        state.setdefault("joints_deg_left", POSES["open"])
        state.setdefault("trajectory_left", [state["joints_deg_left"]])
        state.setdefault("stage_track", [])
        state.setdefault("tactile_adc_left", simulate_tactile_raw_adc(state["joints_deg_left"]))
        state.setdefault("saved_methods", [])
        state["installed_skills"] = [s for s in state.get("installed_skills", []) if s in CYBERHUB_SKILLS]
        if state.get("active_skill") not in CYBERHUB_SKILLS:
            state["active_skill"] = None
        return state

    def save_state(self, state: Dict[str, Any]) -> None:
        state["updated_at"] = time.time()
        # Written beside it and moved into place, so that a request reading it meanwhile never sees half a file.
        fresh = self.state_path.with_name(f"state.{os.getpid()}-{threading.get_ident()}.tmp")
        fresh.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(fresh, self.state_path)

    def read_file(self, rel_path: str) -> str:
        target = (self.dir / rel_path).resolve()
        if not str(target).startswith(str(self.dir.resolve())):
            raise ValueError("Path escapes workspace")
        return target.read_text(encoding="utf-8")

    def write_file(self, rel_path: str, content: str) -> None:
        target = (self.dir / rel_path).resolve()
        if not str(target).startswith(str(self.dir.resolve())):
            raise ValueError("Path escapes workspace")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    def append_memory(self, heading: str, bullets: List[str]) -> None:
        ts = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
        block = f"\n### [{ts}] {heading}\n" + "\n".join(f"- {b}" for b in bullets) + "\n"
        with self.memory_path.open("a", encoding="utf-8") as fh:
            fh.write(block)

    def install_skill(self, skill_id: str) -> Dict[str, Any]:
        if skill_id not in CYBERHUB_SKILLS:
            raise ValueError(f"Unknown CyberHub skill: {skill_id}")
        skill = CYBERHUB_SKILLS[skill_id]
        sdir = self.skills_dir / skill_id
        sdir.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
        (sdir / "SKILL.md").write_text(skill_markdown(skill, ts), encoding="utf-8")
        if not (sdir / "policy.json").exists():
            (sdir / "policy.json").write_text(
                json.dumps({"skill_id": skill_id, "status": "installed_untrained", "params": []}, indent=2),
                encoding="utf-8",
            )
        state = self.load_state()
        if skill_id not in state["installed_skills"]:
            state["installed_skills"].append(skill_id)
            self.append_memory(
                f"Installed CyberHub Skill `{skill_id}`",
                [f"Embodiment requirement: {skill['embodiment']}", f"Mode: {skill['reset_mode']}"],
            )
        self.save_state(state)
        return skill

    def set_pose(
        self, pose_name: Optional[str] = None, joints_deg: Optional[List[float]] = None, hand: str = "both",
    ) -> Dict[str, Any]:
        hand = (hand or "both").lower()
        if hand not in ("right", "left", "both"):
            raise ValueError("hand must be 'right', 'left' or 'both'")
        state = self.load_state()
        if joints_deg is not None:
            q, warnings = clamp_joints(joints_deg)
            label = pose_name or "custom_q23"
        else:
            key = (pose_name or "open").lower().replace("-", "_").replace(" ", "_")
            if key not in POSES:
                raise ValueError(f"Unknown pose '{pose_name}'. Available: {list(POSES.keys())}")
            q, warnings = clamp_joints(POSES[key])
            label = key
        if hand in ("right", "both"):
            state["joints_deg"] = q
            state["tactile_adc"] = simulate_tactile_raw_adc(q)
        if hand in ("left", "both"):
            state["joints_deg_left"] = q
            state["tactile_adc_left"] = simulate_tactile_raw_adc(q)
        state["current_pose_name"] = label
        state["trajectory"] = [state["joints_deg"]]
        state["trajectory_left"] = [state["joints_deg_left"]]
        state["stage_track"] = []
        state["trajectory_id"] = int(state.get("trajectory_id", 1)) + 1
        self.save_state(state)
        return {"pose": label, "hand": hand, "joints_deg": q, "warnings": warnings}

    def play_stage(self, stage: Optional[str] = None) -> Dict[str, Any]:
        """Replay one stage, one stage group, one policy, or the full 12-stage run on both hands."""
        key = str(stage or "all").strip().lower().replace("_", "-").replace(" ", "-")
        groups = {g.lower(): [s["id"] for s in STAGES if s["group"] == g] for g in ("Unbox", "Glue", "Assemble")}
        if key in ("all", "full", TASK_ID):
            ids = list(STAGE_IDS)
        elif key in groups:
            ids = groups[key]
        elif key in STAGE_BY_ID:
            ids = [key]
        elif key in POLICY_ORDER:
            ids = list(CYBERHUB_SKILLS[key]["stages"])
        elif key.isdigit() and 1 <= int(key) <= len(STAGES):
            ids = [STAGE_IDS[int(key) - 1]]
        else:
            raise ValueError(f"Unknown stage '{stage}'. Use a stage id {STAGE_IDS}, 1-12, Unbox/Glue/Assemble, or 'all'.")
        traj = build_stage_trajectory(ids)
        state = self.load_state()
        state["trajectory"] = traj["right"]
        state["trajectory_left"] = traj["left"]
        state["stage_track"] = traj["stage_track"]
        state["joints_deg"] = traj["right"][-1]
        state["joints_deg_left"] = traj["left"][-1]
        focus = STAGE_BY_ID[ids[-1]]["tactile_focus"]
        mid = len(traj["right"]) // 2
        state["tactile_adc"] = simulate_tactile_raw_adc(traj["right"][mid], focus)
        state["tactile_adc_left"] = simulate_tactile_raw_adc(traj["left"][mid], focus)
        state["current_pose_name"] = "stage:" + (ids[0] if len(ids) == 1 else key)
        state["trajectory_id"] = int(state.get("trajectory_id", 1)) + 1
        self.save_state(state)
        return {"stages": ids, "frames": len(traj["right"]), "stage_track": traj["stage_track"]}

    def practice(
        self, skill_id: str = TASK_ID, rounds: int = 4, trials_per_round: int = 240,
        budget_usd: float = 15.0, human_demo_boost: float = 0.0, seed: Optional[int] = None, backend: str = "surrogate",
        agent: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Run a practice within this body's budget and record it. Refuses before any trial runs if it cannot be paid for.
        `agent` is what the caller says about itself; it goes on the certificate and changes nothing about the run."""
        engine = get_backend(backend)
        state = self.load_state()
        limit = float(state.get("budget_limit_usd", 30.0))
        left = max(0.0, round(limit - float(state.get("budget_used_usd", 0.0)), 2))
        est = engine.estimate(skill_id, rounds, trials_per_round)
        if est["cost_usd"] > left:
            raise BudgetExceeded(
                f"This practice needs about ${est['cost_usd']:.2f}, but only ${left:.2f} of the ${limit:.2f} practice budget is left. "
                f"Raise budget_limit_usd in workspaces/{self.slug}/state.json to keep practicing."
            )
        report = engine.run(
            skill_id=skill_id, body_name=self.display_name, rounds=rounds, trials_per_round=trials_per_round,
            budget_usd=budget_usd, human_demo_boost=human_demo_boost, seed=seed,
        )
        return self.record_practice(report, agent=agent)

    def record_practice(self, report: PracticeReport, agent: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        skill = self.install_skill(report.skill_id)
        sdir = self.skills_dir / report.skill_id
        directed_by = agent_block(agent)
        policy_doc: Dict[str, Any] = {
            "skill_id": report.skill_id,
            "trained_at": report.timestamp_utc,
            "sim_success_rate": report.final_success_rate,
        }
        cert_doc: Dict[str, Any] = {
            "schema": "cyberstudio.cert/v1",
            "evaluator": f"CyberPhysics-Eval · {report.backend} gate",
            "backend": report.backend,
            "evidence": report.evidence,
            "evidence_meaning": EVIDENCE_LEVELS.get(report.evidence, ""),
            "seed": report.seed,
            "config": report.config,
            "code_sha256": report.code_sha256,
            "result_sha256": report.result_sha256,
            "reproduce": f"cyberstudio verify workspaces/{self.slug}/skills/{report.skill_id}/eval_cert.json",
            "skill_id": report.skill_id,
            "skill_version": skill.get("version"),
            "skill_author": skill.get("author"),
            "agent": directed_by,
            "attribution_note": ATTRIBUTION_NOTE,
            "body": f"{self.display_name} · {EMBODIMENT}",
            "sim_trials": report.total_sim_trials,
            "initial_success_rate_pct": report.initial_success_rate,
            "final_success_rate_pct": report.final_success_rate,
            "fast_gate": report.cyberphysics_fast_gate,
            "tactile_calibrated_force": False,
            "cert_sha256": report.cert_sha256,
            "timestamp_utc": report.timestamp_utc,
        }
        bullets = [
            f"Backend `{report.backend}` · evidence `{report.evidence}` · seed {report.seed}",
            f"Directed by (declared): {directed_by['model'] or 'model not declared'} via {directed_by['client'] or directed_by['via']}",
            f"Practice trials: {report.total_sim_trials:,} across {report.rounds} rounds (est. ${report.estimated_cost_usd:.2f})",
        ]
        chain_summary = None
        if report.chain:
            ch = report.chain
            policy_doc["policies"] = report.policies
            cert_doc["chain_rounds"] = [
                {"label": r["label"], "successes": r["chain_successes"], "runs": r["chain_runs"], "success_rate_pct": r["success_rate"]}
                for r in ch["rounds"]
            ]
            cert_doc["fixed_start"] = ch["fixed_start"]
            cert_doc["randomized_start"] = ch["randomized_start"]
            (sdir / "chain_report.json").write_text(json.dumps(ch, indent=2, ensure_ascii=False), encoding="utf-8")
            bullets += [f"Round {r['round_idx']} · {r['label']}: {r['chain_successes']}/{r['chain_runs']} full runs ({r['success_rate']}%)" for r in ch["rounds"]]
            bullets += [
                f"Randomized start after round 4: {ch['randomized_start']['successes']}/{ch['randomized_start']['runs']} ({ch['randomized_start']['success_rate']}%)",
                f"CyberPhysics-Diag: {report.dominant_failure}",
                f"Still open: {ch['residual_failure']}",
                "Methods kept for the next task: " + ", ".join(f"`{k}`" for k in ch["saved_methods"]),
            ]
            chain_summary = {
                "stage_labels": ch["stage_labels"],
                "runs_per_eval": ch["runs_per_eval"],
                "more_training_delta_pp": ch["more_training_delta_pp"],
                "eval_noise_pp": ch["eval_noise_pp"],
                "rounds": [
                    {k: r[k] for k in ("round_idx", "label", "success_rate", "chain_successes", "chain_runs", "stage_done", "breaks", "training_trials")}
                    for r in ch["rounds"]
                ],
                "handoff_diagnosis": ch["handoff_diagnosis"][:3],
                "policy_alone_pct": ch["policy_alone_pct"],
                "fixed_start": ch["fixed_start"],
                "randomized_start": ch["randomized_start"],
                "residual_failure": ch["residual_failure"],
                "saved_methods": list(ch["saved_methods"].keys()),
            }
        else:
            policy_doc["best_params"] = report.best_params
            bullets.append(f"CyberPhysics-Diag dominant failure: {report.dominant_failure}")
        bullets += [
            f"Gate: {report.cyberphysics_fast_gate} (cert `{report.cert_sha256}`)",
            f"Human-in-the-loop request: {report.recommended_human_demo}",
        ]
        (sdir / "policy.json").write_text(json.dumps(policy_doc, indent=2), encoding="utf-8")
        (sdir / "eval_cert.json").write_text(json.dumps(cert_doc, indent=2), encoding="utf-8")
        self.append_memory(
            f"Autonomous Practice · `{report.skill_id}` ({report.initial_success_rate}% -> {report.final_success_rate}%)",
            bullets,
        )

        state = self.load_state()
        state["active_skill"] = report.skill_id
        state["practice_runs"] = int(state.get("practice_runs", 0)) + 1
        state["total_sim_trials"] = int(state.get("total_sim_trials", 0)) + report.total_sim_trials
        state["budget_used_usd"] = round(float(state.get("budget_used_usd", 0.0)) + report.estimated_cost_usd, 2)
        state["trajectory"] = report.trajectory_frames
        state["trajectory_left"] = report.trajectory_frames_left
        state["stage_track"] = report.stage_track
        state["trajectory_id"] = int(state.get("trajectory_id", 1)) + 1
        state["joints_deg"] = report.trajectory_frames[-1]
        state["joints_deg_left"] = report.trajectory_frames_left[-1]
        state["current_pose_name"] = "stage:" + report.skill_id
        state["tactile_adc"] = report.final_tactile_adc
        state["tactile_adc_left"] = report.final_tactile_adc_left
        if chain_summary:
            state["saved_methods"] = sorted(set(state.get("saved_methods", [])) | set(chain_summary["saved_methods"]))
        state["last_report"] = {
            "skill_id": report.skill_id,
            "skill_name": report.skill_name,
            "kind": report.kind,
            "rounds": report.rounds,
            "total_sim_trials": report.total_sim_trials,
            "initial_success_rate": report.initial_success_rate,
            "final_success_rate": report.final_success_rate,
            "improvement_pp": report.improvement_pp,
            "estimated_cost_usd": report.estimated_cost_usd,
            "dominant_failure": report.dominant_failure,
            "recommended_human_demo": report.recommended_human_demo,
            "cyberphysics_fast_gate": report.cyberphysics_fast_gate,
            "history": report.history,
            "chain": chain_summary,
            "cert_sha256": report.cert_sha256,
            "backend": report.backend,
            "evidence": report.evidence,
            "seed": report.seed,
            "config": report.config,
            "skill_author": skill.get("author"),
            "agent": directed_by,
            "timestamp_utc": report.timestamp_utc,
        }
        self.save_state(state)
        return state["last_report"]

    def ingest_eval(self, skill_id: str, log_text: str, checkpoint: Optional[str] = None) -> Dict[str, Any]:
        """Record a physics evaluation that ran elsewhere, from the output of CyberMimic's `eval_track.py`."""
        if skill_id not in CYBERHUB_SKILLS:
            raise ValueError(f"Unknown CyberHub skill: {skill_id}")
        modes = parse_eval_log(log_text)
        if not modes:
            raise ValueError("No evaluation summary found. Expected the lines printed by scripts/cyberdex/eval_track.py.")
        train = HUB[skill_id].manifest.get("training") or {}
        self.install_skill(skill_id)
        doc = {
            "schema": "cyberstudio.eval/v1",
            "skill_id": skill_id,
            "backend": "mimic",
            "evidence": "policy_evaluation" if checkpoint else "teacher_replay",
            "task_id": train.get("task_id"),
            "checkpoint": checkpoint,
            "modes": modes,
            "log_sha256": hashlib.sha256(log_text.encode("utf-8")).hexdigest(),
            "ingested_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "note": "Parsed from an evaluator log. The run was not repeated on this machine.",
        }
        if not checkpoint:
            doc["note"] += " No checkpoint was named, so this is recorded as the zero-residual reference run, not a policy."
        (self.skills_dir / skill_id / "physics_eval.json").write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
        self.append_memory(
            f"Physics evaluation ingested · `{skill_id}` ({doc['task_id']})",
            [f"Evidence `{doc['evidence']}`, log `{doc['log_sha256'][:16]}`"] + [
                f"{m['mode']}: {m['successes']}/{m['n']} ({m['success_rate_pct']}%), object error max median {m['obj_err_max_median_mm']} mm, causes {m['causes']}"
                for m in modes
            ],
        )
        state = self.load_state()
        state.setdefault("physics_evals", {})[skill_id] = {
            k: doc[k] for k in ("evidence", "task_id", "checkpoint", "log_sha256", "ingested_utc")
        }
        state["physics_evals"][skill_id]["modes"] = [
            {k: m[k] for k in ("mode", "n", "successes", "success_rate_pct", "obj_err_max_median_mm")} for m in modes
        ]
        self.save_state(state)
        return doc

    def save_clip(self, data: bytes, label: str = "practice", ext: str = "webm") -> Dict[str, Any]:
        """Store a clip recorded by the workspace page. The page burns the kind of evidence into every frame."""
        if not data:
            raise ValueError("Empty clip")
        if len(data) > MAX_CLIP_BYTES:
            raise ValueError(f"Clip is larger than {MAX_CLIP_BYTES // (1024 * 1024)} MB")
        ext = ext if ext in ("webm", "mp4") else "webm"
        safe = re.sub(r"[^a-z0-9-]+", "-", label.lower()).strip("-")[:40] or "practice"
        clips = self.dir / "clips"
        clips.mkdir(parents=True, exist_ok=True)
        name = f"{time.strftime('%Y%m%d-%H%M%S', time.gmtime())}-{safe}.{ext}"
        (clips / name).write_bytes(data)
        clip = {"path": f"clips/{name}", "bytes": len(data), "label": label,
                "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "watermark": vocab.EVIDENCE["practice"]["label"]}
        state = self.load_state()
        state["last_clip"] = clip
        self.save_state(state)
        return clip

    def export_real_eval(self, skill_id: str, requester: str = "Developer") -> Dict[str, Any]:
        """Write a real-robot test package: a local file. Nothing is sent: the run on a real hand is the step after it."""
        if skill_id not in CYBERHUB_SKILLS:
            raise ValueError(f"Unknown CyberHub skill: {skill_id}")
        state = self.load_state()
        sdir = self.skills_dir / skill_id
        cert_file = sdir / "eval_cert.json"
        cert = json.loads(cert_file.read_text(encoding="utf-8")) if cert_file.exists() else {}
        ticket_id = f"CO-REAL-{int(time.time()) % 100000:05d}"
        bundle = {
            "ticket_id": ticket_id,
            "status": "LOCAL_TICKET_ONLY",
            "note": "Written to real_eval_queue/ on this machine. A remote lab is not connected yet, so nothing has been sent or scheduled.",
            "agent_name": self.display_name,
            "embodiment": EMBODIMENT,
            "skill_id": skill_id,
            "requester": requester,
            "sim_cert": cert,
            "exported_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        raw = json.dumps(bundle, indent=2, ensure_ascii=False)
        bundle["bundle_sha256"] = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        (REAL_QUEUE_ROOT / f"{ticket_id}.json").write_text(
            json.dumps(bundle, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        state.setdefault("real_eval_tickets", []).insert(0, bundle)
        state["real_eval_tickets"] = state["real_eval_tickets"][:20]
        self.append_memory(
            f"Exported real-robot test package `{ticket_id}` (a local file, nothing sent)",
            [
                f"Skill: `{skill_id}` | Requester: {requester}",
                f"Bundle SHA-256: `{bundle['bundle_sha256'][:16]}...`",
            ],
        )
        self.save_state(state)
        return bundle
