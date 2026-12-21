"""Build the local F501 archive view from the two releases, without importing their code.

Only selected scalar observations and reduced plot series leave this module.
No model deserialization, simulator, media export, dialogue or raw camera frames.
"""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np

_W = "current/runs/wbrl/"


def _alignment(training, research):
    robot = training / "Studio_F501/reference"
    with (research / "ego/timestamps.csv").open(encoding="utf8", newline="") as f:
        mid = {int(r["video_frame_0based"]): int(r["mid_exposure_ns"]) for r in csv.DictReader(f)}
    with np.load(robot / "sequence.npz", allow_pickle=False) as ref:
        frames, timestamps = ref["frame"], ref["timestamp_ns"]
        names = ref["object_names"].tolist()
        cols = [names.index(n) for n in ("igniter", "chair0")]
        delta = ref["T_world_object"][:, :, :3, 3][:, cols] - ref["T_task_object"][:, :, :3, 3][:, cols]
    offset = 129  # Research/README.md. Validate each timestamp independently below.
    matched = sum(mid.get(int(i) + offset) == int(t) for i, t in zip(frames, timestamps))
    with np.load(robot / "robot_seed.npz", allow_pickle=False) as seed:
        if not np.array_equal(seed["frame"], frames):
            raise ValueError("种子与参考帧不一致")
        q = seed["apollo_qpos"]
    f = training / "F501"
    with np.load(f / "source/ref.npz", allow_pickle=False) as src:
        rows = frames - int(src["start"])
        aligned = np.array_equal(src["timestamp_ns"][rows], timestamps)
    with np.load(f / "current/inputs/result.npz", allow_pickle=False) as result:
        seed_match = np.array_equal(q, result["q"][rows])
    initial = np.load(f / "retarget/apollo_raw.npy", allow_pickle=False)[rows]
    # Root translation and quaternion are not joint angles. Only compare the 74 scalar joints.
    rms = np.rad2deg(np.sqrt(np.mean((initial[:, 7:] - q[:, 7:]) ** 2, axis=1)))
    dist = np.linalg.norm(delta, axis=2) * 1000
    visible = (frames >= 210) & (frames <= 1380)
    if not np.array_equal(frames[visible], np.arange(210, 1381)):
        raise ValueError("对照视频需要完整的 F210–1380")
    return dict(evidence="human", source="F501/retarget/apollo_raw.npy · F501/current/inputs/result.npz · "
                "Studio_F501/reference/{robot_seed,sequence}.npz · ego/timestamps.csv",
                clock_matches=matched, samples=len(frames), frame_offset=offset, source_clock_matches=aligned,
                seed_matches_result=seed_match, first_frame=210, last_frame=1380, video_fps=30.106,
                video_frames=int(visible.sum()), mean_joint_rms_deg=float(rms[visible].mean()),
                max_igniter_delta_mm=float(dist[:, 0].max()), max_chair_delta_mm=float(dist[:, 1].max()),
                curve_columns=["joint_rms_deg", "igniter_delta_mm", "chair_delta_mm"],
                curve=np.column_stack((rms, dist))[visible].round(4).tolist())


