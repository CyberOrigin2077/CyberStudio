"""
CyberStudio starts a session of an AI app on this machine, and that session decides the rounds of one task.

This is the other direction of `mcp_server.py`. There an AI app calls CyberStudio. Here CyberStudio starts one
dedicated session of the AI app, hands it the measurements of a round, and takes back one decision in a fixed form.
The session gets no tools, no files and no chat history, and nothing it says is acted on except that one decision.

- `adapters/codex.py`  the session of Codex: how it is started, what is switched off, how one decision is read
- `probe.py`           whether such a session can be started here, asked without a model request
- `grants.py`          what the person at this machine allowed: scope, time, and the daily amounts
- `store.py`           the one file both of them write: grants, reservations and the turns of every task
- `controller.py`      the decisions of one task: the limits, the one correction, and every way a turn can fail

Standard library only.
"""
