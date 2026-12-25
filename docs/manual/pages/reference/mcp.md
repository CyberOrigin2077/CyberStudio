---
summary: Every tool of the MCP server, with its arguments, grouped by what it works on.
note: {tools} tools an AI agent can call · from `mcp_server.py`
nav: MCP tools
kind: reference
source: CyberAgent/cyberstudio/mcp_server.py
---
# MCP tools

An AI agent holds CyberStudio through these tools. Start the server with `cyberstudio mcp` (stdio), or use `http://127.0.0.1:8791/mcp` while `cyberstudio run` is up. [Connect an AI agent](../tutorials/connect-agent.md) shows how to add it to a client and check the connection.

> [!IMPORTANT]
> The MCP server is early access. Every number a tool returns carries its evidence level: say the level with the number, never report a practice-model number as physics, and never report a simulation as a robot.

<!-- generate: mcp -->

## How a call is answered

A tool answers with text an agent can read and, where it helps, the same content as structured data. A tool that cannot do its work says why in plain words, for example that `numpy` and `mujoco` are missing from the Python that runs the server. A failed call is an error of the tool, and is kept apart from a grasp that fails, which is a valid result.

The server speaks JSON-RPC 2.0. Over HTTP, each request gets one JSON reply, and a page of another site is turned away by its `Origin`. The address has no password: see the warning in [Connect an AI agent](../tutorials/connect-agent.md#other-routes).
