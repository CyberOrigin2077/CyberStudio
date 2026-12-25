---
screen: /try
summary: Add the server to Claude Code, check the connection in five separate steps, and hand the agent one task with a budget.
note: Agent · 10 min · Claude Code holds the hands
nav: 4 · Connect an AI agent
time: 10 minutes
needs: CyberStudio, and Claude Code on the same machine
evidence: Depends on the tool the agent calls
kind: tutorial
---
# Connect an AI agent

An AI agent holds CyberStudio through an MCP server: a set of tools it can call. This tutorial connects one client from end to end, Claude Code, because that is the one the package can check from end to end. The other routes are listed at the bottom.

> [!IMPORTANT]
> The MCP server is early access. "Connected" means the app reached the tools of this copy. It does not mean a task succeeded: a task says itself how it ended.

## Step 1 · See what is on this machine

```bash
cyberstudio connect
```

```text
cyberstudio connect · which AI apps can call this copy
  claude       Claude desktop app             not connected
  chatgpt      ChatGPT desktop app and Codex  not connected
  claude-code  Claude Code                    not connected
  chatgpt-web  ChatGPT on the web             needs a public URL

  `--remove` takes the server out again. `--dry-run` writes nothing.
```

This command reads and writes nothing.

## Step 2 · Check before you connect

```bash
cyberstudio connect claude-code --check
```

```text
Claude Code · Not configured
  ok  Installed    The `claude` command is on the PATH.
  no  Configured   Claude Code has no cyberstudio server at user level.
      next: Add this copy to Claude Code.
            cyberstudio connect claude-code
  --  Starts       Not started: there is no entry to start.
  no  Connected    Claude Code has not reached this copy yet: no handshake from it is on record here.
  no  Can execute  Not yet: the steps above come first. The physics level itself is ready on this machine.
```

Five steps, each with its own state. The first one that fails names one thing to do.

| Step | What it means |
|---|---|
| Installed | The `claude` command is on this machine |
| Configured | Its settings hold an entry for this copy of CyberStudio |
| Starts | That entry starts a server that answers and lists its tools |
| Connected | Claude Code said hello to this copy, with this version |
| Can execute | It called a tool of this copy and got an answer |

## Step 3 · Connect

```bash
cyberstudio connect claude-code
```

The command says which file it changed and keeps the file as it was next to it. `--dry-run` shows what would be written, and `--remove` takes the server out again. The entry starts this copy by its absolute path, because an app does not start with your shell's `PATH`.

Then make Claude Code say hello: open a new session, or run

```bash
claude mcp list
```

in a folder Claude Code trusts. Check again:

```bash
cyberstudio connect claude-code --check
```

Now `Configured`, `Starts` and `Connected` are `ok`. `Can execute` turns `ok` after the agent has called one tool.

The same ladder is on the first screen: on `/try`, open **Or let your own AI app try** under the task card. It shows the five steps, and the one command or sentence that comes next.

## Step 4 · Ask for one thing

In Claude Code, say it in your own words, for example:

```text
Use cyberstudio. Read the physics level, then start a task on the challenge pinch-2-1
with a budget of 600 simulations. Tell me how it ended and what it cost.
```

The agent calls [`get_physics_level`](../reference/mcp.md#get_physics_level), then [`start_physics_task`](../reference/mcp.md#start_physics_task), then reads [`get_physics_task`](../reference/mcp.md#get_physics_task) until the task is no longer running.

Three things to look for:

- **The budget is yours.** The tool tells the agent to ask you for it and never to choose it. If you name no budget, a well-behaved agent asks.
- **The task shows on the page.** Open `/try` while it runs: the card shows the same task, with the name of the app that started it.
- **The agent reports the ending as it is.** A task that stopped or failed is reported as exactly that.

## Step 5 · Know what the agent was told

The handshake carries the rules for quoting a number, so a client that never loads a skill file still gets them: say the evidence level with the number, never report a practice-model number as physics, never report a simulation as a robot. Each tool says whether it only reads, and none deletes anything, so an app that asks before a change can tell the two apart.

## Other routes

| Route | How | What was checked on macOS |
|---|---|---|
| Claude desktop app | `cyberstudio connect claude`, or double-click the `.mcpb` bundle | The entry starts a server that completes a handshake and lists its tools. Not loaded in the app itself |
| ChatGPT desktop app and Codex | `cyberstudio connect chatgpt` | Codex reads the entry, and one model session through it adopted a body and practiced. The desktop app was not clicked through |
| Gemini CLI | `gemini extensions link <path>/CyberAgent` | Linked, server connected, skill listed. No model session was run |
| Any MCP client | `cyberstudio mcp` over stdio, or `http://127.0.0.1:8791/mcp` while `cyberstudio run` is up | The official MCP inspector lists and calls the tools over HTTP |

For these, `--check` reads their settings only and says that the later steps were not checked.

> [!WARNING]
> **The `/mcp` address has no password.** On `127.0.0.1` only programs on your machine reach it, and a web page from another site is turned away. With `--host 0.0.0.0` or a tunnel, anyone who can reach the address can drive the hands and read the files of these bodies. Do not expose it on a public address.

## What this showed, and what it did not

On macOS, Claude Code 2.1.351 lists the server as Connected after `cyberstudio connect claude-code`. The output of `--check` above is from a machine where Claude Code is installed and not yet connected. The five steps are covered by the test suite with a stand-in for the `claude` command. Against the real Claude Code the ladder was walked once during development, with a settings folder made for the test, and that walk was not repeated after the last change to the check.

No model session was run in Claude Code: the one full session the project has run went through Codex. So "the agent starts a task and reports how it ended" is what the tools are built for, and it has not been recorded with a model. Windows and Linux were not tested.

Next: [Practice, verify, enter the arena](practice-and-verify.md). Every tool is described in the [MCP reference](../reference/mcp.md).
