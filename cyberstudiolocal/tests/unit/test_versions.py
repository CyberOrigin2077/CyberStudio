"""版本不可变：同一个版本号不对应两份内容；内置实现自己的内容与核心构建分开记；运行锁、缓存与来源记录的摘要一致。"""
from __future__ import annotations

import ast
import importlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from cyberstudio import graph, ops, registry, runner
from cyberstudio.assets import AssetConflict
from cyberstudio.ops import BUILTINS
from cyberstudio.registry import validate_manifest
from tests.conftest import fixture_a, fixture_b

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src/cyberstudio"
FIT, RETARGET = (f"{a}@{BUILTINS[a]['manifest']['version']}" for a in ("builtin.sysid.fit", "mock.retarget"))     # 程序现在带的版本
NEW = "9.0.0"
CONTENTS = Path(__file__).with_name("builtin_contents.json")

TOOL = """
import json, pathlib, sys
spec = json.loads(pathlib.Path(sys.argv[sys.argv.index("--input") + 1]).read_text())
out = pathlib.Path(spec["output_dir"])
(out / "note.json").write_text(json.dumps({"text": "VERSION"}))
(out / "outputs.json").write_text(json.dumps({"evidence_kind": "sim", "outputs": {"note": {"path": "note.json"}}}))
"""
# 命名空间 → 谁登记，算法标识
WHO = {"builtin": ("platform", "builtin.demo.tool"), "fixture": ("platform", "fixture.demo-tool"), "mock": ("platform", "mock.demo-tool"),
       "ext": ("platform", "ext.demo.tool"), "research": ("researcher", "research.test.tool")}


def _tool(folder: Path, text: str = "1") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "tool.py").write_text(TOOL.replace("VERSION", text))
    return folder


def _man(aid="ext.demo.tool", **over):
    return {"schema_version": "AlgorithmManifest.v1", "algorithm_id": aid, "version": "0.1.0", "owner": "t",
            "entrypoint": "cmd:python tool.py", "outputs": {"note": "Note"}, "code_paths": ["tool.py"]} | over


def _spec(op="ext.demo.tool", **node):
    return {"nodes": [{"id": "n", "op": op} | node]}


def _row(env, aid, version="0.1.0"):
    return env.store.asset("implementation", aid, version)


def _actions(env, n=500):
    return [r["action"] for r in env.store.access_log(limit=n)]


def _core(monkeypatch, name="改过的核心"):
    monkeypatch.setattr(ops, "core_build", lambda: name)
    return name


# ---------------------------------------------------------------------- 同一个版本号不对应两份内容
@pytest.mark.parametrize("ns", WHO)
def test_one_version_keeps_one_content(env, tmp_path, ns):
    role, aid = WHO[ns]
    svc, base = env.svc(role), _tool(tmp_path / "tool")
    assert svc.register(_man(aid), base_dir=base)["ok"]
    first = _row(env, aid)
    _tool(base, "改了")
    bad = svc.register(_man(aid), base_dir=base)
    assert not bad["ok"] and bad["errors"][0]["field"] == "code_paths" and "请升级版本号" in bad["errors"][0]["message"]
    _tool(base)
    bad = svc.register(_man(aid, changelog="改了"), base_dir=base)
    assert not bad["ok"] and bad["errors"][0]["field"] == "version" and "请升级版本号" in bad["errors"][0]["message"]
    assert _row(env, aid) == first, "被拒之后原来的登记一个字都没变"
    _tool(base, "改了")
    assert svc.register(_man(aid, version="0.1.1"), base_dir=base)["ok"]
    assert _row(env, aid) == first and _row(env, aid, "0.1.1")["content_sha"] != first["content_sha"]


@pytest.mark.parametrize("ns", WHO)
def test_registering_again_does_not_enable_a_disabled_version(env, tmp_path, ns):
    role, aid = WHO[ns]
    svc, base = env.svc(role), _tool(tmp_path / "tool")
    assert svc.register(_man(aid), base_dir=base)["ok"]
    env.svc("platform").set_algorithm_status(f"{aid}@0.1.0", "disabled")
    before = _row(env, aid)
    assert svc.register(_man(aid), base_dir=base)["ok"] and _row(env, aid) == before and before["status"] == "disabled"


def test_build_numbers_do_not_make_a_version(env, tmp_path):
    plat, base = env.svc("platform"), _tool(tmp_path)
    assert plat.register(_man(), base_dir=base)["ok"]
    for v in ("0.1.0+x", "0.1.0+x.1"):
        bad = plat.register(_man(version=v), base_dir=base)
        assert not bad["ok"] and "只差构建号" in bad["errors"][0]["message"], v
    assert plat.register(_man(version="0.2.0+x"), base_dir=base)["ok"]
    assert not plat.register(_man(version="0.2.0"), base_dir=base)["ok"], "反过来也一样"
    assert [a["version"] for a in env.store.assets("implementation", "ext.demo.tool")] == ["0.1.0", "0.2.0+x"]


def test_versions_must_be_semver():
    for v in ("0.1.0", "1.0.0-rc.1", "1.0.0-alpha", "1.0.0+x", "10.20.30"):
        assert not validate_manifest(_man(version=v))[1], v
    for v in ("1.0", "1.0.0.1", "01.0.0", "1.0.0-01", "1.0.0-", "v1.0.0", "1.0.0-rc_1", "1.0.0\n", "1.0.0.rc1"):
        assert validate_manifest(_man(version=v))[1], v


