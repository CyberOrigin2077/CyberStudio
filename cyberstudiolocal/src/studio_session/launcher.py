"""A local workspace for an interactive host and its project-scoped MCP server."""
from __future__ import annotations

import argparse
import contextlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import shlex
import sqlite3
import subprocess
import sys
import time
import tomllib
import webbrowser

from . import env as E, selection as experiment


HOSTS = {"claude-code": "Claude Code", "codex": "Codex"}
COMMANDS = {"claude-code": "claude", "codex": "codex"}
SESSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")
MARKER = "cyberstudio-live-v1"
SETUP = "./cyberstudio setup --package <Studio_F501 目录> --viewer <三维资源目录>"
CHILD = """如果上级交给你 dlg-… 委派号，你就是受托子代理。按该编号先用 team_view 取任务，在当前项目工作，不重开项目。
CyberStudio MCP 补充宿主的原有工具。可在实验工作区编写、执行和调试自己的代码。用 skill_read 读取适用技能，memory_search 检索后按 item_id 核验全文。
确认终端已选任务后，取枪 GPU 强化学习用 studio_gpu，本机物理实验用 studio_dynamics。只有运动学参考准备才用 studio_step。共享服务器作业使用已授权并计时的提交入口。原始资料、正式验收和其他人的作业保持不变。
完成时用 team_report 关联运行和产物，说明不确定性。audit 回报另给顶层 review_verdict=accept_dynamics、accept_kinematics、reject 或 insufficient。无证据或工具不可用时明确交回，禁止虚构结果。"""
GUIDE = """# CyberStudio · F501 研究工作区

{child}

## 主会话
无子委派号时你是 CyberAgent。用户的一句话是研究目标。用宿主原有开发工具与本次 cyberstudio MCP 协作。
动力学仅复测 01_ignite 在手短窗。参考准备可选 01_ignite、02_chair、all。Apollo 与自研双手的当前清单名是 CyberHand。
先用 studio_status 查现有项目。若用户要求继续，带 project_id 查状态、team_view 读已有委派，复用已确认信息。
新研究默认用 studio_open(goal,task='01_ignite',scope='dynamics') 获取 project_id、lead_instance_id、root_delegation_id 和 dashboard。
先把 dashboard 和第一项核查告诉用户。每次决策简要说明观察、依据编号及下一步，无需输出私有推理过程。

## 协作
用 skill_read 读取 team-protocol 的受控路径和 research-playbook。查 team_view(roles=true)。
按 task=01_ignite 或 02_chair、robot=Apollo、scene=F501 和 limit=3 调用 memory_search，按 item_id 核对相关经验全文。
每位参与者自己读委派与技能。发起人用 team_delegate(project_id,from_instance=lead_instance_id,delegation=…)
说明 role、objective、why 和合理的预算（如 runs=1、cpu_minutes=2、tool_calls=20、gpu_hours=0）。
先用 team_view 核实可用权限，改派时用 based_on 引用原报告。先登记，再实际调用宿主子代理，
把项目编号、委派编号及目标交给它。Claude Code 用角色名；Codex 的子代理名把连字符换成下划线。
若专用角色未载入，用通用子代理按同一委派和角色工作。若宿主不支持子代理，明确报告兼任或阻塞。
核对 team_view(project_id,detail=true) 里的真实回报。不要把模板、登记或计划写成已实际启动的模型。

## 动力学研究
默认读取 dynamics-research，查 memory_search(task='01_ignite',robot='Apollo',scene='F501',tags=['dynamics']) 并按编号复查经验。先委派负责物理检查的角色用 studio_dynamics(delegation_id,action='baseline',reason) 复算原控制。
基于实际承托与滑块行程决定停止或委派 cyber-mimic 用 action='train'，mode 可为 support、index、both，iterations 为 1 至 10 轮。开发阶段可提出多个有依据的候选，选定后另行委派 physics-eval 使用 action='evaluate' 配同项目 policy_id 再跑原始对照和反馈控制。禁止查看留出后继续调参。
各执行者都要提交 team_report，引用自己的 evidence.runs。对 hand_back 由负责人用 studio_decide 接受、暂缓或拒绝，接受前先给匹配角色建立 based_on 引用旧回报的新委派。
audit 以 done 回报和顶层 review_verdict=accept_dynamics 确认仿真证据完整，引用两项训练和复验运行。失败、退化也可归档，不得据此宣称点亮或全程成功。根委派提交回报后以 studio_finish(training_run,inspection_run,project_id,conclusion) 保存，阻塞时省略两个运行号。
用户需要大规模 RL 时，studio_gpu 仅检查本地交接条件与生成 T2a 训练机计划。由用户在终端发起联网及计费操作。T2a 使用同事原始 V17 策略，与本地短窗反馈模型分开。
仅当明确要求参考准备时开 scope=kinematic。该路径用 studio_step 诊断、修参考或做相位拟合，audit 须给 accept_kinematics，不能作为物理训练结果。
不要读取或传送原始素材、日志、密钥和私有路径。若找不到本会话的专用工具，停止并明确提示连接问题。
""".format(child=CHILD)


