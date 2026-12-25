---
screen: /try
summary: Give a goal and a budget once. Watch the program search, stop it, let it go on, and read how it ended and what it cost.
note: Laptop · 5 min · a goal and a budget, given once
nav: 3 · Let the program try inside a budget
time: 5 minutes
needs: The local app, `numpy` and `mujoco`
evidence: `physics_rollout` (CPU simulation, one recorded grasp)
kind: tutorial
---
# Let the program try inside a budget

In the last tutorial you ran a search by hand. Here you hand the search over: you give a goal and a budget once, and a task runs inside that grant, says what it is doing, and names how it ended. This is the shape every piece of autonomous work in CyberStudio has.

What tries is CyberStudio's own search: a fixed rule in the cell of the goal, a random search on the grid. It is not a model and not an agent, and the page says so. An AI agent can start the same task with the same tools, which is the next tutorial.

Start the app if it is not running:

```bash
cyberstudio run --open       # then open http://127.0.0.1:8791/try
```

## Step 1 · Read what it would do

On `/try`, next to the 3D view, there is a card **Let a search try**. Before anything runs it says three things:

- **Goal:** the piece inside the 40 mm circle of the level in this cell, lifted and carried.
- **May change:** the grip only, and only where the wrist is at the release.
- **Starts from:** the person's grasp, copied as it is.

Above them one line names the target: the circle on the page, the circle of the level, and the grip the search starts from. That is the grip on show.

The card offers two ways to search:

| On the card | `mode` | What a candidate costs | It is kept when |
|---|---|---|---|
| **Solve my challenge** | `cell` | One simulation, in the cell of the goal | The piece ends closer to the centre in that cell, still lifted and carried |
| **Improve across the grid** | `grid` | 9 to 63 simulations, on the grid | It scores more points on the whole grid |

**Solve my challenge** may change one thing: the targets of the two wrist translations around the release. It offers one budget, 300, and never spends more than 288. **Improve across the grid** may change the grip from the first touch to the release, and offers 300, 600 or 1500.

Both measure the whole grid before and after, so the cost in other cells is always said. The page opens on **Solve my challenge**. This tutorial uses **Improve across the grid** first, with the circle of the level, and comes back to the other one in step 7.

The same plan over HTTP, for a script or an agent. Without `mode` it is `grid` for the circle of the level and `cell` for a smaller circle of your own:

```bash
curl -s 'http://127.0.0.1:8791/api/play/task/plan?c=pinch-2-1'
```

```json
{
  "challenge": "pinch-2-1",
  "ref": "pinch-2-1@f9ab64a791db",
  "may_change": "the policy only: one offset on the joint targets, held from the first touch to the release",
  "start": {"run": "reference", "what": "the person's grasp, copied as it is"},
  "mode": "grid",
  "searches": "the whole grid, 9 to 63 simulations for each candidate",
  "context_id": "c-cf130d174b987623",
  "offered": [{"rollouts": 300, "about_s": 14}, {"rollouts": 600, "about_s": 29}, {"rollouts": 1500, "about_s": 72}],
  "minimum": 200,
  "maximum": 3000,
  "who": "CyberStudio's own random search. A starting point, not a solver: it knows nothing about the hand."
}
```

The answer was shortened. Nothing has run yet. The times are an estimate from this machine. `context_id` is a short name for this goal: this version of the level, this cell, this circle, this way to search and this start. A request that carries it is refused when the goal changed in between, so a plan that is out of date never starts a task.

## Step 2 · Allow it, once

Pick **Improve across the grid**, a budget of 600, and press **Allow 600 simulations and start**. That one press is the grant. A second press, a refresh or a second tab does not start a second task: the request carries a key, and the same key returns the same task.

```bash
curl -s -X POST 'http://127.0.0.1:8791/api/play/task' \
  -H 'Content-Type: application/json' \
  -d '{"c": "pinch-2-1", "rollouts": 600, "key": "my-first-task-01"}'
```

The answer comes at once, with a task id such as `t-fcfbbdcd74` and the state `running`. Run the same line again and you get the same id back, marked `deduped`.

