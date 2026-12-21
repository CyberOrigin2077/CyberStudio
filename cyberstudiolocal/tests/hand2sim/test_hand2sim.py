"""人手录像 → 仿真灵巧手：评测的量法、登记与安装；本机有它的执行环境时，再把真实的算法整条跑一遍。"""
from __future__ import annotations

import ast
import io
import json
import sys
import zipfile
from pathlib import Path

import numpy as np
import pytest

from cyberstudio import providers
from cyberstudio.agent.tools import call_tool
from cyberstudio.config import data_root
from cyberstudio.registry import validate_manifest
from hand2sim import human
from hand2sim import provider as P
from hand2sim.adapters import tracking_eval
from hand2sim.adapters.retarget import low_pass

from .hands import HUMAN_FINGERS, PARTS, note, write_hand

PKG = Path(P.__file__).parent
INSTALLED = data_root() / "var" / "hand2sim"
BUILTIN = "builtin.hand2sim.reference-tracking"


# ---------------------------------------------------------------------- 人手
def _rotation(rng):
    q, _ = np.linalg.qr(rng.normal(size=(3, 3)))
    return q if np.linalg.det(q) > 0 else -q


def test_wrist_frame_does_not_depend_on_where_the_hand_is():
    """同一个手势，手挪到哪里、怎么转，换到手腕坐标系都一样；Z 指向中指根，食指根在 Y 的正侧。"""
    rng = np.random.default_rng(0)
    for _ in range(20):
        p = rng.normal(size=(21, 3))
        q = human.wrist_frame(p)
        assert np.allclose(q, human.wrist_frame(p @ _rotation(rng).T + rng.normal(size=3)))
        assert np.allclose(q[0], 0) and np.allclose(q[9][:2], 0) and q[9][2] > 0 and q[5][1] > 0 and np.isclose(q[5][0], 0)


def test_missing_frames_keep_their_time():
    """没检测到手的帧补上、标出来，不丢掉：后面的帧时间不错位。"""
    good = np.random.default_rng(1).normal(size=63).tolist()
    t, points, valid = human.load({"data": {human.TRACKS["right"]: {"t": [0, .1, .2, .3], "values": [good, None, None, good]}}})
    assert list(valid) == [True, False, False, True] and len(t) == len(points) == 4
    assert np.allclose(points[1], points[0])
    with pytest.raises(ValueError, match="不到两帧"):
        human.load({"data": {human.TRACKS["right"]: {"t": [0, .1], "values": [good, None]}}})


def test_the_other_hand_is_mirrored():
    """同一个手势，左手做的和右手做的，给同一只机器人手用，一样；给另一侧的机器人手，就是左右镜像。"""
    p = np.random.default_rng(2).normal(size=(4, 21, 3))
    episode = lambda side, x: {"data": {human.TRACKS[side]: {"t": [0, .1, .2, .3], "values": x.reshape(4, -1).tolist()}}}  # noqa: E731
    right, left = episode("right", p), episode("left", p @ _rotation(np.random.default_rng(5)) * (1, -1, 1))
    for side in ("right", "left"):
        assert np.allclose(human.load(right, side)[1], human.load(left, side)[1]), side
    assert np.allclose(human.load(right, "left")[1], human.load(right, "right")[1] * (-1, 1, 1))
    assert np.allclose(human.load(left)[1], human.load(left, "left")[1]), "不说给哪一侧用，就不镜像"
    both = {"data": right["data"] | left["data"]}
    assert [human.side_of(both, s) for s in ("right", "left")] == ["right", "left"], "两只手都有，取同一侧的"
    with pytest.raises(ValueError, match="没有手的关键点"):
        human.load({"data": {}}, "left")


def test_low_pass_is_the_one_dex_retargeting_uses():
    x = np.array([[0.0], [1.0], [1.0]])
    assert np.allclose(low_pass(x, 0.2).ravel(), [0, .2, .36]) and np.allclose(low_pass(x, 1.0), x)


