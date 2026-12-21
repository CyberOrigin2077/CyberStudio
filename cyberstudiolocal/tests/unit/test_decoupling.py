"""核心不依赖内容（M1-6）：核心的源码里没有 Sim2Sim、hand2sim 与单指；没装它们的时候，命令行、面板与运行照常；第三方的提供方不会被自动导入。

整套测试挡住 Sim2Sim 跑一遍：CYBER_TEST_BLOCK=sim2sim pytest tests/unit tests/acceptance（见 tests/conftest.py）。
"""
from __future__ import annotations

import ast
import importlib
import json
import os
import subprocess
import sys
import time
import types
from pathlib import Path

import anyio
import pytest

from cyberstudio import content, providers, server
from cyberstudio.cli import main
from cyberstudio.security import PermissionDenied

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "src" / "cyberstudio"
CONTENT = {"sim2sim", "hand2sim", "singlefinger", "physdiag", "research_team", "f501_lab"}


# ------------------------------------------------------------------ 源码
def _imported(path: Path):
    """一个文件导入的模块名，包括 import_module("…") 这种写法。"""
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            yield node.module
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) in ("import_module", "__import__"):
            yield from (a.value for a in node.args[:1] if isinstance(a, ast.Constant) and isinstance(a.value, str))


def test_core_never_imports_content():
    files = sorted(CORE.rglob("*.py"))
    assert len(files) > 40
    assert not [f"{f.relative_to(ROOT)} 导入了 {m}" for f in files for m in _imported(f) if m.split(".")[0] in CONTENT]


def test_core_panel_never_mentions_content():
    files = [f for f in [*(CORE / "web").rglob("*"), CORE / "server.py"] if f.is_file()]
    assert len(files) > 20
    assert not [str(f.relative_to(ROOT)) for f in files for c in CONTENT
                if c in f.name.lower() or c.encode() in f.read_bytes().lower()]


# ------------------------------------------------------------------ 没装内容
@pytest.fixture()
def without(tmp_path):
    """没装某几份内容的环境：import 抛 ModuleNotFoundError，入口点里也没有它们。给出在子进程里执行 Python 的函数。"""
    def make(*names):
        env = {k: v for k, v in os.environ.items() if not k.startswith("CYBER_")} | {
            "CYBER_TEST_BLOCK": ",".join(names), "PYTHONPATH": os.pathsep.join([str(ROOT / "tests" / "import_block"), str(ROOT / "src")]),
            "CYBER_HOME": str(tmp_path / "var"), "CYBER_VAULT": str(tmp_path / "vault")}

        def run(*args, rc=0):
            r = subprocess.run([sys.executable, *map(str, args)], env=env, cwd=tmp_path, capture_output=True, text=True, timeout=300)
            assert r.returncode == rc, (args, r.returncode, r.stdout[-1500:], r.stderr[-3000:])
            return r
        run.cyber = lambda *args, rc=0: run("-m", "cyberstudio.cli", *args, rc=rc)
        run.panel = lambda *paths: json.loads(run("-c", SERVE, *paths).stdout)      # 地址 → [状态码, 内容]
        return run
    return make


PAGES = ("/", "/js/app.js", *(f"/api/{x}" for x in (
    "health", "start", "process", "overview", "summary", "evolution", "pipelines", "pipeline-view", "research", "twins", "tasks",
    "targets", "runs", "experiments", "comparisons", "memory", "activity", "modules", "algorithms", "budget", "latest-playback",
    "ext", "docs")))
SERVE = """
import json, sys, threading, urllib.error, urllib.request
from cyberstudio.server import make_server
srv = make_server(port=0)
threading.Thread(target=srv.serve_forever, daemon=True).start()
out = {}
for path in sys.argv[1:]:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}{path}", timeout=60) as r:
            out[path] = [r.status, r.read().decode()]
    except urllib.error.HTTPError as e:
        out[path] = [e.code, e.read().decode()]
print(json.dumps(out))
"""


