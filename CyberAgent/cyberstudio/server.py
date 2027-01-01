#!/usr/bin/env python3
"""
CyberStudio live HTTP server: the 3D web workspace, the teacher-reference replay, the arena page, the physics level,
the JSON API behind them, and the MCP tools at /mcp.
Zero external dependencies (Python 3.8+ stdlib ThreadingHTTPServer).
"""

import hashlib
import json
import mimetypes
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, quote, unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cyberstudio import __version__, arena, cybermemory, experiment_names, experiment_records
from cyberstudio.backends import list_backends
from cyberstudio.connect import cli_name, mcp_config
from cyberstudio.engine import (
    CYBERHUB_SKILLS, HUB, JOINT_SPECS, POSES, STAGE_BY_ID, TACTILE_CHANNELS, TASK_ID, BudgetExceeded, task_meta,
)
from cyberstudio.feishu import send_feishu_report
from cyberstudio.paths import HOME, PACKAGE_ROOT, WEB_ROOT, WORKSPACES_ROOT
from cyberstudio.report import build_report, format_morning_report
from cyberstudio.skillpack import EVIDENCE_LEVELS, hub_fingerprint
from cyberstudio.workspace import PhysicalWorkspace

REPLAY_KEYS = ["t", "wrist_l", "wrist_r", "tips_l", "tips_r", "contact_l", "contact_r", "obj_pose", "obj_state", "obj_internal", "tool_pts"]
_REPLAY_CACHE: dict = {}
# Tells two workspace servers apart by the bodies they serve without putting a local path on the wire.
HOME_ID = hashlib.sha256(str(HOME.resolve()).encode("utf-8")).hexdigest()[:12]


def _probe(url: str) -> str:
    """'ours' when a workspace server for this home answers at `url`, 'free' when nothing listens there, else 'other'."""
    try:
        with urllib.request.urlopen(url + "/api/meta", timeout=1.5) as res:
            meta = json.loads(res.read().decode("utf-8"))
        return "ours" if isinstance(meta, dict) and meta.get("home_id") == HOME_ID else "other"
    except urllib.error.HTTPError:
        return "other"
    except urllib.error.URLError as exc:
        return "free" if isinstance(exc.reason, ConnectionRefusedError) else "other"
    except (OSError, ValueError):
        return "other"


