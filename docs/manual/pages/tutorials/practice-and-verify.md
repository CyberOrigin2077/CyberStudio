---
screen: /workspace
summary: Practice the 12-stage chain, re-run its certificate, and put the result on a board that the environment scores.
note: Laptop · 5 min · a certificate anyone can re-run
nav: 5 · Practice, verify, enter the arena
time: 5 minutes
needs: CyberStudio installed. No physics packages
evidence: `surrogate` (a practice model, no physics)
kind: tutorial
---
# Practice, verify, enter the arena

This tutorial follows one number from the moment it is made to the moment a stranger can check it. It runs on the practice model, so it takes seconds and needs nothing but Python. The point is the chain of custody, not the number.

## Step 1 · Practice with a fixed seed

```bash
cyberstudio practice --seed 42
```

```text
Evidence: surrogate · Parametric stand-in for practice. No physics. Numbers are synthetic.
Full run, 12 stages, no reset (20,880 practice trials):
  R1 Original starts: 1/256 (0.4%)
  R2 Actual hand-offs: 28/256 (10.9%)
  R3 Hand-offs + realigned motion: 228/256 (89.1%)
  R4 More training: 232/256 (90.6%)
  Randomized start: 218/256 (85.2%)
Where it broke: Each policy passes on its own (100.0-100.0%), but `assemble-tree` drops from 100.0%
to 7.5% once it starts from what `glue-base` leaves behind.
```

The four rounds tell one story. Each of the seven policies passes on its own. Run back to back they fail, because a policy starts from whatever the previous one left behind, not from its demonstration. Training from the real hand-offs, with the reference motion realigned to them, repairs the chain on the same budget.

| Round | What changes |
|---|---|
| R1 · Original starts | Train each policy from its demonstration start, then run all 12 stages back to back |
| R2 · Actual hand-offs | Train from the states the previous policy really leaves behind |
| R3 · Hand-offs and realigned motion | Also realign the reference motion to those states |
| R4 · More training | Followed by a re-test from a randomized start |

## Step 2 · Read what was written

The practice wrote into the body's folder:

```text
~/.cyberstudio/workspaces/adam/
├── MEMORY.md                  the diagnosis, added to the practice log
└── skills/assembling-christmas/
    ├── chain_report.json      per-round results and the hand-off diagnosis
    └── eval_cert.json         the practice certificate
```

Open `MEMORY.md`. The diagnosis is there in plain words, so the next practice, and the next agent, start from it.

## Step 3 · Verify the certificate

```bash
cyberstudio verify ~/.cyberstudio/workspaces/adam/skills/assembling-christmas/eval_cert.json
```

```json
{
  "ok": true,
  "skill_id": "assembling-christmas",
  "seed": 42,
  "final_success_rate_pct": 90.6,
  "same_code_and_hub": true,
  "evidence": "surrogate",
  "skill_author_checked": true,
  "agent": {"via": "cli", "client": "cyberstudio-cli", "declared": true},
  "agent_checked": false
}
```

The answer was shortened. `verify` repeated the practice from the seed and the settings on the certificate and got the same result hash. Two lines deserve a look:

- `skill_author_checked: true`. The author and version of the skill come from the skill package, and `verify` compared them.
- `agent_checked: false`. The agent that directed the run is what the client declared. It is not checked, and it is left out of the result hash, so the same seed gives the same result whoever runs it.

Now edit a number in `eval_cert.json` and run `verify` again. It fails, and says which number does not match.

## Step 4 · Enter the arena

```bash
cyberstudio arena rules            # the units, the seven rules and the known limits
cyberstudio arena submit --unit chain --author "Ada"
```

The command prints where the entry landed, and writes the entry as a file under `~/.cyberstudio/arena/s0/entries/`. This is that file, without the settings:

```json
{
  "schema": "cyberstudio.arena-entry/v1",
  "season": "s0",
  "unit": "chain",
  "evidence": "surrogate",
  "evidence_meaning": "Parametric stand-in for practice. No physics. Numbers are synthetic.",
  "author": {"name": "Ada", "declared": true},
  "agent": {"via": "cli", "client": "cyberstudio-cli", "client_version": "0.4.0", "model": "", "declared": true},
  "entry_id": "30d37a8c1dc7380d",
  "score": {
    "success_rate_pct": 83.6, "successes": 428, "trials": 512, "noise_pp": 3.2,
    "start": "randomized start, no reset",
    "fixed_start": {"success_rate_pct": 93.0, "successes": 476, "trials": 512},
    "top_break_stage": "grab-gun",
    "rerun": true
  }
}
```

Notice what you did not submit: a score. You entered the settings the body last practiced, and the environment scored them. The 83.6% is not the 90.6% of the practice, because the arena ranks the chain on randomized starts. The author is `declared`: the name is what you typed, and nobody checked it.

```bash
cyberstudio arena board
```

```text
  chain
    1.  86.1% ±3.0   441/512   8ee256d31d79e18e  CyberOrigin / model not declared  baseline
    2.  83.6% ±3.2   428/512   1673c7d7c6def023  CyberOrigin / model not declared  baseline  tied with the leader
    3.  83.6% ±3.2   428/512   30d37a8c1dc7380d  Ada / model not declared  tied with the leader
    4.  81.4% ±3.4   417/512   19e66da64f1cad34  CyberOrigin / model not declared  baseline
    5.   0.0% ±0.3     0/512   9fc28ce75e885e76  CyberOrigin / model not declared  baseline
```

A gap smaller than the sampling noise is a tie, and the board says so. Enter the same settings a second time and the arena refuses:

```text
cyberstudio: These settings are already on the board as entry 30d37a8c1dc7380d by Ada. An entry is listed once.
```

## What you should have seen

- A report that names its evidence level before its numbers.
- A certificate that repeats, and fails when edited.
- A board where the environment scores and a tie is called a tie.

## What this showed, and what it did not

It showed the mechanics: seed, certificate, re-run, a board scored by the environment. It showed nothing about physics. Season 0 runs on the practice model, its best settings are published in each skill package, and it carries no ranking weight. The physics board of the arena is empty.

Next: [Read the hand attributes](attributes.md). The rules in full are under [Arena](../modules/arena.md).
