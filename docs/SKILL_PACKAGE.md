# Skill package format (`cyberstudio.skill/v1`)

A skill package is a folder. CyberHub is a folder of such folders with an `index.json`. The bundled hub is `CyberStudioAgent/cyberstudio/hub/`.

```text
hub/
├── index.json                 {"schema": "cyberstudio.hub/v1", "skills": ["assembling-christmas", "cut-tape", ...]}
└── cut-tape/
    ├── skill.json             the manifest
    └── reference.npz          optional teacher reference
```

Check a hub with `cyberstudio skill validate`. Inspect one package with `cyberstudio skill info <id>`.

## Manifest

| Field | Required | Meaning |
|---|---|---|
| `schema` | yes | `cyberstudio.skill/v1` |
| `id` | yes | Must equal the folder name |
| `version` | | Package version. Copied to every certificate as `skill_version` |
| `author` | | `{"name": "..."}`. Who wrote the skill. Copied to every certificate as `skill_author` and compared by `cyberstudio verify` |
| `kind` | yes | `policy` (one skill) or `task` (a chain of policies) |
| `name`, `description` | yes | Shown in the hub. `name_cn` and `category` are optional |
| `embodiment` | yes | `robot` (`cyberdex-v1`), `hands` (`left`, `right`), `dof_per_hand` (23), and notes on the simulation model |
| `stages` | | Stage ids this skill covers |
| `failure_modes` | | Known ways it fails. Used by the diagnosis |
| `tactile_focus` | | CyberGlove channels that matter for this skill |
| `surrogate` | one of three | Parameters of the practice model: six `target_params` and an optional `landing` distribution |
| `reference` | one of three | A recorded teacher reference, described below |
| `training` | one of three | The physics task: `backend` (`mimic`), `task_id`, `reference_file`, `episode_s` |
| `policies`, `objects`, `stage_defs` | tasks only | Execution order of the policies, the objects, and per-stage keyframes for the preview |

A package needs at least one of `surrogate`, `reference` or `training`. What it carries decides which evidence levels it can back.

## Teacher reference (`cyberstudio.ref/v1`)

```json
"reference": {
  "path": "reference.npz",
  "format": "cyberstudio.ref/v1",
  "evidence": "teacher_replay",
  "sha256": "<hash of the file>",
  "covers_stages": ["cut-tape"],
  "source_file": "CyberMimic/src/dex_supermimic/tasks/track/data/ref_conn_cut.npz",
  "note": "What is and is not covered",
  "scene": { "...": "geometry the replay page needs" }
}
```

Rules the validator enforces:

- `path` stays inside the package, and `sha256` matches the file.
- `evidence` is one of the levels in `skillpack.EVIDENCE_LEVELS`. Say `teacher_replay` for a scripted or teacher controller. Never label it as a policy.
- The file is a NumPy `.npz` archive of float32, float64, int32, int64, bool or 8-bit integer arrays, with these arrays, one row per step:

| Array | Width | Content |
|---|---|---|
| `t` | scalar | Time in seconds |
| `obj_pose` | 7 | Object position and quaternion |
| `obj_state` | any | Task progress, for example cut fraction and flap openings |
| `obj_internal` | any | Internal object state. Its layout is described in `scene.obj_internal` |
| `q_<hand>`, `qs_<hand>` | any | Joint positions and joint targets, 27 values per hand in the bundled references |
| `wrist_<l/r>` | 7 | Wrist frame |
| `tips_<l/r>` | 5 × 3 | Fingertip positions |
| `contact_<l/r>` | 5 | Fingertip contact flags |

The replay page draws only these recorded quantities. It does not simulate, interpolate missing objects, or run a policy.

### Scene block of the bundled carton references

- Frame: carton bottom-centre at the origin, x along the long side, z up, metres.
- Carton 0.187 × 0.110 × 0.130 m, board 3 mm, 32 tape cells along x from -0.0935 to 0.0535.
- `obj_internal` layout: tape cells `[0, 32)`, flap angles in radians `[32, 36)` in the order `major_py`, `major_ny`, `minor_px`, `minor_nx`, knife-held flag `36`, knife position `[37, 40)`, knife quaternion (w, x, y, z) `[40, 44)`.

## Adding a skill

1. Create `hub/<id>/skill.json` and add `<id>` to `index.json`.
2. If you have a recorded reference, copy it in as `reference.npz` and fill in `sha256` (`shasum -a 256 reference.npz`), `covers_stages` and `note`. State plainly what the recording does not cover.
3. If CyberMimic has a task for it, add `training`.
4. Run `cyberstudio skill validate` and `python3 -m unittest discover -s tests`.

Changing any manifest changes the hub fingerprint, so certificates made before the change will report `same_code_and_hub: false` when verified.