def _host(name):
    return "claude-code" if name == "claude" else name


def _environment():
    return {"CYBERSTUDIO_ROOM": str(E.home()), **E.temporary_environment()}


def _mcp(host, session):
    if host not in HOSTS or not SESSION.fullmatch(session):
        raise ValueError("宿主或会话编号不合法")
    return {"command": sys.executable,
            "args": ["-B", "-m", "studio_session.launcher", "mcp", "--host", host, "--session", session],
            "env": _environment()}


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _toml(value):
    """Encode arrays and inline tables without a shell or a TOML writer."""
    if isinstance(value, dict):
        return "{" + ",".join(f"{k}={_toml(v)}" for k, v in value.items()) + "}"
    return _json(value)


def _room():
    if not (E.home() / "room.json").is_file() or not (E.home() / "lab/var/cyber.db").is_file():
        raise ValueError("尚未配置此工作台。先运行 " + SETUP)
    cfg = E.settings()
    if not 1024 <= int(cfg["port"]) <= 65535:
        raise ValueError("工作台端口配置无效")
    return cfg


def _probe(port):
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=1.0)
    try:
        client.request("GET", "/api/catalog")
        response = client.getresponse()
        data=json.loads(response.read())
        return response.status == 200 and data.get("app")==MARKER and data.get("room_id")==E.room_id()
    except (ValueError, AttributeError, OSError, http.client.HTTPException):
        return False
    finally:
        client.close()


def _viewer():
    """Reuse a loopback viewer, or spawn just the viewer. Never start a model here."""
    port = int(_room()["port"])
    if _probe(port):
        return E.url()
    log = E.home() / "studio-server.log"
    with log.open("ab") as stream:
        child = subprocess.Popen(
            [sys.executable, "-B", "-m", "studio_session.server"], cwd=E.home(),
            env=os.environ | _environment(), stdin=subprocess.DEVNULL, stdout=stream,
            stderr=subprocess.STDOUT, start_new_session=True)
    for _ in range(40):
        time.sleep(.15)
        if _probe(port):
            return E.url()
        if child.poll() is not None:
            break
    raise RuntimeError(f"工作台未在本机 {port} 端口就绪。请检查端口或 {log}")


