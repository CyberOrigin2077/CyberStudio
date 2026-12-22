# CyberStudio milestones

> While you sleep, your robot learns. · Give Your AI a Body.

This document sets out the goals and the pace of CyberStudio. T is the day work started on the max branch. Times are relative, so the whole plan can shift together.

## Goal

CyberStudio is the physical counterpart of a digital agent. Through a standard set of tools, an agent adopts a virtual body (2 × Virtual CyberDex, 23-DoF per hand), practices a dexterous manipulation skill over and over, and hands back a report in which every number is marked with its evidence level.

What three days can produce is a **seed release** for about 100 invited users, not a public launch. The public launch comes after the physics evidence is in place.

## Positioning: large models have taken over the brain, nobody has taken over the hands

General-purpose large models and the agent platforms are turning "general agent + simulation workbench" into a standard offering. CyberStudio does not compete at that layer. It builds the layer they all need and none of them has: **body, skills, evidence**.

- One core, many thin shells. The core is skill packages, practice backends, certificates and the Arena. The shells are plugins for each ecosystem. Any vendor's agent can put on the same body.
- The interface is "run a skill", not "turn a joint". A large model that directs trained policies is far more reliable than one that emits low-level actions.
- The certificate records which model directed the run and who wrote the skill. Every call then adds to the record of both the skill author and the model.

## Four highlights

| # | Highlight | In one sentence | Where it stands |
|---|---|---|---|
| 1 | Skills on the shelf | Skills go into CyberHub with the author's name, and any mainstream large model can call them | Plugin shells are built; they install and connect in Claude Code, Codex and Gemini CLI; 9 skill packages carry an author field. Accepting outside skill packages has not started (M2) |
| 2 | A public Arena that opens stage by stage | You do not have to finish the whole chain to get on a board: one board per policy, one for the full chain, scored by the environment, hard to game | The season 0 skeleton is built: the environment recomputes scores, seeds cannot be chosen, the same parameters are listed only once, and boards are split by evidence level. It runs on the practice model, so rankings do not count. The physics board and the hosted Arena have not started (M1) |
| 3 | The certificate is the track record | A certificate states the evidence level, seed, skill version, skill author and directing model | Done. Skill author and version are checked by `verify`; the directing model and client are declared, not checked |
| 4 | Give large models a sense of touch | Use contact signals to judge whether a step really succeeded, instead of guessing from the picture | Not started (M1). Uses raw contact observations only, not calibrated forces |

## Measures

| Metric | Definition |
|---|---|
| North star: certificates reproduced independently | A second person re-runs the same certificate on their own machine (`cyberstudio verify`) and gets the same result |
| Time from install to first certificate | Median time on a new machine from getting the code to the first practice certificate |
| Skills with physics evidence | Number of skill packages with at least one physics policy evaluation record (`policy_evaluation`) |
| Agent ecosystems connected | Number of agent clients where the plugin installs and the server connects (now 3) |

GitHub stars are only a target for the public challenge. They are not a forecast, and they are not an exit criterion for any milestone.

## Milestones

### M0 · T+3 days · Seed release

About 100 invited users can install, run and reproduce.