> [!NOTE]
> Every simulation counts against the budget: the first measurement of the version it starts from, each candidate, the checks of the goal, and the final check of the best candidate on the whole grid. A budget of 600 is the most it may simulate, not the number of candidates.

## Step 3 · Watch it, leave, come back

While it runs the card shows the task id, who started it, how many simulations are used, how many candidates were tried, and the last thing that happened. Refresh the page, or close it and open it again: the page finds the same task.

The task runs inside the CyberStudio program. Closing the page does not stop it. Stopping the program does, and the task can then go on from what was finished.

```bash
curl -s 'http://127.0.0.1:8791/api/play/task?id=t-fcfbbdcd74'      # one task by its id
curl -s 'http://127.0.0.1:8791/api/play/task?c=pinch-2-1'          # the last task of a challenge
```

## Step 4 · Read how it ended

On the laptop this was written on, the task ended by itself after 317 of the 600 simulations:

```text
The goal is met: the piece ends inside the 40 mm circle in cell pinch-2-1 (fingertip friction 0.4,
start 2), lifted and carried. It took 11 candidates and 317 of 600 simulations, the first
measurement and the checks included. The best version found scores 8 of 63 on the grid (it was 6)
and loses 2 cells it held before.
```

and the task says what the 317 were spent on:

```json
{
  "state": "completed",
  "exit": "goal_reached",
  "spent": {"rollouts": 317, "baseline": 63, "search": 189, "goal_checks": 2, "recheck": 63},
  "result": {"improved": true, "goal_met": true, "points_before": 6, "points_after": 8,
             "gained": [[0, 4], [1, 2], [1, 4], [2, 1]], "lost": [[0, 6], [1, 6]]}
}
```

Read the last line twice. The new grip gained four cells and **lost two it held before**. The card shows a table of both versions under the same conditions and a link, "See the 2 cells it lost". A total never hides a regression.

A task ends in one of six ways, and each is a different sentence:

| `exit` | State | Meaning |
|---|---|---|
| `goal_reached` | completed | A candidate meets the goal |
| `already_met` | completed | The version it started from already meets the goal. Nothing was searched |
| `candidates_tried` | no_improvement or completed | Every candidate that was allowed was tried |
| `budget_reached` | no_improvement or completed | The simulations of the grant are used up |
| `stopped` | stopped | A person stopped it, or the program that ran it stopped |
| `error` | error | The program failed. This is not a result of the hand |

A grasp that fails is a valid result. A task that fails is something else, and the page keeps the two apart.

![The task card on the first screen after a task ended: the goal is met, a table of the cell and the whole grid before and after, and the buttons Watch the new grip, Keep the new version and Try again](/docs/readme/try-task.jpg)

## Step 5 · Keep it, or go back

Nothing was overwritten. The task never keeps a version by itself: that is yours to decide.

- **Watch the new grip** plays it on the same screen, as a run that was computed on this machine.
- **Keep the new version** makes it the version of this challenge: a task that names no grip starts from it, and the page shows it as a grip to watch. It is offered only when the new version is better.
- **Go back one version** undoes that. The one before was not deleted.
- **Try again** offers a new grant.

```bash
curl -s -X POST 'http://127.0.0.1:8791/api/play/keep' -H 'Content-Type: application/json' \
  -d '{"c": "pinch-2-1", "run": "ddb0ebd85aef"}'
curl -s -X POST 'http://127.0.0.1:8791/api/play/undo' -H 'Content-Type: application/json' \
  -d '{"c": "pinch-2-1"}'
```

A grip that was found here exists on this machine only. If you copy a link to it, the page says that the link opens on this machine only.

## Step 6 · Stop one, and let it go on

Start another task and press **Stop** while it runs. It finishes the simulation it is in, checks the best candidate it has, and stops. The card says how many simulations of the grant are left, and offers **Go on with the N left**.

```bash
curl -s -X POST 'http://127.0.0.1:8791/api/play/task/stop'   -H 'Content-Type: application/json' -d '{"id": "t-..."}'
curl -s -X POST 'http://127.0.0.1:8791/api/play/task/resume' -H 'Content-Type: application/json' -d '{"id": "t-..."}'
```

Going on is the same task inside the same grant. What was spent before still counts, and stopping and going on gives the result an unbroken run would have given.