def test_the_latest_is_the_same_everywhere(env, tmp_path):
    """不点名版本时用哪一个：存储层、引用解析、能力列表、单项能力一致；后登记的旧版本抢不走。"""
    plat, base, aid, cap = env.svc("platform"), _tool(tmp_path), "ext.demo.tool", "shared/demo"
    for v in ("0.10.0", "1.0.0-rc.1", "0.9.0"):
        assert plat.register(_man(version=v, capability=cap), base_dir=base)["ok"]

    def picks():
        plan = plat.plan(_spec())
        group = next(g for g in plat.capabilities() if g["capability"] == cap)
        return {env.store.latest("implementation", aid)["version"], env.store.algorithm(aid)["version"],
                plan["lock"]["n"]["op"].split("@")[1], *(p["version"] for p in group["providers"]),
                *(p["version"] for p in plat.capability(aid)["providers"]), *(p["version"] for p in plat.capability(cap)["providers"])}

    assert picks() == {"0.10.0"}, "有稳定版就不用预发布版"
    assert plat.plan(_spec(f"{aid}@1.0.0-rc.1"))["lock"]["n"]["op"] == f"{aid}@1.0.0-rc.1", "点名的照常能用"
    for v in ("0.10.0", "0.9.0"):
        plat.set_algorithm_status(f"{aid}@{v}", "disabled")
    assert plat.register(_man(version="1.0.0-rc.2", capability=cap), base_dir=base)["ok"]
    assert picks() == {"1.0.0-rc.2"}, "全是预发布版才用最高的预发布版"
    for v in ("1.0.0-rc.1", "1.0.0-rc.2"):
        plat.set_algorithm_status(f"{aid}@{v}", "disabled")
    assert not [g for g in plat.capabilities() if g["capability"] == cap] and not plat.plan(_spec())["ok"], "全停用了就没有"
    plat.set_algorithm_status("mock.retarget", "disabled")
    assert "mock.retarget" not in {p["algorithm_id"] for g in plat.capabilities() for p in g["providers"]}, "内置实现停用了也不列"


# ---------------------------------------------------------------------- 登记时要说得清代码在哪里
@pytest.mark.parametrize("ns", WHO)
def test_registration_needs_to_know_where_the_code_is(env, tmp_path, ns):
    role, aid = WHO[ns]
    svc, base = env.svc(role), _tool(tmp_path / "tool")
    (base / "other.py").write_text("x = 1\n")
    cases = {"没写 code_paths": ({"code_paths": []}, "code_paths", "写明 code_paths"),
             "文件不存在": ({"code_paths": ["tool.py", "没有.py"]}, "code_paths", "不存在的文件"),
             "写的是目录": ({"code_paths": ["tool.py", "."]}, "code_paths", "不存在的文件"),
             "漏了入口脚本": ({"code_paths": ["other.py"]}, "code_paths", "漏了命令行里点名的文件"),
             "命令行不完整": ({"entrypoint": "cmd:python 'tool.py"}, "entrypoint", "命令行")}
    if ns != "builtin":          # 登记到 builtin.* 的只能走子进程入口
        cases |= {"模块找不到": ({"entrypoint": "nowhere:run", "code_paths": []}, "entrypoint", "找不到入口"),
                  "模块找不到，另写了文件": ({"entrypoint": "nowhere:run", "code_paths": ["other.py"]}, "entrypoint", "找不到入口"),
                  "装着的包不算": ({"entrypoint": "json:loads", "code_paths": []}, "entrypoint", "找不到入口"),
                  "漏了入口模块": ({"entrypoint": "tool:run", "code_paths": ["other.py"]}, "code_paths", "漏了入口")}
    for name, (over, field, word) in cases.items():
        bad = svc.register(_man(aid, **over), base_dir=base)
        assert not bad["ok"] and bad["errors"][0]["field"] == field and word in bad["errors"][0]["message"], (name, bad)
    assert env.store.assets("implementation", aid) == []
    assert svc.register(_man(aid, entrypoint="cmd:python -m mod --x 1", code_paths=["other.py"]), base_dir=base)["ok"], "命令行里没有点名文件"


@pytest.mark.parametrize("aid", ["mock.retarget", "builtin.sysid.fit", "fixture.human_episode"])
def test_nobody_registers_versions_of_the_builtins(env, tmp_path, aid):
    before = env.store.assets("implementation", aid)
    for v in ("9.9.9", before[0]["version"]):
        bad = env.svc("platform").register(_man(aid, version=v), base_dir=_tool(tmp_path))
        assert not bad["ok"] and bad["errors"][0]["field"] == "algorithm_id" and "内置实现" in bad["errors"][0]["message"]
    assert env.store.assets("implementation", aid) == before


@pytest.mark.parametrize("digests, location", [({"code": ""}, {"code_paths": ["tool.py"]}), ({}, {"code_paths": ["tool.py"]}),
                                               ({"code": "c"}, {}), ({"code": "c"}, {"base_dir": "/x"})])
