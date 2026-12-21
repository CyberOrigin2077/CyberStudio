"""安装引导与安装状态。装上包之后的第一条命令是 `cyber onboard`：

    ① 数据目录   建实验库与 vault，登记内置能力（重复执行是安全的，也用于升级之后刷新登记）
    ② 运行环境   解释器、MuJoCo、离屏渲染，以及内容提供方会用到的外部工具
    ③ 模型       给自带代理登记一个模型配置（外部代理不需要）。只记“放密钥的环境变量叫什么”，密钥本身不问、不存、不显示
    ④ 内容       把已安装的内容提供方的能力登记进来；要联网下载的步骤不会默认执行
    ⑤ 下一步     按现状给出接下来该敲的命令

每一步都可以用参数给定，所以它既能交互使用，也能写进脚本。这个模块只做编排和显示，登记都走服务层。
"""
from __future__ import annotations

import os
import shutil
import sys
import time
from typing import Callable

from . import __version__
from .config import (PACKAGE_DIR, SOURCE_ROOT, AuthenticationError, cyber_home, data_root, install_mode,
                     recorded_vault)

TOOLS = (("uv", "内容提供方建上游环境"), ("git", "拉取上游源码"), ("ssh", "远程执行环境"), ("rsync", "远程执行环境"),
         ("node", "面板前端的测试（只在开发时需要）"))


def install_info(store=None) -> dict:
    """这次运行用的是哪一份安装、数据在哪里。"""
    out = {"mode": install_mode(), "version": __version__, "package_dir": str(PACKAGE_DIR),
           "source_root": str(SOURCE_ROOT) if SOURCE_ROOT else None, "data_root": str(data_root()),
           "home": str(store.home if store is not None else cyber_home()),
           "overrides": {k: os.environ[k] for k in ("CYBER_ROOT", "CYBER_HOME", "CYBER_VAULT") if os.environ.get(k)}}
    if store is not None:
        out |= {"vault": str(recorded_vault(store)), "initialized_at": store.meta("initialized_at")}
    return out


def environment(render: bool = True) -> dict:
    """运行环境：解释器与核心依赖的版本、离屏渲染能不能用、外部工具在不在。"""
    from .config import environment_lock
    env = dict(environment_lock())
    out = {"versions": env, "python_ok": sys.version_info >= (3, 11), "mujoco_ok": bool(env.get("mujoco")),
           "tools": {name: bool(shutil.which(name)) for name, _ in TOOLS}}
    if render:
        from .physics.render import check
        out["render"] = check()
    return out


def models_info(svc) -> dict:
    rows = svc.model_profiles()
    return {"profiles": [{k: r.get(k) for k in ("name", "provider", "model", "base_url", "api_key_env", "key_present")}
                         for r in rows], "default": svc.default_model()}


def check_model(svc, name: str) -> dict:
    """向模型服务发一次很短的请求，确认地址、模型名和密钥都对。会消耗少量额度，所以只在明确要求时执行。"""
    from .agent.models import ModelError, get_model
    t0 = time.time()
    try:
        model = get_model(name, svc.store)
        turn = model.complete(system="", messages=[{"role": "user", "content": "只回复两个字：收到"}], tools=[])
    except (ModelError, ValueError) as e:
        return {"model": name, "ok": False, "error": str(e)}
    return {"model": name, "ok": True, "reply": (turn.text or "").strip()[:40], "seconds": round(time.time() - t0, 1),
            "usage": {k: turn.usage.get(k) for k in ("input_tokens", "output_tokens")}}


def _setup_step(p: dict) -> dict | None:
    """一份内容接下来该做的那一步；已经就绪就没有。"""
    c = next((c for c in p.get("checks") or [] if not c["ok"] and not c.get("optional") and c.get("hint")), None)
    return c and {"why": f"{p.get('title', p['name'])}：{c['name']}还没有就绪", "command": c["hint"]}