def test_curl_counts_how_much_a_finger_bends():
    """伸直是 0；每个指节弯 30 度，三处一共 90 度；手怎么摆都一样。"""
    def finger(angle):
        chain, at, way = [np.zeros(3)], np.zeros(3), 0.0
        for i in range(4):
            way += np.radians(angle) if i else 0
            at = at + np.array([np.sin(way), 0, np.cos(way)]) * 0.03
            chain.append(at)
        return np.array(chain)
    turn = _rotation(np.random.default_rng(3))
    for angle in (0, 30):
        assert human.bend(finger(angle)) == pytest.approx(3 * angle, abs=1e-4) == human.bend(finger(angle) @ turn.T + 5)
    points = np.zeros((2, 21, 3))
    for m in (5, 9, 13):
        points[:, [0, m, m + 1, m + 2, m + 3]] = finger(30)
    assert np.allclose(human.curl(points, ["index", "middle", "ring"]), 90) and human.length(points) == pytest.approx(0.12)


# ---------------------------------------------------------------------- 评测：用一只每个指尖都能直接摆到任意位置的玩具手
def _toy_bundle(length, names_of=("thumb", "index", "middle", "ring"), hand="right"):
    """几个“手指”各是一个能沿三个轴平移的小球，指尖位置就等于关节值，所以误差该是多少算得出来。length：这只手有多长。"""
    fingers, bodies, joints, acts = {}, "", [], ""
    for name in names_of:
        names = [f"{name}_{a}" for a in "xyz"]
        axes = "".join(f'<joint name="{n}" type="slide" axis="{" ".join("1" if k == j else "0" for k in range(3))}" range="-1 1" damping="20"/>'
                       for j, n in enumerate(names))
        bodies += f'<body name="{name}_tip">{axes}<geom size="0.01" mass="0.1"/></body>'
        acts += "".join(f'<position joint="{n}" kp="2000" ctrlrange="-1 1"/>' for n in names)
        joints += [{"mjcf": n, "urdf": n} for n in names]
        fingers[name] = {"body": f"{name}_tip", "offset": [0, 0, 0], "urdf_link": name}
    xml = (f'<mujoco><compiler autolimits="true"/><option gravity="0 0 0"/><worldbody><body name="base">{bodies}</body></worldbody>'
           f'<actuator>{acts}</actuator></mujoco>')
    info = {"robot": "toy", "hand": hand, "mjcf": "toy.xml", "urdf": "toy.xml", "joints": joints, "fingers": fingers,
            "wrist": {"body": "base", "offset": [0, 0, 0], "urdf_link": "base"}, "hand_length": length}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("toy.xml", xml)
        z.writestr("robot.json", json.dumps(info))
    return buf.getvalue(), [j["mjcf"] for j in joints]


def _hand_points(tips):
    """手腕在原点、掌心摆正的 21 点，指尖放在给定的位置。"""
    p = np.zeros((21, 3))
    p[5], p[9] = (0, .03, .09), (0, 0, .09)
    p[list(human.TIP.values())[:len(tips)]] = tips
    p[10], p[11] = p[9] + (p[12] - p[9]) / 3, p[9] + (p[12] - p[9]) * 2 / 3
    return p


SPREAD = np.array([[.05, .06, .05], [.03, .04, .15], [.03, 0, .16], [.03, -.04, .15]])