def _run(w: Path, z: ZipFile, ident: str, label: str, checkpoint: int):
    # The base run is in the research delta. v17's evaluation splits JSON and arrays across releases.
    root = "runs/" + ident + "/"

    def read(path):
        local = w / root / path
        return local.read_bytes() if local.is_file() else z.read(_W + root + path)

    log = []
    for line in read("log.jsonl").splitlines():
        row = json.loads(line)
        log.append([int(row["iteration"]), round(row["ep_return"], 5), round(row["holdout/wm_loss"], 5),
                    round(row["ep_len"], 4)])
    stem = f"eval_{checkpoint}/eval."
    summary = json.loads(read(stem + "json"))
    with np.load(io.BytesIO(read(stem + "npz")), allow_pickle=False) as ev:
        q, c, h = ev["qpos"], ev["contacts"] > .5, ev["h"]
        frames, success = ev["frames"], ev["success"]
    ref_name = "wbsm/t2a_ref_v15.npz" if ident == "t2a_wm_v17" else "analysis_press/thumb_down/candidate.npz"
    with np.load(w / ref_name, allow_pickle=False) as ref:
        if not np.array_equal(ref["frames"][1:], frames):
            raise ValueError(f"{ident} 与参考时钟不匹配")
        trigger = ref["phase"][1:] == "trigger"
    n, steps = h.shape
    term = np.array(summary["first_termination"])[:, None]
    if n != summary["n"] or steps + 1 != summary["T"] or len(term) != n:
        raise ValueError(f"{ident} 与归档评测形状不匹配")
    before = (term < 0) | (np.arange(steps) < term)
    finite = np.isfinite(q).all(2) & np.isfinite(h)
    valid = before & np.logical_and.accumulate(finite, axis=1)
    lifted = (h > .02) & ~c[:, :, 7]
    off_table = valid & (h > .1) & ~c[:, :, 7] & ~c[:, :, 11]
    held = off_table & (c[:, :, :5].sum(2) >= 3)
    wrap = off_table & c[:, :, 0] & (c[:, :, 2:5].sum(2) >= 2)
    # W/analysis_press/ignition/{check,ignition}.py. A spark is a new press, not each held sample.
    travel = q[:, :, 88].astype(float)
    spark = np.zeros_like(valid)
    on = np.zeros(n, bool)
    for i in range(steps):
        spark[:, i] = ~on & (travel[:, i] >= .004)
        on = (on | spark[:, i]) & ~(travel[:, i] <= .0015)
    fire = held & spark & (travel <= .005001) & c[:, :, 6] & trigger
    lengths = valid.sum(1)

    def episodes(mask):
        return int(mask.any(1).sum())

    return dict(id=ident, name=label, checkpoint=checkpoint, reference=ref_name, n=n, steps=steps,
                frame_end=float(frames[-1]), success=int(success.sum()), completed=int(valid[:, -1].sum()),
                median_valid_steps=float(np.median(lengths)), valid_lengths=lengths.tolist(),
                held=episodes(held), wrap=episodes(wrap), fire=episodes(fire), index=episodes(valid & c[:, :, 6]),
                trigger_phase=episodes(valid & trigger), lift_all=episodes(lifted), lift_valid=episodes(lifted & valid),
                lift_steps_all=int(lifted.sum()), lift_steps_valid=int((lifted & valid).sum()),
                invalid_before=episodes(before & ~finite), invalid_after=episodes(~before & ~finite),
                log=log, source=f"{root}log.jsonl · {root}eval_{checkpoint}/eval.npz + eval.json")


def _flow(training, w):
    with np.load(training / "Flow15/flow15_check.npz", allow_pickle=False) as flow:
        q, f, lit, wicks = flow["q"], flow["f"], flow["lit"], flow["w"]
        commands = flow["u"]
        burn = flow["burn"]
    with np.load(training / "Flow15/flow15.npz", allow_pickle=False) as plan:
        commands_match = np.array_equal(plan["u"], commands)
    with np.load(w / "candle_reward/targets.npz", allow_pickle=False) as target:
        local, goals = target["tip"], target["wicks"]
    # Rotate the nozzle offset by each stored wxyz orientation.
    quat = q[:, 84:88] / np.linalg.norm(q[:, 84:88], axis=1)[:, None]
    v = 2 * np.cross(quat[:, 1:], local)
    tip = q[:, 81:84] + local + quat[:, :1] * v + np.cross(quat[:, 1:], v)
    studio_mm = 1000 * np.linalg.norm(tip[:, None] - goals, axis=2)
    runtime_mm = 1000 * np.linalg.norm(tip[:, None] - wicks, axis=2)
    stroke = q[:, 88] * 1000
    fingers = f[:, 2:5] > .01
    grip = (f[:, 0] > .01) & (fingers.sum(1) >= 2)
    valid = grip & (stroke > 4) & (f[:, 5] > .01) & (f[:, 9] < .01) & (q[:, 83] > 1.2815)
    target_hit = (studio_mm <= 50) & valid[:, None]
    both = target_hit & (runtime_mm <= 50)
    if not both.any(0).all() or not (stroke > 4).any():
        raise ValueError("Flow15 归档缺少预期点亮事件")
    hits = []
    for col, number in enumerate([3, 2, 1]):
        i = int(both[:, col].argmax())
        hits.append(dict(wick=number, time_s=(i + 1) / 500, studio_s=(int(target_hit[:, col].argmax()) + 1) / 500,
                         distance_mm=float(runtime_mm[i, col]), index_N=float(f[i, 5]), stroke_mm=float(stroke[i]),
                         valid_ms=int(both[:, col].sum()) * 2))
    k = int(np.argmax(stroke > 4))
    details = dict(evidence="sim", source="Flow15/flow15.npz · Flow15/flow15_check.npz · candle_reward/targets.npz",
                   steps=len(q), dt_ms=2, commands=len(commands), commands_match=commands_match, seconds=len(q) / 500,
                   events_match=np.array_equal(burn, target_hit) and np.array_equal(lit, np.logical_or.accumulate(both)),
                   press_s=(k + 1) / 500, stroke_max_mm=float(stroke.max()), hold_min_mm=float(stroke[k:].min()),
                   grip_samples=len(q) - 4860, grip_count=int(grip[4860:].sum()),
                   four_count=int((grip & fingers.all(1))[4860:].sum()), hits=hits,
                   curve_columns=["time_s", "stroke_mm", "index_N"],
                   curve=np.column_stack(((np.arange(0, len(q), 20) + 1) / 500, stroke[::20], f[::20, 5])).round(5).tolist())
    return details, q, commands


