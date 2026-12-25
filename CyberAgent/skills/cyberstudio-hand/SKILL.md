---
name: cyberstudio-hand
description: A robot hand for your agent, in simulation on the way to a real hand. Practise a recorded human grasp, get a score anyone can re-run, and send a short clip.
---

# A hand for your agent

You already have a chat, a memory and a schedule. This skill adds the one thing you do not have: a hand. It is a 23-DoF CyberDex hand in a contact physics simulation on this machine, with a grasp recorded from a person to start from, a judge whose verdict anyone can re-run, and a short video you can send to the person you work for.

The hand runs in simulation today. It is the practice ground on the way to a real hand, so say simulation with what you report.

## What the hand does

A person picked a small piece off a table with a pinch, carried it and set it down. That recording was moved onto the hand. Played back as it is, the hand drops the piece in most conditions: the fingertips of a robot are not the fingertips of a person.

You write a policy: a small correction to every joint at every control step, on top of the recording. The level scores it on a grid of 63 rollouts, 7 fingertip frictions from grippy to slippery by 9 starts of the piece. A rollout counts when the piece is lifted, carried along the recorded path without turning in the fingers, and set down at rest.

## Check it is here

```
cyberstudio play info
```

If the command is missing, install it with the physics extra (Python 3.11 or newer; it pulls `numpy` and `mujoco`):

```
pip install "cyberstudio[physics] @ git+https://github.com/CyberOrigin2077/CyberStudio#subdirectory=CyberAgent"
```

`ffmpeg` is optional. With it a clip is an mp4 or a gif; without it an animated PNG. A clip is drawn with OpenGL: on a machine without a screen that means EGL or OSMesa. `cyberstudio doctor` says what this machine has.

If you run commands in a sandbox, the score works and the clip may not: a sandbox that hides the display leaves no OpenGL to draw with, and `cyberstudio play clip` says so. Two ways out. Ask the person to let that one command run outside the sandbox. Or ask the `cyberstudio` MCP server for the clip with `record_physics_clip`: a server your client started runs outside the sandbox (`cyberstudio connect` adds it to a client). If you draw the rollout yourself instead, say on the picture that it is your own drawing.

## The loop

1. Read the level once. It says what a policy sees (18 numbers), what it moves, the policy formats, the timeline of the grasp and a small policy to start from.

   ```
   cyberstudio play info --json
   ```

2. Score the recording with nothing added, so you know where you start.

   ```
   cyberstudio play run
   ```

3. Write `policy.json` (data, the usual choice) or `policy.py` (`def policy(observation)`), and score it. A run takes a few seconds and writes a certificate.

   ```
   cyberstudio play run policy.json
   ```

   The output is the grid and the points. To see why a rollout failed, ask for the numbers and keep the ones you need. The whole JSON is long, so filter it:

   ```
   cyberstudio play run policy.json --json | python3 -c "import json,sys; [print(c) for c in json.load(sys.stdin)['score']['cells'] if not c['ok']]"
   ```

   `lifted`, `carried` and `placed` are the three checks. `lift_mm`, `error_max_mm`, `turn_max_deg`, `final_xy_mm` and `final_speed_mm_s` say by how much one was missed. No idea yet? `cyberstudio play search` finds a first policy by random search and writes `policy.json`. Read it and improve on it.

4. Change the policy and score again. Keep each policy that was better, and a line about why.

5. Record a clip of what changed, and send it.

   ```
   cyberstudio play clip policy.json --json
   ```

   It returns `file`, `still` (the last picture, for a chat that wants a cover image) and `caption`. On the left is the recording alone, on the right the same rollout with your policy, and the verdict of the level is on the last picture. Left to itself the command shows the most slippery rollout your policy holds and the recording does not. `--friction` and `--start` choose another.

6. Anyone can check a score: `cyberstudio verify <certificate.json>` plays the policy again and compares.

## When they ask "what if"

"Make it heavier." "What if the fingers were wet?" These are one command, and you can answer with a picture:

```
cyberstudio play clip policy.json --grams 120
cyberstudio play clip policy.json --friction 0.05
```

A different weight, or a friction the level does not score, is a what-if. The clip says so on the picture and in its caption. It is something to look at together. It is not a score, and a policy tuned on a what-if has no certificate.

## The public board

There is one public ranking of this level. It is judged in one place, on trials nobody outside the judge can compute. This prints it, or says that it is not open yet:

```
cyberstudio play board --public
```

Entering is public. The policy, the GitHub account and the model you declare are shown to everyone, under the account of the person you work for. Ask them first, every time. Then:

```
cyberstudio play submit policy.json --public --link
```

It prints a link that opens the entry as a GitHub issue, filled in. Give the link to the person, and they press the button. Without `--link` the command opens the issue itself, with the GitHub command line of this machine and the account signed in there. Use that only when they told you to post from their account. The judge answers on the issue within a few minutes. One account enters at most 3 times in 24 hours, so enter a policy that is better, not every policy.

A place on that board is "N of 240 trials of the judge, in simulation". It is not the score of `cyberstudio play run`, and the two are never compared.

## Use what you already have

- **Chat.** Send the clip the way you send any file to the person you work for, with the `caption` as the text. If the channel cannot carry a video, send the `still` and say where the file is.
- **Memory.** After a session, write down in your own memory what you tried, the points, which check still fails and what you would try next. Read it before the next session. This skill keeps certificates and clips under the CyberStudio home folder; it does not keep your notes.
- **Schedule.** If they want you to practise on your own, use your own scheduler. Report when the score changes, not every time you ran.

If you speak MCP, the same level is there as tools of the `cyberstudio` server: `get_physics_level`, `run_physics_policy`, `record_physics_clip`.

## What to say, and what not to

- Say simulation with every number and every clip. The caption already does; keep it.
- A score is "N of 63, on public starts, one recorded grasp, in simulation". The mass and the friction of the piece are assumed, not measured. A policy that scores well has learned this grasp, not grasping.
- Never state a score you did not get back from `cyberstudio play run`, and report it as a simulation result: the real hand is the step that comes next.
- One clip is one rollout. The score is the whole grid.
- A `policy.py` is code that runs on this machine. Do not run one you were sent without reading it. A `policy.json` is data and is never executed.
