"""物理过程诊断（src/physdiag）：事件规格的三值逻辑、顺序与禁止的行为、最早的失败事件、负例造法与自检、误差复算、版本对比、
松手后的短物理验证；以及作为能力经平台的运行器执行（证据类型按输入写）。

用一个几毫秒就能算完的小场景（两根“手指”、一个方块、一张桌子），不依赖本机的研究材料。真实材料上的复算在 STATUS 里记录。
"""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import mujoco as mj
import numpy as np
import pytest

from physdiag import adapter, assets, compare, events, settle, trace, tracking

XML = """<mujoco><option timestep="0.002"/>
<worldbody>
  <body name="table" pos="0 0 0"><geom name="table_top" type="box" size="0.3 0.3 0.02" pos="0 0 -0.02"/></body>
  <body name="box" pos="0 0 0.03"><freejoint name="box_free"/><geom name="box_g" type="box" size="0.03 0.03 0.03" mass="0.1"/>
    <body name="button" pos="0.03 0 0"><joint name="button_slide" type="slide" axis="1 0 0" range="0 0.005"/>
      <geom name="button_g" type="box" size="0.004 0.01 0.01" pos="0.004 0 0" mass="0.001"/></body></body>
  <body name="thumb" pos="-0.2 0 0.03"><joint name="thumb_x" type="slide" axis="1 0 0"/><joint name="thumb_z" type="slide" axis="0 0 1"/>
    <geom name="thumb_g" type="sphere" size="0.01" mass="0.05"/></body>
  <body name="index" pos="0.2 0 0.03"><joint name="index_x" type="slide" axis="1 0 0"/><joint name="index_z" type="slide" axis="0 0 1"/>
    <geom name="index_g" type="sphere" size="0.01" mass="0.05"/></body>
</worldbody></mujoco>"""

SPEC = {"schema_version": "PhysEventSpec.v1", "id": "toy/press", "version": "0.1.0",
        "groups": {"thumb": {"bodies": ["thumb"]}, "index": {"bodies": ["index"]}, "box": {"subtree": ["box"]},
                   "button": {"geoms": ["button_g"]}, "table": {"bodies": ["table"]}},
        "structure": [{"id": "button_joint", "joint_exists": "button_slide", "why": "按钮要能按"}],
        "events": [{"id": "grasp", "when": {"all": [{"contact": ["thumb", "box"]}, {"contact": ["index", "box"]}]}, "min_frames": 2},
                   {"id": "lift", "when": {"all": [{"lifted": ["box", 10]}, {"no_contact": ["box", "table"]}]}, "min_frames": 2},
                   {"id": "press_loaded", "required": False, "when": {"contact": ["index", "button"], "min_force": 0.5}},
                   {"id": "after_lift", "after": "lift", "when": {"contact": ["index", "box"]}}],
        "order": ["grasp", "lift"],
        "forbidden": [{"id": "lift_without_thumb", "why": "没握住就抬起",
                       "when": {"all": [{"lifted": ["box", 10]}, {"no_contact": ["thumb", "box"]}]}, "min_frames": 2}],
        "selftest": [{"id": "neg-thumb-off", "variants": [{"type": "freeze_joints", "prefixes": ["thumb_"], "frame": 0, "windows": ["抬"]}],
                      "expect": {"forbidden": {"lift_without_thumb": "violated"}}}]}


