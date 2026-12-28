# One-shot retargeting for F501

This source tool turns existing human observations into articulated hand commands,
simulates the passive objects in MuJoCo, and independently replays every saved
command. A single `run` handles all 22 windows. It tries up to ten forecasts per
window and uses the errors from that window to refine the grasp, approach,
handoff, release and pressure. The tool supports only **Apollo CyberHand**, with
21 finger joints and two wrist joints per hand and finger collisions enabled.

The tool targets the **F501 benchmark**. It needs the external inputs below,
including the exact calibration and evaluation protocol. No recording, annotation,
mask, fitted human pose, robot mesh, trained weight or completed run is distributed
in this folder. The synthetic tests work without this input package.

## Run from a checkout

Use Linux and CPython 3.13. You can install the CLI from the repository
root with `python -m pip install ./CyberAgent` or use the source layout below.
After installation, `python -m oneshot_retarget` and `oneshot-retarget` work
from any directory. The raw stereo video path also requires `ffmpeg` and
`ffprobe` on `PATH`. The tested version was FFmpeg 8.0.

```bash
cd CyberAgent/tools
python3.13 -m venv "$HOME/.venvs/oneshot-retarget"
source "$HOME/.venvs/oneshot-retarget/bin/activate"
python -m pip install -r oneshot_retarget/requirements.txt

INPUTS=/path/to/f501-inputs
OUT=/path/to/new-run

# Skip this command when the derived measurements already exist.
python -m oneshot_retarget prepare --inputs "$INPUTS" --motion-reference fused

python -m oneshot_retarget run --inputs "$INPUTS" --motion-reference fused \
  --output "$OUT" --jobs 7 --with-review
python -m oneshot_retarget serve --inputs "$INPUTS" --review "$OUT/review"
```