def test_what_cannot_be_checked_does_not_run(env, tmp_path, digests, location):
    """早先登记的、没有代码摘要或没记下代码在哪里的：什么身份都不能跑，登记新版本之后可以。"""
    base = _tool(tmp_path)
    location = location | ({"code_paths": [str(base / "tool.py")]} if "code_paths" in location else {})
    man = _man()
    env.store.put_asset("implementation", man["algorithm_id"], "0.1.0", spec=man, spec_sha=registry.digest(man), digests=digests,
                        by="早先", owner="t", location=location)
    for role in ("researcher", "platform", "owner"):
        f = env.svc(role).run(_spec())["result"]["failure"]
        assert f["category"] == "integrity" and "登记一个新版本" in f["message"], role
    assert env.svc("platform").register(_man(version="0.1.1"), base_dir=base)["ok"]
    assert env.svc().run(_spec())["result"]["status"] == "succeeded"


# ---------------------------------------------------------------------- 位置只有一个权威
def _legacy(env, ref):
    """给 M1 之前的程序看的副本。"""
    dirs, paths = env.store.meta(f"algo_base_dir:{ref}"), env.store.meta(f"algo_code_paths:{ref}")
    return ({"base_dir": dirs} if dirs else {}) | ({"code_paths": json.loads(paths)} if paths else {})


def test_the_copy_for_old_programs_never_disagrees(env, tmp_path):
    plat, ref = env.svc("platform"), "ext.demo.tool@0.1.0"
    for folder in ("a", "b", "a"):
        base = _tool(tmp_path / folder).resolve()
        assert plat.register(_man(), base_dir=base)["ok"]
        where = _row(env, "ext.demo.tool")["location"]
        assert where == {"base_dir": str(base), "code_paths": [str(base / "tool.py")]} == _legacy(env, ref)
    with pytest.raises(AssetConflict):          # 内容冲突：两边都不动
        env.store.put_algorithm(_man(), "别的清单", "别的代码", "t", location={"base_dir": "/别处"})
    assert _row(env, "ext.demo.tool")["location"] == where == _legacy(env, ref)
    assert plat.register(_man(code_paths=[str(base / "tool.py")], version="0.2.0"))["ok"], "没有给清单目录"
    assert _row(env, "ext.demo.tool", "0.2.0")["location"] == {"code_paths": [str(base / "tool.py")]} == _legacy(env, "ext.demo.tool@0.2.0")
    env.store.put_algorithm(_row(env, "ext.demo.tool")["spec"], *[env.store.algorithm(ref)[k] for k in ("manifest_sha", "code_digest")],
                            "t", location={"code_paths": ["x"]})
    assert _row(env, "ext.demo.tool")["location"] == {"code_paths": ["x"]} == _legacy(env, ref), "位置里去掉的，副本里也去掉"


def test_programs_read_only_the_authority(env, tmp_path):
    """副本被改坏也不影响这份程序。"""
    plat, base = env.svc("platform"), _tool(tmp_path)
    assert plat.register(_man(), base_dir=base)["ok"]
    env.store.meta("algo_base_dir:ext.demo.tool@0.1.0", "/没有这里")
    env.store.meta("algo_code_paths:ext.demo.tool@0.1.0", '["/没有这里"]')
    assert env.svc().run(_spec())["result"]["status"] == "succeeded"
    users = [p.relative_to(SRC).as_posix() for p in SRC.rglob("*.py") if "algo_code_paths" in p.read_text() or "algo_base_dir" in p.read_text()]
    assert sorted(users) == ["store/__init__.py", "store/migrations.py"], "别处不许碰这两个键"


# ---------------------------------------------------------------------- 核心构建
def test_a_new_core_build_needs_the_platform(env, monkeypatch):
    """平台的代码变了：科研身份不能跑，平台身份跑的时候登记并留痕，之后大家都能跑。资产行不变。"""
    assert [b["digest"] for b in env.store.core_builds()] == [ops.core_build()]
    assert env.store.core_builds()[0]["files"] == ops.core_files() and env.store.core_builds()[0]["recorded_by"] == "platform@test"
    rows, spec = env.store.assets("implementation"), fixture_b(control_eval=False)
    core = _core(monkeypatch)
    for role in ("researcher", "owner"):
        f = env.svc(role).run(spec)["result"]["failure"]
        assert f["category"] == "integrity" and "核心构建" in f["message"] and f["return_to"] == "platform", role
    assert not env.store.has_core_build(core) and "run.core_unregistered" in _actions(env)
    run = env.svc("platform").run(spec)
    assert run["result"]["status"] == "succeeded", run["result"].get("failure")
    assert [b["digest"] for b in env.store.core_builds()][1:] == [core] and _actions(env).count("registry.core_build") == 1
    logs = [e["payload"] for e in env.store.events(run["run_id"], types=["log"]) if "core_build" in e["payload"]]
    assert logs == [{"message": "平台的代码变了，登记了新的核心构建", "core_build": core[:12]}]
    assert env.svc().run(spec)["result"]["status"] == "succeeded", "登记之后科研身份也能跑"
    assert env.store.assets("implementation") == rows, "实现的登记没有变"


def test_init_registers_the_core_build(env, monkeypatch):
    core = _core(monkeypatch)
    out = env.svc("platform").init()
    assert out["builtins_registered"] == [] and env.store.has_core_build(core)
    assert env.svc().run(fixture_b(control_eval=False))["result"]["status"] == "succeeded"


def test_a_core_build_is_recorded_once(env):
    """只追加：再登记一次不改原来那条，包括是谁、什么时候登记的。"""
    before = env.store.core_builds()
    assert env.store.add_core_build(ops.core_build(), {"别的": "x"}, "别人") is False
    env.svc("platform", "后来").init()
    assert env.store.core_builds() == before