def _evaluate(tmp_path, monkeypatch, tips, robot_tips, *, size=1.0, fps=30, split="all", drop=(), hand="right"):
    """把 (n, 4, 3) 的人手指尖与机器人指尖交给评测，返回 outputs.json、评测报告。size：机器人手是人手的多少倍大。"""
    folder = tmp_path / f"job{len(list(tmp_path.iterdir()))}"
    (folder / "out").mkdir(parents=True)
    bundle, joints = _toy_bundle(size * human.length(np.array([_hand_points(x) for x in tips])), list(human.TIP)[:tips.shape[1]], hand)
    n = len(tips)
    episode = {"episode_id": "e", "data": {human.TRACKS["right"]: {"t": [i / fps for i in range(n)], "values": [
        None if i in drop else _hand_points(tips[i]).ravel().tolist() for i in range(n)]}}}
    ref = {"schema_version": "RobotReference.v1", "robot_version": "toy", "episode_id": "e", "dt": 1 / fps, "n": n, "producer": "p",
           "channels": [{"name": f"joint_pos:{j}"} for j in joints], "values": robot_tips.reshape(n, -1).tolist()}
    inputs = {}
    for name, data in (("robot", bundle), ("episode", json.dumps(episode).encode()), ("reference", json.dumps(ref).encode())):
        (folder / name).write_bytes(data)
        inputs[name] = {"path": str(folder / name), "artifact_id": name, "sha256": name}
    (folder / "input.json").write_text(json.dumps({"config": {"split": split}, "inputs": inputs, "output_dir": str(folder / "out")}))
    monkeypatch.setattr(sys, "argv", ["x", "--input", str(folder / "input.json")])
    tracking_eval.main()
    return json.loads((folder / "out/outputs.json").read_text())["metrics"], json.loads((folder / "out/evaluation.json").read_text())


