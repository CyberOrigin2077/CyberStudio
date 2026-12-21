"""Research Memory（A07 / S03）：假设、发现、失败、知识、流程；结论分“已观察 / 待验证假设 / 经对照支持”。

结论门槛（supported / refuted）：
- 假设在登记时**预先声明主张**：claim = {metric, direction ∈ increase|decrease}，之后不可改；
- 证据必须是有效（valid）且非平凡的对照（两份不同运行、确有声明的干预差异、固定了协议要素），或含有效配对的完成实验；
- 被引用指标须由正式算法（builtin.*）产出，证据类型为 sim/real，且不含合成（fixture）血缘；
- 所有有效配对的差值方向都与主张一致 → 可标 supported；都相反 → 可标 refuted；否则只能标 inconclusive；
- 主张的指标有逐回合数据时（两次运行按同一批回合配对），还要求配对差值的 95% 区间整个落在主张方向一侧：
  回合之间波动大的任务上，均值差为正不等于改动有效；区间跨过 0 只能标 inconclusive；
- 证据用的那份报告没有作废，也追得到上游；只是命名版本前移，不妨碍；
- 同一个人的多个代理、多个会话共享研究记忆：哪个会话都能改状态、补链接，谁改的记在条目的历史里。门槛对谁都一样。

下过的结论不改。它的依据后来作废了、有了新版本、或者追不到了，读取时算出来另外标明（evidence_status）。
"""
from __future__ import annotations

import json

from .config import Principal
from .ids import new_id, utcnow
from .security import check

KINDS = ("hypothesis", "finding", "failure", "knowledge", "procedure", "note", "question", "lesson")   # lesson：结构化的研究经验（lessons.py）
STATUSES = ("open", "observed", "hypothesis", "supported", "refuted", "inconclusive", "superseded")
EVIDENCE_REQUIRED = ("supported", "refuted")
ESSENTIAL_FIXED = {"task", "scorer", "robot", "hardware", "budget"}
# 依据现在怎么样，从轻到重：一条结论有几份依据时取最重的
EVIDENCE_STATUS = {"valid": "有效", "newer_version": "依据有新版本", "untraceable": "不可追溯", "needs_review": "待复核"}
_MEANS = {"ref_advanced": "newer_version", "untraceable": "untraceable", "invalidated": "needs_review"}      # 原因 → 状态
REPORT_KINDS = ("ComparisonReport", "ExperimentReport")
PLATFORM_KEYS = ("report_artifact", "replaces")         # 依据里由平台写的两项，调用方给的不算


class MemoryError(ValueError):
    pass


def add(store, principal: Principal, kind: str, title: str, body: str = "", *, links: dict | None = None,
        tags: list[str] | None = None, status: str | None = None, claim: dict | None = None) -> dict:
    check(store, principal, "memory.write")
    if kind not in KINDS:
        raise MemoryError(f"kind 需为 {KINDS}")
    status = status or {"hypothesis": "hypothesis", "finding": "observed", "failure": "observed",
                        "question": "open"}.get(kind, "observed")
    if status in EVIDENCE_REQUIRED:
        raise MemoryError("新条目不能直接标记为 supported/refuted；先登记，再用 set_status 附对照证据")
    links = dict(links or {})
    if claim is not None:
        if not isinstance(claim, dict) or not claim.get("metric") or claim.get("direction") not in ("increase", "decrease"):
            raise MemoryError("claim 需为 {metric: <指标名>, direction: increase|decrease}")
        links["claim"] = {"metric": claim["metric"], "direction": claim["direction"], "registered_at": utcnow()}
    item = {"item_id": new_id("mem"), "kind": kind, "title": title, "body": body, "status": status,
            "links": links, "tags": tags or [], "session": principal.session, "principal": principal.name,
            "created_at": utcnow()}
    store.put_memory(item, principal.name, {"op": "create"})
    return store.memory_item(item["item_id"])


def _metric_match(key: str, metric: str) -> bool:
    return key == metric or key.endswith("/" + metric)


def _formal_evidence(ev: dict | None) -> tuple[bool, str]:
    if not ev:
        return False, "缺少该指标的证据记录"
    if ev.get("kind") not in ("sim", "human", "real"):
        return False, f"证据类型为 {ev.get('kind')}（合成/替身不能支撑研究结论）"
    if ev.get("fixture_lineage"):
        return False, "指标链路含合成（fixture）输入"
    if not str(ev.get("algorithm", "")).startswith("builtin."):
        return False, f"指标不是由正式算法产出（{ev.get('algorithm') or '未知'}）"
    return True, "ok"


