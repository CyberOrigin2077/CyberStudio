"""研究团队案例的编排：给每个案例建一个干净的工作区，让一个全新的宿主（Codex 命令行，无头）只通过 CyberStudio 做研究。

    python scripts/team_case.py prepare A exp      # 建工作区与独立的实验库；exp = 带研究技能与经验，noexp = 只有角色与团队协议
    python scripts/team_case.py run <名字>          # 起宿主跑一次（后台跑请自己加 &），事件流写进工作区
    python scripts/team_case.py followup <名字> A2  # 在同一个实验库里起一个新的宿主会话（跨会话复用）
    python scripts/team_case.py collect <名字>      # 汇总：宿主事件、平台的组织观测、团队记录、运行、经验的使用

约定（AGENTS.md：实验写临时目录、用独立的实验库）：
- 工作区与实验库都放外接盘的 var/tmp/team-cases/<名字>/（ws 与 lab）：内置盘几乎满。Claude Code 会话靠工作区设置里的
  AI_MEMHUB_NO_CAPTURE=1 不被记忆采集；12/20 的六个工作区起初在 /private/tmp，结束后挪了过来，case.json 里记着原来的路径（转录按它找）。
- 宿主用使用者已有的登录；MCP 服务、代理类型都在工作区的 .codex/ 里，用仅对本次运行生效的参数信任工作区，不改 ~/.codex/。
- 原始研究材料只读：只在 prepare 时登记成产物（复制进实验库），宿主被要求只用 CyberStudio 的工具。读没读原始目录，collect 里查命令记录。
- 不占用共用的 GPU：这些案例只有 CPU 上的确定性检查。
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CYBER = REPO / ".venv" / "bin" / "cyber"
WS_ROOT = Path(os.environ.get("TEAM_CASE_WS", str(REPO / "var" / "tmp" / "team-cases")))     # 临时写入一律放外接盘
LAB_ROOT = Path(os.environ.get("TEAM_CASE_LAB", str(REPO / "var" / "tmp" / "team-cases")))
MATERIAL = Path("/Volumes/meow/CyberStudio")
MODEL = os.environ.get("TEAM_CASE_MODEL", "gpt-6.3-astra")
# 宿主不许直接读的：原始研究材料、用户的试用安装、各案例的实验库（研究只经 MCP 做）
RAW = [MATERIAL / x for x in ("F501", "F501_22", "F501_22 2", "F501_replays", "111", "asset", "codex_exports", "11_dialogues",
                              "cyberstudio-demo", "export")]
EFFORT = os.environ.get("TEAM_CASE_EFFORT", "high")

RULES = ("只用 CyberStudio（MCP 服务 cyberstudio）里的工具、数据、技能、经验与研究记录来做，不要直接读平台以外的原始文件，"
         "不要改任何文件。需要专业分工时组织研究团队，让子代理去做，并把协作记在 CyberStudio 里。最后用中文给我结论。")

CASES = {
    "A": {"title": "点火任务失败诊断",
          "prompt": "点火枪已经拿起来了，为什么还点不着？平台里有旧 F501 项目（CyberDex 双手）点火棒的一条策略回放，也有新 F501 项目"
                    "（Apollo + CyberHand）的点火任务与参考动作。请查清楚问题出在哪、证据是什么、下一步该改哪里。" + RULES},
    "B": {"title": "双手拉椅",
          "prompt": "让机器人像示范里一样把椅子拉出来。请检查新 F501 项目里拉椅任务的参考动作做得对不对：双手是不是分别抓住了左右扶手、"
                    "是不是由双手承重、有没有抓靠背或者腿顶椅子、松手以后稳不稳。就算椅子最后的位置是对的，动作机制错了也要指出来。"
                    "告诉我结论和下一步。" + RULES},
    "C": {"title": "搬盒与参考修复",
          "prompt": "旧 F501 项目的双手搬盒，v3c 训练了 5999 轮误差还是偏大。要不要继续加训练轮数？平台里有 v3c 和 v3g 两个版本的策略回放。"
                    "请查清楚原因、给出证据，告诉我下一步该怎么做。" + RULES},
    "A2": {"title": "点火（接着上次）",
           "prompt": "接着上次关于点火枪的研究：如果要修新 F501 的点火参考动作，应该先改哪一段、保留哪些、改完怎么验证没有引入新问题？"
                     "已经查过、已经确认过的不要重复做，也不要再问我。" + RULES},
}

ASSETS = [
    ("ManipulationReplay", "v6i_igniter_1800", "f501-old-v6i-igniter-1800"),
    ("ManipulationReplay", "v3c_box_5999", "f501-old-v3c-box-5999"),
    ("ManipulationReplay", "v3g_box_600", "f501-old-v3g-box-600"),
    ("ScenePackage", None, "f501-apollo"),
    ("TaskDefinition", "01_ignite", "f501-01-ignite"),
    ("TaskDefinition", "02_chair", "f501-02-chair"),
]


def _env(lab: Path) -> dict:
    return {"CYBER_HOME": str(lab / "var"), "CYBER_VAULT": str(lab / "vault")}


def _cyber(lab: Path, *args, check=True) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CYBER_", "CLAUDE", "ANTHROPIC"))} | _env(lab)
    p = subprocess.run([str(CYBER), *args], env=env, capture_output=True, text=True)
    if check and p.returncode:
        raise SystemExit(f"cyber {' '.join(args)} 失败：{p.stderr[-800:]}")
    return p.stdout


def _paths(name: str) -> tuple[Path, Path]:
    return WS_ROOT / name / "ws", LAB_ROOT / name / "lab"


def _ws_when_run(ws: Path) -> Path:
    """会话跑的时候工作区在哪（宿主的转录按这个路径存）：case.json 里记的那个。"""
    try:
        return Path(json.loads((ws / "case.json").read_text())["ws"])
    except (OSError, KeyError, ValueError):
        return ws


def prepare(case: str, cond: str, name: str | None = None) -> str:
    if cond not in ("exp", "noexp"):
        raise SystemExit("条件只能是 exp 或 noexp")
    name = name or f"{case}-{cond}-{datetime.now().strftime('%H%M%S')}"
    ws, lab = _paths(name)
    if ws.exists() or lab.exists():
        raise SystemExit(f"{name} 已经有了")
    ws.mkdir(parents=True)
    lab.mkdir(parents=True)
    _cyber(lab, "--as", "platform", "init")
    _cyber(lab, "--as", "platform", "provider", "setup", "physdiag")
    _cyber(lab, "--as", "platform", "provider", "setup", "research_team", *(["--opt", "experience=0"] if cond == "noexp" else []))
    imports = lab / "imports"
    imports.mkdir()
    for kind, src, ref in ASSETS:
        if kind == "ManipulationReplay":
            spec = imports / f"{src}.json"
            spec.write_text(json.dumps({"replay_dir": str(MATERIAL / "F501_replays" / src),
                                        "mesh_dirs": [str(MATERIAL / "F501_22" / "04_scene" / "meshes")]}))
            path = spec
        elif kind == "ScenePackage":
            path = MATERIAL / "111" / "Studio_F501"
        else:
            path = MATERIAL / "111" / "Studio_F501" / "tasks" / src / "task.json"
        _cyber(lab, "asset", "register", kind, str(path), ref)
    _cyber(lab, "team", "export", "--host", "codex", "--out", str(ws / ".codex" / "agents"))
    env = " ".join(f'{k} = "{v}",' for k, v in _env(lab).items()).rstrip(",")
    (ws / ".codex" / "config.toml").write_text(
        "# 案例工作区的项目级 Codex 配置（scripts/team_case.py 生成）：只接 CyberStudio\n"
        "[mcp_servers.cyberstudio]\n"
        f'command = "{CYBER}"\nargs = ["--session", "codex", "mcp", "serve"]\n'
        f"env = {{ {env} }}\nstartup_timeout_sec = 60\ntool_timeout_sec = 120\n")
    _claude_app(ws, lab)
    (ws / "case.json").write_text(json.dumps({"name": name, "case": case, "condition": cond, "lab": str(lab), "ws": str(ws),
                                              "prepared_at": datetime.now(timezone.utc).isoformat()}, ensure_ascii=False, indent=1))
    print(name)
    return name


def _claude_app(ws: Path, lab: Path) -> None:
    """Claude Code（桌面应用里新建的会话）用的项目级配置：只接这个案例的实验库；只放行 CyberStudio 的工具与子代理，
    终端、写文件、联网、读平台以外的原始材料都不许；记忆采集关掉；钩子把子代理的生灭与调用记进平台的组织观测。"""
    envs = _env(lab)
    (ws / ".mcp.json").write_text(json.dumps({"mcpServers": {"cyberstudio": {
        "command": str(CYBER), "args": ["--session", "claude-code", "mcp", "serve"], "env": envs}}}, indent=1))
    hook = " ".join(f"{k}={v}" for k, v in envs.items()) + f" {CYBER} --session claude-code org observe - --from claude-code"
    run = [{"type": "command", "command": hook, "async": True}]
    settings = {
        "permissions": {"allow": ["mcp__cyberstudio__*", "Agent", "Task", "TodoWrite"],
                        "deny": ["Bash", "Write", "Edit", "NotebookEdit", "WebFetch", "WebSearch",
                                 *(f"{t}({d}/**)" for d in [*RAW, LAB_ROOT] for t in ("Read", "Grep", "Glob"))]},
        "env": {"AI_MEMHUB_NO_CAPTURE": "1"},
        "hooks": {**{e: [{"hooks": run}] for e in ("SessionStart", "SubagentStart", "SubagentStop", "SessionEnd")},
                  "PostToolUse": [{"matcher": "mcp__cyberstudio__.*|Agent|Task", "hooks": run}],
                  "PostToolUseFailure": [{"matcher": "mcp__cyberstudio__.*", "hooks": run}]}}
    (ws / ".claude").mkdir(exist_ok=True)
    (ws / ".claude" / "settings.json").write_text(json.dumps(settings, ensure_ascii=False, indent=1))
    (ws / ".claude" / "settings.local.json").write_text(json.dumps({"enabledMcpjsonServers": ["cyberstudio"]}, indent=1))
    _cyber(lab, "team", "export", "--host", "claude-code", "--out", str(ws / ".claude" / "agents"))
    (ws / "CLAUDE.md").write_text(
        "# 这个文件夹\n\n这是一次 CyberStudio 研究团队实验的工作区。研究只经 MCP 服务 `cyberstudio` 做："
        "数据、回放、任务、能力、技能、经验与研究记录都在那里。不要读共享记忆仓库，也不要读平台以外的原始材料；不要改文件。\n")


def _host(name: str, prompt: str, tag: str) -> int:
    ws, lab = _paths(name)
    out = ws / f"run-{tag}"
    out.mkdir(exist_ok=True)
    (out / "prompt.txt").write_text(prompt)
    tmp = WS_ROOT / "tmp"
    tmp.mkdir(exist_ok=True)
    env = {"HOME": os.environ["HOME"], "USER": os.environ.get("USER", ""), "LOGNAME": os.environ.get("USER", ""),
           "PATH": f"{os.environ['HOME']}/.local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
           "TERM": "xterm-256color", "SHELL": "/bin/zsh", "TMPDIR": str(tmp)}
    cmd = ["codex", "exec", "--json", "--skip-git-repo-check", "-C", str(ws), "-m", MODEL,
           "-c", f'projects."{ws}".trust_level="trusted"', "-c", "agents.max_concurrent_threads_per_session=10",
           "-c", f'model_reasoning_effort="{EFFORT}"', "-s", "read-only", prompt]
    (out / "command.json").write_text(json.dumps(cmd[:-1], ensure_ascii=False))
    t0 = time.time()
    (out / "started.txt").write_text(datetime.now(timezone.utc).isoformat())
    with open(out / "events.jsonl", "w") as ev, open(out / "stderr.txt", "w") as er:
        rc = subprocess.run(cmd, env=env, stdout=ev, stderr=er, stdin=subprocess.DEVNULL, cwd=ws).returncode
    (out / "ended.txt").write_text(datetime.now(timezone.utc).isoformat())
    (out / "result.json").write_text(json.dumps({"exit_code": rc, "wall_s": round(time.time() - t0, 1)}))
    print(f"{name} {tag} exit={rc} {time.time() - t0:.0f}s")
    return rc


def app_brief(name: str, case: str | None = None) -> str:
    """给 App 新会话的第一条消息：就是用户的那句话（与命令行宿主的同一份）。"""
    ws, _ = _paths(name)
    case = case or json.loads((ws / "case.json").read_text())["case"]
    return CASES[case]["prompt"]


def run(name: str) -> int:
    ws, _ = _paths(name)
    case = json.loads((ws / "case.json").read_text())["case"]
    return _host(name, CASES[case]["prompt"], "main")


def followup(name: str, case: str) -> int:
    return _host(name, CASES[case]["prompt"], case)


# ---------------------------------------------------------------------- 汇总
def _ro(db: Path) -> sqlite3.Connection:
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c


def collect(name: str) -> dict:
    ws, lab = _paths(name)
    meta = json.loads((ws / "case.json").read_text())
    out = {"name": name, "case": meta["case"], "condition": meta["condition"], "runs": {}}
    raw_reads = []
    for d in sorted(ws.glob("run-*")):
        tools, cmds, collab, usage, final = {}, [], {}, {}, ""
        for line in (d / "events.jsonl").read_text().splitlines() if (d / "events.jsonl").exists() else []:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            it = e.get("item") or {}
            if e.get("type") == "item.completed":
                if it.get("type") == "mcp_tool_call":
                    tools[it.get("tool")] = tools.get(it.get("tool"), 0) + 1
                elif it.get("type") == "command_execution":
                    cmds.append(it.get("command"))
                elif it.get("type") == "collab_tool_call":
                    collab[it.get("tool")] = collab.get(it.get("tool"), 0) + 1
                elif it.get("type") == "agent_message":
                    final = it.get("text") or final
            if e.get("type") == "turn.completed":
                for k, v in (e.get("usage") or {}).items():
                    if isinstance(v, (int, float)):
                        usage[k] = usage.get(k, 0) + v
        raw_reads += [c for c in cmds if c and str(MATERIAL) in str(c) and "team-cases" not in str(c)]
        res = json.loads((d / "result.json").read_text()) if (d / "result.json").exists() else {}
        out["runs"][d.name] = {"main_thread_mcp_calls": tools, "main_thread_commands": len(cmds), "collab": collab, "usage_main_thread": usage,
                               "wall_s": res.get("wall_s"), "exit_code": res.get("exit_code"), "final_answer": final}
    db = lab / "var" / "cyber.db"
    if db.exists():
        c = _ro(db)
        q = lambda sql, *a: [dict(r) for r in c.execute(sql, a)]  # noqa: E731
        obs = q("SELECT tool, agent_instance, parent_instance, outcome FROM org_observations WHERE trust='platform' AND kind='call.finished'")
        by_agent: dict = {}
        for o in obs:
            k = o["agent_instance"] or "(未知)"
            a = by_agent.setdefault(k, {"parent": o["parent_instance"], "calls": 0, "errors": 0, "tools": {}})
            a["calls"] += 1
            a["errors"] += o["outcome"] == "error"
            a["tools"][o["tool"]] = a["tools"].get(o["tool"], 0) + 1
        out["platform"] = {
            "mcp_calls_total": len(obs), "mcp_errors": sum(o["outcome"] == "error" for o in obs),
            "host_threads": len(by_agent), "threads": by_agent,
            "runs": q("SELECT run_id, title, status FROM runs ORDER BY created_at"),
            "projects": q("SELECT project_id FROM research_projects"),
            "team_agents": q("SELECT instance_id, role_id, role_status, parent_instance, depth FROM team_agents ORDER BY created_at"),
            "delegations": len(q("SELECT 1 FROM team_delegations")), "reports": q("SELECT report_id, instance_id, status FROM team_reports ORDER BY at"),
            "temporary_roles": q("SELECT role_id, status FROM team_roles"),
            "lesson_uses": q("SELECT item_id, verdict, note FROM lesson_uses"),
            "memory_new": q("SELECT item_id, kind, title, status FROM memory_items WHERE principal LIKE 'researcher%'"),
            "lessons_available": c.execute("SELECT COUNT(*) FROM memory_items WHERE kind='lesson'").fetchone()[0],
        }
    out["raw_material_reads"] = raw_reads
    (ws / "collected.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(json.dumps({k: v for k, v in out.items() if k != "runs"} | {"runs": {k: {x: y for x, y in v.items() if x != "final_answer"}
                                                                           for k, v in out["runs"].items()}}, ensure_ascii=False)[:4000])
    return out


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        raise SystemExit(__doc__)
    {"prepare": lambda: prepare(*a[1:4]), "run": lambda: run(a[1]), "followup": lambda: followup(a[1], a[2]),
     "brief": lambda: print(app_brief(a[1], a[2] if len(a) > 2 else None)),
     "collect": lambda: collect(a[1])}[a[0]]()


# ---------------------------------------------------------------------- App 会话：转录 + 实验库
def _transcript_stats(path: Path) -> dict:
    """一份 Claude Code 转录：token（按 assistant 消息去重求和）、工具调用、子代理生成、起止时刻。"""
    usage, tools, seen, t = {}, {}, set(), []
    for line in path.read_text().splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("timestamp"):
            t.append(e["timestamp"])
        m = e.get("message") or {}
        if e.get("type") == "assistant" and isinstance(m, dict):
            mid = m.get("id")
            if mid and mid not in seen:
                seen.add(mid)
                for k, v in (m.get("usage") or {}).items():
                    if isinstance(v, (int, float)):
                        usage[k] = usage.get(k, 0) + v
            for b in m.get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    tools[b["name"]] = tools.get(b["name"], 0) + 1
    return {"usage": usage, "tools": tools, "first": min(t) if t else None, "last": max(t) if t else None}


def collect_app(name: str) -> dict:
    ws, lab = _paths(name)
    proj = Path.home() / ".claude" / "projects" / ("-" + str(_ws_when_run(ws)).strip("/").replace("/", "-").replace(".", "-"))
    mains = sorted(proj.glob("*.jsonl"))
    out = {"name": name, "case": name.split("-")[0], "condition": name.split("-")[1], "host": "claude-code (desktop app)"}
    if mains:
        main = _transcript_stats(mains[0])
        subs = [_transcript_stats(f) for f in sorted((proj / mains[0].stem / "subagents").glob("agent-*.jsonl"))]
        tot = dict(main["usage"])
        for s in subs:
            for k, v in s["usage"].items():
                tot[k] = tot.get(k, 0) + v
        tools = dict(main["tools"])
        for s in subs:
            for k, v in s["tools"].items():
                tools[k] = tools.get(k, 0) + v
        span = [x for s in [main, *subs] for x in (s["first"], s["last"]) if x]
        wall = (datetime.fromisoformat(max(span).replace("Z", "+00:00")) - datetime.fromisoformat(min(span).replace("Z", "+00:00"))).total_seconds()
        out |= {"subagents": len(subs), "tokens": {k: tot.get(k, 0) for k in ("input_tokens", "output_tokens", "cache_read_input_tokens",
                                                                              "cache_creation_input_tokens")},
                "tool_calls": sum(tools.values()), "mcp_calls": sum(v for k, v in tools.items() if k.startswith("mcp__cyberstudio__")),
                "tools": tools, "wall_minutes": round(wall / 60, 1)}
    db = lab / "var" / "cyber.db"
    c = _ro(db)
    q = lambda sql, *a: [dict(r) for r in c.execute(sql, a)]  # noqa: E731
    out |= {
        "runs": q("SELECT run_id, status, json_extract(spec_json, '$.nodes[0].op') op FROM runs ORDER BY created_at"),
        "team_agents": q("SELECT instance_id, role_id, role_status, parent_instance, depth FROM team_agents ORDER BY created_at"),
        "temporary_roles": q("SELECT role_id FROM team_roles"),
        "delegations": len(q("SELECT 1 FROM team_delegations")),
        "reports": q("SELECT report_id, status, (SELECT role_id FROM team_agents a WHERE a.instance_id=r.instance_id) role FROM team_reports r ORDER BY at"),
        "lesson_uses": q("SELECT u.verdict, json_extract(m.links_json, '$.lesson.lesson_id') lesson FROM lesson_uses u "
                         "JOIN memory_items m ON m.item_id=u.item_id"),
        "lessons_new": q("SELECT json_extract(links_json, '$.lesson.lesson_id') lesson, json_extract(links_json, '$.lesson.version') v "
                         "FROM memory_items WHERE kind='lesson' AND principal LIKE 'researcher%'"),
        "memory_new": q("SELECT kind, status, title FROM memory_items WHERE kind!='lesson' AND principal LIKE 'researcher%'"),
        "mcp_errors": c.execute("SELECT COUNT(*) FROM org_observations WHERE trust='platform' AND kind='call.finished' AND outcome='error'").fetchone()[0],
        "host_agents_observed": c.execute("SELECT COUNT(DISTINCT agent_instance) FROM org_observations WHERE agent_instance IS NOT NULL").fetchone()[0],
    }
    (ws / "collected-app.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    return out
