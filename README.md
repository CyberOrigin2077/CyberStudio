# CyberStudio

**Give your AI a body.**

CyberStudio is an open workbench for dexterous robot hands. It takes one recording of a person at work and turns it, step by step, into skills for a pair of CyberDex hands. An AI agent works in the loop from annotation to memory, and every number it reports says what kind of evidence it is.

[![Code: Apache-2.0](https://img.shields.io/badge/code-Apache--2.0-48e08e)](LICENSE)
[![Data: CC BY 4.0](https://img.shields.io/badge/data-CC%20BY%204.0-48e08e)](LICENSE-DATA)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776AB?logo=python&logoColor=white)](CyberAgent/pyproject.toml)
[![Agents: MCP, early access](https://img.shields.io/badge/agents-MCP%20%C2%B7%20early%20access-8fe3b4)](https://cyberorigin2077.github.io/CyberStudio/manual/tutorials/connect-agent/)
[![Stage: simulation, next the real robot](https://img.shields.io/badge/stage-simulation%20%E2%86%92%20real%20robot-8fe3b4)](#milestones)
[![Live demo](https://img.shields.io/badge/live%20demo-open-8fe3b4)](https://cyberorigin2077.github.io/CyberStudio/)

**[Live demo](https://cyberorigin2077.github.io/CyberStudio/)** · **[Manual](https://cyberorigin2077.github.io/CyberStudio/manual/)** · [Try one challenge](https://cyberorigin2077.github.io/CyberStudio/try/?c=pinch-2-1) · [Quick start](#quick-start) · [Documentation](#documentation) · [License](#license)

<p align="center">
  <a href="https://cyberorigin2077.github.io/CyberStudio/"><img src="docs/readme/pipeline.jpg" width="100%" alt="The Pipeline screen of CyberStudio: CyberData, CyberScribe, a learning loop of CyberPhysics and CyberMimic, CyberMemory and Deploy drawn as one graph, each with one number from the run so far"></a>
</p>

<p align="center"><sub>The first screen of CyberStudio, and the whole project on one page. Click the picture to open the live demo.</sub></p>

> [!NOTE]
> **From a real recording, through simulation, to a real hand.** The work starts from a video of a real person, and the flow is built to end on a real CyberDex hand. In between it runs in simulation, with physics fitted to the recording where it can be. That is where the robot side stands today. The step onto a physical hand is what everything here is built for, and it comes next. Until it is built, each number says what kind of evidence it is.

## What it is

Five modules and one loop. Each module is there because the one after it cannot do its work without it.

| Module | What it does | Today |
|---|---|---|
| **CyberData** | Files one recording of a person, five streams on one clock, with a 3D twin of the room | 1 recording followed through the whole flow |
| **CyberScribe** | Labels it, cuts it into steps by touch, and moves the motion onto CyberDex | 39 sub-clips cut by touch, 22 steps moved onto CyberDex |
| **CyberPhysics** | Asks where every value of the simulation comes from, and fits what it can to the recording | Fingertip friction fitted from 0.3 to at least 0.7, in simulation |
| **CyberMimic** | Learns one policy for each step, in physics simulation | 20 of 22 steps have a trained policy |
| **CyberMemory** | Keeps what was learned, as procedures the next run can read | 18 rules in 3 procedures |
| **Deploy** | The step onto a real CyberDex hand, which every module before it is built for | Not built yet |

**CyberAgent** is the side an AI agent works from, and the only part you install on a laptop: the screens, a command line, a 3D workspace, an MCP server, practice with certificates, and one physics level where a policy of your own is scored.

Two rules run through all of it:

- **A number carries its evidence.** A practice-model number is never reported as physics, and a simulation is never reported as a robot.
- **Anyone can run it again.** Practice runs and physics rollouts write certificates. `cyberstudio verify` plays them again and compares.

## The run so far

One recording has gone through the flow: a person sets a Christmas table, four minutes, recorded once.

<p align="center">
  <img src="docs/readme/hero-chain.gif" width="100%" alt="A person joins a small tree to its base; next to it two CyberDex hands do the same step in simulation">
</p>

<p align="center"><sub>Left: the person, recorded once. Right: two CyberDex hands driven by the policy trained for this step, in simulation, on the same clock.</sub></p>

| What | Number | Evidence |
|---|---|---|
| Steps moved onto two CyberDex hands | 22 | Computed, no physics |
| Steps with a trained policy | 20 of 22 | Recorded runs of policies trained outside this repository, in simulation |
| Joins between steps that hold without a reset | 7 of 21 | Simulation |
| Fingertip friction | 0.3 → at least 0.7 | A fit in simulation to one recorded grasp |
| Physics level | 63 cells · the recording alone holds 6 | CPU simulation, re-run by `verify` |
| Steps run on a real CyberDex hand | 0 | None yet. It comes next |

Every number of the run, with the evidence behind it, is in [the long form](docs/IN_DEPTH.md#the-run-so-far).

## Milestones

The plan has no dates. A milestone is done when its number has moved and someone else can check it.

| When | What |
|---|---|
| **Shipped** | The flow on one real recording · the agent side · physics you can check · the physics level · hand attributes |
| **Next** | Policies anyone can run again · the two steps without a policy · a longer chain |
| **Then** | More parameters from recordings · a second recording · training launched by the agent |
| **Later** | Calibrated touch · the first step on a real CyberDex hand · a hosted arena |

What makes each one done is in [`MILESTONES.md`](MILESTONES.md).

## Quick start

**Look, with nothing to install.** The [live demo](https://cyberorigin2077.github.io/CyberStudio/) has every screen. The shortest way in is [one challenge](https://cyberorigin2077.github.io/CyberStudio/try/?c=pinch-2-1): one simulated CyberDex hand, one piece, and a circle the piece has to end in.

**Run it on a laptop.** No GPU. The package runs on the Python standard library alone, on Python 3.9 or newer. The simulation adds `numpy` and `mujoco`, and needs Python 3.11 or newer.

```bash
git clone https://github.com/CyberOrigin2077/CyberStudio.git
cd CyberStudio
pip install "./CyberAgent[physics]"   # without the simulation: pip install ./CyberAgent
cyberstudio doctor                    # checks this machine and says what is missing; read-only
cyberstudio run --open                # the app, at http://127.0.0.1:8791
```

**Connect an agent.** The MCP server is early access.

```bash
cyberstudio connect        # which AI apps are on this machine; writes nothing
cyberstudio connect all    # add the server to them, and say what was written
```

Then say to the agent: *"Use CyberStudio: improve pinch-2-1 with a budget of 300 simulations, then tell me how it ended."*

**Score a policy of your own.**

```bash
cyberstudio play search            # a first policy by random search, written to policy.json
cyberstudio play run policy.json   # score it: 63 rollouts, a certificate, and where each one failed
cyberstudio verify <certificate>   # play a certificate again and compare
```

If a step fails, `cyberstudio doctor` says what is missing, and [Install](https://cyberorigin2077.github.io/CyberStudio/manual/start/install/) says what to do about it.

## Documentation

Everything else is in the **[manual](https://cyberorigin2077.github.io/CyberStudio/manual/)**. An app started from a checkout serves the same pages at `/manual/`, and every screen has a **Docs** button that opens the page about it.

| You want to | Read |
|---|---|
| Install it and take the first steps | [Install](https://cyberorigin2077.github.io/CyberStudio/manual/start/install/) · [Quick start](https://cyberorigin2077.github.io/CyberStudio/manual/start/quickstart/) · [Concepts](https://cyberorigin2077.github.io/CyberStudio/manual/start/concepts/) |
| Follow one worked example | [Tutorials](https://cyberorigin2077.github.io/CyberStudio/manual/tutorials/): the first screen, a first policy, a task with a budget, connecting an agent, practice and verify, hand attributes |
| Understand one module | [Modules](https://cyberorigin2077.github.io/CyberStudio/manual/modules/): CyberData, CyberScribe, CyberPhysics, CyberMimic, CyberMemory, CyberAgent |
| Open the CyberPhysics asset archive | [CyberPhysicsAssets](CyberPhysicsAssets/README.md): ten interaction studies, editable Blender projects, simulation packages and a chaptered film. The binary files are stored with Git LFS |
| Look something up | [Reference](https://cyberorigin2077.github.io/CyberStudio/manual/reference/): the command line, the MCP tools, the HTTP routes, Python, file formats, [evidence levels](https://cyberorigin2077.github.io/CyberStudio/manual/reference/evidence/) |
| Know what works today and what does not | [Status](https://cyberorigin2077.github.io/CyberStudio/manual/project/status/) · [Milestones](https://cyberorigin2077.github.io/CyberStudio/manual/project/milestones/) · [Questions people ask](https://cyberorigin2077.github.io/CyberStudio/manual/project/faq/) |
| Change the code | [Architecture](https://cyberorigin2077.github.io/CyberStudio/manual/project/architecture/) · [Tests](https://cyberorigin2077.github.io/CyberStudio/manual/project/tests/) |

In the repository, the same text is [`docs/IN_DEPTH.md`](docs/IN_DEPTH.md): the manual is built from it. [`CyberAgent/README.md`](CyberAgent/README.md) covers the laptop package, and [`CyberMimic/README.md`](CyberMimic/README.md) the training code, which needs Linux and an NVIDIA GPU.
## License

CyberStudio is open source, so that others can build on it.

| What | Licence |
|---|---|
| Code, and the CyberDex hand model | [Apache License 2.0](LICENSE) |
| Data, media and documentation | [Creative Commons Attribution 4.0](LICENSE-DATA) |

Three things in the repository are **not** covered yet, and no licence is granted for them: the video and pictures that show the recorded person, the recorded body surface, and the Christmas room models. They are here so that the screens work. The names and logos of CyberOrigin, CyberStudio and CyberDex are not licensed either. Third-party code and models keep their own licences. The full list, with paths, is in [`NOTICE`](NOTICE). Where this page and `NOTICE` disagree, `NOTICE` is the one that counts.

## Acknowledgments

CyberStudio builds on the work of others: [MuJoCo](https://github.com/google-deepmind/mujoco), [MuJoCo Warp](https://github.com/google-deepmind/mujoco_warp) and [mjlab](https://github.com/mujocolab/mjlab) for simulation, [three.js](https://threejs.org) for the 3D screens, [SuperMimic](https://supermimic.github.io/) and the projects credited in [`CyberMimic/README.md`](CyberMimic/README.md#acknowledgments) for the training code, the Apollo robot model and the Wuji hand models for the whole-body tasks, [Poly Haven](https://polyhaven.com) for the table texture, and the Inter and JetBrains Mono typefaces.