def _prepare(session, setup=None):
    """Export only the current first-party roster to a fresh local workspace."""
    from cyberstudio.service import Cyber

    _room()
    E.bind()
    path = E.home() / "workspace" / session
    path.mkdir(mode=0o700, parents=True, exist_ok=setup is not None)
    guide = _guide(setup)
    child_guide = ("按本次委派研究，方法由你按证据决定。可以使用宿主原生工具、Shell 和编辑器编写和调试任意实验程序。"
                   "阅读工作区 RESEARCH.md。本机只做单次轻量检查，用 ./research 运行 Python；训练、搜索和批量仿真用 ./remote 放到用户选的服务器，"
                   "并行度和卡数自己定，显卡只会分到空闲的。每次尝试都会记录，用 --method 和 --reason 写清方法类别和目的。"
                   "历史角色描述中的局部实验命令不适用于本项目。"
                   if setup and setup.get("fresh") else CHILD)
    for name in ("AGENTS.md", "CLAUDE.md"):
        # A returning user may have edited the host's guidance.
        if not (path/name).exists() or not (setup and setup.get("fresh")):
            (path / name).write_text(guide, encoding="utf8")
    if setup and setup.get("fresh"):
        from .lab_workspace import initialize
        initialize(path,setup)
        if (path/".studio-roles-ready").is_file():
            return path
    svc = Cyber(role="researcher", session=session)
    try:
        for key, directory in (("claude-code", ".claude"), ("codex", ".codex")):
            files = svc.team_export(key, path / directory / "agents", list(E.ROLES))
            if len(files) != len(E.ROLES):
                raise RuntimeError("当前角色模板不全。请重新配置工作台。")
            for filename in files:
                file = Path(filename)
                text = file.read_text(encoding="utf8").replace("`run_submit` 去算", "`studio_step` 按委派执行")
                if key == "codex":
                    doc = tomllib.loads(text)
                    doc["developer_instructions"] = child_guide + "\n\n" + doc["developer_instructions"]
                    text = "".join(f"{k} = {_toml(v)}\n" for k, v in doc.items())
                else:
                    front, body = text.split("\n---\n", 1)
                    text = front + "\n---\n" + child_guide + "\n\n" + body
                file.write_text(text, encoding="utf8")
    finally:
        svc.close()
    if setup and setup.get("fresh"):
        (path/".studio-roles-ready").touch()
    return path


def _guide(setup):
    if not setup:
        return GUIDE
    if setup.get("fresh"):
        return experiment.guide(setup)
    if setup.get('recipe'):
        return (CHILD+'\n未收到委派号时你是 CyberAgent 主代理，按本次用户授权发起任务。'
                +'使用 lead_instance_id 登记委派，向宿主子代理发送委派编号。'
                +'以团队回报、运行和收据为依据，报告新发现与下一步。'+experiment.guide(setup))
    # A configured session must not receive conflicting defaults from the generic launcher.
    instructions=GUIDE.replace("新研究默认用 studio_open(goal,task='01_ignite',scope='dynamics') 获取 project_id、lead_instance_id、root_delegation_id 和 dashboard。","按本次实验配置选择工具。")
    if setup['scope'] != 'dynamics':
        instructions=instructions.partition('## 动力学研究')[0]
        if setup['scope']=='kinematic':
            instructions+='参考准备可用 studio_step 做 diagnose、repair、train、inspect。各人 team_report，交回用 studio_decide。audit 核实训练、复验并给 accept_kinematics 后，负责人回报并用 studio_finish 归档。'
    return instructions+experiment.guide(setup)


def _hooks(session, room=None):
    """Claude Code hooks that record subagent start/stop. A host that does not inherit this room's
    environment (the desktop app) gets the room on the command line."""
    hook = [sys.executable, '-B', '-m', 'studio_session.observe', session]
    if room is not None:
        hook = ['env', 'CYBERSTUDIO_ROOM=' + str(room), *hook]
    return {k: [{"hooks": [{"type": "command", "command": shlex.join(hook), "async": True}]}] for k in ('SubagentStart', 'SubagentStop')}


