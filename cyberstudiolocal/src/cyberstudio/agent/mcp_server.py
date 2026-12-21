"""MCP 服务：把平台的领域能力交给外部的通用代理（Claude Code、Codex、Antigravity 等）。

这里不实现代理。规划、读写文件、终端、上下文管理、子代理，都是对方已有的能力，平台不重造也不替换它们。
这个模块只做一件事：把与自带代理共用的那套工具运行时（agent/tools.py）和技能，按 MCP 协议交出去。
协议本身用官方 SDK（mcp 2.x），不自己实现。权限、预算、证据规则仍然在服务层里执行，外部代理绕不过去。

交出去的东西
    工具    与自带代理完全相同的一组（能力、技能、产物、运行、对照、研究记忆、研究项目），带只读与否的标注
    提示    每份技能一个（客户端里由用户点选，例如 Claude Code 里的斜杠命令）
    资源    技能全文，以及能力目录
    说明    这套工具怎么用、哪些规矩不能破（与自带代理的系统说明同一份）
"""
from __future__ import annotations

import copy
import json
import os
import sys
import time
import uuid
from dataclasses import dataclass, field

from ..ids import utcnow
from ..org import calls
from .tools import GUIDE, PLATFORM, TOOLS, call_tool, tool_specs

def client_identity(client, meta):
    """Extract display-only host metadata. Never use this as authorization."""
    return calls.identity(client, meta)


def host_events(host, fields):
    """Translate host lifecycle fields via the platform adapter for recording."""
    from ..org.hosts import ADAPTERS
    return ADAPTERS[host](fields)


SERVER_NAME = "cyberstudio"
DEFAULT_SESSION = "mcp"
DEFAULT_MAX_WAIT_S = 45        # 一次工具调用最多占多久。Codex 默认 60 秒判超时（Antigravity 180 秒），所以留出余量
DEFAULT_MAX_SUBMITS = 12       # 一个连接里最多提交多少次要占用远程主机（例如共用的 GPU）的运行；本机上的不限
SKILL_URI = "cyberstudio://skills/"
CATALOG_URI = "cyberstudio://catalog"

# 开头这一段要能单独成立：有的客户端在决定怎么用一个服务时只看说明的前几百个字符
LEAD = ("CyberStudio：Real2Sim2Real 机器人研发平台的领域能力——发现已登记的能力，提交训练、导出、评测等运行，"
        "查产物与血缘，做有约束的对照，记研究记忆。先用 capability_search 和 capability_describe 弄清有什么，"
        "不要臆造能力、参数或产物编号；run_submit 之前拿不准就 run_plan；长作业提交后不要一直等。"
        "如实报告：带运行编号、指标和证据类型，仿真结果不说成真机结果，不改评测协议、阈值、回合数或种子来让结果变好。")

EXTERNAL = """你自己的能力照常使用
- 这套工具只管平台上的事。读训练日志、上游源码和仓库文件来查原因，写分析脚本，用的是你自己的文件与终端能力。
- 终端里的命令行与这些工具走同一套规则，工具没有覆盖到的可以用它，例如 `status <运行>`、`events <运行>`、
  `artifact <产物> --export <目录>`、`doctor`。{cli}
- 用户自己的东西（换一只机器人手、换一段录像）、你自己写的算法，用 asset_register 登记进来，不用另建实验库，也不用改平台的代码。
- 平台的记录（运行、产物、评测、对照）只通过这些工具或命令行产生。不要直接改实验库目录、vault、评测协议和基线文件，
  也不要去读 vault 里封存的参数：那样得到的结果不再可信。
- run_wait 一次最多等 {max_wait} 秒，到时没结束会返回 timed_out，这不是失败；训练这类作业过一阵再用 run_status 来看。"""


def instructions(max_wait_s: int = DEFAULT_MAX_WAIT_S, cli: str = "") -> str:
    """cli：这个实验库的命令行怎么写。同一台机器上可能装了好几份，不说清楚，代理会找到别的库那里去。"""
    cli = f"这个实验库的写作 `{cli} <子命令>`，机器上别的 cyber 属于别的实验库。" if cli else ""
    return f"{LEAD}\n\n{PLATFORM}\n\n{GUIDE}\n\n{EXTERNAL.format(max_wait=max_wait_s, cli=cli)}"


def _cli(gw: "Gateway") -> str:
    env = {k: os.environ[k] for k in ("CYBER_ROOT", "CYBER_HOME", "CYBER_VAULT") if os.environ.get(k)}
    cmd = launch_command(gw.session, command=os.path.join(os.path.dirname(sys.executable), "cyber"), home=gw.home)[:-2]
    return " ".join([*(f"{k}={_sh(v)}" for k, v in env.items()), *map(_sh, cmd)])