def _toy(tmp_path) -> trace.Trace:
    """40 帧：0–9 手指合拢，10–19 握着，20–39 抬起 50 mm。"""
    f = tmp_path / "toy.xml"
    f.write_text(XML)
    m = mj.MjModel.from_xml_path(str(f))
    T, q = 40, np.tile(m.qpos0, (40, 1))
    adr = {mj.mj_id2name(m, mj.mjtObj.mjOBJ_JOINT, j): int(m.jnt_qposadr[j]) for j in range(m.njnt)}
    for i in range(T):
        close = min(i / 9, 1.0)
        q[i, adr["thumb_x"]] = 0.162 * close          # 手指压进方块 2 mm：碰上
        q[i, adr["index_x"]] = -0.162 * close
        lift = max(0, i - 19) / 20 * 0.05
        q[i, adr["box_free"] + 2] = 0.03 + lift
        q[i, adr["thumb_z"]] = lift
        q[i, adr["index_z"]] = lift
    windows = [{"name": "合拢", "first": 0, "last": 9}, {"name": "握", "first": 10, "last": 19}, {"name": "抬", "first": 20, "last": 39}]
    return trace.Trace("kinematic_reference", m, q, np.arange(T) * 0.02, windows, {"task": "toy"}, unknown=["受力：运动学"])


def test_events_order_forbidden_and_three_valued_logic(tmp_path):
    out = events.run(_toy(tmp_path), SPEC)
    ev = {e["id"]: e for e in out["events"]}
    assert ev["grasp"]["status"] == "occurred" and ev["lift"]["status"] == "occurred" and ev["grasp"]["frame"] < ev["lift"]["frame"]
    assert ev["press_loaded"]["status"] in ("unknown", "missing"), "运动学参考要受力的条件不能当成发生"
    assert ev["after_lift"]["status"] == "occurred"
    assert out["order"]["ok"] and out["earliest_failure"] is None
    assert [f["status"] for f in out["forbidden"]] == ["clear"]
    assert out["structure"] == [{"id": "button_joint", "ok": True, "found": ["button_slide"], "why": "按钮要能按"}]
    assert any("受力" in u for u in out["unknown"])


def test_counterexample_is_caught_and_marked_fixture(tmp_path):
    base = _toy(tmp_path)
    neg = trace.apply_variants(base, SPEC["selftest"][0]["variants"])
    assert neg.kind == "counterexample" and not np.shares_memory(neg.qpos, base.qpos)
    out = events.run(neg, SPEC)
    bad = next(f for f in out["forbidden"] if f["id"] == "lift_without_thumb")
    assert bad["status"] == "violated" and out["earliest_failure"]["id"] == "lift_without_thumb"
    assert events.run(base, SPEC)["earliest_failure"] is None, "原轨迹没有被改动"


def test_missing_structure_comes_first(tmp_path):
    spec = SPEC | {"structure": [{"id": "trigger", "joint_exists": "trigger_slide", "why": "没有扳机关节"}]}
    out = events.run(_toy(tmp_path), spec)
    assert out["earliest_failure"]["type"] == "structure"


def test_unknown_after_event_is_not_checked(tmp_path):
    spec = SPEC | {"events": SPEC["events"] + [{"id": "never", "when": {"contact": ["thumb", "table"]}},
                                               {"id": "then", "after": "never", "when": {"contact": ["index", "box"]}}]}
    ev = {e["id"]: e["status"] for e in events.run(_toy(tmp_path), spec)["events"]}
    assert ev["never"] == "missing" and ev["then"] == "not_checked", "前置事件没发生，后面的不从头查"


def test_bad_group_or_window_is_an_error(tmp_path):
    with pytest.raises(ValueError, match="对不上"):
        events.run(_toy(tmp_path), SPEC | {"groups": SPEC["groups"] | {"ghost": {"bodies": ["nobody"]}}})
    with pytest.raises(ValueError, match="窗口"):
        events.run(_toy(tmp_path), SPEC | {"events": [{"id": "x", "when": {"contact": ["thumb", "box"]}, "window": "不存在"}]})


def test_settle_moves_robot_away_and_measures(tmp_path):
    out = settle.run(_toy(tmp_path), {"bodies": ["box"], "frame": 15, "seconds": 0.5})
    assert set(out["bodies"]) == {"box"} and out["metrics"]["diag.settle_stable"] in (0, 1)


