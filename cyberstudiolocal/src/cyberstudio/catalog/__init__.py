"""Awesome R2S2R 能力目录：阶段 → 能力 → 实现。

两类内容放在一起看，但来源不同，状态也分开标：
  收录的第三方技术   data/entries/ 里的条目，只是公开信息（做什么、在哪、什么许可），状态是 indexed（已收录）
  已登记的实现       算法登记表里的算法，状态从本机实验库的事实推出来，不手写：
                       integrated  已集成：登记了清单
                       ran         已运行：在这个实验库里成功执行过
                       verified    已验证：它的产物进入过正式评测（血缘下游有正式实现产出的评测报告），
                                   或者它本身就是成功运行过的正式评测实现

这个包不在正式算法的执行路径上（见 ops/__init__.py）。
"""
from __future__ import annotations

import json
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
STATUS_ZH = {"indexed": "已收录", "integrated": "已集成", "ran": "已运行", "verified": "已验证"}


def taxonomy() -> dict:
    return json.loads((DATA / "taxonomy.json").read_text())


def entries() -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted((DATA / "entries").rglob("*.json"))]


def _provider_status(store, p: dict) -> dict:
    ref = p["algo_ref"]
    runs = store.q1("SELECT COUNT(DISTINCT run_id) n FROM node_runs WHERE op=? AND status='succeeded' "
                    "AND COALESCE(cache_hit, 0)=0 AND reused_from IS NULL", (ref,))["n"]
    evaluated = False
    if runs:
        arts = store.q("SELECT a.artifact_id, a.kind FROM artifacts a JOIN node_runs n ON a.run_id=n.run_id AND a.node=n.node "
                       "WHERE n.op=? AND n.status='succeeded' ORDER BY a.created_at DESC LIMIT 20", (ref,))
        for a in arts:
            if p["formal"] and a["kind"] == "EvaluationReport":
                evaluated = True
                break
            for d in store.descendants(a["artifact_id"]):
                x = store.artifact(d)
                if x and x["kind"] == "EvaluationReport" and str((x.get("provenance") or {}).get("algorithm", "")).startswith("builtin."):
                    evaluated = True
                    break
            if evaluated:
                break
    status = "verified" if evaluated else ("ran" if runs else "integrated")
    return {"status": status, "succeeded_runs": int(runs), "runtime_registered": p["runtime"]["registered"]}


def view(svc, stage: str | None = None) -> dict:
    """目录视图：分类树里的每项能力，配上已登记的实现（状态由实验库推出）与收录的第三方技术。"""
    tax = taxonomy()
    known = {c["id"] for s in tax["stages"] for c in s["capabilities"]}
    by_cap: dict[str, list[dict]] = {}
    for e in entries():
        for c in e["capabilities"]:
            by_cap.setdefault(c, []).append(e)
    provs = {g["capability"]: g["providers"] for g in svc.capabilities()}
    stages = []
    for s in tax["stages"]:
        if stage and s["id"] != stage:
            continue
        caps = []
        for c in s["capabilities"]:
            caps.append(c | {"providers": [{k: p[k] for k in ("algo_ref", "namespace", "formal", "evidence_kind", "runtime")}
                                           | _provider_status(svc.store, p) for p in provs.get(c["id"], [])],
                             "entries": by_cap.get(c["id"], [])})
        stages.append({k: s[k] for k in ("id", "name_zh", "description_zh")} | {"capabilities": caps})
    outside = [{"capability": cap, "providers": [p["algo_ref"] for p in ps]} for cap, ps in sorted(provs.items())
               if cap and cap not in known and (not stage or cap.split("/")[0] == stage)]
    n_entries = len({e["id"] for s in stages for c in s["capabilities"] for e in c["entries"]})
    n_provs = sum(len(c["providers"]) for s in stages for c in s["capabilities"])
    return {"checked_at": tax.get("checked_at"), "stages": stages, "registered_outside_taxonomy": outside,
            "counts": {"capabilities": sum(len(s["capabilities"]) for s in stages), "entries": n_entries, "providers": n_provs,
                       "by_status": {st: sum(1 for s in stages for c in s["capabilities"] for p in c["providers"] if p["status"] == st)
                                     for st in ("integrated", "ran", "verified")}}}


