# Architecture

## Components

```text
 agent (OpenClaw, any MCP client)        person (browser, terminal)
            │  MCP over stdio                     │  HTTP / CLI
            ▼                                     ▼
 ┌──────────────────────────── CyberStudioAgent ────────────────────────────┐
 │  mcp_server.py   server.py + web/   cli.py                               │
 │        └──────────────┬─────────────────┘                                │
 │                 workspace.py     one folder per body: BODY.yaml,         │
 │                       │          MEMORY.md, state.json, skills/, clips/  │
 │          ┌────────────┼──────────────┐                                   │
 │   backends/        skillpack.py    report.py, certs.py                   │
 │   surrogate        hub/ (CyberHub)                                       │
 │   mimic ─ ─ ─ ─ ─ ─ plan + ingest only                                   │
 └──────│───────────────────────────────────────────────────────────────────┘
        ▼  commands a person runs on a GPU machine
   CyberMimic (mjlab + MuJoCo Warp + PPO)  ──  eval log  ──►  cyberstudio ingest-eval
```

`CyberStudioWeb/` is separate: an offline showcase of recorded whole-body skills. It shares the evidence rules below and nothing else.

## CyberStudioAgent modules

| Module | Role |
|---|---|
| `paths.py` | Where state lives: `CYBERSTUDIO_HOME`, else the source checkout, else `~/.cyberstudio` |
| `skillpack.py` | Reads and validates skill packages and teacher references. Standard library only, including the `.npz` reader |
| `engine.py` | The surrogate practice model, the 12-stage chain, hand-off diagnosis, result hashing |
| `backends/` | `surrogate` runs locally. `mimic` writes the training plan and parses the evaluator's output |
| `workspace.py` | One body: files, practice records, certificates, clips, physics evaluations, local tickets |
| `certs.py` | Re-runs a certificate and compares the result and the printed numbers |
| `report.py` | The practice report as text plus attachments, for any channel |
| `feishu.py` | Optional: sends the report through `lark-cli`. The recipient comes from an argument, `CYBERSTUDIO_FEISHU_USER_ID`, or an untracked `config.json` |
| `server.py`, `web/` | Local HTTP API, the workspace page and the teacher replay page |
| `mcp_server.py` | JSON-RPC over stdio, 12 tools |
| `cli.py` | The `cyberstudio` command |

## Evidence levels

Defined once in `skillpack.EVIDENCE_LEVELS` and used by packages, certificates, reports and both pages.

| Level | Produced by | Shown as |
|---|---|---|
| `keyframe_preview` | Hand-authored poses in a skill's `stage_defs` | The 3D hands in the workspace, captioned "keyframe motion preview" |
| `surrogate` | `backends/surrogate` | Practice numbers, the "SURROGATE GATE" badge, the clip watermark |
| `teacher_replay` | A `reference.npz` recorded in physics simulation | The teacher replay page, badge "NOT A TRAINED POLICY" |
| `policy_evaluation` | `eval_track.py` with a checkpoint, ingested from its log | A separate line in the report, with the checkpoint name |
| `real_hardware` | Nothing yet | Tickets are marked `LOCAL_TICKET_ONLY` |

An ingested evaluation without a checkpoint name is the zero-residual reference run, so it is recorded as `teacher_replay`.

## Data contracts

| Schema | File | Purpose |
|---|---|---|
| `cyberstudio.hub/v1` | `hub/index.json` | Which packages a hub holds, in order |
| `cyberstudio.skill/v1` | `hub/<id>/skill.json` | One skill. See [SKILL_PACKAGE.md](SKILL_PACKAGE.md) |
| `cyberstudio.ref/v1` | `hub/<id>/reference.npz` | Recorded teacher states |
| `cyberstudio.cert/v1` | `workspaces/<body>/skills/<id>/eval_cert.json` | What is needed to repeat a practice run |
| `cyberstudio.eval/v1` | `workspaces/<body>/skills/<id>/physics_eval.json` | A physics evaluation parsed from a log |

### Practice certificate

A surrogate run is fully determined by the skill, the settings and the seed. The certificate stores all three, plus:

- `code_sha256`: hash of the practice model source and of every manifest in the hub.
- `result_sha256`: hash of everything the run decided. Timings, the body name and the clock are left out, so the same run gives the same hash on any machine.

`cyberstudio verify <cert>` re-runs the practice and fails if the result hash differs or if any number printed on the certificate does not match the re-run.

## Skills and physics tasks

| Skill | Stages | Teacher reference | CyberMimic task |
|---|---|---|---|
| `assembling-christmas` | all 12 | stages 02 to 04 (cut, put the knife down, open the flaps) | `Dex-Track-Conn` |
| `cut-tape` | 01 to 03 | the cut | `Dex-Track-ConnCut` |
| `open-box` | 04 | the four flaps | `Dex-Track-ConnFlap` |
| `lift-box`, `pour-parts`, `tidy-up`, `glue-base`, `assemble-tree` | 05 to 12 | none yet | none yet |

`cyberstudio plan <skill>` prints the training and evaluation commands and reports whether the packaged reference is byte-identical to the file CyberMimic trains on.

## Simulation model

A CyberDex hand has 23 degrees of freedom: 21 finger joints and a 2-DoF wrist (`J0` to `J22`). The workspace page animates all 23. The physics model in CyberMimic keeps the 21 finger joints and replaces the wrist with a 6-DoF floating base, so teacher references carry 27 values per hand.

## Where things are stored

```text
$CYBERSTUDIO_HOME/
├── config.json                 optional, untracked (for example feishu_user_id)
├── real_eval_queue/            local ticket files; nothing is sent anywhere
└── workspaces/<body>/
    ├── BODY.yaml  MEMORY.md  state.json
    ├── clips/                  recorded clips, watermark burned in
    └── skills/<id>/
        ├── SKILL.md  policy.json  chain_report.json
        ├── eval_cert.json      practice certificate
        └── physics_eval.json   ingested physics evaluation, if any
```
