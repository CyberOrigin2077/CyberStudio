"""研究经验（CyberMemory 里结构化的那一部分）：从真实研究里蒸馏出来、以后的研究团队查得到、用得上的经验卡片。

一条经验 = 研究记忆里的一条 kind=lesson 的条目，结构化的内容（LessonCard，schemas/records.py）在 links.lesson 里：
来源与证据、适用的任务/机器人/场景、触发现象、最早的失败事件、原因假设、人的关键判断、能自动化的检查、最低成本的验证、
推荐的做法与边界、反例与副作用、要协作的角色、来源处的有效性。

- **不是结论**：历史研究里的结论在这里只是经验与假设，条目状态是 observed（来源处观察到的）；supported / refuted 仍只按研究记忆的
  证据门槛产生（memory.py），平台不因为导入了一条经验就认为它成立。
- **不重复**：同一条经验（lesson_id + version）重复导入不出第二条；同一个版本号对应两份不同的内容会被拒绝，改了内容就升版本，
  新版本登记后旧版本标 superseded（旧的仍查得到）。
- **用过就留痕**：团队回报里的 lessons_used（helped / no_effect / not_applicable / contradicted / considered）记进 lesson_uses，
  每条经验带着“在哪些项目里用过、管不管用”一起被查到。被证明不适用的经验不会被删，只是带着这些记录。
"""
from __future__ import annotations

import re

from pydantic import ValidationError

from . import memory
from .config import Principal
from .ids import digest, utcnow
from .schemas import LessonCard, field_errors
from .security import check

KIND = "lesson"
VERDICTS = ("helped", "no_effect", "not_applicable", "contradicted", "considered")
CARD_CHARS = 220            # 卡片里每个字段最多多少字：要全文用 memory_search 带 item_id


class LessonError(ValueError):
    pass


def parse(doc: dict) -> dict:
    try:
        return LessonCard.model_validate(doc).model_dump(mode="json")
    except ValidationError as e:
        bad = "；".join(f"{x['field']}：{x['message']}" for x in field_errors(e)[:8])
        raise LessonError(f"经验卡片不合格：{bad}") from None


def _key(card: dict) -> str:
    return f"lesson:{card['lesson_id']}:v{card['version']}"


def render(card: dict) -> str:
    """给人读的正文：结构化内容的展开，不另写一份说法。"""
    s = card["source"]
    lines = [f"来源：{s['experiment']}（{s['who']}；{s['result_type']}；证据 {s['evidence_kind']}）",
             f"适用：任务 {'、'.join(card['applies_to']['tasks']) or '未限定'}；机器人 {'、'.join(card['applies_to']['robots']) or '未限定'}；"
             f"场景 {'、'.join(card['applies_to']['scenes']) or '未限定'}",
             f"触发现象：{card['trigger']}"]
    for label, key in (("最早的失败事件", "earliest_failure"), ("原因假设", "cause_hypothesis"), ("人的关键判断", "human_judgment"),
                       ("最低成本的验证", "cheapest_validation"), ("推荐做法", "recommended_fix"), ("适用边界", "boundary"),
                       ("反例与副作用", "counterexamples"), ("来源处的有效性", "validity")):
        if card.get(key):
            lines.append(f"{label}：{card[key]}")
    for c in card["checks"]:
        lines.append(f"检查 · {c['name']}：{c['how']}" + (f"（实现 {c['op']}）" if c.get("op") else "")
                     + (f"；阈值 {c['threshold']}" if c.get("threshold") else ""))
    if card["agents"]:
        lines.append(f"协作的角色：{'、'.join(card['agents'])}")
    lines.append("依据：" + "；".join(s["evidence"]))
    return "\n".join(lines)


