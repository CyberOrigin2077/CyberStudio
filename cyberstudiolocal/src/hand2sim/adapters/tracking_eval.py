"""仿真执行与评测：把参考轨迹交给 MuJoCo 里的机器人手执行，量指尖离人手有多远，以及为此付出的代价。

规矩（写死在这里，不给配置项；改了要升版本）：
- 手腕固定，参考插值到 50 Hz，作为模型自带的位置执行器的目标；仿真步长、增益、重力都用模型自己的。模型包写了绳的，由绳带动（tendon.py）。
- 人手与机器人手不是同一侧的，人手的动作先左右镜像过来。
- 指尖误差在手腕坐标系里比，机器人手先按两只手的长度比（手腕沿中指到指尖）折算回人手的大小，误差的单位是“人手尺度的毫米”。
  这个比例只看两只手，不看参考：早先按参考拟合一个比例，结果一只一直蜷着、整体小一号的手误差最低，并不像人手。
- 手指弯了多少另外比（curl）：指尖到了位，手指的样子不一定像。
- 哪只手都用同一套：总的误差、弯曲与捏合只算四指（拇指、食指、中指、无名指），所以四指的手与五指的手可以直接比；小指另外报。
- 人手的一次捏合，是拇指与一根手指的关键点近到 35 毫米以内、持续 0.3 秒以上：关键点在指头里面，捏紧时也隔着两三厘米；短的是手指路过、
  握拳的瞬间或估计在抖。一次只算一次，记在它中点所在的那一片；机器人捏得比人手的估计值还紧，不算错。
- 一段录像切成 1 秒一片，按片统计；前一半时间叫 dev（调参用），后一半叫 test（下结论用）。
"""
from __future__ import annotations

import hashlib
import json

import mujoco
import numpy as np

from .. import human
from ..hand import Hand, joint_values
from ..job import Job, fail

HZ, SEGMENT_S = 50, 1.0
PINCH_MM, PINCH_S = 35.0, 0.3
CONTACT_MM = 1.0              # 自己的部件互相穿进去超过这个深度，算自碰撞
SUCCESS_MM = 20.0             # 草拟的门槛，只用来把片段分成两类
COMMON = ("thumb", "index", "middle", "ring")
ENOUGH = 5                    # 少于这么多个样本，只算描述：说得清这几次怎么样，说不出一般怎么样


def at(t: np.ndarray, times: np.ndarray, values: np.ndarray) -> np.ndarray:
    flat = values.reshape(len(values), -1)
    return np.stack([np.interp(t, times, flat[:, j]) for j in range(flat.shape[1])], axis=1).reshape(len(t), *values.shape[1:])


