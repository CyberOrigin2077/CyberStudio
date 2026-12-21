"""把各实验产物包整理成面板“Sim2Sim 实验室”读取的数据（纯 numpy，可在任一虚拟环境运行）。

输出到 var/sim2sim/lab/：
  lab.json            各实验概要、曲线、热力图、配对散点、版本演进、证据日志摘要
  pairs/epNNN.json    S04 代表性配对回合的逐步时序（姿态误差、目标计数、接触时段、关节目标/实际/动作）
  media/*.mp4         同步回放视频（由 sim2sim.render 生成，本模块只登记）

用法：python -m sim2sim.labdata [--runs var/sim2sim/runs] [--out var/sim2sim/lab]
每个实验取 runs 目录里“同类最新且已完成”的产物包；也可用 --pin EXP=run_id 指定。
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import numpy as np

from . import paths, rot
from .analysis import contacts as C
from .analysis import metrics as M
from .bundle import Bundle, code_digest, now_iso

REPO = paths.root()
SCHEMA = "Sim2SimLab.v1"
SRC_TITLE = {"S01": "原版权重回放", "S02": "PyTorch / ONNX 推理一致性", "S03": "同初态、同控制序列的开环对照",
             "S04": "冻结策略 Source / Deploy 闭环对照", "S05": "单因素扫描", "S06": "联合扰动与 Hidden Target",
             "S07": "基于失败结果的针对性探测", "AUDIT": "Independent Audit"}


def _bundles(runs: Path) -> list[Bundle]:
    out = []
    for p in sorted(runs.glob("s2s-*")):
        try:
            b = Bundle(p)
        except Exception:  # noqa: BLE001
            continue
        if b.manifest.get("status") == "succeeded":
            out.append(b)
    return out


def _pick(bs: list[Bundle], pred) -> Bundle | None:
    hits = [b for b in bs if pred(b)]
    return max(hits, key=lambda b: b.manifest["created_at"]) if hits else None


def _arms(b: Bundle | None) -> dict:
    if b is None:
        return {}
    return {k: v.get("aggregate") for k, v in ((b.json("summary.json") or {}).get("arms") or {}).items()}


def _segments(flags: np.ndarray, dt: float) -> list[list[float]]:
    out, start = [], None
    for i, f in enumerate(flags):
        if f and start is None:
            start = i
        elif not f and start is not None:
            out.append([round(start * dt, 3), round(i * dt, 3)])
            start = None
    if start is not None:
        out.append([round(start * dt, 3), round(len(flags) * dt, 3)])
    return out


def _side(arr: dict, meta: dict, prof: dict, stride: int, jstride: int) -> dict:
    dt = float(prof["timing"]["control_dt"])
    oa = prof["object"]["qpos_adr"]
    qa = np.asarray(prof["robot"]["qpos_adr"])
    err = np.degrees(rot.quat_error_magnitude(arr["qpos"][:, oa + 3:oa + 7], arr["goal"]))
    succ = np.flatnonzero(arr["cmd"][:, 5] > 0)
    tl = C.timeline(arr, prof) if "contact" in arr else {}
    default = np.asarray(prof["robot"]["default_joint_pos"])
    scale = float(prof["controller"]["action_scale"])
    lo = np.asarray(prof["robot"]["soft_joint_pos_limits"])[:, 0]
    hi = np.asarray(prof["robot"]["soft_joint_pos_limits"])[:, 1]
    raw = np.clip(default + np.clip(arr["action"], -1, 1) * scale, lo, hi) if "action" in arr else None
    T = len(arr["qpos"])
    return {
        "steps": int(meta.get("steps", T - 1)), "end_reason": meta.get("end_reason"),
        "end_t": round((T - 1) * dt, 3), "goals": int(arr["cmd"][-1, 2]),
        "ori_err_deg": [round(float(x), 2) for x in err[::stride]],
        "goal_count": [int(x) for x in arr["cmd"][::stride, 2]],
        "success_t": [round(float(i * dt), 3) for i in succ],
        "contacts": {k: _segments(v, dt) for k, v in tl.items()},
        "joints": {
            "actual": np.round(arr["qpos"][::jstride][:, qa], 4).tolist(),
            "target": np.round(arr["target"][::jstride], 4).tolist() if "target" in arr else None,
            "raw_target": np.round(raw[::jstride], 4).tolist() if raw is not None else None,
            "action": np.round(arr["action"][::jstride], 4).tolist() if "action" in arr else None,
        },
    }


def _category(s, d) -> str:
    if not s["drop"] and not d["drop"]:
        return "两边都未掉落"
    if s["drop"] and not d["drop"]:
        return "只有 Source 掉落"
    if d["drop"] and not s["drop"]:
        return "只有 Deploy 掉落"
    return "两边都掉落"


def build(runs: Path, out: Path, pins: dict | None = None, media: Path | None = None) -> dict:
    pins = pins or {}
    bs = _bundles(runs)
    by_id = {b.run_id: b for b in bs}

    def pick(key, pred=lambda b: True):
        """key 可带后缀（如 S02-export、S05-grid），实验名取连字符前的部分；--pin 按 key 指定产物包。"""
        if key in pins:
            return by_id[pins[key]]
        exp = key.split("-")[0]
        return _pick(bs, lambda b: b.manifest["experiment"] == exp and pred(b))

    arm0 = lambda b: b.manifest["arms"][0] if b.manifest["arms"] else {}
    s01 = pick("S01", lambda b: arm0(b).get("env") == "source")
    s04src = pick("S04-src", lambda b: True) if "S04-src" in pins else _pick(
        bs, lambda b: b.manifest["experiment"] == "S04" and arm0(b).get("env") == "source")
    s04 = pick("S04", lambda b: arm0(b).get("arm") == "deploy")
    s04np = pick("S04-numpy", lambda b: arm0(b).get("arm") == "deploy_numpy")
    s02 = pick("S02", lambda b: (b.json("summary.json") or {}).get("pairs") is not None)
    s02exp = pick("S02-export", lambda b: (b.dir / "policy.onnx").exists())
    s03 = pick("S03", lambda b: arm0(b).get("arm") == "deploy_ctrl_replay")
    s03w = pick("S03-warp", lambda b: arm0(b).get("arm") == "source_action_replay")
    # S05 区块用以 S04 Source 包为初态来源的 Deploy 扫描；以 Source 扫描包（S05S）名义臂为来源的那次属于跨平台对照
    s05 = pick("S05", lambda b: "sweep" in (b.json("summary.json") or {})
               and (b.manifest.get("lineage") or {}).get("source_arm") in (None, "source"))
    grid = pick("S05-grid", lambda b: "grid" in (b.json("summary.json") or {}))
    s06 = pick("S06")
    s07 = pick("S07")
    audit = pick("AUDIT")
    out.mkdir(parents=True, exist_ok=True)
    (out / "pairs").mkdir(exist_ok=True)

    lab: dict = {"schema": SCHEMA, "generated_at": now_iso(), "sim2sim_code": code_digest(),
                 "subject": {"robot": "Wuji Hand 2（公开参考手，不是 CyberHand）", "task": "hand2-reorient（方块翻转，连续目标）",
                             "policy": "Dex-SuperMimic 公开权重 model_hand2_reorient_8000.pt（冻结，不重训）",
                             "evidence": "仿真"},
                 "runs": {}}

    def reg(key, b):
        if b is not None:
            lab["runs"][key] = {"run_id": b.run_id, "title": b.manifest["title"], "created_at": b.manifest["created_at"],
                                "finished_at": b.manifest.get("finished_at"), "resources": b.manifest.get("resources"),
                                "code": b.manifest["lineage"].get("sim2sim_code"),
                                "lineage": {k: v for k, v in b.manifest["lineage"].items() if isinstance(v, (str, int, float, bool)) or v is None}}

    for key, b in (("S01", s01), ("S02", s02), ("S02-export", s02exp), ("S03", s03), ("S03-warp", s03w),
                   ("S04-src", s04src), ("S04", s04), ("S04-numpy", s04np), ("S05", s05), ("S05-grid", grid),
                   ("S06", s06), ("S07", s07), ("AUDIT", audit)):
        reg(key, b)

    # S01：官方入口证据 + 逐回合记录
    ev = {}
    for p in sorted((REPO / "var" / "sim2sim" / "evidence").glob("*.log")):
        txt = p.read_text(errors="replace")
        head = {k: (re.search(rf"^{k}: (.+)$", txt, re.M) or [None, None])[1] for k in ("commit", "cmd", "host", "date")}
        m = re.search(r'^\{"mean_reward_sum".*\}$', txt, re.M)
        err = re.search(r"^(RuntimeError: .+)$", txt, re.M)
        ex = re.search(r"^exit=(\d+)$", txt, re.M)
        real = re.search(r"^real ([\d.]+)$", txt, re.M)
        ev[p.stem] = {**head, "result": json.loads(m.group(0)) if m else None, "error": err.group(1) if err else None,
                      "exit": int(ex.group(1)) if ex else None, "wall_s": float(real.group(1)) if real else None}
    lab["s01"] = {"official_entry": ev, "recorder": _arms(s01).get("source"),
                  "recorder_device": (s01.manifest["arms"][0].get("device") if s01 else None)}

    # S02
    if s02:
        sm = s02.json("summary.json")
        lab["s02"] = {"n_obs": sm["n_obs"], "pairs": sm["pairs"], "executed": sm["executed_vs_network"],
                      "onnx": {k: sm["onnx"].get(k) for k in ("sha256", "runtime")},
                      "export_meta": (sm["onnx"].get("export_meta") or {}).get("meta")}

    # S03
    if s03:
        sm = s03.json("summary.json")
        lab["s03"] = {"source_vs_deploy": sm["source_vs_deploy"], "deploy_vs_eps": sm["deploy_vs_deploy_eps"],
                      "curves": sm["curves"], "kinematics": sm["kinematics"], "eps": sm.get("eps")}
        if s03w:
            sw = s03w.json("summary.json")
            lab["s03"]["warp_cpu_vs_cuda"] = sw["source_vs_source_replay"]
            lab["s03"]["curves"]["warp_cpu_vs_cuda"] = sw["curves"]

    # S04：汇总、配对、散点、接触、代表性配对回合
    if s04 and s04src:
        sm = s04.json("summary.json")
        prof = s04.profile()
        lab["s04"] = {"arms": {k: v["aggregate"] for k, v in sm["arms"].items()}, "paired": sm.get("paired"),
                      "contacts": {k: v.get("contacts") for k, v in sm["arms"].items()},
                      "definitions": sm.get("metric_definitions")}
        if s04np:
            smn = s04np.json("summary.json")
            lab["s04"]["arms"]["deploy_numpy"] = smn["arms"]["deploy_numpy"]["aggregate"]
            lab["s04"]["paired"]["deploy_numpy"] = (smn.get("paired") or {}).get("deploy_numpy")
        src_eps = sm["arms"]["source"]["episodes"]
        dep_eps = sm["arms"]["deploy"]["episodes"]
        lab["s04"]["scatter"] = [{"episode": i, "source_goals": s["goals"], "deploy_goals": d["goals"],
                                  "source_drop": s["drop"], "deploy_drop": d["drop"],
                                  "category": _category(s, d)} for i, (s, d) in enumerate(zip(src_eps, dep_eps))]
        chosen = {}
        for row in lab["s04"]["scatter"]:
            chosen.setdefault(row["category"], row["episode"])
        pairs = []
        for cat, ep in chosen.items():
            rs = next(r for r in s04src.episodes("source") if r["episode"] == ep)
            rd = next(r for r in s04.episodes("deploy") if r["episode"] == ep)
            data = {"episode": ep, "category": cat, "dt": prof["timing"]["control_dt"], "stride": 2, "joint_stride": 5,
                    "joint_names": [j.split("/")[-1] for j in prof["robot"]["joint_names"]],
                    "source": _side(s04src.arrays(rs), rs, prof, 2, 5),
                    "deploy": _side(s04.arrays(rd), rd, prof, 2, 5),
                    "runs": {"source": s04src.run_id, "deploy": s04.run_id}}
            (out / "pairs" / f"ep{ep:03d}.json").write_text(json.dumps(data, ensure_ascii=False))
            video = f"media/pair_ep{ep:03d}.mp4"
            pairs.append({"episode": ep, "category": cat, "series": f"pairs/ep{ep:03d}.json",
                          "video": video if (out / video).exists() else None,
                          "source_goals": data["source"]["goals"], "deploy_goals": data["deploy"]["goals"],
                          "source_end": data["source"]["end_reason"], "deploy_end": data["deploy"]["end_reason"]})
        lab["s04"]["pairs"] = pairs

    # S05：单因素曲线 + 网格热力图
    if s05:
        sm = s05.json("summary.json")
        lab["s05"] = {"factors": sm["sweep"], "train_dr": s05.manifest["config"].get("train_dr_ranges"),
                      "n_per_level": s05.manifest["config"].get("limit"),
                      "end_reasons": {k: v["aggregate"]["end_reasons"] for k, v in sm["arms"].items()}}
    if grid:
        lab["grid"] = grid.json("summary.json")["grid"]
        lab["grid"]["n_per_cell"] = grid.manifest["config"].get("limit")

    # S06 / AUDIT / S07
    if s06:
        sm = s06.json("summary.json")
        lab["s06"] = {"arms": {k: v["aggregate"] for k, v in sm["arms"].items()}, "paired": sm.get("paired"),
                      "draws": sm.get("joint_dr_draws"), "sensitivity": sm.get("joint_dr_sensitivity"),
                      "hidden_commitment": s06.manifest["lineage"].get("hidden_commitment")}
    if audit:
        lab["audit"] = {"arms": _arms(audit), "commitment": audit.manifest["lineage"].get("audit_commitment")}
    if s07:
        lab["s07"] = s07.json("summary.json")

    lab["versions"] = _versions(lab)
    if media and media.exists():
        lab["media"] = sorted(p.name for p in media.glob("*.mp4"))
    (out / "lab.json").write_text(json.dumps(lab, ensure_ascii=False, indent=1))
    return lab


def _versions(lab: dict) -> list[dict]:
    src = json.loads(paths.source_json().read_text())
    ck = src["checkpoint"]
    a04 = (lab.get("s04") or {}).get("arms") or {}
    return [
        {"version": "pretrained-wuji-v1 · model_8000.pt", "status": "未取回、未评测",
         "source": "发布于 2026-10-26，目标 commit 1fe2d744", "sha256": "1a057c321872…",
         "note": "上游 README 说 v2 的 hand2-reorient 权重即此版改名；两份文件摘要不同，未核对网络参数是否一致"},
        {"version": f"{ck['release_tag']} · {ck['file']}", "status": "已评测（本页全部实验）",
         "source": f"发布于 {ck['published_at'][:10]}，代码固定在 {ck['release_target_commit'][:8]}",
         "sha256": ck["sha256"][:12] + "…",
         "note": f"迭代 8000；Source 平均 {(a04.get('source') or {}).get('goals_mean', '—')} 个目标 / 回合，"
                 f"Deploy {(a04.get('deploy') or {}).get('goals_mean', '—')}"},
        {"version": "同事改进版（Dex-SuperMimic 改进 + Wuji 2.2 新任务）", "status": "等待接入",
         "source": "CyberMimic 团队", "sha256": None,
         "note": "接入方式见 docs/SIM2SIM_LAB.md §接入新任务与新权重；同一套 S01–S06 可直接复跑"},
        {"version": "CyberHand 策略", "status": "等待 URDF",
         "source": "机械团队 URDF（会话里的初步预计 12/10，未经确认）", "sha256": None,
         "note": "换机器人只需重新导出环境画像与编译模型；公共框架不写死关节数"},
    ]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", default=str(REPO / "var" / "sim2sim" / "runs"))
    ap.add_argument("--out", default=str(REPO / "var" / "sim2sim" / "lab"))
    ap.add_argument("--pin", action="append", default=[], help="EXP=run_id")
    a = ap.parse_args(argv)
    pins = dict(p.split("=", 1) for p in a.pin)
    out = Path(a.out)
    lab = build(Path(a.runs), out, pins, out / "media")
    print(json.dumps({"out": str(out / "lab.json"), "runs": {k: v["run_id"] for k, v in lab["runs"].items()},
                      "pairs": [p["episode"] for p in (lab.get("s04") or {}).get("pairs", [])]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
