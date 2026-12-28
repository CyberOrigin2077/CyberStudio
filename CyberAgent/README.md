# CyberAgent · One-shot retargeting

This branch runs the F501 benchmark with Apollo CyberHand. Each hand has 21
finger joints and two articulated wrist joints. Its geometry, joint limits and
actuators come from the supplied robot XML and hand meshes. A run fits the
observations, plans within each clip, executes in MuJoCo and independently
replays the commands before sealing the results.

For V12.16 pass `--motion-reference fused` to both preparation and planning.
The solver takes both hands and the upper body from one supplied SMPL-X
fit. The verifier and replay use that same source. Omitting this option
preserves the optical input workflow.

The [F501 guide](tools/oneshot_retarget/README.md) describes the required
external data, preparation, commands, acceptance checks and limitations.
Use a fresh Python 3.13 environment on Linux. From this directory, run
`python -m pip install .` and `oneshot-retarget --help`. The
`cyberstudio` command runs the same five operations in this distribution.
For a source checkout, install `tools/oneshot_retarget/requirements.txt`
and run `python run.py --help`.

The wheel contains the solver and its local replay viewer. The separately
retained [recording archive](tools/physics/RECORDINGS.md) documents human
measurements and object motion. Those examples are outside the solver and
the wheel. The package has no pretrained hand policy or bundled benchmark
inputs. Keep your input and result directories outside the checkout.