def test_platform_works_without_sim2sim(without):
    """一个内容提供方也没有，只剩自带的单指。"""
    bare = without("sim2sim", "hand2sim", "physdiag", "research_team", "f501_lab")
    assert "No module named 'sim2sim'" in bare("-c", "import sim2sim.provider", rc=1).stderr       # 拦截本身有效
    assert "sim2sim" not in bare.cyber("--help").stdout
    r = bare.cyber("sim2sim", "list", rc=2)                       # 没有这个子命令：一行报错，没有堆栈
    assert "invalid choice: 'sim2sim'" in r.stderr and "Traceback" not in r.stderr

    bare.cyber("--as", "platform", "init", "--seed", "7")
    doc = json.loads(bare.cyber("--json", "doctor").stdout)
    assert doc["providers"] == [] and doc["algorithms"] and doc["integrity_failures"] == []
    assert json.loads(bare.cyber("--json", "provider", "list").stdout) == []
    # 这份规格改了评测回合数，只有平台身份能改
    run = json.loads(bare.cyber("--as", "platform", "--json", "run", ROOT / "fixtures/specs/pipeline_b_fixture.json").stdout)
    assert run["result"] and run["result"]["status"] == "succeeded", run

    gone = ("/api/sim2sim", "/api/ext/sim2sim", "/ext/sim2sim/sim2sim.js")
    got = bare.panel(*PAGES, "/api/lab/T0", *gone)
    assert {p: v for p, v in got.items() if v[0] != (404 if p in gone else 200)} == {}
    assert json.loads(got["/api/ext"][1]) == {"ext": []} and "sim2sim" not in got["/api/docs"][1]
    assert json.loads(got["/api/overview"][1])["runs"]["total"] == 1


def test_core_works_without_any_content(without):
    """一份内容也没有：核心照常启动，只是什么都没有。"""
    bare = without(*CONTENT)
    assert "No module named 'singlefinger'" in bare("-c", "import singlefinger", rc=1).stderr
    commands = bare.cyber("--help").stdout.split()
    assert "init" in commands and not {"demo", "fixtures", "sim2sim"} & set(commands)
    out = json.loads(bare.cyber("--as", "platform", "--json", "init", "--seed", "7").stdout)
    assert (out["builtins_registered"], out["twins"], out["tasks_added"], out["targets_added"]) == ([], {}, [], [])
    doc = json.loads(bare.cyber("--json", "doctor").stdout)
    assert (doc["algorithms"], doc["tasks"], doc["targets"], doc["providers"], doc["integrity_failures"]) == (0, 0, 0, [], [])
    assert "重装" in doc["content_problems"][0] and doc["content_problems"][0] in bare.cyber("doctor").stdout
    for args in (("probe", "source"), ("demo", "mock")):
        r = bare.cyber(*args, rc=2)
        assert r.stderr and "Traceback" not in r.stderr, args
    got = bare.panel(*PAGES, "/api/lab/T0")
    assert {p: v for p, v in got.items() if v[0] != (404 if p == "/api/lab/T0" else 200)} == {}
    assert all(json.loads(got[f"/api/{p}"][1]) == {p: []} for p in ("tasks", "targets", "twins", "algorithms"))


@pytest.mark.skipif(not os.environ.get("CYBER_TEST_BLOCK"), reason="只在 CYBER_TEST_BLOCK 挡住一份内容时有意义")
def test_block_covers_this_process_and_its_children():
    """整套测试挡住一份内容跑的时候，拦截确实在：不然那一遍等于没跑。"""
    for name in os.environ["CYBER_TEST_BLOCK"].split(","):
        with pytest.raises(ModuleNotFoundError):
            importlib.import_module(name)
        assert name not in providers.discover()
        r = subprocess.run([sys.executable, "-c", f"import {name}"], capture_output=True, text=True, timeout=60)
        assert r.returncode == 1 and f"No module named '{name}'" in r.stderr