def _command(host, session, path, prompt, setup=None):
    """Session-local MCP overrides work independently of project config discovery."""
    binary = shutil.which(COMMANDS[host])
    if not binary:
        raise RuntimeError(f"PATH 中没有 {COMMANDS[host]}。可用 ./cyberstudio demo 进行本机演练。")
    mcp = _mcp(host, session)
    cmd = [str(Path(binary).absolute())]
    if host == "claude-code":
        agents = {}
        for f in sorted((path / ".claude" / "agents").glob("*.md")):
            if f.stem not in E.ROLES:continue
            front, body = f.read_text(encoding="utf8").split("\n---\n", 1)
            desc = next(s.partition(":")[2] for s in front.splitlines() if s.startswith("description:"))
            agents[f.stem] = {"description": json.loads(desc), "prompt": body}
        cmd += ["--settings", _json({"hooks": _hooks(session)}), "--mcp-config", _json({"mcpServers": {"cyberstudio": {"type": "stdio", **mcp}}}),
                "--agents", _json(agents), "--append-system-prompt", _guide(setup)]
    else:
        mcp.update(required=True, startup_timeout_sec=40, tool_timeout_sec=600)
        cmd += ["-C", str(path), "-c", "mcp_servers.cyberstudio=" + _toml(mcp)]
        # The workspace guide is additive. Do not override the user's developer instructions.
        # Also supply the named roles for clients which skip untrusted project
        # config. Separate config files contain only supported agent overrides.
        conf = path / "role-config"
        conf.mkdir(exist_ok=True)
        for f in sorted((path / ".codex" / "agents").glob("*.toml")):
            if f.stem.replace("_","-") not in E.ROLES:continue
            doc = tomllib.loads(f.read_text(encoding="utf8"))
            profile = conf / f.name
            profile.write_text("developer_instructions = " + _toml(doc["developer_instructions"])
                               + "\n[mcp_servers]\ncyberstudio = " + _toml(mcp) + "\n", encoding="utf8")
            role = dict(description=doc["description"], config_file=str(profile))
            cmd += ["-c", "agents." + doc["name"] + "=" + _toml(role)]
    if prompt:
        cmd += ["--", prompt]
    return cmd


def _launch(host, prompt, setup=None):
    _room()
    if not shutil.which(COMMANDS[host]):
        raise RuntimeError(f"找不到 {COMMANDS[host]} 命令，先用 ./cyberstudio doctor 查看本机状态。")
    from . import conversation
    inline = setup is not None and (prompt is None or bool(prompt))
    if inline and prompt is None:
        prompt=conversation.ask(setup)
        if not prompt:
            return 0
    session = setup['id'] if setup else "studio-" + E.make_id()
    path = _prepare(session, setup)
    cmd = _command(host, session, path, '' if inline else prompt, setup)
    url = _viewer()
    if setup:
        url += '/#session/'+session
        if setup.get('recipe'):
            print(f"  接续命令  cyberstudio studio research --host {COMMANDS[host]} --task {setup['recipe']} --resume {session}",flush=True)
    if not (inline and setup.get('recipe')):
        print(f"\n  CyberStudio  /  {HOSTS[host]}  ·  {session}\n  工作台  {url}",flush=True)
    child_env = {k:v for k,v in os.environ.items() if not k.startswith('CYBER_')}
    child_env.update(_environment())
    from .host_guard import supervise
    guard_log = E.home() / "guard.jsonl"
    if not setup:
        print("  本次请求通过宿主账户运行。请勿提交原始素材或密钥。",flush=True)
        # The native terminal keeps the host in the foreground; the guard only watches its process tree.
        return supervise(cmd,cwd=path,env=child_env,log=guard_log)
    experiment.update(session,state='active')
    try:
        if inline:
            result=conversation.research(host, cmd, prompt, path, child_env, setup)
            input('\n  按回车返回 CyberStudio › ')
            return result
        print("  已关联当前配置。结束原生对话后会回到实验工作区。",flush=True)
        return supervise(cmd,cwd=path,env=child_env,log=guard_log)
    finally:
        experiment.update(session,state='returned')