def record(store, principal: Principal, doc: dict) -> dict:
    """登记一条经验。返回 {item_id, duplicate, superseded}：重复导入同一版本、同样内容，duplicate 为真，不新建条目。"""
    check(store, principal, "memory.write")
    card = parse(doc)
    key, sha = _key(card), digest(card)
    hit = store.q1("SELECT item_id FROM memory_keys WHERE dedupe_key=?", (key,))
    if hit:
        old = store.memory_item(hit["item_id"])
        if digest((old.get("links") or {}).get("lesson") or {}) != sha:
            raise LessonError(f"经验 {card['lesson_id']} 的第 {card['version']} 版已经登记过，内容不同：改了内容就升 version")
        return {"item_id": hit["item_id"], "duplicate": True, "superseded": []}
    earlier = [r["item_id"] for r in store.q("SELECT item_id FROM memory_keys WHERE dedupe_key LIKE ? ORDER BY at",
                                             (f"lesson:{card['lesson_id']}:v%",))]
    newer = [i for i in earlier if (store.memory_item(i)["links"]["lesson"]["version"] > card["version"])]
    if newer:
        raise LessonError(f"经验 {card['lesson_id']} 已经有更新的版本（{newer[0]}）：不登记旧版本")
    tags = sorted({*card["tags"], f"layer:{card['layer']}", *(f"robot:{x}" for x in card["applies_to"]["robots"]),
                   *(f"task:{x}" for x in card["applies_to"]["tasks"])})
    item = memory.add(store, principal, KIND, card["title"], render(card), links={"lesson": card, "replaces": earlier},
                      tags=tags, status="observed")
    with store.tx() as c:
        c.execute("INSERT INTO memory_keys(dedupe_key,item_id,at) VALUES(?,?,?)", (key, item["item_id"], utcnow()))
    gone = []
    for i in earlier:
        if store.memory_item(i)["status"] != "superseded":
            memory.set_status(store, principal, i, "superseded", note=f"由第 {card['version']} 版 {item['item_id']} 接替")
            gone.append(i)
    return {"item_id": item["item_id"], "duplicate": False, "superseded": gone}


# ---------------------------------------------------------------------- 查
def uses(store, item_id: str) -> dict:
    rows = store.q("SELECT verdict, project_id, note, at FROM lesson_uses WHERE item_id=? ORDER BY id", (item_id,))
    counts = {v: 0 for v in VERDICTS}
    for r in rows:
        counts[r["verdict"]] += 1
    return {"counts": {k: v for k, v in counts.items() if v}, "projects": len({r["project_id"] for r in rows if r["project_id"]}),
            "recent": [{"verdict": r["verdict"], "project_id": r["project_id"], "note": r["note"][:200], "at": r["at"]} for r in rows[-3:]]}


def _cut(text: str, n: int = CARD_CHARS) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def card(store, item_id: str) -> dict:
    """一条经验的卡片：够判断要不要读全文。"""
    m = store.memory_item(item_id)
    if not m:
        raise KeyError(f"没有这条研究记忆：{item_id}")
    c = (m.get("links") or {}).get("lesson")
    if m["kind"] != KIND or not c:
        return {"item_id": item_id, "kind": m["kind"], "title": m["title"], "status": m["status"], "body": _cut(m["body"], 300)}
    return {"item_id": item_id, "lesson_id": c["lesson_id"], "version": c["version"], "lesson_sha256": digest(c),
            "title": c["title"], "layer": c["layer"],
            "status": m["status"], "source": f"{c['source']['experiment']} · {c['source']['result_type']} · {c['source']['evidence_kind']}",
            "applies_to": c["applies_to"], "trigger": _cut(c["trigger"]), "earliest_failure": _cut(c["earliest_failure"]),
            "cause_hypothesis": _cut(c["cause_hypothesis"]), "checks": [x["name"] + (f"（{x['op']}）" if x.get("op") else "") for x in c["checks"]],
            "recommended_fix": _cut(c["recommended_fix"]), "boundary": _cut(c["boundary"]), "validity": _cut(c["validity"], 160),
            "agents": c["agents"], "uses": uses(store, item_id)["counts"]}


def _terms(q: str) -> list[str]:
    return [t for t in re.split(r"[\s,，、;；]+", (q or "").lower()) if t]


def _score(c: dict, terms: list[str]) -> int:
    hay = {3: " ".join([c["title"], *c["tags"]]).lower(), 2: " ".join([c["trigger"], c["earliest_failure"], c["cause_hypothesis"]]).lower(),
           1: " ".join([c["human_judgment"], c["recommended_fix"], c["boundary"], c["counterexamples"], c["validity"],
                        *(x["name"] + " " + x["how"] for x in c["checks"]), *c["applies_to"]["tasks"], *c["applies_to"]["robots"],
                        *c["applies_to"]["scenes"], *c["agents"], c["source"]["experiment"]]).lower()}
    return sum(w * h.count(t) for t in terms for w, h in hay.items())