def _check_comparison(store, c: dict, metric: str) -> tuple[list[float], str | None, dict | None]:
    """返回（差值列表, 错误, 逐回合配对统计）。最后一项只在主张的指标有逐回合数据时存在。"""
    if not c["valid"]:
        return [], "对照无效（仅描述性并列），不能支撑结论", None
    if why := _unusable(store, c["report_artifact"]):
        return [], why, None
    rep = store.read_json(c["report_artifact"])
    if rep.get("run_a") == rep.get("run_b"):
        return [], "自身对照不构成证据", None
    if not rep.get("diffs"):
        return [], "两次运行没有任何干预差异", None
    missing = ESSENTIAL_FIXED - set(rep.get("fixed") or [])
    if missing:
        return [], f"对照未固定协议要素 {sorted(missing)}", None
    for rows_ in (rep.get("sections") or {}).values():
        for r in rows_:
            if _metric_match(r["metric"], metric):
                for side in ("a", "b"):
                    ok, why = _formal_evidence((r.get("evidence") or {}).get(side))
                    if not ok:
                        return [], f"{side} 侧：{why}", None
                if r.get("delta") is None:
                    return [], "该指标没有可配对差值", None
                return [float(r["delta"])], None, r.get("paired")
    return [], f"对照中没有主张的指标 {metric}", None


def _deltas(rep: dict, metric: str) -> list[float]:
    """实验报告里一项指标的全部有效配对差值。"""
    return [float(d) for arm in rep.get("arms", []) for m in arm.get("metrics", []) if _metric_match(m["metric"], metric)
            for d in m.get("delta", []) if isinstance(d, (int, float))]


def _check_experiment(store, exp: dict, metric: str) -> tuple[list[float], str | None]:
    if exp["status"] != "complete":
        return [], "实验尚未完成"
    missing = ESSENTIAL_FIXED - set((exp.get("spec") or {}).get("fixed") or [])
    if missing:
        return [], f"实验未固定协议要素 {sorted(missing)}"
    if why := _unusable(store, exp["report_artifact"]):
        return [], why
    rep = store.read_json(exp["report_artifact"])
    for arm in rep.get("arms", []):
        for pair in arm.get("pairs", []):
            if not pair.get("valid"):
                continue
            for run_id in (pair["run_a"], pair["run_b"]):
                me = ((store.run(run_id) or {}).get("result") or {}).get("metric_evidence") or {}
                hit = next((v for k, v in me.items() if _metric_match(k, metric)), None)
                ok, why = _formal_evidence(hit)
                if not ok:
                    return [], f"{run_id}：{why}"
    deltas = _deltas(rep, metric)
    if not deltas:
        return [], f"实验中没有主张指标 {metric} 的有效配对差值"
    return deltas, None


def set_status(store, principal: Principal, item_id: str, status: str, *, evidence: dict | None = None,
               note: str = "") -> dict:
    check(store, principal, "memory.write")
    item = store.memory_item(item_id)
    if not item:
        raise MemoryError(f"条目 {item_id} 不存在")
    if status not in STATUSES:
        raise MemoryError(f"status 需为 {STATUSES}")
    ev = {k: v for k, v in (evidence or {}).items() if k not in PLATFORM_KEYS}
    cid, eid = ev.get("comparison_id"), ev.get("experiment_id")
    src = store.comparison(cid) if cid else store.experiment(eid) if eid else None        # 依据引用的对照或实验
    if status in EVIDENCE_REQUIRED:
        claim = (item.get("links") or {}).get("claim")
        if not claim:
            raise MemoryError("结论需经对照支持：该条目登记时没有预先声明主张（claim: metric + direction）")
        paired = None
        if not (cid or eid):
            deltas, err = [], "需要 comparison_id 或 experiment_id 作为证据"
        elif src is None:
            deltas, err = [], f"对照 {cid} 不存在" if cid else f"实验 {eid} 不存在"
        elif cid:
            deltas, err, paired = _check_comparison(store, src, claim["metric"])
        else:
            deltas, err = _check_experiment(store, src, claim["metric"])
        if err:
            raise MemoryError(f"结论需经对照支持：{err}")
        sign = 1 if claim["direction"] == "increase" else -1
        agree = all(d * sign > 0 for d in deltas)
        oppose = all(d * sign < 0 for d in deltas)
        if status == "supported" and not agree:
            raise MemoryError(f"证据与主张方向不一致（{claim['metric']} 应 {claim['direction']}，差值 {deltas}）；"
                              "可标 refuted（若全部相反）或 inconclusive")
        if status == "refuted" and not oppose:
            raise MemoryError(f"证据并非一致地反驳主张（差值 {deltas}）；请标 inconclusive")
        ci = (paired or {}).get("ci95")
        if ci is not None:
            lo, hi = float(ci[0]) * sign, float(ci[1]) * sign
            want = 1 if status == "supported" else -1
            if not (lo * want > 0 and hi * want > 0):
                raise MemoryError(f"逐回合配对差值的 95% 区间 [{ci[0]:.4g}, {ci[1]:.4g}]（{paired['n']} 个回合）"
                                  f"没有整个落在{'主张' if want > 0 else '与主张相反'}的方向一侧：证据不足，请标 inconclusive")
        ev |= {"deltas": deltas} | ({"paired": paired} if paired else {})
    links = dict(item["links"])
    if ev:
        if src and src["report_artifact"]:
            ev["report_artifact"] = src["report_artifact"]            # 就是这一份：实验以后会换报告
        # 已经作废、追不到的旧依据，由这次的依据接替：重新下过结论，就不再因为它们待复核（它们仍留在条目里）
        if gone := [i for i, d in enumerate(_cited(store, item)) if d["status"] in ("untraceable", "needs_review")]:
            ev["replaces"] = gone
        links["evidence"] = [*_listed(links.get("evidence")), ev]
    upd = {k: item[k] for k in ("item_id", "kind", "title", "body", "session", "principal", "created_at")}
    upd.update(status=status, links=links, tags=item["tags"])
    store.put_memory(upd, principal.name, {"op": "status", "from": item["status"], "to": status, "note": note,
                                           "evidence": ev or None})
    return store.memory_item(item_id)