def test_a_bigger_hand_is_no_worse_and_a_shrunk_pose_is_no_better(tmp_path, monkeypatch):
    """机器人手大一倍、动作一样：误差是零；真差了 10 毫米，误差就是 10 毫米，与手多大无关。手的大小由两只手定，不看它怎么动：
    一只一直蜷着、整体缩成七成的手，误差照实算（早先按参考拟合比例，它反而最好）。"""
    n = 60
    still = np.repeat(SPREAD[None], n, axis=0)
    for scale in (1.0, 2.0):
        m, _ = _evaluate(tmp_path, monkeypatch, still, still * scale, size=scale)
        assert m["control.hand_scale"] == pytest.approx(scale, abs=1e-3)
        shrunk, _ = _evaluate(tmp_path, monkeypatch, still, still * scale * 0.7, size=scale)
        assert shrunk["control.reference_error_mm_mean"] == pytest.approx(np.linalg.norm(SPREAD, axis=1).mean() * 300, rel=0.01)
        assert "control.curl_error_deg_mean" not in m, "模型包没写指节在哪里，就不报弯曲的误差"
        assert m["control.reference_error_mm_mean"] == pytest.approx(0, abs=0.01) and m["control.tip_error_mm_mean"] < 0.5
        assert m["control.self_collision_rate"] == 0 and m["control.limit_violation_rate"] == 0
    off = still.copy()
    off[:, 0, 0] += np.where(np.arange(n) < n // 2, .04, -.04)     # 拇指一半时间偏左、一半偏右 40 毫米，四指平均就是 10 毫米
    for scale in (1.0, 2.0):
        m, _ = _evaluate(tmp_path, monkeypatch, still, off * scale, size=scale)
        assert m["control.reference_error_mm_mean"] == pytest.approx(10, abs=1.0)


def test_a_left_robot_is_compared_with_the_mirror_image(tmp_path, monkeypatch):
    """录的是右手，机器人是左手：照着镜像做才算对；报告里写明镜像过。"""
    still = np.repeat(SPREAD[None], 60, axis=0)
    m, report = _evaluate(tmp_path, monkeypatch, still, still * (-1, 1, 1), hand="left")
    assert m["control.reference_error_mm_mean"] == pytest.approx(0, abs=0.01) and "镜像" in report["notes"][0]
    m, _ = _evaluate(tmp_path, monkeypatch, still, still, hand="left")
    assert m["control.reference_error_mm_mean"] == pytest.approx(2e3 * SPREAD[:, 0].mean(), abs=0.1)
    assert not any("镜像" in n for n in _evaluate(tmp_path, monkeypatch, still, still)[1]["notes"])


def test_the_price_is_measured_too(tmp_path, monkeypatch):
    """抖、指尖互相穿进去、捏合没合上，各自的数都会变大。"""
    n = 60
    still = np.repeat(SPREAD[None], n, axis=0)
    base, _ = _evaluate(tmp_path, monkeypatch, still, still)
    shaky = still + np.where(np.arange(n) % 2, .005, -.005)[:, None, None]
    assert _evaluate(tmp_path, monkeypatch, still, shaky)[0]["control.jitter_mean"] > 1 > base["control.jitter_mean"]
    assert "control.pinch_error_mm_mean" not in base, "没有捏合就不写，不填 0"
    pinch = still.copy()
    pinch[:, 1] = pinch[:, 0] + (.01, 0, 0)                        # 人手拇指与食指捏着，相距 10 毫米
    hit, _ = _evaluate(tmp_path, monkeypatch, pinch, pinch)
    assert hit["control.self_collision_rate"] == 1 and hit["control.pinch_error_mm_mean"] < 12
    miss, _ = _evaluate(tmp_path, monkeypatch, pinch, still)
    assert miss["control.pinch_error_mm_mean"] > 60 and miss["control.self_collision_rate"] == 0


def test_a_pinch_has_to_last(tmp_path, monkeypatch):
    """手指路过不算捏合；跨过两片的一次捏合只算一次，记在它中点所在的那一片；机器人捏得比人手还紧不算错。"""
    still = np.repeat(SPREAD[None], 120, axis=0)

    def pinch(a, b, gap=.03):
        tips = still.copy()
        tips[a:b, 1] = tips[a:b, 0] + (gap, 0, 0)
        return tips
    brush, _ = _evaluate(tmp_path, monkeypatch, pinch(40, 46), still)                     # 0.2 秒
    assert brush["control.n_pinches"] == 0 and "control.pinch_error_mm_mean" not in brush
    held, report = _evaluate(tmp_path, monkeypatch, pinch(20, 50), still)                 # 0.67 到 1.67 秒
    assert held["control.n_pinches"] == 1 and held["control.pinch_error_mm_mean"] > 60
    assert [e["pair_key"] for e in report["episodes"] if e["metrics"]["pinch_error_mm"] is not None] == ["seg001"]
    tight, _ = _evaluate(tmp_path, monkeypatch, pinch(20, 50), pinch(0, 120, .02))
    assert tight["control.pinch_error_mm_mean"] < 1
    first, _ = _evaluate(tmp_path, monkeypatch, pinch(20, 50), still, split="test")
    assert first["control.n_pinches"] == 0, "只数评的那一半里的"


def test_four_and_five_fingered_hands_are_scored_alike(tmp_path, monkeypatch):
    """总的误差只算共有的四指，小指另外报：五指的手小指再差，也不影响和四指的手比。"""
    four = np.repeat(SPREAD[None], 60, axis=0)
    five = np.concatenate([four, np.full((60, 1, 3), (.03, -.08, .13))], axis=1)
    worse = five.copy()
    worse[:, 4] += (0, 0, .05)
    for tips, robot in ((four, four), (five, worse)):
        m, _ = _evaluate(tmp_path, monkeypatch, tips, robot)
        assert m["control.tip_error_mm_mean"] < 0.5 and m["control.index_error_mm_mean"] < 0.5
    assert m["control.little_error_mm_mean"] == pytest.approx(50, abs=1)


def test_dev_and_test_are_the_two_halves(tmp_path, monkeypatch):
    """前一半与后一半分开评；运行级的均值就是逐片的均值，平台据此配对；手没检测到的片不评。"""
    n = 301
    still = np.repeat(SPREAD[None], n, axis=0)
    worse = still.copy()
    worse[150:, 0, 0] += np.where(np.arange(n - 150) % 30 < 15, .04, -.04)
    reports = {s: _evaluate(tmp_path, monkeypatch, still, worse, split=s) for s in ("all", "dev", "test")}
    keys = {s: [e["pair_key"] for e in r["episodes"]] for s, (_, r) in reports.items()}
    assert keys["all"] == keys["dev"] + keys["test"] and len(keys["dev"]) == len(keys["test"]) == 5
    assert reports["dev"][0]["control.tip_error_mm_mean"] < reports["test"][0]["control.tip_error_mm_mean"]
    for m, r in reports.values():
        assert r["task_status"] == "draft" and r["n_valid"] == len(r["episodes"])
        assert m["control.tip_error_mm_mean"] == pytest.approx(np.mean([e["metrics"]["tip_error_mm"] for e in r["episodes"]]))
    gap, r = _evaluate(tmp_path, monkeypatch, still, still, drop=range(60, 90))
    assert "seg002" not in [e["pair_key"] for e in r["episodes"]] and gap["control.n_segments"] == 9


def test_a_reference_for_something_else_is_refused(tmp_path, monkeypatch, capsys):
    still = np.repeat(SPREAD[None], 60, axis=0)
    real = json.dumps
    monkeypatch.setattr(json, "dumps", lambda o, **k: real(o | {"episode_id": "别的"} if isinstance(o, dict) and o.get("producer") else o, **k))
    with pytest.raises(SystemExit):
        _evaluate(tmp_path, monkeypatch, still, still)
    assert "不是同一段" in capsys.readouterr().err


# ---------------------------------------------------------------------- 清单、登记与安装
def test_manifests_list_every_module_they_run():
    """清单里的代码范围：适配器导入到的这个包里的模块一个不漏，改了哪个都认得出来。"""
    def modules(path, seen):
        if path in seen:
            return seen
        seen.add(path)
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and node.level:
                base = path.parents[node.level - 1] / (node.module or "").replace(".", "/")
                for f in [base.with_suffix(".py"), *(base / f"{a.name}.py" for a in node.names)]:
                    if f.is_file():
                        modules(f, seen)
        return seen
    docs = P.manifests()
    assert len(docs) == 5
    for doc in docs:
        m, errs = validate_manifest(doc)
        assert not errs, errs
        entry = PKG / "adapters" / (m.entrypoint.rsplit(".", 1)[1] + ".py")
        want = modules(entry, set()) | {PKG / "__init__.py", PKG / "adapters/__init__.py"}
        assert {(P.CAPABILITIES / c).resolve() for c in m.code_paths} == {p.resolve() for p in want}, doc["algorithm_id"]


def test_a_new_library_says_what_to_do(env, monkeypatch, tmp_path):
    """空实验库：默认不联网，只登记；缺什么、该执行哪条命令说得清楚。"""
    monkeypatch.setattr(P, "data_root", lambda: tmp_path)
    monkeypatch.setattr(P.urllib.request, "urlopen", lambda *a, **k: pytest.fail("没有 fetch=1 不该联网"))
    plat = env.svc("platform")
    out = providers.setup(plat, "hand2sim")
    assert all(c["ok"] for c in out["result"]["capabilities"]) and "runtime" not in out["result"] and out["result"]["assets"] == {}
    st = out["status"]
    assert not st["ready"] and all("fetch=1" in c["hint"] for c in st["checks"] if c["name"] in ("执行环境", "公开素材"))
    assert {p["algo_ref"] for p in env.svc().capability("r2s/motion-retargeting")["providers"]} >= {
        "ext.hand2sim.dex-retargeting@0.4.0", "ext.hand2sim.mink-ik@0.4.0"}
    assert {"human-hand-to-sim", "add-robot-hand"} <= {s["name"] for s in env.svc().skills()}
    with pytest.raises(ValueError, match="不认识的选项"):
        P.setup(plat, wrong="1")
    ref = "builtin.hand2sim.reference-tracking"
    monkeypatch.setattr(P.registry, "code_now", lambda store, a: "改过了" if a["algorithm_id"] == ref else a["code_digest"])
    row = next(c for c in P.status(plat)["checks"] if c["name"] == "能力清单")
    assert not row["ok"] and ref in row["detail"] and "版本号" in row["hint"], "代码改了、版本没升：自检就说，不等到运行被拒"


def test_a_file_that_is_not_the_pinned_one_is_not_kept(monkeypatch, tmp_path):
    monkeypatch.setattr(P.shutil, "which", lambda _: "/usr/bin/true")
    monkeypatch.setattr(P, "_run", lambda cmd: (tmp_path / "venv/bin").mkdir(parents=True, exist_ok=True))
    monkeypatch.setattr(P.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b"not it"))
    with pytest.raises(RuntimeError, match="摘要不一致"):
        P._fetch(tmp_path)
    assert not P.installed(tmp_path), "没有解释器，不算建好"
    P.python_of(tmp_path).touch()
    assert P.installed(tmp_path)
    P._stamp(tmp_path).write_text("别的版本的锁定")
    assert not P.installed(tmp_path), "锁定的版本变了，要重新装"
    assert not [p for p in (tmp_path / "assets").rglob("*") if p.is_file()]
    monkeypatch.setattr(P.shutil, "which", lambda _: None)
    with pytest.raises(RuntimeError, match="需要 uv"):
        P._fetch(tmp_path)


