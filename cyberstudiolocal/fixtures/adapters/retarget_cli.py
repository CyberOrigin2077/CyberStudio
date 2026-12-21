"""外部团队子进程适配器示例（任何语言都可以按同一协议实现）。

平台调用：python fixtures/adapters/retarget_cli.py --input <work>/input.json
  input.json: {run_id, attempt, node, seed, config, inputs: {name: {path, kind, media_type, sha256}}, output_dir}
适配器写出：<output_dir>/reference.json 与 <output_dir>/outputs.json
  outputs.json: {"outputs": {"reference": {"path": "reference.json", "kind": "RobotReference"}},
                 "metrics": {...}, "events": [{"seq": 1, "type": "log", "payload": {...}}], "evidence_kind": "fixture"}
本示例故意保持极简（不依赖 cyberstudio 包），演示 Retarget 团队如何从自己的仓库接入。
"""
import argparse
import json
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    a = ap.parse_args()
    spec = json.loads(Path(a.input).read_text())
    out = Path(spec["output_dir"])
    ep = json.loads(Path(spec["inputs"]["episode"]["path"]).read_text())
    scale = float(spec["config"].get("joint_scale", 1.0))
    hp = ep["data"]["hand_pose"]
    t, vals = hp["t"], hp["values"]
    # 简单映射：30 Hz 人手 MCP/PIP → 100 Hz 机器人关节参考（缺帧前向填充）
    n = int(t[-1] * 100)
    last = [0.3, 0.3]
    rows = []
    j = 0
    for k in range(n):
        tk = k / 100.0
        while j + 1 < len(t) and t[j + 1] <= tk:
            j += 1
        v = vals[j]
        if v[0] is not None and v[1] is not None:
            last = [min(1.5, max(-0.25, v[0] * scale)), min(1.65, max(0.05, v[1] * scale))]
        rows.append([round(last[0], 6), round(last[1], 6)])
    ref = {"schema_version": "RobotReference.v1", "reference_id": f"ext-{ep['episode_id']}", "robot_version": "finger-v1",
           "episode_id": ep["episode_id"], "artifact_kind": "reference", "dt": 0.01, "n": len(rows),
           "channels": [{"name": "joint_pos:mcp", "kind": "joint_pos", "units": "rad", "frame": "joint"},
                        {"name": "joint_pos:pip", "kind": "joint_pos", "units": "rad", "frame": "joint"}],
           "values": rows, "producer": "ext.retarget-demo@0.1.0", "quality_labels": {"fill": "forward"}}
    (out / "reference.json").write_text(json.dumps(ref))
    (out / "outputs.json").write_text(json.dumps({
        "outputs": {"reference": {"path": "reference.json", "kind": "RobotReference",
                                  "summary": {"n": len(rows), "reference_id": ref["reference_id"]}}},
        "metrics": {"retarget.n_frames": len(rows)},
        "events": [{"seq": 1, "type": "log", "payload": {"message": "外部重定向完成", "frames": len(rows)}},
                   {"seq": 1, "type": "log", "payload": {"message": "重复投递（应被去重）"}}],
        "evidence_kind": "fixture"}))


if __name__ == "__main__":
    main()