def _chair(w, flow_q, flow_u):
    folder = w / "return_chair"
    with np.load(folder / "verified.npz", allow_pickle=False) as segment:
        q, vel = segment["q"], segment["v"]
        prefix = np.array_equal(flow_q, q[:len(flow_q)]) and np.array_equal(flow_u, segment["u"][:len(flow_u)])
    with np.load(folder / "soft2400.npz", allow_pickle=False) as chair:
        pose, loads = chair["qpos"], chair["loads"]
        handoff = np.array_equal(pose[0, :81], q[-1, :81]) and np.array_equal(chair["vinit"][:80], vel[:80])
    if len(loads) != 14720 or (len(pose) - 1) * 20 != len(loads):
        raise ValueError("soft2400 接触与姿态时钟不一致")
    audit = json.loads((folder / "soft2400_audit.json").read_text())
    start = len(q) / 500
    core = loads[6000:11120, :2]
    position = pose[:, -7:-4]
    travel = np.linalg.norm(position - position[0], axis=1) * 1000
    # Pose is recorded at 50 Hz. Force columns are 20 ms means only in the plot.
    avg = loads[:, :2].reshape(-1, 20, 2).mean(1)
    return dict(evidence="sim", source="return_chair/{verified,soft2400}.npz · return_chair/soft2400_audit.json",
                video_start_s=20.4, switch_s=start, total_s=start + len(loads) / 1000, prefix_match=prefix,
                handoff_match=handoff, steps=len(loads), core_start_s=start + 6, core_end_s=start + 11.12,
                core_samples=len(core), both_count=int((core > 1).all(1).sum()), nonhand_peak_N=float(loads[:, 2].max()),
                last_second_peak_N=float(loads[-1000:, :2].max()), shift_mm=float(travel[-1]),
                max_rise_mm=float(1000 * (position[:, 2].max() - position[0, 2])),
                report_gun_error_mm=audit["igniter_mm_deg"][0], report_gun_angle_deg=audit["igniter_mm_deg"][1],
                curve_columns=["time_s", "left_N", "right_N", "chair_shift_mm"],
                curve=np.column_stack((start + np.arange(1, len(pose)) / 50, avg, travel[1:])).round(5).tolist())


def build(base: Path, dest: Path) -> dict:
    """Write dest/archive.json. Inputs are the two extracted F501 release directories under base."""
    training = Path(base) / "CyberStudio_F501_Training"
    research = Path(base) / "CyberStudio_F501_Research"
    w = training / "F501" / _W
    alignment = _alignment(training, research)
    with ZipFile(research / "experiments_delta.zip") as z:
        runs = [_run(w, z, *case) for case in [("candle_contact", "Contact", 500),
                                               ("candle_base", "Base", 500), ("t2a_wm_v17", "V17", 5500)]]
    flow, q, u = _flow(training, w)
    data = dict(schema_version="F501Archive.v1", source=[training.name, research.name],
                alignment=alignment, training=dict(evidence="sim", control_hz=50, first_wick_frame=453,
                log_columns=["iteration", "ep_return", "holdout/wm_loss", "ep_len"], runs=runs),
                flow15=flow, chair=_chair(w, q, u),
                limitations=["同事交付的历史记录，与当前用户实验分开。",
                             "首轮 IK 与种子均为运动学参考，物体按参考回放。",
                             "历史 RL 检查点仅评估短程任务，训练回报受奖励定义影响。各组分别统计。",
                             "控制器为单次无扰动分段仿真。仅复算归档，未重新积分、训练或实机验证。"])
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "archive.json").write_text(payload + "\n", encoding="utf8")
    return data