# ------------------------------------------------------------------ 自带的内容（content.py）
def test_every_kind_of_process_has_the_bundled_content(env, tmp_path):
    """命令行、后台 worker、MCP 服务，各起一个进程：都跑得了内置实现。（没有加载到的，规划时就会拒绝。）"""
    from mcp import Client

    from tests.unit.test_mcp import _body, _params
    spec = {"nodes": [{"id": "probes", "op": "builtin.probe.design", "config": {"template": "fixture-linear-v1", "probe_ids": ["step-mcp-s"]}}]}
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(spec))

    def cyber(*args):
        r = subprocess.run([sys.executable, "-m", "cyberstudio.cli", "--home", str(env.home), "--json", *map(str, args)],
                           capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, r.stderr[-2000:]
        return json.loads(r.stdout)

    async def mcp():
        async with Client(_params(env)) as c:
            return _body(await c.call_tool("run_plan", {"spec": spec}))
    assert cyber("plan", path)["ok"] and anyio.run(mcp)["ok"]
    rid = cyber("run", path, "--detach")["run_id"]
    until = time.time() + 60
    while (run := env.store.run(rid))["status"] in ("submitted", "running") and time.time() < until:
        time.sleep(0.2)
    assert run["status"] == "succeeded", run["result"]


def test_only_bundled_content_is_loaded_and_one_failure_is_isolated(monkeypatch):
    """只认本发行包的；重复调用只登记一次；一份加载不了不影响别的，原因记下来，cyber doctor 会说。"""
    def broken(c):
        raise RuntimeError("坏了")
    seen = []
    eps = [types.SimpleNamespace(name=name, module=f"{name}_pkg.content", load=lambda f=f: f, dist=types.SimpleNamespace(name=dist, version="1"))
           for name, f, dist in (("bad", broken, "cyberstudio"), ("good", seen.append, "cyberstudio"), ("other", seen.append, "other"))]
    monkeypatch.setattr(content, "metadata", types.SimpleNamespace(entry_points=lambda group: eps if group == content.GROUP else []))
    for name, empty in (("_started", False), ("LOADED", []), ("ERRORS", {}), ("PACKAGES", {"cyberstudio"})):
        monkeypatch.setattr(content, name, empty)
    for _ in range(2):
        content.ensure_loaded()
    assert seen == [content] and content.LOADED == ["good"] and content.PACKAGES == {"cyberstudio", "good_pkg", "bad_pkg"}
    assert content.problems() == ["自带的内容 bad 加载失败：RuntimeError: 坏了"]
    assert content.commands() == {}, "声明导入不了：少它的子命令，cyber --help 照常"


# ------------------------------------------------------------------ 内容装了、但导入不了
def _entry_point(name, load, *, dist="cyberstudio"):
    return types.SimpleNamespace(name=name, value=f"{name}_pkg.provider", load=load,
                                 dist=types.SimpleNamespace(name=dist, version="1.0") if dist else None)


def test_broken_content_only_affects_itself(env, monkeypatch, capsys):
    def broken():
        raise ModuleNotFoundError("No module named 'lost_pkg'")
    page = {"title": "好的", "workspace": "lab", "nav": {"tag": "G", "label": "g", "note": ""}, "web": ROOT, "files": (),
            "page": "g.js", "style": "g.css", "docs": {"good-doc": ("STATUS.md", "说明"), "status": ("x.md", "盖不掉核心的"), "out": ("../x.md", "出不了 docs/")},
            "get": lambda svc, seg: {"role": svc.principal.role, "seg": seg}}
    good = types.SimpleNamespace(PROVIDER={"title": "好的"}, status=lambda svc: {"ready": True}, setup=lambda svc: {}, panel=page)
    plain = types.SimpleNamespace(PROVIDER={}, status=lambda svc: {}, setup=lambda svc: {})          # 不带命令行和面板
    eps = {"lost": _entry_point("lost", broken), "good": _entry_point("good", lambda: good), "plain": _entry_point("plain", lambda: plain)}
    monkeypatch.setattr(providers, "discover", lambda: eps)

    for argv, code, message in ((["lost", "x"], 1, "内容提供方 lost 加载失败：ModuleNotFoundError"), (["plain"], 2, "没有带命令行")):
        with pytest.raises(SystemExit) as e:
            main(["--home", str(env.home), *argv])
        err = capsys.readouterr().err
        assert e.value.code == code and message in err and "Traceback" not in err

    rows = {r["name"]: r for r in server.panels()}
    assert set(rows) == {"lost", "good"} and "No module named 'lost_pkg'" in rows["lost"]["error"]
    assert rows["good"] == {"name": "good", "title": "好的", "workspace": "lab", "nav": page["nav"], "page": "/ext/good/g.js",
                            "style": "/ext/good/g.css", "docs": ["good-doc", "out", "status"]}
    docs = server.docs()
    assert docs["good-doc"] == ("STATUS.md", "说明") and docs["status"] == server.DOCS["status"] and "out" not in docs
    for name, code in (("lost", 500), ("plain", 404), ("没有", 404)):
        with pytest.raises(server.HttpError) as e:
            server.panel(name)
        assert e.value.code == code


def test_core_command_names_win_over_content(monkeypatch):
    from cyberstudio.cli import build_parser, cmd_run
    monkeypatch.setattr(providers, "discover", lambda: {"run": _entry_point("run", lambda: None)})
    assert build_parser().parse_args(["run", "spec.json"]).fn is cmd_run


# ------------------------------------------------------------------ 第三方的提供方：列出来但不导入，平台身份明确登记才导入
PROVIDER_CODE = """
from pathlib import Path
Path({mark!r}).touch()
PROVIDER = {{"title": "别人的内容"}}
def status(svc): return {{"ready": True, "checks": []}}
def setup(svc, **options): return {{"by": svc.principal.name, "options": options}}
def cli(argv, ctx): print("不该执行到这里")
panel = {{"title": "不该出现在面板里"}}
"""


@pytest.fixture()
def third_party(tmp_path, monkeypatch):
    """装了一个第三方的发行包：有元数据，模块一导入就留下标记文件。给出标记文件的路径。"""
    site, mark = tmp_path / "site", tmp_path / "imported"
    info = site / "other_hand-1.2.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: other-hand\nVersion: 1.2\n")
    (info / "entry_points.txt").write_text("[cyberstudio.providers]\nother = other_hand_provider\n")
    (site / "other_hand_provider.py").write_text(PROVIDER_CODE.format(mark=str(mark)))
    monkeypatch.syspath_prepend(str(site))
    yield mark
    sys.modules.pop("other_hand_provider", None)


