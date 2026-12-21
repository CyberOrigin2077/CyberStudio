"""控制执行层的候选版本（ControllerCandidate.v1）：冻结策略不动，只改网络输出到执行器目标之间的处理。

可调参数（全部可选；缺省即基线，取自环境画像 controller 段）：
  action_scale            动作缩放：raw = clip(q0 + clip(a,−1,1)·scale, 软限位)
  ema_alpha               EMA 系数：c = α·raw + (1−α)·c_prev（α 越大越跟手、越少平滑）
  warmup_steps            开头保持默认姿态的控制步数
  rate_limit              每控制步执行器目标的最大变化（rad），在 EMA 之后作用；None 表示不限
  obs_extrapolate_steps   观测时延补偿：把传感量（关节角、方块与标签位姿）按最近两帧线性外推 k 步；0 表示不补偿
  act_delay_assumed       只作记录：设计时假设的执行时延（步），不参与计算

候选版本以 JSON 文件登记（研究会话写在自己的工作区，`cyber sim2sim candidate register` 入库，按 id 不可变），
实验入口用 `--controller <文件>` 选用；产物包记录候选 id、参数与文件摘要，和基线逐回合配对比较。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

SCHEMA = "ControllerCandidate.v1"
PARAMS = {
    "action_scale": (float, 0.05, 1.5),
    "ema_alpha": (float, 0.01, 1.0),
    "warmup_steps": (int, 0, 200),
    "rate_limit": (float, 1e-4, 1.0),
    "obs_extrapolate_steps": (int, 0, 10),
    "act_delay_assumed": (int, 0, 10),
}
SOURCE_SUPPORTED = {"action_scale", "ema_alpha", "warmup_steps", "rate_limit", "act_delay_assumed"}


class CandidateError(ValueError):
    pass


def validate_params(params: dict | None) -> dict:
    out = {}
    for k, v in (params or {}).items():
        if k not in PARAMS:
            raise CandidateError(f"不认识的控制器参数 {k!r}；可用：{sorted(PARAMS)}")
        if v is None:
            out[k] = None
            continue
        typ, lo, hi = PARAMS[k]
        if typ is int and (not isinstance(v, int) or isinstance(v, bool)):
            raise CandidateError(f"{k} 需为整数，收到 {v!r}")
        v = typ(v)
        if not (lo <= v <= hi):
            raise CandidateError(f"{k}={v} 超出允许范围 [{lo}, {hi}]")
        out[k] = v
    return out


def load_candidate(path: str | Path) -> dict:
    """读取并校验候选文件；返回带 sha256 的规范化文档。"""
    doc = json.loads(Path(path).read_bytes())
    if doc.get("schema_version") != SCHEMA:
        raise CandidateError(f"不是 {SCHEMA} 文件：{path}")
    cid = str(doc.get("candidate_id") or "")
    if not cid or not all(c.isalnum() or c in "-_." for c in cid) or len(cid) > 64:
        raise CandidateError("candidate_id 只能含字母、数字、- _ .，且不超过 64 个字符")
    doc["params"] = validate_params(doc.get("params"))
    if not doc.get("rationale"):
        raise CandidateError("候选必须写明 rationale（为什么这样改、依据哪些实验证据）")
    # 摘要按规范化内容计算（键排序、紧凑格式），文件里的空白与键顺序不影响
    canon = {k: doc[k] for k in sorted(doc) if k not in ("sha256", "registered_by", "session")}
    doc["sha256"] = hashlib.sha256(json.dumps(canon, ensure_ascii=False, sort_keys=True,
                                              separators=(",", ":")).encode()).hexdigest()
    return doc


def effective(profile_controller: dict, params: dict | None) -> dict:
    """基线控制器参数 + 候选覆盖 → 实际生效的参数（缺省的补默认值）。"""
    eff = {"action_scale": float(profile_controller["action_scale"]),
           "ema_alpha": float(profile_controller["ema_alpha"]),
           "warmup_steps": int(profile_controller["warmup_steps"]),
           "rate_limit": None, "obs_extrapolate_steps": 0, "act_delay_assumed": 0}
    eff.update(validate_params(params))
    return eff


def describe(doc: dict | None) -> dict:
    if not doc:
        return {"candidate_id": "baseline", "params": {}, "sha256": None}
    return {"candidate_id": doc["candidate_id"], "params": doc["params"], "sha256": doc.get("sha256"),
            "parent": doc.get("parent", "baseline")}
