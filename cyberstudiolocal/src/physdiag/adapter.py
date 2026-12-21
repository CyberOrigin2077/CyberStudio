"""平台的子进程适配器：python -m physdiag.adapter <检查> --input input.json（协议见 docs/CONTRACTS.md 第 2 节）。

五项检查：event-check（事件规格）、spec-selftest（规格的负例自检）、tracking-error（回放对参考的误差）、
replay-compare（两个版本的回放）、settle-check（松手后放一会儿稳不稳）。结果都是一份 PhysDiagnosis.v1 的 JSON，
外加几项运行级指标（diag.*）。证据类型按输入写：策略回放与物理短验证是 sim，运动学参考是 human（真人示范派生、没有执行），
人造的负例是 fixture。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

from . import compare, events, settle, trace, tracking

SPECS = Path(__file__).resolve().parent / "specs"


def preset(name: str) -> dict:
    f = SPECS / (name.replace("/", "-") + ".json")
    if not f.is_file():
        known = sorted(p.stem for p in SPECS.glob("*.json"))
        raise ValueError(f"没有这份事件规格：{name}（有：{'、'.join(known)}）")
    return json.loads(f.read_text())


def _spec(config: dict) -> dict:
    if config.get("spec"):
        return config["spec"]
    if config.get("preset"):
        return preset(config["preset"])
    raise ValueError("要给 preset（平台带的事件规格，例如 f501-apollo/01_ignite）或 spec（自己写的规格）")


def _evidence(tr: trace.Trace) -> str:
    return {"policy_replay": "sim", "kinematic_reference": "human", "counterexample": "fixture"}[tr.kind]


def _trace_info(tr: trace.Trace) -> dict:
    return {"kind": tr.kind, "frames": len(tr.qpos), "seconds": round(float(tr.t[-1]), 3), "windows": tr.windows,
            "evidence_kind": _evidence(tr), "dynamic": tr.dynamic,
            "meta": {k: v for k, v in tr.meta.items() if k not in ("reference_meta",)}}


def _check_metrics(out: dict) -> dict:
    ef = out.get("earliest_failure") or {}
    return {"diag.forbidden_violated": sum(f["status"] == "violated" for f in out["forbidden"]),
            "diag.order_ok": int(out["order"]["ok"]),
            "diag.events_missing": sum(e["status"] == "missing" for e in out["events"]),
            "diag.events_unknown": sum(e["status"] in ("unknown", "not_checked") for e in out["events"]),
            "diag.earliest_failure_t": ef.get("t") if ef else None}


def op_event_check(inputs, config, work) -> tuple[dict, dict, str]:
    tr = trace.load(inputs, work, config)
    tr = trace.apply_variants(tr, config.get("variants") or [])
    spec = _spec(config)
    out = events.run(tr, spec, stride=int(config.get("stride") or 1))
    rep = {"schema_version": "PhysDiagnosis.v1", "check": "event-check", "spec": {"id": spec.get("id"), "version": spec.get("version"),
           "title": spec.get("title"), "human_corrections": spec.get("human_corrections", [])}, "trace": _trace_info(tr)} | out
    return rep, _check_metrics(out), _evidence(tr)


def op_spec_selftest(inputs, config, work) -> tuple[dict, dict, str]:
    """规格的负例自检：原样跑一次，再按规格里的 selftest 造几个“机制错了”的负例，每个都必须被判出来。"""
    base = trace.load(inputs, work, config)
    spec = _spec(config)
    original = events.run(base, spec)
    o_f = {f["id"]: f for f in original["forbidden"]}
    o_e = {e["id"]: e for e in original["events"]}
    rows = []
    for t in spec.get("selftest", []):
        out = events.run(trace.apply_variants(base, t["variants"]), spec)
        got_f = {f["id"]: f for f in out["forbidden"]}
        got_e = {e["id"]: e for e in out["events"]}
        want = t.get("expect", {})
        misses, masked = [], []
        for k, v in want.get("forbidden", {}).items():
            g = got_f.get(k) or {}
            if g.get("status") != v:
                misses.append(f"禁止 {k} 应为 {v}，实际 {g.get('status')}")
            elif v == "violated" and (o_f.get(k) or {}).get("status") == "violated" and \
                    (g.get("frames_true") or 0) <= ((o_f.get(k) or {}).get("frames_true") or 0):
                masked.append(f"禁止 {k} 在原轨迹上本来就违反（{o_f[k].get('frames_true')} 帧），负例没有多出来：判出来不能算这条规则的证据")
        for k, v in want.get("events", {}).items():
            g = got_e.get(k) or {}
            if g.get("status") != v:
                misses.append(f"事件 {k} 应为 {v}，实际 {g.get('status')}")
            elif (o_e.get(k) or {}).get("status") == v:
                masked.append(f"事件 {k} 在原轨迹上本来就是 {v}：负例没有改变它")
        for k, v in t.get("keeps", {}).get("events", {}).items():          # 背景：负例保持不变的（例如“椅子照样到了终点”），不要求翻转
            if (got_e.get(k) or {}).get("status") != v:
                misses.append(f"背景事件 {k} 应保持 {v}，实际 {(got_e.get(k) or {}).get('status')}")
        rows.append({"id": t["id"], "why": t.get("why", ""), "passed": not misses and not masked, "misses": misses, "masked": masked,
                     "flipped": [k for k in want.get("forbidden", {}) if (o_f.get(k) or {}).get("status") != (got_f.get(k) or {}).get("status")]
                     + [k for k in want.get("events", {}) if (o_e.get(k) or {}).get("status") != (got_e.get(k) or {}).get("status")],
                     "earliest_failure": out["earliest_failure"]})
    rep = {"schema_version": "PhysDiagnosis.v1", "check": "spec-selftest", "spec": {"id": spec.get("id"), "version": spec.get("version")},
           "trace": _trace_info(base), "negatives": rows,
           "original": {"earliest_failure": original["earliest_failure"], "order": original["order"],
                        "forbidden": [{k: f.get(k) for k in ("id", "status", "source_frame", "frame")} for f in original["forbidden"]]},
           "note": "负例是人造的（fixture）：只检验检查器能不能把机制错了的轨迹判出来，不是研究结果"}
    n = len(rows)
    return rep, {"diag.selftest_passed": sum(r["passed"] for r in rows), "diag.selftest_total": n}, "fixture"


def op_tracking_error(inputs, config, work) -> tuple[dict, dict, str]:
    tr = trace.load(inputs, work, config)
    out = tracking.run(tr, config)
    rep = {"schema_version": "PhysDiagnosis.v1", "check": "tracking-error", "trace": _trace_info(tr)} | out
    return rep, {k: v for k, v in out["metrics"].items() if v is not None}, "sim"


def op_replay_compare(inputs, config, work) -> tuple[dict, dict, str]:
    roots = []
    for key in ("replay_a", "replay_b"):
        if key not in inputs:
            raise ValueError("要给 replay_a 与 replay_b 两个回放")
        roots.append(trace.unpack(inputs[key]["path"], Path(tempfile.mkdtemp(dir=work))))
    a, b = trace.load_replay(roots[0]), trace.load_replay(roots[1])
    out = compare.run(a, b, (roots[0], roots[1]), config)
    rep = {"schema_version": "PhysDiagnosis.v1", "check": "replay-compare"} | out
    return rep, {k: v for k, v in out["metrics"].items() if v is not None}, "sim"


def op_settle_check(inputs, config, work) -> tuple[dict, dict, str]:
    tr = trace.load(inputs, work, config)
    out = settle.run(tr, config)
    rep = {"schema_version": "PhysDiagnosis.v1", "check": "settle-check", "trace": _trace_info(tr)} | out
    return rep, out.get("metrics", {}), "sim"


def compact(rep: dict) -> dict:
    """给代理读的那一份：结论与证据位置，控制在几 KB；逐窗口的接触表等细节在 details 里。"""
    out = {k: v for k, v in rep.items() if k not in ("contacts", "groups", "trace", "phases", "per_phase", "failure_candidates")}
    if "trace" in rep:
        t = rep["trace"]
        out["trace"] = {k: t[k] for k in ("kind", "frames", "seconds", "evidence_kind", "dynamic")} | {
            "windows": [w["name"] for w in t["windows"]],
            "meta": {k: v for k, v in (t.get("meta") or {}).items() if k in ("task", "run", "iteration", "robot", "scene_id", "title", "variants")}}
    if "events" in out:
        out["events"] = [{k: e[k] for k in ("id", "status", "frame", "t", "window", "source_frame") if k in e} for e in out["events"]]
    if "forbidden" in out:
        out["forbidden"] = [{k: f[k] for k in ("id", "status", "frame", "t", "window", "source_frame", "frames_true", "frames", "touching", "why")
                             if k in f and f[k] not in (None, [])} for f in out["forbidden"]]
    if rep.get("contacts"):
        whole = [c for c in rep["contacts"] if c["window"] == "全程"]
        out["contact_fraction_overall"] = {c["pair"]: c["contact_fraction"] for c in whole}
    if rep.get("failure_candidates"):
        out["failure_candidates"] = rep["failure_candidates"][:4]
    if rep.get("per_phase"):
        out["per_phase"] = rep["per_phase"][:8]
    out["details"] = "逐窗口的接触比例、分组大小、阶段与轨迹信息在产物 details 里"
    return out


OPS = {"event-check": op_event_check, "spec-selftest": op_spec_selftest, "tracking-error": op_tracking_error,
       "replay-compare": op_replay_compare, "settle-check": op_settle_check}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="physdiag.adapter")
    ap.add_argument("op", choices=sorted(OPS))
    ap.add_argument("--input", required=True)
    a = ap.parse_args(argv)
    spec = json.loads(Path(a.input).read_text())
    out_dir = Path(spec["output_dir"])
    # 解压在这次运行自己的工作目录里（实验库所在的盘），用完就删：不往系统临时目录里留上百 MB 的副本
    work = out_dir.parent / "physdiag-unpacked"
    work.mkdir(parents=True, exist_ok=True)
    try:
        rep, metrics, evidence = OPS[a.op](spec["inputs"], spec.get("config") or {}, work)
    except ValueError as e:
        print(f"检查没有做成：{e}", file=sys.stderr)
        return 2
    finally:
        shutil.rmtree(work, ignore_errors=True)
    (out_dir / "report.json").write_text(json.dumps(compact(rep), ensure_ascii=False, separators=(",", ":"), default=float))
    (out_dir / "details.json").write_text(json.dumps(rep | {"schema_version": "PhysDiagnosisDetails.v1"}, ensure_ascii=False,
                                                     separators=(",", ":"), default=float))
    summary = {k: rep.get(k) for k in ("check",)} | {"earliest_failure": rep.get("earliest_failure"),
                                                      "spec": (rep.get("spec") or {}).get("id")}
    (out_dir / "outputs.json").write_text(json.dumps({
        "outputs": {"report": {"path": "report.json", "kind": "PhysDiagnosis", "summary": summary},
                    "details": {"path": "details.json", "kind": "PhysDiagnosisDetails"}},
        "metrics": {k: v for k, v in metrics.items() if isinstance(v, (int, float))},
        "metric_units": {k: ("mm" if k.endswith("_mm") or "_mm_" in k else "deg" if "deg" in k else "s" if k.endswith("_t") else "")
                         for k in metrics}, "evidence_kind": evidence}, ensure_ascii=False, default=float))
    return 0


if __name__ == "__main__":
    sys.exit(main())