def test_external_tools_also_need_a_registered_core(env, tmp_path, monkeypatch):
    """子进程实现的结果由平台登记：平台的代码没有登记过，科研身份也不能拿它来跑。"""
    assert env.svc("platform").register(_man(), base_dir=_tool(tmp_path))["ok"]
    _core(monkeypatch)
    assert env.svc().run(_spec())["result"]["failure"]["category"] == "integrity"
    assert env.svc("platform").run(_spec())["result"]["status"] == "succeeded"


# ---------------------------------------------------------------------- 内置实现自己的内容
def _changed(monkeypatch, *ids):
    """假装这几个内置实现的逻辑改过。"""
    real = ops.impl_digest
    monkeypatch.setattr(ops, "impl_digest", lambda a: "改过的" + real(a) if a in ids else real(a))


def _version(monkeypatch, aid, version):
    """把程序带的这个内置实现改成另一个版本。"""
    entry = BUILTINS[aid]
    monkeypatch.setitem(BUILTINS, aid, entry | {"manifest": entry["manifest"] | {"version": version}})


def test_changing_a_builtin_needs_a_new_version(env, monkeypatch):
    """算法自己的逻辑变了，更新核心构建代替不了升版本：平台身份也不能跑，init 也不登记。"""
    spec, rows = fixture_b(control_eval=False), env.store.assets("implementation")
    assert env.svc().run(spec)["result"]["status"] == "succeeded"
    _changed(monkeypatch, "builtin.sysid.fit")
    _core(monkeypatch)
    for role in ("researcher", "owner", "platform"):
        f = env.svc(role).run(spec | {"seed": 1})["result"]["failure"]
        assert f["category"] == "integrity", role
    assert f["node"] == "fit" and "升它的版本号" in f["message"], "核心构建登记了，还是不能跑改过的算法"
    with pytest.raises(AssetConflict, match=f"{FIT}。请在"):
        env.svc("platform").init()
    assert env.store.assets("implementation") == rows

    _version(monkeypatch, "builtin.sysid.fit", NEW)
    plan = env.svc().plan(spec)
    assert not plan["ok"] and "cyber init" in plan["errors"][0]["message"], "新版本还没有登记"
    assert env.svc("platform").init()["builtins_registered"] == [f"builtin.sysid.fit@{NEW}"]
    run = env.svc().run(spec)
    assert run["result"]["status"] == "succeeded" and run["plan"]["lock"]["fit"]["op"] == f"builtin.sysid.fit@{NEW}"
    assert [r for r in env.store.assets("implementation") if r["version"] != NEW] == rows, "旧版本的登记原样留着"


def test_conflicting_init_registers_nothing(env, monkeypatch):
    """有一个内容变了而版本没变，就一个也不登记，连核心构建也不。"""
    _changed(monkeypatch, "builtin.sysid.fit", "mock.retarget")
    _version(monkeypatch, "builtin.bench.evaluate", "2.0.0")
    core = _core(monkeypatch)
    with pytest.raises(AssetConflict, match=f"{RETARGET}、{FIT}"):
        env.svc("platform").init()
    assert not env.store.has_core_build(core) and not _row(env, "builtin.bench.evaluate", "2.0.0")


def test_changing_a_manifest_needs_a_new_version(env, monkeypatch):
    entry = BUILTINS["mock.retarget"]
    monkeypatch.setitem(BUILTINS, "mock.retarget", entry | {"manifest": entry["manifest"] | {"changelog": "改了说明"}})
    with pytest.raises(AssetConflict, match=RETARGET):
        env.svc("platform").init()


def test_only_the_version_in_this_program_can_run(env, monkeypatch):
    """内置实现只有程序带的那一版有代码。旧版本的登记留着；执行时不悄悄换成新的，固定不执行的节点不受影响。"""
    spec = fixture_b(control_eval=False)
    base = env.svc().run(spec)["run_id"]
    _changed(monkeypatch, "builtin.sysid.fit")
    _version(monkeypatch, "builtin.sysid.fit", NEW)
    env.svc("platform").init()
    res = env.svc()
    old = json.loads(json.dumps(spec))
    next(n for n in old["nodes"] if n["id"] == "fit")["op"] = FIT
    plan = res.plan(old)
    assert not plan["ok"] and "代码已经不在了" in plan["errors"][0]["message"] and f"builtin.sysid.fit@{NEW}" in plan["errors"][0]["message"]
    again = res.plan(spec, mode="partial", nodes=["fit"], base_run=base)
    assert not again["ok"] and "代码已经不在了" in again["errors"][0]["message"], "沿用基线锁定的版本，不悄悄换新的"
    later = res.run(spec, mode="partial", nodes=["holdout"], base_run=base)
    assert later["result"]["status"] == "succeeded" and later["plan"]["lock"]["fit"]["op"] == FIT
    assert res.plan(spec)["lock"]["fit"]["op"] == f"builtin.sysid.fit@{NEW}", "不点名版本的完整运行用新的"


