---
summary: How the parts fit: the components, the modules of the package, the flow of data, and where things are stored.
note: How the parts fit, and where things are stored
nav: Architecture
kind: project
source: docs/ARCHITECTURE.md
---
# Architecture

One package holds everything that runs. The screens are static files, the server is the standard library, and a policy is data that is read and never executed.

## How the parts fit

<div class="arch">
<div class="who"><div><b>AI agent</b><span>desktop app, plugin, any MCP client</span><i>MCP over stdio, or HTTP at /mcp</i></div><div><b>Person</b><span>browser, terminal</span><i>HTTP, command line</i></div></div>
<div class="pkg"><p><b>cyberstudio</b> · one package, Python standard library only</p><div class="parts"><div><b>Bodies</b><span>BODY.yaml, MEMORY.md, certificates, clips</span></div><div><b>CyberHub</b><span>9 skill packages</span></div><div><b>Practice</b><span>report, certificates, arena</span></div><div><b>Physics level and hand attributes</b><span>need numpy and mujoco</span></div><div><b>Screens of the flow</b><span>and CyberMemory</span></div></div></div>
<div class="ext"><i>prints the commands, reads the log back in</i><div><b>CyberMimic</b><span>training and evaluation · Linux, NVIDIA GPU · outside the package</span></div></div>
</div>

<!-- include: docs/IN_DEPTH.md#how-the-parts-fit noheading -->

<!-- include: docs/ARCHITECTURE.md noheading -->

## Repository layout

<!-- include: docs/IN_DEPTH.md#repository-layout noheading -->

The functions of every module are in the [Python reference](../reference/python.md).
