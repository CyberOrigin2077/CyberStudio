"""RS-1 等价判定（scripts/rs1_equiv.py judge）的反例：错的、缺的、没判完的，都不能判成等价。

用合成的小产物包，不要上游环境；策略输出与 E2 换成假的。真的评测与真的扰动由 scripts/rs1_equiv.py 在有上游环境的机器上跑。"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
from pathlib import Path

import mujoco
import numpy as np
import pytest

from sim2sim import baseline as BL
from sim2sim.bundle import Bundle, BundleWriter, sha256_file

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("rs1_equiv", REPO / "scripts" / "rs1_equiv.py")
EQ = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(EQ)

N, T = 64, 40
PROFILE = {"timing": {"control_dt": 0.02, "control_hz": 50, "max_episode_steps": 3000},
           "robot": {"qpos_adr": [0, 1]}, "object": {"qpos_adr": 2},
           "controller": {"action_scale": 0.5, "ema_alpha": 0.3, "warmup_steps": 20}}
OUT = np.linspace(-1, 1, 60, dtype=np.float32).reshape(20, 3)         # 冻结的策略输出（假的）


def _episode(i: int, goals: np.ndarray) -> tuple[dict, dict]:
    rng = np.random.default_rng(i)
    q = np.zeros((T + 1, 9))
    q[:, :2] = np.cumsum(rng.uniform(-0.01, 0.01, (T + 1, 2)), axis=0)
    q[:, 5] = 1.0                                                     # 物体的姿态：单位四元数
    cmd = np.zeros((T + 1, 8), dtype=np.int32)
    cmd[10, 5], cmd[10:, 2] = 1, 1                                    # 第 10 步达成首目标，第 12 步换目标
    goal = np.where(np.arange(T + 1)[:, None] < 12, goals[i][0], goals[i][1])
    return ({"qpos": q, "qvel": np.zeros((T + 1, 8)), "cmd": cmd, "goal": goal},
            {"episode": i, "steps": T, "end_reason": "drop" if i % 2 else "timeout", "goal_wraps": 0})


@pytest.fixture(scope="module")
def frozen(tmp_path_factory):
    """基线：Source 产物包、策略导出包、参考评测，以及冻结出来的基线文件。"""
    root = tmp_path_factory.mktemp("rs1") / "runs"
    goals = np.random.default_rng(0).normal(size=(N, 4, 4))
    src = BundleWriter(root, experiment="SRC", title="", question="", config={}, lineage={})
    (src.dir / "model.mjb").write_bytes(b"model")
    src.put_json("profile.json", PROFILE)
    np.savez(src.dir / "goals.npz", goals=goals)
    src.add_arm("source")
    exp = BundleWriter(root, experiment="EXP", title="", question="", config={}, lineage={})
    for n in ("policy.onnx", "policy_numpy.npz"):
        (exp.dir / n).write_bytes(n.encode())
    files = [src.dir / "model.mjb", src.dir / "profile.json", src.dir / "goals.npz", exp.dir / "policy.onnx"]
    ref = BundleWriter(root, experiment="REF", title="", question="", config={"max_steps": None, "limit": None},
                       lineage={"inputs_sha256": {p.name: sha256_file(p) for p in files}})
    ref.put_json("profile.json", PROFILE)
    ref.add_arm("deploy", env="deploy", backend=f"mujoco {mujoco.__version__} (CPU, float64)", policy="onnx", perturb=None,
                obs_delay=0, act_delay=0, controller={"candidate_id": "baseline", "params": {}, "sha256": None})
    for i in range(N):
        arr, meta = _episode(i, goals)
        ref.add_episode("deploy", i, arr, meta)
        src.add_episode("source", i, {"qpos": arr["qpos"]}, meta)
    src, exp, ref = Bundle(src.finish()), Bundle(exp.finish()), Bundle(ref.finish())
    doc = BL.freeze(baseline_id="toy", source=src, deploy=ref, export=exp)
    record = root.parent / "calibration.json"
    record.write_text(json.dumps({"reference": {"e1_outputs_sha256": hashlib.sha256(OUT.tobytes()).hexdigest()}}))
    np.savez(root.parent / "e1.npz", outputs=OUT)
    return {"doc": doc, "src": src, "exp": exp, "ref": ref, "record": record, "e1": root.parent / "e1.npz"}


class Case:
    """一份待判的评测：从参考评测抄一份，改几处，再判。"""

    def __init__(self, frozen, root: Path):
        self.f, self.dir = frozen, root / "new"
        shutil.copytree(frozen["ref"].dir, self.dir)

    def manifest(self, fn) -> "Case":
        p = self.dir / "manifest.json"
        m = json.loads(p.read_text())
        fn(m)
        p.write_text(json.dumps(m))
        return self

    def episode(self, i: int, fn) -> "Case":
        rel = f"episodes/deploy/ep_{i:05d}.npz"
        with np.load(self.dir / rel) as z:
            arr = {k: z[k] for k in z.files}
        out = fn(arr) or arr
        np.savez_compressed(self.dir / rel, **out)
        return self.manifest(lambda m: m["files"].update({rel: {"sha256": sha256_file(self.dir / rel), "bytes": 0}}))

    def judge(self, *, out=OUT, kin=0.0, e1_ref="frozen") -> dict:
        ref = self.f["e1"] if e1_ref == "frozen" else e1_ref
        return EQ.judge(self.f["doc"], self.f["src"], self.f["exp"], self.f["ref"], Bundle(self.dir),
                        outputs=lambda: out, kinematics=lambda: {"max": kin}, e1_ref=ref)


@pytest.fixture()
def case(frozen, tmp_path, monkeypatch):
    monkeypatch.setattr(EQ, "CALIBRATION", frozen["record"])
    return Case(frozen, tmp_path)


def _state(res, layer):
    return res["layers"][layer]["state"]


def _rejected(res, layer, word, code=1):
    """判成 code（1 不等价，4 没判完），layer 那一层没有过，理由里有 word。"""
    assert res["code"] == code and res["verdict"] != "等价", res
    assert _state(res, layer) == (EQ.FAIL if code == 1 else EQ.OPEN), res
    assert word in json.dumps(res["layers"][layer]["detail"], ensure_ascii=False), res["layers"][layer]


def test_the_same_evaluation_is_equivalent(case, capsys):
    res = case.judge()
    assert res["code"] == 0 and {x["state"] for x in res["layers"].values()} == {EQ.PASS}, res
    EQ.show(res)
    assert "✓ 等价" in capsys.readouterr().out


# ------------------------------------------------------------------ E0：新评测实际用的模型、策略、配置、目标序列
@pytest.mark.parametrize("name", ["model.mjb", "profile.json", "policy.onnx", "goals.npz"])
def test_another_input_file_is_rejected(case, name):
    case.manifest(lambda m: m["lineage"]["inputs_sha256"].update({name: "0" * 64}))
    _rejected(case.judge(), "E0", name)


def test_another_policy_format_is_rejected(case):
    def numpy_policy(m):
        used = m["lineage"]["inputs_sha256"]
        used["policy_numpy.npz"] = used.pop("policy.onnx")
    _rejected(case.manifest(numpy_policy).judge(), "E0", "policy.onnx")


def test_a_bundle_that_does_not_say_what_it_used_is_left_open(case):
    """早先的评测没有这些记录：不能当作“用的就是基线”。"""
    case.manifest(lambda m: m["arms"][0].pop("controller"))
    _rejected(case.judge(), "E0", "没有记录用的控制器", code=4)
    case.manifest(lambda m: m["lineage"].pop("inputs_sha256"))
    _rejected(case.judge(), "E0", "没有记录实际用到的文件", code=4)


def test_the_evaluation_records_the_files_it_actually_read(frozen, tmp_path):
    """Source 产物包的清单还写着原来的摘要，里面的模型文件却换过：记下来的是真正读的那一份。"""
    from sim2sim.experiments.__main__ import _used_inputs
    shutil.copytree(frozen["src"].dir, tmp_path / "src")
    (tmp_path / "src/model.mjb").write_bytes(b"swapped")
    used = _used_inputs(Bundle(tmp_path / "src"), frozen["exp"].dir / "policy.onnx")
    assert used["model.mjb"] == hashlib.sha256(b"swapped").hexdigest() != frozen["doc"]["model"]["mjb_sha256"]
    assert used["policy.onnx"] == frozen["doc"]["policy"]["onnx_sha256"] and set(used) == {
        "model.mjb", "profile.json", "goals.npz", "policy.onnx"}


@pytest.mark.parametrize("change, word", [
    ({"perturb": {"friction": 0.92}}, "名义条件"), ({"obs_delay": 1}, "名义条件"), ({"act_delay": 1}, "名义条件"),
    ({"policy": "numpy"}, "ONNX"), ({"env": "source"}, "部署侧"),
    ({"controller": {"candidate_id": "cand-1", "params": {"ema_alpha": 0.33}}}, "控制器"),
])
def test_another_configuration_is_rejected(case, change, word):
    _rejected(case.manifest(lambda m: m["arms"][0].update(change)).judge(), "E0", word)


def test_another_step_limit_two_arms_or_a_failed_run_is_rejected(case):
    case.manifest(lambda m: m["config"].update(max_steps=100))
    _rejected(case.judge(), "E0", "步数上限")
    case.manifest(lambda m: (m["config"].update(max_steps=None), m["arms"].append(dict(m["arms"][0], arm="other"))))
    _rejected(case.judge(), "E0", "2 组")
    case.manifest(lambda m: (m["arms"].pop(), m.update(status="failed")))
    _rejected(case.judge(), "E0", "没有成功结束")


def test_another_goal_sequence_is_rejected_even_if_the_record_claims_the_same(case):
    """声称用的是同一份目标序列，轨迹里却不是：看轨迹。"""
    def swap(arr):
        arr["goal"][20:] = arr["goal"][0]
    _rejected(case.episode(5, swap).judge(), "E0", "第 5 回合的目标序列")


def test_another_initial_state_is_rejected(case):
    def nudge(arr):
        arr["qpos"][0, 3] += 1e-6
    _rejected(case.episode(7, nudge).judge(), "E0", "第 7 回合的初态")


def test_a_profile_or_file_changed_afterwards_is_rejected(case):
    (case.dir / "profile.json").write_text(json.dumps(PROFILE | {"extra": 1}))
    res = case.judge()
    _rejected(res, "E0", "摘要不符 profile.json")
    assert "环境画像" in json.dumps(res["layers"]["E0"]["detail"], ensure_ascii=False)


# ------------------------------------------------------------------ 回合要齐：64 个、编号对得上、不重复、不缺
def test_missing_episode_leaves_it_open(case):
    case.manifest(lambda m: m["episodes"].pop(17))
    res = case.judge()
    for layer in ("E0", "E3", "E4"):
        _rejected(res, layer, "缺回合 [17]", code=4)


def test_duplicate_episode_leaves_it_open(case):
    """总数仍是 64：第 3 回合顶着第 4 回合的位置出现两次。只看个数或靠 zip 都发现不了。"""
    case.manifest(lambda m: m["episodes"].__setitem__(4, dict(m["episodes"][3])))
    res = case.judge()
    _rejected(res, "E3", "重复的回合 [3]", code=4)
    _rejected(res, "E4", "缺回合 [4]", code=4)


def test_extra_episode_leaves_it_open(case):
    case.manifest(lambda m: m["episodes"].append(dict(m["episodes"][0], episode=64)))
    _rejected(case.judge(), "E3", "多出的回合 [64]", code=4)


def test_unreadable_or_truncated_episode_leaves_it_open(case):
    def cut(arr):
        return {k: v[:20] for k, v in arr.items()}
    _rejected(case.episode(9, cut).judge(), "E3", "第 9 回合的记录长度", code=4)
    (case.dir / "episodes/deploy/ep_00010.npz").write_bytes(b"not a zip")
    case.manifest(lambda m: m["files"].update({"episodes/deploy/ep_00010.npz": {
        "sha256": sha256_file(case.dir / "episodes/deploy/ep_00010.npz"), "bytes": 0}}))
    _rejected(case.judge(), "E4", "第 10 回合读不出来", code=4)


def test_order_does_not_matter_but_identity_does(case):
    case.manifest(lambda m: m["episodes"].reverse())
    assert case.judge()["code"] == 0, "按编号配对，次序无关"

    def relabel(m):                                   # 两个回合的编号对调：个数、编号集合都对，内容对不上
        a, b = m["episodes"][0], m["episodes"][1]
        a["episode"], b["episode"] = b["episode"], a["episode"]
    _rejected(case.manifest(relabel).judge(), "E0", "目标序列")


def test_pairing_refuses_uneven_sides():
    a = [{"episode": i} for i in range(3)]
    with pytest.raises(ValueError):
        EQ.pair(a, a[:2])
    with pytest.raises(ValueError):
        EQ.pair(a[:2] + a[:1], a)
    with pytest.raises(ValueError):
        EQ.pair(a[:2] + a[:1], a[:2] + a[:1])


def test_e3_and_e4_pair_by_episode_themselves(frozen):
    """不靠调用方先排好、补齐：次序打乱结果一样，少一个就报错。"""
    ref, bad = EQ.load_episodes(frozen["ref"], "deploy", list(range(N)))
    assert not bad
    assert EQ.e3(ref[::-1], ref, [0, 1])["max30"] == 0.0 and EQ.e4(ref[::-1], ref, PROFILE)["identical"] == N
    for f in (lambda: EQ.e3(ref[:-1], ref, [0, 1]), lambda: EQ.e4(ref[:-1], ref, PROFILE)):
        with pytest.raises(ValueError):
            f()


def test_bad_reference_leaves_everything_open(case, frozen, tmp_path):
    """本机用来比的基线产物包被换过：什么都不判。"""
    shutil.copytree(frozen["ref"].dir, tmp_path / "ref")
    p = tmp_path / "ref/episodes/deploy/ep_00000.npz"
    with np.load(p) as z:
        arr = {k: z[k] for k in z.files}
    arr["qpos"][5, 0] += 1e-9
    np.savez_compressed(p, **arr)
    res = EQ.judge(frozen["doc"], frozen["src"], frozen["exp"], Bundle(tmp_path / "ref"), Bundle(case.dir),
                   outputs=lambda: OUT, kinematics=lambda: {"max": 0.0}, e1_ref=frozen["e1"])
    assert res["code"] == 4 and {x["state"] for x in res["layers"].values()} == {EQ.OPEN}


# ------------------------------------------------------------------ E1：没有参考就是没判完
def test_without_the_e1_reference_it_is_open_and_never_says_equivalent(case, capsys):
    res = case.judge(e1_ref=None)
    _rejected(res, "E1", "没有参考输出", code=4)
    assert res["pending"] == ["E1"]
    EQ.show(res)
    out = capsys.readouterr().out
    assert "没判完" in out and "✓" not in out


def test_a_reference_frozen_somewhere_else_does_not_count(case, tmp_path):
    """在新环境里重新冻结一份再比，等于自己和自己比：摘要和校准记录对不上，不算数。"""
    mine = OUT + 1e-3
    np.savez(tmp_path / "mine.npz", outputs=mine)
    _rejected(case.judge(out=mine, e1_ref=tmp_path / "mine.npz"), "E1", "不是校准记录里", code=4)
    np.savez(tmp_path / "short.npz", outputs=OUT[:5])
    _rejected(case.judge(e1_ref=tmp_path / "short.npz"), "E1", "不是校准记录里", code=4)
    (tmp_path / "bad.npz").write_bytes(b"?")
    _rejected(case.judge(e1_ref=tmp_path / "bad.npz"), "E1", "读不出来", code=4)


@pytest.mark.parametrize("eps", [2e-5, np.nan])
def test_different_policy_outputs_are_rejected(case, eps):
    out = OUT.astype(np.float64).copy()
    out[3, 1] += eps
    _rejected(case.judge(out=out), "E1", "max")


@pytest.mark.parametrize("key, value", [("python", "0.0.0"), ("platform", "别的系统")])
def test_layers_that_need_the_other_environment_are_open_here(case, key, value):
    """E1、E2 要在跑评测的环境里算；在别的环境里判，算出来的是这里的数。"""
    res = case.manifest(lambda m: m["host"].update({key: value})).judge()
    _rejected(res, "E1", "环境里判", code=4)
    _rejected(res, "E2", "环境里判", code=4)
    case.manifest(lambda m: m["arms"][0].update(backend="mujoco 0.0.1 (CPU, float64)"))
    _rejected(case.judge(), "E2", "0.0.1", code=4)


# ------------------------------------------------------------------ E2、E3、E4
@pytest.mark.parametrize("kin", [3e-6, float("inf"), float("nan")])
def test_different_kinematics_are_rejected(case, kin):
    _rejected(case.judge(kin=kin), "E2", "max")


def test_a_small_shift_everywhere_is_rejected(case):
    for i in range(N):
        case.episode(i, lambda arr: arr["qpos"].__setitem__((slice(1, None), 0), arr["qpos"][1:, 0] + 1e-4))
    res = case.judge()
    _rejected(res, "E3", "median30")
    assert _state(res, "E4") == EQ.PASS, "E4 认不出这么小的改动，靠 E3"


@pytest.mark.parametrize("value", [0.5, np.nan])
def test_more_than_four_episodes_off_is_rejected(case, value):
    for i in range(4):
        case.episode(i, lambda arr: arr["qpos"].__setitem__((25, 1), value))
    assert _state(case.judge(), "E3") == EQ.PASS, "四个以内允许（接触时刻错开）"
    case.episode(4, lambda arr: arr["qpos"].__setitem__((25, 1), value))
    _rejected(case.judge(), "E3", "n_large30")


def test_episodes_that_stop_early_count_as_off(case):
    """前 5 步一模一样、然后就结束的回合，不能因为“能比的部分都一致”就算一致。"""
    def stop(arr):
        return {k: v[:6] for k, v in arr.items()}
    for i in range(5):
        case.episode(i, stop)
    case.manifest(lambda m: [r.update(steps=5) for r in m["episodes"][:5]])
    _rejected(case.judge(), "E3", "n_large30")


def test_an_unstable_ending_is_rejected(case):
    case.manifest(lambda m: m["episodes"][0].update(end_reason="unstable"))
    _rejected(case.judge(), "E4", "unstable")


def test_a_shifted_distribution_is_rejected(case):
    for i in range(10):                               # 十个回合没有达成首目标
        case.episode(i, lambda arr: arr["cmd"].__setitem__((slice(None), [2, 5]), 0))
    _rejected(case.judge(), "E4", "first_goal_n")


def test_one_layer_not_judged_is_never_equivalent():
    ok = {k: {"state": EQ.PASS, "detail": ""} for k in EQ.LAYERS}
    assert EQ.conclude(ok)["code"] == 0
    for k in EQ.LAYERS:
        assert EQ.conclude({n: x for n, x in ok.items() if n != k})["code"] == 4, "漏掉一层不算过"
        assert EQ.conclude(ok | {k: {"state": EQ.OPEN, "detail": ""}})["code"] == 4
        assert EQ.conclude(ok | {k: {"state": EQ.FAIL, "detail": ""}})["code"] == 1
