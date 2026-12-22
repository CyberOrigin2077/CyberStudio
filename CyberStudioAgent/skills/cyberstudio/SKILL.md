---
name: cyberstudio
description: Give your AI agent two 23-DoF Virtual CyberDex hands. Use when the user wants to practice, diagnose or replay the 12-stage "Assembling Christmas" task (sealed carton to standing tree, no reset), run or install a CyberHub skill, read the body's MEMORY.md and BODY.yaml, get a practice report or certificate, enter the stage-level arena, or plan physics training. Simulation only.
---

# CyberStudio: give your AI a body

The `cyberstudio` MCP server gives you a body named `Adam`: two **Virtual CyberDex v1** hands (23-DoF each, `J0–J22`) with simulated 11-channel 200 Hz raw tactile observations (`tactile_calibrated_force: false`).

Installed as a plugin, the server starts with your session and needs nothing else: Python 3.9+ and no third-party packages. Bodies, certificates and arena entries are kept in `~/.cyberstudio`, so every agent client on this machine sees the same bodies. Call `open_workspace` when the user wants to watch: it starts the local 3D page and returns its URL.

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
12. `submit_real_eval(skill_id)`: write a local ticket. Its status is `LOCAL_TICKET_ONLY`.
13. `open_workspace(port=8791)`: start the local 3D workspace page if it is not running and return its URL (`url`). The same address serves the five screens of the flow from a recording to memory (`pipeline_url`) and the arena page (`arena_url`). A page started this way stops when your session ends.
14. `get_arena(unit=None)`: the arena's rules, its known limits, the units that can be entered (each policy and `chain`) and the boards.
15. `submit_to_arena(unit, body="Adam", author="", agent_model=None)`: enter a unit with the settings the body last practiced. The environment recomputes the score from the settings, so it cannot be chosen. For a physics result pass `physics_log` and `checkpoint`.

## A good first session

1. `adopt_body`, then `practice_skill` on `assembling-christmas` with your `agent_model`.
2. Read the result: which hand-off broke, which round fixed it, the seed and the evidence level.
3. `get_morning_report` and give the user the text with its evidence line.
4. If the user wants to watch, `open_workspace` and `play_stage`.
5. If the user wants to compare, `submit_to_arena` for `chain` and show the board from `get_arena`.

## What to tell the user

- Everything is simulation. Practice runs on a surrogate, a practice model without physics, so its success rates are synthetic. Report them as surrogate results, with the seed.
- Keep the evidence line with every number you pass on: `keyframe_preview`, `surrogate`, `teacher_replay`, `policy_evaluation` or `real_hardware`.
- The `demo_reference` numbers come from the Assembling Christmas demo video, which is also simulation only. Do not mix them with a practice run's own numbers.
- The 3D hands are a keyframe motion preview. The teacher replay page shows recorded simulation states from a teacher controller, not a trained policy.
- A certificate records who directed the run (`agent`) and who wrote the skill (`skill_author`). The agent's client and model are declared, not checked. `cyberstudio verify` re-runs the practice and compares the result, the skill version and the skill author.
- Arena season 0 runs on the practice model, whose best settings are published in the skill packages. It tests the pipeline. Do not present a place on it as an achievement, and do not resubmit near-identical settings to move up within the noise.
- An arena entry's score is whatever the environment recomputes. Never state a score you did not get back from `submit_to_arena` or `get_arena`.
- Physics entries are read from an evaluator log and are not re-run here. They sit on a separate board.
- `submit_real_eval` only writes a local ticket file. Do not say a real robot ran anything.
- Tactile readings are raw ADC contact-related observations, never calibrated forces.
- Joint commands are clamped to CyberDex v1 limits.
