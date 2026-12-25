# Surfaces: where a visitor meets CyberStudio, and what each place can do

This page is an audit, written with the first screen (`/try`). For every place a person can meet CyberStudio it says what can be seen there, what can be changed, what is computed, what can be handed on, and how it leads to a real hand. Where something is missing, the page says so.

Everything on these screens runs in simulation today. The flow is built to end on a real hand, and that step is not built yet.

## The places

| Place | Built from | What a visitor can see | What can be changed | What is computed | What can be handed on | Real hardware |
|---|---|---|---|---|---|---|
| The CyberOrigin website | Another repository. Nothing here writes to it | Not part of this audit | Not part of this audit | Not part of this audit | Not part of this audit | None |
| The static copy, `https://cyberorigin2077.github.io/CyberStudio/` | [`CyberAgent/packaging/pages.py`](../CyberAgent/packaging/pages.py), published by [`.github/workflows/pages.yml`](../.github/workflows/pages.yml) on a push to `main` that touches `CyberAgent/**` | Every screen of the flow, the first screen `/try/`, the level `/play/`, with the rollouts and the matrix that were made on the machine that built them | On `/try/`: which of the two recorded grips plays, and the size of the target circle. The last state is kept in the browser and nowhere else | The object scenes step in the browser. The level and the hand attributes are not simulated: the copy has no program behind it | A link to a challenge with the grip and the circle on show, `/try/?c=<reference>&run=<run>&circle=<mm>&from=link`. It opens in any browser | None |
| The local app, `cyberstudio run` | [`CyberAgent/cyberstudio/server.py`](../CyberAgent/cyberstudio/server.py), the same screen files | The same screens, and the ones that write to disk: the workspace, the arena, the teacher replay | The same on `/try`. On `/play`: the policy. On `/attributes`: which cell runs again. In the workspace: the body and its practice | With numpy and mujoco installed: a grip run again on `/try`, a policy scored or searched on `/play`, a cell of the matrix. Without them the screens replay what ships and say what to install | A link to the same challenge on the public copy when that copy holds the same version, and otherwise a link that opens on the same machine only, which the page says. A certificate of a scored policy, which `cyberstudio verify` plays again. A challenge package of one result, checked the same way on another machine. A clip of one rollout | "Export real-robot test package" (`export_real_eval`) writes a file to a folder of this machine. A lab is not connected yet, so nothing is sent |
| The command line and MCP | [`CyberAgent/cyberstudio/cli.py`](../CyberAgent/cyberstudio/cli.py), [`mcp_server.py`](../CyberAgent/cyberstudio/mcp_server.py) | The same data as text or JSON | The same as the local app | The same as the local app | The same files | The same local file, nothing more |

The first screen was added without moving anything: the Pipeline stays at `/`, and `/try` is one link away from it in both directions.

## The first screen

`/try` shows one hand, one piece and one circle, and asks one question: can you get this piece inside the circle?

![The first screen: the first grip fails, the other passes, then the circle is made stricter and the same run fails while the hand stays still](readme/try.gif)

A visitor does three different things there, and the page names each one.

| What the visitor does | What happens | What the page says | Where it works |
|---|---|---|---|
| Watches a grip, or switches to the other one | A rollout that was made with the level is replayed. Nothing is computed | `RECORDED SIMULATION`. The list of changes says "The hand moved" | Everywhere |
| Changes the target circle | The same rollout is judged again from the numbers that were measured in it. The hand, the piece and the clock stay where they are, and nothing is asked of any server | "Only the standard changed. The hand did not move." The verdict of the level stays on the page beside your own | Everywhere |
| Runs the grip again | The same policy is simulated now, on the machine that runs the app. The page then says whether every measured number matches the recording | `SIMULATED JUST NOW · THIS MACHINE` | The local app with numpy and mujoco |

The verdict is held back until the run was watched to its end, or skipped to its end. The circle cannot be changed before that.

