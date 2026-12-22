# Seed release playbook

> **Goal:** put `cyberstudio` in the hands of about 100 invited researchers and agent developers, learn where it breaks, and only then plan a public launch. The story stays the same: **two hands turn a sealed carton into a standing Christmas tree, 12 stages, no reset, and the agent finds out by itself why the chain breaks.**

This is not a public launch. A public launch waits for physics evidence (milestone M1 in [`MILESTONES.md`](../MILESTONES.md)).

## The one rule for every asset

Every number travels with its evidence level. Three kinds of numbers exist and must never be mixed:

| Source | Evidence level | Numbers | Where it may appear |
|---|---|---|---|
| The demo video (simulation, known object poses, assisted box flaps) | demo reference | 3.9% → 7.8% → 69.9% → 87.5%, randomized start 72.7% (256 full runs each) | Captions and posts, labelled "simulation" |
| A workspace practice run | `surrogate` | Whatever the run shows; it changes with the seed | On screen and in clips, which carry the SIMULATION watermark |
| A CyberMimic evaluation of a trained checkpoint | `policy_evaluation` | None yet | Nowhere until a run exists and a second person has reproduced it |

Keep "12 stages, 7 policies" for this demo. Do not combine it with action counts quoted elsewhere.

## Three days

### Day 1: build (done)
- [x] `CyberStudioAgent/` in the CyberStudio repository, package `cyberstudio`, one-command start.
- [x] Skill packages in a file registry, three with recorded teacher references.
- [x] Practice backends, reproducible certificates, `cyberstudio verify`.
- [x] Teacher replay page, shareable clip with burned-in watermark, channel-neutral report.

### Day 2: harden (done)
- [x] Hand model reduced from 29.6 MB to 6.7 MB, so a plain `git clone` is enough.
- [x] 175 unit and interface tests, 50 browser checks, and 64 checks that install the built packages into an empty home with the system Python.
- [x] Offline installer, a `.mcpb` bundle for the Claude desktop app, and `cyberstudio connect` for Claude, ChatGPT and Claude Code. One model session run through Codex; the desktop apps themselves not clicked through yet.
- [x] Agent plugin for Claude Code, Codex and Gemini CLI: install and server start checked in each. No full model session run yet.
- [x] Certificates name the skill author and the directing agent. Arena skeleton (season 0, practice model, no ranking weight).
- [x] README, architecture, skill package format, milestones.

### Day 3: first users
1. Walk through a clean machine from clone to first certificate. Time it. The target is 10 minutes.
2. Invite 5 to 10 people first. Ask each for three things: the time to the first certificate, the first thing that confused them, and whether `cyberstudio verify` reproduced their run.
3. Fix what they hit, then open to about 100.

## What to send an invited user

- The installer archive, or the repository link and the three commands: `pip install ./CyberStudioAgent`, `cyberstudio init`, `cyberstudio run --open`. For someone who uses Claude or ChatGPT, `cyberstudio connect all`; for someone who lives in an agent client, the plugin install lines from the README instead.
- One clip recorded from the workspace. It already carries the watermark and the result panel.
- One sentence on scope: simulation only, surrogate practice, physics training is the next milestone.

## Answers to keep ready

| Question | Answer |
|---|---|
| Is this a real robot? | No. Simulation only. The hand model is the real CyberDex geometry. |
| Are the success rates real? | They come from a practice model without physics and are labelled as such. Physics training runs in CyberMimic on a GPU machine; no trained-policy result is published yet. |
| Can I run my policy on your hardware? | Not yet. The ticket button writes a local file. |
| Can I check your numbers? | Yes. Every run writes a certificate, and `cyberstudio verify` re-runs it. |
| Does the arena ranking mean anything? | Not yet. Season 0 runs on the practice model, whose best settings are public. It tests the mechanics. A season that counts needs physics evidence and a hosted arena. |
| Which model is best at this? | Unknown. The model on a certificate is declared, not checked, and on the practice model it only matters through the settings it chose. |

## Before a public launch

1. At least one skill with a `policy_evaluation` result that a second person reproduced.
2. A hosted read-only showcase, so nobody has to install anything to see it.
3. A decision on the licence and on when the repository becomes public.
4. A first arena season with ranking weight: physics evidence only, scored by a hosted arena with held-back seeds.
5. No offer to run community policies on real hardware until real training stands behind it.

## 60-second video storyboard (for the public launch, not the seed release)

| Time | Visual | Caption |
|---|---|---|
| 0:00–0:08 | Assembling Christmas simulation video: sealed carton, two hands, cut to the standing tree. | "A sealed carton. Two hands. A standing Christmas tree. 12 stages, no reset. Simulation." |
| 0:08–0:18 | Agent terminal on the left, workspace on the right. Prompt: "Replay the glue stages." | "We gave an AI agent this body over MCP." |
| 0:18–0:32 | Start Practice. Round bars appear: R1 collapses, R2 barely moves, R3 jumps. Label: "surrogate practice". Overlay the demo reference. | "Every policy passes alone. Chained, the full run succeeds 3.9% of the time. Train from the real hand-offs and realign the motion, same budget: 69.9%." |
| 0:32–0:44 | Chat: "Where did it break?" The answer names the stage and the hand-off. Switch to `MEMORY.md`. | "It tells you where the chain broke, why, and what is still unsolved." |
| 0:44–0:52 | Teacher replay page, then `cyberstudio verify` printing `"ok": true`. | "Recorded physics references. Certificates anyone can re-run." |
| 0:52–1:00 | Terminal: `cyberstudio run --open`. | "While you sleep, your robot learns." |