def _doctor():
    """A read-only check. Do not inspect host login state or open an unbound lab."""
    messages = []
    for key, binary in COMMANDS.items():
        messages.append((bool(shutil.which(binary)), HOSTS[key] + " · " + binary + " 命令"))
    ready = True
    try:
        cfg = _room()
        root = Path(cfg["package"])
        viewer = Path(cfg["viewer"])
        db = E.home() / "lab/var/cyber.db"
        with contextlib.closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as con:
            def exists(key):
                ref = cfg["assets"].get(key,'')
                return bool(ref.startswith("artifact:") and con.execute(
                    "SELECT 1 FROM artifacts WHERE artifact_id=?", (ref.split(":", 1)[1],)).fetchone())
            required = {"ext.physdiag.event-check@0.2.0",
                        *(f"ext.f501.{op}@0.1.0" for op in ("repair", "train", "inspect"))}
            installed = {row[0] for row in con.execute("SELECT algo_ref FROM algorithms WHERE status='active'")}
            checks = [
                (all(exists(key) and all(f'ext.f501.{key}-{op}@0.1.0' in installed
                    for op in ('baseline','train','evaluate')) for key in ('release','chair'))
                    and (E.home()/'engines/chair-317/bin/python').is_file(), '放回工具与双手拉椅 · 两套物理环境'),
                (exists('dynamics') and all('ext.f501.dynamic-'+op+'@0.1.0' in installed for op in ('baseline','train','evaluate')),
                 'Flow15 快照与本机动力学实验'),
                (required <= installed, "诊断、修复、训练与复验算法登记"),
                (all(exists(k) for k in ("package", E.A, E.B)), "实验库 · 已锁定场景与两份原始任务定义"),
                (E.sha(root / "reference/robot_seed.npz") == cfg["seed_sha256"]
                 and E.sha(root / "assets/scene.xml") == cfg["scene_sha256"], "动作参考与场景摘要"),
                (all((viewer / f).is_file() for f in ("scene.json", "scene.bin")), "三维回放资源")]
        ready = all(ok for ok, _ in checks)
        messages.extend(checks)
        print("  工作台  " + E.url() + ("  ·  已启动" if _probe(int(cfg["port"])) else "  ·  启动时自动打开服务"))
    except (ValueError, OSError, KeyError, sqlite3.Error) as e:
        ready = False
        messages.append((False, str(e)))
    for ok, label in messages:
        print(("  ✓ " if ok else "  · 未就绪  ") + label)
    print("  只检测本机命令与素材，未验证登录或调用模型。")
    return 0 if ready else 1


def _menu():
    from . import christmas

    choice = christmas.choose()
    return {"1": "claude", "2": "codex", "3": "demo", "4": "web", "q": None}[choice]