A circle of your own changes no score. The level judges with its own 40 mm circle, and that verdict is shown next to yours for as long as the two differ. One click puts the circle of the level back.

On a phone the hand comes first, the verdict follows it, and the next step stays within reach at the bottom of the window:

![The first screen on a phone: watching the first grip, the other grip passing, and the same run failing a 10 mm circle of your own](readme/try-phone.jpg)

## Where a run fails, and two grips side by side

When a run fails, the page marks the moment on the track with a red tick and says what happened there in one sentence, for example at which second the recording has the piece 14 mm up while this run does not. "Show that moment" stops the clock on that step. A check that keeps one largest value and no value per step has no moment to mark, and the page says so.

Under that sentence the page keeps three things apart, and the same explanation is given by `cyberstudio play explain`, `GET /api/play/explain` and the MCP tool `explain_physics_run` ([`cyberstudio/play/explain.py`](../CyberAgent/cyberstudio/play/explain.py)).

| Part | What it holds | How it is marked |
|---|---|---|
| Measured in this run | What the rollout recorded, each with the field it comes from. A fact that has a step offers "Show that moment" | Plain text |
| A possible cause | Why the check may fail, with the fields it rests on. Nothing in a rollout measures why | The chip `A GUESS · NOT MEASURED` |
| Not available | What a rollout does not sample: how fast the piece slides on the pads, how close each contact is to sliding, the turn of the piece step by step, the torque at the joints | Listed by name and never filled in |

An address can stand on a moment: `&at=<step>` plays the run to its end and stops the clock on that step.

![The first screen after the first grip failed: a possible cause marked as a guess, the three checks with what was measured, the list of what was measured in this run, and the list of what a run does not sample](readme/try-explain.jpg)

After both grips were watched to the end, "Compare both grips" puts them side by side: for each of the three checks, what each grip measured and what it is held against, and the verdict of each under the circle in force. While the comparison is on, the picture draws the piece under the other grip as an outline at the same moment of the same clock. Without a comparison no outline is drawn.

![The first screen on a desktop: both grips side by side with what each one measured, the outline of the piece under the other grip in the picture, and the link to hand on](readme/try-compare.jpg)

## One next step

After every result the page offers one next step, and the main button is that step. [`assets/challenge.js`](../CyberAgent/cyberstudio/web/assets/challenge.js) chooses it from what just happened.

| What just happened | What the page says | The one step on offer |
|---|---|---|
| The grip fails, and there is another one | Next: the same task, from the same start, with another grip | Try another grip |
| The grip passes where the last one failed | Better. One cell of the level passes. That is not the skill | Make the circle stricter |
| The grip fails where the last one passed | Worse | Go back to the grip that passed |
| Both grips fail under a circle of your own | No improvement | Reset to the circle of the level |
| The run fails only under your circle, and the level still passes it | It is not a failure of the level | Try the other grip under this circle, or copy a link when no recorded grip passes |
| The circle cannot get smaller | The same, and: hand it on | Copy a link to this challenge |
| A recording did not arrive | That is not a failure of the hand: there is nothing to judge | Ask for it again |

A recording that is missing is never shown as a failure, and one cell that passes is never called a skill.

## Handing it on

"Copy challenge link" makes an address that holds the cell, the grip and the circle: `/try?c=<reference>&run=<run>&circle=<mm>&from=link`. Whoever opens it sees the same run under the same circle, with a line that says it was sent.

What that person changes is their own. The page then says "Yours now", and its address keeps both states: the one on show, and the one that was sent (`&sent=<run>~<mm>`). A refresh keeps both, and one click goes back to what was sent. The link that was sent is never changed by anyone who opens it.

![A copied link opened in another browser: the page says that it was sent, the visitor resets the circle and the page says that it is theirs now, and one click goes back to what was sent](readme/try-relay.gif)

- The static copy hands out its own address.
- The local app asks the public copy whether it holds this version of the challenge. When it does, the link opens there, for anyone. When it does not, or cannot be asked, the page says that the link opens on this machine only and that there is no link to hand to another person yet.
- Where the browser does not allow copying, the link is selected so that it can be copied by hand.

