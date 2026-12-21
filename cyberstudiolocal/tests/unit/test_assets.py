"""资产登记：版本先后与选最新、登记的不可变、实现（算法）这一类原来的接口。"""
from __future__ import annotations

import json
import random
import time
from pathlib import Path

import pytest

from cyberstudio import assets
from cyberstudio.assets import AssetConflict
from cyberstudio.ops import BUILTINS

ROOT = Path(__file__).resolve().parents[2]
MAN = ROOT / "fixtures/manifests/ext_retarget_demo.json"


# ---------------------------------------------------------------------- 版本先后与选最新
def test_versions_follow_semver():
    want = ["0.9.0", "0.10.0", "1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta", "1.0.0-beta.2",
            "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0", "1.0.1-0", "1.0.1", "1.2.0", "1.10.0", "2.0.0"]
    shuffled = want[:]
    random.Random(0).shuffle(shuffled)
    assert sorted(shuffled, key=assets.version_key) == want
    assert assets.version_key("1.0.0+a") == assets.version_key("1.0.0+b") == assets.version_key("1.0.0"), "构建号不分先后"
    assert [v for v in want if not assets.is_stable(v)] == ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta",
                                                            "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.1-0"]


@pytest.mark.parametrize("odd", ["1.2.3.4", "1.02.3", "1.2.3-", "01.2.3-x", "1.2.3+", "1.2.3-01"])
def test_odd_old_versions_do_not_break_and_are_never_preferred(odd):
    """早先的格式检查比 SemVer 松：已经登记的怪版本号能排序，但不会被当成稳定版选中。"""
    assert not assets.is_stable(odd)
    rows = [{"version": v, "registered_at": t} for v, t in ((odd, "2026-12-09"), ("0.1.0", "2026-12-01"))]
    assert assets.pick_latest(rows)["version"] == "0.1.0"
    assert assets.pick_latest(rows[:1])["version"] == odd


@pytest.mark.parametrize("have, want", [(["0.9.0", "0.10.0", "1.0.0-rc.1"], "0.10.0"), (["1.0.0-rc.1", "1.0.0-rc.2"], "1.0.0-rc.2"),
                                        (["1.0.0", "1.0.1-rc.1", "0.9.9"], "1.0.0"), ([], None)])
def test_latest_prefers_stable(have, want):
    for rows in (have, have[::-1]):
        got = assets.pick_latest([{"version": v, "registered_at": f"2026-12-0{i + 1}"} for i, v in enumerate(rows)])
        assert (got or {}).get("version") == want


# ---------------------------------------------------------------------- 登记
def _put(env, version="1.0.0", aid="ext.demo.x", code="c1", spec=None, **kw):
    spec = spec or {"algorithm_id": aid, "version": version, "owner": "t", "stage": "fit"}
    return env.store.put_asset("implementation", aid, version, spec=spec, spec_sha=assets.digest(spec), digests={"code": code},
                               by="t", owner="t", **kw)


def test_one_version_has_one_content(env):
    a = _put(env)
    assert a["namespace"] == "ext" and a["status"] == "active" and a["content_sha"]
    for other in ({"code": "c2"}, {"spec": {"algorithm_id": "ext.demo.x", "version": "1.0.0", "owner": "别人"}}):
        with pytest.raises(AssetConflict, match="请升级版本号"):
            _put(env, **other)
    assert env.store.asset("implementation", "ext.demo.x", "1.0.0") == a, "被拒之后原来的记录不变"
    assert _put(env, "1.0.1", code="c2")["content_sha"] != a["content_sha"]
    assert [x["version"] for x in env.store.assets("implementation", "ext.demo.x")] == ["1.0.0", "1.0.1"]


def test_registering_the_same_content_again_changes_nothing(env):
    """不会把停用的悄悄启用，也不刷新登记时间。"""
    a = _put(env)
    env.store.set_asset_status("implementation", "ext.demo.x", "1.0.0", "disabled")
    time.sleep(0.01)
    b = _put(env)
    assert b["status"] == "disabled" and b["registered_at"] == a["registered_at"]


def test_location_is_not_content(env):
    """同样的内容换了个目录：不算冲突，位置更新。"""
    a = _put(env, location={"base_dir": "/a"})
    b = _put(env, location={"base_dir": "/b"})
    assert b["location"] == {"base_dir": "/b"} and b["content_sha"] == a["content_sha"] and b["registered_at"] == a["registered_at"]
    assert _put(env)["location"] == {"base_dir": "/b"}, "没给位置就不动"