def test_going_back_to_an_older_program(env, monkeypatch):
    """程序退回旧版：库里登记过更高的版本，不点名时仍用这份程序带的。"""
    with monkeypatch.context() as m:
        _changed(m, "mock.retarget")
        _version(m, "mock.retarget", NEW)
        env.svc("platform").init()
        assert env.svc().plan(fixture_a())["lock"]["reference"]["op"] == f"mock.retarget@{NEW}"
    assert env.svc().plan(fixture_a())["lock"]["reference"]["op"] == RETARGET
    shown = {p["algorithm_id"]: p["algo_ref"] for g in env.svc().capabilities() for p in g["providers"]}
    assert shown["mock.retarget"] == RETARGET == env.svc().capability("mock.retarget")["providers"][0]["algo_ref"]


def test_a_builtin_whose_content_is_not_loaded_does_not_run(env, monkeypatch):
    """登记过，这份程序里却没有它（带它的内容没有加载）：规划时就拒绝，说清楚原因。"""
    monkeypatch.delitem(BUILTINS, "builtin.sysid.fit")
    plan = env.svc().plan(fixture_b(control_eval=False))
    assert [e["node"] for e in plan["errors"]] == ["fit"] and "带它的内容没有加载" in plan["errors"][0]["message"]


# ---------------------------------------------------------------------- 运行锁、缓存、来源记录是同一份摘要
def test_lock_cache_and_provenance_agree(env, tmp_path):
    assert env.svc("platform").register(_man(), base_dir=_tool(tmp_path))["ok"]
    run = env.svc().run(fixture_b(control_eval=False))
    tool = env.svc().run(_spec())
    for r, nodes in ((run, ("probes", "fit", "holdout")), (tool, ("n",))):
        stored = env.store.run(r["run_id"])
        for nid in nodes:
            lock, row = stored["lock"][nid], registry.load(env.store, stored["lock"][nid]["op"])
            nr = next(x for x in env.store.node_runs(r["run_id"]) if x["node"] == nid)
            prov = env.store.artifact(next(iter(nr["outputs"].values())))["provenance"]
            want = (registry.code_now(env.store, row), ops.core_build() if nid != "n" else "")
            assert (lock["code_digest"], lock["core_build"]) == (prov["code_digest"], prov["core_build"]) == want, nid
            assert lock["manifest_sha"] == row["manifest_sha"]
            inputs = {k: (stored["result"]["outputs"].get(v) or v) for k, v in lock["inputs"].items()}
            key = graph.cache_key(env.store, row | {k: lock[k] for k in graph.DIGESTS}, lock["config"], inputs, lock["seed"], "shared")
            assert nr["cache_key"] == key, f"{nid} 的缓存键是按运行锁里的摘要算的"


def test_a_new_core_build_does_not_reuse_old_results(env, tmp_path, monkeypatch):
    plat = env.svc("platform")
    assert plat.register(_man(), base_dir=_tool(tmp_path))["ok"]
    spec = fixture_b(control_eval=False)
    both = spec | {"nodes": spec["nodes"] + _spec()["nodes"]}
    plat.run(both)
    hits = lambda r: {n["node"] for n in env.store.node_runs(r["run_id"]) if n["cache_hit"]}  # noqa: E731
    assert {"probes", "n"} <= hits(plat.run(both))
    _core(monkeypatch)
    assert hits(plat.run(both)) == {"n"}, "在平台进程里算的都重算；子进程实现算的不重算"


def test_a_subprocess_result_depends_on_what_ran_it(env, tmp_path, monkeypatch):
    """子进程实现：换了执行环境的登记，或者平台起作业的代码变了，以前的结果就不复用；两次运行的差别看得出来。"""
    plat, res = env.svc("platform"), env.svc()
    plat.set_runtime_env("toolenv", sys.executable)
    assert plat.register(_man(runtime={"env": "toolenv"}), base_dir=_tool(tmp_path))["ok"]
    hit = lambda r: bool(env.store.node_runs(r["run_id"])[0]["cache_hit"])  # noqa: E731
    prov = lambda r: env.store.artifact(r["result"]["outputs"]["n.note"])["provenance"]  # noqa: E731
    first = res.run(_spec())
    assert not hit(first) and hit(res.run(_spec())) and prov(first)["adapter"] == "cmd"
    plat.set_runtime_env("toolenv", sys.executable, note="只改说明")
    assert hit(res.run(_spec())), "说明不算"
    plat.set_runtime_env("toolenv", sys.executable, env={"X_OPTION": "1"})
    assert res.plan(_spec())["nodes"][0]["cache"] == "miss"
    second = res.run(_spec())
    assert not hit(second) and prov(second)["runtime_digest"] != prov(first)["runtime_digest"] != ""
    assert [d["path"] for d in res.compare(first["run_id"], second["run_id"])["diffs"]] == ["n.runtime"]
    monkeypatch.setattr(ops, "adapter_build", lambda: "改过的起作业的代码")
    assert not hit(res.run(_spec()))


def test_provenance_says_how_it_was_executed(env, tmp_path):
    svc = _research(env, tmp_path, "one", "甲")
    made = lambda r, out: env.store.artifact(r["result"]["outputs"][out])["provenance"]  # noqa: E731
    assert made(svc.run(_spec("research.test.one")), "n.note")["adapter"] == "python"
    prov = made(svc.run(fixture_b(control_eval=False)), "fit.twin_candidate")
    assert prov["adapter"] == "builtin" and prov["runtime_digest"] == ""


