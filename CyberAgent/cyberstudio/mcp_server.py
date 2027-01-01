#!/usr/bin/env python3
"""
CyberStudio — MCP (Model Context Protocol) JSON-RPC 2.0 server, over stdio and over HTTP.
Zero external dependencies (Python 3.9+ stdlib).
Works with any MCP client. The stdio server is what the agent plugin (plugin.json, mcp.json), the Claude Desktop bundle
and `cyberstudio connect` start. The workspace page serves the same tools at /mcp (Streamable HTTP) for clients that
take a URL instead of a command.
"""

import ipaddress
import json
import secrets
import signal
import sys
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Tuple
from urllib.parse import urlparse

# Ensure package root is importable when invoked as a script
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cyberstudio import __version__, arena, connect, vocab
from cyberstudio.backends import get_backend, list_backends
from cyberstudio.engine import CYBERHUB_SKILLS, POSES, STAGE_IDS, TASK_ID, task_meta
from cyberstudio.feishu import send_feishu_report
from cyberstudio.report import build_report
from cyberstudio.server import ensure_workspace
from cyberstudio.skillpack import EVIDENCE_LEVELS
from cyberstudio.workspace import PhysicalWorkspace

# Revisions this server speaks. It answers with the one the client asked for, or the newest it knows.
PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18")
PROTOCOL_VERSION = PROTOCOL_VERSIONS[-1]

# Sent in the handshake, so a client that never loads the skill file still gets the rules for quoting a number.
INSTRUCTIONS = (
    "CyberStudio gives you a body: two Virtual CyberDex hands, 23-DoF each. The flow is built to end on a real "
    "robot, and today the body runs in simulation: report every number as a simulation result with its evidence "
    "level, because the real-hardware level has no record yet. Practice numbers come from a parametric practice "
    "model with no physics: report them as evidence 'surrogate'. play_stage and move_hand show a keyframe "
    "motion preview. Tactile values are raw ADC observations, never calibrated forces. A real-robot test package "
    "(export_real_eval) is a local file and a request, never a result, and it is sent nowhere. Arena season 0 tests the pipeline and has no ranking weight. "
    "'agent_model' and 'author' are recorded as declared, not checked. Start with adopt_body, then practice_skill, "
    "then get_morning_report. open_workspace gives the user a 3D page to watch. "
    "For Pinch use get_physics_level, then run_physics_policy with a "
    "policy you wrote as data. Its numbers are CPU physics rollouts of one recorded grasp: report them as evidence "
    "'physics_rollout', a simulation result, and say that the score is on public starts. "
    "record_physics_clip writes a short video of one rollout that you can send to the person you work for: send its "
    "caption with it. start_physics_task runs a search inside a budget on one challenge: the budget is the person's "
    "to give, so ask for it and never choose it. Being connected is not a result: report what a task says about "
    "how it ended, and a task that stopped or failed as exactly that. When a task ends, give the person the "
    "comparison and its 'open' link; they decide whether to keep the new version, go back or try again, and "
    "keep_physics_version acts only on their say. explain_physics_run says which check fails first and where: its "
    "causes are guesses, so say them as guesses, and say 'not available' for what it lists as unavailable. "
    "pack_physics_challenge and export_real_eval write a file on this machine: say exported, never sent. "
    "Use get_bench_challenge and get_bench_board for the local object challenges and CyberHand-Bench. "
    "run_object_grasp tests one allowed object grasp on 20 simulated conditions. Agree on a budget first. "
    "Only report a score after a complete evaluation. A demonstration or practice trial has no rank. "
    "For past results, use list_experiments and then get_experiment with an exact name from the list. "
    "Summarize the task and recorded outcome for the person. Keep internal IDs for technical follow-up."
)

from cyberstudio.attributes import library as _grasp_library
BENCH_TASKS = (*_grasp_library.ITEMS, "A1", "A2", "A3", "A4", "A5", "all")