## Coming back

The page keeps the last state in this browser: which challenge, which grip, which circle, and whether its verdict was seen. `/try` with no reference opens that state again and offers "Continue" and "Start over". It is kept in this browser only. There is no account, and nothing follows a person to another device: to go on somewhere else, copy the link and open it there. A state kept from another version of the level is not carried over, and the page says why.

## To the level, to the workspace, and back

| From | To | What goes along | What comes back |
|---|---|---|---|
| `/try` | `/play?c=<reference>&run=<run>&circle=<mm>` | The cell and the grip. The circle rides in the address, and Play says that it judges with the circle of the level | "Open it on the first screen" under the grid, with the same cell, grip and circle |
| `/play` | another cell of the grid | Nothing: the address drops the reference when the cell is no challenge of its own | Picking the cell again restores it |
| `/try` or `/play` | `/workspace?c=<reference>&run=<run>&circle=<mm>`, local app only | The challenge is shown above the chat as what it is, with both ways back | The same address fields |

The workspace drives another task, Assembling Christmas, and it never starts that task in place of the challenge. With a challenge carried in, its chat does seven things on it, listed below. A reference it cannot open is refused there with the same reasons as on the first screen.

## Letting the program try

The local app can try to do better on a challenge by itself. It is a search of this program, not a model: a fixed rule in the cell of the goal, a random search on the grid. No agent decides anything in it, and the page says so. On `/try` it is one card under the circle, shown only where the copy can simulate. The static copy cannot simulate: there the main button reads "Continue on my computer" and shows how to install the app and the address that opens the same cell, grip and circle on it.

**One grant, given once.** The card names its target in one line (the circle on the page, the circle of the level, the grip) and three things before anything runs: the goal (this piece inside this circle, in this cell), what may change (the grip only), and where it starts from (the grip on show). The visitor picks a budget and presses one button. Nothing starts before that, and a second press, a refresh or a second tab does not start a second task.

**Two ways to search.** "Solve my challenge" works in the cell of the goal and may change one thing: the targets of the two wrist translations, from 8 control steps before the release to 4 after it. It tries each wrist axis in turn, then points around the best version, in at most 4 rounds of at most 40 candidates, one simulation each. Each round is decided from what the one before measured. The verdict is read from the measured numbers at full precision, never from a rounded one, and the first version that passes ends the search and is measured a second time. When the two measurements disagree the result is called inconclusive and cannot be kept. It never spends more than 288 simulations, so the card offers one budget, 300. "Improve across the grid" scores every candidate on the grid and offers 300, 600 or 1500. The page opens on the first. Both measure the whole grid before and after. A request without a word about it searches the cell when the circle is a visitor's own, and the grid when it is the circle of the level.

**At the moment of failure.** When no recorded grip passes the circle on the page, the main button no longer hands the challenge on: it reads "Let a search try: allow 300 simulations", and one press is the grant. While the search runs it reads "View progress" and the card shows the best landing so far against the target. When a grip was found it reads "Watch the grip the search found". When that grip is closer and still outside the circle, it offers another search that goes on from it. A grip that fails before the release is not something this search may repair, so there the button first reads "Go back to Grip 2: it only misses the circle", and a task started from such a grip all the same stops after the first measurement and says why. The search is this program's own, and no button calls it an agent.

![The first screen after a search met a 10 mm circle: the main button reads Watch the grip the search found, and the card names the target, 10 mm against the 40 mm of the level, from Grip 2, with what it cost on the whole grid](readme/try-search.jpg)

**One goal, one name.** A plan carries `context_id`, a short name for the level version, the cell, the circle, the way to search and the start. The page sends it with the grant, and a grant made from a plan that no longer holds is refused. The same goal asked twice while a task runs gets that task. Another goal is refused until it ends.