def _replay_dir(tmp_path, name: str, ref_shift: float = 0.0, iteration: int = 100) -> Path:
    """一个最小的策略回放目录：方块沿 x 走，参考与回放差 ref_shift 米。"""
    d = tmp_path / name
    (d / "scene").mkdir(parents=True)
    (d / "scene" / "scene.xml").write_text(XML)
    T = 30
    pose = np.zeros((T, 7), np.float32)
    pose[:, 0] = np.linspace(0, 0.1, T)
    pose[:, 2] = 0.03
    pose[:, 3] = 1
    want = pose.copy()
    want[15:, 0] += ref_shift
    m = mj.MjModel.from_xml_path(str(d / "scene" / "scene.xml"))
    q = np.tile(m.qpos0, (T, 1)).astype(np.float32)
    q[:, 0:7] = pose
    kp = [[0.03, 0.03, 0.03], [-0.03, -0.03, -0.03]]
    np.savez(d / "states.npz", qpos=q, qvel=np.zeros((T, m.nv), np.float32), ctrl=np.zeros((T, max(m.nu, 1)), np.float32),
             ref_idx=np.arange(T), obj_pose=pose, kp_mm=np.zeros(T, np.float32), left_mm=np.zeros(T), right_mm=np.zeros(T),
             t=np.arange(T) * 0.02)
    contact = np.zeros((T, 5), bool)
    contact[:, 0] = True
    np.savez(d / f"ref_{name}.npz", t=np.arange(T) * 0.02, obj_pose=want, contact_l=contact, contact_r=contact,
             wrist_l=np.zeros((T, 7)) + ref_shift, wrist_r=np.zeros((T, 7)), meta=np.array(json.dumps({"kp": kp, "contact_label": "toy"})))
    (d / "meta.json").write_text(json.dumps({"task": "toy", "run": name, "iteration": iteration, "done": True, "success": True}))
    for f in ("agent.yaml", "env.yaml"):
        (d / f).write_text(f"run_name: {name}\nfile: ref_{name}.npz\nlr: 0.001\n")
    return d


def test_tracking_and_compare(tmp_path):
    a, b = _replay_dir(tmp_path, "va", 0.02, 5000), _replay_dir(tmp_path, "vb", 0.0, 500)
    ta = tracking.run(trace.load_replay(a), {})
    assert ta["metrics"]["diag.pos_mm_max"] == pytest.approx(20, abs=0.01)
    assert ta["first_crossing"]["10mm"]["frame"] == 15 and ta["first_crossing"]["50mm"] is None
    c = compare.run(trace.load_replay(a), trace.load_replay(b), (a, b), {})
    assert c["only_reference_differs"] and c["metrics"]["diag.kp_mm_max_delta"] < 0
    assert any("多练没有追上" in r for r in c["reading"]), "多练的那边更差，要说出来"


def test_replay_import_fixes_absolute_meshes_and_is_deterministic(tmp_path):
    d = _replay_dir(tmp_path, "vm")
    mesh = tmp_path / "meshes"
    mesh.mkdir()
    (mesh / "cube.obj").write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nv 0 0 1\nf 1 2 3\nf 1 2 4\nf 1 3 4\nf 2 3 4\n")
    xml = (d / "scene" / "scene.xml").read_text().replace("<worldbody>", '<asset><mesh name="cube" file="/nonexistent/abs/cube.obj"/></asset><worldbody>')
    (d / "scene" / "scene.xml").write_text(xml)
    with pytest.raises(ValueError, match="网格"):
        assets.read_replay(d, "x")
    spec = tmp_path / "import.json"
    spec.write_text(json.dumps({"replay_dir": str(d), "mesh_dirs": [str(mesh)]}))
    one, two = assets.read_replay(spec, "x"), assets.read_replay(spec, "x")
    assert one["payload"] == two["payload"], "同样的内容得到同样的包"
    names = zipfile.ZipFile(io.BytesIO(one["payload"])).namelist()
    assert "scene/assets/objects/cube.obj" in names and one["provenance"]["computed_elsewhere"]
    assert any("只核对了文件名" in n for n in one["notes"])