def test_unknown_type_is_an_error(env):
    for f in (lambda: env.store.assets("没有这种"), lambda: env.svc().assets("没有这种"),
              lambda: env.store.put_asset("没有这种", "a.b", "1.0.0", spec={}, spec_sha="s", digests={}, by="t")):
        with pytest.raises(KeyError, match="没有这种资产"):
            f()
    with pytest.raises(KeyError):
        env.store.set_asset_status("implementation", "ext.demo.x", "9.9.9", "disabled")


def test_latest_skips_disabled_versions(env):
    for v in ("0.9.0", "0.10.0", "1.0.0-rc.1"):
        _put(env, v)
    latest = lambda: (env.store.latest("implementation", "ext.demo.x") or {}).get("version")  # noqa: E731
    assert latest() == "0.10.0"
    env.store.set_asset_status("implementation", "ext.demo.x", "0.10.0", "disabled")
    assert latest() == "0.9.0"
    env.store.set_asset_status("implementation", "ext.demo.x", "0.9.0", "disabled")
    assert latest() == "1.0.0-rc.1", "只剩预发布版才用它"
    assert env.store.algorithm("ext.demo.x@0.10.0")["status"] == "disabled", "点名的照常查得到"


# ---------------------------------------------------------------------- 实现（算法）：原来的接口不变
FIT, RETARGET = (f"{a}@{BUILTINS[a]['manifest']['version']}" for a in ("builtin.sysid.fit", "mock.retarget"))
OLD_KEYS = {"algo_ref", "algorithm_id", "version", "owner", "namespace", "stage", "manifest_sha", "code_digest",
            "registered_at", "registered_by", "status", "manifest"}


def test_builtins_are_assets(env):
    rows = env.svc().assets()
    assert {r["asset_id"] for r in rows} == set(BUILTINS) and len(rows) == 19
    assert all(r["asset_type"] == "implementation" and r["content_sha"] and r["status"] == "active" for r in rows)


def test_algorithm_records_keep_their_shape(env):
    rows = env.store.algorithms()
    assert len(rows) == 19 and all(set(r) == OLD_KEYS for r in rows)
    r = env.store.algorithm("builtin.sysid.fit")
    assert set(r) == OLD_KEYS and r["algo_ref"] == FIT and r["stage"] == "fit" and r["namespace"] == "builtin"
    assert r["manifest"]["algorithm_id"] == "builtin.sysid.fit" and r == env.store.algorithm(r["algo_ref"])
    assert env.store.algorithm("没有.这个") is None and env.store.algorithm("builtin.sysid.fit@9.9.9") is None


def test_disabling_goes_through_the_registry(env):
    plat = env.svc("platform")
    assert plat.set_algorithm_status("mock.retarget", "disabled")["status"] == "disabled"
    assert env.store.algorithm("mock.retarget") is None and env.store.algorithm(RETARGET)["status"] == "disabled"
    plan = env.svc().plan({"nodes": [{"id": "n", "op": "mock.retarget"}]})
    assert not plan["ok"] and "已禁用" in plan["errors"][0]["message"]
    plat.init()
    assert env.store.algorithm(RETARGET)["status"] == "disabled", "再初始化一次也不会悄悄启用"


def test_registration_remembers_where_the_code_is(env, tmp_path):
    from cyberstudio.registry import base_dir_of, code_now
    (tmp_path / "a.py").write_text("x = 1\n")
    man = json.loads(MAN.read_text()) | {"algorithm_id": "ext.demo.loc", "entrypoint": "cmd:python a.py", "code_paths": ["a.py"]}
    reg = env.svc("platform").register(man, base_dir=tmp_path)
    assert reg["ok"], reg
    row = env.store.asset("implementation", "ext.demo.loc", man["version"])
    assert row["location"] == {"base_dir": str(tmp_path.resolve()), "code_paths": [str((tmp_path / "a.py").resolve())]}
    algo = env.store.algorithm("ext.demo.loc")
    assert base_dir_of(env.store, algo["algo_ref"]) == tmp_path.resolve()
    assert code_now(env.store, algo) == algo["code_digest"] == reg["code_digest"]
    (tmp_path / "a.py").write_text("x = 2\n")
    assert code_now(env.store, algo) != algo["code_digest"]