## Step 7 · Solve a circle of your own

Watch Grip 2 and make the circle stricter until it fails: at 10 mm the piece rests 12.0 mm from the centre. No recorded grip passes now, and the main button under the verdict changes to **Let a search try: allow 300 simulations**. One press is the grant. It starts **Solve my challenge** on this cell, under your 10 mm circle, from the grip on show.

With Grip 1 on show the button first reads **Go back to Grip 2: it only misses the circle**. Grip 1 does not lift the piece high enough, and this search may only shift the wrist at the release, so it starts from the grip it can help.

```bash
curl -s -X POST 'http://127.0.0.1:8791/api/play/task' \
  -H 'Content-Type: application/json' \
  -d '{"c": "pinch-2-1", "rollouts": 300, "mode": "cell", "circle_mm": 10, "start_run": "random-search"}'
```

On the laptop this was written on it ended after 140 of the 300 simulations:

```text
The goal is met: the piece ends inside the 10 mm circle in cell pinch-2-1 (fingertip friction 0.4,
start 2), lifted and carried. It took 12 candidates and 140 of 300 simulations, the first
measurement and the checks included. In the cell of the goal the best version found passes every
check. The one it started from failed the check "In the circle": ends 12.044 mm from the centre
(circle 10 mm). On the whole grid it scores 17 of 63 (it was 17).
```

The 140 are 63 for the first measurement of the grid, 2 for this cell at full precision (the version it started from, and the one that passed, measured again), 12 candidates, and 63 for the final check. Under the sentence the card says **Best landing 9.96 mm · Target 10 mm · it started at 12.04 mm**, that the result was measured twice and the two measurements agree, and lists each round with what it was decided from.

The main button now reads **Watch the grip the search found**. Watched from the same start and under the same rules, it passes.

![The first screen after a search met a 10 mm circle: the main button reads Watch the grip the search found, and the card names the target, 10 mm against the 40 mm of the level, from Grip 2, with what it cost on the whole grid](/docs/readme/try-search.jpg)

Three things to know about this way to search:

- It is cheap because a candidate costs one simulation and there are at most 160 of them, in 4 rounds of 40. The smallest budget is 168, and it never spends more than 288. The whole grid is still measured before and after, 63 simulations each.
- It changes little, so it costs little elsewhere: in this run the grid score stayed at 17 of 63 and no cell was lost. It also cannot repair a grip that fails before the release. A task started from Grip 1 stops after 64 simulations and says that nothing was searched.
- The verdict is read from the measured numbers, never from rounded ones: a piece that ends 12.04 mm from the centre fails a 12 mm circle. The version that passes is measured a second time. When the two measurements disagree the result is called inconclusive and cannot be kept.
- A smaller circle can need more than one task. At 5 mm from Grip 2, the four rounds ended 5.98 mm from the centre: closer, and still outside. The card says how near it got and which check still fails, and the main button offers another search that goes on from the grip it found.

On the public copy nothing can be simulated. There the same button reads **Continue on my computer** and shows how to install the app and the address that opens this cell, this grip and this circle on it.

## The same task, three ways

| From | How |
|---|---|
| The page | The card on `/try`, or the chat of the workspace with a challenge carried in: "Improve it", then a budget |
| HTTP | `POST /api/play/task`, `GET /api/play/task`, `/task/stop`, `/task/resume` |
| An agent | The MCP tools [`start_physics_task`](../reference/mcp.md#start_physics_task), [`get_physics_task`](../reference/mcp.md#get_physics_task), [`stop_physics_task`](../reference/mcp.md#stop_physics_task) |

One task runs at a time on a machine. The same goal asked twice gets the task that is running. Another goal is answered with the id of the running task and starts nothing: another challenge, or the same one with another circle, another start or the other way to search.

## What this showed, and what it did not

It showed one grant, a task that ran inside it, a stop, a resume, and an ending that names its reason and its cost. The score is one run of a random search in a CPU simulation on one laptop. It gained one cell of 63 as its goal and lost two others, which is why the page shows both. Nothing here is a learned skill yet, and the same test on a real hand is the step that follows.

Next: [Connect an AI agent](connect-agent.md) and let it start the same task.