def simulate(hand: Hand, target: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """逐步执行：返回每个控制步结束时的关节角、自碰撞的最大深度（米）、每股绳的拉力（牛；不是绳驱的就没有列）。"""
    m, d = hand.plant, mujoco.MjData(hand.plant)
    lo, hi = np.where(m.actuator_ctrllimited[:, None], m.actuator_ctrlrange, (-np.inf, np.inf)).T
    d.qpos[:] = target[0]
    d.ctrl[:] = hand.controls @ target[0]
    mujoco.mj_forward(m, d)
    steps = round(1 / HZ / m.opt.timestep)
    q, depth, pull = np.empty_like(target), np.zeros(len(target)), np.empty((len(target), len(hand.strands)))
    for k, row in enumerate(target):
        d.ctrl[:] = np.clip(hand.controls @ row, lo, hi)
        mujoco.mj_step(m, d, steps)
        q[k] = d.qpos
        depth[k] = max((-c.dist for c in d.contact[:d.ncon]), default=0.0)
        pull[k] = -d.actuator_force[hand.strands]
    return q, np.maximum(depth, 0.0), pull


def pinches(gap: np.ndarray, seen: np.ndarray) -> list[tuple[int, int, int]]:
    """人手捏了几次。gap 是拇指到各指的间距（毫米）；每次给出哪根手指、从第几步到第几步（不含）。"""
    out = []
    for j in range(gap.shape[1]):
        edge = np.diff(np.r_[0, ((gap[:, j] < PINCH_MM) & seen).astype(int), 0])
        out += [(j, a, b) for a, b in zip(np.flatnonzero(edge == 1), np.flatnonzero(edge == -1)) if b - a >= PINCH_S * HZ]
    return out


def main() -> None:
    job = Job()
    hand, ref, episode = Hand(job.path("robot")), job.json("reference"), job.json("episode")
    if ref["episode_id"] != episode["episode_id"]:
        fail(f"参考来自 {ref['episode_id']}，人手数据是 {episode['episode_id']}，不是同一段")
    th, points, valid = human.load(episode, hand.side)
    tr, q_ref = joint_values(hand, ref)
    t = np.arange(int(min(th[-1], tr[-1]) * HZ) + 1) / HZ
    target = at(t, tr, q_ref)
    seen = at(t, th, valid.astype(float)) > 0.999            # 前后两帧都检测到手才算数
    tips_h = at(t, th, human.fingertips(points, hand.fingers))
    common = [i for i, f in enumerate(hand.fingers) if f in COMMON]
    bending = [f for f in hand.curled if f in COMMON]
    q, depth, pull = simulate(hand, target)
    if not np.isfinite(q).all():
        fail("仿真发散了，没有结果")
    tips_r, tips_x = hand.fingertips(target), hand.fingertips(q)
    scale = hand.info["hand_length"] / human.length(points[valid])
    off = np.abs(hand.curl(q, bending) - at(t, th, human.curl(points, bending))).mean(axis=1) if bending else None
    err_r, err_x = (np.linalg.norm(x / scale - tips_h, axis=-1) * 1e3 for x in (tips_r, tips_x))
    gap_h, gap_x = (np.linalg.norm(x[:, common[1:]] - x[:, :1], axis=-1) * 1e3 for x in (tips_h, tips_x / scale))
    # 每次捏合：记在哪一片，这段时间里机器人的间距平均比人手多出多少
    pinched = [(int(t[(a + b) // 2] // SEGMENT_S), np.maximum(gap_x - gap_h, 0)[a:b, j].mean()) for j, a, b in pinches(gap_h, seen)]
    lo, hi = hand.model.jnt_range.T
    over = ((q_ref < lo - 1e-3) | (q_ref > hi + 1e-3)).any(axis=1)
    acc = np.sqrt((np.diff(q_ref, n=2, axis=0) ** 2).mean(axis=1)) / ref["dt"] ** 2

    split, episodes = job.config["split"], []
    for i in range(int(t[-1] // SEGMENT_S)):
        part = "dev" if (i + 0.5) * SEGMENT_S < t[-1] / 2 else "test"
        if split not in ("all", part):
            continue
        inside = (t >= i * SEGMENT_S) & (t < (i + 1) * SEGMENT_S)
        use, raw = inside & seen, (tr >= i * SEGMENT_S) & (tr < (i + 1) * SEGMENT_S)
        if use.sum() < inside.sum() / 2:
            continue                                         # 大半没检测到手，没有可比的
        apart = [x for k, x in pinched if k == i]
        m = {"tip_error_mm": err_x[use][:, common].mean(), "reference_error_mm": err_r[use][:, common].mean(),
             **{f"{f}_error_mm": err_x[use][:, j].mean() for j, f in enumerate(hand.fingers)},
             "curl_error_deg": None if off is None else off[use].mean(),
             "tracking_error_deg": np.degrees(np.sqrt(((q - target)[use] ** 2).mean())),
             "pinch_error_mm": np.mean(apart) if apart else None,
             "jitter": acc[raw[2:]].mean(), "self_collision": (depth[inside] * 1e3 > CONTACT_MM).mean(),
             "limit_violation": over[raw].mean(),
             **({"cable_tension_n": pull[inside].max(), "cable_slack": (pull[inside] <= 0).mean()} if pull.size else {})}
        m = {k: None if v is None else round(float(v), 4) for k, v in m.items()}
        good = m["tip_error_mm"] <= SUCCESS_MM
        episodes.append({"pair_key": f"seg{i:03d}", "seed": 0, "episode": i, "result": "success" if good else "failure",
                         "terminal_reason": f"{part}；平均误差{'不' if good else ''}超过 {SUCCESS_MM:g} 毫米", "metrics": m})
    if not episodes:
        fail("没有一片可以评测：录像太短，或者大半没检测到手")

    def mean(name):
        v = [e["metrics"][name] for e in episodes if e["metrics"][name] is not None]
        return float(np.mean(v)) if v else None
    metrics = {"tip_error_mm_mean": mean("tip_error_mm"), "reference_error_mm_mean": mean("reference_error_mm"),
               "curl_error_deg_mean": mean("curl_error_deg"), **{f"{f}_error_mm_mean": mean(f"{f}_error_mm") for f in hand.fingers},
               "tracking_error_deg_mean": mean("tracking_error_deg"), "pinch_error_mm_mean": mean("pinch_error_mm"),
               "jitter_mean": mean("jitter"), "self_collision_rate": mean("self_collision"),
               "limit_violation_rate": mean("limit_violation"),
               **({"cable_tension_n_mean": mean("cable_tension_n"), "cable_slack_rate": mean("cable_slack")} if pull.size else {})}
    passed = sum(e["result"] == "success" for e in episodes)
    n_pinches = sum(k in {e["episode"] for e in episodes} for k, _ in pinched)
    protocol = {"hz": HZ, "segment_s": SEGMENT_S, "split": split,
                "episode": job.inputs["episode"]["sha256"], "pinch_mm": PINCH_MM, "pinch_s": PINCH_S, "contact_mm": CONTACT_MM,
                "success_mm": SUCCESS_MM, "scale": "hand_length", "mujoco": mujoco.__version__}
    own = human.side_of(episode, hand.side)
    mirrored = [f"人手是{human.NAMES[own]}，机器人是{human.NAMES[hand.side]}：人手的动作左右镜像过来再比"] if own != hand.side else []
    cables = [f"{len(hand.cables['joints'])} 个关节由绳带动，电机按目标角度收放绳（开环）。绳的参数：{hand.cables['source']}"] if hand.cables else []
    report = {
        "schema_version": "EvaluationReport.v1", "task_id": "hand-tracking", "task_version": 1,
        "task_status": "draft", "task_digest": hashlib.sha256(json.dumps(protocol, sort_keys=True).encode()).hexdigest(),
        "domain": "sim", "split": split, "target": "", "controller": ref["producer"], "twin": hand.info["robot"],
        "evidence_kind": "sim", "n_valid": len(episodes), "n_success": passed, "success_rate": passed / len(episodes),
        "metrics": {k: v for k, v in metrics.items() if v is not None}, "episodes": episodes,
        "statistics": {"sample": "个 1 秒片段", "independent": False, "enough": ENOUGH, "scope": "这一段录像，MuJoCo 仿真",
                       "by_metric": {"pinch_error_mm": {"sample": "次捏合"}}},
        "notes": [*mirrored, *cables, f"这只手有 {len(hand.fingers)} 根手指；总的误差只算 {len(common)} 根共有的",
                  f"指尖误差是人手尺度的毫米：机器人手先按两只手的长度比 {scale:.3f} 折算回人手大小",
                  "人手的关键点是模型从单目视频估计的，没有真值；误差比的是“像不像估计出来的人手”",
                  f"成功率的门槛（平均 {SUCCESS_MM:g} 毫米）是草拟的，没有依据，比较请看误差本身",
                  "各片来自同一段录像，互相不独立：区间说明的是这段录像里的波动，不能推广到别的录像",
                  f"评的这些片里，人手一共捏合 {n_pinches} 次",
                  "执行器的增益与摩擦用模型自带的，没有按真手辨识过"]}
    rollout = {"schema_version": "TrackingRollout.v1", "robot": hand.info["robot"], "producer": ref["producer"],
               "labels": ref.get("quality_labels") or {}, "hz": HZ, "scale": round(scale, 5), "joints": hand.joints, "fingers": hand.fingers,
               "t": np.round(t, 3).tolist(), "seen": seen.astype(int).tolist(), "target": np.round(target, 4).tolist(),
               "q": np.round(q, 4).tolist(), "tip_error_mm": np.round(err_x[:, common].mean(axis=1), 2).tolist(),
               "human_tips": np.round(tips_h, 5).tolist(), "robot_tips": np.round(tips_x, 5).tolist()}
    job.put("evaluation", "EvaluationReport", "evaluation.json", report,
            summary={"robot": hand.info["robot"], "controller": ref["producer"], "split": split, "n_valid": len(episodes), "success_rate": report["success_rate"],
                     "task_status": "draft", "tip_error_mm": round(metrics["tip_error_mm_mean"], 2)})
    job.put("rollout", "TrackingRollout", "rollout.json", rollout, summary={"robot": hand.info["robot"], "producer": ref["producer"], "seconds": round(float(t[-1]), 2)})
    for k, v in metrics.items():
        if v is not None:
            job.metric(f"control.{k}", v, "mm" if "_mm_" in k else "deg" if "_deg_" in k else "N" if "_n_" in k else "rad/s^2" if k == "jitter_mean" else "")
    job.metric("control.n_segments", len(episodes))
    job.metric("control.n_pinches", n_pinches)
    job.metric("control.hand_scale", scale)
    job.log(f"{len(episodes)} 片：仿真里的指尖误差 {metrics['tip_error_mm_mean']:.1f} 毫米，其中重定向本身 "
            f"{metrics['reference_error_mm_mean']:.1f} 毫米")
    job.finish()


if __name__ == "__main__":
    main()