@dataclass
class Gateway:
    """一个 MCP 连接背后的状态：用哪个实验库、以什么身份、有哪些上限。与协议无关，所以可以不起服务直接测试。"""
    home: str | None = None
    session: str = DEFAULT_SESSION
    max_wait_s: int = DEFAULT_MAX_WAIT_S
    max_submits: int = DEFAULT_MAX_SUBMITS
    redact_paths: bool = False           # 对方跑在同一台机器上、自己就能读文件，默认给它能直接用的路径
    submits: int = field(default=0, init=False)
    client: dict = field(default_factory=dict, init=False)      # 客户端自报的名字与版本

    def _svc(self):
        from ..service import Cyber
        # 外部代理一律是研究者身份：不读环境里的角色与令牌，特权操作留给人在终端里用 cyber --as 做
        return Cyber(home=self.home, role="researcher", session=self.session)

    def tool_specs(self) -> list[dict]:
        """与自带代理同一组工具。唯一的差别：等待类参数的上限按这个连接的 max_wait_s 收紧。"""
        specs = copy.deepcopy(tool_specs())
        for s in specs:
            p = s["input_schema"].get("properties", {}).get("timeout_s")
            if p is not None:
                p["maximum"] = self.max_wait_s
                p["default"] = min(p.get("default", self.max_wait_s), self.max_wait_s)
                p["description"] = f"最多等多少秒（上限 {self.max_wait_s}）"
            s["effect"] = TOOLS[s["name"]].effect
        return specs

    def call(self, name: str, arguments: dict | None, meta: dict | None = None) -> dict:
        """执行一个工具，返回 {"ok", "result" | "error"}，并把这次调用记进组织观测。每次调用各自打开实验库：调用在工作线程里执行。"""
        args = dict(arguments or {})
        svc = self._svc()
        try:
            if svc.store.meta("initialized_at") is None:
                return {"ok": False, "error": {"type": "not_initialized",
                                               "message": "实验库还没有初始化。请让用户在终端里运行一次：cyber onboard"}}
            who, began = client_identity(self.client, meta or {}), time.monotonic()
            start = {"receipt_id": f"call-{uuid.uuid4().hex[:12]}", "started_at": utcnow(), "mcp_server": SERVER_NAME}
            tool = name if name in TOOLS else None
            run_id, ids = calls.subjects(name, args, {})
            calls.note(svc, who, kind="call.started", tool=tool, run_id=run_id, payload=start | ids)
            out = self._call(svc, name, args)
            run_id, ids = calls.subjects(name, args, out)
            calls.note(svc, who, kind="call.finished", tool=tool, run_id=run_id, outcome="ok" if out["ok"] else "error",
                       payload=start | ids | {"ended_at": utcnow(), "duration_ms": round((time.monotonic() - began) * 1000)})
            return out
        finally:
            svc.close()

    def _call(self, svc, name: str, args: dict) -> dict:
        if isinstance(args.get("timeout_s"), (int, float)) and not isinstance(args["timeout_s"], bool):
            args["timeout_s"] = max(1, min(int(args["timeout_s"]), self.max_wait_s))
        n = len(args.get("variants") or [0]) if name == "run_submit" and _uses_remote_host(svc, args) else 0
        if n and self.submits + n > self.max_submits:
            return {"ok": False, "error": {"type": "limit", "message": f"这个连接已经提交了 {self.submits} 次要占用远程主机的运行，"
                                                                         f"上限是 {self.max_submits} 次；请先向用户说明情况，由用户决定是否继续"}}
        out = call_tool(svc, name, args, redact_paths=self.redact_paths)
        if n and out["ok"]:
            self.submits += sum(bool(r.get("submitted") and not r.get("duplicate")) for r in out["result"].get("runs") or [out["result"]])
        return out

    def skills(self) -> list[dict]:
        svc = self._svc()
        try:
            return svc.skills()
        finally:
            svc.close()

    def skill(self, name: str) -> dict:
        from . import skills
        svc = self._svc()
        try:
            return skills.read(svc.store, name)
        finally:
            svc.close()

    def catalog_markdown(self) -> str:
        from .. import catalog
        from ..ids import utcnow
        svc = self._svc()
        try:
            return catalog.markdown(svc.catalog(None), utcnow()[:16] + "Z")
        finally:
            svc.close()