def markdown(v: dict, generated_at: str = "") -> str:
    """把目录视图写成文档（docs/AWESOME_R2S2R.md 由它生成，不手工编辑）。"""
    c = v["counts"]
    out = ["# Awesome R2S2R：能力目录", "",
           "> 本文件由 `cyber catalog --markdown` 生成，不要手工编辑；数据在 `src/cyberstudio/catalog/data/`。",
           f"> 生成时间 {generated_at}。已登记实现的状态取自生成时这台机器的实验库。", "",
           f"分类树 {c['capabilities']} 项能力；收录的第三方技术 {c['entries']} 条；已登记的实现 {c['providers']} 个"
           f"（已验证 {c['by_status']['verified']}，已运行 {c['by_status']['ran']}，已集成 {c['by_status']['integrated']}）。", "",
           "## 状态怎么读", "",
           "| 状态 | 含义 | 从哪里来 |", "|---|---|---|",
           "| 已收录 | 只收录了公开信息：做什么、在哪里、什么许可。没有运行过，没有接入过 | 目录数据文件 |",
           "| 已集成 | 按平台的算法清单登记了，可以被发现和调用 | 算法登记表 |",
           "| 已运行 | 在这个实验库里成功执行过 | 运行记录 |",
           "| 已验证 | 它的产物进入过正式评测，或它本身是成功运行过的正式评测实现 | 产物血缘 |", "",
           "“已验证”说的是这个实现走通了平台的正式评测这一环，不表示结果好；结果要看对应的评测报告。", "",
           "许可一栏是 " + str(v.get("checked_at") or "") + " 逐条打开各仓库的许可文件核对的，读的是网页摘录，没有经过人工通读；"
           "代码与模型权重、资产的许可常常不同，见各条目的备注。**使用或再分发之前请以各项目自己的许可文件为准。**", ""]
    for s in v["stages"]:
        out += [f"## {s['name_zh']}（{s['id']}）", "", s["description_zh"], ""]
        for cap in s["capabilities"]:
            out += [f"### {cap['name_zh']} · `{cap['id']}`", "", cap["description_zh"], ""]
            if cap["providers"]:
                out += ["| 已登记的实现 | 状态 | 成功运行 | 执行环境 |", "|---|---|---|---|"]
                for p in cap["providers"]:
                    rt = p["runtime"]
                    where = "平台自身" if not rt["env"] else rt["env"] + (f"（{rt['host']}）" if rt["host"] else "") \
                        + ("" if rt["registered"] else "，未登记")
                    out.append(f"| `{p['algo_ref']}`{'（正式）' if p['formal'] else ''} | {STATUS_ZH[p['status']]} | "
                               f"{p['succeeded_runs']} 次 | {where} |")
                out.append("")
            if cap["entries"]:
                out += ["| 收录的第三方技术 | 许可 | 做什么 |", "|---|---|---|"]
                for e in cap["entries"]:
                    lic = e["license"]["spdx"] + ("" if e["license"]["verified"] else "（未核对）")
                    note = f" 备注：{e['license']['notes_zh']}" if e["license"]["notes_zh"] else ""
                    out.append(f"| [{e['name']}]({e['url']}) | {lic} | {e['summary_zh']}{note} |".replace("\n", " "))
                out.append("")
            if not cap["providers"] and not cap["entries"]:
                out += ["（还没有已登记的实现，也没有收录到合适的开源实现。）", ""]
    if v["registered_outside_taxonomy"]:
        out += ["## 已登记、但能力标识不在分类树里的实现", ""]
        out += [f"- `{x['capability']}`：{'、'.join('`' + p + '`' for p in x['providers'])}" for x in v["registered_outside_taxonomy"]]
        out.append("")
    return "\n".join(out)