Open [the local replay](http://127.0.0.1:8046/). Use `--port` to change the
port. The server binds to loopback and exposes the replay, the left camera
and the local browser assets. It uses the Three.js bundle already in CyberAgent.
`run --preview` builds the review and starts the server in one command.

Choose a new output directory outside the input root. A failed stage leaves
diagnostic files there. Only a completed experiment has `experiment/ready.json`.
The number of workers changes concurrency. It does not set the number of
planning attempts.

### Choosing the motion reference

Use `--motion-reference fused` on both `prepare` and `run` for V12.16.
The capture team has already fitted the human pose. The solver independently
reconstructs object placement, grasp, arm IK and control. It reads no separate
optical hands, earlier registration, robot trajectory or previous simulation.

The default `optical` option preserves the older input contract. The same
planning improvements apply to both modes. To reproduce the historical
V12.15 implementation exactly, check out commit `dd028b3` separately.
The verifier and viewer select the mode recorded at launch. A missing
fused file stops the run. No switch to another reference is automatic.

## Input contract

Keep these files outside the checkout. Use regular files and directories.
All times refer to the F501 exposure clock. The two hands are ordered left,
right. Positions are in metres in a Z-up world.

| Input relative to `$INPUTS` | Role |
| --- | --- |
| `clips.csv` | One row per clip with `index,track,action,source_first,source_end_exclusive,objects`. Bounds are zero-based and half-open. Track IDs have a two-digit prefix and an underscore. Object names are space-separated in mask order. |
| `capture/camera_params.json` | Native lens calibration and stereo rig geometry. |
| `masks/<track>/semantic.json`, `observations.npz` | Supplied per-frame action and object edges, object identities, masks, observation flags, image centres and confidence. Stereo preparation also verifies the matching `ready.json`. |
| `assets/F501_MuJoCo/scene.xml` and `meshes/` | Static MJCF templates, collisions, inertial and contact parameters. |
| `assets/objects/` | Standalone tree-part GLBs, including `base.glb`, `green.glb` and `small.glb`. |
| `assets/Apollo_CyberHand/robot.xml` and `hand_meshes/` | Required articulated CyberHand MJCF and its original hand meshes. |
| `evaluation/f501_observed_evaluation.json` | Original scoring windows, observation fingerprints, glove digest and applicable mechanism checks. |
| `derived/geometry/geometry.json`, `derived/stereo/<track>/observations.npz` | Geometry and stereo measurements from preparation. |
| `media/left.mp4`, `media/media.json` | Playback video and its receipt, required for `serve` and `--preview`. |

**Fused input** adds these three files for a prepared run.

| Path | Role |
| --- | --- |
| `body/body_hand_smplx.npz` | Official F501 capture fit. `hand21_world_m` and the first 22 entries of `joints55_world_m` share the same world frame and timestamps. The two hand roots must equal body joints 20 and 21 at every exposure. |
| `derived/fused/sensors.npz` | Camera transforms, clock, original exposure and per-hand validity masks, glove channels, relative load, sample age and ADC. Contains no pose arrays from older estimates. |
| `evaluation/f501_fused_reference.json` | Pinned V12.16 hand-reference fingerprints. Use the supplied file alongside the shared evaluation protocol. |

For an existing authorized F501 input package, the optional
`review/fusion.npz` from the optical run may already contain the official
fit. Verify SHA-256 `fd7c47ee113e2572c0e49a15ab05199d43964d7ca7482d77a26fe23e5099e31c`
before copying it to the new body path. When geometry and stereo are
already prepared, add the fused reference file and run only the fused
glove stage shown below. Existing optical outputs can stay in place.

**Optical input** instead requires the following files.

| Path | Role |
| --- | --- |
| `capture/{hand.npz,alignment.npz,receipt.json,camera_body_world.npz,exposures.jsonl}` | Original hand estimates, camera poses and exposure mapping. |
| `body/{footing.npz,footing.json}`, `body/estimates/{capture.npz,ready.json}` | Four-view shoulder and elbow evidence and original arm prior. |
| `derived/optical/{hands.npz,camera_params.json}`, `derived/glove/data.npz` | Optical hands aligned to the exposure clock and the original glove export. |
| `evaluation/f501_cyberhand_reference.json` | Pinned optical-hand fingerprints for Apollo CyberHand. |
| `review/fusion.npz` | Optional paired body and hands for display only in optical mode. |

The reader verifies the F501 input hashes. It accepts the original CyberHand
robot XML or the same XML with only the root model name set to
`apollo_cyberhand`. Each has a pinned SHA-256 digest. The replay records
the exact file supplied. The meshes, actuators and evaluation targets are
identical for both files. Preserve the bytes of the
source exports and receipts when arranging the files. The benchmark spans
7,357 exposures at intervals of 33,216,000 ns, starting at front-camera frame
129. The 22 windows cover 5,968 frames. A new dataset needs its own capture
contract and independently specified scoring protocol.

### Preparing measurements

`prepare` writes new directories only. It uses existing `media/` when present.
To generate just missing outputs, select stages, for example
`python -m oneshot_retarget prepare --inputs "$INPUTS" --motion-reference fused --only glove`.

| Stage | Additional inputs and processing | Output |
| --- | --- | --- |
| `media` | Split `capture/front.mp4` (3840 × 1200, 7,486 frames) into two eyes. Verify the frame clock, keyframes and dimensions. | `media/{left.mp4,right.mp4,media.json}` |
| `optical` (optical mode only) | Align existing optical estimates with their actual exposures, apply the supplied camera poses and check the native fisheye reprojection. | `derived/optical/{hands.npz,camera_params.json}` |
| `glove` (fused) | Read `sensors/{left.jsonl,right.jsonl}`, `capture/exposures.jsonl` and the clock, transformations and validity flags from `body/estimates/capture.npz`. Align 11 ADC channels per hand. The planning step does not need this preparation archive. | `derived/fused/sensors.npz` |
| `glove` (optical) | Reconstruct the same ADC channels and original combined archive with the additional diagnostic inputs below. | `derived/glove/{data.npz,calibration.json}` |
| `geometry` | Assemble object templates, collision hulls and inertias from MJCF and GLB assets. Compute bounds in the native object frames. | `derived/geometry/geometry.json`, catalog MJCF and meshes |
| `stereo` | Match image features across the two eyes under the supplied masks. Retain correspondences and local consistency checks. | `derived/stereo/<track>/observations.npz` |

In optical mode the glove stage also reconstructs the original diagnostic lens fit. It reads
`sensors/landmarks.json` (frame, hand, joint and full-resolution image coordinates)
and `sensors/estimates.zip`. The ZIP has a `F501_body_hands_trajectories_full/`
directory containing `manifest.json`, `body_hand_smplx.npz` and
`camera_body_world.npz`. The original combined archive layout is preserved for
the locked glove digest. The solver takes its hands and camera from the optical
export. The fitted diagnostic lens is separate from the native rig calibration.

Each glove channel uses its latest valid reading at or before the exposure
midpoint. Saturated readings, samples over 50 ms old and missing samples in the
retargeting interval fail preparation. Signal normalization uses the full
recording. The recording supplies relative pressure. Simulated force uses
newtons, and palm sensor positions are approximate.

The capture supplies camera poses. This tool does not solve camera motion from
pixels or generate human hand estimates, body fits, semantic labels or 4D masks.
The media encoder tries NVENC and falls back to libx264. Different encoders can
change pixels and stereo matches. Use the same source eye files for an exact
comparison.

## What a run verifies

1. `source` verifies the measurement files and solves bounded hand IK from
   the selected 21-point landmarks. It retains the original exposure and
   hand validity masks. A missing sample stays missing.
2. `freeze` triangulates stereo matches and registers object geometry, support
   surfaces and manipulation targets before any rollout.
3. `rounds` adapts candidates to the current simulation. It fits the arms and
   records the selected command, traces and contact signal. Each execution
   starts in a fresh MuJoCo state. No earlier run or optimized command is an input.
4. `verify` reads the scoring protocol after the commands are sealed. It
   repeats the simulation, checks the full traces, runs a contact-disabled
   control and reports motion, 19 common dynamics checks, glove agreement
   and applicable task mechanisms separately.

The adaptation happens during planning. For a changed initial scene or contact
parameters, replan. Replaying a sealed command tests that command. The hand
simulation drives the two forearm roots kinematically and integrates the
articulated hands and passive objects. Full-body balance, ground reactions and
robot arm torque are outside these checks. The full-body IK layer in the viewer
is computed after verification.

The primary output is `$OUT/experiment/report.json`.

| Field | Interpretation |
| --- | --- |
| `counts.handAndCommon` | Both the selected hand motion screen and common dynamics passed. |
| `counts.body` | Passed the upper-body kinematic constraints. |
| `counts.joint` | Both passed together with all applicable mechanism requirements. |
| `counts.jointWithMoltenAdhesive` | Conditional result under the molten-adhesive assumption. Temperature and actual glue flow were not measured. |
| `counts.contacts / counts.positive` | Loaded hand samples with simulated contact out of all loaded glove samples. |
| `counts.mae` and `counts.events` | Relative load error and timing of pressure changes. |

Clip numbers identify the benchmark windows and the scorer's task-specific
checks. Object registration and the proposal policy work from the current
observations and geometry. The benchmark includes object-specific physical
templates. Passing this cohort does not establish success on unseen tasks.

For a fused run, expect `motionReference` to be `fused` and `version` to be
`V12.16` in the report. Enable `Original body & hands` to see the green
skeleton used for the motion check. The overlay starts hidden. Wrist paths
are on by default. The independent optical hand toggle is absent. The
review index only receives a release version after a successful
`review --repeat` comparison of two independent runs.

### Verify again or build a review later

```bash
python -m oneshot_retarget verify --inputs "$INPUTS" \
  --experiment "$OUT/experiment" --output "$OUT/recheck.json" --jobs 7

# For a run launched without --with-review
python -m oneshot_retarget review --inputs "$INPUTS" \
  --experiment "$OUT/experiment" --output "$OUT/review" --jobs 7
```

`verify` compares the new report with the sealed results. A single run already
includes independent replay. The optional `review --repeat` argument accepts a
second independently generated experiment directory to compare both launches.

## Tests without recordings

Run these commands from `CyberAgent/tools` in the numerical environment.

```bash
python -m pip install pytest
python -m pytest -q oneshot_retarget/tests
```