def test_your_own_clip(env, tmp_path):
    class Ctx:
        svc, out = env.svc(), staticmethod(lambda r, show: show(r))
    clip = tmp_path / "wave.mp4"
    clip.write_bytes(b"not really a video")
    env.svc("platform").put_public_asset(P.CLIP, "HumanVideo", P.ASSETS["HumanVideo"]["read"](clip, "public"))
    P.cli(["clip", str(clip), "my-wave"], Ctx)
    art = env.store.artifact(env.store.get_ref("r2s/clip/my-wave")["artifact_id"])
    assert art["kind"] == "HumanVideo" and art["media_type"] == "video/mp4" and art["evidence_kind"] == "human"
    for bad in (["clip", str(clip), "../x"], ["clip", str(tmp_path / "x.txt"), "x"], ["clip", str(clip), "dex-retargeting-demo"]):
        with pytest.raises(ValueError):
            P.cli(bad, Ctx)


# ---------------------------------------------------------------------- 真实的算法，整条跑一遍
@pytest.mark.skipif(not P.installed(INSTALLED) or P.lacking(INSTALLED),
                    reason="本机没有 hand2sim 的执行环境：cyber --as platform provider setup hand2sim --opt fetch=1")
def test_the_whole_chain_with_real_algorithms(env, tmp_path):
    plat, me = env.svc("platform"), env.svc()
    assert providers.setup(plat, "hand2sim", dir=str(INSTALLED))["status"]["ready"]
    before = len(env.store.q("SELECT * FROM artifacts"))
    providers.setup(plat, "hand2sim")
    assert len(env.store.q("SELECT * FROM artifacts")) == before, "重复登记不会多出素材"
    clip, robot = f"ref:{P.CLIP}", f"ref:{P.ROBOT}"

    def run(op, **config):
        r = me.run({"nodes": [
            {"id": "pose", "op": "ext.hand2sim.mediapipe-hand", "inputs": {"video": clip}},
            {"id": "retarget", "op": op, "inputs": {"episode": "pose.episode", "robot": robot}, "config": config},
            {"id": "eval", "op": BUILTIN, "inputs": {"reference": "retarget.reference", "episode": "pose.episode", "robot": robot}}]})
        assert r["result"]["status"] == "succeeded", r["result"].get("failure")
        return r
    a, b, c = run("ext.hand2sim.dex-retargeting"), run("ext.hand2sim.mink-ik"), run("ext.hand2sim.dex-retargeting", optimizer="dexpilot")
    ma, mb = a["result"]["metrics"], b["result"]["metrics"]
    assert ma["pose.detected_rate"] == 1 and ma["control.n_segments"] == 20 and 5 < ma["control.tip_error_mm_mean"] < 60
    assert ma["control.reference_error_mm_mean"] < ma["control.tip_error_mm_mean"] != mb["control.tip_error_mm_mean"]
    assert 1.2 < ma["control.hand_scale"] == mb["control.hand_scale"] < 1.4 and 0 < ma["control.curl_error_deg_mean"] < 90
    assert a["result"]["evidence_kinds"] == ["human", "sim"], "录像与重定向是真人数据这一边的，评测是仿真"
    assert call_tool(me, "run_status", {"run_id": a["run_id"]})["result"]["evidence_kind"] == "human+sim", "代理看到的也是，不只说仿真"
    rep = me.compare(a["run_id"], b["run_id"], interventions=["retarget.op"])
    row = next(x for x in rep["sections"]["control"] if x["metric"] == "control.tip_error_mm_mean")
    assert rep["valid"] and row["paired"]["n"] == 20 and len(row["paired"]["ci95"]) == 2
    assert row["paired"]["strength"] == "interval" and row["paired"]["sample"] == "个 1 秒片段" and "录像" in row["paired"]["scope"]
    few = next(x for x in rep["sections"]["control"] if x["metric"] == "control.pinch_error_mm_mean")["paired"]
    assert (few["n"], few["sample"], few["strength"]) == (3, "次捏合", "descriptive"), "只有三次捏合：照样给数，标明是描述性的"
    assert me.compare(a["run_id"], c["run_id"], interventions=["retarget.config.optimizer"])["valid"]
    assert a["result"]["evidence_kind"] == "sim" and env.store.artifact(a["result"]["outputs"]["eval.evaluation"])["provenance"]["adapter"] == "cmd"

    out = a["result"]["outputs"]
    play = me.run({"nodes": [{"id": "play", "op": "ext.hand2sim.playback", "inputs": {
        "video": clip, "robot": robot, "episode": f"artifact:{out['pose.episode']}", "rollout": f"artifact:{out['eval.rollout']}",
        "other": f"artifact:{b['result']['outputs']['eval.rollout']}"}}]})
    assert play["result"]["status"] == "succeeded", play["result"].get("failure")
    video = play["result"]["outputs"]["play.video"]
    assert env.store.artifact(video)["media_type"].startswith("video/")
    told = call_tool(me, "artifact_describe", {"artifact_id": video}, redact_paths=False)["result"]["file"]
    assert Path(told).suffix in (".mp4", ".webm") and Path(told).stat().st_size > 10_000, "给人能直接打开的文件"
    assert call_tool(me, "artifact_describe", {"artifact_id": out["eval.evaluation"]})["result"].get("file") is None

    # 换一只手：同一段人手数据、同样的算法与评测，只换 robot
    other = call_tool(me, "asset_register", {"kind": "RobotModel", "path": str(write_hand(tmp_path, HUMAN_FINGERS)), "name": "toy-five"})["result"]
    robot = other["ref"]
    d = run("ext.hand2sim.mink-ik")
    assert d["result"]["outputs"]["pose.episode"] == a["result"]["outputs"]["pose.episode"], "人手数据没有重算"
    assert d["result"]["metrics"]["control.little_error_mm_mean"] > 0
    rep = me.compare(b["run_id"], d["run_id"], interventions=["retarget.inputs.robot", "eval.inputs.robot"])
    assert rep["valid"], rep["verdict"]
    out = lambda r, name: f"artifact:{r['result']['outputs'][name]}"  # noqa: E731
    play = me.run({"nodes": [{"id": "play", "op": "ext.hand2sim.playback", "inputs": {
        "video": clip, "episode": out(a, "pose.episode"), "robot": f"ref:{P.ROBOT}", "rollout": out(b, "eval.rollout"),
        "other": out(d, "eval.rollout"), "other_robot": robot}}]})
    assert play["result"]["status"] == "succeeded", play["result"].get("failure")
    assert me.artifact(play["result"]["outputs"]["play.video"])["sources"] == ["H", "V"]

    # 再换成左手：录像还是那只右手，左右镜像过来，分数和右手的一样
    left = write_hand(tmp_path, HUMAN_FINGERS, note(HUMAN_FINGERS, hand="left"), left=True)
    robot = call_tool(me, "asset_register", {"kind": "RobotModel", "path": str(left), "name": "toy-left"})["result"]["ref"]
    g = run("ext.hand2sim.mink-ik")
    for k in ("control.tip_error_mm_mean", "control.reference_error_mm_mean", "control.curl_error_deg_mean", "control.little_error_mm_mean"):
        assert g["result"]["metrics"][k] == pytest.approx(d["result"]["metrics"][k], rel=0.02), k
    assert run("ext.hand2sim.dex-retargeting")["result"]["metrics"]["control.tip_error_mm_mean"] > 0
    play = me.run({"nodes": [{"id": "play", "op": "ext.hand2sim.playback", "inputs": {
        "video": clip, "episode": out(a, "pose.episode"), "robot": robot, "rollout": out(g, "eval.rollout"),
        "other": out(d, "eval.rollout"), "other_robot": other["ref"]}}]})
    assert play["result"]["status"] == "succeeded", play["result"].get("failure")

    # 同一只手改由绳带动：参考不变，另报绳的拉力；绳的参数从哪来，报告里写明
    cables = {"source": "没有标定过", "joints": {f"{f}_{k}_j": {} for f in HUMAN_FINGERS for k in PARTS},
              "all": {"pulley": .006, "stiffness": 3e4, "damping": 30, "pretension": 20, "max_tension": 133, "efficiency": .8}}
    roped = write_hand(tmp_path, HUMAN_FINGERS, note(HUMAN_FINGERS, tendons=cables))
    robot = call_tool(me, "asset_register", {"kind": "RobotModel", "path": str(roped), "name": "toy-roped"})["result"]["ref"]
    h = run("ext.hand2sim.mink-ik")
    mh, md = h["result"]["metrics"], d["result"]["metrics"]
    assert mh["control.reference_error_mm_mean"] == md["control.reference_error_mm_mean"] and mh["control.tip_error_mm_mean"] != md["control.tip_error_mm_mean"]
    assert mh["control.cable_tension_n_mean"] > 20 and 0 <= mh["control.cable_slack_rate"] < .5 and "control.cable_slack_rate" not in md
    assert any("没有标定过" in n for n in env.store.read_json(h["result"]["outputs"]["eval.evaluation"])["notes"])
    robot = other["ref"]

    # 代理自己写的方法：登记进来，和已有的实现放在同一套评测下比
    mine = tmp_path / "mine"
    mine.mkdir()
    skill = (P.SKILLS / "write-an-algorithm/SKILL.md").read_text()
    (mine / "retarget.py").write_text(skill.split("```python\n")[1].split("```")[0])
    (mine / "manifest.json").write_text(skill.split("```json\n")[1].split("```")[0])
    register = lambda: call_tool(me, "asset_register", {"kind": "Algorithm", "path": str(mine), "name": "my-method"})  # noqa: E731
    got = register()["result"]
    assert got["ref"] == "research.test.my-method@0.1.0", "照着技能里的例子，不改一个字就能用"
    e = run(got["ref"])
    rep = me.compare(b["run_id"], e["run_id"], interventions=["retarget.op", "retarget.inputs.robot", "eval.inputs.robot"])
    assert rep["valid"] and e["result"]["metrics"]["control.tip_error_mm_mean"] > 0
    with open(mine / "retarget.py", "a") as f:
        f.write("# 改了一处\n")
    assert "升级版本号" in register()["error"]["message"], "改了代码要升版本，说得清楚"
