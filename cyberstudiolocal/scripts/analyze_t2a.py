"""Read-only analysis of 50 Hz T2a evaluation snapshots.

Usage: python -B scripts/analyze_t2a.py --base DIR --contact DIR [--initial DIR]
       --ref /.../candidate.npz --out fresh-report.json

Requires only NumPy and the standard library. Never imports the released training
code, accesses a GPU, deserializes weights, or modifies an evaluation folder.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

HZ = 50
CANDIDATE = "3e861c13c5a6103e66acdfb46af2dde8a31537684de43c5c2ccf92f242594cf1"
RELEASE = "acec8dba036adcc484ace1097a386c9a757e36bbc2a45f701ca35040fbdf5380"
MEASURES = ("completed", "lifted", "held", "wrap_lift", "wrap_lift_200ms", "trigger_phase",
            "index_contact", "trigger_edge", "press", "end_grasp_no_termination", "combined")
INITIAL_KEYS = ("initial_qpos", "initial_qvel", "initial_ctrl")


class DifferentClock(ValueError):
    """An optional historical checkpoint may use an incompatible time axis."""


def sha(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def reference(path):
    with np.load(path, allow_pickle=False) as z:
        frames, phase = z["frames"], z["phase"]
        hz = float(z["hz"]) if "hz" in z else HZ
    require(frames.ndim == 1 and len(frames) > 1 and phase.shape == frames.shape
            and np.isfinite(frames).all() and np.all(np.diff(frames) >= 0) and hz == HZ,
            "需要有序、有限、逐帧对应的 50 Hz 参考和阶段标记")
    phase = phase[1:].astype(str)
    require("trigger" in phase, "参考中没有 trigger 阶段")
    return frames[1:], phase


def _source(folder, meta, ref_sha):
    """Link optional job receipts by content hashes, not path or filename alone."""
    out = {"eval_json_sha256": sha(folder / "eval.json"), "eval_npz_sha256": sha(folder / "eval.npz"),
           "checkpoint_name": Path(str(meta.get("ckpt", ""))).name, "receipt_verified": False,
           "reference_content_verified": False}
    for receipt in (folder / "receipt.json", folder.parent / "receipt.json"):
        if not receipt.is_file():
            continue
        doc = json.loads(receipt.read_text(encoding="utf8"))
        if doc.get("schema") != "T2aJob.v1":
            continue
        require(doc.get("status") == "completed" and doc.get("action") in ("eval", "recheck"),
                "评测回执不完整或属于其他作业")
        matches = [(k, r) for k, r in doc["metrics"].items()
                   if all(r.get(m) == out[m] for m in ("eval_json_sha256", "eval_npz_sha256"))]
        require(len(matches) == 1, "评测文件与同目录作业回执不匹配")
        name, record = matches[0]
        out.update(receipt_verified=True, receipt_sha256=sha(receipt), job_id=doc["id"],
                   checkpoint_sha256=record["checkpoint_sha256"], model_label=name,
                   parent_id=doc.get("parent_id"), parent_receipt_sha256=doc.get("parent_receipt_sha256"),
                   protocol=doc.get("protocol"), bundle=doc.get("bundle"),
                   runner_sha256=doc.get("runner_sha256"))
        out["reference_content_verified"] = (doc.get("bundle") == RELEASE and ref_sha == CANDIDATE
            and (doc.get("protocol") or {}).get("reference", "").endswith("/thumb_down/candidate.npz"))
        break
    return out


def _initial(z, n):
    result = {}
    for key, size in zip(INITIAL_KEYS, (89, 87, 74)):
        if key in z:
            value = z[key]
            require(value.shape == (n, size) and np.isfinite(value).all(),
                    f"{key} 的回合数量、状态维度或数值无效")
            result[key] = value
    return result


def _longest(mask):
    change = np.diff(np.r_[False, mask, False].astype(np.int8))
    return int(max(np.flatnonzero(change < 0)-np.flatnonzero(change > 0), default=0))


def _first(mask):
    positions = np.flatnonzero(mask)
    return int(positions[0]) if positions.size else None


def _loss(mask):
    """First observed true-to-false edge; a censored tail is not an observed drop."""
    lost = _first(mask[:-1] & ~mask[1:])
    return None if lost is None else lost + 1


def _stamp(i, frames, phases):
    return None if i is None else dict(index=i, step=i+1, t_s=(i+1)/HZ,
                                        frame=float(frames[i]), phase=str(phases[i]))


def episode(index, q, h, raw, success, term, frames, phases):
    """Compute physical proxies only for the contiguous finite prefix before t=term."""
    limit = len(frames) if term < 0 else term
    finite = np.isfinite(q).all(1) & np.isfinite(h) & np.isfinite(raw).all(1)
    invalid = _first(~finite[:limit])
    length = limit if invalid is None else invalid
    # Slice before evaluating any gate, contact, or hysteresis state.
    height, travel, contact = h[:length], q[:length, 88], raw[:length] > .5
    lifted = (height > .02) & ~contact[:, 7]
    free = (height > .1) & ~contact[:, 7] & ~contact[:, 11]
    held = free & (contact[:, :5].sum(1) >= 3)
    wrap = free & contact[:, 0] & (contact[:, 2:5].sum(1) >= 2)
    # Match the supplied ignition.py Schmitt trigger, including its initial off state.
    # An out-of-range crossing cannot become an accepted press on the next sample.
    edge = np.zeros(length, dtype=bool)
    on = False
    for j, value in enumerate(travel):
        if not on and float(value) >= .004:
            on = True
            edge[j] = True
        elif on and float(value) <= .0015:
            on = False
    inside = (travel >= -.000001) & (travel <= .005001)
    trigger = phases[:length] == "trigger"
    press = held & inside & edge & contact[:, 6] & trigger
    completed = length == len(frames)
    end = completed and bool(success)
    combined = bool(end and held[-1] and press.any())
    flags = {"lifted": lifted, "held": held, "wrap_lift": wrap, "trigger_phase": trigger,
             "index_contact": contact[:, 6], "trigger_edge": edge & inside, "press": press}
    observed = {k: bool(x.any()) for k, x in flags.items()}
    observed.update(completed=completed, wrap_lift_200ms=_longest(wrap) >= 10,
                    end_grasp_no_termination=end, combined=combined)
    gates = ("lifted", "held", "trigger_phase", "press", "completed", "end_grasp_no_termination", "combined")
    missing = next((k for k in gates if not observed[k]), None)
    loss = _loss(held)
    reason = []
    if loss is not None:
        if height[loss] <= .1:
            reason.append("height_le_100mm")
        if contact[loss, 7]:
            reason.append("table_contact")
        if contact[loss, 11]:
            reason.append("other_body_contact")
        if contact[loss, :5].sum() < 3:
            reason.append("fewer_than_three_digits")
    excluded = None if completed else _stamp(length, frames, phases)
    if excluded:
        excluded["reason"] = "nonfinite" if invalid is not None else "first_termination"
    return dict(index=index, first_termination=term, valid_steps=length, valid_s=length/HZ,
                first_excluded=excluded, first_missing=missing, **observed,
                first={k: _stamp(_first(x), frames, phases) for k, x in flags.items()},
                first_loss={k: _stamp(_loss(x), frames, phases) for k, x in
                            (("lifted", lifted), ("held", held), ("wrap_lift", wrap))},
                first_held_loss_observations=reason,
                held_steps=int(held.sum()), held_longest_ms=_longest(held)*20,
                wrap_longest_ms=_longest(wrap)*20, presses=int(press.sum()),
                max_height_mm=float(height.max())*1000 if length else None,
                max_stroke_mm=float(travel.max())*1000 if length else None,
                excess_stroke=bool((travel > .005001).any()), outside_range=bool((~inside).any()),
                invalid_pretermination=invalid is not None, invalid_posttermination=bool((~finite[limit:]).any()))


def _phase_table(rows, stages):
    # Separate repeated press, descend and release phases by ordinal.
    edges = np.r_[0, np.flatnonzero(stages[1:] != stages[:-1])+1, len(stages)]
    seen, table = Counter(), []
    lengths = np.array([r["valid_steps"] for r in rows])
    for lo, hi in zip(edges[:-1].tolist(), edges[1:].tolist()):
        phase = str(stages[lo])
        seen[phase] += 1
        table.append(dict(phase=phase, ordinal=seen[phase], start_index=lo, stop_exclusive=hi,
            reached=int((lengths > lo).sum()), survived=int((lengths >= hi).sum()),
            first_excluded_here=int(((lengths >= lo) & (lengths < hi)).sum())))
    return table


def analyze_group(folder, frames, phases, ref_sha):
    meta = json.loads((folder / "eval.json").read_text(encoding="utf8"))
    source = _source(folder, meta, ref_sha)
    n, steps = meta["n"], len(frames)
    require(type(n) is int and n > 0, "回合数无效")
    with np.load(folder / "eval.npz", allow_pickle=False) as data:
        if meta["T"] != steps + 1 or not np.array_equal(data["frames"], frames):
            raise DifferentClock(f"T={meta['T']} 与参考 T={steps+1} 的帧序列不一致")
        q, h, c, success = (data[k] for k in ("qpos", "h", "contacts", "success"))
        initial = _initial(data, n)
    term = np.asarray(meta["first_termination"])
    require(q.shape == (n, steps, 89) and c.shape == (n, steps, 12) and h.shape == (n, steps)
            and success.shape == (n,) and np.isin(success, [0, 1]).all(), "T2a 评测数组维度或成功标志错误")
    require(term.shape == (n,) and term.dtype.kind in "iu" and ((term >= -1) & (term < steps)).all(),
            "first_termination 应为每回合一项，-1 或零基步号")
    if "success_ids" in meta:
        require(meta["success_ids"] == np.flatnonzero(success).tolist(), "成功编号与 eval.npz 不一致")
    rows = [episode(i, q[i], h[i], c[i], success[i], int(term[i]), frames, phases) for i in range(n)]
    lengths = np.array([r["valid_steps"] for r in rows])
    counts = {k: sum(r[k] for r in rows) for k in (*MEASURES, "excess_stroke", "outside_range",
                                                 "invalid_pretermination", "invalid_posttermination")}
    summary = dict(n=n, steps=steps, **counts,
        terminated=int((term >= 0).sum()), termination_rate=float((term >= 0).mean()),
        survival_rate=counts["completed"]/n, valid_steps_total=int(lengths.sum()),
        median_valid_steps=float(np.median(lengths)), mean_valid_steps=float(lengths.mean()),
        max_wrap_lift_ms=max(r["wrap_longest_ms"] for r in rows),
        max_held_ms=max(r["held_longest_ms"] for r in rows),
        held_loss_episodes=sum(r["first_loss"]["held"] is not None for r in rows),
        first_missing=dict(Counter(r["first_missing"] or "none" for r in rows)))
    source["initial_state"] = {key: dict(shape=list(a.shape), dtype=str(a.dtype),
        sha256=hashlib.sha256(np.ascontiguousarray(a).tobytes()).hexdigest()) for key,a in initial.items()}
    return dict(source=source, summary=summary, phases=_phase_table(rows, phases), episodes=rows), initial


def compare(left, right, start_left, start_right):
    a, b = left["episodes"], right["episodes"]
    diffs = {k: right["summary"][k]-left["summary"][k]
             for k in (*MEASURES, "termination_rate", "survival_rate", "median_valid_steps", "mean_valid_steps")}
    pairing = dict(paired_initial_verified=False, comparison="index_only",
                   reason="评测保存动作后的状态，缺少完整的动作前 qpos、qvel 和 ctrl。编号与同一随机种子不能证明初态一致。")
    if len(a) != len(b):
        return dict(summary_delta=diffs, pairing=dict(paired_initial_verified=False,
            comparison="unpaired", reason="回合数不同，不配对。"), episodes=[], transitions={})
    matches = np.ones(len(a), dtype=bool)
    pairing["initial_fields"] = {}
    shared = set(start_left) & set(start_right)
    for key in INITIAL_KEYS:
        if key not in shared:
            pairing["initial_fields"][key] = {"available": False}
            continue
        l, r = start_left[key], start_right[key]
        equal = (l == r).all(axis=1)
        matches &= equal
        pairing["initial_fields"][key] = {"available": True, "equal_count": int(equal.sum()),
            "different_ids": np.flatnonzero(~equal).tolist(),
            "max_abs_delta": float(np.max(np.abs(l.astype(float)-r.astype(float))))}
    all_available = len(shared) == len(INITIAL_KEYS)
    if all_available:
        verified = bool(matches.all())
        pairing.update(paired_initial_verified=verified, comparison="reset_state" if verified else "index_only",
            reason="动作前 qpos、qvel、ctrl 逐项相同。" if verified else "部分或全部动作前状态不同。",
            equal_initial_count=int(matches.sum()), unequal_ids=np.flatnonzero(~matches).tolist())
    transitions = {}
    for key in MEASURES:
        recovered = [x["index"] for x, y in zip(a, b) if not x[key] and y[key]]
        regressed = [x["index"] for x, y in zip(a, b) if x[key] and not y[key]]
        transitions[key] = dict(recovered=recovered, regressed=regressed,
            retained=sum(x[key] and y[key] for x, y in zip(a, b)),
            absent_both=sum(not x[key] and not y[key] for x, y in zip(a, b)))
    rows = []
    for x, y in zip(a, b):
        fields = ("first_termination", "valid_steps", "first_missing", "held_longest_ms",
                  "held", "index_contact", "press", "combined")
        rows.append(dict(index=x["index"], same_initial=bool(matches[x["index"]]) if all_available else None, before={k:x[k] for k in fields}, after={k:y[k] for k in fields},
            delta_valid_steps=y["valid_steps"]-x["valid_steps"],
            recovered=[k for k in MEASURES if not x[k] and y[k]],
            regressed=[k for k in MEASURES if x[k] and not y[k]]))
    phases = []
    for phase in left["phases"]:
        lo = phase["start_index"]
        transitions_at_step = [(x["valid_steps"] > lo, y["valid_steps"] > lo) for x, y in zip(a,b)]
        phases.append(dict(phase=phase["phase"],ordinal=phase["ordinal"],start_index=lo,
            recovered=[i for i,(x,y) in enumerate(transitions_at_step) if y and not x],
            regressed=[i for i,(x,y) in enumerate(transitions_at_step) if x and not y]))
    deltas = np.array([r["delta_valid_steps"] for r in rows])
    return dict(summary_delta=diffs, pairing=pairing, transitions=transitions, phase_entries=phases,
                valid_steps=dict(gained=int((deltas > 0).sum()), lost=int((deltas < 0).sum()),
                                 tied=int((deltas == 0).sum()), median_delta=float(np.median(deltas))),
                episodes=rows)


def analyze(base, contact, ref, initial=None):
    frames, phases = reference(ref)
    ref_sha = sha(ref)
    groups, starts, exclusions = {}, {}, {}
    for label, folder in [("base", base), ("contact", contact), ("initial", initial)]:
        if folder is None:
            continue
        try:
            groups[label], starts[label] = analyze_group(Path(folder), frames, phases, ref_sha)
        except DifferentClock as exc:
            if label != "initial":
                raise
            exclusions[label] = {"reason":str(exc), "eval_json_sha256":sha(Path(folder)/"eval.json"),
                                 "eval_npz_sha256":sha(Path(folder)/"eval.npz")}
    pairs = [("base","contact")]
    if "initial" in groups:
        pairs.extend([("initial","base"), ("initial","contact")])
    comparisons = {f"{a}_to_{b}":compare(groups[a],groups[b],starts[a],starts[b]) for a,b in pairs}
    return dict(schema_version="T2aAnalysis.v1", evidence_kind="sim", task_success=None,
        reference=dict(sha256=ref_sha, hz=HZ, original_frames=[float(frames[0]), float(frames[-1])],
                       known_contact_candidate=ref_sha == CANDIDATE),
        conventions=[
            "回合 index 从 0 开始。第 k 行是动作后样本，对应第 k+1 步与参考 frames[k+1]。重复原帧通过步号区分。",
            "有效前缀在 first_termination 或首个 qpos、高度、触点非有限样本前截止，边界样本和之后全不参与指标。终止后的非有限仅记录数据质量。",
            "held 要求离桌 >10 cm、无桌面与其他身体支撑、至少三个手指接触。wrap_lift 要求拇指和中无名小指中的至少两指。连续十步按 200 ms 计。",
            "press 要求 trigger 段承托、食指触滑块、滑块首次达到 4 mm 或在回落至 1.5 mm 后再次跨过 4 mm，上限 5.001 mm。",
            "combined 要求有效到末步、原判据末步抓握、末步 held 且至少一次有效按压。未持续至末步的原成功标志不计。",
            "first_loss 只记录观测到的真转假。first_missing 为预定门槛中首个未观测条件，不推定物理根因。阶段以同名连续片段分开。",
            "所有增减为后者减前者，recovered 与 regressed 是编号集合。配对证据不足时只能作描述性对照。"],
        limits=[
            "脚本仅读取提供的仿真评测文件，没有提交训练、载入权重或执行新仿真。未核实的设备、软件环境和随机状态不能由文件名推断。",
            "相同参考帧序列是必要条件。没有与文件摘要绑定的完整回执时，无法证明几何、参考内容和评测版本完全一致。",
            "同编号回合即使初态相同也不保证所有随机源一致。一次实验不能说明跨种子泛化、显著性或训练收益的单一原因。",
            "T2a 仅覆盖取枪、按压。接触标志不提供受力，50 Hz 可能漏掉瞬态，不能当作三根蜡烛点亮、全程通过或真机验证。"],
        groups=groups, exclusions=exclusions, comparisons=comparisons)


def main():
    p = argparse.ArgumentParser(description="只读复核 T2a 有效前缀，写一份独立的 JSON 报告。")
    for name in ("base","contact","ref","out","initial"):
        p.add_argument("--"+name, type=Path, required=name != "initial")
    args = p.parse_args()
    try:
        require(args.ref.is_absolute(), "--ref 请使用候选参考的绝对路径")
        require(not args.out.exists() and not args.out.is_symlink(), "输出已存在，请改用新文件，保留旧记录")
        result = analyze(args.base, args.contact, args.ref, args.initial)
        payload = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf8") as f:
            f.write(payload)
        print(json.dumps({"output":str(args.out), "sha256":sha(args.out), "groups":list(result["groups"]),
                          "excluded":list(result["exclusions"])}, ensure_ascii=False))
    except (ValueError, OSError, KeyError, IndexError, TypeError) as e:
        print(f"T2a · {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
