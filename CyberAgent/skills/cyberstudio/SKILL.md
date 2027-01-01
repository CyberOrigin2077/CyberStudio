---
name: cyberstudio
description: Give your AI agent two 23-DoF Virtual CyberDex hands. Use when the user wants to practice, diagnose or replay the 12-stage "Assembling Christmas" task (sealed carton to standing tree, no reset), run or install a CyberHub skill, read the body's MEMORY.md and BODY.yaml, get a practice report or certificate, enter the stage-level arena, plan physics training, or write and score a policy on the physics level (a recorded grasp in CPU simulation). Runs in simulation, on the way to a real robot.
---

# CyberStudio: give your AI a body

The `cyberstudio` MCP server gives you a body named `Adam`: two **Virtual CyberDex v1** hands (23-DoF each, `J0–J22`) with simulated 11-channel 200 Hz raw tactile observations (`tactile_calibrated_force: false`).

Installed as a plugin, the server starts with your session and needs nothing else: Python 3.9+ and no third-party packages. Only the physics level needs two: `numpy` and `mujoco`. Bodies, certificates and arena entries are kept in `~/.cyberstudio`, so every agent client on this machine sees the same bodies. Call `open_workspace` when the user wants to watch: it starts the local 3D page and returns its URL.

Without the plugin: after installing, `cyberstudio connect all` adds the server to the Claude and ChatGPT desktop apps and to Claude Code, and `cyberstudio connect --json` prints the block for any other MCP client.

## The task

`assembling-christmas`: 12 stages, no reset, 7 policies.

- Stages: `grab-knife`, `cut-tape`, `stow-knife`, `open-box`, `pour-parts`, `push-box`, `grab-gun`, `glue-base`, `stow-gun`, `mount-tree`, `press-hold`, `release-check`
- Groups: `Unbox` (01–06), `Glue` (07–09), `Assemble` (10–12)
- Policies: `cut-tape`, `open-box`, `lift-box`, `pour-parts`, `tidy-up`, `glue-base`, `assemble-tree`

Each policy passes on its own. The chain breaks at the hand-offs, because a policy starts from whatever the previous one left behind. Practice shows where, and what fixes it.

## Tools