def test_a_run_keeps_the_code_it_was_submitted_with(env, tmp_path, monkeypatch):
    """提交之后平台的代码变了：平台进程里执行的节点拒绝（重新提交即可），子进程实现不受影响。"""
    plat = env.svc("platform")
    assert plat.register(_man(), base_dir=_tool(tmp_path))["ok"]
    inside = runner.submit(env.store, plat.principal, fixture_b(control_eval=False))["run_id"]
    outside = runner.submit(env.store, plat.principal, _spec())["run_id"]
    _core(monkeypatch)
    f = runner.execute(env.store, plat.principal, inside)["failure"]
    assert f["category"] == "integrity" and "请重新提交" in f["message"]
    assert runner.execute(env.store, plat.principal, outside)["status"] == "succeeded"
    assert plat.run(fixture_b(control_eval=False))["result"]["status"] == "succeeded", "重新提交就行"


@pytest.mark.parametrize("key", graph.DIGESTS)
def test_a_tampered_lock_is_noticed(env, key):
    res = env.svc()
    rid = runner.submit(env.store, res.principal, fixture_b(control_eval=False))["run_id"]
    lock = env.store.run(rid)["lock"]
    lock["fit"][key] = "别的"
    env.store.update_run(rid, lock_json=lock)
    f = runner.execute(env.store, res.principal, rid)["failure"]
    assert f["category"] == "integrity" and f["node"] == "fit" and "运行锁" in f["message"]


def test_pinned_nodes_lock_what_the_base_run_used(env, monkeypatch):
    """从基线固定的节点没有执行：运行锁里记基线当时的摘要，不是现在的。"""
    plat, spec = env.svc("platform"), fixture_b(control_eval=False)
    base = plat.run(spec)
    was = ops.core_build()
    _core(monkeypatch)
    again = plat.run(spec, mode="partial", nodes=["holdout"], base_run=base["run_id"])
    assert again["result"]["status"] == "succeeded", again["result"].get("failure")
    lock = env.store.run(again["run_id"])["lock"]
    assert lock["fit"]["action"] == "pinned" and lock["fit"]["core_build"] == was and lock["holdout"]["core_build"] == ops.core_build()
    diffs = {d["path"] for d in plat.compare(base["run_id"], again["run_id"])["diffs"]}
    assert "holdout.core" in diffs and "fit.core" not in diffs


def test_comparisons_notice_a_different_core_build(env, monkeypatch):
    plat = env.svc("platform")
    a = plat.run(fixture_b(control_eval=False))["run_id"]
    _core(monkeypatch)
    b = plat.run(fixture_b(control_eval=False, max_nfev=15))["run_id"]
    rep = plat.compare(a, b, interventions=["fit.config.max_nfev"])
    assert not rep["valid"] and "fit.core" in {d["path"] for d in rep["undeclared_diffs"]}


def test_swapping_the_implementation_is_one_intervention(env, tmp_path):
    """换实现声明 <节点>.op 就够了：代码、清单、各自独有的参数随它变。两边都有的参数取值不同是另一个变量，照样要声明。"""
    plat, res = env.svc("platform"), env.svc()
    gain = {"gain": {"type": "number", "default": 1.0}}
    for name, own in (("one", {}), ("two", {"only_two": {"type": "boolean", "default": True}})):
        man = _man(f"ext.demo.{name}", config=gain | own)
        assert plat.register(man, base_dir=_tool(tmp_path / name, name))["ok"]
    a, b, c = (res.run(_spec(op, config=cfg))["run_id"] for op, cfg in
               (("ext.demo.one", {}), ("ext.demo.two", {}), ("ext.demo.two", {"gain": 2.0})))
    assert res.compare(a, b, interventions=["n.op"])["valid"]
    assert not res.compare(a, b)["valid"]
    assert [d["path"] for d in res.compare(a, c, interventions=["n.op"])["undeclared_diffs"]] == ["n.config.gain"]
    assert res.compare(a, c, interventions=["n.op", "n.config.gain"])["valid"]
    assert not res.compare(a, b, interventions=["other.op"])["valid"], "别的节点换实现，不包括这个节点"


# ---------------------------------------------------------------------- 执行的就是登记的那一份
def _research(env, folder, name, text, version="0.1.0"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "candidate.py").write_text(f"import helper\n\n\ndef run(ctx):\n    ctx.put('note', 'Note', {{'text': {text!r} + helper.TAG}})\n")
    (folder / "helper.py").write_text(f"TAG = {'/' + text!r}\n")
    svc = env.svc()
    reg = svc.register(_man(f"research.test.{name}", version=version, entrypoint="candidate:run", code_paths=["candidate.py", "helper.py"]),
                       base_dir=folder)
    assert reg["ok"], reg
    return svc


def _note(env, run):
    assert run["result"]["status"] == "succeeded", run["result"].get("failure")
    return env.store.read_json(run["result"]["outputs"]["n.note"])["text"]


def test_same_module_name_in_two_places(env, tmp_path):
    """两个科研算法的模块同名、在不同的目录里，同一个进程先后跑：各跑各的，引用的模块也是。"""
    a, b = _research(env, tmp_path / "a", "one", "甲"), _research(env, tmp_path / "b", "two", "乙二")
    for svc, name, want in ((a, "one", "甲/甲"), (b, "two", "乙二/乙二"), (a, "one", "甲/甲")):
        assert _note(env, svc.run(_spec(f"research.test.{name}", cache="off"))) == want