def _uses_remote_host(svc, args: dict) -> bool:
    """这份规格（含 variants 里换上的实现）有没有节点要在登记了主机的执行环境里跑。"""
    from .. import registry
    hosts = {e["name"] for e in svc.runtime_envs() if e.get("host")}
    spec, variants = args.get("spec"), args.get("variants")
    ops = [n.get("op") for n in (spec.get("nodes") if isinstance(spec, dict) else None) or [] if isinstance(n, dict)]
    ops += [x for v in variants or [] if isinstance(v, dict) for k, x in v.items() if k.endswith(".op")]
    algos = (registry.load(svc.store, op) for op in ops if isinstance(op, str))
    return any((a["manifest"].get("runtime") or {}).get("env") in hosts for a in algos if a)


def build_server(gw: Gateway):
    """按 Gateway 组装一个 MCP 服务（官方 SDK 的底层接口：工具的参数定义直接用我们已有的 JSON Schema）。"""
    import anyio
    import mcp_types as types
    from mcp.server.lowlevel import Server

    from .. import __version__

    def text(body) -> list:
        return [types.TextContent(type="text", text=json.dumps(body, ensure_ascii=False, default=str))]

    async def list_tools(ctx, params):
        return types.ListToolsResult(tools=[
            types.Tool(name=s["name"], description=s["description"], input_schema=s["input_schema"],
                       annotations=types.ToolAnnotations(read_only_hint=s["effect"] == "read", destructive_hint=False,
                                                         idempotent_hint=s["effect"] == "read", open_world_hint=False))
            for s in gw.tool_specs()])

    async def call(ctx, params):
        # 工具是阻塞的（查库、等运行）：放到工作线程里，协议这一侧照常回应
        hello = ctx.session.client_params
        gw.client = {"name": hello.client_info.name, "version": hello.client_info.version} if hello else {}
        out = await anyio.to_thread.run_sync(gw.call, params.name, params.arguments, dict(ctx.meta or {}))
        return types.CallToolResult(content=text(out["result"] if out["ok"] else out["error"]), is_error=not out["ok"])

    async def list_prompts(ctx, params):
        rows = await anyio.to_thread.run_sync(gw.skills)
        return types.ListPromptsResult(prompts=[
            types.Prompt(name=s["name"], description=s["description"] or f"技能：{s['name']}",
                         arguments=[types.PromptArgument(name="task", description="这次具体要做什么（可不填）", required=False)])
            for s in rows])

    async def get_prompt(ctx, params):
        s = await anyio.to_thread.run_sync(gw.skill, params.name)
        task = ((params.arguments or {}).get("task") or "").strip()
        head = f"按下面这份 CyberStudio 技能说明来做{'：' + task if task else '。'}\n\n"
        return types.GetPromptResult(description=s["description"], messages=[
            types.PromptMessage(role="user", content=types.TextContent(type="text", text=head + s["content"]))])

    async def list_resources(ctx, params):
        rows = await anyio.to_thread.run_sync(gw.skills)
        return types.ListResourcesResult(resources=[
            types.Resource(name="能力目录", uri=CATALOG_URI, mime_type="text/markdown",
                           description="阶段 → 能力 → 实现；哪些已经登记可用、哪些只是收录，如实区分")] + [
            types.Resource(name=f"技能：{s['name']}", uri=SKILL_URI + s["name"], mime_type="text/markdown",
                           description=s["description"]) for s in rows])

    async def read_resource(ctx, params):
        uri = str(params.uri)
        if uri == CATALOG_URI:
            body = await anyio.to_thread.run_sync(gw.catalog_markdown)
        elif uri.startswith(SKILL_URI):
            body = (await anyio.to_thread.run_sync(gw.skill, uri[len(SKILL_URI):]))["content"]
        else:
            raise ValueError(f"没有这个资源：{uri}")
        return types.ReadResourceResult(contents=[types.TextResourceContents(uri=uri, mime_type="text/markdown", text=body)])

    return Server(SERVER_NAME, version=__version__, title="CyberStudio",
                  description="Real2Sim2Real 机器人研发平台的领域能力", instructions=getattr(gw, "instructions", None) or instructions(gw.max_wait_s, "" if gw.redact_paths else _cli(gw)),
                  on_list_tools=list_tools, on_call_tool=call, on_list_prompts=list_prompts, on_get_prompt=get_prompt,
                  on_list_resources=list_resources, on_read_resource=read_resource)