TOOLS_SCHEMA = [
    {
        "name": "adopt_body",
        "description": "Adopt or switch to a named body: two Virtual CyberDex v1 hands (23-DoF each). Initializes its hackable workspace (BODY.yaml, MEMORY.md, skills/) with the Assembling Christmas task installed.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Body name, e.g. Adam", "default": "Adam"},
            },
        },
    },
    {
        "name": "get_body_status",
        "description": "Inspect both Virtual CyberDex hands: J0-J22 angles per hand, 11-ch 200 Hz raw ADC tactile observations (tactile_calibrated_force: false), installed skills, and the latest practice report.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "body": {"type": "string", "default": "Adam"},
            },
        },
    },
    {
        "name": "move_hand",
        "description": f"Move one or both Virtual CyberDex hands (23-DoF each) to a named preset pose ({', '.join(POSES.keys())}) or a custom 23-element joint angle list in degrees. Syncs live with the 3D Web Workspace.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "body": {"type": "string", "default": "Adam"},
                "pose": {"type": "string", "description": "Preset pose name"},
                "hand": {"type": "string", "enum": ["right", "left", "both"], "default": "both"},
                "joints_deg": {
                    "type": "array",
                    "items": {"type": "number"},
                    "description": "Optional explicit 23-DoF joint angles [J0..J22] in degrees",
                },
            },
        },
    },
    {
        "name": "play_stage",
        "description": f"Replay stages of the Assembling Christmas task on both hands in the 3D workspace. 'stage' is a stage id ({', '.join(STAGE_IDS)}), a number 1-12, a group (Unbox, Glue, Assemble), a policy id, or 'all'. This is a keyframe motion preview, not a physics rollout.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "body": {"type": "string", "default": "Adam"},
                "stage": {"type": "string", "default": "all"},
            },
        },
    },
    {
        "name": "list_cyberhub_skills",
        "description": "Browse CyberHub: the Assembling Christmas task (12 stages, no reset), its seven policies, and skills that stand alone. Each entry says which evidence levels it carries (keyframe_preview, surrogate, kinematic_reference, teacher_replay) and whether a physics training task is attached. A standalone skill can be installed and planned, not practiced.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "install_skill",
        "description": "Install a CyberHub skill into the agent's workspace (skills/<id>/SKILL.md & policy.json).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "body": {"type": "string", "default": "Adam"},
                "skill_id": {"type": "string", "enum": list(CYBERHUB_SKILLS.keys())},
            },
            "required": ["skill_id"],
        },
    },
    {
        "name": "practice_skill",
        "description": "Practice a skill. With skill_id 'assembling-christmas' it runs the full 12-stage chain 256 times per round with no reset, over four rounds: original starts, actual hand-offs, hand-offs with realigned motion, and more training. It reports where the chain breaks (CyberPhysics-Diag), updates MEMORY.md and eval_cert.json, and replays both hands in the 3D workspace. With a policy id it practices that one policy. The default backend 'surrogate' is a parametric practice model, not a physics simulator: report its numbers as evidence level 'surrogate'. The result carries the seed, so the same call with that seed gives the same numbers.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "body": {"type": "string", "default": "Adam"},
                "skill_id": {"type": "string", "enum": list(CYBERHUB_SKILLS.keys()), "default": TASK_ID},
                "rounds": {"type": "integer", "default": 4, "minimum": 2, "maximum": 12},
                "trials_per_round": {"type": "integer", "default": 240, "minimum": 40, "maximum": 2000},
                "budget_usd": {"type": "number", "default": 15.0, "description": "Most this one run may cost. The run is refused before it starts if its estimated cost is above this or above the body's remaining practice budget."},
                "human_demo_boost": {"type": "number", "default": 0.0, "description": "Optional 0.0-1.0 boost simulating targeted CyberGlove recovery demos"},
                "seed": {"type": "integer", "description": "Optional. Fix it to repeat a run exactly."},
                "agent_model": {"type": "string", "description": "The model you are, as you would name it to a user. Recorded on the certificate as declared; it does not change the run."},
                "backend": {"type": "string", "enum": ["surrogate", "mimic"], "default": "surrogate", "description": "'mimic' is physics training on a CUDA machine; it is not runnable from here, use plan_physics_training."},
            },
        },
    },
    {
        "name": "read_physical_memory",
        "description": "Read the agent's human-readable hackable Physical Memory (MEMORY.md) and BODY.yaml.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "body": {"type": "string", "default": "Adam"},
            },
        },
    },
    {
        "name": "export_real_eval",
        "description": "Export a real-robot test package: the policy and its practice certificate (SHA-256) are written to real_eval_queue/ on this machine as a ticket. It is a local file. A remote lab is not connected yet, so nothing is sent or scheduled: say 'exported' or 'written', never 'sent' or 'submitted'. A ticket is a request, never a result.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "body": {"type": "string", "default": "Adam"},
                "skill_id": {"type": "string", "enum": list(CYBERHUB_SKILLS.keys())},
                "requester": {"type": "string", "description": "Defaults to the name of the connected client"},
            },
            "required": ["skill_id"],
        },
    },
    {
        "name": "send_morning_report",
        "description": "Optional convenience: send the latest practice report to Feishu via lark-cli. Needs a recipient (user_id, CYBERSTUDIO_FEISHU_USER_ID or config.json). For any other channel use get_morning_report.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "body": {"type": "string", "default": "Adam"},
                "user_id": {"type": "string", "description": "Optional Feishu open_id"},
            },
        },
    },
    {
        "name": "get_morning_report",
        "description": "The latest practice report as text, with its evidence level and the files that go with it (the newest recorded clip, watermarked PRACTICE MODEL, and the certificate). Send it through your own channel and keep the evidence line next to the numbers.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "body": {"type": "string", "default": "Adam"},
            },
        },
    },
    {
        "name": "plan_physics_training",
        "description": "The exact CyberMimic commands that train and evaluate a skill in physics simulation (needs Linux and an NVIDIA GPU), and how to record the result afterwards. Available for skills that carry a teacher reference.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "skill_id": {"type": "string", "enum": list(CYBERHUB_SKILLS.keys())},
            },
            "required": ["skill_id"],
        },
    },
    {
        "name": "open_workspace",
        "description": "Start the local 3D workspace page for this machine's bodies, if it is not already running, and return its URL. The same server also serves the five screens of the flow from recording to memory (pipeline_url), the arena page at /arena and the physics level at /play. A page started here stops when this agent session ends.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "port": {"type": "integer", "default": 8791, "description": "First port to try. The next nine are tried if it is taken."},
            },
        },
    },
    {
        "name": "get_arena",
        "description": "The stage-level arena: its rules, its known limits, the units that can be entered (each policy and the full chain) and the boards. Scores are recomputed by the environment from each entry's settings. Season 0 runs on the practice model (evidence 'surrogate') and is a pipeline test: do not present a place on it as an achievement.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "unit": {"type": "string", "description": "Optional. One policy id or 'chain'. Without it every board is returned."},
            },
        },
    },
    {
        "name": "submit_to_arena",
        "description": "Enter a unit in the arena with the settings this body last practiced. The environment scores them from a seed derived from the settings themselves, so the score cannot be chosen. Identical settings are listed once. 'author' and 'agent_model' are recorded as declared, not checked. For a physics entry pass 'physics_log' (the evaluator output) and 'checkpoint' instead; it goes on a separate board and is marked as not re-run.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "body": {"type": "string", "default": "Adam"},
                "unit": {"type": "string", "description": "A policy id (cut-tape, open-box, lift-box, pour-parts, tidy-up, glue-base, assemble-tree) or 'chain'"},
                "author": {"type": "string", "description": "Who enters: a person, a team or a handle"},
                "agent_model": {"type": "string", "description": "The model you are, as you would name it to a user"},
                "physics_log": {"type": "string", "description": "Optional. Output of CyberMimic's eval_track.py for a physics entry"},
                "checkpoint": {"type": "string", "description": "Name of the evaluated checkpoint. Required with physics_log"},
            },
            "required": ["unit"],
        },
    },
    {
        "name": "get_physics_level",
        "description": "The physics level: one recorded grasp of a person, moved onto a CyberDex hand and run in a CPU physics simulation (MuJoCo) on this machine. Returns the task, what a policy sees (18 numbers) and moves (one residual per joint), the policy formats, the timeline of the grasp, how a run is scored (a grid of fingertip frictions and starts), what the reference scores with nothing added, a small policy to start from and the known limits. Unlike practice_skill this is real contact physics: report its numbers as evidence 'physics_rollout', a simulation result. Needs numpy and mujoco here; the answer says if they are missing.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "level": {"type": "string", "default": "pinch"},
            },
        },
    },
    {
        "name": "run_physics_policy",
        "description": "Score a policy of your own on the physics level: 63 rollouts (7 fingertip frictions x 9 starts), a few seconds on a recent laptop. 'policy' is a cyberstudio.policy/v1 document (kind schedule, linear, mlp or sum; see get_physics_level). It is read as data and never executed. Without 'policy' the reference is played with nothing added. Returns the points, the grid, one line per cell saying which check failed and by how much, and the certificate file that `cyberstudio verify` re-runs. Evidence 'physics_rollout': in simulation, one recorded grasp.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "policy": {"type": "object", "description": "A cyberstudio.policy/v1 document. Omit to score the reference alone."},
                "run": {"type": "string", "description": "Instead of 'policy': the id of an earlier run on this machine, to score it again."},
                "challenge": {"type": "string", "description": "Optional. The challenge this score is for, for example pinch-2-5. The answer then names that cell, and the attempt is filed under the challenge."},
                "body": {"type": "string", "description": "Optional. The body this attempt belongs to. An attempt needs none."},
                "agent_model": {"type": "string", "description": "The model you are, as you would name it to a user. Recorded on the certificate as declared; it does not change the run."},
                "level": {"type": "string", "default": "pinch"},
            },
        },
    },
    {
        "name": "search_physics_policy",
        "description": "A starting point when you have no policy yet: random search over one joint offset held from the first touch to the release, then a full score of the best one found. The default 600 rollouts take about half a minute on a recent laptop; keep it under your client's tool timeout. The same seed gives the same policy on the same machine. Returns the policy, so you can read it, change it and score it with run_physics_policy. It tunes to the public starts and knows nothing about the hand: improve on it.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "rollouts": {"type": "integer", "default": 600, "minimum": 100, "maximum": 1500},
                "seed": {"type": "integer", "default": 0},
                "start_policy": {"type": "object", "description": "Optional. A schedule policy to continue the search from."},
                "agent_model": {"type": "string", "description": "The model you are. Recorded as declared."},
                "level": {"type": "string", "default": "pinch"},
            },
        },
    },
    {
        "name": "start_physics_task",
        "description": "Start a task with a budget on one challenge of the physics level (one cell: a fingertip friction and a start). CyberStudio's own search looks for a policy that gets the piece inside the circle there, and spends at most 'rollouts' simulations, the first measurement and the final check included. It follows a fixed rule and is not an agent: 'controller' is 'search' and 'model_requests' is 0. 'mode' says what it climbs: 'cell' works in the cell of the goal, under the circle you pass, and is the one to use when the person wants this one challenge solved. It may only shift the two wrist translations around the release, tries one candidate for each simulation in at most 4 rounds of at most 40, judges on the measured numbers at full precision, measures the version that passes a second time, and never spends more than 288. When the grip it starts from fails before the release it stops after the first measurement with 'detail_code' 'scope_limit': start from another grip. 'grid' tries every candidate down the whole grid and looks for a policy that holds in more cells. Both measure the whole grid before and after and report the cells that were gained and lost. 'rollouts' is the grant of the person you work for: ask them for it, never choose it yourself. Returns at once with a task id; read progress with get_physics_task and stop with stop_physics_task. The task runs inside this server and stops when this server stops; it is then kept as stopped and can go on inside the same grant ('resume': true with its 'task' id). Asking twice for the same challenge returns the task that is running, marked deduped. The same 'key' with another goal or budget is refused and starts nothing. One task at a time on a machine. A task never keeps a version: the person decides. Evidence 'physics_rollout': in simulation, one recorded grasp.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "challenge": {"type": "string", "description": "The challenge, for example pinch-2-5 or pinch-2-5@0123456789ab."},
                "rollouts": {"type": "integer", "minimum": 168, "maximum": 3000, "description": "The budget in simulations that the person allowed. At least 168 in the cell of the goal, 200 on the grid."},
                "mode": {"type": "string", "enum": ["cell", "grid"], "description": "Optional. What the search climbs: 'cell' (the cell of the goal, one simulation for each candidate, the wrist at the release only) or 'grid' (the whole grid). Default: 'cell' when 'circle_mm' is smaller than the level's own circle, else 'grid'."},
                "candidates": {"type": "integer", "minimum": 1, "maximum": 1000, "description": "Optional. Stop after this many candidates."},
                "circle_mm": {"type": "number", "description": "Optional. A smaller target circle than the level's own, 5 to 40 mm."},
                "seed": {"type": "integer", "default": 0},
                "run": {"type": "string", "description": "Optional. The run to start from. Default: the version kept for the challenge, at first the reference."},
                "body": {"type": "string", "description": "Optional. The body this task belongs to. A task needs none."},
                "key": {"type": "string", "description": "Optional. 8 to 64 letters or digits. A second call with the same key returns the first task and starts nothing."},
                "resume": {"type": "boolean", "default": False, "description": "True goes on with the stopped task named by 'task', inside the grant it was given."},
                "task": {"type": "string", "description": "With 'resume': the id of the stopped task."},
                "agent_model": {"type": "string", "description": "The model you are. Recorded as declared."},
                "level": {"type": "string", "default": "pinch"},
            },
        },
    },
    {
        "name": "get_physics_task",
        "description": "Read a task with a budget: its state (running, completed, no_improvement, stopped, error), why it ended (goal_reached, already_met, candidates_tried, budget_reached, stopped, error), how many simulations of the grant are spent and on what, the version it started from and the best one found under the same conditions, and whether it can go on. For a task in the cell of the goal, 'evidence_status' says whether the result was measured twice and the two measurements agree ('verified_simulation'), disagree ('inconclusive', which cannot be kept) or it was measured once ('unverified'), and 'detail_code' names a pause such as 'scope_limit'. Pass 'task', or 'challenge' for the last task of that challenge, or nothing for the one that is running. A stopped or failed task is not a result of the hand: report the exit as it is written.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {"type": "string", "description": "A task id, t- and ten hex digits."},
                "challenge": {"type": "string"},
                "level": {"type": "string", "default": "pinch"},
            },
        },
    },
    {
        "name": "stop_physics_task",
        "description": "Stop a running task. It finishes the simulation it is in, checks the best candidate it has on the whole grid, and stops. What it finished is kept, and the task can go on later inside the same grant. Without 'task' the one that is running is stopped.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {"type": "string"},
                "level": {"type": "string", "default": "pinch"},
            },
        },
    },
    {
        "name": "explain_physics_run",
        "description": "Explain one version on one challenge of the physics level: the three checks with what was measured next to what each is held against, the first check that fails, the step of the rollout at which it breaks, a link that opens the first screen on that step, and the possible causes. Every cause is a guess and says so: nothing in a rollout measures why a check fails, so report a cause as a guess and name what it rests on. 'unavailable' lists what a rollout does not sample: say those are not available and never fill them in. Without 'run' the version that is kept. A rollout that ships with the level is read and nothing is run; any other version is played once (one simulation), and 'simulations' says so. Writes nothing. Evidence 'physics_rollout': in simulation.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "challenge": {"type": "string", "description": "The challenge, for example pinch-2-5."},
                "run": {"type": "string", "description": "Optional. 'reference', the id of a run on this machine, or the name of an example that ships with the level. Default: the version that is kept."},
                "circle_mm": {"type": "number", "description": "Optional. Judge under a smaller target circle than the level's own, 5 to 40 mm. Nothing is simulated for it."},
                "level": {"type": "string", "default": "pinch"},
            },
            "required": ["challenge"],
        },
    },
    {
        "name": "keep_physics_version",
        "description": "Keep a version on a challenge, or go back one. Call it only when the person you work for said so: a task never keeps a version, and neither do you on your own. 'action' keep takes the 'run' you name, or without one the version the last finished task found. A version its task found to be no better is refused, so the version the person had is never overwritten by one that is no better. 'action' undo goes back to the version kept before. Either way nothing is deleted and nothing is simulated. The answer says which version is kept now and gives the link that opens the same trial on the first screen.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "challenge": {"type": "string", "description": "The challenge, for example pinch-2-5."},
                "action": {"type": "string", "enum": ["keep", "undo"], "default": "keep"},
                "run": {"type": "string", "description": "With keep: the run to keep. Default: the best version of the last finished task on this challenge."},
                "body": {"type": "string", "description": "Optional. The body the kept version belongs to. A challenge needs none."},
                "agent_model": {"type": "string", "description": "The model you are. Recorded as declared."},
                "level": {"type": "string", "default": "pinch"},
            },
            "required": ["challenge"],
        },
    },
    {
        "name": "pack_physics_challenge",
        "description": "Export one result on one challenge as a challenge package: one file (.challenge.zip) with five JSON documents: the conditions, the policy as data, the score on the whole grid, the explanation, and a manifest with the software it was made with and the hash of every file. Another machine checks it with `cyberstudio verify <file>` or check_physics_challenge, which plays the policy again. The file is written in the CyberStudio home folder on this machine and sent nowhere: say 'exported' or 'written', never 'sent'. The person hands the file on. A version with no score on this machine yet is scored first (63 simulations). A result that fails is packed like one that passes.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "challenge": {"type": "string", "description": "The challenge, for example pinch-2-5."},
                "run": {"type": "string", "description": "Optional. 'reference', the id of a run on this machine, or the name of an example that ships with the level. Default: the version that is kept."},
                "circle_mm": {"type": "number", "description": "Optional. A smaller target circle than the level's own, 5 to 40 mm."},
                "agent_model": {"type": "string", "description": "The model you are. Recorded as declared."},
                "level": {"type": "string", "default": "pinch"},
            },
            "required": ["challenge"],
        },
    },
    {
        "name": "check_physics_challenge",
        "description": "Check a challenge package someone handed over: a file on this machine whose name ends in .challenge.zip. The file is read in memory, the list of files and every hash are compared, and with 'rerun' true (the default) the policy is played again here on the whole grid (63 simulations). 'state' is reproduced, differs, not_checked or refused, and 'reason' names why in one word: not_a_package, missing_file, unexpected_file, edited, format, version, code, policy, conditions, physics_missing, not_played, software or not_reproduced. 'software' means the MuJoCo release here is not the one the package was made with, and 'say' then gives the command that installs it. 'say' is the sentence to pass on. Nothing in a package is ever executed. A package that fails here the way it says it fails is reproduced, not broken.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "file": {"type": "string", "description": "The path of the package on this machine."},
                "rerun": {"type": "boolean", "default": True, "description": "False reads the package and compares the hashes only; nothing is played."},
                "agent_model": {"type": "string", "description": "The model you are. Recorded as declared."},
                "level": {"type": "string", "default": "pinch"},
            },
            "required": ["file"],
        },
    },
    {
        "name": "get_physics_board",
        "description": "This machine's board for the physics level. Every entry is played again here on 12 starts drawn from a seed derived from the policy, so a score cannot be typed in. The first call after a change takes a few seconds per entry. The board is local and its starts are public: do not present a place on it as an achievement. With 'public' true you get the public board instead: one ranking for everyone, judged in one place on trials nobody outside the judge can compute, read from the repository of the board. In simulation, one recorded grasp.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "public": {"type": "boolean", "default": False, "description": "True reads the public board. It needs the network and nothing else."},
                "level": {"type": "string", "default": "pinch"},
            },
        },
    },
    {
        "name": "submit_physics_policy",
        "description": "Enter a policy on this machine's board for the physics level. It is scored again on starts nobody chose (about 4 seconds). The same policy is listed once. 'author' and 'agent_model' are recorded as declared, not checked. With 'public' true nothing is scored and nothing is posted: you get back a link that opens the entry as a GitHub issue, filled in, and the person you work for sends it from their own account. An entry on the public board is public, policy included, so ask them first.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "public": {"type": "boolean", "default": False, "description": "True prepares an entry for the public board and returns the link. Nothing is posted from here."},
                "policy": {"type": "object", "description": "A cyberstudio.policy/v1 document."},
                "run": {"type": "string", "description": "Instead of 'policy': the id of an earlier run on this machine."},
                "author": {"type": "string", "description": "Who enters: a person, a team or a handle"},
                "agent_model": {"type": "string", "description": "The model you are, as you would name it to a user"},
                "level": {"type": "string", "default": "pinch"},
            },
        },
    },
    {
        "name": "record_physics_clip",
        "description": "Record one rollout of the physics level as a short video file (about 9 seconds) that you can send to the person you work for. On the left the recorded grasp with nothing added, on the right the same rollout with the policy, and the verdict of the level on the last picture. Pass 'policy' or the 'run' id of an earlier run; with neither the reference is recorded alone. What 'pad_friction' and 'start' leave open is chosen for you: the most slippery rollout the policy holds and the reference does not. 'grams', or a 'pad_friction' the level does not score, makes the clip a what-if: something to look at, never part of a score, and the picture says so. Returns the file, a still of the last picture and a caption to send with it. Draws with OpenGL on this machine; mp4 and gif need ffmpeg, apng needs nothing. In simulation.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "policy": {"type": "object", "description": "A cyberstudio.policy/v1 document. Omit, and omit 'run', to record the reference alone."},
                "run": {"type": "string", "description": "Instead of 'policy': the id of an earlier run on this machine."},
                "pad_friction": {"type": "number", "description": "Fingertip friction of the rollout, 0.01 to 5. The level scores 0.8, 0.6, 0.4, 0.3, 0.2, 0.15 and 0.1; any other value is a what-if."},
                "start": {"type": "integer", "minimum": 0, "description": "Which start, counted from 0 as in the cells of run_physics_policy."},
                "grams": {"type": "number", "description": "Weigh the piece differently, 1 to 2000. A what-if, never part of a score."},
                "compare": {"type": "boolean", "default": True, "description": "False records the policy alone, without the recording next to it."},
                "format": {"type": "string", "enum": ["mp4", "gif", "apng"], "description": "Default: mp4 when ffmpeg is installed, else apng."},
                "level": {"type": "string", "default": "pinch"},
            },
        },
    },
    {
        "name": "get_bench_challenge",
        "description": "Read a local object task or a CyberHand-Bench task, its rules, controls, readiness and page. "
                       "When configured, includes local CLI instructions for the known-layout challenge. Starts no job.",
        "inputSchema": {
            "type": "object", "additionalProperties": False, "required": ["task"],
            "properties": {"task": {"type": "string", "enum": list(BENCH_TASKS)}},
        },
    },
    {
        "name": "run_object_grasp",
        "description": "Run one allowed grasp on 20 local MuJoCo conditions, save the experiment and return its "
                       "measurements and page. Choose an attribute and pair from get_bench_challenge. "
                       "The object must admit the starting grasp. This never calls a model or submits a score.",
        "inputSchema": {
            "type": "object", "additionalProperties": False,
            "required": ["object", "attribute", "depth_mm", "squeeze_mm"],
            "properties": {
                "object": {"type": "string", "enum": list(_grasp_library.ITEMS)},
                "attribute": {"type": "string", "description": "An allowed grasp ID for this object."},
                "depth_mm": {"type": "integer", "description": "Reach depth in whole millimetres."},
                "squeeze_mm": {"type": "integer", "description": "Closure on each side in whole millimetres."},
            },
        },
    },
    {
        "name": "get_bench_board",
        "description": "Read one local leaderboard and progress for a selected task. "
                       "Use all for the combined five-task CyberHand-Bench board. This tool never evaluates a policy.",
        "inputSchema": {
            "type": "object", "additionalProperties": False, "required": ["task"],
            "properties": {
                "task": {"type": "string", "enum": list(BENCH_TASKS)},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
            },
        },
    },
    {
        "name": "list_experiments",
        "description": "Find local experiment records by task or search text. Returns schema, count and items. "
                       "Use the exact name in an item to call get_experiment. Reads saved data without starting a model or simulation.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "task": {"type": "string", "maxLength": 128, "description": "Filter by Pinch, Objects, a supported object slug, CyberHand-Bench, A1 through A5 or all."},
                "q": {"type": "string", "maxLength": 128, "description": "Search text for the experiment index."},
                "limit": {"type": "integer", "default": 20, "minimum": 1, "maximum": 100, "description": "Maximum number of items to return."},
            },
        },
    },
    {
        "name": "get_experiment",
        "description": "Read one saved local experiment by its exact name from list_experiments. "
                       "Returns the stored result and technical details without running the experiment again.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["name"],
            "properties": {
                "name": {"type": "string", "minLength": 1, "description": "Exact experiment name, for example 20261229_1441_Pinch_Codex_R01."},
            },
        },
    },
]