def test_a_new_version_runs_the_new_code_in_the_same_process(env, tmp_path):
    svc = _research(env, tmp_path, "one", "旧")
    assert _note(env, svc.run(_spec("research.test.one"))) == "旧/旧"
    _research(env, tmp_path, "one", "新的一版", "0.2.0")
    assert _note(env, svc.run(_spec("research.test.one"))) == "新的一版/新的一版"


def test_a_module_already_loaded_by_hand_is_not_used(env, tmp_path, monkeypatch):
    """这个进程里自己先导入过（例如在笔记本里）：照样加载登记的内容，不用内存里那份。"""
    monkeypatch.syspath_prepend(str(tmp_path))
    for name in ("candidate", "helper"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    _research(env, tmp_path, "one", "旧")
    importlib.import_module("candidate")
    svc = _research(env, tmp_path, "one", "新的一版", "0.2.0")
    assert _note(env, svc.run(_spec("research.test.one"))) == "新的一版/新的一版"


def test_the_platform_is_never_reloaded(env, tmp_path, monkeypatch):
    """清单目录里碰巧有平台的源码：跑完不清平台自己的模块，同一个类不会变成两份。"""
    from cyberstudio.ops import external
    (tmp_path / "candidate.py").write_text("def run(ctx):\n    import cyberstudio.sdk\n    ctx.put('note', 'Note', {'text': 'x'})\n")
    svc = env.svc()
    assert svc.register(_man("research.test.one", entrypoint="candidate:run", code_paths=[]), base_dir=tmp_path)["ok"]
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "cyberstudio.sdk", raising=False)
    monkeypatch.setattr(external, "_base_dir", lambda ctx: SRC.parent)
    assert _note(env, svc.run(_spec("research.test.one"))) == "x" and "cyberstudio.sdk" in sys.modules


@pytest.mark.parametrize("name", ["numpy", "json"])
def test_a_module_named_like_an_installed_package_is_refused(env, tmp_path, name):
    """和装着的包重名：不跑，也不碰装着的那个（有的包不能在一个进程里加载两次）。"""
    (tmp_path / f"{name}.py").write_text("def run(ctx):\n    ctx.put('note', 'Note', {'text': 'x'})\n")
    svc, installed = env.svc(), sys.modules[name]
    assert svc.register(_man("research.test.one", entrypoint=f"{name}:run", code_paths=[]), base_dir=tmp_path)["ok"]
    f = svc.run(_spec("research.test.one"))["result"]["failure"]
    assert f["category"] in ("integrity", "invalid_input") and sys.modules[name] is installed and str(tmp_path) not in sys.path


def test_a_module_that_is_not_the_registered_one_does_not_run(env, tmp_path, monkeypatch):
    """登记之后，别处冒出同名的模块、抢在前面：拒绝，不会悄悄跑别的代码。"""
    svc = _research(env, tmp_path / "a", "one", "甲")
    _research(env, tmp_path / "b", "two", "乙二")
    from cyberstudio.ops import external
    monkeypatch.setattr(external, "_base_dir", lambda ctx: tmp_path / "b")
    f = svc.run(_spec("research.test.one"))["result"]["failure"]
    assert f["category"] == "integrity" and "不是登记的文件" in f["message"]


# ---------------------------------------------------------------------- 内容分得全不全
def _modules(*dotted: str) -> set[str]:
    """导入 a.b.c 会执行到的、src 里的文件：a 与 a.b 的 __init__，和 a.b.c。写法同 ops.add：核心的相对 src/cyberstudio，内容的带上包名。"""
    src, out = SRC.parent, set()
    for k in range(1, len(dotted) + 1):
        for f in (src.joinpath(*dotted[:k]).with_suffix(".py"), src.joinpath(*dotted[:k], "__init__.py")):
            if f.is_file():
                out.add(f.relative_to(src).as_posix().removeprefix("cyberstudio/"))
    return out


def _imports(name: str) -> set[str]:
    """一个文件引用到的、src 里的文件，函数里面的也算。"""
    path = SRC / name if (SRC / name).is_file() else SRC.parent / name
    here, out = path.relative_to(SRC.parent).parent.parts, set()
    for n in ast.walk(ast.parse(path.read_text())):
        if isinstance(n, ast.ImportFrom):
            base = [*(here[:len(here) - n.level + 1] if n.level else ()), *(n.module.split(".") if n.module else [])]
            for a in n.names:
                out |= _modules(*base, a.name)
        elif isinstance(n, ast.Import):
            for a in n.names:
                out |= _modules(*a.name.split("."))
    return out


@pytest.mark.parametrize("aid", BUILTINS)
def test_a_builtin_counts_every_module_it_uses(aid):
    """内置实现声明的模块，正好是它执行的函数所在的模块，加上一路引用到的（核心的除外）。新引用了模块而没有写上，这里就不过。"""
    only_core = set(ops.CORE_BUILD_FILES) - set(ops.SHARED)
    seen, todo = set(), list(_modules(*BUILTINS[aid]["fn"].__module__.split(".")))
    while todo:
        f = todo.pop()
        if f not in seen and f not in only_core:
            seen.add(f)
            todo += _imports(f)
    assert seen == set(BUILTINS[aid]["modules"])