def serve_stdio(gw: Gateway) -> None:
    """在标准输入输出上提供服务，直到对方断开。

    标准输出只属于协议。SDK 的传输层会把协议改到一个私有的描述符上，并把 1 号描述符转到标准错误，
    所以平台代码里的 print、子进程的输出都不会混进协议里。"""
    import anyio
    from mcp.server.stdio import stdio_server

    os.environ.pop("CYBER_TOKEN", None)      # 这个进程和它启动的后台作业都不带特权凭据
    os.environ["CYBER_ROLE"] = "researcher"
    server = build_server(gw)

    async def main():
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())

    anyio.run(main)


# ---------------------------------------------------------------------------------------- 各家客户端的接入配置
CLIENTS = {"claude-code": "Claude Code", "codex": "Codex", "antigravity": "Antigravity", "generic": "其他支持 MCP 的客户端"}


def launch_command(session: str, *, command: str | None = None, home: str | None = None) -> list[str]:
    """客户端用来启动这个服务的命令。command 不给时用当前这份安装的 cyber（写绝对路径：客户端启动子进程时的 PATH 往往不全）。"""
    import shutil
    exe = command or shutil.which("cyber") or str(os.path.join(os.path.dirname(sys.executable), "cyber"))
    return [exe, "--session", session] + (["--home", home] if home else []) + ["mcp", "serve"]


def client_config(client: str, *, command: str | None = None, home: str | None = None, session: str | None = None,
                  env: dict | None = None) -> dict:
    """某个客户端接入这个服务的配置：一条可以直接执行的命令（如果它有），和等价的配置文件片段。只生成文本，不改任何文件。"""
    if client not in CLIENTS:
        raise ValueError(f"不认识的客户端：{client}。可选：{'、'.join(CLIENTS)}")
    cmd = launch_command(session or (DEFAULT_SESSION if client == "generic" else client), command=command, home=home)
    env = dict(env or {})
    entry = {"command": cmd[0], "args": cmd[1:]} | ({"env": env} if env else {})
    out = {"client": client, "title": CLIENTS[client], "server": SERVER_NAME, "launch": cmd, "env": env}
    if client == "claude-code":
        from ..org.hosts import claude_code_settings
        hook = " ".join([*(f"{k}={_sh(v)}" for k, v in env.items()), *(_sh(c) for c in cmd[:-2]), "org observe - --from claude-code"])
        flags = "".join(f" -e {k}={v}" for k, v in env.items())
        out |= {"add_command": f"claude mcp add {SERVER_NAME}{flags} -- " + " ".join(_sh(c) for c in cmd),
                "file": ".mcp.json（放在项目根目录，随项目共享；加 --scope user 则对所有项目生效）",
                "snippet": json.dumps({"mcpServers": {SERVER_NAME: entry}}, ensure_ascii=False, indent=2),
                "notes": ["在 Claude Code 里用 /mcp 查看连接状态；技能会出现在斜杠命令里（/mcp__cyberstudio__<技能名>）"],
                "hooks": json.dumps(claude_code_settings(hook), ensure_ascii=False, indent=2)}
    elif client == "codex":
        flags = "".join(f" --env {k}={v}" for k, v in env.items())
        lines = [f"[mcp_servers.{SERVER_NAME}]", f"command = {json.dumps(cmd[0])}",
                 "args = " + json.dumps(cmd[1:], ensure_ascii=False)]
        if env:
            lines.append("env = { " + ", ".join(f"{k} = {json.dumps(v)}" for k, v in env.items()) + " }")
        out |= {"add_command": f"codex mcp add {SERVER_NAME}{flags} -- " + " ".join(_sh(c) for c in cmd),
                "file": "~/.codex/config.toml（或受信任项目里的 .codex/config.toml）", "snippet": "\n".join(lines),
                "notes": ["Codex 默认一次工具调用 60 秒超时、服务启动 10 秒超时；这个服务的 run_wait 上限已经按此收紧",
                          '想让只读工具不必逐次批准，可以在这一节里加 default_tools_approval_mode = "writes"']}
    elif client == "antigravity":
        out |= {"add_command": None,
                "file": "~/.gemini/config/mcp_config.json（用户级），或工作区里的 .agents/mcp_config.json",
                "snippet": json.dumps({"mcpServers": {SERVER_NAME: entry}}, ensure_ascii=False, indent=2),
                "notes": ["也可以在 Antigravity 的 Customizations → MCP Servers 里添加；默认一次工具调用 180 秒超时"]}
    else:
        out |= {"add_command": None, "file": "客户端自己的 MCP 配置（多数用 mcpServers 这种写法）",
                "snippet": json.dumps({"mcpServers": {SERVER_NAME: entry}}, ensure_ascii=False, indent=2), "notes": []}
    return out


def _sh(arg: str) -> str:
    import shlex
    return shlex.quote(arg)
