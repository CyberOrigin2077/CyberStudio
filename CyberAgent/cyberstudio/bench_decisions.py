"""A private app-server turn proposes one entry. Only the simulator grades it."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from . import codex_play, handboard, object_trial

MAX_BYTES = 24576


class Session(codex_play.IsolatedSession):
    def __init__(self, kind, task):
        super().__init__()
        self.instructions = (
            "Design a policy for one simulated dexterous manipulation challenge, using the supplied "
            "task information and measured feedback only. No tools, files, shell, network or explanation. "
            "Do not alter the evaluation conditions, read stored demonstration commands or replay a recording. "
        )
        if kind == "object":
            self.instructions += "Return precisely one valid discrete grasp, depth and squeeze combination."
            self.schema = codex_play.obj({
                "attribute": {"type": "string", "enum": [x["id"] for x in object_trial._grasp_options(task)]},
                "depth_mm": {"type": "integer", "enum": sorted({d for d, _ in object_trial.SETTINGS})},
                "squeeze_mm": {"type": "integer", "enum": sorted({s for _, s in object_trial.SETTINGS})},
            })
        else:
            self.instructions += (
                "Write a short standalone Python 3.11 policy for an isolated physics simulator. "
                "Return a single JSON field source with a function def act(obs). "
                "Use only math or numpy and internal state. No I/O, unsafe calls, or process management. "
                "The provided driver and evaluator control all communication and scoring. "
                "Write original feedback control, no markdown. Aim for a meaningful attempted motion."
            )
            self.schema = codex_play.obj({"source":{"type":"string"}})


def object_context(task, seed):
    spec = object_trial.handle({"object":[task]})
    groups = {a["id"]: a["pairs"] for a in spec["attributes"] if a["pairs"]}
    if not spec["available"] or not groups:
        raise ValueError(spec.get("reason_en") or "No valid grasp")
    return dict(object=spec["name"], hand=spec["hand"], mass_g=spec["mass_g"],
                rules=spec["rules"], initial_selection=seed, allowed_pairs_per_grasp_mm=groups)


def object_question(context, results):
    records = [{k:r[k] for k in ("attribute","depth_mm","squeeze_mm","held","clean","outcomes","by_friction")}
               for r in results]
    return ("Maximize the number of held trials over four frictions and five offsets each. "
            "Clean rotation is secondary. Choose a grasp and [depth_mm,squeeze_mm] in its allowed list. "
            "Depth is reach and squeeze is finger closure. Pinch2 uses thumb and index, tripod uses three "
            "fingers and pinch5 uses five. Prioritize stable contact and low slip. The initial selection is a "
            "hint, not a measured baseline. Never repeat an already measured candidate in this session. "
            + json.dumps({"challenge":context,"measured":records}, separators=(',',':')))


def grasp(decision, context, results):
    if type(decision) is not dict or set(decision) != {"attribute","depth_mm","squeeze_mm"}:
        raise ValueError("Invalid grasp")
    attr = decision["attribute"]
    pair = [decision["depth_mm"],decision["squeeze_mm"]]
    if not (isinstance(attr, str) and all(type(x) is int for x in pair)
            and pair in context["allowed_pairs_per_grasp_mm"].get(attr, [])):
        raise ValueError("Invalid grasp")
    if any(all(row[key] == value for key,value in decision.items()) for row in results):
        raise ValueError("Repeated grasp")
    return decision


def hand_context(cfg, task):
    import numpy as np
    root = Path(cfg["evaluation"])
    spec = next(s for s in handboard.load(root/"cases/catalog.json") if s["task_id"] == task)
    example = handboard.load(root.parent/"metadata/evaluation.json")["tasks"][task]["example"]
    case = next(c for c in spec["cases"] if c["episode_id"] == example)
    model = handboard.load(root/"models"/(task+".json"))
    text = (root/"PROTOCOL.md").read_text(encoding="utf-8")
    criteria = text.split("### "+task+" · ",1)[1].split("\n#",1)[0]
    with np.load(root/"cases"/task/(example+".npz"),allow_pickle=False) as saved:
        # Only the public first observation, never hidden physics constants or future controls.
        initial = {k:np.asarray(saved[k]).round(5).tolist() for k in ("qpos","qvel","task_state")}
    control = [a["joint"] for a in model["actuators"]]
    joints = {j["body"]:j["qpos_slice"] for j in model["joints"] if j["qpos_slice"][0]>=81}
    return example, dict(task=task, goal=spec["instruction"], criteria=criteria, control=control,
                         dt=spec["dt_s"], ticks=case["steps"], max_block=spec["block_steps"],
                         contact_objects=spec["objects"], object_qpos=joints, initial=initial)


def hand_question(context, results):
    feedback = [{k:r.get(k) for k in ("round","ticks","success","identical","failed","metrics")}
                for r in results]
    return (
        "Propose one complete, concise control law. Define act(obs) returning a list of obs['action_steps'] "
        "rows of 74 finite absolute MuJoCo position targets, indexed as in control below. Angles in radians. "
        "Use qpos[7:81] from the very first observation as the nominal posture. qpos[:7] is free root xyz "
        "and quaternion wxyz; qvel starts with root velocity. Maintain balance, make smooth controlled "
        "arm, torso, finger and leg adjustments as appropriate, use observation feedback, avoid falling. "
        "obs keys: tick, time_s, dt_s, qpos, qvel, task_state, previous_normal_N (left hand then right, "
        "one value per contact object), previous_contact_valid, action_steps. Values are Python numbers "
        "and lists. Predict at most 0.1 s per block, last block may be shorter. Driver calls act once per "
        "observation; globals persist within this layout. Use only Python, math and NumPy. No input(), print() "
        "or main loop, no files, no randomness or code generation. Code under 6500 characters. "
        "When feedback is supplied, use it to revise the policy in a new way. "
        + json.dumps({"task":context,"measured":feedback},separators=(',',':')))


_DRIVER = '''
if __name__ == "__main__":
    import json, sys
    import numpy as np
    for line in sys.stdin:
        observation = json.loads(line)
        if observation["type"] == "done":
            break
        actions = np.asarray(act(observation), dtype=float).tolist()
        print(json.dumps({"tick": observation["tick"], "action": actions}, allow_nan=False, separators=(",",":")), flush=True)
'''


def policy(decision, results):
    if not isinstance(decision,dict) or set(decision)!={"source"}:
        raise ValueError("Invalid policy")
    src=decision["source"]
    if (not isinstance(src,str) or not re.search(r"(?m)^def act\s*\(", src)
            or len(src.encode("utf-8")) > MAX_BYTES or "\x00" in src):
        raise ValueError("Invalid policy")
    # Only stage bytes. No model-authored module is imported into this process.
    data = (src.strip()+"\n"+_DRIVER).encode("utf-8")
    digest = hashlib.sha256(data).hexdigest()
    if any(r.get("policy_sha256")==digest for r in results):
        raise ValueError("Repeated policy")
    return data, digest