def main(argv=None):
    parser = argparse.ArgumentParser(prog="cyberstudio studio", description="CyberStudio · 本机受控研究工作台")
    subs = parser.add_subparsers(dest="mode", required=True)
    for command in ("claude", "codex"):
        item = subs.add_parser(command, help="选择实验与计算环境，使用 " + HOSTS[_host(command)] + "。附带提示词可直接启动")
        item.add_argument("prompt", nargs="*", help="可选的一句话任务指令")
    from .recipes import BY_ID
    research = subs.add_parser('research',help='打开所选任务卡，确认后交给宿主研究')
    research.add_argument('--task', choices=BY_ID, required=True)
    research.add_argument('--host', choices=('claude','codex'),required=True)
    research.add_argument('--resume',help='同一工作区编号，只接续已授权项目')
    demo = subs.add_parser("demo", help="执行本机规则演练，无外部模型")
    demo.add_argument('--recipe',choices=('press','release','chair'),help='按预置本机任务运行离线规则演练')
    demo.add_argument("--task", choices=E.TITLES, help="旧版参考准备，指定后切换运动学演练")
    demo.add_argument("--iterations",type=int,choices=(3,6,10),default=6)
    demo.add_argument("--mode",dest="feedback",choices=("support","index","both"),default="both")
    demo.add_argument("--method", choices=("event", "bc"), default="event")
    demo.add_argument("--epochs", choices=(40, 80, 120), type=int, default=80)
    demo.add_argument("--ref", choices=("seed", "review"), default="review")
    subs.add_parser("web", help="打开本地工作台")
    subs.add_parser("doctor", help="检查本机命令和素材")
    setup = subs.add_parser("setup", help="登记本地场景和三维资源")
    setup.add_argument("--package", required=True, help="Studio_F501 目录")
    setup.add_argument("--viewer", required=True, help="含 scene.bin 和 scene.json 的目录")
    setup.add_argument("--port", type=int, default=4343)
    mcp = subs.add_parser("mcp", help="本机宿主 stdio 入口")
    mcp.add_argument("--host", choices=HOSTS, required=True)
    mcp.add_argument("--session", required=True)
    os.environ.update(E.temporary_environment())
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        if args[:1]==["research-lab"]:
            from .fresh import main as new_main
            return new_main(args[1:])
        profile=E.home()/"first-use.json"
        if args==["web"] and profile.is_file() and E.read(profile).get("active"):
            preview=Path(E.read(profile)["kit"])/"index.html"
            print(preview)
            webbrowser.open(preview.as_uri())
            return 0
        if (not args or args in (["claude"],["codex"])) and sys.stdin.isatty() and profile.is_file():
            cfg=E.read(profile)
            if cfg.get("active"):
                from .fresh import menu
                return menu(cfg,_host(args[0]) if args else None)
        if args[:1]==['gpu']:
            from .gpu_remote import main as remote_main
            return remote_main(args[1:])
        if not args and not sys.stdin.isatty():
            parser.print_help()
            return 0
        # Shortcuts with an explicit prompt (including the web command) remain direct.
        while not args or (len(args)==1 and args[0] in ("codex","claude") and sys.stdin.isatty()):
            choice = args[0] if args else _menu()
            if choice is None:
                return 0
            if choice=='demo':
                from . import workspace
                from .recipes import TASKS
                local_items=[t for t in TASKS if not t.remote]
                assets=_room()['assets']
                response=workspace.pick('本机演练',0,'选择本机演练',
                    [workspace.Option(t.title,t.window,t.asset in assets) for t in local_items],
                    ['Apollo × CyberHand（CyberDex）  /  真实 MuJoCo 积分'],
                    '只执行固定规则示例，不调用模型或远程训练机。')
                if response=='back':
                    args=[]
                    continue
                if response=='quit':return 0
                args=['demo','--recipe',local_items[response].key]
                break
            if choice not in ("claude","codex"):
                args=[choice]
                break
            from . import workspace
            host = _host(choice)
            if workspace.run(host, HOSTS[host], _room(), _launch, _viewer, webbrowser.open) != 'back':
                return 0
            args=[]
        a = parser.parse_args(args)
        if a.mode == 'research':
            if not sys.stdin.isatty():raise ValueError("请在终端核对设备与本次预算")
            from . import workspace
            host=_host(a.host)
            if not a.resume and profile.is_file() and E.read(profile).get("active"):
                from .fresh import menu
                return menu(E.read(profile),host,initial_task=a.task)
            if a.resume:
                cfg=experiment.read(a.resume)
                if not cfg or cfg.get('recipe')!=a.task or cfg['host']!=HOSTS[host] or not cfg.get('approved'):
                    raise ValueError('未找到匹配的已确认会话')
                experiment.validate(cfg)
                workspace._after(host,cfg,_launch,_viewer,webbrowser.open,'已关联原工作区。')
            else:
                workspace.run(host,HOSTS[host],_room(),_launch,_viewer,webbrowser.open,initial=a.task)
            return 0
        if a.mode == "setup":
            view = Path(a.viewer).expanduser()
            if not all((view / f).is_file() for f in ("scene.json", "scene.bin")):
                raise ValueError("三维资源目录需要 scene.json 与 scene.bin。")
            print(json.dumps(E.setup(a.package, view, a.port), ensure_ascii=False, indent=2))
        elif a.mode == "doctor":
            return _doctor()
        elif a.mode == "mcp":
            _mcp(a.host, a.session)
            _room()
            from .gateway import serve
            serve(HOSTS[a.host], a.session)
        elif a.mode == "web":
            url = _viewer()
            print(url, flush=True)
            webbrowser.open(url)
        elif a.mode == "demo":
            from . import demo as local
            url = _viewer()
            print("本机演练 · 不调用模型  " + url, flush=True)
            if a.task:
                print("参考准备 · 只拟合姿态，不运行物理控制",flush=True)
                rec = local.run(task=a.task,method=a.method,epochs=a.epochs,ref=a.ref,
                                notify=lambda *args: print(*args,flush=True))
            else:
                from .dynamics import demo_run
                rec=demo_run(a.iterations,a.feedback,recipe=a.recipe or 'press',notify=lambda *args: print(*args,flush=True))
            print("查看本轮结果  " + url + "/#run/" + rec["id"], flush=True)
        else:
            return _launch(_host(a.mode), " ".join(a.prompt))
        return 0
    except (KeyboardInterrupt, EOFError):
        return 130
    except (OSError, ValueError, KeyError, RuntimeError, ImportError, sqlite3.Error, subprocess.SubprocessError) as exc:
        print("CyberStudio · " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