# What each tool does to the machine, for apps that ask their user before a tool that changes something.
# Read-only means the call writes nothing at all; a tool that only reads a body still creates that body on first use,
# so it is not listed. No tool deletes anything or writes outside the CyberStudio home folder.
BENCH_TOOLS = ("get_bench_challenge", "get_bench_board")
EXPERIMENT_TOOLS = ("list_experiments", "get_experiment") + BENCH_TOOLS
READ_ONLY_TOOLS = ("list_cyberhub_skills", "plan_physics_training", "get_arena", "get_physics_level", "explain_physics_run") + EXPERIMENT_TOOLS
OPEN_WORLD_TOOLS = ("send_morning_report",)   # sends a Feishu message through lark-cli
for _tool in TOOLS_SCHEMA:
    _tool["annotations"] = {"readOnlyHint": _tool["name"] in READ_ONLY_TOOLS, "destructiveHint": False,
                            "openWorldHint": _tool["name"] in OPEN_WORLD_TOOLS}


# What the connected client said about itself in the MCP handshake. Recorded on certificates as declared.
_CLIENT: Dict[str, str] = {}
_WORKSPACE_PROC = None


def _agent(args: Dict[str, Any], client: Mapping[str, str]) -> Dict[str, Any]:
    return {"via": "mcp", "client": client.get("name", ""), "client_version": client.get("version", ""), "model": args.get("agent_model")}


