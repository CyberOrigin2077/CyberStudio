# CyberStudio · One-shot retargeting

V12.16 reconstructs 22 F501 manipulation clips from a single capture-side
SMPL-X fit of the body and both hands. The 21 landmarks per hand guide
grasp planning and motion evaluation. The shoulders, elbows and wrists from
the same fit guide arm IK. The paired wrists coincide on all 7,357 exposures.
One launch fits the hands, registers the objects, searches for a workable
grasp, executes it in MuJoCo and verifies the saved controls in an independent
replay. The [input and validation guide](CyberAgent/tools/oneshot_retarget/README.md)
describes each step.

**Apollo CyberHand is the only robot hand on this branch.** The loader
checks the supplied MJCF and all 24 hand meshes. It keeps 21 finger joints
and two wrist joints per hand, including both articulated thumbs. Finger
contacts are enabled. The planner and the replay use the same 46 actuator
targets. A change to the initial object state or physical parameters calls
for a new plan.

## Running F501

Use a fresh virtual environment on Linux. The tested configuration uses
Python 3.13 and MuJoCo 4.2.0. The package provides a local viewer and a CLI.

```bash
python3.13 -m venv "$HOME/.venvs/oneshot-retarget"
source "$HOME/.venvs/oneshot-retarget/bin/activate"
python -m pip install ./CyberAgent

INPUTS=/path/to/f501-inputs
OUT=/path/to/a-new-run
# Run prepare once if your measurements have not been built.
oneshot-retarget prepare --inputs "$INPUTS" --motion-reference fused
oneshot-retarget run --inputs "$INPUTS" --motion-reference fused \
  --output "$OUT" --jobs 7 --with-review
oneshot-retarget serve --inputs "$INPUTS" --review "$OUT/review"
```

Open [the replay](http://127.0.0.1:8046/) on the same computer. The green
skeleton is the motion reference. In fused mode there is no second set of
optical hand landmarks. For compatibility, commands without
`--motion-reference` still select the earlier optical input contract.
`verify` and `review` follow the recorded mode.

To repeat the physics check without replanning, use a fresh report path.

```bash
oneshot-retarget verify --inputs "$INPUTS" --experiment "$OUT/experiment" \
  --output "$OUT/recheck.json" --jobs 7
```

Supply the F501 inputs separately, including the robot model, hand and
body estimates, semantic results and segmentation masks. The solver consumes
those observations. The preparation utilities handle calibration, exposure
alignment, glove processing, stereo correspondences and object geometry.
The scoring protocol is read after command execution. Keep inputs and
results outside this checkout.

## Reading the report

| Field in `experiment/report.json` | Meaning |
| --- | --- |
| `counts.handAndCommon` | Clips passing both the selected hand trajectory and the common MuJoCo checks |
| `counts.body` | Clips passing the upper-body kinematic checks |
| `counts.joint` | Clips also passing applicable task mechanism checks |
| `counts.conditionalTracks` | Clips needing an unmeasured material assumption |
| `counts.contacts` and `counts.positive` | Simulated contacts during loaded glove samples |
| `counts.mae` | Mean absolute difference in normalized relative pressure |

In the V12.16 fused run, **22/22** passed hand motion, upper-body
kinematics and all 19 common MuJoCo checks. **20/22** also passed the
mechanism checks. Clips 12 and 14 lack direct evidence of molten adhesive
dispensing. The solver tried 130 forecasts and executed one selected
command stream per clip. Independent replay covered 95,488 integration steps.

Contact occurred on all 6,653 loaded hand samples and on 683 of 1,132
low-load samples. Relative pressure MAE was 0.109. Of 60 glove pressure
changes, 38 matched within three frames. These results describe a fixed
development benchmark. Whole-body balance, new objects, perturbations and
physical hardware require separate validation.

## Scope and tests

The former robot training, practice app and demonstration policies depended
on different joint definitions. This branch is dedicated to one-shot
retargeting. The [main branch](https://github.com/CyberOrigin2077/CyberStudio/tree/main)
retains the original application. Keep these branch-specific removals separate
from changes to that application.

The [human recordings](CyberAgent/tools/physics/RECORDINGS.md) and
[independent utilities](CyberMimic/README.md) inherited from the repository
are separate from the F501 run. The installable package excludes recording
archives and robot assets. See [NOTICE](NOTICE) for rights and attribution.

```bash
python -m pip install pytest
python -m pytest -q
# Point this test at an authorized local robot export to check the hardware.
ONESHOT_INPUTS="$INPUTS" python -m pytest -q CyberAgent/tools/oneshot_retarget/tests/test_cyberhand.py
```