**What the budget pays for.** Every simulation counts: the first measurement of the starting version, each candidate, the checks of the goal, and the final check of the best candidate on the whole grid. The card shows how many are spent and on what.

**How it ends.** A task names its own ending, and the card shows it in words.

| Ending | When | The card says |
|---|---|---|
| `goal_reached` | A candidate gets the piece inside the circle in this cell | Done, with the two versions side by side |
| `already_met` | The starting version already meets the goal | Done. Nothing was searched |
| `candidates_tried`, `budget_reached` | The grant is used up without meeting the goal | No improvement, or the best one found, with what it cost |
| `stopped` | A person stopped it, or the program that ran it stopped | Stopped, with what was finished. It can go on inside the same grant |
| `error` | The program failed | Did not finish. That is not a result of the hand |

A result is two versions under the same conditions: the points before and after on the whole grid, the cells that were gained, and the cells that were lost, which the card shows on request and never hides in a total. The card also names the first check that still fails. Three steps follow, in the same words everywhere:

- "Keep the new version" makes the found grip the version of this challenge: a task that names no grip starts from it, and the page shows it as a grip to watch. It is offered only when the found grip is better.
- "Go back one version" undoes that. The version before was not deleted.
- "Try again" offers a new grant.

A version that is no better is never kept in place of the one before: the page does not offer it, and the server refuses it for a page, for the chat and for an agent alike. A grip found here is on this machine only, and its link says so. A link with `&task=<id>` opens the same trial again: the same challenge, the card of that task, and the grip it found.

**While it runs.** The card shows the task id, who started it, the simulations spent of the budget, and the last thing that happened. Stop finishes the simulation in progress, checks the best candidate, and stops. The task runs inside the CyberStudio program: closing the page does not stop it, and opening the page again finds it. Stopping the program stops the task, and it can then go on from what was finished.

![The task card on the first screen after a task ended: the cell, the first check that fails and the whole grid before and after, and the buttons Watch the new grip, Keep the new version and Try again](readme/try-task.jpg)

The code is [`cyberstudio/play/task.py`](../CyberAgent/cyberstudio/play/task.py) (the task), [`cyberstudio/play/attempts.py`](../CyberAgent/cyberstudio/play/attempts.py) (the runs of one challenge and which one is kept). Over HTTP: `GET /api/play/task/plan`, `GET /api/play/task`, `POST /api/play/task`, `/task/stop`, `/task/resume`, `POST /api/play/keep`, `/api/play/undo`, `GET /api/play/attempts`. The same task is four MCP tools: `start_physics_task`, `get_physics_task`, `stop_physics_task`, and `keep_physics_version` for the decision afterwards. An agent that starts one is told that the budget is the person's to give.

## Your own agent, and whether it can act

Under the card, "Or let your own AI app try" checks one client from end to end, Claude Code, and shows five separate steps. Each step that fails names one thing to do.

| Step | What it means | When it fails |
|---|---|---|
| Installed | The `claude` command is on this machine | Install it |
| Configured | Its settings hold an entry for this copy | `cyberstudio connect claude-code` |
| Starts | That entry starts a server that answers and lists its tools | The page shows what the server said |
| Connected | Claude Code said hello to this copy, with this version | Open a new session, or run `claude mcp list` |
| Can execute | It called a tool of this copy and got an answer | Ask it for one thing; the page gives the sentence |

Only at the last step does the page say that the app can start the task, and give a sentence to say to it. A task it starts shows in the same card, with the name of the app that started it. Connected is not a result: a task says how it ended itself. `cyberstudio connect claude-code --check` prints the same steps, and `GET /api/connect/check` answers them. Other clients are read from their settings only, and the page says that they were not checked from end to end.

## Your own Codex decides the rounds

Where Codex is installed and logged in on the same machine, the card has one more button under the search of CyberStudio: "Let my Codex decide the rounds". The program starts a session of Codex for that one task, and Codex chooses each round from what the round before measured. CyberStudio still runs every simulation and makes every verdict. What the model says about the goal is a proposal: whether the goal is met is measured.

