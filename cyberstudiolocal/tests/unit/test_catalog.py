"""能力目录：数据文件合规；收录的条目只标“已收录”；已登记实现的状态从实验库的事实推出来。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from cyberstudio import catalog
from cyberstudio.schemas.core import CAPABILITY_RE

ROOT = Path(__file__).resolve().parents[2]
EVAL = ROOT / "fixtures/manifests/builtin_fake_eval.json"
SLOW = ROOT / "fixtures/manifests/ext_slow_job.json"


def test_catalog_data_is_well_formed_and_honest():
    tax = catalog.taxonomy()
    ids = [c["id"] for s in tax["stages"] for c in s["capabilities"]]
    assert [s["id"] for s in tax["stages"]] == ["r2s", "s2s", "s2r", "shared"]
    assert len(ids) == len(set(ids)) and all(CAPABILITY_RE.match(i) for i in ids)
    assert {"s2s/policy-training", "s2s/policy-export", "s2s/policy-evaluation"} <= set(ids)
    rows = catalog.entries()
    assert len(rows) >= 30 and len({e["id"] for e in rows}) == len(rows)
    for e in rows:
        assert e["schema_version"] == "CatalogEntry.v1" and e["status"] == "indexed", "目录数据只能标已收录"
        assert e["capabilities"] and set(e["capabilities"]) <= set(ids), e["id"]
        assert e["url"].startswith("https://") and e["summary_zh"] and e["sources"]
        lic = e["license"]
        assert set(lic) == {"spdx", "source_url", "verified", "notes_zh"} and lic["spdx"]
        assert lic["verified"] or lic["spdx"] == "UNKNOWN", "没核对的许可不能写成具体的许可"
        assert lic["source_url"].startswith("https://") if lic["verified"] else True
    # 每个条目文件放在它第一个能力所属阶段的目录里
    for f in (catalog.DATA / "entries").rglob("*.json"):
        e = json.loads(f.read_text())
        assert f.stem == e["id"] and f.parent.name == e["capabilities"][0].split("/")[0]


def test_provider_status_is_derived_from_the_experiment_library(env):
    plat, res = env.svc("platform"), env.svc("researcher")
    assert plat.register(json.loads(EVAL.read_text()), base_dir=EVAL.parent)["ok"]
    assert plat.register(json.loads(SLOW.read_text()), base_dir=SLOW.parent)["ok"]

    def provider(view, cap):
        for s in view["stages"]:
            for c in s["capabilities"]:
                if c["id"] == cap:
                    return c
        raise AssertionError(cap)

    v = res.catalog()
    ev = provider(v, "s2s/policy-evaluation")
    assert [p["status"] for p in ev["providers"]] == ["integrated"], "登记了、还没跑过"
    assert ev["providers"][0]["runtime_registered"] is False and ev["entries"], "收录的第三方技术与已登记的实现并列"
    assert all(e["status"] == "indexed" for e in ev["entries"])
    assert v["registered_outside_taxonomy"] == [{"capability": "shared/test-job", "providers": ["ext.test.slow-job@0.1.0"]}]
    assert v["counts"]["by_status"] == {"integrated": 1, "ran": 0, "verified": 0}

    plat.set_runtime_env("testenv", sys.executable)
    spec = {"schema_version": "RunSpec.v1", "nodes": [{"id": "eval", "op": "builtin.test.fake-eval"}]}
    assert res.run(spec)["result"]["status"] == "succeeded"
    p = provider(res.catalog(), "s2s/policy-evaluation")["providers"][0]
    assert (p["status"], p["succeeded_runs"], p["runtime_registered"]) == ("verified", 1, True), "正式评测实现成功运行过"
    assert res.run(spec)["result"]["status"] == "succeeded"       # 命中缓存的不算一次新的执行
    assert provider(res.catalog(), "s2s/policy-evaluation")["providers"][0]["succeeded_runs"] == 1

    only = res.catalog("s2r")
    assert [s["id"] for s in only["stages"]] == ["s2r"] and only["registered_outside_taxonomy"] == []
    md = catalog.markdown(res.catalog(), "2026-12-08T00:00Z")
    assert "`builtin.test.fake-eval@0.1.0`（正式） | 已验证 | 1 次" in md and "不要手工编辑" in md
    assert "已登记、但能力标识不在分类树里的实现" in md and "以各项目自己的许可文件为准" in md

    from cyberstudio.ops import CORE_DEPS
    assert not [x for x in CORE_DEPS if x.startswith("catalog")]