def link(store, principal: Principal, item_id: str, **links) -> dict:
    check(store, principal, "memory.write")
    item = store.memory_item(item_id)
    if not item:
        raise MemoryError(f"条目 {item_id} 不存在")
    if "claim" in links:
        raise MemoryError("claim 只能在登记时声明，不能事后修改")
    merged = dict(item["links"])
    for k, v in links.items():
        merged.setdefault(k, [])
        merged[k] = sorted(set(merged[k]) | set(v if isinstance(v, list) else [v]))
    upd = {k: item[k] for k in ("item_id", "kind", "title", "body", "status", "session", "principal", "created_at")}
    upd.update(links=merged, tags=item["tags"])
    store.put_memory(upd, principal.name, {"op": "link", "links": links})
    return store.memory_item(item_id)


# ---------------------------------------------------------------- 依据的有效性：读取时算，不写回
def reason_text(r: dict) -> str:
    """过期或不可追溯的一条原因，写成一句话。作废与命名版本前移是两回事，说法分开。"""
    if r["type"] == "invalidated":
        return f"{'' if r['self'] else '上游'}产物 {r['artifact_id']} 已作废：{r['reason']}"
    if r["type"] == "ref_advanced":
        return f"命名版本 {r['ref']} 已从 v{r['used_version']} 前移到 v{r['head_version']}（没有作废）"
    return r["reason"]


def _worst(statuses) -> str:
    return max(statuses, key=list(EVIDENCE_STATUS).index, default="valid")


def _judge(store, aid: str | None, missing: str = "没有报告") -> dict:
    """一份报告（或直接挂的产物）现在怎么样。aid 为空表示没找到是哪一份，missing 说明为什么。"""
    art, bad = store.artifact(aid) if aid else None, []
    if art is None:
        bad.append(f"产物 {aid} 的登记不在了" if aid else missing)
    elif art["kind"] in REPORT_KINDS:
        ok, why = store.verify_artifact(aid)
        if not ok:
            bad.append(f"报告的{why}")
        if not store.parents(aid):
            bad.append("报告没有登记上游血缘，它用到的产物作废了也传不到这里")
    elif not store.cas.path_for(art["sha256"]).exists():              # 直接挂的产物可能很大，只看文件在不在
        bad.append("产物的文件缺失")
    reasons = [{"type": "untraceable", "reason": x} for x in bad] + (store.staleness(aid) if aid else [])
    status = _worst(_MEANS[r["type"]] for r in reasons)
    return {"status": status, "label": EVIDENCE_STATUS[status], "reasons": reasons}


def _unusable(store, aid: str | None) -> str | None:
    """一份报告现在不能拿来下结论的原因；能用是 None（只是命名版本前移，能用）。"""
    j = _judge(store, aid)
    why = "；".join(reason_text(r) for r in j["reasons"])
    if j["status"] == "needs_review":
        return f"依据的报告 {aid} 已经作废（{why}），请重新做一次对照"
    if j["status"] == "untraceable":
        return f"依据不可追溯（{why}），请重新做一次对照，或请平台补录血缘（cyber --as platform lineage-backfill）"
    return None