def next_steps(svc, models: dict, providers: list[dict]) -> list[dict]:
    """按现状给出接下来该做的事。每条是 {"why", "command"}；命令里不含机器相关的路径，也不含密钥。"""
    # 先有能直接跑的内容（带着一句可以直接说的话），再接代理；别的内容排在后面
    first = [p for p in providers if p.get("try") and not p.get("ready") and not p.get("error")][:1]
    steps = [s for p in first if (s := _setup_step(p))]
    steps.append({"why": "用自然语言下任务：让 Claude Code、Codex、Antigravity 这类代理接进来（给出各自的接入命令，不改任何文件）",
                  "command": "cyber mcp config"})
    default = models["default"]
    prof = next((p for p in models["profiles"] if p["name"] == default), None)
    if not models["profiles"]:
        steps.append({"why": "或者用平台自带的代理：它需要登记一个模型（平台不带模型，只带适配器）",
                      "command": "cyber onboard --model-name <模型名> --base-url <服务地址> --api-key-env <放密钥的环境变量名>"})
    elif prof is None:
        steps.append({"why": "登记了多个模型配置，还没有选默认的", "command": "cyber agent model-default <配置名>"})
    elif not prof["key_present"]:
        steps.append({"why": f"自带代理的模型配置 {prof['name']} 的密钥还没有放进环境变量（只用外部代理的话不需要；"
                             "要用就在自己的终端里设置，不要写进文件）",
                      "command": f"export {prof['api_key_env']}=…"})
    for p in providers:
        if p.get("error"):
            steps.append({"why": f"内容提供方 {p['name']} 加载失败：{p['error']}", "command": f"cyber provider show {p['name']}"})
            continue
        if p not in first and (step := _setup_step(p)):
            steps.append(step)
    if prof is not None and prof["key_present"]:
        steps.append({"why": "用自带代理下一个任务（代理自己发现能力、提交运行、汇报结果）", "command": 'cyber agent run "<任务>"'})
    steps.append({"why": "看看现在登记了哪些能力", "command": "cyber capabilities"})
    steps.append({"why": "打开研发控制中心", "command": "cyber serve"})
    return steps


def start_page(svc) -> dict:
    """面板的“开始”页：内容就绪了没有、代理接上了没有、能做什么、最近的研究。"""
    from . import catalog
    from .agent import mcp_server as M
    from .org import process
    store = svc.store
    env = {k: os.environ[k] for k in ("CYBER_ROOT", "CYBER_HOME", "CYBER_VAULT") if os.environ.get(k)}
    where = store.home.resolve()
    home = None if where == cyber_home() else str(where)
    names = {c["id"]: c["name_zh"] for s in catalog.taxonomy()["stages"] for c in s["capabilities"]}
    stages = [{"id": s["id"], "name": s["name_zh"], "capabilities": []} for s in catalog.taxonomy()["stages"]]
    for g in svc.capabilities():
        row = next((s for s in stages if s["id"] == g["stage"]), None)
        if row is not None:
            row["capabilities"].append({"id": g["capability"], "name": names.get(g["capability"], g["capability"]), "providers": [
                {"id": p["algorithm_id"], "summary": p["summary"], "ready": p["runtime"]["registered"]} for p in g["providers"]]})
    return {
        "providers": [{k: p.get(k) for k in ("name", "title", "summary", "ready", "error", "try")}
                      | {"todo": [{"name": c["name"], "hint": c["hint"]} for c in p.get("checks") or [] if not c["ok"] and not c.get("optional")]}
                      for p in svc.providers()],
        "clients": [M.client_config(c, home=home, env=env) for c in ("claude-code", "codex", "antigravity")],
        "seen": [dict(r) for r in store.q("SELECT host, host_client, COUNT(*) calls, MAX(recorded_at) last FROM org_observations "
                                          "WHERE trust='platform' AND kind='call.started' GROUP BY host, host_client ORDER BY last DESC")],
        "stages": stages, "segments": process.segments(store)[:6]}


