#!/usr/bin/env python3
"""RS-2（单指系统辨识，S2R 方法的仿真验证）的指纹：在新建的实验库里按固定顺序跑一遍，数值逐位记下来。

    .venv/bin/python scripts/rs2_fingerprint.py                                  # 跑一遍，打印指纹
    .venv/bin/python scripts/rs2_fingerprint.py --check tests/regression/rs2_golden.json       # 和金标准逐位比对
    .venv/bin/python scripts/rs2_fingerprint.py --write tests/regression/rs2_golden.json --repeat 3
        # 各在新的进程、新的实验库里跑 3 遍，全部逐位一致才写

固定顺序：init(种子 7) → 管线 B（默认参数）→ 留出设置 → E15（固定激励与主动激励，3 次探测，种子 0–2）。约 1.5 分钟，只用 CPU。
比对的是数值：各节点的指标、任务与名义孪生、每个产物的内容（去掉编号、时间与由它们算出来的字段）。
退出码：0 一致；1 不一致；3 执行环境与金标准不同，不能逐位比对。
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

# 由运行编号、时间或内容地址算出来的字段，每次都不同，不是结果：按产物类型逐个列出，不用通配。
DROP = {
    "ControllerPackage": ["version", "trained_on.twin"],
    "EvaluationReport": ["controller", "episodes[].trajectory_artifact"],
    "HoldoutReport": ["twin_candidate"],
    "FreezeManifest": ["candidate_id", "frozen_at", "items.*.artifact_id", "items.*.sha256"],
}
ID = re.compile(r"^(run|exp|cmp|cand|a)-[0-9a-z][0-9a-z-]*$")


def _drop(doc, path: str):
    head, _, rest = path.partition(".")
    if head.endswith("[]"):
        for x in doc.get(head[:-2]) or []:
            _drop(x, rest)
    elif head == "*":
        for x in doc.values():
            _drop(x, rest)
    elif rest:
        if isinstance(doc.get(head), dict):
            _drop(doc[head], rest)
    elif isinstance(doc, dict):
        doc.pop(head, None)


def _leftover_ids(x, path="") -> list[str]:
    """归一化之后还剩的编号：出现了说明 DROP 没列全，要补上，不能让它混进指纹。"""
    if isinstance(x, dict):
        return [p for k, v in x.items() for p in _leftover_ids(v, f"{path}.{k}") + ([f"{path}.{k}"] if ID.match(str(k)) else [])]
    if isinstance(x, list):
        return [p for i, v in enumerate(x) for p in _leftover_ids(v, f"{path}[{i}]")]
    return [f"{path}={x}"] if isinstance(x, str) and ID.match(x) else []


def _sha(x) -> str:
    return hashlib.sha256(json.dumps(x, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def artifact_value(store, aid: str):
    """一个产物的内容指纹：数组逐个记类型、形状与摘要；JSON 去掉 DROP 里的字段之后记摘要。"""
    import numpy as np
    a = store.artifact(aid)
    if a["media_type"] == "application/x-npz":
        arrays = {k: [str(v.dtype), list(v.shape), hashlib.sha256(np.ascontiguousarray(v).tobytes()).hexdigest()[:16]]
                  for k, v in sorted(store.read_npz(aid).items())}
        return {"kind": a["kind"], "evidence": a["evidence_kind"], "arrays": arrays}
    if a["media_type"] == "application/json":
        doc = store.read_json(aid)
        for p in DROP.get(a["kind"], []):
            _drop(doc, p)
        left = [p for p in _leftover_ids(doc) if "twin_base" not in p and "base_twin" not in p and ".parent" not in p]
        if left:
            raise RuntimeError(f"{a['kind']} 里还有没去掉的编号：{left[:5]}（补进 DROP）")
        return {"kind": a["kind"], "evidence": a["evidence_kind"], "content": _sha(doc)}
    return {"kind": a["kind"], "evidence": a["evidence_kind"], "bytes": a["sha256"][:16]}


def run_value(store, rid: str) -> dict:
    res = store.run(rid)["result"] or {}
    if res.get("status") != "succeeded":
        raise RuntimeError(f"运行 {rid} 没有成功：{res.get('status')} {res.get('failure')}")
    return {"metrics": res["metrics"], "outputs": {n: artifact_value(store, aid) for n, aid in sorted(res["outputs"].items())}}


def key_numbers(store, rid: str) -> dict:
    """给人看的关键数值（和上面的指纹重复一部分，用来看差多少）。"""
    out = {}
    for name, aid in sorted((store.run(rid)["result"]["outputs"]).items()):
        a = store.artifact(aid)
        if a["kind"] == "FitReport":
            d = store.read_json(aid)
            out[name] = {"fit_params": dict(zip(d["fitted"], (d["params"][k] for k in d["fitted"]))), "std": d["std"],
                         "nfev": d["nfev"], "residual_scale": d["identifiability"]["residual_scale"]}
        elif a["kind"] == "TwinSpec":
            out[name] = {"params": store.read_json(aid)["params"]}
        elif a["kind"] == "HoldoutReport":
            d = store.read_json(aid)
            out[name] = {"base_rmse": d["base"]["rmse"], "candidate_rmse": d["candidate"]["rmse"],
                         "relative_improvement": d["relative_improvement"], "accept": d["accept"]}
        elif a["kind"] == "EvaluationReport":
            d = store.read_json(aid)
            out[name] = {"success_rate": d["success_rate"], "n_valid": d["n_valid"],
                         "episodes": [[e["pair_key"], e["result"], e["metrics"]["rmse_rad"], e["metrics"]["lag_ms"]]
                                      for e in d["episodes"]]}
        elif a["kind"] == "ProbeSet":
            out[name] = {"probes": [p["probe_id"] for p in store.read_json(aid)["probes"]]}
    return out


def report_numbers(rep: dict) -> dict:
    """E15 报告的数值：去掉运行与产物编号，运行按（组、种子）排好序。"""
    return {"complete": rep["complete"],
            "arms": [{"arm": a["arm"], "metrics": a["metrics"]} for a in rep["arms"]],
            "runs": sorted([r["arm"], r["seed"], r["status"]] for r in rep["runs"])}


def fingerprint() -> dict:
    with tempfile.TemporaryDirectory(prefix="rs2-") as td:
        os.environ["CYBER_HOME"] = str(Path(td) / "var")
        os.environ["CYBER_VAULT"] = str(Path(td) / "vault")
        for k in ("CYBER_ROLE", "CYBER_TOKEN", "CYBER_SESSION", "CYBER_STRICT_TOKENS", "CYBER_ROOT"):
            os.environ.pop(k, None)
        sys.path.insert(0, str(REPO / "src"))
        from cyberstudio.config import environment_lock
        from cyberstudio.seed import ensure_tokens
        from cyberstudio.service import Cyber
        from singlefinger import pipelines
        ensure_tokens()
        plat = Cyber(role="platform", session="rs2")
        plat.init(seed=7)
        cs = Cyber(role="researcher", session="rs2", store=plat.store)
        st = cs.store
        b = cs.run(pipelines.pipeline_b())
        h = cs.run(pipelines.holdout_setup())
        for r in (b, h):
            if (r.get("result") or {}).get("status") != "succeeded":
                raise RuntimeError(f"运行没有成功：{r.get('status')} {r.get('errors') or (r.get('result') or {}).get('failure')}")
        hold = h["result"]["outputs"]["holdout_obs.observations"]
        e = cs.experiment(pipelines.e15_experiment(hold, budget_probes=3, seeds=[0, 1, 2]))
        runs = {"pipeline_b": b["run_id"], "holdout_setup": h["run_id"]}
        for r in st.runs(limit=200):
            if r["experiment_id"]:
                runs[f"e15/{r['arm']}/{r['seed']}"] = r["run_id"]
        out = {"stack": "RS-2", "env": {k: v for k, v in environment_lock().items() if k != "cyberstudio"},
               "task_digests": {t["task_id"]: t["_digest"] for t in st.tasks()},
               "nominal_twin": st.get_ref("twin/finger-v1")["artifact_id"],
               "runs": {k: run_value(st, rid) for k, rid in sorted(runs.items())},
               "key": {k: key_numbers(st, rid) for k, rid in sorted(runs.items())},
               "e15_report": report_numbers(e["report"])}
        st.close()
    return json.loads(json.dumps(out))          # 浮点按 repr 往返，逐位保留


def differences(a, b, path="") -> list[str]:
    if type(a) is not type(b):
        return [f"{path}: {a!r} → {b!r}"]
    if isinstance(a, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append(f"{path}.{k}: {'金标准里没有' if k not in a else '这次没有'}")
            else:
                out += differences(a[k], b[k], f"{path}.{k}")
        return out
    if isinstance(a, list):
        if len(a) != len(b):
            return [f"{path}: 长度 {len(a)} → {len(b)}"]
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in differences(x, y, f"{path}[{i}]")]
    return [] if json.dumps(a) == json.dumps(b) else [f"{path}: {a!r} → {b!r}"]


VALUES = ("task_digests", "nominal_twin", "runs", "key", "e15_report")


def _fresh() -> dict:
    """在新的进程里跑一遍，避免前一遍留下的模块状态影响结果。"""
    r = subprocess.run([sys.executable, str(Path(__file__).resolve())], capture_output=True, text=True, timeout=1800)
    if r.returncode != 0:
        raise RuntimeError(f"跑 RS-2 失败：{r.stderr[-3000:]}")
    return json.loads(r.stdout)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="RS-2 的指纹与金标准")
    ap.add_argument("--check", type=Path, default=None, help="和这份金标准逐位比对")
    ap.add_argument("--write", type=Path, default=None, help="写成金标准（要 --repeat 遍都逐位一致）")
    ap.add_argument("--repeat", type=int, default=3)
    a = ap.parse_args(argv)
    if a.write:
        rows = [_fresh() for _ in range(max(2, a.repeat))]
        for i, r in enumerate(rows[1:], 2):
            d = differences(rows[0], r)
            if d:
                print(f"✗ 第 1 遍和第 {i} 遍不一致，不写：\n  " + "\n  ".join(d[:20]), file=sys.stderr)
                return 1
        commit = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        doc = {"stack": "RS-2", "what": "scripts/rs2_fingerprint.py：init(种子 7) → 管线 B → 留出设置 → E15（3 次探测，种子 0–2）",
               "verified": {"date": dt.date.today().isoformat(), "commit": commit,
                            "repeats": len(rows), "note": f"在新的进程、新的实验库里各跑一遍，{len(rows)} 遍逐位一致"}} | rows[0]
        a.write.parent.mkdir(parents=True, exist_ok=True)
        a.write.write_text(json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
        print(f"✓ {len(rows)} 遍逐位一致，写好金标准 {a.write}")
        return 0
    if a.check:
        gold = json.loads(a.check.read_text())
        cur = fingerprint()
        env = differences(gold["env"], cur["env"], "环境")
        d = differences({k: gold[k] for k in VALUES}, {k: cur[k] for k in VALUES})
        if env:
            print("执行环境与金标准不同，不能逐位比对（环境变了的等价标准还没定，docs/M1_DESIGN.md 的 M1-10）：\n  "
                  + "\n  ".join(env) + (f"\n  另外数值有 {len(d)} 处不同" if d else "\n  数值仍逐位相同"), file=sys.stderr)
            return 3
        if d:
            print(f"✗ 和金标准不一致，{len(d)} 处：\n  " + "\n  ".join(d[:40]), file=sys.stderr)
            return 1
        print("✓ 和金标准逐位一致")
        return 0
    print(json.dumps(fingerprint(), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