def _listed(v) -> list:
    return v if isinstance(v, list) else [v] if v else []


def _report_used(store, ev: dict, metric: str | None, at: str | None) -> tuple[str | None, str]:
    """一份依据当时用的是哪一份报告：（产物编号, 没找到的原因）。只认确定的那一份，不拿现在的最新报告顶替。"""
    if ev.get("report_artifact"):                         # 下结论时记下的
        return ev["report_artifact"], ""
    if ev.get("comparison_id"):                           # 一次对照只有一份报告
        return (store.comparison(ev["comparison_id"]) or {}).get("report_artifact"), "对照的记录里没有报告"
    if not ev.get("experiment_id"):
        return None, "没有写明依据的是哪次对照或哪个实验"
    # 实验每生成一次报告就换一份：取下结论之前最后生成的那一份，里面的差值还要和依据记下的一样
    if not at:
        return None, "变更日志里没有记下这份依据，不知道结论是什么时候下的"
    head = ev["experiment_id"] + ":"
    r = store.q1("SELECT artifact_id FROM artifacts WHERE kind='ExperimentReport' AND run_id='' AND substr(output_name, 1, ?)=? "
                 "AND created_at<=? ORDER BY created_at DESC, rowid DESC LIMIT 1", (len(head), head, at))
    if r is None:
        return None, "找不到下结论之前生成的实验报告"
    ok, why = store.verify_artifact(r["artifact_id"])
    if not ok:
        return None, f"下结论之前最后生成的实验报告，{why}"
    if not (metric and ev.get("deltas")):
        return None, "依据里没有记下差值，核对不了用的是哪一份实验报告"
    if _deltas(store.read_json(r["artifact_id"]), metric) != ev["deltas"]:
        return None, "下结论之前最后生成的实验报告，里面的差值与依据记下的对不上"
    return r["artifact_id"], ""


def _recorded_at(store, item_id: str, evs: list) -> list[str | None]:
    """每份依据是什么时候写进条目的：变更日志里写下它的那一次（写过两次一样的，按先后对应）。"""
    log = [(r["at"], json.loads(r["change_json"] or "{}").get("evidence"))
           for r in store.q("SELECT at, change_json FROM memory_log WHERE item_id=? ORDER BY id", (item_id,))]
    out = []
    for ev in evs:
        k = next((k for k, (_, x) in enumerate(log) if x == ev), None)
        out.append(log.pop(k)[0] if k is not None else None)
    return out


def _cited(store, item: dict) -> list[dict]:
    """条目下结论时记下的每一份依据，现在怎么样。"""
    links = item.get("links") or {}
    evs, claim = _listed(links.get("evidence")), links.get("claim")
    metric = claim.get("metric") if isinstance(claim, dict) else None
    ids = ("comparison_id", "experiment_id", "report_artifact")
    out: list[dict] = []
    for ev, at in zip(evs, _recorded_at(store, item["item_id"], evs) if evs else []):
        if not isinstance(ev, dict) or not all(isinstance(ev.get(k) or "", str) for k in ids):
            ev = {}                                       # 登记时随手写进 links 的，认不出来
        aid, missing = _report_used(store, ev, metric, at)
        for i in _listed(ev.get("replaces")):
            if isinstance(i, int) and 0 <= i < len(out):
                out[i]["replaced"] = True
        out.append({k: ev[k] for k in ids[:2] if ev.get(k)} | {"report_artifact": aid} | _judge(store, aid, missing))
    return out


def cited_artifacts(store, item: dict) -> set[str]:
    """条目的依据用到的产物：下结论时的报告，与直接挂的产物。"""
    st = evidence_status(store, item) or {"details": []}
    return {d.get("artifact_id") or d["report_artifact"] for d in st["details"] if not d.get("replaced")} - {None}


def evidence_status(store, item: dict) -> dict | None:
    """条目的依据现在还站不站得住：{status, label, details}；没有依据的条目（假设、备注等）是 None。

    只说明依据后来怎么了（EVIDENCE_STATUS），不改条目的状态与结论。details 每份依据一条：用的是哪一份报告（report_artifact）、
    现在怎么样、为什么；links.artifacts 里直接挂的产物也算（artifact_id）。status 取最重的；重新下结论时已经被新依据接替的
    （replaced）只列出来，不算。"""
    attached = [a for a in _listed((item.get("links") or {}).get("artifacts")) if a and isinstance(a, str)]
    details = _cited(store, item) + [{"artifact_id": a} | _judge(store, a) for a in attached]
    if not details:
        return None
    status = _worst(d["status"] for d in details if not d.get("replaced"))
    return {"status": status, "label": EVIDENCE_STATUS[status], "details": details}