def dashboard_in_use(store) -> bool:
    """单指绳驱手指那套研发看板（总览、仿真实验、研发管线、性能演进、科研中心）有没有东西可看：这个库跑过平台自带的实现，或做过成组的对照实验。
    新用户的库里没有，面板就不摆出来。"""
    from .ops import BUILTINS
    ops = {r["op"].partition("@")[0] for r in store.q("SELECT DISTINCT op FROM node_runs WHERE op IS NOT NULL")}
    return bool(ops & set(BUILTINS)) or store.q1("SELECT 1 FROM experiments LIMIT 1") is not None


def report(svc, *, render: bool = True) -> dict:
    """安装状态的只读汇总（cyber doctor 用）。"""
    models, provs = models_info(svc), svc.providers()
    from .ops import jobenv
    envs = []
    for e in svc.runtime_envs():
        local = not e.get("host")
        envs.append({"name": e["name"], "host": e.get("host", ""), "python": e["python"],
                     "ok": (not local) or os.path.exists(e["python"]), "problems": jobenv.problems(svc.store, e)})
    from . import content
    return {"install": install_info(svc.store), "environment": environment(render), "models": models,
            "content_problems": content.problems(), "providers": provs, "runtime_envs": envs,
            "next": next_steps(svc, models, provs)}


def _ask(ask: Callable[[str], str], prompt: str, default: str = "") -> str:
    v = ask(f"{prompt}" + (f" [{default}]" if default else "") + "：").strip()
    return v or default