def test_every_module_on_the_execution_path_counts_somewhere():
    builtin = {f for e in BUILTINS.values() for f in e["modules"]}
    core = builtin & set(ops.CORE_DEPS)
    assert core | set(ops.CORE_BUILD_FILES) == set(ops.CORE_DEPS)
    assert core & set(ops.CORE_BUILD_FILES) == set(ops.SHARED), "只有这几个两边都算"
    for f in ("runner.py", "registry.py", "graph.py", "content.py", "store/__init__.py", "ops/external.py", "ops/jobs.py", "schemas/core.py"):
        assert f in ops.CORE_BUILD_FILES
    # 单指的内容：除了登记、初始化与展示用的这几个，都算进它的内置实现
    own = {f.relative_to(SRC.parent).as_posix() for f in (SRC.parent / "singlefinger").rglob("*.py")}
    assert own - builtin == {f"singlefinger/{x}.py" for x in ("cli", "content", "demo", "ops/builtins", "panel", "pipelines", "seed")}


def test_every_file_changes_exactly_one_kind_of_digest(monkeypatch):
    before = {a: ops.impl_digest(a) for a in BUILTINS}, ops.core_build()
    for f in list(ops._SHA):
        with monkeypatch.context() as m:
            m.setitem(ops._SHA, f, "变了")
            changed = {a for a in BUILTINS if ops.impl_digest(a) != before[0][a]}
            assert changed == {a for a, e in BUILTINS.items() if f in e["modules"]}, f
            assert (ops.core_build() != before[1]) == (f in ops.CORE_BUILD_FILES), f
            assert changed or ops.core_build() != before[1], f


def test_the_function_is_part_of_the_content():
    """同一组模块里换一个函数来执行，也是换了内容。"""
    ids = [a for a, e in BUILTINS.items() if e["fn"].__module__ == "singlefinger.ops.sysid"]
    assert len({ops.impl_digest(a) for a in ids}) == len({BUILTINS[a]["fn"] for a in ids}) == 10


def test_published_builtin_versions_do_not_change():
    """每个内置实现的每个版本，内容是哪一份记在 builtin_contents.json 里，只加不改。这里不过，说明改到了内置实现的内容：
    在带它们的内容包里升版本号（单指的在 src/singlefinger/ops/builtins.py），再把下面给出的新版本加进文件。不这样做，
    已有的实验库登记过旧内容，升级后就跑不了。"""
    from cyberstudio.assets import content_sha
    from cyberstudio.schemas import AlgorithmManifest
    now = {}
    for aid, entry in BUILTINS.items():
        md = AlgorithmManifest.model_validate(entry["manifest"]).model_dump(mode="json")
        now[f"{aid}@{md['version']}"] = content_sha("implementation", registry.digest(md), {"code": ops.impl_digest(aid)})
    recorded = json.loads(CONTENTS.read_text())
    changed = sorted(ref for ref, sha in now.items() if recorded.get(ref, sha) != sha)
    assert not changed, f"内容变了、版本号没有变：{changed}"
    fresh = {ref: sha for ref, sha in now.items() if ref not in recorded}
    assert not fresh, f"新版本还没有记进 {CONTENTS.name}：{json.dumps(fresh, indent=2)}"


# ---------------------------------------------------------------------- 真的改源码
def test_editing_the_source_for_real(tmp_path):
    """复制一份源码，改内置算法的文件、改核心的文件，用真的命令行跑一遍。"""
    src, home = tmp_path / "src", tmp_path / "var"
    for package in ("cyberstudio", "singlefinger"):
        shutil.copytree(ROOT / "src" / package, src / package, ignore=shutil.ignore_patterns("__pycache__", "web"))
    env = {k: v for k, v in os.environ.items() if not k.startswith("CYBER_")} | {
        "PYTHONPATH": str(src), "CYBER_HOME": str(home), "CYBER_VAULT": str(tmp_path / "vault")}
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"schema_version": "RunSpec.v1", "nodes": [{"id": "probes", "op": "builtin.probe.design", "config": {
        "template": "fixture-linear-v1", "set": "library", "probe_ids": ["step-mcp-s"]}}]}))

    def cyber(*args):
        p = subprocess.run([sys.executable, "-m", "cyberstudio.cli", *args], env=env, capture_output=True, text=True, timeout=120)
        assert "Traceback" not in p.stderr, p.stderr[-2000:]
        return p

    def edit(name, old, new):
        f = src / name
        assert old in f.read_text()
        f.write_text(f.read_text().replace(old, new))

    def run(*who):
        return cyber(*who, "run", str(spec)).stdout

    assert cyber("--as", "platform", "init").returncode == 0
    assert "succeeded" in run()
    edit("cyberstudio/feedback.py", "from __future__", "# 平台改了一处\nfrom __future__")
    assert "核心构建" in run(), "科研身份不能跑"
    assert cyber("--as", "platform", "init").returncode == 0 and "succeeded" in run()

    edit("singlefinger/ops/sysid.py", "from __future__", "# 算法改了一处\nfrom __future__")
    assert "升它的版本号" in run("--as", "platform"), "平台身份也不能跑"
    p = cyber("--as", "platform", "init")
    was = BUILTINS["builtin.probe.design"]["manifest"]["version"]
    assert p.returncode == 2 and f"builtin.probe.design@{was}" in p.stderr and "mock.retarget" not in p.stderr
    edit("singlefinger/ops/builtins.py", f'"{was}", "platform", sysid.', f'"{NEW}", "platform", sysid.')
    edit("singlefinger/ops/builtins.py", f'"{was}", "bench", sysid.', f'"{NEW}", "bench", sysid.')
    assert cyber("--as", "platform", "init").returncode == 0 and "succeeded" in run()