1. `adopt_body(name="Adam")`: create or switch to a body (`BODY.yaml`, `MEMORY.md`, `skills/`).
2. `get_body_status(body)`: joint angles for both hands, simulated tactile state, practice history, budget used.
3. `move_hand(body, pose, hand="both")`: `hand` is `left`, `right` or `both`. Poses: `open`, `grasp`, `tripod_pinch`, `delicate_grasp`, `peace`, `tool_grip`, `tool_cut`, `gun_grip`, `trigger_pull`, `tree_pinch`, `press_hold`, `flat_brace`, `flap_hook`, `flap_lift`, `box_hold`, `box_tilt`, `push_flat`, `push_through`, `base_hold`, or a custom 23-value `joints_deg`.
4. `play_stage(body, stage)`: replay a stage id, a group name, a policy id or the whole chain in the 3D workspace.
5. `list_cyberhub_skills()`: the skills in the hub, the evidence each one can back, and the demo reference numbers.
6. `install_skill(skill_id)`: install the task or one policy.
7. `practice_skill(skill_id="assembling-christmas", rounds=4, trials_per_round=240, budget_usd=15, seed=None, backend="surrogate", agent_model=None)`: run practice, diagnose the hand-offs, update `MEMORY.md`, write `chain_report.json` and `eval_cert.json`. Pass `seed` to repeat a run exactly. Pass `agent_model` with the model you are, so the certificate says who directed the run. The run is refused before it starts if its estimated cost is above `budget_usd` or above the body's remaining budget.
8. `read_physical_memory(body)`: read `BODY.yaml` and `MEMORY.md`.
9. `get_morning_report(body)`: the latest report as text, with its evidence level and attachments. Send it through whatever channel you have.
10. `send_morning_report(body, user_id)`: send that report to Feishu through `lark-cli`, if a recipient is configured.
11. `plan_physics_training(skill_id)`: the CyberMimic commands that train and evaluate a skill in physics simulation. They need Linux and an NVIDIA GPU. Do not claim you ran them.
12. `export_real_eval(skill_id)`: export a real-robot test package, a local file. Its status is `LOCAL_TICKET_ONLY`, and nothing is sent.
13. `open_workspace(port=8791)`: start the local 3D workspace page if it is not running and return its URL (`url`). The same address serves the five screens of the flow from a recording to memory (`pipeline_url`) and the arena page (`arena_url`). A page started this way stops when your session ends.
14. `get_arena(unit=None)`: the arena's rules, its known limits, the units that can be entered (each policy and `chain`) and the boards.
15. `submit_to_arena(unit, body="Adam", author="", agent_model=None)`: enter a unit with the settings the body last practiced. The environment recomputes the score from the settings, so it cannot be chosen. For a physics result pass `physics_log` and `checkpoint`.
16. `get_physics_level(level="pinch")`: the physics level. One recorded grasp of a person on one CyberDex hand, run in a CPU physics simulation (MuJoCo) on this machine. Returns what a policy sees and moves, the policy format, how a run is scored, what the reference scores with nothing added, a small policy to start from and the limits. It needs `numpy` and `mujoco`; the answer says if they are missing.
17. `run_physics_policy(policy=None, run=None, challenge=None, body=None, agent_model=None)`: score a policy you wrote as a `cyberstudio.policy/v1` document. It is read as data and never executed. Returns the points, the grid, one line per cell with the check that failed, the certificate file and a `watch` address for the replay page. With `challenge` the score is filed under that challenge, where the person and the page find it again.
18. `search_physics_policy(rollouts=600, seed=0, start_policy=None, agent_model=None)`: a starting point when you have no policy: random search over one joint offset, then a full score. Read the policy it returns and improve on it.
19. `start_physics_task(challenge, rollouts, candidates=None, circle_mm=None, mode=None, seed=0, run=None, key=None, resume=False, task=None, agent_model=None)`: start a task with a budget on one challenge (one cell of the level, for example `pinch-0-8`). CyberStudio's own search looks for a policy that gets the piece inside the circle there and spends at most `rollouts` simulations, the first measurement and the final check included. It follows a fixed rule and is not an agent (`controller` is `search`). `mode` is `cell` (the cell of the goal: it may only shift the wrist at the release, simulates every candidate once in at most 4 rounds of 40, judges on the measured numbers, measures the version that passes a second time and never spends more than 288; at least 168; the default when `circle_mm` is smaller than the circle of the level) or `grid` (every candidate is scored on the grid; at least 200). A `cell` task that starts from a grip that fails before the release stops with `detail_code` `scope_limit`: name another grip with `run`. A result whose `evidence_status` is `inconclusive` was measured twice with two different answers and cannot be kept. Both measure the whole grid before and after, and the result lists the cells that were lost. `rollouts` is the grant of the person you work for: ask them for it and never choose it yourself. It returns at once with a task id. Asking twice returns the task that is running, marked `deduped`. A task never keeps a version: the person decides.
20. `get_physics_task(task=None, challenge=None)`: read a task: its state (`running`, `completed`, `no_improvement`, `stopped`, `error`), why it ended, how much of the grant is spent and on what, the version it started from and the best one found under the same conditions.
21. `stop_physics_task(task=None)`: stop a running task. What it finished is kept, and it can go on later inside the same grant (`start_physics_task` with `resume=True`).
22. `get_physics_board(level="pinch")`: this machine's board for the level. Every entry is played again on starts drawn from the policy itself.
23. `submit_physics_policy(policy=None, run=None, author="", agent_model=None)`: enter a policy on that board.
24. `record_physics_clip(policy=None, run=None, pad_friction=None, start=None, grams=None, compare=True, format=None)`: record one rollout as a short video file you can send, with a still of its last picture and a caption. The recording alone is on the left and the policy on the right. `grams`, or a friction the level does not score, makes it a what-if and never a score.
25. `explain_physics_run(challenge, run=None, circle_mm=None)`: why one version fails one challenge: the three checks with what was measured, the first check that fails, the step where it breaks, and a link that opens the first screen on that step. Every cause in `causes` is a guess: report it as a guess and name what it rests on. `unavailable` lists what a rollout does not sample: say those are not available and never fill them in.
26. `keep_physics_version(challenge, action="keep", run=None, body=None, agent_model=None)`: keep the version the last finished task found, or with `action="undo"` go back one version. Call it only when the person said so. A version its task found to be no better is refused. Nothing is deleted and nothing is simulated. The answer has the link that opens the same trial.
27. `pack_physics_challenge(challenge, run=None, circle_mm=None, agent_model=None)`: export one result as a challenge package, a `.challenge.zip` with five JSON documents and no code, written on this machine. Nothing is sent: say exported, and let the person hand the file on.
28. `check_physics_challenge(file, rerun=True, agent_model=None)`: check a package someone handed over. It is read, its hashes are compared, and with `rerun` the policy is played again here (63 simulations). `state` is `reproduced`, `differs`, `not_checked` or `refused`, and `say` is the sentence to pass on. Nothing in a package is executed.
29. `list_experiments(task=None, q=None, limit=20)` lists saved local experiments. Use `items[].name` for an exact lookup.
30. `get_experiment(name)` reads a saved record. Report the task, progress and result, keeping the IDs available for technical follow-up. Neither lookup calls a model or runs a simulation.
31. `get_bench_challenge(task)` reads the allowed controls, rules and local readiness. Use bottle-cap, pet-bottle or spatula for Objects, A1 through A5 for CyberHand-Bench, or all for its combined board. A configured hand evaluator includes CLI argument lists for an authorized local run.
32. `get_bench_board(task, limit=20)` reads the selected local board and available progress. Confirm the person's budget before training or testing, and get their agreement before entry. Only complete, eligible evaluations count toward a rank on these known layouts.
33. `run_object_grasp(object, attribute, depth_mm, squeeze_mm)` scores one allowed candidate on 20 simulated conditions. Read `get_bench_challenge` first and agree on the budget. Compare the held count and clean count separately. Return the experiment link. The user chooses whether to enter this result on the local page.