def run(home: str | None = None, *, model: dict | None = None, skip_model: bool = False,
        provider_names: list[str] | None = None, skip_providers: bool = False, check: bool = False,
        interactive: bool = False, ask: Callable[[str], str] = input, say: Callable[[str], None] = print) -> dict:
    """执行安装引导。model 是 {"profile", "provider", "model", "base_url", "api_key_env"}；给了就登记并设为默认。
    interactive 为真时，缺的信息会问；为假时不问任何问题，缺的步骤跳过并在“下一步”里说明。"""
    from .seed import ensure_tokens
    from .service import Cyber
    from .store import Store

    say("① 数据目录")
    store = Store(home)
    first = store.meta("initialized_at") is None
    if first:
        ensure_tokens()                  # 首次：在 vault 里生成角色令牌；执行引导的人就是这台机器上的平台身份
    try:
        svc = Cyber(store=store, role="platform")
    except AuthenticationError as e:
        raise AuthenticationError("取不到平台身份：这个实验库登记的 vault 不在当前可读的位置，或令牌不对。"
                                  "引导要由初始化这个实验库的人执行（或设置 CYBER_TOKEN）") from e
    init = svc.init()
    info = install_info(svc.store)
    say(f"   {'已建立' if first else '已存在，登记已刷新'}：{info['home']}"
        f"（{'源码检出' if info['mode'] == 'source' else '装成包'}，版本 {info['version']}）")
    say(f"   vault：{info['vault']}（角色令牌与封存参数；不要提交、不要共享）")
    say(f"   内置能力 {len(svc.store.algorithms())} 个" + (f"，这次新登记 {len(init['builtins_registered'])} 个"
                                                          if init["builtins_registered"] else ""))

    say("② 运行环境")
    env = environment()
    v = env["versions"]
    say(f"   Python {v['python']}{'' if env['python_ok'] else '（需要 3.11 或更高）'} · MuJoCo {v.get('mujoco') or '没有装上'}"
        f" · 离屏渲染{'可用' if env.get('render') == 'ok' else '不可用（只影响回放画面）'}")
    lacking = [f"{name}（{use}）" for name, use in TOOLS[:4] if not env["tools"][name]]
    if lacking:
        say("   没找到：" + "、".join(lacking) + "。用到对应功能时再装即可")

    say("③ 模型")
    before = models_info(svc)
    if model is None and not skip_model and not before["profiles"] and interactive:
        if _ask(ask, "   现在给自带代理登记一个模型吗？要接一个讲 OpenAI 接口的服务；只用 Claude Code、Codex 这类外部代理的话不需要（y/n）",
                "y").lower().startswith("y"):
            base = _ask(ask, "   服务地址（Base URL，例如 https://api.example.com/v1）")
            name = _ask(ask, "   模型名")
            envvar = _ask(ask, "   放 API 密钥的环境变量叫什么（只要名字，不要密钥）", "OPENAI_API_KEY")
            if base and name:
                model = {"profile": _ask(ask, "   给这个配置起个名字", "default"), "provider": "openai-compatible",
                         "model": name, "base_url": base, "api_key_env": envvar}
    if model is not None and not skip_model:
        prof = svc.set_model_profile(model.get("profile") or "default", provider=model.get("provider") or "openai-compatible",
                                     model=model["model"], base_url=model.get("base_url") or "",
                                     api_key_env=model.get("api_key_env") or "")
        svc.set_default_model(prof["name"])
    models = models_info(svc)
    if not models["profiles"]:
        say("   还没有登记模型。只有平台自带的代理需要它；命令行、SDK、面板，以及通过 MCP 接进来的外部代理都不需要")
    for p in models["profiles"]:
        say(f"   {p['name']}{'（默认）' if p['name'] == models['default'] else ''}：{p['provider']} · {p['model']} · {p['base_url']}"
            f" · 密钥取自环境变量 {p['api_key_env']}（{'已设置' if p['key_present'] else '还没有设置'}）")
    checked = None
    if check and models["default"]:
        say(f"   向 {models['default']} 发一次测试请求…")
        checked = check_model(svc, models["default"])
        say(f"   {'✓ 模型有回应' if checked['ok'] else '✗ 没有调通'}：" +
            (f"{checked['reply']!r}，{checked['seconds']} 秒" if checked["ok"] else checked["error"]))

    say("④ 内容")
    from . import providers as P
    eps = P.discover()
    own = [n for n, ep in eps.items() if P.first_party(ep)]      # 第三方的不在这里登记：要由人明确执行 provider setup
    wanted = [] if skip_providers else (provider_names if provider_names is not None else own)
    unknown = [n for n in wanted if n not in eps]
    if unknown:
        raise KeyError(f"没有装这些内容提供方：{'、'.join(unknown)}。已安装的：{'、'.join(eps) or '（一个也没有）'}")
    setups = {}
    for n in wanted:
        if n not in own:
            setups[n] = {"ok": False, "error": "第三方的内容提供方，安装引导不导入它的代码"}
            continue
        try:
            setups[n] = {"ok": True, "result": svc.provider_setup(n)["result"]}
        except Exception as e:  # noqa: BLE001 —— 一个提供方出错不挡住其余的
            setups[n] = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    provs = svc.providers()
    if not provs:
        say("   没有装内容提供方")
    for p in provs:
        mark = "✓" if p.get("ready") else "…"
        say(f"   {mark} {p.get('title', p['name'])}（{p['name']}）：" + ("可以用了" if p.get("ready") else
                                                                    p.get("error") or p.get("hint") or "已登记，还缺东西"))
        for c in p.get("checks") or []:
            if not c["ok"]:
                say(f"       {'（可选）' if c.get('optional') else '缺'} {c['name']}：{c['detail']}")
        if n_err := (setups.get(p["name"]) or {}).get("error"):
            say(f"       登记时出错：{n_err}")

    say("⑤ 下一步")
    steps = next_steps(svc, models, provs)
    for s in steps:
        say(f"   · {s['why']}\n       {s['command']}")
    return {"install": info, "first_time": first, "environment": env, "models": models, "model_check": checked,
            "provider_setup": setups, "providers": provs, "next": steps}
