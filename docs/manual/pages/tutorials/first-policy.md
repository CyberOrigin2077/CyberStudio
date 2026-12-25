---
screen: /play
summary: Read the level, search for a first policy, score it on 63 cells of contact physics, and check its certificate.
note: Laptop · 10 min · a policy scored on 63 cells
nav: 2 · Score a policy of your own
time: 10 minutes
needs: CyberStudio, `numpy` and `mujoco`
evidence: `physics_rollout` (CPU simulation, one recorded grasp)
kind: tutorial
---
# Score a policy of your own

The physics level is the one place where a policy you supply meets contact physics. It runs in MuJoCo on a laptop processor. In this tutorial you get a first policy, score it, and prove the score to someone else.

```bash
pip install numpy mujoco        # once, into the Python that runs CyberStudio
```

## Step 1 · Read the level

```bash
cyberstudio play
```

```text
Pinch: carry it with slippery fingers  level `pinch` · evidence physics_rollout

  A CyberDex hand takes a small piece out of its box with three fingers, carries it and sets it
  down, following one recorded grasp of a person. A policy adds a small correction to every joint
  target. The fingertips get more slippery row by row.

Score
  One point for every start and friction on which all three checks hold.

The reference alone, nothing added
  friction   start 1 2 3 4 5 6 7 8 9
      0.80         · ■ · · · · ■ ■ ·   3/9
      0.60         · ■ · · · · ■ ■ ·   3/9
      0.40         · · · · · · · · ·   0/9
      0.30         · · · · · · · · ·   0/9
      0.20         · · · · · · · · ·   0/9
      0.15         · · · · · · · · ·   0/9
      0.10         · · · · · · · · ·   0/9

  6 of 63 points

A policy
  Sees 18 numbers and returns 27, one per joint, 333 times per rollout.
```

Read the grid first. Seven fingertip frictions down, nine starts of the piece across: 63 cells. The recorded grasp of the person, copied onto the hand with nothing added, holds 6 of them. That is the number to beat, and it is also the project filing its own failure: at the friction of the hand model the recorded pinch does not lift its piece.

`cyberstudio play info --json` lists every entry of what a policy sees and what it moves.

## Step 2 · Search for a first policy

```bash
cyberstudio play search
```

```text
Random search, seed 0, 600 rollouts  evidence physics_rollout

  friction   start 1 2 3 4 5 6 7 8 9
      0.80         ■ ■ · ■ ■ ■ · ■ ·   6/9
      0.60         ■ ■ ■ · ■ ■ ■ ■ ·   7/9
      0.40         · · · · · · · · ·   0/9
      ...

  13 of 63 points   (the reference alone: 6)
  failed checks: lifted 44, carried 50, placed 48 (a cell can fail more than one)

  Policy       policy.json
  Certificate  ~/.cyberstudio/play/pinch/runs/77dd3d7c943c.json
  Check it     cyberstudio verify ~/.cyberstudio/play/pinch/runs/77dd3d7c943c.json
  Watch it     cyberstudio run, then open /play?run=77dd3d7c943c
```

The search took about half a minute on the laptop this was written on. It is a random search and a starting point, not a solver: it knows nothing about the hand. The same seed gives the same policy.

It wrote `policy.json` into the folder you are in. Open it. A policy is data, a `cyberstudio.policy/v1` document of one of four kinds:

| Kind | What it is |
|---|---|
| `schedule` | Open loop: joint offsets at chosen steps, interpolated |
| `linear` | Feedback: a matrix on the 18 numbers the policy sees |
| `mlp` | Feedback: a small network on the same numbers |
| `sum` | A list of policies of the kinds above, added |

A policy written as data is read and never executed, so the page, the MCP tools and a stranger's machine can all score it safely.

## Step 3 · Score it yourself

Change a number in `policy.json` if you like, then score the file:

```bash
cyberstudio play run policy.json
```

```text
policy.json, a policy written as data  evidence physics_rollout · 63 rollouts

  13 of 63 points   (the reference alone: 6)
  failed checks: lifted 44, carried 50, placed 48 (a cell can fail more than one)

  Certificate  ~/.cyberstudio/play/pinch/runs/77dd3d7c943c.json
```

Sixty-three rollouts took about three seconds on that laptop. Add `--json` to get one record per cell, with the check that failed and the numbers that were measured. That is what you, or an agent, read to write the next policy.

## Step 4 · Check the certificate

```bash
cyberstudio verify ~/.cyberstudio/play/pinch/runs/77dd3d7c943c.json
```

```text
ok   The score reproduces from its certificate.
  Level        pinch · same as the certificate
  Re-run       13 of 63 points here; the certificate states 13. Evidence physics_rollout.
  Policy       data, read and not executed
  Directed by  model not declared via cyberstudio-cli (declared, not checked)
```

`verify` plays all 63 rollouts again from the policy inside the certificate and compares. Send the certificate file to someone else, and they can run the same line. If a number printed on it was edited, or the level on their machine is another version, `verify` says so and does not pass.

## Step 5 · Watch it, and record a clip

```bash
cyberstudio run --open                  # then open /play?run=77dd3d7c943c
cyberstudio play clip policy.json       # one rollout as a short video file
```

On `/play` you can click any cell of the grid and replay that rollout in 3D. The clip shows the recording alone on the left and the same rollout with your policy on the right, with the word SIMULATION on every picture and the verdict on the last one.

## What you should have now

- `policy.json`, a policy you can read and edit.
- A run with an id, kept on this machine, with its certificate.
- A way to prove the score that does not ask anyone to trust you.

## What this showed, and what it did not

It showed a policy scored in a CPU physics simulation of one recorded grasp, and a certificate that repeats on the same machine. Whether two machines agree has not been checked. The fingertip friction is swept, not measured, and how a real hand behaves is what the step after simulation will show. In the project's own short searches no policy passed at friction 0.15 or below. Whether one exists is not known.

Next: [Let the program try inside a budget](budgeted-task.md). Every option of these commands is in the [command line reference](../reference/cli.md#cyberstudio-play), and the level is described in full under [CyberPhysics](../modules/cyberphysics.md).
