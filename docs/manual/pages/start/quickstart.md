---
summary: Make a body, open the screens, practice once, read the report. Five minutes, no GPU.
note: A body, the screens, one practice · 5 min
time: 5 minutes
needs: CyberStudio installed
evidence: `surrogate` (a practice model, no physics)
---
# Quick start

## Step 1 · Make a body

A body is two simulated CyberDex hands and a folder of files. An agent, the command line and the page all work on the same one.

```bash
cyberstudio init
```

```text
Body 'Adam' is ready: two Virtual CyberDex v1 hands, 23-DoF each, in simulation.
  Workspace : ~/.cyberstudio/workspaces/adam
  Files     : BODY.yaml, MEMORY.md, skills/assembling-christmas/SKILL.md

Add this MCP server to your agent:
{
  "mcpServers": {
    "cyberstudio": { "command": "...", "args": ["mcp"] }
  }
}
```

The block at the end is the entry an AI app needs. You do not have to copy it by hand: [`cyberstudio connect`](../tutorials/connect-agent.md) writes it for you.

## Step 2 · Open the screens

```bash
cyberstudio run --open
```

The app answers at `http://127.0.0.1:8791`. It opens on the Pipeline screen: five modules, one loop, and the state of the one run so far.

| Address | What is there |
|---|---|
| `/` | The pipeline, and from it every screen of the flow |
| `/try` | The first screen: one hand, one piece, one circle |
| `/play` | The physics level |
| `/attributes` | The matrix of ways to take an object |
| `/workspace` | The bench: two hands in 3D, the 12 stages, chat, practice and its report |

Leave it running and use a second terminal for the next steps. The app is local: it listens on `127.0.0.1` only.

## Step 3 · Practice once

```bash
cyberstudio practice --seed 42
```

Two hands turn a sealed carton into a standing Christmas tree in 12 stages without a reset. Practice trains it in four rounds and prints a report:

```text
[Adam · CyberStudio Morning Report]
Body: Virtual 2 x CyberDex v1 (23-DoF per hand), in simulation
Skill: Assembling Christmas (12 stages, no reset) (`assembling-christmas`)
Evidence: surrogate · Parametric stand-in for practice. No physics. Numbers are synthetic.
Full run, 12 stages, no reset (20,880 practice trials):
  R1 Original starts: 1/256 (0.4%)
  R2 Actual hand-offs: 28/256 (10.9%)
  R3 Hand-offs + realigned motion: 228/256 (89.1%)
  R4 More training: 232/256 (90.6%)
  Randomized start: 218/256 (85.2%)
Where it broke: Each policy passes on its own (100.0-100.0%), but `assemble-tree` drops from 100.0% to 7.5%
once it starts from what `glue-base` leaves behind. Training from actual hand-offs with a realigned
reference lifts the full chain from 0.4% to 89.1% on the same budget.
Gate: PASS · surrogate gate (practice model only; not evidence for physics or real hardware)
```

Read the third line before any number: **Evidence: surrogate**. The practice model has no physics, and its rates are synthetic. It is there so that the loop of practice, diagnosis, memory and report can be exercised in seconds. The same seed prints the same report.

## Step 4 · Read what it left behind

```bash
cyberstudio report           # the latest report again, as text
cyberstudio skill list       # the nine skill packages, with the evidence each can back
```

The practice also wrote a certificate, `eval_cert.json`, into the body's folder. Anyone can run it again:

```bash
cyberstudio verify ~/.cyberstudio/workspaces/adam/skills/assembling-christmas/eval_cert.json
```

`verify` repeats the practice from the seed and the settings on the certificate and fails if the result differs, or if a number printed on the certificate was edited.

## What you have now

- A body, in a folder you can read.
- The local app with every screen.
- One practice run, its report and a certificate that can be re-run.

## What this showed, and what it did not

It showed that the package runs on your machine and that a practice run repeats from its certificate. It did not show any physics: nothing in this page touched a contact simulation. For that, go on to [Score a policy of your own](../tutorials/first-policy.md).

Next: [Concepts](concepts.md), or straight to the [tutorials](../tutorials/index.md).