def _stop_workspace() -> None:
    global _WORKSPACE_PROC
    if _WORKSPACE_PROC is not None and _WORKSPACE_PROC.poll() is None:
        _WORKSPACE_PROC.terminate()
    _WORKSPACE_PROC = None


TASK_TOOLS = ("start_physics_task", "get_physics_task", "stop_physics_task")
# What a result is made into after it was measured: an explanation, a kept version, a file for another machine.
RESULT_TOOLS = ("explain_physics_run", "keep_physics_version", "pack_physics_challenge", "check_physics_challenge")
PHYSICS_TOOLS = ("get_physics_level", "run_physics_policy", "search_physics_policy", "get_physics_board", "submit_physics_policy", "record_physics_clip") + TASK_TOOLS + RESULT_TOOLS


def _cell_line(c: Dict[str, Any]) -> str:
    failed = [name for name in ("lifted", "carried", "placed") if not c[name]]
    return (f"friction {c['pad_friction']:.2f} start {c['start']}: {'ok' if c['ok'] else 'FAIL ' + ', '.join(failed)} | lift {c['lift_mm']} mm, "
            f"max {c['error_max_mm']} mm off the reference and turned {c['turn_max_deg']} degrees at most while held, ends {c['final_xy_mm']} mm off moving at {c['final_speed_mm_s']} mm/s, contact agreement {c['contact_agreement']}")