def test_third_party_is_listed_but_not_imported(env, third_party, capsys):
    def cyber(*args, rc=0):
        try:
            main(["--home", str(env.home), *args])
            code = 0
        except SystemExit as e:
            code = e.code or 0
        got = capsys.readouterr()
        assert code == rc, (args, code, got.err)
        return got.out

    assert " other " not in cyber("--help")                      # M1 里第三方的不挂命令行
    cyber("other", "x", rc=2)
    row = next(r for r in json.loads(cyber("--json", "provider", "list")) if r["name"] == "other")
    assert row == {"name": "other", "title": "other", "module": "other_hand_provider", "package": "other-hand 1.2", "third_party": True,
                   "imported": False, "ready": False, "hint": row["hint"]}
    assert "cyber --as platform provider setup other" in row["hint"]
    for args in (("provider", "list"), ("provider", "show", "other"), ("doctor",), ("onboard", "--yes", "--skip-model"),
                 ("onboard", "--yes", "--skip-model", "--providers", "other")):
        text = cyber(*args)
        assert "第三方的内容提供方（other-hand 1.2，模块 other_hand_provider），没有导入它的代码" in text, (args, text)
    out = json.loads(cyber("--json", "onboard", "--skip-model", "--providers", "other"))
    assert out["provider_setup"]["other"]["ok"] is False and "第三方" in out["provider_setup"]["other"]["error"]
    assert "other" not in [p["name"] for p in server.panels()] and not third_party.exists()
    with pytest.raises(server.HttpError):
        server.panel("other")
    with pytest.raises(PermissionError, match="第三方"):
        providers.load("other")

    cyber("provider", "setup", "other", rc=3)                    # 研究者：先被拒，轮不到导入
    assert not third_party.exists()
    assert any(x["action"] == "provider.setup" and x["resource"] == "other" for x in env.store.access_log(denied_only=True))

    out = json.loads(cyber("--as", "platform", "--json", "provider", "setup", "other", "--opt", "a=b"))
    assert third_party.exists() and out["result"] == {"by": "platform", "options": {"a": "b"}}
    assert out["status"]["ready"] is True and out["status"]["third_party"] is True and out["status"]["imported"] is True
    # 登记过也还是第三方：下一次列出来仍然不导入
    sys.modules.pop("other_hand_provider")
    third_party.unlink()
    cyber("provider", "list")
    assert not third_party.exists()


def test_setup_needs_platform_even_for_bundled_content(env, monkeypatch):
    called = []
    mod = types.SimpleNamespace(PROVIDER={}, status=lambda svc: {}, setup=lambda svc: called.append(1))
    monkeypatch.setattr(providers, "discover", lambda: {"own": _entry_point("own", lambda: called.append("导入") or mod)})
    for role in ("researcher", "viewer", "auditor"):
        with pytest.raises(PermissionDenied):
            env.svc(role).provider_setup("own")
    assert called == []
    env.svc("platform").provider_setup("own")
    assert 1 in called


def test_first_party_is_decided_by_the_distribution_name(monkeypatch):
    ep = lambda name, dist: _entry_point(name, lambda: None, dist=dist)
    assert [providers.first_party(ep("x", d)) for d in ("cyberstudio", "CyberStudio")] == [True, True]
    assert not any(providers.first_party(ep("x", d)) for d in ("cyberstudio-extra", "cyberstudio extra", "other", "", None))
    # 第三方的起一个同样的名字，顶不掉随平台发行的
    for order in (("other", "cyberstudio"), ("cyberstudio", "other")):
        monkeypatch.setattr(providers.metadata, "entry_points", lambda group, order=order: [ep("sim2sim", d) for d in order])
        assert providers.first_party(providers.discover()["sim2sim"])
        assert providers.cli_extensions() == providers.panel_extensions() == ["sim2sim"]


# ------------------------------------------------------------------ 内容自己的台账
def test_budget_lists_content_ledgers_by_prefix(env):
    svc = env.svc("platform")
    before = [r["ledger_id"] for r in svc.budget()]
    assert before and all(x.startswith("target:") for x in before)
    for lid, scope in (("budget:demo:evals", "随便起的作用域"), ("run:run-1:wall_s", "run:run-1"), ("compute:demo:cpu:wall_s", "compute")):
        env.store.ensure_ledger(lid, scope, "x", 5, "platform")
    assert [r["ledger_id"] for r in svc.budget()] == before + ["budget:demo:evals"]
    assert [r["ledger_id"] for r in svc.budget("demo")] == ["budget:demo:evals"]
    assert [r["ledger_id"] for r in svc.budget("hidden/finger-h1")] == [x for x in before if x.startswith("target:hidden/finger-h1/")]