The first press opens what is being allowed, in the card: who decides (Codex, its version, the model, the kind of account and the plan), from which browser and page, what it may do, how much, what is sent, and what it cannot do. "Only this time" or "This scope for 7 days", then "Allow and start this one". Cancel sends nothing. With the scope allowed, the next start is one press. "Take it back" closes the grant and stops its task.

| What | The limit |
|---|---|
| A task | One cell, the wrist at the release, 300 simulations, 6 model requests, 600 seconds, one task at a time |
| A day | 900 simulations and 18 model requests. A task takes its whole amount out of the day when it starts and gives back what it did not use |
| The session | Started for the task from a fixed list of arguments, in an empty folder: read-only, no network, no tools, no MCP servers, no project instructions, not kept. Checked on what Codex itself reports before it is used |
| What is sent | Before each round, the numbers the task measured, to the provider of Codex, on the person's plan |
| What a page can send | For how long, and the challenge, the circle and the grip. No prompt, no command, no path. A request with any other field is refused |

A decision that is not in the form gets one correction, and both requests count. After that, or when Codex asks for a tool, does not answer, or says the goal needs a change outside the scope, the task pauses and says why. It never goes on with another search by itself: the search of CyberStudio is a new task, started by hand. A task that Codex decided does not go on after a stop.

What is not there yet: the grant is kept in a file of this installation and not in the credential store of the system; the adapter was run against Codex 0.146.0 on macOS only, and another version is not started; the skills installed in Codex cannot be run by the session, but whether their names are left out of what the model reads cannot be checked from outside. Starting a task on this machine from a page hosted elsewhere is not built.

The code is [`cyberstudio/agent_bridge/`](../CyberAgent/cyberstudio/agent_bridge): `adapters/codex.py` (the session), `controller.py` (the decisions of one task), `grants.py` and `store.py` (what was allowed and what is left), `web.py` (what a page may ask), `probe.py`. Over HTTP: `GET /api/agent/targets`, `POST /api/agent/grant`, `/api/agent/revoke`, and `POST /api/play/task` with `controller: codex`. The tests use a stand-in for the command line ([`tests/fake_codex`](../CyberAgent/tests/fake_codex/codex)) and ask no model.

## Seven things the chat does on a challenge

With a challenge carried into the workspace, the chat reads a message with a short fixed vocabulary and does one of seven things: reproduce, explain, improve, compare, keep, undo, stop. The seven buttons above the chat name their intent and go through the same reader, so a button and a typed sentence end in the same place ([`cyberstudio/intent.py`](../CyberAgent/cyberstudio/intent.py)).

- "Improve" does not start anything. It answers with the goal, what may change and the budgets, and the task starts when a budget is pressed.
- The grip and the circle that came with the challenge go into that plan: the task aims at the circle that was on show and starts from the grip that was on show. A circle said in the message wins over the one that came along. With neither, it is the version kept and the circle of the level.
- When a task ends, the comparison comes back in the same conversation: both versions on the grid, and the same three steps as on the first screen (keep the new version, go back one version, try again), with a link that opens the same trial there. "Keep" is offered only when the new version is better.
- A task the copy does not have is refused by name. "Learn pen spinning" does not start Assembling Christmas, and it does not start the challenge.
- What a message says not to do is taken out first. "Don't submit to the real robot" writes no ticket.
- A message that is not in English is refused, because a word the reader cannot read must not start a task.
- The chat cannot take a demonstration. A message that mentions a glove demo is told that the word changed no number.

## A package to hand on

A link opens a run that ships with a copy. A run that was made on one machine needs more, so the local app exports it as a challenge package: one `.challenge.zip` with five JSON documents (the conditions, the policy as data, the score on the whole grid, the explanation, and a manifest with the software it was made with and the hash of every file). It holds no code.