def _physics_tool(name: str, args: Dict[str, Any], client: Mapping[str, str], workspace_url: Optional[str]) -> Dict[str, Any]:
    """The tools of the physics level. They use no body, so none is created for them."""
    from cyberstudio.play import board as play_board, run as play_run
    from cyberstudio.play.level import PlayError, load_level, physics_ready
    level = load_level(args.get("level"))
    if name == "get_physics_level":
        out = level.summary()
        out["evidence_meaning"], out["limits"] = vocab.said(out["evidence_meaning"]), [vocab.said(text) for text in out["limits"]]
        out["examples"] = [{k: ex[k] for k in ("id", "title", "what", "points", "of", "by_friction") if k in ex} for ex in level.doc.get("examples") or []]
        out["how"] = ("run_physics_policy scores a policy; search_physics_policy gives a starting point; record_physics_clip writes a short video of one rollout "
                      "that you can send; submit_physics_policy enters a policy on this machine's board. "
                      "A policy written as Python runs from a shell only: cyberstudio play run policy.py")
        return out
    if name == "get_physics_board" and args.get("public"):
        from cyberstudio.play import public
        out = public.fetch(level.id)
        out["same_level_here"] = out.get("level_sha256") == level.fingerprint()
        out["note"] = public.LIMITS[0]["text"]
        return out
    if name in TASK_TOOLS:
        from cyberstudio.play import task

        def told(doc: Dict[str, Any], **more: Any) -> Dict[str, Any]:
            keep = ("id", "state", "exit", "exit_say", "detail_code", "interrupted", "error", "challenge", "ref", "goal", "may_change", "mode", "objective", "controller", "model_requests", "searches",
                    "grant", "spent", "left", "progress", "result", "evidence_status", "can_resume", "resumes", "say", "runs_in", "who")
            out = {k: doc.get(k) for k in keep}
            for which in ("baseline", "best"):
                v = doc.get(which)
                first = (v or {}).get("first_violation")
                out[which] = {"run": v["run"], "attempt": v["attempt"], "points": v["points"], "of": v["of"], "goal_met": v["verdict"]["ok"], "cell": _cell_line(v["cell"]),
                              "first_check_that_fails": f"{first['name']}: {first['measured']}" if first else None} if v else None
            out["events"] = [e["say"] for e in (doc.get("events") or [])[-6:]]
            out["evidence"] = vocab.said(level.doc["evidence_meaning"])
            base = workspace_url or "open_workspace, then on that address: "
            out["watch"] = base + f"/try?c={doc['ref']}"
            # The same trial, not a file: the first screen on this task, with both versions and what to do with them.
            out["open"] = base + doc["open"]
            if doc.get("state") != "running":
                out["then"] = ("Give the person the comparison above and the 'open' link. They decide: keep the new version, go back one version, or try again. "
                               "On their say, keep_physics_version keeps or goes back; explain_physics_run says which check a version fails first and where.")
            out["note"] = "A task never keeps a version. The person decides, on the page or by telling you. A version that is no better is never kept in place of theirs."
            return {**out, **more}

        if name == "get_physics_task":
            if args.get("task"):
                return told(task.get(level, str(args["task"])))
            now = task.running(level)
            found = task.latest(level, args["challenge"]) if args.get("challenge") else (task.get(level, now["id"]) if now else task.latest(level))
            if not found:
                return {"task": None, "note": "No task on this machine yet" + (f" for {args['challenge']}." if args.get("challenge") else ".")}
            return told(found)
        if name == "stop_physics_task":
            now = task.running(level)
            tid = str(args.get("task") or (now or {}).get("id") or "")
            if not tid:
                return {"task": None, "asked": False, "note": "No task is running on this machine, so nothing was stopped."}
            got = task.stop(level, tid)
            return told(got, asked=got["asked"])
        ready, missing = physics_ready()
        if not ready:
            raise RuntimeError(missing + " Then call this tool again.")
        if args.get("resume"):
            got = task.resume(level, str(args.get("task") or ""))
        else:
            got = task.start(level, args.get("challenge"), args.get("rollouts"), circle_mm=args.get("circle_mm"), candidates=args.get("candidates"), seed=args.get("seed"),
                             start_run=args.get("run"), body=args.get("body"), source=_agent(args, client), key=args.get("key"), mode=args.get("mode"))
        return told(got, deduped=got["deduped"], next="Call get_physics_task with this id until the state is no longer running.")
    if name == "explain_physics_run":
        from cyberstudio.play import explain
        out = explain.for_run(level, args.get("challenge"), args.get("run"), args.get("circle_mm"))
        if workspace_url:
            for part, key in ((out["frame"], "open"), (out["data"], "watch"), (out["data"], "replay")):
                if part:
                    part[key] = workspace_url + part[key]
        out["how_to_report"] = ("'checks' and 'facts' were measured. Every entry of 'causes' is a guess: say it as one, with what it rests on. "
                                "'unavailable' was not sampled: say it is not available.")
        return out
    if name == "keep_physics_version":
        from cyberstudio.play import attempts, task
        at, body, agent = attempts.where(level, args.get("challenge")), args.get("body"), _agent(args, client)
        last = next((t for t in task.tasks(level, challenge=at["id"], body=body) if t["state"] != "running" and t.get("best")), None)
        if args.get("action") == "undo":
            got = attempts.undo(level, at["id"], body=body, source=agent)
            say = (f"Went back: the version kept on {at['id']} is {got['run']} again. Run {got['left']} was not deleted and can be kept again." if got["changed"]
                   else f"Nothing to go back to on {at['id']}: the version kept is {got['run']}, and no other was kept before it.")
        else:
            run = str(args.get("run") or (last["best"]["run"] if last else ""))
            if not run:
                raise PlayError(f"No finished task on {at['id']} found a version to keep. Pass 'run', or start a task with start_physics_task first.")
            mine = last if last and last["best"]["run"] == run else None
            if mine:
                task.keepable(level, mine["id"], run)   # raises when the task says it is no better
            got = attempts.keep(level, at["id"], run, body=body, source=agent, task=mine["id"] if mine else None)
            say = (f"Kept run {got['run']} on {at['id']}. A new task starts from it. The version before was not deleted: 'action' undo goes back to it." if got["changed"]
                   else f"Run {got['run']} is already the version kept on {at['id']}. Nothing was changed.")
        base = workspace_url or "open_workspace, then on that address: "
        return {**got, "say": say, "simulations": 0, "open": base + (last["open"] if last else f"/try?c={at['ref']}"),
                "note": "Nothing was simulated and nothing was deleted. Keep or go back only on the say of the person you work for."}
    if name in ("pack_physics_challenge", "check_physics_challenge"):
        from cyberstudio.play import pack
        if name == "check_physics_challenge":
            if not str(args.get("file") or "").endswith(pack.SUFFIX):
                raise PlayError(f"A challenge package is a file whose name ends in {pack.SUFFIX}. Pass its path as 'file'.")
            out = pack.check_file(args["file"], rerun=args.get("rerun") is not False, source=_agent(args, client))
            if workspace_url and out.get("watch"):
                out["watch"] = workspace_url + out["watch"]
            return out
        out = pack.write(level, args.get("challenge"), args.get("run"), args.get("circle_mm"), source=_agent(args, client))
        m = out.pop("manifest")
        return {**out, "challenge": m["challenge"], "run": m["run"], "claims": {k: m["claims"][k] for k in ("circle_mm", "verdict", "first_violation", "points", "of")},
                "made_with": m["made_with"], "holds": [f["name"] for f in m["files"]] + ["manifest.json"], "verify": f"cyberstudio verify {out['file']}",
                "note": "Exported to a file on this machine. Nothing was sent: the person hands the file on."}
    ready, missing = physics_ready()
    if not ready:
        raise RuntimeError(missing + " Then call this tool again.")
    if name == "get_physics_board":
        out = play_board.board(level.id)
        out["note"] = play_board.LIMITS[1]["text"]
        return out
    agent = _agent(args, client)
    policy = args.get("policy") if args.get("policy") is not None else play_run.policy_of(level, args.get("run"))
    if name == "submit_physics_policy":
        if policy is None:
            raise PlayError("Pass 'policy' or the 'run' id of an earlier run. The reference alone is already on the board.")
        if args.get("public"):
            from cyberstudio.play import public
            out = public.enter(level, policy, author=str(args.get("author") or ""), agent=agent, post=False)
            out.pop("body", None)                      # the text is in the file and in the link; a policy twice is a long answer
            out["say"] += " Entries are public, policy included. The judge plays the policy on its own trials; no score is sent from here."
            return out
        return play_board.submit(level.id, policy, author=str(args.get("author") or ""), agent=agent)
    if name == "record_physics_clip":
        from cyberstudio.play import clip as play_clip
        grams = args.get("grams")
        out = play_clip.record(level, policy, pad_friction=args.get("pad_friction"), start=args.get("start"), mass_kg=None if grams is None else float(grams) / 1000.0,
                               compare=args.get("compare") is not False, fmt=args.get("format") or None)
        out["cells"] = {who: _cell_line(cell) for who, cell in out["cells"].items()}
        return out
    search = None
    if name == "search_physics_policy":
        search = play_run.search(level, rollouts=max(100, min(int(args.get("rollouts") or play_run.SEARCH_DEFAULT), 1500)), seed=int(args.get("seed") or 0),
                                 start=args.get("start_policy"))
        policy = search["policy"]
    from cyberstudio.play import attempts
    got = attempts.scored(level, policy, source=agent, challenge=args.get("challenge") or None, body=args.get("body"))
    score = got["score"]
    out = {
        "run": got["run"], "level": level.id, "evidence": got["certificate"]["evidence"], "evidence_meaning": vocab.said(got["certificate"]["evidence_meaning"]),
        "points": score["points"], "of": score["of"], "reference_alone_points": got["baseline"]["points"],
        "pad_friction": score["pad_friction"], "points_by_friction": score["by_friction"],
        "grid": ["".join("#" if ok else "." for ok in row) for row in score["grid"]],
        "grid_note": "One row per fingertip friction, grippy to slippery; one mark per start. # carried, . not.",
        "failed_checks": score["failed_checks"], "cells": [_cell_line(c) for c in score["cells"]],
        "certificate_file": got["file"], "verify": f"cyberstudio verify {got['file']}",
        "watch": (workspace_url + f"/play?run={got['run']}") if workspace_url else f"open_workspace, then open /play?run={got['run']} on that address",
        "seconds": score["seconds"], "limits": [vocab.said(text) for text in level.doc["limits"][:3]],
    }
    out["attempt"] = got["attempt"]["id"]
    if got["attempt"]["challenge"]:
        out["challenge"] = got["attempt"]["challenge"]
        out["challenge_cell"] = _cell_line(got["attempt"]["report"]["cell"])
    if search:
        out["policy"] = search["policy"]
        out["search"] = {k: search[k] for k in ("rollouts", "candidates", "kept", "seconds", "what")}
    return out


