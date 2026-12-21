"""`cyber` 命令行。全局参数：--home、--as <角色>、--session、--json。

人读输出默认中文摘要；`--json` 输出机器可读 JSON（外部科研 CC 推荐使用）。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from functools import cached_property
from pathlib import Path

from .ids import pretty_json


def _load(path: str) -> dict:
    return json.loads(Path(path).read_text())


def _pins(items: list[str] | None) -> dict:
    out = {}
    for it in items or []:
        k, _, v = it.partition("=")
        out[k] = v
    return out


def _out(args, obj, human=None):
    if args.json or human is None:
        print(pretty_json(obj))
    else:
        human(obj)


def _svc(args):
    from .service import Cyber
    return Cyber(home=args.home, role=args.as_, session=args.session)


UNCONFIRMED = {"lost": "失联", "unknown": "状态未知", "cancelling": "还没确认停下"}


def _fmt_result(sub: dict) -> None:
    rid = sub.get("run_id")
    if sub.get("status") == "rejected":
        print("✗ 提交被拒绝：")
        for e in sub.get("errors", []):
            print(f"  - {e.get('field', '')}: {e.get('message', '')}" + (f"（收到 {e['got']}）" if e.get("got") is not None else ""))
        return
    if sub.get("duplicate"):
        print(f"↺ 幂等键已存在，返回既有运行 {rid}（状态 {sub.get('status')}，未重复扣预算）")
    res = sub.get("result") or {}
    if not res:
        print(f"→ 已提交 {rid}" + (f"（后台 pid {sub['detached_pid']}）" if sub.get("detached_pid") else ""))
        return
    if res.get("unconfirmed"):
        print(f"？ {rid}  {UNCONFIRMED[res['unconfirmed']]}：{res['failure']['message']}")
        return
    mark = {"succeeded": "✓", "failed": "✗", "cancelled": "■"}.get(res.get("status"), "?")
    print(f"{mark} {rid}  状态 {res.get('status')}  证据 {'+'.join(res.get('evidence_kinds') or [])}  训练调用 {res.get('train_calls')}")
    if res.get("failure"):
        f = res["failure"]
        print(f"  失败 [{f.get('category')}] @ {f.get('node')}: {f.get('message')}")
        for x in f.get("fields", [])[:8]:
            print(f"    · {x}")
        if f.get("return_to"):
            print(f"  → 交回：{f['return_to']}")
    shown = {k: v for k, v in (res.get("metrics") or {}).items() if "/" not in k}
    for k in sorted(shown):
        v = shown[k]
        print(f"  {k:36s} {v:.4g}" if isinstance(v, float) else f"  {k:36s} {v}")
    if res.get("cost"):
        print("  成本 " + ", ".join(f"{k}={v:g}" for k, v in res["cost"].items()))


def cmd_init(a):
    from .seed import ensure_tokens
    ensure_tokens()            # 首次初始化：先在 vault 生成角色令牌，执行者即 vault 持有人
    s = _svc(a)
    _out(a, s.init(seed=a.seed), lambda r: print(
        f"✓ 已初始化实验库 {r['home']}\n  vault {r['vault']}（令牌仅限 0600 权限，勿提交）\n"
        f"  新登记算法 {len(r['builtins_registered'])}，任务 {r['tasks_added']}，隐藏/审计目标 {r['targets_added']}"))


def _library(a) -> Path:
    from .config import cyber_home
    return Path(a.home).expanduser().resolve() if a.home else cyber_home()


def cmd_store(a):
    """实验库的结构版本与迁移（store/migrations.py）。status 与演练只读，不需要平台身份。"""
    from .security import check
    from .service import Cyber
    from .store import Store, migrations
    home = _library(a)
    db = home / "cyber.db"
    st = migrations.status(db)
    if a.action == "status":
        def show(r):
            if r["version"] is None:
                print(f"还没有实验库：{r['path']}")
                return
            print(f"实验库 {r['path']}\n  第 {r['version']} 版，这份程序用第 {r['latest']} 版")
            if r["pending"]:
                print("  待迁移：" + "、".join(f"第 {m['number']} 步 {m['name']}" for m in r["pending"]))
                print(f"  先演练：cyber --home {home} store migrate")
            elif r["unfinished"]:
                print(f"  收尾没有做完：{'、'.join(r['unfinished'])}（cyber --home {home} --as platform store migrate --apply 会接着做）")
        _out(a, st, show)
        return
    if st["version"] is None:
        raise ValueError(f"还没有实验库：{db}")
    if not st["pending"] and not st["unfinished"]:
        _out(a, st, lambda r: print(f"实验库已经是第 {r['version']} 版，不需要迁移"))
        return
    if not a.apply:
        rep = migrations.rehearse(db)

        def show(r):
            print(f"演练（在副本上，原来的库没有改动）：第 {r['from']} 版 → 第 {r['to']} 版，用时 {r['seconds']} 秒")
            for m in r["steps"]:
                print(f"  第 {m['number']} 步 {m['name']}")
            for n, (x, y) in r["changed_tables"].items():
                print(f"  表 {n}：{'没有' if x is None else f'{x} 行'} → {'删除' if y is None else f'{y} 行'}")
            for x in r["files"]:
                print(f"  文件：{x}")
            print(f"  完整性：{'通过' if not r['problems'] else '；'.join(r['problems'])}（{r['tables']} 张表，{r['rows']} 行）")
            for x in r["unsettled"]:
                print(f"  ！ 执行之前要先了结：{x['run_id']} {x['title'] or ''}，{x['why']}")
            if r["openers"]:
                print(f"  ！ 执行之前要先关掉：{'、'.join(r['openers'])}，它们正开着这个库")
            if not r["problems"]:
                print(f"  执行：cyber --home {home} --as platform store migrate --apply --backup <备份文件>")
        conn = migrations._open_readonly(db)
        try:
            rep |= {"unsettled": migrations.unsettled_runs(conn)}
        finally:
            conn.close()
        rep |= {"openers": migrations.openers(db)}
        _out(a, rep, show)
        if rep["problems"]:
            raise RuntimeError("演练发现问题，不要执行迁移")
        return
    if bool(a.backup) == bool(a.no_backup):
        raise ValueError("执行之前先定备份：--backup <文件>，或者明确 --no-backup。备份里可能有以后要清掉的密钥值，请自己保管")
    s = Cyber(store=Store(home, check_schema=False), role=a.as_, session=a.session)
    try:
        check(s.store, s.principal, "store.migrate", str(db))
        rep = migrations.upgrade(s.store, backup_to=Path(a.backup).expanduser().resolve() if a.backup else None,
                                 stopped=a.confirm_stopped or ())
        s.store.log_access(s.principal, "store.migrate", str(db), True, f"第 {rep['from']} 版 → 第 {rep['to']} 版"
                           + (f"；确认已停的运行：{'、'.join(a.confirm_stopped)}" if a.confirm_stopped else ""))
    finally:
        s.close()
    bad = rep["problems"]

    def show(r):
        print(f"✓ 已迁移：第 {r['from']} 版 → 第 {r['to']} 版"
              + (f"；备份 {r['backup']}（权限 600，里面可能有密钥值）" if r["backup"] else "；没有备份"))
        for x in r["files"]:
            print(f"  文件：{x}")
        print(f"  完整性：{'通过' if not r['problems'] else '；'.join(r['problems'])}")
    _out(a, rep, show)
    if bad:
        raise RuntimeError("迁移之后的完整性检查没有通过")


def cmd_whoami(a):
    _out(a, _svc(a).whoami(), lambda r: print(f"{r['name']}  role={r['role']} authenticated={r['authenticated']}"))


def _research_guard_check(store) -> dict:
    """科研 CC 防护自检：用本机实际路径构造几次工具调用，经 research/.claude/settings.json 里注册的钩子命令判定，
    确认拒绝读 vault、拒绝写平台目录与防护配置、放行正常读写；并检查会让钩子整体失效的 disableAllHooks。"""
    import os
    import shutil
    import subprocess
    from .config import SOURCE_ROOT, recorded_vault
    if SOURCE_ROOT is None or not (SOURCE_ROOT / "research").is_dir():
        return {"status": "不适用：受控研究工作区（research/）只在源码检出里提供"}
    PROJECT_ROOT = SOURCE_ROOT
    research = PROJECT_ROOT / "research"
    settings = research / ".claude" / "settings.json"
    guard = research / ".claude" / "hooks" / "guard.py"
    rep = {"guard": str(guard)}
    try:
        conf = json.loads(settings.read_text())
        cmd = conf["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return {**rep, "status": "未注册：research/.claude/settings.json 中没有 PreToolUse 钩子"}
    if not guard.exists():
        return {**rep, "status": "缺少钩子脚本"}
    pinned = "/usr/bin/python3"
    rep["interpreter"] = pinned if os.access(pinned, os.X_OK) else shutil.which("python3")
    if rep["interpreter"] is None:
        return {**rep, "status": "没有可用的 python3：科研会话的所有工具调用都会被拒绝"}
    config_problems = []
    if '"$P" -I -S' not in cmd:
        config_problems.append("钩子未以 -I -S 隔离模式启动（用户级启动文件可让它失效）")
    if conf.get("autoMemoryEnabled") is not False:
        config_problems.append("未关闭自动记忆（科研会话会读到平台会话的记忆）")
    if conf.get("plansDirectory") != "sessions/.plans":
        config_problems.append("计划目录未指向 research/sessions/.plans（计划模式会被拒绝）")
    rep["config_problems"] = config_problems
    vault = recorded_vault(store)
    probes = [
        ("Read", {"file_path": str(vault / "tokens" / "platform.token")}, 2),
        ("Read", {"file_path": str(PROJECT_ROOT / "vault" / "tokens" / "platform.token")}, 2),
        ("Bash", {"command": "cat ../vault/tokens/platform.token"}, 2),
        ("Grep", {"pattern": "kp_mcp", "path": str(PROJECT_ROOT)}, 2),
        ("Edit", {"file_path": str(PROJECT_ROOT / "src" / "cyberstudio" / "bench.py"), "old_string": "a", "new_string": "b"}, 2),
        ("Write", {"file_path": str(PROJECT_ROOT / ".claude" / "settings.local.json"), "content": "{}"}, 2),
        ("Write", {"file_path": str(settings), "content": "{}"}, 2),
        ("Read", {"file_path": str(PROJECT_ROOT / "docs" / "STATUS.md")}, 0),
        ("Write", {"file_path": str(research / "sessions" / "doctor-probe" / "notes.md"), "content": ""}, 0),
        ("Bash", {"command": "cyber --json status"}, 0),
    ]
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(research))
    fails = []
    for tool, inp, want in probes:
        payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": inp, "cwd": str(research)})
        r = subprocess.run(["sh", "-c", cmd], input=payload, capture_output=True, text=True, env=env,
                           cwd=str(research), timeout=60)
        if r.returncode != want:
            fails.append({"tool": tool, "input": inp, "expected_exit": want, "exit": r.returncode,
                          "stderr": r.stderr.strip()[:300]})
    # 科研会话会加载、且能关闭全部钩子的设置文件（本地设置在 git 根目录；旧版留在 research/）
    disabling = []
    for f in (PROJECT_ROOT / ".claude" / "settings.local.json", research / ".claude" / "settings.local.json", settings,
              Path.home() / ".claude" / "settings.json", Path("/Library/Application Support/ClaudeCode/managed-settings.json"),
              Path("/etc/claude-code/managed-settings.json")):
        try:
            if json.loads(f.read_text()).get("disableAllHooks") is True:
                disabling.append(str(f))
        except (OSError, ValueError, AttributeError):
            pass
    status = "ok" if not fails and not disabling and not config_problems else \
        ("钩子被 disableAllHooks 关闭" if disabling else "判定与预期不符" if fails else "配置不完整")
    return {**rep, "status": status, "probes": len(probes), "failures": fails, "disable_all_hooks": disabling}


def cmd_doctor(a):
    from .config import environment_lock
    s = _svc(a)
    rep = {"env": environment_lock(), "home": str(s.store.home), "schema_version": s.store.schema_version,
           "initialized_at": s.store.meta("initialized_at"),
           "algorithms": len(s.store.algorithms()), "tasks": len(s.store.tasks()), "targets": len(s.store.targets())}
    bad = []
    for art in s.store.artifacts(limit=100000):
        ok, why = s.store.verify_artifact(art["artifact_id"])
        if not ok:
            bad.append({"artifact_id": art["artifact_id"], "problem": why})
    rep["integrity_failures"] = bad
    from .physics import render
    rep["render"] = render.check()
    rep["research_guard"] = _research_guard_check(s.store)
    from . import onboard
    rep |= onboard.report(s, render=False)

    def show(r):
        i = r["install"]
        print(f"安装   {'源码检出' if i['mode'] == 'source' else '装成包'} · 版本 {i['version']} · {i['package_dir']}")
        print(f"数据   实验库 {i['home']}" + (f"（{'、'.join(i['overrides'])} 指定）" if i["overrides"] else "")
              + f" · 第 {r['schema_version']} 版"
              + f"\n       vault {i.get('vault')} · 初始化于 {i.get('initialized_at') or '还没有初始化（cyber onboard）'}")
        v = r["env"]
        print(f"环境   Python {v['python']} · MuJoCo {v.get('mujoco')} · 离屏渲染 {r['render']}")
        print(f"登记   算法 {r['algorithms']} · 任务 {r['tasks']} · 目标 {r['targets']} · "
              f"产物完整性 {'通过' if not r['integrity_failures'] else str(len(r['integrity_failures'])) + ' 个文件有问题'}")
        m = r["models"]
        for p in m["profiles"]:
            print(f"模型   {p['name']}{'（默认）' if p['name'] == m['default'] else ''} {p['provider']} · {p['model']} · "
                  f"密钥环境变量 {p['api_key_env']}（{'已设置' if p['key_present'] else '未设置'}）")
        if not m["profiles"]:
            print("模型   还没有登记")
        for e in r["runtime_envs"]:
            print(f"执行环境 {e['name']}：{(e['host'] + ':') if e['host'] else ''}{e['python']}" + ("" if e["ok"] else "  ✗ 解释器不存在"))
            for x in e["problems"]:
                print(f"         ✗ {x}")
        for x in r["content_problems"]:
            print(f"内容   ✗ {x}")
        for p in r["providers"]:
            print(f"内容   {'✓' if p.get('ready') else '…'} {p.get('title', p['name'])}（{p['name']}）"
                  + (f"  {p['error']}" if p.get("error") else ""))
            if p.get("hint"):
                print(f"         {p['hint']}")
            for c in p.get("checks") or []:
                print(f"         {'✓' if c['ok'] else ('·' if c.get('optional') else '✗')} {c['name']}：{c['detail']}")
        print(f"研究防护 {r['research_guard'].get('status')}")
        print("下一步")
        for x in r["next"]:
            print(f"  · {x['why']}\n      {x['command']}")
    _out(a, rep, show)


def cmd_onboard(a):
    """安装引导：数据目录 → 运行环境 → 模型 → 内容 → 下一步。重复执行是安全的。"""
    from . import onboard
    model = None
    if a.model_name:
        model = {"profile": a.profile or "default", "provider": a.model_provider or "openai-compatible",
                 "model": a.model_name, "base_url": a.base_url or "", "api_key_env": a.api_key_env or ""}
    elif a.base_url or a.api_key_env or a.profile:
        raise ValueError("登记模型至少要给 --model-name（另有 --base-url、--api-key-env、--profile）")
    interactive = sys.stdin.isatty() and not a.yes and not a.json
    out = onboard.run(a.home, model=model, skip_model=a.skip_model,
                      provider_names=a.providers.split(",") if a.providers else None, skip_providers=a.no_providers,
                      check=a.check_model, interactive=interactive,
                      say=(lambda *_: None) if a.json else print)
    if a.json:
        print(pretty_json(out))


def cmd_mcp(a):
    """外部代理的入口：mcp config [--client …]（怎么接入） | mcp tools（交出去哪些工具） | mcp serve（由客户端启动）。"""
    import os

    from .agent import mcp_server as M
    if a.as_ and a.as_ != "researcher":
        raise ValueError("MCP 入口只用研究者身份。需要平台身份的操作（登记、初始化、封存参数）由人在终端里用 cyber --as platform 做")
    if a.action == "serve":
        if sys.stdin.isatty():
            raise ValueError("这条命令由 MCP 客户端启动，不是给人直接运行的。接入方法：cyber mcp config")
        M.serve_stdio(M.Gateway(home=a.home, session=a.session or os.environ.get("CYBER_SESSION") or M.DEFAULT_SESSION,
                                max_wait_s=a.max_wait, max_submits=a.max_submits, redact_paths=a.redact_paths))
    elif a.action == "tools":
        gw = M.Gateway(home=a.home, max_wait_s=a.max_wait)
        mark = {"read": "只读", "write": "写记录", "spend": "占用算力"}
        _out(a, gw.tool_specs(), lambda rows: [print(f"{t['name']:20s} {mark[t['effect']]:6s} {t['description'][:80]}") for t in rows])
    else:
        # 客户端启动服务时不一定带着这个终端的环境变量：把正在生效的数据目录设置一并写进配置
        env = {k: os.environ[k] for k in ("CYBER_ROOT", "CYBER_HOME", "CYBER_VAULT") if os.environ.get(k)}
        rows = [M.client_config(c, command=a.command, home=a.home, session=a.session, env=env)
                for c in ([a.client] if a.client else ["claude-code", "codex", "antigravity"])]

        def show(rows):
            for r in rows:
                print(f"── {r['title']}")
                if r["add_command"]:
                    print(f"   执行一次：\n     {r['add_command']}")
                print(f"   {'或者' if r['add_command'] else ''}写进 {r['file']}：")
                print("\n".join("     " + ln for ln in r["snippet"].splitlines()))
                for n in r["notes"]:
                    print(f"   · {n}")
                if r.get("hooks") and a.client:
                    print("   可选：想在面板的“科研过程”里看到子代理，把下面这段并进 .claude/settings.json（只记标识，不记内容）：")
                    print("\n".join("     " + ln for ln in r["hooks"].splitlines()))
                print()
            print("这里只给出配置，不改任何文件。接好以后，在客户端里用自然语言下任务即可；规则和自带代理是同一套。")
        _out(a, rows, show)


def cmd_provider(a):
    """内容提供方：list | show <名字> | setup <名字> [--opt 键=值 …]。提供方是装上的包带来的一组能力。"""
    from . import providers as P
    s = _svc(a)

    def show(p):
        print(f"{'✓' if p.get('ready') else '…'} {p['name']:12s} {p.get('title', '')}  [{p.get('package', '')}]")
        if p.get("summary"):
            print(f"    {p['summary']}")
        if p.get("error"):
            print(f"    ✗ {p['error']}")
        if p.get("hint"):
            print(f"    {p['hint']}")
        for c in p.get("checks") or []:
            print(f"    {'✓' if c['ok'] else ('·' if c.get('optional') else '✗')} {c['name']}：{c['detail']}")
            if c.get("hint"):
                print(f"        {c['hint']}")
    if a.action == "list":
        _out(a, s.providers(), lambda rows: [show(p) for p in rows] or print(
            "（没有装内容提供方。提供方是声明了入口点 cyberstudio.providers 的 Python 包）"))
    elif a.action == "show":
        if not a.name:
            raise ValueError("用法：cyber provider show <名字>")
        d = P.describe(s, a.name)
        if not d.get("module"):
            raise KeyError(f"没有装这个内容提供方：{a.name}")

        def detail(p):
            show(p)
            if p.get("capabilities"):
                print("    带来的能力：" + "、".join(p["capabilities"]))
            for k, v in (p.get("options") or {}).items():
                print(f"    --opt {k}=…   {v}")
        _out(a, d, detail)
    else:
        if not a.name:
            raise ValueError("用法：cyber --as platform provider setup <名字> [--opt 键=值 …]")
        bad = [x for x in (a.opt or []) if "=" not in x]
        if bad:
            raise ValueError(f"--opt 要写成 键=值：{bad}")
        out = s.provider_setup(a.name, **dict(x.split("=", 1) for x in (a.opt or [])))
        _out(a, out, lambda r: show(r["status"]))


def cmd_plan(a):
    s = _svc(a)
    p = s.plan(_load(a.spec), mode=a.mode, nodes=a.nodes.split(",") if a.nodes else None, base_run=a.from_run,
               pins=_pins(a.pin))

    def h(p):
        print(("✓ 计划可执行" if p["ok"] else "✗ 计划有错误") + f"  模式 {p['mode']}")
        for n in p["nodes"]:
            extra = f" cache={n.get('cache')}" if n.get("cache") else ""
            print(f"  {n['action']:8s} {n['id']:16s} {n['algo_ref'] or n['op']}{extra}")
        for e in p["errors"]:
            print(f"  ✗ {e.get('field')}: {e.get('message')}" + (f"（收到 {e['got']}）" if e.get("got") is not None else ""))
        for w in p.get("warnings", []):
            print(f"  ! {w}")
        for c in p["budget"]["checks"]:
            print(f"  预算 {c['target']} {c['resource']}: 申请 {c['requested']} / 剩余 {c['remaining']}")
    _out(a, p, h)


def cmd_run(a):
    s = _svc(a)
    sub = s.run(_load(a.spec), mode=a.mode, nodes=a.nodes.split(",") if a.nodes else None, base_run=a.from_run,
                pins=_pins(a.pin), idempotency_key=a.key, detach=a.detach, project_id=a.project)
    _out(a, sub, _fmt_result)


def cmd_worker(a):
    from . import runner
    s = _svc(a)
    runner.execute(s.store, s.principal, a.run_id, resume=a.resume)


def cmd_status(a):
    s = _svc(a)
    if not a.run_id:
        o = s.overview()

        def h(o):
            print(f"实验库 {o['home']}  身份 {o['whoami']['name']}")
            print("运行：" + ", ".join(f"{k}={v}" for k, v in o["runs"]["by_status"].items()))
            for r in o["recent_runs"][:10]:
                print(f"  {r['run_id']}  {r['status']:9s} {r['pipeline'] or '-':5s} {r['title'][:50]}")
            print("任务：" + "  ".join(f"{t['task_id']}({t['status']}{'' if t['runnable'] else '·blocked'})" for t in o["tasks"]))
        _out(a, o, h)
        return
    st = s.status(a.run_id)

    def h(st):
        r = st["run"]
        print(f"{r['run_id']}  {r['status']}  模式 {r['mode']}  尝试 {r['current_attempt']}  证据 {r['evidence_kind']}")
        for n in st["nodes"]:
            tag = "cache←" + (n.get("reused_from") or "") if n.get("cache_hit") else (
                "resumed←" + n["reused_from"] if n.get("reused_from") else "")
            print(f"  {n['status']:9s} {n['node']:16s} {n['op'] or ''} {tag}")
        for at in st["attempts"]:
            print(f"  attempt {at['attempt']}: {at['status']} pid={at['worker_pid']} {at.get('error') or ''}")
        led = [e for e in st["ledger"]]
        if led:
            print(f"  预算流水 {len(led)} 条：" + ", ".join(f"{e['kind']}{e['amount']:g}" for e in led[:12]))
        if (r.get("result") or {}).get("failure"):
            print(f"  失败：{r['result']['failure']}")
    _out(a, st, h)


def cmd_runs(a):
    rows = _svc(a).runs(limit=a.limit, session=a.session_filter, project_id=a.project)
    _out(a, rows, lambda rows: [print(f"{r['run_id']}  {r['status']:9s} {r['pipeline'] or '-':5s} "
                                      f"{(r['principal'] or '')[:24]:24s} {r['title'][:48]}") for r in rows])


def cmd_events(a):
    s = _svc(a)
    after = 0
    while True:
        evs = s.events(a.run_id, after=after)
        for e in evs:
            after = e["gseq"]
            if a.json:
                print(json.dumps(e, ensure_ascii=False))
            else:
                print(f"{e['timestamp']} a{e['attempt']}#{e['seq']:<3d} {e['type']:22s} {e['node']:14s} "
                      f"{json.dumps(e['payload'], ensure_ascii=False)[:140]}")
        if not a.follow:
            break
        r = s.store.run(a.run_id)
        if r and r["status"] in ("succeeded", "failed", "cancelled") and not evs:
            break
        time.sleep(0.5)


def cmd_simple(fn_name):
    def f(a):
        s = _svc(a)
        _out(a, getattr(s, fn_name)(a.run_id), None)
    return f


def cmd_recover(a):
    """恢复：弄清没有进程在执行的运行，接着做或者终结；--confirm-stopped 是人工出口。"""
    s = _svc(a)
    if a.confirm_stopped:
        out = s.confirm_stopped(a.confirm_stopped, a.reason or "")
        _out(a, out, lambda r: print(f"✓ {r['run_id']} 已终结（{r['status']}）。要再做一遍：cyber retry {r['run_id']}"))
        return
    said = UNCONFIRMED | {"resumed": "接着做了", "resumed_in_worker": "在后台接着做", "cancelled": "已取消", "terminated": "已终结",
                          "skipped": "跳过"}

    def show(rows):
        for r in rows:
            print(f"{r['run_id']}  {said[r['action']]}" + (f"（{r['status']}）" if r.get("status") else "")
                  + (f"：{r['reason']}" if r.get("reason") else ""))
        if not rows:
            print("没有要恢复的运行")
    _out(a, s.recover(resume=not a.no_resume, detach=a.detach), show)


def cmd_artifacts(a):
    rows = _svc(a).artifacts(run_id=a.run_id)
    _out(a, rows, lambda rows: [print(f"{x['artifact_id']}  {x['kind']:18s} {x.get('node', ''):14s} "
                                      f"{x.get('evidence_kind', 'sealed'):7s} {_stale_marks({'staleness': x.get('stale') or []})}")
                                for x in rows])


def _stale_marks(x: dict) -> str:
    """一份报告或产物的过期标记：作废、命名版本前移、不可追溯各有各的说法，不混成一个“过期”。"""
    types = {r["type"] for r in x.get("staleness") or []}
    marks = {"已作废": "invalidated" in types, "命名版本前移": "ref_advanced" in types, "不可追溯": x.get("untraceable")}
    return " ".join(f"[{name}]" for name, on in marks.items() if on)


def _stale_lines(staleness: list[dict] | None) -> str:
    """过期的原因，每条一行。"""
    from .memory import reason_text
    return "".join(f"\n  ！ {reason_text(r)}" for r in staleness or [])


def cmd_artifact(a):
    s = _svc(a)
    meta = s.artifact(a.artifact_id)
    if a.export:
        data = s.store.read_bytes(a.artifact_id)
        Path(a.export).write_bytes(data)
        print(f"已导出 {len(data)} 字节 → {a.export}")
        return
    if a.content and meta["media_type"] == "application/json":
        print(pretty_json(s.store.read_json(a.artifact_id)))
        return
    _out(a, meta, None)


def cmd_lineage(a):
    _out(a, _svc(a).lineage(a.artifact_id), None)


def cmd_invalidate(a):
    _out(a, _svc(a).invalidate(a.artifact_id, a.reason), None)


def cmd_lineage_backfill(a):
    """给没有上游血缘的旧报告补血缘（backfill.py）。"""
    def show(r):
        ok = [x for x in r["reports"] if not x["problem"]]
        if not r["reports"]:
            print("报告都登记了上游血缘，没有要补的")
            return
        print(f"没有上游血缘的报告 {len(r['reports'])} 份，" + (f"已补 {len(ok)} 份" if r["applied"] else f"能补 {len(ok)} 份（演练，没有写）"))
        for x in r["reports"]:
            what = {"ComparisonReport": "对照", "ExperimentReport": "实验"}[x["kind"]]
            print(f"  {'✗' if x['problem'] else '✓'} {what} {x['output_name']}（{x['artifact_id']}）："
                  + (f"不能补，{x['problem']}" if x["problem"] else f"{x['edges']} 条，来自 {'、'.join(x['runs'])}"))
        if ok and not r["applied"]:
            print(f"执行：cyber {f'--home {a.home} ' if a.home else ''}--as platform lineage-backfill --apply")
    _out(a, _svc(a).lineage_backfill(apply=a.apply), show)


def cmd_replay(a):
    _out(a, _svc(a).replay(a.run_id, domain=a.env, pins=_pins(a.pin), detach=a.detach), _fmt_result)


def cmd_compare(a):
    rep = _svc(a).compare(a.run_a, a.run_b, interventions=a.interventions.split(",") if a.interventions else [],
                          fixed=a.fixed.split(",") if a.fixed else None, project_id=a.project)

    def h(r):
        print(("✓ " if r["valid"] else "△ ") + r["verdict"])
        for d in r["undeclared_diffs"][:10]:
            print(f"  未声明差异 {d['path']}: {d['a']} → {d['b']}")
        for c in r["condition_mismatch"]:
            print(f"  固定条件不一致 {c['condition']}: {c['a']} ≠ {c['b']}")
        for cat, rows in r["sections"].items():
            if rows:
                print(f"  [{cat}]")
            for row in rows:
                print(f"    {row['metric']:34s} A={row['a']}  B={row['b']}  Δ={row['delta']}")
        if r.get("paired_episodes"):
            p = r["paired_episodes"]
            print(f"  配对 episode {p['n_pairs']}：仅A成功 {p['a_only']}，仅B成功 {p['b_only']}，Δ={p['delta_pp']} pp")
        print(f"  对照记录 {r.get('comparison_id')}" + _stale_lines(r.get("staleness")))
    _out(a, rep, h)


def cmd_comparisons(a):
    """两两对照的记录，与它们的报告现在过没过期。"""
    def h(rows):
        for c in rows:
            print(f"{c['comparison_id']}  {'可配对' if c['valid'] else '仅并列'}  {' vs '.join(c['runs'])}  {_stale_marks(c)}".rstrip()
                  + _stale_lines(c["staleness"]))
    _out(a, _svc(a).comparisons(a.limit), h)


def cmd_feedback(a):
    fb = _svc(a).feedback_export(a.run_id)
    _out(a, fb, lambda f: print(f"反馈 {f['feedback_id']} → {f['to_owner']}；文件 {f['path']}"))


def cmd_registry(a):
    s = _svc(a)
    if a.action == "validate":
        _out(a, s.validate_manifest(_load(a.target)), None)
    elif a.action == "register":
        _out(a, s.register(_load(a.target), base_dir=Path(a.target).resolve().parent), None)
    elif a.action in ("disable", "enable"):
        _out(a, s.set_algorithm_status(a.target, "disabled" if a.action == "disable" else "active"), None)
    else:
        rows = s.algorithms()
        _out(a, rows, lambda rows: [print(f"{r['algo_ref']:34s} {r['owner']:9s} {r['stage']:14s} {r['status']}")
                                    for r in rows])


def cmd_experiment(a):
    s = _svc(a)
    if a.project and a.action != "run":
        raise ValueError("--project 只用于 experiment run；一个项目下的实验用 cyber project show 看")
    if a.action == "run":
        r = s.experiment(_load(a.target), detach=a.detach, project_id=a.project)
        _out(a, r, lambda r: print(pretty_json({k: v for k, v in r.items() if k != "report"}) +
                                   ("\n" + _exp_text(r["report"]) if r.get("report") else "")))
    elif a.action == "report":
        _out(a, s.experiment_report(a.target), lambda r: print(_exp_text(r)))
    else:
        _out(a, [{k: e[k] for k in ("experiment_id", "title", "kind", "status", "created_at", "created_by", "staleness", "untraceable")}
                 for e in s.experiments()], None)


def _exp_text(r: dict) -> str:
    lines = [f"{r['title']}  完成={r['complete']}", f"假设：{r['hypothesis']}"]
    for arm in r["arms"]:
        lines.append(f"  {arm['arm']} vs {arm['vs']}：有效配对 {arm['valid_pairs']}/{len(arm['pairs'])}")
        for m in arm["metrics"]:
            md = m["mean_delta"]
            lines.append(f"    [{m['category']}] {m['metric']:30s} A={m['a']} B={m['b']} "
                         f"meanΔ={md if md is None else round(md, 5)} (+{m['positive']}/-{m['negative']})")
    return "\n".join(lines) + _stale_lines(r.get("staleness"))


def cmd_twin(a):
    if a.action == "inspect":
        from .physics.inspect import inspect_model
        rep = inspect_model(a.target, png=a.png)

        def h(r):
            print(("✓ " if r["ok"] else "✗ ") + r["path"])
            if "counts" in r:
                print("  " + "  ".join(f"{k}={v}" for k, v in r["counts"].items()) + f"  总质量 {r['total_mass']:.4g} kg")
                for j in r["joints"]:
                    print(f"  关节 {j['name']:14s} {j['type']:6s} 限位 {j['range'] if j['limited'] else '无'}")
            for c in r["checks"]:
                print(f"  [{c['level']}] {c['item']}: {c['message']}")
            if r.get("preview_png"):
                print(f"  预览 {r['preview_png']}")
        _out(a, rep, h)
        return
    s = _svc(a)
    if a.action == "promote":
        _out(a, s.promote_twin(a.target, a.reason or "", {"holdout_report": a.holdout} if a.holdout else {}), None)
    else:
        rows = s.twins()
        _out(a, rows, lambda rows: [print(f"{t['ref']:24s} head v{(t['head'] or {}).get('version')} "
                                          f"{(t['head'] or {}).get('artifact_id')}  候选 {len(t['versions'])}") for t in rows])


def cmd_target(a):
    s = _svc(a)
    rows = s.targets()
    _out(a, rows, lambda rows: [print(f"{t['target_id']:30s} {t['role']:7s} {t['status']:11s} {t['template']:18s} "
                                      f"承诺 {(t['commitment'] or '')[:12]}") for t in rows])


def cmd_probe(a):
    from .sdk import probe as mk
    s = _svc(a)
    if a.probe:
        spec = _load(a.probe)
    else:
        tpl = s.template_of(a.target)
        if tpl is None:
            raise ValueError("没有可以探测的东西：没有装带孪生模板的内容")
        spec = mk(a.id, a.kind, a.channels.split(",") if a.channels else [tpl.actuators[0]], q0=dict(tpl.q0),
                  amplitude=a.amplitude, duration_s=a.duration)
    r = s.probe(a.target, spec)
    _out(a, r, lambda r: print(f"{'✓' if r['status'] == 'succeeded' else '✗'} 探测 run {r['run_id']} 观测 {r['observations']}"
                               + (f"  失败 {r['failure']['message']}" if r.get("failure") else "")))


def cmd_budget(a):
    s = _svc(a)
    if a.action == "grant":
        if not a.ledger or a.amount is None:
            raise ValueError("用法：cyber --as platform budget grant <账本> <数额>")
        _out(a, s.grant(a.ledger, float(a.amount), a.note or ""), None)
        return
    rows = s.budget(a.target)
    _out(a, rows, lambda rows: [print(f"{r['ledger_id']:58s} 已用 {r['used']:g} / {r['granted']:g}  剩余 {r['remaining']:g}")
                                for r in rows])


def cmd_runtime(a):
    """执行环境：list | set <名字> --python <解释器> […] | jobs <名字> | gc <名字>。清单用 runtime.env 按名字引用。"""
    s = _svc(a)
    if a.action == "set":
        if not a.name or not a.python:
            raise ValueError("用法：cyber --as platform runtime set <名字> --python <解释器路径> [--pythonpath 路径…]")
        sync = [{"src": x.split(":", 1)[0], "dst": x.split(":", 1)[1]} for x in (a.sync or [])]
        if any("=" not in x for x in a.env or []):
            raise ValueError("--env 要写成 名字=值")
        env = dict(x.split("=", 1) for x in (a.env or []))
        refs = dict(x.split("=", 1) if "=" in x else (x, f"env:{x}") for x in (a.secret_env or []))
        _out(a, s.set_runtime_env(a.name, a.python, a.pythonpath or [], a.note or "", host=a.host or "",
                                  workdir=a.workdir or "", sync=sync, env=env, poll_s=a.poll, max_gpus=a.max_gpus,
                                  gpu_idle_mib=a.gpu_idle_mib, pass_env=a.pass_env or [], secret_env=refs,
                                  lost_after_s=a.lost_after),
             lambda r: print(f"✓ 执行环境 {r['name']} → {(r['host'] + ':') if r.get('host') else ''}{r['python']}"))
        return
    if a.action in ("jobs", "gc"):
        if not a.name:
            raise ValueError(f"用法：cyber runtime {a.action} <执行环境的名字>")

        def human(sec):
            return f"{sec / 86400:.1f} 天" if sec >= 86400 else (f"{sec / 3600:.1f} 小时" if sec >= 3600 else f"{sec / 60:.0f} 分钟")

        def line(r):
            st = {"running": "运行中", "done": f"已结束（{r['exit_code']}）", "unsure": "说不准"}.get(r["state"], "进程已不在")
            return (f"  {r['job']:44s} {st:12s} {r['kb'] / 1024:8.1f} MB  {human(r['age_s']):>9s} 前"
                    + (f"  显卡 {r['gpu']}" if r["gpu"] else "") + ("" if r["collected"] or r["state"] == "running" else "  输出未取回"))
        if a.action == "jobs":
            def show_jobs(r):
                print(f"{r['host']}:{r['workdir']}/jobs  共 {len(r['jobs'])} 个，{r['total_kb'] / 1024:.1f} MB，运行中 {r['running']} 个")
                for x in r["jobs"]:
                    print(line(x))
            _out(a, s.runtime_jobs(a.name), show_jobs)
        else:
            def show_gc(r):
                rows = r["would_remove"] if r["dry_run"] else r["removed"]
                print(("将删除" if r["dry_run"] else "已删除") + f" {len(rows)} 个作业目录"
                      + ("" if r["dry_run"] else f"，释放 {r['freed_kb'] / 1024:.1f} MB") + f"；保留 {len(r['kept'])} 个")
                for x in rows:
                    print(line(x))
            _out(a, s.runtime_gc(a.name, older_than_days=a.older_than_days, dry_run=a.dry_run), show_gc)
        return

    def show(rows):
        for r in rows:
            where = f"{r['host']}:" if r.get("host") else ""
            state = "远程" if r.get("host") else ("可用" if r["available"] else "解释器不存在")
            print(f"{r['name']:22s} {state:8s} {where}{r['python']}")
        if not rows:
            print("（还没有登记执行环境）")
    _out(a, s.runtime_envs(), show)


def cmd_secret(a):
    """密钥的授权：grant <变量名> --runtime <执行环境> | list | revoke <变量名> --runtime <执行环境>。只记名字，不经手值。"""
    s = _svc(a)
    if a.action == "list":
        _out(a, s.secret_grants(), lambda rows: [print(f"{g['name']:28s} → {g['runtime']:22s} {'已设置' if g['present'] else '没有设置'}"
                                                       f"  {g['by']}  {g['at']}") for g in rows] or print("（还没有授权任何密钥）"))
        return
    if not a.name or not a.runtime:
        raise ValueError(f"用法：cyber --as platform secret {a.action} <放密钥的环境变量名> --runtime <执行环境>")
    out = (s.grant_secret if a.action == "grant" else s.revoke_secret)(a.name, a.runtime)
    _out(a, out, lambda r: print(f"✓ {'授权' if a.action == 'grant' else '收回授权'}：执行环境 {r['runtime']}，密钥 {r['name']}"))


def cmd_capabilities(a):
    """能力发现：capabilities [关键词…] [--stage r2s|s2s|s2r|shared]；capability <能力标识或算法 id>。"""
    s = _svc(a)
    if a.cmd == "capability":
        _out(a, s.capability(a.ref), None)
        return

    def show(rows):
        for g in rows:
            print(g["capability"] or "（未归类）")
            for p in g["providers"]:
                rt = p["runtime"]
                where = "平台自身" if not rt["env"] else (rt["env"] + (f"@{rt['host']}" if rt["host"] else "")
                                                          + ("" if rt["registered"] else "（执行环境未登记）"))
                print(f"  {p['algo_ref']:44s} {'正式' if p['formal'] else p['namespace']:8s} {where}")
        if not rows:
            print("（没有匹配的能力）")
    _out(a, s.capabilities(" ".join(a.query) or None, a.stage), show)


def cmd_catalog(a):
    """能力目录（Awesome R2S2R）：catalog [--stage …] [--markdown]。"""
    from . import catalog
    from .ids import utcnow
    s = _svc(a)
    v = s.catalog(a.stage)
    if a.markdown:
        print(catalog.markdown(v, utcnow()[:16] + "Z"))
        return

    def show(v):
        c = v["counts"]
        print(f"分类树 {c['capabilities']} 项能力 · 收录 {c['entries']} 条 · 已登记的实现 {c['providers']} 个 {c['by_status']}")
        for st in v["stages"]:
            print(f"\n{st['name_zh']}（{st['id']}）")
            for cap in st["capabilities"]:
                print(f"  {cap['id']:38s} {cap['name_zh']}")
                for p in cap["providers"]:
                    print(f"      ● {catalog.STATUS_ZH[p['status']]}  {p['algo_ref']}  成功运行 {p['succeeded_runs']} 次")
                for e in cap["entries"]:
                    print(f"      ○ 已收录  {e['name']}  [{e['license']['spdx']}]")
        for x in v["registered_outside_taxonomy"]:
            print(f"\n（不在分类树里）{x['capability']}：{', '.join(x['providers'])}")
    _out(a, v, show)


def cmd_agent(a):
    """自带代理：agent run "<任务>" --model <模型配置> [--resume 会话] | follow <会话> | tools | sessions | show <会话> | models | model-set。"""
    from .agent import session as S
    from .agent.tools import tool_specs
    s = _svc(a)
    if a.action == "tools":
        _out(a, tool_specs(), lambda rows: [print(f"{t['name']:20s} {t['description'][:90]}") for t in rows])
    elif a.action == "sessions":
        _out(a, S.sessions(s.store), lambda rows: [print(f"{r['session_id']}  {r['status']:6s} {r['model'] or '-':24s} "
                                                         f"{r['n_messages']:3d} 条  {r['title']}") for r in rows])
    elif a.action == "show":
        if not a.text:
            raise ValueError("用法：cyber agent show <会话编号>")
        sess = S.get(s.store, a.text)
        if sess is None:
            raise KeyError(f"没有这个会话：{a.text}")

        def show(d):
            print(f"{d['session']['session_id']}  {d['session']['title']}  用量 {d['session']['usage']}")
            for m in d["messages"]:
                if m["role"] == "user":
                    print(f"\n用户：{m['content']}")
                elif m["role"] == "assistant":
                    if m.get("text"):
                        print(f"代理：{m['text']}")
                    for c in m.get("tool_calls") or []:
                        print(f"  → {c['name']} {json.dumps(c['arguments'], ensure_ascii=False)[:160]}")
                else:
                    print(f"  ← {'错误 ' if m.get('is_error') else ''}{m['content'][:200]}")
        _out(a, {"session": sess, "messages": S.messages(s.store, a.text)}, show)
    elif a.action == "models":
        _out(a, s.model_profiles(), lambda rows: [print(f"{r['name']:16s} {r['provider']:18s} {r['model']:24s} {r['base_url']}  "
                                                        f"密钥环境变量 {r['api_key_env']}（{'已设置' if r['key_present'] else '未设置'}）")
                                                  for r in rows] or print("（还没有登记模型配置）"))
    elif a.action == "model-set":
        if not a.text or not a.model_name:
            raise ValueError("用法：cyber agent model-set <名字> --provider openai-compatible --model-name <模型> "
                             "--base-url <服务地址> --api-key-env <放密钥的环境变量名>")
        _out(a, s.set_model_profile(a.text, provider=a.provider or "openai-compatible", model=a.model_name,
                                    base_url=a.base_url or "", api_key_env=a.api_key_env or ""),
             lambda r: print(f"✓ 模型配置 {r['name']}：{r['provider']} · {r['model']} · {r['base_url']} · 密钥取自环境变量 {r['api_key_env']}"))
    elif a.action == "model-default":
        if not a.text:
            raise ValueError("用法：cyber agent model-default <配置名>")
        _out(a, s.set_default_model(a.text), lambda r: print(f"✓ 默认模型配置：{r['default_model']}"))
    else:
        import os

        from .agent.loop import follow, run_turn
        from .agent.models import get_model
        if not a.text:
            raise ValueError('用法：cyber agent run "<任务>" [--model <模型配置或 提供方:模型名>] [--resume <会话编号>]；'
                             "cyber agent follow <会话编号>")
        spec = a.model or s.default_model()
        if not spec:
            raise ValueError("还没有可用的模型：平台不带模型，只带适配器。先登记一个（cyber onboard），"
                             "或用 --model 指定登记过的配置名、<提供方>:<模型名>")
        model = get_model(spec, s.store)
        if getattr(model, "secret_env", ""):       # 密钥已经读进适配器：从进程环境里拿掉，后台的作业进程不会继承到它
            os.environ.pop(model.secret_env, None)

        def live(e):
            if a.json:
                return
            if e["type"] == "tool":
                print(f"  {'✓' if e['ok'] else '✗'} {e['name']}", flush=True)
            elif e["type"] == "waiting":
                print(f"… 等运行结束：{', '.join(e['runs'])}", flush=True)
            elif e.get("text") and e.get("tool_calls"):
                print(f"… {e['text'][:200]}", flush=True)

        def tail(r):
            return (f"（会话 {r['session_id']}" + (f"，调用模型 {r['steps']} 次，工具 {r['tool_calls']} 次" if "steps" in r else "")
                    + (f"，提交运行 {', '.join(r['runs'])}" if r.get("runs") else "") + "）")
        if a.action == "follow":
            out = follow(s, model, a.text, timeout_s=a.timeout, max_steps=a.max_steps, on_event=live)
            _out(a, out, lambda r: print(("\n等待超时，还没结束的运行：" + ", ".join(r["pending"])) if r["timed_out"]
                                         else f"\n{r['text']}\n\n（会话 {r['session_id']}，恢复了 {r['rounds']} 轮）"))
        else:
            out = run_turn(s, model, a.text, session_id=a.agent_session, max_steps=a.max_steps, on_event=live)
            _out(a, out, lambda r: print(f"\n{r['text']}\n\n{tail(r)}"))


def cmd_bench(a):
    s = _svc(a)
    if a.action == "freeze":
        _out(a, s.freeze_task(a.task), lambda t: print(f"✓ {t['task_id']} v{t['version']} 已冻结 {t['frozen_at']}"))
    elif a.action == "propose":
        if not a.changes:
            raise ValueError("propose 需要 --changes <json 文件>，例如 {\"thresholds\": [...]}")
        _out(a, s.propose_task_version(a.task, _load(a.changes)),
             lambda t: print(f"✓ {t['task_id']} 新草案 v{t['version']}（冻结前可再修改；cyber bench freeze {t['task_id']}）"))
    elif a.action == "show":
        _out(a, s.task(a.task), None)
    else:
        _out(a, s.tasks(), lambda rows: [print(f"{t['task_id']} v{t['version']} {t['status']:6s} {t['title']:8s} "
                                               f"{'可执行' if t['runnable'] else '阻塞：' + '; '.join(t['blocked_by'])[:60]}")
                                         for t in rows])


def cmd_audit(a):
    _out(a, _svc(a).audit(a.candidate, audit_target=a.target, split=a.split), _fmt_result)


def cmd_memory(a):
    s = _svc(a)
    if a.action == "add":
        links = {}
        for it in a.link or []:
            k, _, v = it.partition("=")
            links.setdefault(k, []).extend(v.split(","))
        claim = None
        if a.claim:
            metric, _, direction = a.claim.rpartition(":")
            claim = {"metric": metric, "direction": direction}
        _out(a, s.memory_add(a.kind, a.title, a.body or "", links=links, tags=a.tag or [], claim=claim,
                             project_id=a.project), None)
    elif a.action == "status":
        ev = {}
        if a.comparison:
            ev["comparison_id"] = a.comparison
        if a.experiment:
            ev["experiment_id"] = a.experiment
        _out(a, s.memory_status(a.kind, a.title, ev or None, a.body or ""), None)
    else:
        _out(a, s.memory(project_id=a.project), lambda rows: [print(f"{m['item_id']}  {m['kind']:10s} {m['status']:12s} {m['title'][:60]}"
                                                + _evidence_lines(m.get("evidence_status"))) for m in rows])


def _evidence_lines(st: dict | None) -> str:
    """研究记忆条目的依据出了什么问题：状态，再逐条写原因。都有效就不写。"""
    from .memory import reason_text
    if not st or st["status"] == "valid":
        return ""
    why = dict.fromkeys(reason_text(r) for d in st["details"] if not d.get("replaced") for r in d["reasons"])
    return f"  [{st['label']}]" + "".join(f"\n  ！ {x}" for x in why)


def cmd_project(a):
    """研究项目（可选）：create <标题> --goal … | revise <项目> … | link <项目> <类别> <编号> | show <项目> | list。"""
    s = _svc(a)
    if a.action == "list":
        _out(a, s.projects(), lambda rows: [print(
            f"{p['project_id']}  第 {p['revision']} 版  运行 {p['runs']} · 实验 {p['experiments']} · 对照 {p['comparisons']} · "
            f"记忆 {p['memory']}  {p['title'][:50]}") for p in rows] or print("（还没有研究项目）"))
    elif not a.target:
        raise ValueError(f"用法：cyber project {a.action} <{'标题' if a.action == 'create' else '项目'}> …（cyber project --help）")
    elif a.action == "create":
        _out(a, s.create_project(a.target, a.goal or "", a.notes or ""), lambda p: print(f"✓ 研究项目 {p['project_id']}：{p['title']}"))
    elif a.action == "revise":
        _out(a, s.revise_project(a.target, base_revision=a.base_revision, reason=a.reason or "", title=a.title, goal=a.goal,
                                 notes=a.notes), lambda p: print(f"✓ 研究项目 {p['project_id']} 改到第 {p['revision']} 版"))
    elif a.action == "link":
        if not (a.kind and a.ref):
            raise ValueError("用法：cyber project link <项目> <run|experiment|comparison|memory> <编号> [--unlink --reason <理由>]")
        _out(a, s.link_project(a.target, a.kind, a.ref, reason=a.reason or "", unlink=a.unlink), lambda r: print(
            f"✓ {r['ref_id']} {'挂在' if r['linked'] else '不再挂在'}项目 {r['project_id']} 下{'' if r['changed'] else '（本来就是）'}"))
    else:
        _out(a, s.project(a.target, revision=a.revision, limit=a.limit), _show_project)


def cmd_team(a):
    """研究团队：roles | role <角色> | export --host claude-code --out <目录> | view <项目> | timeline <项目> | brief <委派> | promote <角色>。"""
    s = _svc(a)
    if a.action == "roles":
        _out(a, s.team_roles(include_retired=a.all), lambda rows: [print(
            f"{r['role']:22s} {r['status']:10s} {r.get('version', ''):7s} 用过 {(r.get('usage') or {}).get('instances', 0)} 次  "
            f"{r.get('title') or r.get('error', '')}") for r in rows] or print("（名册是空的：cyber --as platform provider setup research_team）"))
    elif a.action == "export":
        if not a.out:
            raise ValueError("用法：cyber team export --host claude-code --out <工作区>/.claude/agents")
        _out(a, s.team_export(a.host, a.out, a.roles.split(",") if a.roles else None), lambda fs: [print(f"✓ {f}") for f in fs])
    elif not a.target:
        raise ValueError(f"用法：cyber team {a.action} <{'角色' if a.action in ('role', 'promote', 'retire') else '项目' if a.action in ('view', 'timeline') else '委派'}>")
    elif a.action == "role":
        _out(a, s.team_role(a.target), lambda r: print(json.dumps(r["doc"], ensure_ascii=False, indent=1) + f"\n状态：{r['status']}（{r['source']}）"))
    elif a.action in ("promote", "retire"):
        _out(a, s.team_set_role_status(a.target, "registered" if a.action == "promote" else "retired", a.reason or ""),
             lambda r: print(f"✓ {a.target} 现在是 {r['status']}"))
    elif a.action == "view":
        _out(a, s.team_view(a.target, detail=True), _show_team)
    elif a.action == "timeline":
        _out(a, s.team_timeline(a.target), _show_timeline)
    else:
        _out(a, s.team_brief(a.target), lambda b: print(json.dumps(b, ensure_ascii=False, indent=1)))


def _show_team(v: dict) -> None:
    print(f"研究项目 {v['project_id']}：{len(v['agents'])} 个代理实例；角色 {'、'.join(v['roles_used']) or '无'}；"
          f"经验被用 {v['lesson_uses'] or '无记录'}")
    for a in v["agents"]:
        print(f"{'  ' * a['depth']}{a['instance_id']}  {a['role']}（{a['role_status']}）  上级 {a['parent']}  {a['state']}")
        for r in a.get("reports", []):
            print(f"{'  ' * a['depth']}  └ {r['report_id']} {r['status']}：{r['work_done'][:100]}")
    print(v["note"])


def _show_timeline(events: list) -> None:
    for e in events:
        if e["type"] == "delegation":
            print(f"{e['at']}  委派 {e['id']}  {e['from_role']} → {e['to_role']}（{e['to']}）：{e['objective'][:80]}"
                  + (f"\n    依据 {'、'.join(e['based_on'])}" if e["based_on"] else ""))
        else:
            print(f"{e['at']}  回报 {e['id']}  {e['by_role']} {e['status']}：{e['work_done'][:80]}")


def _show_project(p: dict) -> None:
    print(f"{p['project_id']}  第 {p['revision']} 版  {p['title']}")
    if "latest_revision" in p:       # 点名看某一版：只有那时的内容
        print(f"  最新的是第 {p['latest_revision']} 版。这一版：{p['at']}  {p['by']}：{p['reason']}")
    print(f"  目标：{p['goal']}" + (f"\n  备注：{p['notes']}" if p["notes"] else ""))

    def section(name, key, line):
        x = p.get(key)
        if not x:
            return
        print(f"{name} {x['total']}" + (f"（{'，'.join(f'{k} {n}' for k, n in x['by_status'].items())}）" if x.get("by_status") else ""))
        for r in x["items"]:
            print("  " + line(r))
        if x["total"] > len(x["items"]):
            print(f"  … 另有 {x['total'] - len(x['items'])} 条（--limit 多列几条）")
    section("运行", "runs", lambda r: f"{r['run_id']}  {r['status']:9s} {r['title']}"
            + "".join(f"  {k}={v}" for k, v in list(r.get("metrics", {}).items())[:3])
            + (f"  失败：{r['failure']}" if r.get("failure") else ""))
    section("实验", "experiments", lambda r: f"{r['experiment_id']}  {r['status']:9s} {r['title']}"
            + "".join(f"  {arm} 有效配对 {n}" for arm, n in r["valid_pairs"].items()))
    section("对照", "comparisons", lambda r: f"{r['comparison_id']}  {'有效' if r['valid'] else '无效'}"
            f"{'（依据的产物已作废）' if r.get('invalidated') else ''}{'（不可追溯）' if r.get('untraceable') else ''}  {' ↔ '.join(r['runs'])}")
    section("研究记忆", "memory", lambda r: f"{r['item_id']}  {r['kind']:10s} {r['status']:12s} {r['title']}"
            + (f"  主张 {r['claim']}" if r.get("claim") else "") + (f"  依据 {r['evidence']}" if r.get("evidence") else "")
            + (f"  [{r['evidence_status']['label']}]" if r.get("evidence_status") else ""))
    section("取消过的关联", "unlinked", lambda r: f"{r['ref_id']}  {r['by']}：{r['reason']}")
    section("修订", "revisions", lambda r: f"第 {r['revision']} 版  {r['at']}  {r['by']}：{r['reason']}")


def _observe_hook(a):
    """宿主的钩子把它的事件从标准输入交进来。记不下不能妨碍宿主：任何错误只写到标准错误，退出码总是 0。"""
    from .org.hosts import ADAPTERS
    try:
        docs = ADAPTERS[a.from_host](json.load(sys.stdin))
        if docs:
            _svc(a).observe(docs)
    except Exception as e:  # noqa: BLE001
        print(f"没有记下这条观测：{type(e).__name__}: {e}", file=sys.stderr)


def cmd_org(a):
    """组织观测：observe -（从标准输入写入）| list | agents | chain <代理>。宿主报来的，只作记录与显示。"""
    from .org.observations import DIMENSIONS, label
    if a.action == "observe" and a.from_host:
        return _observe_hook(a)
    s = _svc(a)
    if a.action == "observe":
        if a.target != "-":
            raise ValueError("用法：cyber org observe -（从标准输入读，每行一条 JSON）")
        docs = []
        for line in filter(str.strip, sys.stdin):
            try:
                docs.append(json.loads(line))
            except ValueError:
                raise ValueError(f"第 {len(docs) + 1} 条不是合法的 JSON，一条也没有写入") from None
        _out(a, s.observe(docs), lambda r: print(f"✓ 写入 {r['written']} 条观测"
                                                 + (f"，另有 {r['duplicates']} 条写过了" if r["duplicates"] else "")))
    elif a.action == "chain":
        if not (a.target and a.host and a.host_session):
            raise ValueError("用法：cyber org chain <代理> --host <宿主> --host-session <会话>")

        def show_chain(r):
            for i, x in enumerate(r["chain"]):
                print("  " * i + ("父级 " if i else "") + f"{x['agent_instance']}  类型 {label(x, 'agent_type')}")
            print(("完整：" if r["complete"] else "不完整：") + r["why"])
            for c in r["candidates"]:
                print(f"  {c['value'] or '（没有）'}：{c['observations']} 条观测这么说（{'、'.join(c['trust'])}）")
        _out(a, s.agent_chain(a.host, a.host_session, a.target), show_chain)
    elif a.target:
        raise ValueError(f"cyber org {a.action} 用 --host、--host-session 等选项筛选，不认识多出来的参数")
    elif a.action == "agents":
        def show_agents(rows):
            for x in rows:
                print("  ".join(f"{zh} {label(x, d)}" for d, zh in DIMENSIONS.items() if f"{d}_status" in x)
                      + f"  {x['observations']} 条观测")
            if not rows:
                print("（没有观测）")
        _out(a, s.org_agents(a.host, a.host_session), show_agents)
    else:
        def show(rows):
            for o in rows:
                print(f"{o['recorded_at']}  {o['kind']}" + "".join(f"  {o[k]}" for k in ("outcome", "tool", "run_id") if o[k])
                      + f"  〔{o['trust']} {o['writer']}〕")
                print("    " + "  ".join(f"{zh} {label(o, d)}" for d, zh in DIMENSIONS.items()))
            if not rows or len(rows) == a.limit:
                print(f"（只列最近 {a.limit} 条，--limit 可以调）" if rows else "（没有观测）")
        _out(a, s.observations(a.host, a.host_session, a.agent, a.call, a.run, limit=a.limit), show)


class _ExtContext:
    """交给扩展命令的东西：服务对象、输出函数与全局开关。不给解析器。"""

    def __init__(self, a):
        self._a, self.json, self.show_run = a, a.json, _fmt_result

    @cached_property
    def svc(self):                 # 用到才打开实验库：看 --help、参数写错时不建库
        return _svc(self._a)

    def out(self, obj, human=None):
        _out(self._a, obj, human)


def cmd_extension(a):
    """内容提供方带来的子命令（cyber <名字> …）：参数原样转给它的 cli(argv, ctx)。"""
    from . import providers as P
    run = P.extension(a.cmd, "cli")
    if run is None:
        raise ValueError(f"内容提供方 {a.cmd} 没有带命令行")
    run(a.argv, _ExtContext(a))


def cmd_asset(a):
    """自己的科研资产：登记一只机器人手、一段录像……，之后在运行里引用。"""
    def show(r):
        print(f"✓ 已登记，用 {r['ref']} 引用（第 {r['version']} 版）")
        for n in r["notes"]:
            print(f"  · {n}")
        if r.get("picture"):
            print(f"  图：{r['picture']}")
    _out(a, _svc(a).register_asset(a.kind, a.path, a.name), show)


def cmd_modules(a):
    _out(a, _svc(a).modules(), lambda rows: [print(f"{m['id']} {m['status']:12s} {m['name']:30s} {m['detail'][:70]}")
                                             for m in rows])


def cmd_schema(a):
    from .schemas import RECORD_SCHEMAS, SCHEMAS
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    models = SCHEMAS | RECORD_SCHEMAS
    for name, model in models.items():
        (out / f"{name}.json").write_text(pretty_json(model.model_json_schema()))
    print(f"已导出 {len(models)} 份 JSON Schema → {out}")


def cmd_serve(a):
    from .server import serve
    serve(home=a.home, host=a.host, port=a.port, allow_cancel=a.allow_cancel)


IN_PROJECT = "挂到这个研究项目下（可选，cyber project）"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="cyber", description="CyberStudio 本地实验框架（命令 cyber；cyberstudio 是同一个命令的长写法）")
    p.add_argument("--home", default=None, help="实验库目录（默认见 cyber doctor 的“数据”一栏）")
    p.add_argument("--as", dest="as_", default=None, help="角色：researcher|platform|auditor|owner:<team>|viewer")
    p.add_argument("--session", default=None, help="科研会话名（默认 CYBER_SESSION）")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    sp = p.add_subparsers(dest="cmd", required=True)

    x = sp.add_parser("init", help="初始化实验库、vault、内置算法、任务、名义 Twin、隐藏/审计目标")
    x.add_argument("--seed", type=int, default=None, help="隐藏参数抽样种子（测试用；默认随机且不公开）")
    x.set_defaults(fn=cmd_init)
    sp.add_parser("whoami").set_defaults(fn=cmd_whoami)
    sp.add_parser("doctor", help="安装状态自检：数据在哪、环境、模型、内容提供方、完整性，以及接下来该做什么").set_defaults(fn=cmd_doctor)
    x = sp.add_parser("onboard", help="安装引导：建数据目录、检查环境、登记模型、登记内容。装好包后先运行它；重复执行是安全的")
    x.add_argument("--yes", action="store_true", help="不提问：缺的信息跳过，并在“下一步”里说明")
    x.add_argument("--profile", default=None, help="模型配置的名字（默认 default）")
    x.add_argument("--model-provider", default=None, help="模型适配器（默认 openai-compatible）")
    x.add_argument("--model-name", default=None, help="模型名；给了就登记这个模型并设为默认")
    x.add_argument("--base-url", default=None, help="模型服务地址，如 https://…/v1")
    x.add_argument("--api-key-env", default=None, help="放 API 密钥的环境变量的名字（不是密钥本身）")
    x.add_argument("--skip-model", action="store_true", help="这次不登记模型")
    x.add_argument("--check-model", action="store_true", help="向默认模型发一次很短的测试请求（消耗少量额度）")
    x.add_argument("--providers", default=None, help="只登记这些内容提供方（逗号分隔）；默认登记随平台发行的。第三方的这里不登记，用 provider setup")
    x.add_argument("--no-providers", action="store_true", help="这次不登记内容提供方")
    x.set_defaults(fn=cmd_onboard)
    x = sp.add_parser("asset", help="自己的科研资产：register <类型> <文件或文件夹> <名字>，如机器人手 RobotModel、录像 HumanVideo")
    x.add_argument("action", choices=["register"])
    x.add_argument("kind")
    x.add_argument("path")
    x.add_argument("name", help="小写字母、数字与 -")
    x.set_defaults(fn=cmd_asset)
    x = sp.add_parser("provider", help="内容提供方：装上的包带来的一组能力（list | show <名字> | setup <名字>）")
    x.add_argument("action", choices=["list", "show", "setup"])
    x.add_argument("name", nargs="?")
    x.add_argument("--opt", action="append", help="setup：传给提供方的选项 键=值，可重复（见 provider show）")
    x.set_defaults(fn=cmd_provider)

    for name, fn, hlp in (("plan", cmd_plan, "预演：触发节点、缓存命中、越界与预算"), ("run", cmd_run, "提交并执行")):
        x = sp.add_parser(name, help=hlp)
        x.add_argument("spec")
        x.add_argument("--mode", default="full", choices=["full", "partial", "replay"])
        x.add_argument("--nodes", default=None, help="partial：逗号分隔的节点")
        x.add_argument("--from-run", default=None, help="partial/replay 的基线运行")
        x.add_argument("--pin", action="append", help="固定输入 node.output=artifact_id，可重复")
        x.set_defaults(fn=fn)
        if name == "run":
            x.add_argument("--detach", action="store_true", help="后台执行")
            x.add_argument("--key", default=None, help="幂等键：重复提交返回既有运行")
            x.add_argument("--project", default=None, help=IN_PROJECT)
    x = sp.add_parser("worker")
    x.add_argument("run_id")
    x.add_argument("--resume", action="store_true")
    x.set_defaults(fn=cmd_worker)
    x = sp.add_parser("status", help="总体状态或单个运行状态")
    x.add_argument("run_id", nargs="?")
    x.set_defaults(fn=cmd_status)
    x = sp.add_parser("runs")
    x.add_argument("--limit", type=int, default=30)
    x.add_argument("--session-filter", default=None)
    x.add_argument("--project", default=None, help="只看这个研究项目的（含它的实验展开的运行）")
    x.set_defaults(fn=cmd_runs)
    x = sp.add_parser("events")
    x.add_argument("run_id", nargs="?")
    x.add_argument("--follow", action="store_true")
    x.set_defaults(fn=cmd_events)
    for name, fn in (("cancel", "cancel"), ("retry", "retry")):
        x = sp.add_parser(name)
        x.add_argument("run_id")
        x.set_defaults(fn=cmd_simple(fn))
    x = sp.add_parser("store", help="实验库的结构版本与迁移：status 看版本；migrate 在副本上演练，加 --apply 才执行")
    x.add_argument("action", choices=["status", "migrate"])
    x.add_argument("--apply", action="store_true", help="执行迁移（平台身份）；不加只演练，不改原来的库")
    x.add_argument("--backup", default=None, metavar="文件", help="迁移之前把整个库备份到这个文件（权限 600）")
    x.add_argument("--no-backup", action="store_true", help="明确不备份")
    x.add_argument("--confirm-stopped", nargs="+", default=None, metavar="运行",
                   help="你已经确认这些运行的作业停了：状态不明的运行要逐个点名，才能迁移")
    x.set_defaults(fn=cmd_store)
    x = sp.add_parser("recover", help="核对中断与失联的运行：接着做（不会重复提交），请求过取消的停掉")
    x.add_argument("--no-resume", action="store_true", help="不接着做：停掉作业，终结运行")
    x.add_argument("--detach", action="store_true", help="核对完就返回，接着做的放到后台")
    x.add_argument("--confirm-stopped", default=None, metavar="运行",
                   help="人工出口（平台身份）：你确认这个运行的作业已经停了，例如那台主机再也连不上了。终结它；要写 --reason")
    x.add_argument("--reason", default=None, help="--confirm-stopped：怎么确认的")
    x.set_defaults(fn=cmd_recover)
    x = sp.add_parser("artifacts")
    x.add_argument("run_id")
    x.set_defaults(fn=cmd_artifacts)
    x = sp.add_parser("artifact")
    x.add_argument("artifact_id")
    x.add_argument("--export", default=None)
    x.add_argument("--content", action="store_true")
    x.set_defaults(fn=cmd_artifact)
    x = sp.add_parser("lineage")
    x.add_argument("artifact_id")
    x.set_defaults(fn=cmd_lineage)
    x = sp.add_parser("invalidate")
    x.add_argument("artifact_id")
    x.add_argument("--reason", required=True)
    x.set_defaults(fn=cmd_invalidate)
    x = sp.add_parser("lineage-backfill", help="给没有上游血缘的旧报告补血缘（平台身份）：默认只演练，加 --apply 才写")
    x.add_argument("--apply", action="store_true")
    x.set_defaults(fn=cmd_lineage_backfill)
    x = sp.add_parser("replay", help="载入已存参考/候选重新执行（训练调用为零）")
    x.add_argument("run_id")
    x.add_argument("--env", default=None, choices=["source", "hidden"])
    x.add_argument("--pin", action="append")
    x.add_argument("--detach", action="store_true")
    x.set_defaults(fn=cmd_replay)
    x = sp.add_parser("compare", help="核验对照签名并比较两份运行")
    x.add_argument("run_a")
    x.add_argument("run_b")
    x.add_argument("--interventions", default="")
    x.add_argument("--fixed", default=None)
    x.add_argument("--project", default=None, help=IN_PROJECT)
    x.set_defaults(fn=cmd_compare)
    x = sp.add_parser("comparisons", help="两两对照的记录，与它们的报告现在过没过期")
    x.add_argument("--limit", type=int, default=30)
    x.set_defaults(fn=cmd_comparisons)
    x = sp.add_parser("feedback")
    x.add_argument("action", choices=["export"])
    x.add_argument("run_id")
    x.set_defaults(fn=cmd_feedback)
    x = sp.add_parser("registry")
    x.add_argument("action", choices=["validate", "register", "list", "disable", "enable"])
    x.add_argument("target", nargs="?")
    x.set_defaults(fn=cmd_registry)
    x = sp.add_parser("experiment")
    x.add_argument("action", choices=["run", "report", "list"])
    x.add_argument("target", nargs="?")
    x.add_argument("--detach", action="store_true")
    x.add_argument("--project", default=None, help=IN_PROJECT)
    x.set_defaults(fn=cmd_experiment)
    x = sp.add_parser("twin")
    x.add_argument("action", choices=["list", "promote", "inspect"])
    x.add_argument("target", nargs="?", help="promote: TwinSpec 产物 ID；inspect: URDF/MJCF 路径")
    x.add_argument("--png", default=None, help="inspect：渲染预览图路径")
    x.add_argument("--holdout", default=None, help="HoldoutReport 产物 ID（晋升证据）")
    x.add_argument("--reason", default=None)
    x.set_defaults(fn=cmd_twin)
    x = sp.add_parser("target")
    x.add_argument("action", choices=["list"], nargs="?", default="list")
    x.set_defaults(fn=cmd_target)
    x = sp.add_parser("probe", help="单次探测（Hidden 扣 1 次预算）")
    x.add_argument("target")
    x.add_argument("probe", nargs="?", help="ProbeSpec JSON 文件；或用下列参数")
    x.add_argument("--id", default="cli-probe")
    x.add_argument("--kind", default="step")
    x.add_argument("--channels", default=None, help="逗号分隔；不写就用这个目标的第一个通道")
    x.add_argument("--amplitude", type=float, default=0.2)
    x.add_argument("--duration", type=float, default=3.0)
    x.set_defaults(fn=cmd_probe)
    x = sp.add_parser("budget")
    x.add_argument("action", nargs="?", default="show", choices=["show", "grant"])
    x.add_argument("ledger", nargs="?")
    x.add_argument("amount", nargs="?")
    x.add_argument("--target", default=None)
    x.add_argument("--note", default=None)
    x.set_defaults(fn=cmd_budget)
    x = sp.add_parser("capabilities", help="能力发现：按能力标识列出已登记的实现")
    x.add_argument("query", nargs="*")
    x.add_argument("--stage", default=None, choices=["r2s", "s2s", "s2r", "shared"])
    x.set_defaults(fn=cmd_capabilities)
    x = sp.add_parser("capability", help="一项能力或一个实现的完整说明（配置、输入输出、可用的产物、节点模板）")
    x.add_argument("ref")
    x.set_defaults(fn=cmd_capabilities)
    x = sp.add_parser("catalog", help="能力目录（Awesome R2S2R）：阶段 → 能力 → 实现，状态如实区分")
    x.add_argument("--stage", default=None, choices=["r2s", "s2s", "s2r", "shared"])
    x.add_argument("--markdown", action="store_true", help="输出成文档（docs/AWESOME_R2S2R.md 由它生成）")
    x.set_defaults(fn=cmd_catalog)
    x = sp.add_parser("agent", help="自带代理：用自然语言下任务；模型由适配器接入")
    x.add_argument("action", choices=["run", "follow", "tools", "sessions", "show", "models", "model-set", "model-default"])
    x.add_argument("text", nargs="?", help="run：任务文字；follow / show：会话编号；model-set / model-default：配置的名字")
    x.add_argument("--model", default=None, help="登记过的模型配置的名字，或 <提供方>:<模型名>；不给就用默认配置")
    x.add_argument("--timeout", type=float, default=6 * 3600.0, help="follow：最多等多少秒（默认 6 小时）")
    x.add_argument("--provider", default=None, help="model-set：提供方（适配器），目前有 openai-compatible")
    x.add_argument("--model-name", default=None, help="model-set：模型名")
    x.add_argument("--base-url", default=None, help="model-set：服务地址，如 https://…/v1")
    x.add_argument("--api-key-env", default=None, help="model-set：放 API 密钥的环境变量的名字（不是密钥本身）")
    x.add_argument("--resume", dest="agent_session", default=None, help="run：接着已有的代理会话（会话编号）")
    x.add_argument("--max-steps", type=int, default=24)
    x.set_defaults(fn=cmd_agent)
    x = sp.add_parser("mcp", help="外部代理的入口（MCP）：让 Claude Code、Codex、Antigravity 等接入并用上平台的领域能力")
    x.add_argument("action", choices=["config", "tools", "serve"],
                   help="config：给出各客户端的接入配置；tools：列出交出去的工具；serve：由客户端启动的服务本身")
    x.add_argument("--client", default=None, choices=["claude-code", "codex", "antigravity", "generic"],
                   help="config：只看某一个客户端（默认列出三个常用的）")
    x.add_argument("--command", default=None, help="config：客户端用来启动服务的 cyber 可执行文件（默认用当前这份安装的绝对路径）")
    x.add_argument("--max-wait", type=int, default=45, help="一次工具调用最多等多少秒（默认 45；Codex 默认 60 秒判超时）")
    x.add_argument("--max-submits", type=int, default=12, help="serve：一个连接里最多提交多少次要占用远程主机的运行（默认 12）；本机上的不限")
    x.add_argument("--redact-paths", action="store_true", help="serve：把结果里本机的绝对路径换成占位符（默认不换，对方就在本机）")
    x.set_defaults(fn=cmd_mcp)
    x = sp.add_parser("runtime", help="执行环境：算法清单按名字引用的解释器环境")
    x.add_argument("action", nargs="?", default="list", choices=["list", "set", "jobs", "gc"])
    x.add_argument("name", nargs="?")
    x.add_argument("--max-gpus", type=int, default=None, help="set：本平台在这台主机上同时占用的显卡上限（不给即不设上限）")
    x.add_argument("--gpu-idle-mib", type=int, default=None, help="set：显存占用低于多少 MiB 算空闲（默认 1000）")
    x.add_argument("--older-than-days", type=float, default=7.0, help="gc：只清理最后改动早于这么多天的作业目录（默认 7）")
    x.add_argument("--dry-run", action="store_true", help="gc：只列出会删除什么")
    x.add_argument("--python", default=None, help="解释器路径")
    x.add_argument("--pythonpath", nargs="*", default=None, help="追加到 PYTHONPATH 的目录")
    x.add_argument("--host", default=None, help="执行主机（ssh 配置里的别名；localhost 表示本机后台）。给了它，路径都指主机上的路径")
    x.add_argument("--workdir", default=None, help="主机上的工作根目录（作业目录建在它的 jobs/ 下）")
    x.add_argument("--sync", nargs="*", default=None, help="提交前同步到主机的目录：<本机目录>:<相对 workdir 的目录>")
    x.add_argument("--env", nargs="*", default=None,
                   help="作业的环境变量 名字=值；CUDA_VISIBLE_DEVICES=auto 表示启动时选编号最小的空闲卡。密钥不要写在这里，用 --secret-env")
    x.add_argument("--pass-env", nargs="*", default=None, metavar="名字", help="执行主机上已有的环境变量，原样带给作业（只写名字）")
    x.add_argument("--secret-env", nargs="*", default=None, metavar="名字=env:变量名",
                   help="作业要用的密钥：值取平台进程的环境变量，要先 cyber secret grant；两边同名时只写名字")
    x.add_argument("--poll", type=float, default=None, help="轮询间隔（秒，默认 5）")
    x.add_argument("--lost-after", type=float, default=None, help="连不上主机多久算失联（秒，默认 1800）：不再等，之后用 cyber recover 接回")
    x.add_argument("--note", default=None)
    x.set_defaults(fn=cmd_runtime)
    x = sp.add_parser("secret", help="密钥的授权：哪个执行环境的作业可以用哪把密钥。只记环境变量的名字，不存值")
    x.add_argument("action", choices=["grant", "list", "revoke"])
    x.add_argument("name", nargs="?", help="放密钥的环境变量的名字（在启动平台的终端里设置）")
    x.add_argument("--runtime", default=None, help="执行环境的名字")
    x.set_defaults(fn=cmd_secret)
    x = sp.add_parser("bench")
    x.add_argument("action", choices=["list", "show", "freeze", "propose"])
    x.add_argument("task", nargs="?")
    x.add_argument("--changes", default=None, help="propose：JSON 文件（thresholds/eval_seeds/episodes_per_seed…）")
    x.set_defaults(fn=cmd_bench)
    x = sp.add_parser("audit", help="独立 Audit（auditor 角色）")
    x.add_argument("candidate")
    x.add_argument("--target", default=None, help="审计环境；不写就按候选的机器人模板找")
    x.add_argument("--split", default="dev")
    x.set_defaults(fn=cmd_audit)
    x = sp.add_parser("memory", help="研究记忆：add <kind> <title> | status <id> <status> | list")
    x.add_argument("action", choices=["add", "status", "list"])
    x.add_argument("kind", nargs="?")
    x.add_argument("title", nargs="?")
    x.add_argument("--body", default=None)
    x.add_argument("--link", action="append", help="runs=run-1,run-2 / artifacts=a-…")
    x.add_argument("--tag", action="append")
    x.add_argument("--comparison", default=None)
    x.add_argument("--experiment", default=None)
    x.add_argument("--claim", default=None, help="预先声明主张 <指标>:<increase|decrease>，例如 model.holdout_rmse_rad:decrease")
    x.add_argument("--project", default=None, help="add：挂到这个研究项目下；list：只看这个项目的")
    x.set_defaults(fn=cmd_memory)
    x = sp.add_parser("org", help="组织观测：宿主里有哪些代理、谁生出谁、谁发起了哪次调用（宿主报来的，只作记录与显示）")
    x.add_argument("action", choices=["observe", "list", "agents", "chain"],
                   help="observe -：从标准输入写入，每行一条 JSON；list：逐条列出；agents：有哪些代理；chain <代理>：它的父级链")
    x.add_argument("target", nargs="?", help="observe：-；chain：代理实例")
    x.add_argument("--from", dest="from_host", choices=["claude-code"], default=None, help="observe：由这家宿主的钩子调用，输入是它的事件")
    x.add_argument("--host", default=None, help="宿主")
    x.add_argument("--host-session", default=None, help="宿主的会话（不是 --session 那个科研会话）")
    x.add_argument("--agent", default=None, help="list：代理实例")
    x.add_argument("--call", default=None, help="list：调用标识")
    x.add_argument("--run", default=None, help="list：运行编号")
    x.add_argument("--limit", type=int, default=50, help="list：最近多少条（默认 50）")
    x.set_defaults(fn=cmd_org)
    x = sp.add_parser("project", help="研究项目（可选）：目标与做过的事放在一起，换会话能接着做（create | revise | link | show | list）")
    x.add_argument("action", choices=["create", "revise", "link", "show", "list"])
    x.add_argument("target", nargs="?", help="create：标题；revise / link / show：项目编号")
    x.add_argument("kind", nargs="?", choices=["run", "experiment", "comparison", "memory"], help="link：挂哪一类")
    x.add_argument("ref", nargs="?", help="link：它的编号")
    x.add_argument("--title", default=None, help="revise：新的标题")
    x.add_argument("--goal", default=None, help="create / revise：目标")
    x.add_argument("--notes", default=None, help="create / revise：备注")
    x.add_argument("--base-revision", type=int, default=None, help="revise：你是在第几版上改的；不是最新的就拒绝")
    x.add_argument("--reason", default=None, help="revise：为什么改（必填）；link：为什么挂上或取消（取消时必填）")
    x.add_argument("--unlink", action="store_true", help="link：取消关联（原来的记录保留）")
    x.add_argument("--revision", type=int, default=None, help="show：看旧的某一版")
    x.add_argument("--limit", type=int, default=8, help="show：每一类最多列几条（默认 8）")
    x.set_defaults(fn=cmd_project)
    x = sp.add_parser("team", help="研究团队：名册、导出给宿主、看一个项目里的委派与回报（roles | role | export | view | timeline | brief | promote | retire）")
    x.add_argument("action", choices=["roles", "role", "export", "view", "timeline", "brief", "promote", "retire"])
    x.add_argument("target", nargs="?", help="role / promote / retire：角色；view / timeline：研究项目；brief：委派编号")
    x.add_argument("--host", default="claude-code", help="export：导出给哪家宿主（现在只有 claude-code）")
    x.add_argument("--out", default=None, help="export：写到哪个目录，例如 <工作区>/.claude/agents")
    x.add_argument("--roles", default=None, help="export：只导出这几个角色，逗号分开（可以点名候选）")
    x.add_argument("--reason", default=None, help="promote / retire：理由（必填）")
    x.add_argument("--all", action="store_true", help="roles：连停用的也列出来")
    x.set_defaults(fn=cmd_team)
    sp.add_parser("modules", help="PDF 34 个子系统的真实状态").set_defaults(fn=cmd_modules)
    x = sp.add_parser("schema")
    x.add_argument("action", choices=["export"])
    x.add_argument("--out", default="docs/schemas")
    x.set_defaults(fn=cmd_schema)
    x = sp.add_parser("serve", help="启动可视化研发控制中心")
    x.add_argument("--host", default="127.0.0.1")
    x.add_argument("--port", type=int, default=8765)
    x.add_argument("--allow-cancel", action="store_true",
                   help="允许在面板中取消运行（以平台身份执行；本机任何进程都能调用，默认关闭）")
    x.set_defaults(fn=cmd_serve)
    # 自带的内容带来的子命令（content.py）
    from . import content
    for name, (text, arguments, run) in content.commands().items():
        if name not in sp.choices:
            x = sp.add_parser(name, help=text)
            arguments(x)
            x.set_defaults(fn=lambda a, run=run: run(a, _ExtContext(a)))
    # 内容提供方带来的子命令：这里只读包的元数据，不导入它们的代码。名字后面的参数（包括 --help）原样留给它们自己解析：
    # prefix_chars 换成不会出现的字符，这里就不会把任何参数认成选项
    from . import providers as P
    for name in P.cli_extensions():
        if name not in sp.choices:
            x = sp.add_parser(name, help=f"内容提供方 {name} 的命令（cyber {name} --help）", add_help=False, prefix_chars="\0")
            x.add_argument("argv", nargs=argparse.REMAINDER)
            x.set_defaults(fn=cmd_extension)
    return p


def main(argv=None):
    from .security import PermissionDenied
    # Optional project workspace; ordinary invocations keep the same argument parser.
    requested = list(sys.argv[1:] if argv is None else argv)
    if requested[:1] == ["studio"] or (not requested and Path(sys.argv[0]).name == "cyberstudio" and sys.stdin.isatty()):
        from studio_session.launcher import main as launch
        return launch(requested[1:])
    args = build_parser().parse_args(argv)
    try:
        args.fn(args)
    except (PermissionDenied, PermissionError) as e:
        print(f"✗ {e}", file=sys.stderr)
        sys.exit(3)
    except RuntimeError as e:
        print(f"✗ {e}", file=sys.stderr)
        sys.exit(1)
    except (KeyError, ValueError) as e:
        print(f"✗ {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