- [x] MVP moved into this repository as `CyberStudioAgent/`, package name `cyberstudio`
- [x] Skill package format and file registry (CyberHub); all 9 packages pass validation
- [x] Practice backend interface: `surrogate` works; `mimic` gives the exact commands and can import evaluation logs
- [x] Reproducible certificates: seed, configuration, code hash, result hash; `cyberstudio verify` re-runs and compares
- [x] Teacher replay page (draws only recorded simulation states), shareable clips with a SIMULATION watermark, channel-neutral reports
- [x] Hand model reduced from 29.6 MB to 6.7 MB
- [x] Plugin shells: manifests for Claude Code, Codex and Gemini CLI, plus a generic one; they work on install, with no `pip install`
- [x] Certificate attribution: skill author, skill version, directing model and client
- [x] Arena skeleton (season 0): command line, MCP tools, HTTP interface, page, 32 built-in baseline entries
- [x] Packages: offline install script (macOS, Linux), wheel, `.mcpb` extension for Claude Desktop; `cyberstudio connect` connects Claude Desktop, ChatGPT Desktop (which shares its settings with Codex) and Claude Code in one command, keeps a copy of the original settings, and can be undone
- [x] MCP server over both stdio and HTTP (the workspace's `/mcp` address); the handshake carries the rules for quoting numbers, and every tool states whether it is read-only
- [x] Tests: 226 unit and interface tests (including MCP over stdio and HTTP, the connect command, packaging, the static copy for GitHub Pages, plugin start-up, the Arena, the command-line session, physics probe records, memory deposits and the English-only guard), 163 browser checks, 62 browser checks on the static copy, 64 package checks (install, run, connect and uninstall with the system Python in an empty user folder)
- [x] Docs: README, architecture, skill package spec, Arena guide, this document
- [ ] Walk through everything from scratch on a clean machine
- [ ] Run one full model session in each client (Codex has done one: adopt a body, practice, report as surrogate; Claude Code and Gemini CLI are only verified for install and server connection; Claude Desktop and ChatGPT Desktop have not been clicked through in the app)
- [ ] Verify the packages on Windows and Linux; sign the `.mcpb`; add an access token to `/mcp` before considering a public address
- [ ] Invitation material for seed users; try with 5 to 10 people first, then open to about 100

Exit criteria: a new machine goes from getting the code to the first certificate in no more than 10 minutes; the same seed reproduces the same result; every number on screen carries an evidence label.

### M1 · T+3 weeks · Physics evidence loop

At least one skill has physics policy evaluation evidence, and the Arena has its first physics board.

- [ ] CyberMimic runs training and evaluation of `Dex-Track-ConnCut`, `Dex-Track-ConnFlap` and `Dex-Track-Conn` on a GPU, and the results are imported into the workspace
- [ ] The merged chained-task commits are re-run on a GPU to confirm them
- [ ] Teacher references for stages 05 to 12
- [ ] Asynchronous training jobs: submit, query, fetch
- [ ] A read-only hosted showcase page
- [ ] Arena physics board: the first physics entries; the Arena re-runs the evaluation instead of only parsing logs
- [ ] Success judged at the contact level (for example, knocking the carton over does not count as opening it), based on the contact records of the physics simulation
- [ ] A completion-check tool (highlight 4): the agent asks "did this step succeed?", and the answer comes from contact signals
- [ ] A "run skill" interface: the agent calls a trained policy and does not emit joint actions directly
- [ ] Hosted Arena: held-out seeds for re-scoring, and a cap on submissions per author
- [ ] Remove third-party names from the CyberMimic docs before going public

Exit criteria: the physics policy evaluation of at least 1 skill can be reproduced by a second person; the morning report shows practice-model numbers and physics evaluation numbers side by side, each labelled; the Arena physics board has at least 1 entry.

### M2 · T+8 weeks · Public launch

Launch in public and start the first season that counts.

- [ ] Cloud training backend (cloud PPU)
- [ ] Local physics inference: replay a trained policy on a laptop
- [ ] CyberHub accepts outside skill packages, and the author's name travels with the skill into every certificate
- [ ] Season 1 public Arena: opens stage by stage, accepts physics evidence only, separate boards for models and skills
- [ ] Plugins submitted to each vendor's plugin directory (a licence has to be chosen first)

Exit criteria: a certificate submitted from outside has been reproduced independently; a skill package contributed from outside is in the registry; season 1 has at least 1 outside entry.

### M3 · from T+12 weeks · Real-hardware loop

Simulation results and real-hardware results side by side.

- [ ] Real-hardware evaluation tickets go into a real queue (today they are only local files)
- [ ] Data flows back from CyberDex and CyberGlove
- [ ] A report that compares simulation with real hardware

Exit criteria: the first skill has a real-hardware evaluation record, shown next to the simulation evaluation of the same skill.

## Target numbers (suggested, to be confirmed)

| Stage | Product metrics |
|---|---|
| M0 | About 100 invited; at least 40 complete a first practice; median time from install to first certificate no more than 10 minutes |
| M1 | At least 1 skill with physics policy evaluation evidence; at least 1 reproduction by a second person; at least 1 physics board entry |
| M2 | At least 10 outside skill packages; at least 30 certificates reproduced independently; challenge target of 1,000 stars |
| M3 | At least 1 skill with a real-hardware evaluation record |

## Progress on the six improvements

| # | Improvement | Status |
|---|---|---|
| 1 | One skill package format | Done, with a new author field |
| 2 | Replaceable practice backends | surrogate works; mimic only plans and imports results; cloud not started |
| 3 | Local physics inference + cloud training | Not started (M2) |
| 4 | Shareable clips + channel-neutral reports | Done |
| 5 | A light way in | Command line, packages, slimmer model and plugins for three agents are done; the hosted showcase page is not (M1) |
| 6 | Registry + reproducible certificates + first public challenge | Registry, certificates and the Arena skeleton are done; the season that counts has not started (M2) |

## Not yet verified

- The `mimic` backend has never run on a GPU. Only command generation and log parsing are verified. This is still the first priority.
- The merged chained-task commits (cut the tape, stow the knife, open the box) have not been re-run on a GPU.
- The full install walk-through on a clean machine has not been done (install and first practice were verified in a fresh virtual environment on this machine).
- The plugins are only verified on macOS for install and server connection. No client has run a full model session with them. Windows and Linux are not verified.
- Arena season 0 runs on the practice model. The best parameters are public, and most single-policy boards reach 100%. It only verifies the process.
- The Arena runs entirely on the local machine and is fully reproducible, so repeated submissions with nearby parameters can farm the noise. For rankings to count, there must be a hosted Arena with held-out seeds.
- The author and the directing model in the Arena are declared by the submitter and are not checked.
- The score of a physics entry comes from log parsing; the Arena does not re-run it. There are no physics entries yet.

## Open decisions

1. When the repository goes public, and under which licence. Without a licence, the plugins cannot enter the vendors' plugin directories.
2. Where the GPU time for M1 comes from. M1 cannot finish on time without it.
3. Which domain hosts the showcase page and the hosted Arena.
4. The tasks and rules of season 1.
5. The list of seed users.
6. The target numbers above.
7. How `cyberstudiolocal/` (the local version on another branch) relates to `CyberStudioAgent/`, and whether the two need to be aligned.
8. Whether to apply for the model vendors' robotics research previews or partner programs.