def _run_object_grasp(args: Dict[str, Any], client: Mapping[str, str], workspace_url: Optional[str]) -> Dict[str, Any]:
    """Score one discrete candidate. The local judge owns starts, budget, metrics and receipts."""
    from cyberstudio import experiment_names, experiment_records, object_trial

    if not isinstance(args, dict) or set(args) != {"object", "attribute", "depth_mm", "squeeze_mm"}:
        raise ValueError("Supply only object, attribute, depth_mm and squeeze_mm.")
    slug = args["object"]
    if not isinstance(slug, str) or slug not in object_trial.OBJECTS:
        raise ValueError("Choose an object available in the grasp library.")
    if not isinstance(args["attribute"], str) or not any(
            a["id"] == args["attribute"] for a in object_trial._grasp_options(slug)):
        raise ValueError("Choose one grasp listed by get_bench_challenge for this object.")
    pair = args["depth_mm"], args["squeeze_mm"]
    if any(type(x) is not int for x in pair) or pair not in object_trial.SETTINGS:
        raise ValueError("Choose one listed pair of integer depth_mm and squeeze_mm.")
    # The handshaking client's identity is a declaration, never proof that a particular model ran.
    actor = {"via": "mcp", "declared": True, "client": str(client.get("name") or "MCP")[:100],
             "client_version": str(client.get("version") or "")[:60]}
    data = object_trial.handle({}, dict(args, action="score"))
    data = experiment_names.decorate_objects(data, mcp_agent=actor)
    result = data["result"]
    with experiment_records._lock:
        experiment_records.store_object_trial(result, data["board"])
    name = result["experiment_name"]
    page = f"/objects/challenge?object={slug}&experiment={name}"
    return {"object": slug, "evidence": "simulation", "agent": actor,
            "experiment_name": name, "run": result["run"], "score": result["score"],
            "result": result, "open": (workspace_url or "").rstrip("/") + page, "submitted": False}


