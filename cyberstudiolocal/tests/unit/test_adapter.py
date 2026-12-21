"""子进程适配器协议：外部团队算法登记、调用、输出校验与事件去重。"""
from __future__ import annotations

import json
from pathlib import Path

from tests.conftest import fixture_a

ROOT = Path(__file__).resolve().parents[2]


def test_external_subprocess_adapter(env):
    plat = env.svc("platform")
    man = json.loads((ROOT / "fixtures/manifests/ext_retarget_demo.json").read_text())
    reg = plat.register(man, base_dir=ROOT / "fixtures/manifests")
    assert reg["ok"], reg
    assert reg["pending"], "待确认项随清单返回"
    # 版本不可变：同版本号改内容被拒
    bad = plat.register(man | {"changelog": "改了"}, base_dir=ROOT / "fixtures/manifests")
    assert not bad["ok"] and bad["errors"][0]["field"] == "version"
    spec = fixture_a()
    for n in spec["nodes"]:
        if n["id"] == "reference":
            n.update(op="ext.retarget-demo", inputs={"episode": "episode.episode"}, config={"joint_scale": 1.0})
    r = plat.run(spec)["result"]
    assert r["status"] == "succeeded", r.get("failure")
    ref = env.store.artifact(r["outputs"]["reference.reference"])
    assert ref["content_schema"] == "RobotReference.v1" and ref["evidence_kind"] == "fixture"
    logs = [e for e in env.store.events(r["run_id"]) if e["type"] == "log" and e["node"] == "reference"]
    assert len(logs) == 1, "外部事件按 dedupe 键去重"


def test_a_library_given_by_a_relative_path(env, monkeypatch):
    """--home 写相对路径也一样能跑：作业在清单所在的目录里启动，交给它的路径要是绝对的。"""
    from cyberstudio.agent.mcp_server import Gateway
    folder = ROOT / "fixtures/manifests"
    assert env.svc("platform").register(json.loads((folder / "ext_slow_job.json").read_text()), base_dir=folder)["ok"]
    env.svc("platform").set_runtime_env("jobenv", __import__("sys").executable)
    monkeypatch.chdir(env.home.parent)
    gw = Gateway(home=env.home.name, session="rel")
    run = gw.call("run_submit", {"spec": {"nodes": [{"id": "job", "op": "ext.test.slow-job", "config": {"steps": 1, "step_s": 0.01}}]}})["result"]["run_id"]
    done = gw.call("run_wait", {"run_id": run, "timeout_s": 40})["result"]
    assert done["status"] == "succeeded", done["failure"]