def ensure_workspace(port: int = 8791, host: str = "127.0.0.1") -> dict:
    """URL of a workspace page that serves this home. Starts one when none is running; the caller owns that process."""
    for p in range(port, port + 10):
        url = f"http://{host}:{p}"
        state = _probe(url)
        if state == "ours":
            return {"url": url, "started": False, "process": None}
        if state != "free":
            continue
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(x for x in (str(PACKAGE_ROOT.parent), os.environ.get("PYTHONPATH")) if x))
        proc = subprocess.Popen([sys.executable, "-m", "cyberstudio", "run", "--host", host, "--port", str(p)], env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 15.0
        while time.time() < deadline and proc.poll() is None:
            if _probe(url) == "ours":
                return {"url": url, "started": True, "process": proc}
            time.sleep(0.2)
        if proc.poll() is None:
            proc.terminate()
    raise RuntimeError(f"No free port between {port} and {port + 9} for the workspace page.")



def reference_replay(skill_id: str, stride: int = 4) -> dict:
    """Recorded teacher reference of a skill, thinned for the replay page, with the moments its object state changes."""
    pkg = HUB.get(skill_id)
    if pkg is None:
        raise ValueError(f"Unknown skill '{skill_id}'. Available: {list(HUB)}")
    stride = max(1, min(20, int(stride)))
    key = (skill_id, stride)
    if key not in _REPLAY_CACHE:
        ref = pkg.reference()   # raises when the skill has none
        info = pkg.manifest["reference"]
        scene = info.get("scene") or {}
        lay = scene.get("obj_internal") or {}
        names = ref.meta.get("obj_state") or []
        events = []
        peak = [max(ref.row("obj_state", k)[i] for k in range(ref.steps)) for i in range(len(names))]
        seen = set()
        held_idx = lay.get("knife_held")
        was_held = None
        for k in range(ref.steps):
            row = ref.row("obj_state", k)
            for i, name in enumerate(names):
                if peak[i] > 0.5 and (name, "start") not in seen and row[i] > 0.02:
                    seen.add((name, "start"))
                    events.append({"step": k, "label": f"{name} starts to change"})
                if peak[i] > 0.5 and (name, "done") not in seen and row[i] >= peak[i] - 1e-6:
                    seen.add((name, "done"))
                    events.append({"step": k, "label": f"{name} reaches {peak[i]:.2f}"})
            if held_idx is not None:
                held = ref.row("obj_internal", k)[held_idx] > 0.5
                if was_held and not held:
                    events.append({"step": k, "label": "knife released"})
                was_held = held
        if scene.get("events") == "contact":
            for hand in ref.hands:
                touching = [k for k in range(ref.steps) if any(ref.row(f"contact_{hand[0]}", k))]
                if touching:
                    events.append({"step": touching[0], "label": f"{hand} hand closes on the object"})
                    if touching[-1] + 1 < ref.steps:
                        events.append({"step": touching[-1] + 1, "label": f"{hand} hand lets go"})
        _REPLAY_CACHE[key] = {
            "skill_id": skill_id, "name": pkg.manifest["name"],
            "evidence": info["evidence"], "evidence_meaning": EVIDENCE_LEVELS[info["evidence"]],
            "covers_stages": info.get("covers_stages", []), "note": info.get("note", ""), "sha256": info["sha256"],
            "summary": ref.summary(), "source": ref.meta.get("source"), "contact": ref.meta.get("contact"),
            "scene": scene, "stride": stride, "source_dt": ref.dt, "source_steps": ref.steps,
            "events": sorted(events, key=lambda e: e["step"]),
            "frames": ref.frames(stride=stride, keys=REPLAY_KEYS),
        }
    return _REPLAY_CACHE[key]

mimetypes.add_type("model/gltf-binary", ".glb")
mimetypes.add_type("application/javascript", ".js")
# Older Pythons and some systems do not know these; a font or stylesheet sent as octet-stream is ignored by the browser.
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("video/mp4", ".mp4")


SKILL_KEYWORDS = [
    ("cut-tape", ["tape", "knife"]),
    ("open-box", ["flap", "open box", "open the box", "open-box"]),
    ("lift-box", ["lift"]),
    ("pour-parts", ["pour"]),
    ("tidy-up", ["tidy", "push"]),
    ("glue-base", ["glue"]),
    ("assemble-tree", ["mount", "assemble tree", "assemble the tree", "assemble-tree"]),
    (TASK_ID, ["christmas", "xmas", "chain", "end to end", "whole task", "12 stage"]),
]


def _chain_lines(rep: dict) -> str:
    chain = rep["chain"]
    lines = [
        f"• R{r['round_idx']} {r['label']}: **{r['success_rate']}%** ({r['chain_successes']}/{r['chain_runs']} full runs completed)"
        for r in chain["rounds"]
    ]
    rs = chain["randomized_start"]
    lines.append(f"• Randomized-start retest: {rs['success_rate']}% ({rs['successes']}/{rs['runs']})")
    delta, noise = chain.get("more_training_delta_pp"), chain.get("eval_noise_pp")
    if delta is not None and noise is not None and abs(delta) <= noise:
        lines.append(f"• R3→R4 differ by {delta:+} percentage points, inside the sampling noise (±{noise}) of {chain['runs_per_eval']} "
                     "evaluation runs: more training brought no measurable gain.")
    return "\n".join(lines)


def _diagnosis(rep: dict) -> str:
    chain = rep["chain"]
    worst = chain["handoff_diagnosis"][0]
    alone = chain["policy_alone_pct"].values()
    r1 = chain["rounds"][0]
    stage_no = max(range(len(r1["stage_done"])), key=lambda i: (r1["stage_done"][i - 1] if i else r1["chain_runs"]) - r1["stage_done"][i])
    return (
        f"All 7 policies pass when tested alone ({min(alone)}%–{max(alone)}%), but the chain breaks once they are joined. "
        f"In R1 the chain breaks most often at stage {stage_no + 1:02d}, {chain['stage_labels'][stage_no]}. "
        f"The largest hand-off drop is `{worst['policy']}`: {worst['alone_pct']}% alone, "
        f"{worst['after_handoff_pct']}% when it follows `{worst['handed_over_by']}`. "
        "The cause is the state the previous policy leaves behind, which is not a start it saw in training."
    )


_CHALLENGE_REF = re.compile(r"\b[a-z0-9]+(?:-[a-z0-9]+)*-\d{1,3}-\d{1,3}(?:@[0-9a-f]{8,64})?")
# Words that name the physics level. The second list only counts when the page carried a challenge here.
_LEVEL_WORDS, _CARRIED_WORDS = ("physics level", "the circle", "target circle"), ("challenge", "this piece", "the piece", "grip")


# Words of the task this chat drives. With one of them in a message, a carried challenge alone does not make the
# message about the challenge.
_CHRISTMAS_WORDS = ("stage", "chain", "practice", "practise", "train", "report", "feishu", "overnight", "ticket", "real eval", "real robot",
                    "real hardware", "skill", "break")
_CHAT_SOURCE = {"via": "http", "client": "web-workspace-chat"}


def _carried_goal(doc: object) -> dict:
    """The grip and the circle a page had on show when it sent a message. Only a run name and a number pass;
    whether they can be used is decided where a task is planned."""
    if not isinstance(doc, dict):
        return {}
    out: dict = {}
    run, circle = doc.get("run"), doc.get("circle_mm")
    if isinstance(run, str) and run.strip():
        out["run"] = run.strip()[:80]
    if isinstance(circle, (int, float)) and not isinstance(circle, bool):
        out["circle_mm"] = float(circle)
    return out


def _physics_chat(low: str, carried: str, parsed: dict, key: str = "", goal: Optional[dict] = None) -> Optional[dict]:
    """A message about the physics level. On a challenge the chat does seven things (see cyberstudio/intent.py); asked
    for anything else there it says so and runs nothing. Returns the reply and the action, or None when the message
    is about something else."""
    named = _CHALLENGE_REF.search(low)
    worded = any(w in low for w in _LEVEL_WORDS) or bool(carried and any(w in low for w in _CARRIED_WORDS))
    asked = parsed["intent"]
    christmas = any(k in low for _, kws in SKILL_KEYWORDS for k in kws) or any(w in low for w in _CHRISTMAS_WORDS)
    by_verb = bool(carried and asked and (parsed["preset"] or not christmas))
    from cyberstudio.play import challenge, chat
    from cyberstudio.play.level import load_level
    if not (named or worded or by_verb):
        if asked == "stop" and not christmas:   # "stop" needs no challenge: it stops the task that runs, if one does
            from cyberstudio.play import task
            if task.running(load_level()):
                return chat.stop(load_level())
        return None
    ref = named.group(0) if named else carried
    found, why = None, ""
    try:
        found = challenge.resolve(ref) if ref else None
    except challenge.Unresolved as exc:
        if exc.reason in ("format", "level") and not (worded or by_verb):
            return None   # a word with two numbers in it that names no level, for example a date
        why = str(exc)
    if found and asked:
        return chat.act(found, parsed, _CHAT_SOURCE, key, goal if ref == carried else None)   # a challenge named in the message is not the one on show
    if asked == "stop":
        return chat.stop(load_level())
    where = found["links"]["play"] if found else "/play"
    lines = ["That is the physics level, which is another task than the one this chat drives. Nothing was run."]
    if found:
        cond = found["condition"]
        lines.append(f"• Challenge: `{found['ref']}` (fingertip friction {cond['pad_friction']}, start {cond['start'] + 1})")
    elif why:
        lines.append(f"• The challenge cannot be opened here: {why}")
    elif asked:
        lines.append("• Which challenge? Come here from the first screen with one, or name it: \"improve pinch-2-5 with at most 600 simulations\".")
    lines += [
        "• This chat runs the practice model of Assembling Christmas, and it did not start Assembling Christmas in its place.",
        "• On a challenge this chat does seven things and no others:",
        *("  " + line for line in chat.what_lines()),
        f"• Anything else on the level: {where}",
        "• An agent connected over MCP can play it with `get_physics_level`, `run_physics_policy`, `search_physics_policy` and `start_physics_task`.",
    ]
    return {"reply": "\n".join(lines), "action": {"type": "unsupported", "task": "physics_level", "challenge": found["ref"] if found else None, "play": where}}


def route_natural_chat(ws: PhysicalWorkspace, message: str, challenge: str = "", intent: Optional[str] = None, grant: Optional[dict] = None, key: str = "",
                       carried: Optional[dict] = None) -> dict:
    """Keyword router so users can talk to the body in plain English. `challenge` is the reference of a physics
    challenge the page carried here, or empty. `intent` and `grant` are what a button of the page names: one of
    the seven things the chat does on a challenge, and the limits the person allowed for it. `carried` is the grip
    and the circle that came with the challenge, so a task asked for here aims at what the person was looking at."""
    from cyberstudio import intent as intents
    msg = message.strip()
    parsed = intents.parse(msg, preset=intent, grant=grant)
    low = parsed["text"]   # without what the message says not to do
    state = ws.load_state()
    user_ts = time.strftime("%H:%M", time.localtime())

    action = None
    matched_skill = next((sid for sid, kws in SKILL_KEYWORDS if any(k in low for k in kws)), None)
    last = state.get("last_report") or {}
    known = tuple(k for _, kws in SKILL_KEYWORDS for k in kws) + tuple(CYBERHUB_SKILLS)
    other = _physics_chat(low, str(challenge or "").strip(), parsed, key, _carried_goal(carried)) if parsed["english"] else None
    unknown = intents.unknown_task(low, known) if parsed["english"] and not other else None

    if not parsed["english"]:   # a word that cannot be read must not start a task
        action = {"type": "refused", "reason": "language"}
        reply = ("I read English only in this version, and this message has words in another language, so I cannot be sure what it asks for. "
                 "Nothing was run.")
    elif other:   # before the keywords: "pinch" and "play" are also words of this chat
        reply, action = other["reply"], other["action"]
    elif unknown:   # an unknown task is refused, never replaced by the one this chat has
        action = {"type": "refused", "reason": "unknown_task", "asked": unknown}
        reply = (f"I do not have a task called \"{unknown}\", so nothing was run. I did not start Assembling Christmas in its place.\n"
                 f"• What can be practiced here: Assembling Christmas and its policies ({', '.join(k for k in CYBERHUB_SKILLS if k != TASK_ID)}).\n"
                 "• The physics level is one recorded grasp: open it on /try.")
    elif any(k in low for k in ["real eval", "real-eval", "real robot", "real hardware", "real-hardware", "submit"]):
        sid = matched_skill or state.get("active_skill") or TASK_ID
        ticket = ws.export_real_eval(sid, requester="Workspace User")
        action = {"type": "real_eval", "ticket": ticket}
        reply = (
            f"Exported a real-robot test package for `{sid}`: the policy and its practice certificate, "
            "written on this machine in `real_eval_queue/`.\n"
            f"• Ticket ID: `{ticket['ticket_id']}`\n"
            f"• Bundle SHA-256: `{ticket['bundle_sha256'][:16]}...`\n"
            "• Status: a local file only. A remote hardware lab is not connected yet, so nothing was sent "
            "and nothing is scheduled. The success rate so far comes from the practice model. The run on real hardware is the step this package is made for."
        )
    elif any(k in low for k in ["feishu", "report"]):
        preview = format_morning_report(state)
        action = {"type": "report_preview", "preview": preview}
        reply = ("Here is the latest **Morning Practice Report**. A connected agent can fetch it with `get_morning_report` and send it "
                 "through its own channel, or you can use the report button in the header:\n\n" + preview)
    elif any(k in low for k in ["practice", "train", "overnight", "learn", "can two hands"]):
        sid = matched_skill or state.get("active_skill") or TASK_ID
        boost = 0.0   # a demo that is only mentioned changes no number: this chat cannot take one
        rounds = 5 if any(k in low for k in ["overnight", "deep"]) else 4
        try:
            summary = ws.practice(skill_id=sid, rounds=rounds, trials_per_round=280, human_demo_boost=boost,
                                  agent={"via": "http", "client": "web-workspace-chat"})
        except BudgetExceeded as exc:
            summary = None
            st = ws.load_state()
            reply = (
                f"Practice did not start: the practice budget is used up (${st['budget_used_usd']:.2f} of ${st['budget_limit_usd']:.2f}).\n"
                f"• {exc}\n"
                "Ask \"where did it break?\" to see the last result, or raise the budget and practice again."
            )
        action = {"type": "practice", "report": summary} if summary else None
        if summary is None:
            pass
        elif summary.get("chain"):
            reply = (
                f"Practice finished. Two Virtual CyberDex hands ran the 12 stages of Assembling Christmas with no reset "
                f"for {len(summary['chain']['rounds'])} rounds, **{summary['total_sim_trials']:,}** simulated trials in all:\n"
                f"{_chain_lines(summary)}\n"
                f"• Where it breaks: {_diagnosis(summary)}\n"
                "• What fixed it: training from the actual hand-off states, with the reference motion realigned to each new start. "
                "R1–R3 use the same training budget.\n"
                f"• Still open: {summary['chain']['residual_failure']}\n"
                f"• Gate: {summary['cyberphysics_fast_gate']}\n"
                f"• Evidence level: `{summary['evidence']}` (practice model, not a physics simulation). "
                f"Seed {summary['seed']}, reproducible with `cyberstudio verify`.\n"
                "The lessons are written to `MEMORY.md`, and the 3D view is replaying the keyframe preview of the 12 stages. "
                "Do you want the morning report, or to export a real-robot test package?"
            )
        else:
            reply = (
                f"Practice finished. `{sid}` started from the state the previous policy actually leaves behind, "
                f"**{summary['total_sim_trials']:,}** simulated trials in all:\n"
                f"• Simulated success rate: **{summary['initial_success_rate']}% → {summary['final_success_rate']}%**\n"
                f"• CyberPhysics-Diag: {summary['dominant_failure']}\n"
                f"• Gate: {summary['cyberphysics_fast_gate']}\n"
                "One policy passing does not mean the whole chain passes. "
                "Say \"practice Assembling Christmas overnight\" to test the 7 policies joined together."
            )
    elif any(k in low for k in ["why", "where", "break", "diagnos", "fail"]):
        if last.get("chain"):
            action = {"type": "diagnosis", "handoffs": last["chain"]["handoff_diagnosis"]}
            reply = (
                f"{_diagnosis(last)}\n{_chain_lines(last)}\n"
                f"• Still open: {last['chain']['residual_failure']}"
            )
        else:
            reply = ("I have not run the whole chain yet. Say \"practice Assembling Christmas overnight\" first, "
                     "and I will tell you where it breaks.")
    elif any(k in low for k in ["replay", "play", "show", "full run"]):
        target = matched_skill if matched_skill and matched_skill != TASK_ID else "all"
        res = ws.play_stage(target)
        action = {"type": "stage", "stages": res["stages"]}
        names = ", ".join(STAGE_BY_ID[s]["label"] for s in res["stages"])
        reply = (f"Replaying {len(res['stages'])} stages with both hands in the 3D view: {names}. "
                 "This is a motion preview built from per-stage keyframes.")
    elif not matched_skill and any(k in low for k in ["open", "reset", "release"]):
        ws.set_pose("open")
        action = {"type": "pose", "pose": "open"}
        reply = "Both hands are back in the `open` pose, and the 11 raw tactile channels of each hand are back at baseline."
    elif not matched_skill and any(k in low for k in ["grasp", "hold", "pinch", "trigger"]):
        if "trigger" in low:
            pose, hand = "trigger_pull", "right"
        elif "pinch" in low:
            pose, hand = "tree_pinch", "right"
        else:
            pose, hand = "grasp", "both"
        ws.set_pose(pose, hand=hand)
        action = {"type": "pose", "pose": pose, "hand": hand}
        reply = (f"Ran `{pose}` ({'both hands' if hand == 'both' else 'right hand'}). Every joint is inside the CyberDex safety limits. "
                 "The panel on the right shows the raw 200 Hz readings of the 11 tactile channels of each hand.")
    elif matched_skill:
        ws.install_skill(matched_skill)
        res = ws.play_stage(matched_skill)
        action = {"type": "stage", "stages": res["stages"]}
        reply = (
            f"Installed `{matched_skill}` ({CYBERHUB_SKILLS[matched_skill]['name']}) and replayed its {len(res['stages'])} stages "
            f"in the 3D view. Say \"practice {matched_skill}\" to start practice in simulation."
        )
    else:
        reply = (
            "I found nothing in that message that I can run, so nothing was run.\n"
            f"I am {ws.display_name}: two Virtual CyberDex v1 hands, 23-DoF each. My task is to turn a sealed carton into a standing "
            "Christmas tree in 12 stages with no reset. You can ask me to:\n"
            "1. **Practice the whole chain overnight**: \"practice Assembling Christmas overnight\"\n"
            "2. **Find the break**: \"where did it break?\"\n"
            "3. **Practice one policy**: \"practice open-box\", \"practice glue-base\"\n"
            "4. **Replay**: \"replay the 12 stages\"\n"
            "5. **Close the loop**: \"send the Feishu report\", \"submit a real-hardware evaluation\"\n"
            "You can edit `BODY.yaml` and `MEMORY.md` on the left, or connect agents such as Claude Code, Codex and OpenClaw "
            "through MCP or a plugin."
        )
    if parsed["mentions_demo"] and action and action.get("type") == "practice":
        reply += "\n• You mentioned a CyberGlove demo. This chat cannot take a demo, so the word changed no number."
    if parsed["negated"]:   # what the message said not to do was taken out before any word was matched
        reply += "\n• You said not to: " + "; ".join(parsed["negated"]) + ". That was not done."
    state = ws.load_state()
    state.setdefault("chat_log", []).append({"role": "user", "ts": user_ts, "text": msg})
    state["chat_log"].append({"role": "agent", "ts": time.strftime("%H:%M", time.localtime()), "text": reply})
    state["chat_log"] = state["chat_log"][-60:]
    ws.save_state(state)
    return {"reply": reply, "action": action, "state": state}


# Pages and the file each one serves. `/` is the overview of the whole flow; the body workspace is at `/workspace`.
PAGES = {
    "/hardware": "hardware.html",
    "/objects/free": "free-grasp.html",
    "/objects/arena": "grasp-arena.html",
    "/challenges/spin": "spin.html", "/challenges": "challenges.html", "/objects/challenge": "assets/object-trial.html",
    "/": "home.html", "/home": "home.html",
    "/workspace": "index.html", "/index.html": "index.html",
    "/data": "data.html", "/scene": "scene.html", "/scribe": "scribe.html", "/annotate": "scribe.html",
    "/mimic/bench": "handbench.html", "/mimic": "mimic.html", "/measure": "eval.html", "/cyberphysics": "measure.html", "/pinch": "measure.html", "/fit": "fit.html", "/memory": "memory.html",
    "/replay": "replay.html", "/replay.html": "replay.html",
    "/arena": "arena.html", "/arena.html": "arena.html",
    "/physics": "physics.html", "/physics.html": "physics.html",
    "/physics/pour-study": "pour-study.html",
    "/physics/recordings": "recordings.html", "/slide": "slide.html",
    "/play": "play.html", "/attributes": "assets/object-trial.html", "/attributes/history": "attributes.html", "/try": "try.html",
}
MEDIA_ROOT = HOME / "media"

# Scene archives exist for every recording. Only the listed rigid components
# have their own archive. Never use a client-supplied path or an on-disk glob.
PHYSICS_COMPONENTS = {
    "bottle": ("bottle", "cap"),
    "bread": (),
    "eggplant": (),
    "box": ("container", "lid"),
    "key": ("blade_a", "blade_b", "blade_c", "wire_ring"),
    "onset": ("basin", "flask", "closure", "protector", "tube"),
    "plate": ("plate",),
    "pour": ("tray", "dispenser"),
    "scoop": ("tray", "ladle"),
    "spatula": ("container", "lid", "spatula"),
}


def flow_state() -> dict:
    """How the recording stands at each stage of the flow: its 22 steps, and the one sub-clip that was followed by touch.
    The title bar of every screen colours its steps from this: passed, passed with a caveat, failed, or not run.
    CyberPhysics and CyberMimic are one step done by two, so `loop` says what each hands to the other: `from` is the
    screen where it is made, `to` the screen where it is used. The trained policies are replayed against the person in
    the Chain view, so that screen is both."""
    def read(name: str, folder: str = "scribe"):
        try:
            return json.loads((WEB_ROOT / "assets" / folder / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    seg, ref, sim, fit = (read(name) for name in ("scribe-segments.json", "scribe-reference.json", "scribe-sim.json", "scribe-fit.json"))
    steps = (read("steps.json", "f501") or {}).get("totals")
    try:
        chains = cybermemory.index()["chains"]
    except Exception:
        chains = []
    off = {"tone": "off", "note": "not run"}
    stages = {"data": off, "scribe": off, "mimic": off, "physics": off, "memory": off}
    if seg:
        stages["data"] = {"tone": "ok", "note": f"1 recording followed, {seg['recording']}"}
        cut = f"{seg['totals']['episodes']} sub-clips cut by touch"
        stages["scribe"] = {"tone": "ok", "note": cut + (f", {steps['steps']} steps moved onto CyberDex" if steps else ", 1 moved onto CyberDex")} if ref or steps else {"tone": "warn", "note": cut + ", none moved onto CyberDex"}
    trained = bool(ref) and (ref.get("training") or {}).get("status") == "trained"
    if ref:
        stages["mimic"] = {"tone": "ok", "note": "policy trained"} if trained else {"tone": "warn", "note": "reference replay only, no policy trained"}
    if steps:   # steps without a policy are a caveat, not a failure
        left = steps["steps"] - steps["trained"]
        stages["mimic"] = {"tone": "warn" if left else "ok", "note": f"{steps['trained']} of {steps['steps']} steps have a trained policy" + (f", {left} have none yet" if left else "")}
    if sim:
        agreement = f"contact agreement {sim['agreement']:.2f}"
        stages["physics"] = {"tone": "ok", "note": agreement + ", piece lifted and placed"} if sim["outcome"]["success"] else {"tone": "bad", "note": agreement + ", piece not lifted"}
    loop = {
        "to_physics": {"tone": "ok" if trained else "warn", "short": "policy rollouts" if trained else "reference replay",
                       "what": "policy rollouts" if trained else "the reference replay",
                       "note": "Rollouts of the trained policy." if trained else "No policy yet, so CyberPhysics measures the retargeted reference, replayed by the joint servos.",
                       "from": "/mimic#pinch", "to": "/pinch"} if ref else None,
        "to_mimic": None,
    }
    if steps:
        loop["to_physics"] = {"tone": "ok", "short": f"{steps['trained']} policies", "what": "policy rollouts",
                              "note": f"{steps['trained']} trained policies, each replayed against the person's motion. {steps['joins_ok']} of {steps['joins']} joins between steps run on without a reset.",
                              "from": "/measure", "to": "/measure"}
    if sim and fit:
        base, best, starts = fit["baseline"], fit["fitted"], fit["grid"]["starts"]
        carried = round(best["carried_share"] * starts)
        # The replay at the hand model's own friction is still the gate, so a fit that carries the piece is a caveat.
        if not sim["outcome"]["success"]:
            stages["physics"] = {"tone": "warn", "note": f"fingertip friction fitted to the recording: {best['pad_friction']:g} carries the piece from {carried} of {starts} starts; "
                                                         f"the hand model's {base['pad_friction']:g} does not lift it"}
        loop["to_mimic"] = {"tone": "warn", "short": f"friction ≥ {best['pad_friction']:g}", "what": "fitted contact parameters",
                            "note": f"For the three-finger pinch ({fit['episode']}): fingertip friction {best['pad_friction']:g} or more at {best['mass_kg'] * 1000:g} g (hand model: {base['pad_friction']:g}). "
                                    f"The replay then carries the piece from {carried} of {starts} starts; the other {starts - carried} are left for a policy.",
                            "from": "/fit", "to": "/mimic#pinch"}
    chain = next((c for c in chains if steps and c["id"] == "f501-steps"), None) or next((c for c in chains if seg and c.get("episode") == seg.get("chained")), chains[0] if chains else None)
    learned = sum(len(c["rules"]) for c in chains if c.get("kind") == "sop")
    if chain:
        kept = f"{learned} rules found by the agent" if learned else f"{len(chain['rules'])} rules kept"
        stages["memory"] = {"tone": "ok", "note": kept} if chain["outcome"] == "success" else {"tone": "warn", "note": kept + (", with steps still open" if chain["outcome"] == "partial" else f", as a {chain['outcome']}")}
    return {"recording": seg["recording"] if seg else None, "episode": seg.get("chained") if seg else None, "stages": stages,
            "loop": loop, "deploy": {"tone": "off", "note": "not built yet"}}


class CyberStudioHandler(BaseHTTPRequestHandler):
    server_version = "CyberStudio/" + __version__

    def log_message(self, fmt: str, *args) -> None:
        # Quiet clean access logs to stderr
        sys.stderr.write(f"[CyberStudio] {self.address_string()} - {fmt % args}\n")

    def _send_json(self, payload: dict, status: int = 200, headers: dict = None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        n = int(self.headers.get("Content-Length", "0"))
        if n <= 0:
            return {}
        return json.loads(self.rfile.read(n).decode("utf-8"))

    def _serve_file(self, path: Path, download: bool = False) -> None:
        if not path.exists() or not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        mime, encoding = mimetypes.guess_type(str(path))
        info = path.stat()
        size, tag = info.st_size, f'"{info.st_mtime_ns:x}-{info.st_size:x}"'
        if self.headers.get("If-None-Match") == tag:   # the browser still has it: the furnished room alone is 18 MB
            self.send_response(HTTPStatus.NOT_MODIFIED)
            self.send_header("ETag", tag)
            self.end_headers()
            return
        start, end, status = 0, size - 1, 200
        spec = self.headers.get("Range") or ""
        if spec.startswith("bytes=") and not encoding and size:   # a video element seeks with byte ranges
            first, _, last = spec[6:].split(",")[0].strip().partition("-")
            try:
                if first:
                    start, end = int(first), min(int(last), size - 1) if last else size - 1
                else:
                    start = max(0, size - int(last))
            except ValueError:
                start, end = 0, size - 1
            else:
                if start > end or start >= size:
                    self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return
                status = 206
        # The object collections are hundreds of MB each. Bound memory per
        # download, including video range requests and simultaneous visitors.
        remaining = max(0, end - start + 1)
        self.send_response(status)
        self.send_header("Content-Type", mime or "application/octet-stream")
        if encoding:   # recordings are stored gzipped; the browser unpacks them
            self.send_header("Content-Encoding", encoding)
        else:
            self.send_header("Accept-Ranges", "bytes")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(remaining))
        self.send_header("ETag", tag)
        self.send_header("Cache-Control", "public, max-age=3600" if path.name in ("CyberDex.glb", "three.bundle.js") or path.suffix == ".woff2" else "no-cache")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{path.name}"')
        if path.name in ("try.html", "free-grasp.html", "grasp-arena.html"):   # AI authorization stays on top-level pages
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.end_headers()
        try:
            with path.open("rb") as fh:
                fh.seek(start)
                while remaining:
                    chunk = fh.read(min(remaining, 256 * 1024))
                    if not chunk:
                        self.close_connection = True
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):   # the player dropped a range it no longer needs
            pass

    def _physics_download(self, query: str, *, objects: bool) -> None:
        folder = WEB_ROOT / "assets" / "physics"
        if not objects and not query:
            return self._serve_file(folder / "physics-parameters.zip", download=True)

        allowed = {"scene", "body"} if objects else {"scene"}
        try:
            fields = parse_qs(query, keep_blank_values=True, strict_parsing=True, max_num_fields=len(allowed))
        except ValueError:
            fields = {}
        scene = fields.get("scene", [""])[0]
        if (scene not in PHYSICS_COMPONENTS or not fields.keys() <= allowed
                or any(len(values) != 1 or not values[0] for values in fields.values())):
            return self._send_json({"error": "Use one known scene and only supported, nonempty fields."}, status=400)
        if not objects:
            return self._serve_file(folder / f"{scene}-parameters.json", download=True)

        body = fields.get("body", [None])[0]
        if body is not None and body not in PHYSICS_COMPONENTS[scene]:
            return self._send_json({"error": "Unknown body for the selected scene."}, status=400)
        name = f"{scene}-{body}.zip" if body else f"{scene}.zip"
        return self._serve_file(folder / "live" / "downloads" / name, download=True)

    def _play(self, path: str, qs: dict, payload: dict = None) -> None:
        """The physics level: what it is, the runs kept here, one rollout to watch, and the board. Nothing here
        touches a body, and nothing here executes code: a policy arrives as data."""
        from cyberstudio.play import board as play_board, run as play_run
        from cyberstudio.play.level import PhysicsUnavailable, PlayError, load_level, require_physics
        one = lambda key, default=None: (qs.get(key) or [default])[0]
        try:
            level = load_level((payload or {}).get("level") or one("level"))
            if payload is None:
                if path == "/api/play/level":
                    return self._send_json({**experiment_names.decorate_level(play_run.overview(level)), "cli": cli_name()})
                if path == "/api/play/challenge":
                    from cyberstudio.play import challenge
                    if one("c") is None:
                        return self._send_json(challenge.builtin(level.id))
                    try:
                        return self._send_json(challenge.resolve(one("c")))
                    except challenge.Unresolved as exc:   # said as it is, never answered with another task
                        return self._send_json({"error": str(exc), "reason": exc.reason, "ref": exc.ref}, status=404)
                if path == "/api/play/board":
                    return self._send_json(play_board.board(level.id))
                if path == "/api/play/public":
                    from cyberstudio.play import public
                    try:
                        return self._send_json({"open": True, **public.fetch(level.id), "level_here": level.fingerprint()})
                    except PlayError as exc:
                        return self._send_json({"open": False, "note": str(exc), **public.where(level.id)})
                if path == "/api/play/policy":
                    from cyberstudio.play import policy as policies
                    doc = play_run.policy_of(level, one("run"))
                    return self._send_json({"run": one("run") or "reference", "policy": doc if doc is not None else policies.zero(level.doc["control"]["joints"])})
                if path == "/api/play/replay":
                    require_physics()
                    rung, ladder = int(one("rung", "0")), level.doc["score"]["pad_friction"]
                    if not 0 <= rung < len(ladder):
                        raise PlayError(f"rung must be between 0 and {len(ladder) - 1}.")
                    out = play_run.replay(level, play_run.policy_of(level, one("run")), start=int(one("start", "0")), pad_friction=float(ladder[rung]))
                    from cyberstudio.play import explain as explaining
                    return self._send_json({**out, "run": one("run") or "reference", "rung": rung, "explain": explaining.by_check(level, out["cell"], explaining.series_of(out))})
                if path == "/api/play/explain":   # one version in one cell: the first check that fails, where, and what is only a guess
                    from cyberstudio.play import explain as explaining
                    return self._send_json(explaining.for_run(level, one("c"), one("run"), one("circle")))
                if path == "/api/play/exact":   # the end of one version in one cell at full precision, for a recorded number that reads on the line of a circle
                    from cyberstudio.play import task
                    from cyberstudio.play.level import EVIDENCE
                    require_physics()
                    return self._send_json({**task.exact(level, one("c"), one("run")), "evidence": EVIDENCE})
                if path == "/api/play/attempts":   # every score made here for a challenge, and the version that is kept
                    from cyberstudio.play import attempts
                    return self._send_json(attempts.index(level, one("c"), one("body")))
                if path == "/api/play/task/plan":   # what a task would do, said before it is allowed; nothing runs
                    from cyberstudio.play import task
                    return self._send_json(task.plan(level, one("c"), one("rollouts"), one("circle_mm"), one("candidates"), one("start_run"), one("body"), one("mode"), one("controller")))
                if path == "/api/play/task":   # one task by id, or the last one of a challenge: how a page that was closed finds it again
                    from cyberstudio.play import attempts, task
                    from cyberstudio.play.level import physics_ready
                    if one("id") and not one("c"):
                        got = task.get(level, one("id"))
                        # A reader that keeps what it has asks for the events after the last one it saw.
                        return self._send_json({"task": got, **(task.since(got, one("after_seq")) if one("after_seq") is not None else {})})
                    now = task.running(level)
                    # With both, the page stays on one task it was sent to, and still learns what is kept and what runs.
                    # A page that names its circle gets the task of that goal, and the other tasks of the challenge as a list.
                    goal = one("circle_mm")
                    shown = (task.get(level, one("id")) if one("id") else task.shown(level, one("c"), one("body"), goal) if goal
                             else task.latest(level, one("c"), one("body"))) if one("c") else None
                    out = {"task": shown, "running": {"id": now["id"], "challenge": now["challenge"]} if now else None,
                           "kept": attempts.kept(level, one("c"), one("body")) if one("c") else None, "physics": physics_ready()[0]}
                    if goal and one("c"):
                        out["others"] = task.others(level, one("c"), one("body"), skip=shown["id"] if shown else None)
                    if shown and one("c") and shown["state"] != "running":   # what can be done with its two versions: keep, go back, try again
                        from cyberstudio.play import chat
                        out["offers"] = chat.offers(level, shown["challenge"], shown)
                    return self._send_json(out)
                return self.send_error(HTTPStatus.NOT_FOUND)
            from cyberstudio.play import attempts, task
            agent = {"via": "http", "client": payload.get("agent_client") or "web-play", "model": payload.get("agent_model")}
            if path in ("/api/play/task", "/api/play/task/stop", "/api/play/task/resume", "/api/play/keep", "/api/play/undo", "/api/play/pack", "/api/play/pack/check"):
                # These act for a person on this machine, so a page of another site may not call them.
                from cyberstudio.mcp_server import origin_allowed
                if not origin_allowed(self.headers.get("Origin"), self.headers.get("Host")):
                    return self._send_json({"error": "Origin not allowed. A task is started from a page of this machine."}, status=403)
            if path == "/api/play/task/stop":
                return self._send_json({"ok": True, "task": task.stop(level, str(payload.get("id") or ""))})
            if path == "/api/play/keep":
                if payload.get("task"):
                    task.keepable(level, str(payload["task"]), payload.get("run"))   # a version that is no better replaces nothing
                return self._send_json({"ok": True, "kept": attempts.keep(level, payload.get("c"), payload.get("run"), body=payload.get("body"), source=agent, task=payload.get("task"))})
            if path == "/api/play/pack":   # one result as a file for another machine. The page saves it; nothing is sent
                import base64
                from cyberstudio.play import pack
                got = pack.build(level, payload.get("c"), payload.get("run"), payload.get("circle_mm"), source=agent)
                return self._send_json({"ok": True, "data_base64": base64.b64encode(got.pop("data")).decode("ascii"), **got})
            if path == "/api/play/pack/check":   # a package someone handed over: read first, played again only when asked
                from cyberstudio.play import pack
                return self._send_json(pack.check(str(payload.get("data_base64") or ""), rerun=bool(payload.get("rerun")), source=agent))
            if path == "/api/play/undo":
                return self._send_json({"ok": True, "kept": attempts.undo(level, payload.get("c"), body=payload.get("body"), source=agent)})
            require_physics()
            if path in ("/api/play/task", "/api/play/task/resume"):
                try:
                    if path.endswith("/resume"):
                        got = task.resume(level, str(payload.get("id") or ""))
                    elif payload.get("controller") not in (None, "", "search"):
                        # A task that an AI app decides: only from a browser on this machine that holds a grant for it.
                        from cyberstudio.agent_bridge import web as agents
                        try:
                            got = agents.start(level, agents.writer(self.client_address[0], self.headers), payload)
                        except agents.Denied as exc:
                            return self._send_json({"error": exc.say, "code": exc.code}, status=exc.status)
                    else:
                        got = task.start(level, payload.get("c"), payload.get("rollouts"), circle_mm=payload.get("circle_mm"), candidates=payload.get("candidates"),
                                         seed=payload.get("seed"), start_run=payload.get("start_run"), body=payload.get("body"), source=agent, key=payload.get("key"), mode=payload.get("mode"), context_id=payload.get("context_id"))
                except task.Busy as exc:   # another challenge has a task running: said as it is, and nothing is started
                    return self._send_json({"error": str(exc), "code": "busy", "busy": exc.task}, status=409)
                except task.Conflict as exc:   # the key of this request already names another request
                    return self._send_json({"error": str(exc), "code": exc.code, "task": exc.task}, status=409)
                return self._send_json({"ok": True, "task": got})
            policy = payload.get("policy") if payload.get("policy") is not None else play_run.policy_of(level, payload.get("run"))
            about = {"challenge": payload.get("c") or None, "body": payload.get("body")}
            if path == "/api/play/run":
                out = attempts.scored(level, policy, source=agent, **about)
                return self._send_json({"ok": True, "run": out["run"], "score": out["score"], "file": out["file"], "attempt": out["attempt"]["id"]})
            if path == "/api/play/search":
                found = play_run.search(level, rollouts=min(int(payload.get("rollouts") or play_run.SEARCH_DEFAULT), 1500), seed=int(payload.get("seed") or 0), start=policy)
                out = attempts.scored(level, found["policy"], source=agent, **about)
                return self._send_json({"ok": True, "run": out["run"], "score": out["score"], "file": out["file"], "policy": found["policy"], "attempt": out["attempt"]["id"],
                                        "search": {k: found[k] for k in ("rollouts", "candidates", "kept", "seconds", "what")}})
            if path == "/api/play/submit":
                if policy is None:
                    raise PlayError("The reference alone is already on the board. Enter a policy of your own.")
                if payload.get("public"):
                    # The page never posts: the person sends the entry from their own account, in their browser.
                    from cyberstudio.play import public
                    out = public.enter(level, policy, author=str(payload.get("author") or ""), agent=agent, post=False)
                    return self._send_json({"ok": True, "entry": {k: out[k] for k in ("entry_id", "repository", "title", "link", "file", "say", "note")}})
                if isinstance(payload.get("run"),str) and re.fullmatch(r"[0-9a-f]{12}",payload["run"]) and "policy" not in payload:
                    cert=json.loads((play_run.runs_dir(level.id)/(payload["run"]+".json")).read_text())
                    if cert["level_sha256"]!=level.fingerprint(): raise PlayError("Score this strategy on the current level first.")
                    agent=cert.get("agent") or agent
                return self._send_json({"ok": True, "placement": play_board.submit(level.id, policy, author=str(payload.get("author") or ""), agent=agent)})
            return self._send_json({"error": f"Unknown endpoint {path}"}, status=404)
        except PhysicsUnavailable as exc:
            return self._send_json({"error": str(exc), "physics_missing": True}, status=503)
        except (PlayError, ValueError, TypeError) as exc:
            return self._send_json({"error": str(exc)}, status=400)

    def _agents(self, path: str, qs: dict, payload: dict = None) -> None:
        """Which AI apps can decide a task on this machine, and what the person here allowed. Reading asks no model
        anything. Changing is for a page of this program in a browser on this machine."""
        from cyberstudio.agent_bridge import web as agents
        from cyberstudio.play.level import PlayError, load_level
        try:
            level = load_level((payload or {}).get("level") or (qs.get("level") or [None])[0])
            if payload is None:
                if path != "/api/agent/targets":
                    return self.send_error(HTTPStatus.NOT_FOUND)
                agents.reader(self.client_address[0], self.headers)
                mark, fresh = agents.mark_of(self.headers.get("Cookie")), None
                if not mark:
                    fresh = agents.new_mark()
                    mark = fresh["mark"]
                return self._send_json(agents.targets(level, mark), headers={"Set-Cookie": fresh["header"]} if fresh else None)
            mark = agents.writer(self.client_address[0], self.headers)
            if path == "/api/agent/grant":
                return self._send_json({"ok": True, **agents.allow(level, mark, payload)})
            if path == "/api/agent/revoke":
                return self._send_json({"ok": True, **agents.revoke(level, mark, payload)})
            return self._send_json({"error": f"Unknown endpoint {path}"}, status=404)
        except agents.Denied as exc:
            return self._send_json({"error": exc.say, "code": exc.code}, status=exc.status)
        except (PlayError, ValueError, TypeError) as exc:
            return self._send_json({"error": str(exc)}, status=400)

    def _attributes(self, path: str, payload: dict = None) -> None:
        """Hand attributes: the matrix that ships with the package, and one cell of it run again on this machine.
        Nothing here touches a body."""
        from cyberstudio.attributes import catalog
        from cyberstudio.play.level import PhysicsUnavailable, PlayError, require_physics
        try:
            if payload is None:
                if path == "/api/attributes/pick":
                    return self._send_json({**catalog.overview(), "cli": cli_name()})
                return self.send_error(HTTPStatus.NOT_FOUND)
            if path == "/api/attributes/cell":
                object_id = catalog.known_object(str(payload.get("object") or ""))
                attribute_id = catalog.attribute(str(payload.get("attribute") or ""))["id"]
                require_physics()
                from cyberstudio.attributes import matrix
                shipped = catalog.shipped_cell(catalog.load(), object_id, attribute_id)
                return self._send_json({"ok": True, **matrix.cell(object_id, attribute_id, shipped=shipped, search=bool(payload.get("search")))})
            return self._send_json({"error": f"Unknown endpoint {path}"}, status=404)
        except PhysicsUnavailable as exc:
            return self._send_json({"error": str(exc), "physics_missing": True}, status=503)
        except (PlayError, ValueError, TypeError) as exc:
            return self._send_json({"error": str(exc)}, status=400)

    def _manual(self, path: str) -> None:
        """A page or a file of the manual. Folders end with a slash, so that the links of a page lead where they say."""
        from cyberstudio import manual
        rel = unquote(path[len("/manual"):])
        found = manual.target(rel)
        if found is None:
            body = (manual.notice(rel) if manual.folder() is None else "<!doctype html><title>Not in the manual</title><p>This address is not in the manual. <a href=\"/manual/\">Open the manual</a>").encode("utf-8")
            self.send_response(HTTPStatus.NOT_FOUND)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if found.name == "index.html" and not path.endswith(("/", "/index.html")):
            # The address is written from the folder that was found, not from the words of the request.
            try:
                inside = found.parent.relative_to(manual.folder()).as_posix()
            except (TypeError, ValueError):
                inside = "."
            self.send_response(HTTPStatus.MOVED_PERMANENTLY)
            self.send_header("Location", "/manual/" + ("" if inside == "." else quote(inside) + "/"))
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self._serve_file(found)

    def _challenge_api(self, path, qs, payload=None):
        from cyberstudio.agent_bridge import web as guard
        from cyberstudio import codex_play, object_trial
        from cyberstudio.play.level import PlayError
        try:
            guard.reader(self.client_address[0], self.headers)
            if payload is not None:
                origin = urlparse(self.headers.get("Origin",""))
                if origin.scheme not in ("http","https") or origin.netloc != self.headers.get("Host") or self.headers.get_content_type() != "application/json":
                    return self._send_json({"error":"Use the local challenge page."}, status=403)
                if not isinstance(payload,dict):
                    raise ValueError("Expected JSON object.")
            if path.startswith("/api/handbench/") and payload is None:
                from cyberstudio import handboard
                if path == "/api/handbench/board":
                    return self._send_json(handboard.board(qs.get("task", ["A1"])[0]))
                if path == "/api/handbench/report":
                    return self._send_json(handboard.report(qs.get("run", [""])[0]),
                                           headers={"Content-Disposition": "attachment; filename=handbench.json"})
                return self._send_json({"error": "Unknown endpoint"}, status=404)
            if path == "/api/experiments" and payload is None:
                if "name" in qs:
                    return self._send_json(experiment_records.get_experiment(qs["name"][0]))
                return self._send_json(experiment_records.list_experiments(
                    task=qs.get("task",[None])[0],q=qs.get("q",[None])[0],limit=int(qs.get("limit",["20"])[0])))
            if path == "/api/grasp-library" and payload is None:
                return self._send_json(object_trial.inventory())
            if path == "/api/object-trial/replay" and payload is None:
                from .object_media import replay_path
                if set(qs) != {"object", "run", "index"} or any(len(v)!=1 for v in qs.values()):
                    raise ValueError("Use one saved condition")
                file=replay_path(qs["object"][0],qs["run"][0],int(qs["index"][0]))
                return self._serve_file(file)
            if path == "/api/object-trial":
                if payload is not None and payload.get("action") == "replay":
                    from .object_media import create
                    if set(payload)!={"object","run","index","action"} or qs:
                        raise ValueError("Use a saved trial")
                    return self._send_json({"url":create(payload["object"],payload["run"],payload["index"])})
                if payload is None and "experiment" in qs:
                    record=experiment_records.get_experiment(qs.pop("experiment")[0])
                    if record["kind"]!="object_trial" or record["inputs"]["object"]!=qs.get("object",["bottle-cap"])[0]:
                        raise ValueError("This experiment belongs to a different object.")
                    if "run" in qs and qs["run"]!=[record["run_id"]]:
                        raise ValueError("The selected run does not match the experiment.")
                    qs["run"]=[record["run_id"]]
                return self._send_json(experiment_names.decorate_objects(object_trial.handle(qs,payload)))
            if payload is None:
                if qs.get("check")==["1"]:
                    info=codex_play.probe()
                    who=guard.mark_of(self.headers.get("Cookie"))
                    new=None
                    if not who:
                        new=guard.new_mark()
                        who=new["mark"]
                    return self._send_json({**info,"header":guard.HEADER,"token":guard.token(who)},headers={"Set-Cookie":new["header"]} if new else None)
                return self._send_json({"job":experiment_names.job_name(codex_play.get((qs.get("id") or [None])[0]))})
            guard.writer(self.client_address[0], self.headers)
            if set(payload)=={"action","id"} and payload["action"]=="stop":
                return self._send_json(codex_play.stop(payload["id"]))
            if set(payload)!={"action","rounds","seed","challenge","model","consent"} or payload["action"]!="start" or payload["consent"]!="one-session" or not isinstance(payload["model"],str) or not payload["model"] or len(payload["model"])>100:
                raise ValueError("Review the plan and grant one session.")
            out=codex_play.start(payload["seed"],payload["rounds"],payload["challenge"],payload["model"])
            return self._send_json(out)
        except guard.Denied as exc:
            return self._send_json({"error":exc.say},status=exc.status)
        except (ValueError,PlayError,TypeError) as exc:
            return self._send_json({"error":str(exc)},status=400)

    def _hand_bench(self, path: str) -> None:
        """Expose only viewer assets and the selected snapshot's public data files."""
        configured = os.environ.get("CYBERSTUDIO_BENCH_DIR")
        root = Path(configured).expanduser() if configured else PACKAGE_ROOT.parents[2] / "bench"
        assets = root / "web" / "assets" / "hand-bench"
        if not configured and not (assets / "tasks.json").is_file():
            # Older local previews stored generated files alongside the application.
            assets = WEB_ROOT / "assets" / "hand-bench"
        if path == "/bench-files/status.json":
            ready = (root / "metadata/index.parquet").is_file() and (assets / "tasks.json").is_file()
            if ready:
                ready = all(
                    (root / f"videos/A{i}.mp4").is_file() and (root / f"schema/A{i}.json").is_file()
                    and (root / f"data/A{i}").is_dir() and (assets / f"A{i}.jpg").is_file()
                    for i in range(1, 6)
                )
            return self._send_json({"ready": ready})
        if path.startswith("/assets/hand-bench/"):
            name = path[len("/assets/hand-bench/"):]
            if not re.fullmatch(r"tasks\.json|A[1-5]\.jpg|A[1-5]_[a-z0-9_]+\.json", name):
                return self.send_error(HTTPStatus.NOT_FOUND)
            return self._serve_file(assets / name)
        name = path[len("/bench-files/"):]
        if not re.fullmatch(r"data/(A[1-5])/\1_[a-z0-9_]+\.parquet|videos/A[1-5]\.mp4|"
                            r"schema/A[1-5]\.json|metadata/index\.parquet", name):
            return self.send_error(HTTPStatus.NOT_FOUND)
        return self._serve_file(root / name, download=name.endswith((".json", ".parquet")))

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith("/hardware-files/"):
            name = parsed.path[len("/hardware-files/"):]
            if not re.fullmatch(r"(?:wuji22|unitree-h2|apollo|apollo-wuji22)\.(?:glb|webp)", name):
                return self.send_error(404)
            path = HOME / "hardware" / name
            if path.is_symlink():
                return self.send_error(404)
            return self._serve_file(path)
        if parsed.path.startswith("/assets/physics/live/"):
            from cyberstudio.physics_media import serve_cached
            if serve_cached(self, parsed.path):
                return
        if parsed.path in ("/api/physics/parameters", "/api/physics/objects"):
            return self._physics_download(parsed.query, objects=parsed.path == "/api/physics/objects")

        if parsed.path == "/api/grasp-arena" or parsed.path.startswith("/api/grasp-arena/"):
            from cyberstudio import arena_http
            return arena_http.api(self, parsed.path, parse_qs(parsed.query, keep_blank_values=True))
        if parsed.path == "/api/free-grasp" or parsed.path.startswith("/api/free-grasp/"):
            from cyberstudio import free_http
            return free_http.api(self, parsed.path, parse_qs(parsed.query, keep_blank_values=True))
        qs = parse_qs(parsed.query)
        if parsed.path in ("/api/bench-codex", "/api/bench-codex/policy", "/api/bench-codex/replay"):
            from cyberstudio import bench_codex
            return bench_codex.api(self, parsed.path, qs)
        if parsed.path in ("/api/codex-play","/api/object-trial","/api/experiments","/api/grasp-library","/api/object-trial/replay","/api/handbench/board","/api/handbench/report"):
            return self._challenge_api(parsed.path,qs)
        if parsed.path.startswith("/api/play/"):
            return self._play(parsed.path, qs)
        if parsed.path.startswith("/api/attributes/"):
            return self._attributes(parsed.path)
        if parsed.path.startswith("/api/agent/"):
            return self._agents(parsed.path, qs)
        body_name = (qs.get("body") or ["Adam"])[0]

        if parsed.path == "/mcp":
            return self._mcp("GET")
        screen = parsed.path.rstrip("/") or "/"   # the static copy serves a screen as a folder: the same address works here
        if parsed.path.startswith(("/bench-files/", "/assets/hand-bench/")):
            return self._hand_bench(parsed.path)
        # These views share the Pinch workspace. The top-level document owns
        # authorization and keeps try.html's existing DENY / frame-ancestors policy.
        parts = {"/pinch", "/cyberphysics", "/play", "/fit", "/attributes", "/physics",
                 "/physics/recordings", "/hardware", "/objects/challenge", "/slide"}
        if screen.startswith("/_physics/"):
            inside = screen[len("/_physics"):]
            if inside in parts:
                return self._serve_file(WEB_ROOT / PAGES[inside])
            return self.send_error(HTTPStatus.NOT_FOUND)
        if screen in parts:
            return self._serve_file(WEB_ROOT / "try.html")
        if screen in PAGES:
            return self._serve_file(WEB_ROOT / PAGES[screen])
        if screen == "/manual" or parsed.path.startswith("/manual/"):
            return self._manual(parsed.path)
        if parsed.path.startswith("/media/"):   # large recordings the user keeps outside the package, for example the head-camera video
            name = parsed.path[len("/media/"):]
            if not name or "/" in name or name.startswith("."):
                return self.send_error(HTTPStatus.FORBIDDEN)
            return self._serve_file(MEDIA_ROOT / name)
        if parsed.path == "/api/media":   # lets a page ask before it loads, so a missing recording is a notice and not a failed request
            names = sorted(p.name for p in MEDIA_ROOT.iterdir() if p.is_file() and not p.name.startswith(".")) if MEDIA_ROOT.is_dir() else []
            return self._send_json({"files": names})
        if parsed.path == "/api/connect/check":   # how far one AI app is from running a task here, step by step
            from cyberstudio import connect
            try:
                return self._send_json(connect.check((qs.get("client") or ["claude-code"])[0]))
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, status=400)
        if parsed.path == "/api/events":   # what was clicked on the first screen, as counts, from the file of this machine
            from cyberstudio import events
            return self._send_json(events.summary())
        if parsed.path == "/api/flow":
            return self._send_json(flow_state())
        if parsed.path == "/api/memory":
            try:
                return self._send_json(cybermemory.index())
            except Exception as exc:
                return self._send_json({"error": str(exc)}, status=400)
        if parsed.path == "/api/arena":
            try:
                return self._send_json(arena.board((qs.get("season") or [arena.DEFAULT_SEASON])[0], (qs.get("unit") or [None])[0]))
            except Exception as exc:
                return self._send_json({"error": str(exc)}, status=400)
        if parsed.path == "/api/reference":
            try:
                return self._send_json(reference_replay((qs.get("skill") or [TASK_ID])[0], int((qs.get("stride") or ["4"])[0])))
            except Exception as exc:
                return self._send_json({"error": str(exc)}, status=400)
        if parsed.path.startswith("/assets/"):
            rel = parsed.path[len("/assets/"):]
            target = (WEB_ROOT / "assets" / rel).resolve()
            if str(target).startswith(str((WEB_ROOT / "assets").resolve())):
                return self._serve_file(target)
            return self.send_error(HTTPStatus.FORBIDDEN)

        if parsed.path == "/api/meta":
            return self._send_json(
                {
                    "joints": [{"id": j[0], "group": j[1], "label": j[2], "min": j[3], "max": j[4]} for j in JOINT_SPECS],
                    "poses": list(POSES.keys()),
                    "tactile_channels": TACTILE_CHANNELS,
                    "cyberhub": CYBERHUB_SKILLS,
                    "task": task_meta(),
                    "version": __version__,
                    "evidence_levels": EVIDENCE_LEVELS,
                    "backends": list_backends(),
                    "hub_fingerprint": hub_fingerprint(),
                    "home_id": HOME_ID,
                    "mcp_config": mcp_config(),
                    "cli": cli_name(),
                }
            )

        if parsed.path == "/api/bodies":
            WORKSPACES_ROOT.mkdir(parents=True, exist_ok=True)
            names = sorted([p.name for p in WORKSPACES_ROOT.iterdir() if p.is_dir() and (p / "state.json").exists()])
            if not names:
                PhysicalWorkspace("Adam").ensure_initialized()
                names = ["adam"]
            return self._send_json({"bodies": names})

        ws = PhysicalWorkspace(body_name)
        ws.ensure_initialized()

        if parsed.path == "/api/state":
            state = ws.load_state()
            files = ["BODY.yaml", "MEMORY.md"] + [
                f"skills/{sid}/SKILL.md" for sid in state.get("installed_skills", [])
            ]
            return self._send_json({"state": state, "files": files, "workspace_dir": str(ws.dir)})

        if parsed.path == "/api/report":
            return self._send_json(build_report(ws))

        if parsed.path == "/api/clip":
            clip = ws.load_state().get("last_clip")
            target = (ws.dir / clip["path"]).resolve() if clip else None
            if target is None or ws.dir.resolve() not in target.parents:
                return self.send_error(HTTPStatus.NOT_FOUND)
            return self._serve_file(target, download=True)

        if parsed.path == "/api/file":
            rel = (qs.get("path") or ["MEMORY.md"])[0]
            try:
                content = ws.read_file(rel)
                return self._send_json({"path": rel, "content": content})
            except Exception as exc:
                return self._send_json({"error": str(exc)}, status=400)

        self.send_error(HTTPStatus.NOT_FOUND)

    def _mcp(self, method: str) -> None:
        """MCP over HTTP for clients that take a URL instead of a command. The tools are the ones `cyberstudio mcp` serves."""
        from cyberstudio import mcp_server   # imported here because mcp_server imports this module
        n = int(self.headers.get("Content-Length") or 0)
        host, port = self.server.server_address[:2]
        local = f"http://{'127.0.0.1' if host in ('', '0.0.0.0', '::') else host}:{port}"
        status, headers, payload = mcp_server.handle_http(method, self.headers, self.rfile.read(n) if n > 0 else b"", local)
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else b""
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        if data:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_DELETE(self) -> None:
        if urlparse(self.path).path == "/mcp":
            return self._mcp("DELETE")
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path in ("/api/spin/run","/api/spin/kit"):
            if self.headers.get_content_type() != "application/json" or self.headers.get('Origin','') not in ('',f'http://localhost:{self.server.server_port}',f'http://127.0.0.1:{self.server.server_port}'):
                return self.send_error(403)
            from cyberstudio.spinlab import runner
            try:
                if not 0 < int(self.headers.get("Content-Length", 0)) < 1000: raise ValueError
                cfg = runner.parameters(self._read_json())
            except (TypeError, ValueError):
                return self.send_error(400)
            with runner.LOCK:
                if parsed.path.endswith('/run'):
                    return self._send_json(runner.experiment(cfg))
                content = runner.kit(cfg)
            self.send_response(200)
            self.send_header("Content-Type","application/zip")
            self.send_header("Content-Disposition","attachment; filename=CyberStudio-Spin.zip")
            self.send_header("Content-Length",str(len(content)))
            self.end_headers()
            self.wfile.write(content)
            return
        if parsed.path == "/api/grasp-arena" or parsed.path.startswith("/api/grasp-arena/"):
            from cyberstudio import arena_http
            return arena_http.api(self, parsed.path, parse_qs(parsed.query, keep_blank_values=True))
        if parsed.path == "/api/free-grasp" or parsed.path.startswith("/api/free-grasp/"):
            from cyberstudio import free_http
            return free_http.api(self, parsed.path, parse_qs(parsed.query, keep_blank_values=True))
        if parsed.path.startswith("/api/handbench/"):
            return self._send_json({"error": "The local leaderboard is read-only. Submit through the evaluator."},
                                   status=405, headers={"Allow": "GET"})
        if parsed.path == "/mcp":
            return self._mcp("POST")
        if parsed.path == "/api/clip":   # raw video bytes, not JSON
            qs = parse_qs(parsed.query)
            try:
                n = int(self.headers.get("Content-Length", "0"))
                ws = PhysicalWorkspace((qs.get("body") or ["Adam"])[0])
                ws.ensure_initialized()
                ext = "mp4" if "mp4" in (self.headers.get("Content-Type") or "") else "webm"
                clip = ws.save_clip(self.rfile.read(n) if n > 0 else b"", label=(qs.get("label") or ["practice"])[0], ext=ext)
                return self._send_json({"ok": True, "clip": clip, "file": str(ws.dir / clip["path"])})
            except Exception as exc:
                return self._send_json({"error": str(exc)}, status=400)
        try:
            payload = self._read_json()
        except Exception as exc:
            return self._send_json({"error": f"Invalid JSON: {exc}"}, status=400)
        if parsed.path == "/api/bench-codex":
            from cyberstudio import bench_codex
            return bench_codex.api(self, parsed.path, parse_qs(parsed.query), payload)
        if parsed.path in ("/api/codex-play","/api/object-trial"):
            if not isinstance(payload,dict):return self._send_json({"error":"Expected object."},status=400)
            return self._challenge_api(parsed.path,parse_qs(parsed.query),payload)
        if parsed.path == "/api/events":   # before a body is made: an event belongs to no body
            from cyberstudio import events
            try:
                return self._send_json({"ok": True, "event": events.record(payload)})
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, status=400)
        if parsed.path.startswith("/api/play/"):   # before a body is made: a physics level has none
            return self._play(parsed.path, parse_qs(parsed.query), payload if isinstance(payload, dict) else {})
        if parsed.path.startswith("/api/attributes/"):
            return self._attributes(parsed.path, payload if isinstance(payload, dict) else {})
        if parsed.path.startswith("/api/agent/"):
            return self._agents(parsed.path, parse_qs(parsed.query), payload if isinstance(payload, dict) else {})

        body_name = str(payload.get("body") or payload.get("name") or "Adam")
        ws = PhysicalWorkspace(body_name)
        ws.ensure_initialized()

        try:
            if parsed.path == "/api/adopt":
                new_name = str(payload.get("name") or "Adam").strip() or "Adam"
                ws2 = PhysicalWorkspace(new_name)
                st = ws2.ensure_initialized()
                return self._send_json({"ok": True, "state": st, "workspace_dir": str(ws2.dir)})

            if parsed.path == "/api/pose":
                res = ws.set_pose(
                    pose_name=payload.get("pose"), joints_deg=payload.get("joints_deg"), hand=str(payload.get("hand") or "both"),
                )
                return self._send_json({"ok": True, "result": res, "state": ws.load_state()})

            if parsed.path == "/api/stage":
                res = ws.play_stage(payload.get("stage"))
                return self._send_json({"ok": True, "result": res, "state": ws.load_state()})

            if parsed.path == "/api/skills/install":
                sk = ws.install_skill(payload["skill_id"])
                return self._send_json({"ok": True, "skill": sk, "state": ws.load_state()})

            if parsed.path == "/api/practice":
                summary = ws.practice(
                    skill_id=str(payload.get("skill_id") or TASK_ID),
                    rounds=int(payload.get("rounds", 4)),
                    trials_per_round=int(payload.get("trials_per_round", 240)),
                    budget_usd=float(payload.get("budget_usd", 15.0)),
                    human_demo_boost=float(payload.get("human_demo_boost", 0.0)),
                    seed=int(payload["seed"]) if payload.get("seed") is not None else None,
                    backend=str(payload.get("backend") or "surrogate"),
                    agent={"via": "http", "client": payload.get("agent_client") or "web-workspace", "model": payload.get("agent_model")},
                )
                return self._send_json({"ok": True, "report": summary, "state": ws.load_state()})

            if parsed.path == "/api/arena/submit":
                placement = arena.submit_from_body(
                    ws, str(payload.get("unit") or ""), author=str(payload.get("author") or ""),
                    agent={"via": "http", "client": payload.get("agent_client") or "web-workspace", "model": payload.get("agent_model")},
                )
                return self._send_json({"ok": True, "placement": placement})

            if parsed.path == "/api/ingest_eval":
                doc = ws.ingest_eval(str(payload["skill_id"]), str(payload["log"]), checkpoint=payload.get("checkpoint"))
                return self._send_json({"ok": True, "eval": doc, "state": ws.load_state()})

            if parsed.path == "/api/chat":
                out = route_natural_chat(ws, str(payload.get("message") or ""), challenge=str(payload.get("challenge") or ""), intent=payload.get("intent"),
                                         grant=payload.get("grant") if isinstance(payload.get("grant"), dict) else None, key=str(payload.get("key") or ""),
                                         carried=payload.get("carried") if isinstance(payload.get("carried"), dict) else None)
                return self._send_json({"ok": True, **out})

            if parsed.path == "/api/file":
                ws.write_file(str(payload["path"]), str(payload["content"]))
                return self._send_json({"ok": True, "path": payload["path"]})

            if parsed.path == "/api/real_eval":
                sid = str(payload.get("skill_id") or ws.load_state().get("active_skill") or TASK_ID)
                ticket = ws.export_real_eval(sid, requester=str(payload.get("requester", "Workspace User")))
                return self._send_json({"ok": True, "ticket": ticket, "state": ws.load_state()})

            if parsed.path == "/api/feishu_report":
                res = send_feishu_report(ws.load_state(), user_id=payload.get("user_id"))
                return self._send_json(res)

            return self._send_json({"error": f"Unknown endpoint {parsed.path}"}, status=404)
        except Exception as exc:
            return self._send_json({"error": str(exc)}, status=400)


class StudioServer(ThreadingHTTPServer):
    # The stdlib backlog of 5 resets connections when a few browsers open a screen at once:
    # each screen fetches a dozen assets over parallel connections.
    request_queue_size = 128


def run_server(host: str = "127.0.0.1", port: int = 8791) -> None:
    PhysicalWorkspace("Adam").ensure_initialized()
    experiment_records.refresh()
    srv = StudioServer((host, port), CyberStudioHandler)
    sys.stderr.write(f"\n[CyberStudio] Live at http://{host}:{port} (pipeline); Adam's workspace at http://{host}:{port}/workspace\n")
    sys.stderr.write(f"[CyberStudio] Workspaces dir: {WORKSPACES_ROOT}\n\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.server_close()


if __name__ == "__main__":
    p = int(sys.argv[1]) if len(sys.argv) > 1 else 8791
    run_server(port=p)
