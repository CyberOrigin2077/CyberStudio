"""给没有登记上游血缘的旧报告（对照报告、实验报告）补血缘：补上以后，作废一个产物才传得到它们。

只补能可靠还原的：报告里写着的运行都还在、都已结束，报告生成之后没有再跑过；报告里记的数值与运行现在的结果逐项一致；
这些运行的输出产物都还在。有一条不满足，这份报告就一条也不补，说明原因。不拿运行后来的结果、实验的最新报告、命名版本的
最新产物顶替。写法与新报告登记的一样（experiments._upstream）。
"""
from __future__ import annotations

from datetime import datetime
from functools import lru_cache
from typing import Any, Callable, Iterator

from .config import Principal
from .experiments import _metric_ev, _metric_lookup, _upstream
from .memory import REPORT_KINDS
from .runner import TERMINAL


class Unrestorable(Exception):
    """这份报告的上游不能可靠还原；内容是原因。"""


def run(store, principal: Principal, *, apply: bool = False) -> dict:
    """逐份核对没有上游血缘的报告，apply 才写（权限由服务层查）。
    reports 每份一条：来自哪些运行（runs）、补几条（edges）、不能补的原因（problem，空的就是能补）。"""
    rows = store.q("SELECT artifact_id FROM artifacts a WHERE kind IN (?,?) AND run_id='' AND NOT EXISTS "
                   "(SELECT 1 FROM lineage WHERE child=a.artifact_id) ORDER BY created_at, rowid", REPORT_KINDS)
    intact = lru_cache(maxsize=None)(store.verify_artifact)        # 几份报告常用到同一批产物，文件只校验一次
    reports = []
    for r in rows:
        art = store.artifact(r["artifact_id"])
        doc = {k: art[k] for k in ("artifact_id", "kind", "output_name", "created_at")} | {"runs": [], "edges": 0, "problem": ""}
        try:
            doc["runs"], parents = upstream_of(store, art, intact)
            doc["edges"] = len(parents)
            if apply:
                _write(store, principal, doc, parents)
        except Unrestorable as e:
            doc["problem"] = str(e)
        reports.append(doc)
    return {"applied": apply, "reports": reports}


def _write(store, principal: Principal, doc: dict, parents: dict[str, str]) -> None:
    aid = doc["artifact_id"]
    with store.tx() as c:
        if store.parents(aid):                # 核对的这会儿，别的进程已经补过了
            return
        for role, parent in parents.items():
            c.execute("INSERT INTO lineage(child,parent,role) VALUES(?,?,?)", (aid, parent, role))
        store.log_access(principal, "lineage.backfill", aid, True, f"来自运行 {'、'.join(doc['runs'])}；{len(parents)} 条")


# ---------------------------------------------------------------- 核对与还原
def upstream_of(store, art: dict, intact: Callable[[str], tuple[bool, str]]) -> tuple[list[str], dict[str, str]]:
    """一份旧报告的上游：（来自哪些运行, 角色 → 产物）。不能可靠还原就抛 Unrestorable。intact 校验一个产物。"""
    ok, why = intact(art["artifact_id"])
    if not ok:
        raise Unrestorable(f"报告的{why}")
    try:
        rep = store.read_json(art["artifact_id"])
        used, named = _runs_in(art["kind"], rep)
        runs = {rid: store.run(rid) for rid in named}
        for rid, row in runs.items():
            _must_be_settled(rid, row, art["created_at"])
        for rid, what, then, now in _figures(art["kind"], rep, runs):
            if then != now:
                raise Unrestorable(f"运行 {rid} 的{what}，报告里是 {then}，现在是 {now}")
    except (KeyError, TypeError, AttributeError, ValueError):
        raise Unrestorable("报告的内容认不出来") from None
    for rid in used.values():
        outputs = (runs[rid]["result"] or {}).get("outputs") or {}
        if not outputs and runs[rid]["status"] == "succeeded":
            raise Unrestorable(f"运行 {rid} 没有登记输出产物")
        for key, aid in outputs.items():
            ok, why = intact(aid)
            if not ok:
                raise Unrestorable(f"运行 {rid} 的产物 {key}（{aid}）：{why}")
    parents, _ = _upstream(store, {prefix: runs[rid] for prefix, rid in used.items()})
    if not parents:
        raise Unrestorable("这些运行都没有输出产物")
    return sorted(set(used.values())), parents


def _runs_in(kind: str, rep: dict) -> tuple[dict[str, str], set[str]]:
    """报告用到的运行（血缘角色的前缀 → 运行编号，与新报告的写法一样），与它提到的全部运行。"""
    if kind == "ComparisonReport":
        used = {"a": rep["run_a"], "b": rep["run_b"]}
        return used, set(used.values())
    used = {rid: rid for arm in rep["arms"] for p in _paired(arm) for rid in (p["run_a"], p["run_b"])}
    return used, set(used) | {x["run_id"] for x in rep["runs"]}


def _paired(arm: dict) -> list[dict]:
    return [p for p in arm["pairs"] if p.get("status") != "missing"]


def _when(ts: str | None) -> datetime | None:
    try:
        t = datetime.fromisoformat(ts or "")
    except ValueError:
        return None
    return t if t.tzinfo else None


def _must_be_settled(rid: str, row: dict | None, made: str) -> None:
    """运行要还在、已经结束，而且结束得不晚于报告生成：之后重试过的，结果已经不是当时那一份。"""
    if row is None:
        raise Unrestorable(f"运行 {rid} 不在了")
    if row["status"] not in TERMINAL:
        raise Unrestorable(f"运行 {rid} 还没有结束")
    ended, made_at = _when(row["ended_at"]), _when(made)
    if ended is None or made_at is None:
        raise Unrestorable(f"运行 {rid} 没有记下结束时间")
    if ended > made_at:
        raise Unrestorable(f"运行 {rid} 在报告生成之后才结束（{row['ended_at']}），现在的结果不是报告当时看到的那一份")


def _figures(kind: str, rep: dict, runs: dict[str, dict]) -> Iterator[tuple[str, str, Any, Any]]:
    """报告里记下的、能和运行现在的结果核对的每一项：（运行, 什么, 报告里的, 现在的）。"""
    if kind == "ComparisonReport":
        for side in ("a", "b"):
            rid = rep[f"run_{side}"]
            yield rid, "证据类型", rep["evidence"][side], runs[rid]["evidence_kind"]
            for r in (r for rows in rep["sections"].values() for r in rows):
                yield rid, f"指标 {r['metric']}", r[side], _metric_lookup(runs[rid]["result"], r["metric"])
                yield rid, f"指标 {r['metric']} 的证据", r["evidence"][side], _metric_ev(runs[rid], r["metric"])
        return
    for x in rep["runs"]:
        yield x["run_id"], "状态", x["status"], runs[x["run_id"]]["status"]
    for arm in rep["arms"]:
        for m in arm["metrics"]:
            pairs = _paired(arm)
            if len(m["a"]) != len(pairs):          # 没有声明指标的实验：两边都没有这项指标的配对不占位
                pairs = [p for p in pairs if any(_metric_lookup(runs[p[x]]["result"], m["metric"]) is not None for x in ("run_a", "run_b"))]
            if not len(m["a"]) == len(m["b"]) == len(pairs):
                raise Unrestorable(f"指标 {m['metric']} 的数值与配对数对不上，没法核对")
            for side in ("a", "b"):
                for p, v in zip(pairs, m[side]):
                    rid = p[f"run_{side}"]
                    yield rid, f"指标 {m['metric']}", v, _metric_lookup(runs[rid]["result"], m["metric"])