def _scope_match(requested: str, values: list[str], *, exact: bool) -> str | None:
    """场景隔离必须精确。任务和机型保留简称查询，别名由内容包声明。"""
    name = requested.strip().casefold()
    allowed = {v.strip().casefold() for v in values if v.strip()}
    if name != "any" and name in allowed:
        return "exact"
    if not exact and name and name != "any":
        # 支持按产品族查型号，避免短词命中另一个不相关的标识。
        if any(re.search(r"(?<![a-z0-9])" + re.escape(name) + r"(?![a-z0-9])", v)
               for v in allowed - {"any"}):
            return "family"
    return "any" if "any" in allowed else None


def search(store, query: str | None = None, *, tags: list[str] | None = None, task: str | None = None, robot: str | None = None,
           scene: str | None = None, layer: str | None = None, include_superseded: bool = False, limit: int = 10) -> list[dict]:
    """先选作用域相符的卡，再按相关度与时间排序。显式 any 可兜底，空列表没有通配语义。"""
    terms, want = _terms(query), {t.lower() for t in (tags or [])}
    filters = {key: v for key, v in (("tasks", task), ("robots", robot), ("scenes", scene)) if v}
    rows = []
    for m in store.memory(kind=KIND, limit=5000):
        c = (m.get("links") or {}).get("lesson")
        if not c or (m["status"] == "superseded" and not include_superseded):
            continue
        if layer and c["layer"] != layer:
            continue
        scope = {key: _scope_match(v, c["applies_to"][key], exact=key == "scenes") for key, v in filters.items()}
        if None in scope.values():
            continue
        tagset = {t.lower() for t in [*c["tags"], c["layer"], *c["agents"]]}
        if want and not tagset & want:
            continue
        score = _score(c, terms)
        if terms and not score:
            continue
        score += 2 * len(tagset & want)
        # 同一查询下，专用卡排在通用方法之前。保留原有文本相关分，便于解释命中原因。
        matched = list(scope.values())
        rank = (matched.count("any"), matched.count("family"), -score, "history" in tagset)
        rows.append((rank, m["updated_at"], m["item_id"], scope, score))
    rows.sort(key=lambda r: r[1], reverse=True)
    rows.sort(key=lambda r: r[0])
    return [card(store, i) | {"score": score, "scope_match": scope}
            for _, _, i, scope, score in rows[:limit]]


def read(store, item_id: str) -> dict:
    """一条研究记忆的全文。经验带结构化内容、用过的记录、前后版本；其他条目带正文与历史。"""
    m = store.memory_item(item_id)
    if not m:
        raise KeyError(f"没有这条研究记忆：{item_id}")
    out = {k: m[k] for k in ("item_id", "kind", "title", "status", "body", "tags", "session", "principal", "created_at", "updated_at")}
    out["history"] = [{"at": h["at"], "by": h["by"], "op": h["change"].get("op"), "to": h["change"].get("to"), "note": h["change"].get("note")}
                      for h in m["history"]][-10:]
    links = m.get("links") or {}
    if m["kind"] == KIND and links.get("lesson"):
        out |= {"lesson": links["lesson"], "lesson_sha256": digest(links["lesson"]),
                "replaces": links.get("replaces") or [], "uses": uses(store, item_id)}
        rows = store.q("SELECT dedupe_key, item_id FROM memory_keys WHERE dedupe_key LIKE ?", (f"lesson:{links['lesson']['lesson_id']}:v%",))
        newest = max(rows, key=lambda r: int(r["dedupe_key"].rsplit(":v", 1)[1]), default=None)    # 按版本号，不按登记时刻
        if newest and newest["item_id"] != item_id:
            out["latest_version"] = newest["item_id"]
    else:
        out["links"] = {k: v for k, v in links.items() if k != "evidence"}
        if links.get("claim"):
            out["claim"] = links["claim"]
    st = memory.evidence_status(store, m)
    if st:
        out["evidence_status"] = {"status": st["status"], "label": st["label"]}
    return out