On `/try` the card that hands a challenge on has two more buttons. "Export a challenge package" saves the file through the browser, and the page says that it was saved on this machine and that nothing was sent. "Check a package" reads a file someone handed over. It is read first and nothing runs. Playing it again here costs 63 simulations and starts only when asked.

| The check says | When |
|---|---|
| `reproduced` | Played again here, the verdict and the numbers match what the package states. A run that fails is a result too: it fails here the same way |
| `differs` | The numbers do not match. The answer says whether the software differs on the two sides, and with another MuJoCo release it names both and the command that installs the one the package was made with |
| `not_checked` | The package is whole and nothing was played: it was not asked, `numpy` and `mujoco` are missing, or the MuJoCo release on this machine did not play the level. The answer then gives the command that installs the release the package was made with |
| `refused` | Not a package, a file missing or added, a document edited, a policy written as code, another version of the level, or conditions that are not those of the challenge |

![The card that hands a challenge on: a package was read and played again here, it is reproduced, and four steps of the check are listed](readme/try-package.jpg)

**What was checked.** Two packages of `pinch-2-1`, one that fails and one that passes, were made in one Python environment (Python 3.12) and checked in a fresh clone installed into another (Python 3.14), and then the other way round. With the same MuJoCo release on both sides all four are `reproduced`, with the same numbers. With MuJoCo 4.0.0 on the checking side neither reproduces: the grip that passes ends outside the circle there, the answer is `differs`, and it names the two releases and the command that installs the one the package was made with. With MuJoCo 3.3.7 the model of the level is not read, and the answer is `not_checked` with the same command. So a package is checked like with like: on the release it names. All of this ran on one Apple-silicon laptop. A second machine, Linux and Windows were not tried.

Nothing in a package is ever executed. The static copy has no program behind it, so it does not show these buttons. The code is [`cyberstudio/play/pack.py`](../CyberAgent/cyberstudio/play/pack.py). The same package is written by `cyberstudio play pack` and checked by `cyberstudio verify <file>`, over HTTP by `POST /api/play/pack` and `/api/play/pack/check`, and by the MCP tools `pack_physics_challenge` and `check_physics_challenge`.

## One set of words

What a result rests on, and what a button does, are named once in [`cyberstudio/vocab.py`](../CyberAgent/cyberstudio/vocab.py). The pages load the same words from `assets/vocab.js`, which is written from that file, and a test fails when the two differ.

| Shown as | Meaning |
|---|---|
| `KEYFRAME PREVIEW` | A motion shown pose by pose. No physics |
| `PRACTICE MODEL` | A simplified model for practice. No physics, and the numbers are synthetic |
| `RECORDED SIMULATION` | A physics simulation that was run earlier and is replayed. Nothing is computed now |
| `SIMULATED JUST NOW` | A physics simulation run now, on this machine |
| `MEASURED ON A REAL HAND` | Measured on a physical hand. The flow is built to reach it, and no result has it yet |

The verbs are replay, simulate, judge again, search, keep the new version, go back one version, try again, export, check and copy link. A file written on this machine is exported. Nothing in this version sends a result anywhere, so the entry that prepares a test on a physical hand is "Export real-robot test package": it writes a file into the folder of the body, and the page says that nothing was sent.

## Without 3D, on a slow device, from the keyboard

- **No 3D.** A browser that cannot draw in 3D gets pictures of the same recorded run, taken at fixed moments of the clock by [`tools/play/frames.js`](../CyberAgent/tools/play/frames.js). The page says how many pictures there are and that they show the circle of the level. The verdict, the three checks and the comparison are the same, because they are read from the numbers of the run and not from the picture. A copy without pictures of a run says so.
- **Low power.** The picture can be drawn at one pixel per pixel and half as many times a second. The page turns that on by itself when the device draws slowly, says so, and keeps the choice of the visitor.
- **Reduced motion.** A browser that asks for less motion gets the end of the run and its verdict at once.
- **Keyboard.** Space plays and pauses, Home goes to the start, End to the verdict, the arrows step, and with Shift they step ten at a time. The track is a slider with its time said in words.
- **Phone.** The design is made for a desktop window first. On a narrow window the same page stacks: the hand, then the verdict, with the main button at the bottom. When the verdict comes the page moves just far enough for it to stand whole above that button.