## The physics level

The practice model above has no physics. The level `pinch` does: a three-finger grasp recorded from a person, retargeted to a Wuji Hand 2.2 left hand and simulated with contact on the processor of this machine. Your policy adds a correction between -1 and 1 to each joint target at every control step. The score is a grid: fingertip frictions from grippy to slippery, by nine starts of the piece. A cell counts when the piece is lifted, carried along the recorded path and set down.

1. `get_physics_level`, and read `observation`, `action`, `timeline` and `starter`.
2. Write a policy as data, or call `search_physics_policy` for a first one.
3. `run_physics_policy`, read which check failed in which cell, change the policy, and run again.
4. Give the user the points with the evidence line, and the `watch` address if they want to see the rollout.
5. `record_physics_clip` writes a video of one rollout. Send the file with its `caption` through whatever channel you have.

When the person names one challenge and a budget ("improve pinch-0-8 with 300 simulations", "solve pinch-0-8 under a 10 mm circle with 300 simulations"), use `start_physics_task` and read it with `get_physics_task` until the state is no longer `running`. Pass the circle and the run they named as `circle_mm` and `run`, and say how many cells the new version lost. Report the exit as it is written: `no_improvement`, `stopped` and `error` are not results of the hand, and a connection that works is not a task that succeeded. The page `/try` on this machine shows the same task while it runs.

When it ends, give the person the comparison where they asked: both versions on the grid, the cells gained and lost, the first check that still fails, and the `open` link, which opens the same trial on the first screen. Then offer the three steps in these words: keep the new version, go back one version, try again. Keep nothing on your own, and never offer to keep a version that is no better.

The skill `cyberstudio-hand` is the same level for an agent with a shell and no MCP: the `cyberstudio play` commands, and nothing else.

## A good first session

1. `adopt_body`, then `practice_skill` on `assembling-christmas` with your `agent_model`.
2. Read the result: which hand-off broke, which round fixed it, the seed and the evidence level.
3. `get_morning_report` and give the user the text with its evidence line.
4. If the user wants to watch, `open_workspace` and `play_stage`.
5. If the user wants to compare, `submit_to_arena` for `chain` and show the board from `get_arena`.

## What to tell the user

- The flow is built to end on a real robot, and today everything runs in simulation: say so with every result. Practice runs on a surrogate, a practice model without physics, so its success rates are synthetic. Report them as surrogate results, with the seed.
- Keep the evidence line with every number you pass on: `keyframe_preview`, `surrogate`, `teacher_replay`, `physics_rollout`, `policy_evaluation` or `real_hardware`.
- A physics level score is evidence `physics_rollout`: a policy run in a CPU simulation of one recorded grasp of one object. It is a simulation result. The starts are public, the mass and friction of the piece are assumed, and a policy that scores well has learned this grasp, not grasping. Say so with the number, and never state a score you did not get back from `run_physics_policy`.
- The physics board runs on this machine and its starts are public. Do not present a place on it as an achievement.
- The `demo_reference` numbers come from the Assembling Christmas demo video, which also ran in simulation. Do not mix them with a practice run's own numbers.
- The 3D hands are a keyframe motion preview. The teacher replay page shows recorded simulation states from a teacher controller, not a trained policy.
- A certificate records who directed the run (`agent`) and who wrote the skill (`skill_author`). The agent's client and model are declared, not checked. `cyberstudio verify` re-runs the practice and compares the result, the skill version and the skill author.
- Arena season 0 runs on the practice model, whose best settings are published in the skill packages. It tests the pipeline. Do not present a place on it as an achievement, and do not resubmit near-identical settings to move up within the noise.
- An arena entry's score is whatever the environment recomputes. Never state a score you did not get back from `submit_to_arena` or `get_arena`.
- Physics entries are read from an evaluator log and are not re-run here. They sit on a separate board.
- `export_real_eval` only writes a local file. Say exported, never sent: the run on a real robot is the step after it, and it has not happened yet.
- Tactile readings are raw ADC contact-related observations, never calibrated forces.
- Joint commands are clamped to CyberDex v1 limits.