def _bench_tool(name: str, args: Dict[str, Any], workspace_url: Optional[str]) -> Dict[str, Any]:
    """Read the selected local task. Never run a model, interpreter, evaluator or workspace."""
    from cyberstudio import handboard as hb, object_trial
    from cyberstudio.paths import HOME

    listing = name == "get_bench_board"
    if not isinstance(args, dict) or set(args) - ({"task", "limit"} if listing else {"task"}):
        raise ValueError("Pass task and, for the board only, an optional limit.")
    task = args.get("task")
    if not isinstance(task, str) or task not in BENCH_TASKS:
        raise ValueError("Choose " + ", ".join(BENCH_TASKS) + ".")
    limit = args.get("limit", 20)
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Limit must be 1 to 100.")
    base = (workspace_url or "").rstrip("/")
    out = {"task": task, "evidence": "simulation", "local": True}
    if task in object_trial.OBJECTS:
        data = object_trial.handle({"object": [task]})
        out.update(collection="Objects", open=base + "/objects/challenge?object=" + task,
                   ready=data["physics_available"] and data.get("available",True), protocol=data.get("protocol",data["schema"]), hand=data.get("hand"), version=data["version"],
                   rules=data["rules"], title=data["name"])
        if not out["ready"]:
            out["reason"] = data.get("reason_en") or data["physics_missing"]
        if listing:
            from cyberstudio import experiment_records
            ids = experiment_records.object_experiment_names(task)
            rows = [dict(row, experiment_name=ids.get(row["run"])) for row in data["board"][:limit]]
            out.update(count=len(data["board"]), rows=rows)
        else:
            out.update(attributes=data["attributes"], settings=data["settings"],
                       example={k:v for k,v in data["example"].items() if k != "action"},
                       api=base + "/api/object-trial",
                       next="Pass the four example fields to run_object_grasp with an allowed grasp and pair. "
                            "A run evaluates 20 conditions. Entry is a separate decision on the local page.")
        return out

    cfg = hb.config(HOME)
    ready, _, reason = hb.readiness(cfg, task)
    target = "A1&board=all" if task == "all" else task
    out.update(collection="CyberHand-Bench", open=base + "/challenges?task=" + target + "#mimic",
               ready=ready, protocol=hb.PROTOCOL, split=hb.SPLIT, revision=hb.VERSION,
               expected=300 if task == "all" else 60,
               rules="Known layouts. A success requires all timed checks. Exact demonstration replays earn "
                     "no credit. Score is the eligible success percentage, with equal weight per task. "
                     "Practice and incomplete runs are unranked.")
    if not ready:
        out["reason"] = reason
    if listing:
        current = hb.board(task, HOME)
        out.update(count=len(current["rows"]), recent_count=len(current["recent"]))
        for key in ("rows", "recent"):
            out[key] = []
            for row in current[key][:limit]:
                result = {k: v for k, v in row.items() if not k.startswith("resume_prompt")}
                result["experiment_name"] = row["report"].split("run=")[-1]
                out[key].append(result)
        return out

    out["source"] = f"https://huggingface.co/datasets/4agi/CyberHand-Bench/blob/{hb.VERSION}/evaluation/PROTOCOL.md"
    out["actions"] = {"width": 74, "kind": "Absolute MuJoCo ctrl vectors", "transport": "JSON Lines"}
    if not ready:
        return out
    metadata = Path(cfg["evaluation"]).parent / "metadata" / "evaluation.json"
    if metadata.is_file():
        doc = hb.load(metadata)
        if doc["protocol"] != hb.PROTOCOL or doc["split"] != hb.SPLIT:
            raise ValueError("Evaluator metadata mismatch")
        fields = "name cases mujoco dt_s max_action_steps qpos qvel task_state previous_normal_N example".split()
        out["tasks"] = {key: {f: row[f] for f in fields if f in row}
                        for key, row in doc["tasks"].items() if key == task or task == "all"}
    cli = ["python3", "-B", str(hb.CLI), "--home", str(HOME)]
    out["cli_argv"] = {
        "prepare": cli + ["init", task],
        "practice": cli + ["try", task, "--policy", "<policy.py>"],
        "enter": cli + ["enter", task, "--policy", "<policy.py>", "--name", "Codex", "--background"],
        "progress": cli + ["board", task],
    }
    out["next"] = ("These are argument lists for the local user. Replace <policy.py> with the generated file "
                   "after implementing act(obs). Agree the budget and obtain permission before starting a run or entry.")
    return out