def test_platform_runs_the_checks(env, tmp_path):
    """能力经运行器执行：登记、导入回放、提交、指标与产物；证据类型按输入写。"""
    from physdiag import provider
    plat = env.svc("platform")
    assert all(r["ok"] for r in provider.setup(plat)["capabilities"])
    res = env.svc()
    rep = res.register_asset("ManipulationReplay", str(_replay_dir(tmp_path, "vr", 0.02)), "toy-replay")
    spec = {"schema_version": "RunSpec.v1", "title": "误差复算",
            "nodes": [{"id": "t", "op": "ext.physdiag.tracking-error", "inputs": {"replay": rep["ref"]}}]}
    out = res.run(spec)["result"]
    assert out["status"] == "succeeded", out and out["metrics"]["diag.pos_mm_max"] == pytest.approx(20, abs=0.01)
    a = env.store.artifact(out["outputs"]["t.report"])
    assert a["kind"] == "PhysDiagnosis" and a["evidence_kind"] == "sim"
    assert len(json.dumps(env.store.read_json(a["artifact_id"]))) < 6000, "给代理读的那一份要小"
    assert env.store.artifact(out["outputs"]["t.details"])["kind"] == "PhysDiagnosisDetails"
    from cyberstudio.agent.tools import call_tool
    got = call_tool(res, "artifact_describe", {"artifact_id": out["outputs"]["t.details"], "field": "first_crossing.10mm"})
    assert got["ok"] and got["result"]["content"]["frame"] == 15, "大的产物按字段取（12/20 研究团队查出细节产物展不开）"
    assert not list(Path(env.store.home).rglob("physdiag-unpacked")), "解压的副本用完就删"


def test_shipped_specs_are_well_formed():
    for f in sorted(adapter.SPECS.glob("*.json")):
        spec = json.loads(f.read_text())
        assert spec["schema_version"] == "PhysEventSpec.v1" and spec["id"].replace("/", "-") == f.stem
        assert spec.get("human_corrections"), f"{f.name}：写明这份规格来自哪些人的纠正"
        ids = {e["id"] for e in spec["events"]}
        assert set(spec.get("order", [])) <= ids and all(e.get("after") in (None, *ids) for e in spec["events"])
        for t in spec.get("selftest", []):
            assert set(t["expect"].get("forbidden", {})) <= {x["id"] for x in spec["forbidden"]}


def test_frame_counts_use_python_bools(tmp_path):
    """lifted、moving 这类谓词算出来是 numpy 的布尔：计数时要换成 Python 的，不然“违反”却报 0 帧（12/20 研究团队查出）。"""
    spec = SPEC | {"forbidden": [{"id": "up", "when": {"lifted": ["box", 10]}, "min_frames": 1}]}
    f = events.run(_toy(tmp_path), spec)["forbidden"][0]
    assert f["status"] == "violated" and f["frames_true"] > 0


def test_selftest_reports_negatives_masked_by_the_original(tmp_path, monkeypatch):
    """原轨迹本来就违反的规则，负例判出来不算证据（12/20 研究团队查出：拉椅的负例被原参考已有的腿碰椅掩盖）。"""
    base = _toy(tmp_path)
    monkeypatch.setattr(adapter.trace, "load", lambda inputs, work, config: base)
    always = SPEC | {"forbidden": [{"id": "up", "when": {"lifted": ["box", 10]}, "min_frames": 1}],
                     "selftest": [{"id": "neg", "variants": [{"type": "freeze_joints", "prefixes": ["thumb_"], "frame": 0, "frames": [20, 39]}],
                                   "expect": {"forbidden": {"up": "violated"}}}]}
    rep, met, ev = adapter.op_spec_selftest({}, {"spec": always}, tmp_path)
    assert met == {"diag.selftest_passed": 0, "diag.selftest_total": 1} and rep["negatives"][0]["masked"] and ev == "fixture"
    rep, met, _ = adapter.op_spec_selftest({}, {"spec": SPEC}, tmp_path)
    assert met["diag.selftest_passed"] == 1 and rep["negatives"][0]["flipped"] == ["lift_without_thumb"]