![The first screen in a browser without 3D: pictures of the recorded run, with the same verdict and checks](readme/try-pictures.jpg)

## What is counted

The first screen notes twelve kinds of events: a first choice, a result that was seen, another try, a link copied, a link opened, a link taken up, going on with a kept visit, starting over, and four for a task with a budget (started, stopped, ended, kept). An event is a name and a few values from fixed lists: the challenge, the version, the run, the circle, how a task ended. It holds nothing a person typed, no address and no path. A field the code does not know is dropped ([`cyberstudio/events.py`](../CyberAgent/cyberstudio/events.py)).

| Where | What happens to an event |
|---|---|
| The local app | Written to `events.jsonl` in the home folder of the app and sent nowhere. `GET /api/events` reads it back as counts and three rates |
| The static copy, built without a receiver | Stays in the page. The page says that it counts nothing and sends nothing |
| The static copy, built with `--events <address>` | Sent to that address, unless the visitor turned it off or the browser asks not to be tracked |

The receiver is a small program of our own, in [`packaging/events-worker`](../CyberAgent/packaging/events-worker). **It is written and tested on one laptop and is not deployed.** Until it is, the public copy sends nothing.
## A challenge and its reference

A challenge is one cell of the physics level: one fingertip friction and one start of the piece. It is described by [`cyberstudio/play/challenge.py`](../CyberAgent/cyberstudio/play/challenge.py) and answered at `GET /api/play/challenge`. The static copy carries the same answer as a file.

A reference is `<level>-<rung>-<start>`, with `@<version>` after it when the link was made with one version of the level. The version is the start of the hash a certificate of that level carries. `/try?c=<reference>` and `/play?c=<reference>` open the same cell.

A reference that cannot be opened is refused with the reason. It is never replaced by another task.

| Reason | When |
|---|---|
| `format` | The text is not a reference |
| `level` | This copy has no level of that name |
| `cell` | The level has no such cell, or this copy holds no rollout of it |
| `version` | The link was made with another version of the level, so the conditions and the scores may differ |

A run the link names and this copy lacks is said on the page, and the task stays the same.

## What is missing

- **One pair.** Rollouts ship for two cells of the 63. One cell has two rollouts that end differently under the same friction, start and rules: the recorded grasp copied as it is, which fails, and the same grasp with one correction found by random search, which passes. The other cell has one rollout, so the page shows it and says that there is no comparison. Every other cell can be played on your own machine and is refused on the first screen.
- **No action of your own on the first screen.** A visitor chooses between two recorded grips. A policy of your own, or of your agent, runs on the Play screen of the local app, not here.
- **One thing to change.** Only the target circle. The friction, the start and the other two checks are fixed on this screen.
- **The workspace cannot run a challenge.** It shows the challenge that was carried there and says that it runs another task. Typing a task of your own is not understood beyond that.
- **No account, no other device.** The last visit is kept in one browser. A link is the only way to carry a state somewhere else.
- **A link from the local app is public only when the public copy holds the same version.** Until the public copy is published with this version of the first screen, the local app says that its link opens on this machine only.
- **The receiver is not deployed.** The public copy counts nothing until a receiver runs and the copy is built with its address.
- **Pictures for one cell.** The pictures for a browser without 3D exist for the cell with two grips, and they show the circle of the level, not a circle of your own.
- **No preview picture for a link.** A link pasted into a chat shows its address and no picture of the run.
- **One language.** The screens are in English.
- **The real hand comes next.** The mass and the friction of the piece are assumed. The rollouts were made on one machine with one version of MuJoCo. Whether two machines agree to the last digit has not been checked, which is why the page compares a run made now with the recording and says what it finds.
- **The website.** The first screen is not on the CyberOrigin website. Putting it there is a change in another repository.