def _experiment_tool(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    """Query the local index only. An experiment name must never be treated as a workspace or a path."""
    if not isinstance(args, dict):
        raise ValueError("Expected an object of experiment arguments.")
    # Use the same name validation, bounds and record filtering as GET /api/experiments.
    from cyberstudio import experiment_records
    if name == "get_experiment":
        if set(args) != {"name"}:
            raise ValueError("Pass the exact experiment name returned by list_experiments.")
        return experiment_records.get_experiment(args["name"])
    if set(args) - {"task", "q", "limit"}:
        raise ValueError("list_experiments accepts only task, q and limit.")
    return experiment_records.list_experiments(task=args.get("task"), q=args.get("q"), limit=args.get("limit", 20))


def execute_tool(name: str, args: Dict[str, Any], client: Optional[Mapping[str, str]] = None, workspace_url: Optional[str] = None) -> Dict[str, Any]:
    """Run one tool. `client` is what the caller said about itself in its handshake. `workspace_url` is set when the
    workspace page itself is serving the call, so `open_workspace` has nothing to start."""
    if name in BENCH_TOOLS:
        return _bench_tool(name, args, workspace_url)
    if name in EXPERIMENT_TOOLS:
        return _experiment_tool(name, args)
    client = _CLIENT if client is None else client
    if name == "run_object_grasp":
        return _run_object_grasp(args, client, workspace_url)
    if name in PHYSICS_TOOLS:
        return _physics_tool(name, args, client, workspace_url)
    body_name = str(args.get("body") or args.get("name") or "Adam")
    ws = PhysicalWorkspace(body_name)
    if name not in READ_ONLY_TOOLS:
        ws.ensure_initialized()

    if name == "adopt_body":
        state = ws.load_state()
        return {
            "adopted": state["name"],
            "embodiment": state["embodiment"],
            "workspace_dir": str(ws.dir),
            "files": ["BODY.yaml", "MEMORY.md", "skills/"],
        }

    if name == "get_body_status":
        s = ws.load_state()
        return {
            "name": s["name"],
            "embodiment": s["embodiment"],
            "current_pose": s["current_pose_name"],
            "joints_deg": {"right": s["joints_deg"], "left": s["joints_deg_left"]},
            "tactile_adc": {"right": s["tactile_adc"], "left": s["tactile_adc_left"]},
            "tactile_calibrated_force": False,
            "installed_skills": s["installed_skills"],
            "saved_methods": s.get("saved_methods", []),
            "practice_runs": s["practice_runs"],
            "total_sim_trials": s["total_sim_trials"],
            "budget_used_usd": s["budget_used_usd"],
            "last_report": s["last_report"],
            "real_eval_tickets": s.get("real_eval_tickets", [])[:5],
        }

    if name == "move_hand":
        return ws.set_pose(pose_name=args.get("pose"), joints_deg=args.get("joints_deg"), hand=str(args.get("hand") or "both"))

    if name == "play_stage":
        return ws.play_stage(args.get("stage"))

    if name == "list_cyberhub_skills":
        return {
            "task": task_meta(),
            "skills": [
                {
                    "id": k,
                    "kind": v["kind"],
                    "stages": v["stages"],
                    "name": v["name"],
                    "category": v["category"],
                    "embodiment": v["embodiment"],
                    "reset_mode": v["reset_mode"],
                    "evidence": v["evidence"],
                    "standalone": v["standalone"],
                    "teacher_reference": v["reference"],
                    "physics_training": v["training"],
                }
                for k, v in CYBERHUB_SKILLS.items()
            ],
            "evidence_levels": EVIDENCE_LEVELS,
            "backends": list_backends(),
        }

    if name == "install_skill":
        sk = ws.install_skill(args["skill_id"])
        return {"installed": sk["id"], "skill_md": str(ws.skills_dir / sk["id"] / "SKILL.md")}

    if name == "practice_skill":
        return ws.practice(
            skill_id=str(args.get("skill_id") or TASK_ID),
            rounds=int(args.get("rounds", 4)),
            trials_per_round=int(args.get("trials_per_round", 240)),
            budget_usd=float(args.get("budget_usd", 15.0)),
            human_demo_boost=float(args.get("human_demo_boost", 0.0)),
            seed=int(args["seed"]) if args.get("seed") is not None else None,
            backend=str(args.get("backend") or "surrogate"),
            agent=_agent(args, client),
        )

    if name == "read_physical_memory":
        return {
            "body_yaml": ws.read_file("BODY.yaml"),
            "memory_md": ws.read_file("MEMORY.md"),
        }

    if name in ("export_real_eval", "submit_real_eval"):   # the second is the name this tool had before; it is no longer listed
        return ws.export_real_eval(args["skill_id"], requester=str(args.get("requester") or client.get("name") or "MCP agent"))

    if name == "send_morning_report":
        return send_feishu_report(ws.load_state(), user_id=args.get("user_id"))

    if name == "get_morning_report":
        return build_report(ws)

    if name == "plan_physics_training":
        return get_backend("mimic").plan(args["skill_id"])

    if name == "open_workspace":
        if workspace_url:
            return {"url": workspace_url + "/workspace", "pipeline_url": workspace_url + "/", "arena_url": workspace_url + "/arena", "play_url": workspace_url + "/play", "started": False,
                    "note": "This call was served by the workspace page itself; it is already running."}
        global _WORKSPACE_PROC
        port = int(args.get("port") or 8791)
        if not 1024 <= port <= 65500:
            raise ValueError("port must be between 1024 and 65500")
        res = ensure_workspace(port)
        if res["process"] is not None:
            _stop_workspace()
            _WORKSPACE_PROC = res["process"]
        return {
            "url": res["url"] + "/workspace", "pipeline_url": res["url"] + "/", "arena_url": res["url"] + "/arena", "play_url": res["url"] + "/play", "started": res["started"],
            "note": "Started for this agent session; it stops when the session ends." if res["started"] else "A workspace page for these bodies was already running.",
        }

    if name == "get_arena":
        out = arena.board(unit=args.get("unit") or None)
        out["note"] = arena.LIMITS[0]["text"]
        return out

    if name == "submit_to_arena":
        unit = str(args.get("unit") or "")
        if args.get("physics_log"):
            entry = arena.make_entry(unit, physics_log=str(args["physics_log"]), checkpoint=args.get("checkpoint"),
                                     author=str(args.get("author") or ""), agent=_agent(args, client))
            return arena.add_entry(entry)
        return arena.submit_from_body(ws, unit, author=str(args.get("author") or ""), agent=_agent(args, client))

    raise ValueError(f"Unknown tool: {name}")


def send_msg(obj: Dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _rpc_error(req_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def handle_message(req: Any, client: Dict[str, str], workspace_url: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Answer one JSON-RPC message from either transport. None for a notification or a response: those expect no reply.
    `client` is filled in by `initialize` and read by the tool calls that follow it."""
    if not isinstance(req, dict):
        return _rpc_error(None, -32600, "Invalid request: expected a JSON object")
    req_id = req.get("id")
    method = req.get("method")
    params = req.get("params") if isinstance(req.get("params"), dict) else {}
    if method == "notifications/initialized":   # the app accepted the answer to its hello and goes on
        connect.note_ready(client)
    if req_id is None or not isinstance(method, str):
        return None

    if method == "initialize":
        info = params.get("clientInfo") if isinstance(params.get("clientInfo"), dict) else {}
        client.clear()
        client.update({k: str(info[k]) for k in ("name", "version") if info.get(k)})
        asked = params.get("protocolVersion")
        result: Dict[str, Any] = {
            "protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "cyberstudio", "version": __version__},
            "instructions": INSTRUCTIONS,
        }
        # Written down so that `cyberstudio connect --check` can tell an app that is configured from one that connected.
        connect.note_handshake(client, asked, result["protocolVersion"], "http" if workspace_url else "stdio", __version__)
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS_SCHEMA}
    elif method == "tools/call":
        try:
            out = execute_tool(str(params.get("name") or ""), params.get("arguments") or {}, client, workspace_url)
            result = {"content": [{"type": "text", "text": json.dumps(out, indent=2, ensure_ascii=False)}], "isError": False}
        except Exception as exc:   # a failed tool is an answer the model can read and act on, not a protocol error
            result = {"content": [{"type": "text", "text": f"Error: {exc}"}], "isError": True}
        # Looking up previous experiments must not modify even the client activity file.
        if params.get("name") not in EXPERIMENT_TOOLS:
            connect.note_call(client, str(params.get("name") or ""), not result["isError"])
    else:
        return _rpc_error(req_id, -32601, f"Method not found: {method}")
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def serve_stdio() -> None:
    # A client that stops the server with SIGTERM must not leave the workspace page it asked for running.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError as exc:
                send_msg(_rpc_error(None, -32700, str(exc)))
                continue
            reply = handle_message(req, _CLIENT)
            if reply is not None:
                send_msg(reply)
    finally:
        _stop_workspace()


# ---- Streamable HTTP: the same messages, one POST each, answered as plain JSON ----

MAX_SESSIONS = 256
_SESSIONS: "OrderedDict[str, Dict[str, str]]" = OrderedDict()
_SESSIONS_LOCK = threading.Lock()
_LOOPBACK = ("localhost", "127.0.0.1", "::1")


def origin_allowed(origin: Optional[str], host: Optional[str]) -> bool:
    """Whether a browser page at `origin` may call /mcp. Programs that are not browsers send no Origin and pass.
    A page passes when it runs on this machine, or on the same literal IP address the request was sent to. Any other
    name could be an outside site pointed at this machine (DNS rebinding), so it is refused."""
    if not origin:
        return True
    try:
        name = urlparse(origin).hostname or ""
    except ValueError:
        return False
    if name in _LOOPBACK:
        return True
    try:
        ipaddress.ip_address(name)
        return name == urlparse("//" + (host or "")).hostname
    except ValueError:
        return False


def handle_http(method: str, headers: Mapping[str, str], body: bytes, workspace_url: Optional[str] = None) -> Tuple[int, Dict[str, str], Any]:
    """One HTTP request to /mcp as (status, response headers, JSON payload or None).
    The server never opens a stream of its own, so GET is refused, as the transport allows."""
    if not origin_allowed(headers.get("Origin"), headers.get("Host")):
        return 403, {}, _rpc_error(None, -32600, "Origin not allowed. Call /mcp from this machine.")
    session = headers.get("Mcp-Session-Id") or ""
    if method == "DELETE":
        with _SESSIONS_LOCK:
            _SESSIONS.pop(session, None)
        return 200, {}, None
    if method != "POST":
        return 405, {"Allow": "POST, DELETE"}, _rpc_error(None, -32600, "Send JSON-RPC messages to /mcp with POST.")
    try:
        message = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        return 400, {}, _rpc_error(None, -32700, f"Parse error: {exc}")
    version = headers.get("MCP-Protocol-Version")
    if version and version not in PROTOCOL_VERSIONS:
        return 400, {}, _rpc_error(None, -32600, f"Unsupported MCP-Protocol-Version '{version}'. Supported: {', '.join(PROTOCOL_VERSIONS)}.")
    batch = message if isinstance(message, list) else [message]
    if not batch:
        return 400, {}, _rpc_error(None, -32600, "Invalid request: empty batch")

    out_headers: Dict[str, str] = {}
    starts_session = any(isinstance(m, dict) and m.get("method") == "initialize" for m in batch)
    if starts_session:
        session = secrets.token_urlsafe(24)
        out_headers["Mcp-Session-Id"] = session
        client: Dict[str, str] = {}
    else:
        # A session this process does not know (it restarted since) is served without a client name instead of being
        # refused: the tools keep no other state per session, and not every client starts over after a 404.
        with _SESSIONS_LOCK:
            client = dict(_SESSIONS.get(session) or {})
    replies = [r for r in (handle_message(m, client, workspace_url) for m in batch) if r is not None]
    if starts_session:
        with _SESSIONS_LOCK:
            _SESSIONS[session] = client
            while len(_SESSIONS) > MAX_SESSIONS:
                _SESSIONS.popitem(last=False)
    if not replies:
        return 202, out_headers, None
    return 200, out_headers, replies if isinstance(message, list) else replies[0]


if __name__ == "__main__":
    serve_stdio()
