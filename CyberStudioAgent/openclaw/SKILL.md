---
name: cyberstudio
description: Give your AI agent two 23-DoF Virtual CyberDex hands. Replay and practice the 12-stage "Assembling Christmas" task (sealed carton to standing tree, no reset), diagnose where the chain breaks, read the body's MEMORY.md and BODY.yaml, fetch a report with its evidence level, and plan physics training. Simulation only.
---

# CyberStudio: give your AI a body

This skill gives your agent a body named `Adam`: two **Virtual CyberDex v1** hands (23-DoF each, `J0–J22`) with simulated 11-channel 200 Hz raw tactile observations (`tactile_calibrated_force: false`), and a live 3D workspace at `http://127.0.0.1:8791` (start it with `cyberstudio run`).

## MCP server configuration

Install with `pip install ./CyberStudioAgent`, then run `cyberstudio init`: it prints the block for your machine.

```json
{
  "mcpServers": {
    "cyberstudio": { "command": "cyberstudio", "args": ["mcp"] }
  }
}
```

## The task

`assembling-christmas`: 12 stages, no reset, 7 policies.

- Stages: `grab-knife`, `cut-tape`, `stow-knife`, `open-box`, `pour-parts`, `push-box`, `grab-gun`, `glue-base`, `stow-gun`, `mount-tree`, `press-hold`, `release-check`
- Groups: `Unbox` (01–06), `Glue` (07–09), `Assemble` (10–12)
- Policies: `cut-tape`, `open-box`, `lift-box`, `pour-parts`, `tidy-up`, `glue-base`, `assemble-tree`

## Tools

1. `adopt_body(name="Adam")`: create or switch to a body (`BODY.yaml`, `MEMORY.md`, `skills/`).
2. `get_body_status(body)`: joint angles for both hands, simulated tactile state, practice history, budget used.
3. `move_hand(body, pose, hand="both")`: `hand` is `left`, `right` or `both`. Poses: `open`, `grasp`, `tripod_pinch`, `delicate_grasp`, `peace`, `tool_grip`, `tool_cut`, `gun_grip`, `trigger_pull`, `tree_pinch`, `press_hold`, `flat_brace`, `flap_hook`, `flap_lift`, `box_hold`, `box_tilt`, `push_flat`, `push_through`, `base_hold`, or a custom 23-value `joints_deg`.
4. `play_stage(body, stage)`: replay a stage id, a group name, or the whole chain in the 3D workspace.
5. `list_cyberhub_skills()`: the skills in the hub, the evidence each one can back, and the demo reference numbers.
6. `install_skill(skill_id)`: install the task or one policy.
7. `practice_skill(skill_id="assembling-christmas", rounds=4, trials_per_round=240, budget_usd=15, seed=None, backend="surrogate")`: run practice, diagnose the hand-offs, update `MEMORY.md`, write `chain_report.json` and `eval_cert.json`. Pass `seed` to repeat a run exactly. The run is refused before it starts if its estimated cost is above `budget_usd` or above the body's remaining budget.
8. `read_physical_memory(body)`: read `BODY.yaml` and `MEMORY.md`.
9. `get_morning_report(body)`: the latest report as text, with its evidence level and attachments. Send it through whatever channel you have.
10. `send_morning_report(body, user_id)`: send that report to Feishu through `lark-cli`, if a recipient is configured.
11. `plan_physics_training(skill_id)`: the CyberMimic commands that train and evaluate a skill in physics simulation. They need Linux and an NVIDIA GPU. Do not claim you ran them.
12. `submit_real_eval(skill_id)`: write a local ticket. Its status is `LOCAL_TICKET_ONLY`.

## What to tell the user

- Everything is simulation. Practice runs on a surrogate, a practice model without physics, so its success rates are synthetic. Report them as surrogate results, with the seed.
- Keep the evidence line with every number you pass on: `keyframe_preview`, `surrogate`, `teacher_replay`, `policy_evaluation` or `real_hardware`.
- The `demo_reference` numbers come from the Assembling Christmas demo video, which is also simulation only. Do not mix them with a practice run's own numbers.
- The 3D hands are a keyframe motion preview. The teacher replay page shows recorded simulation states from a teacher controller, not a trained policy.
- `submit_real_eval` only writes a local ticket file. Do not say a real robot ran anything.
- Tactile readings are raw ADC contact-related observations, never calibrated forces.
- Joint commands are clamped to CyberDex v1 limits.
