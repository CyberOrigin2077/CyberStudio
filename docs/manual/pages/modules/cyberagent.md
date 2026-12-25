---
screen: /workspace
summary: The part an AI agent holds. A body is a folder, practice writes a certificate, and the same tools are a command line, a local app and an MCP server.
note: The part an AI agent holds
nav: CyberAgent
kind: guide
source: docs/IN_DEPTH.md
---
# CyberAgent: give your AI a body

CyberAgent is the package you install. It is one Python package on the standard library, and it gives an AI agent three ways to hold the same thing: a command line, a local app with every screen, and an MCP server with tools.

| Surface | Start it with | Who uses it |
|---|---|---|
| Command line | `cyberstudio <command>` | A person in a terminal, or an agent that runs commands |
| Local app | `cyberstudio run --open` | A person in a browser: every screen, the workspace and the first screen |
| MCP server | `cyberstudio mcp`, or `/mcp` of the local app | An AI agent, through tools |

> [!IMPORTANT]
> The hands of a body are simulated. Practice on the practice model is evidence of the mechanics and of nothing about physics. The physics level is contact physics in a CPU simulation. The real robot is the step these lead to, and it is not built yet.

What belongs to this part:

| Thing | What it is | Read on |
|---|---|---|
| A body | A folder with two simulated CyberDex hands, its skills and its memory | [A body is a folder](#a-body-is-a-folder) |
| Practice | The 12-stage chain on the practice model, with a diagnosis of the hand-offs | [Practice](#practice-assembling-christmas) |
| Certificates | A file with seed, settings, code hash and result hash that `verify` plays again | [Certificates](#certificates-anyone-can-re-run) |
| Arena | Boards that the environment scores | [Arena](arena.md) |
| Skill packages | The format a skill is shipped in | [Skill packages](skill-packages.md) |
| The physics level | A policy of your own in contact physics | [CyberPhysics](cyberphysics.md), [tutorial](../tutorials/first-policy.md) |
| Tasks with a budget | A search inside a grant a person gave | [Tutorial](../tutorials/budgeted-task.md) |

Tutorials for this part: [Connect an AI agent](../tutorials/connect-agent.md) and [Practice, verify, enter the arena](../tutorials/practice-and-verify.md).

<!-- include: docs/IN_DEPTH.md#for-agents noheading -->

## Files of a body

<!-- include: CyberAgent/README.md#files-of-a-body noheading -->

## In the package

| Where | What |
|---|---|
| [`cyberstudio.cli`](../reference/python/cyberstudio.cli.md), [`tui`](../reference/python/cyberstudio.tui.md) | The command line and the interactive session |
| [`cyberstudio.mcp_server`](../reference/python/cyberstudio.mcp_server.md) | The MCP server over stdio and HTTP, and the tool list |
| [`cyberstudio.server`](../reference/python/cyberstudio.server.md) | The local app: screens and HTTP addresses |
| [`cyberstudio.workspace`](../reference/python/cyberstudio.workspace.md), [`engine`](../reference/python/cyberstudio.engine.md) | A body on disk, its hands, and the practice model |
| [`cyberstudio.certs`](../reference/python/cyberstudio.certs.md) | Re-running a practice from its certificate |
| [`cyberstudio.arena`](../reference/python/cyberstudio.arena.md), [`skillpack`](../reference/python/cyberstudio.skillpack.md) | The arena and the skill package format |
| [`cyberstudio.connect`](../reference/python/cyberstudio.connect.md), [`doctor`](../reference/python/cyberstudio.doctor.md) | Adding this copy to an AI app, checking the connection, and checking the machine |
| [`cyberstudio.intent`](../reference/python/cyberstudio.intent.md), [`play.chat`](../reference/python/cyberstudio.play.chat.md) | What a chat message asks for, and the seven things the chat does on a challenge |
| [`cyberstudio.report`](../reference/python/cyberstudio.report.md), [`paths`](../reference/python/cyberstudio.paths.md) | The practice report as text, and where the files a user owns are kept |

Every tool is in the [MCP reference](../reference/mcp.md), every command in the [command line reference](../reference/cli.md).
