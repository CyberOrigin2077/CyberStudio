"""Recommended route and colleagues' experience, read for the research agent.

The route (CyberStudio.Workflow.v1) and the experience pack (CyberStudio.Experience.v1) are content
owned by the ``research_team`` provider. This module only reads them, renders short texts for the
agent, and keeps two small append-only files in the workspace: which experience rows were pushed to
the agent, and new phenomena the agent recorded back. The route is a recommendation: nothing here
decides acceptance, and a missing or broken content file yields empty results instead of errors so
callers keep working.
"""
from __future__ import annotations

import copy
import datetime
import fcntl
import json
import math
import re
from pathlib import Path

from . import env as E

STATUS_ZH = {"kept": "留用", "carried": "后续沿用", "improved_not_kept": "有改善，未留用", "planned": "只是打算",
             "none_kept": "没有留用的做法", "unknown": "条目没有写是否留用", "prescribed": "文档规定的做法"}
WORKFLOW = ("workflows", "f501-reference-first.json")
EXPERIENCE = ("experience", "f501.json")
PUSHED, NEW = "experience-pushed.jsonl", "experience-new.jsonl"
NEW_REQUIRED = ("phenomenon", "judgment", "adjustment", "confirm", "result")
NEW_OPTIONAL = ("step", "segment", "task", "attempt", "evidence", "note")
EMPTY = ("", "—", "-", None)
_cache = {}


def _package():
    try:
        from research_team.provider import PACKAGE
        return Path(PACKAGE)
    except Exception:
        return Path(__file__).resolve().parent.parent / "research_team"


def _load(parts):
    file = _package().joinpath(*parts)
    try:
        mtime = file.stat().st_mtime_ns
    except OSError:
        return None
    hit = _cache.get(str(file))
    if hit and hit[0] == mtime:
        return hit[1]
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict):
        data = None
    _cache[str(file)] = (mtime, data)
    return data


def _wf():
    return _load(WORKFLOW)


def _exp():
    return _load(EXPERIENCE)


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


# ---- route --------------------------------------------------------------------------------------

def workflow(task=None):
    wf = _wf()
    if wf is None:
        return None
    out = copy.deepcopy(wf)
    if task is not None:
        tasks = out.get("tasks") or {}
        out["tasks"] = {task: tasks.get(task) or {"segments": []}}
    return out


def _steps():
    wf = _wf()
    return [s for s in (wf or {}).get("steps") or [] if isinstance(s, dict) and s.get("id")]


def steps():
    return tuple(s["id"] for s in _steps())


def _segs(task):
    wf = _wf() or {}
    return [s for s in ((wf.get("tasks") or {}).get(task) or {}).get("segments") or [] if s.get("id")]


def segments(task):
    return tuple(s["id"] for s in _segs(task))


def step_card(step, task=None):
    items = _steps()
    for i, s in enumerate(items):
        if s["id"] == step:
            nxt = items[i + 1] if i + 1 < len(items) else None
            return {"id": s["id"], "title": s.get("title", ""), "do": s.get("do", ""),
                    "deliver": s.get("deliver", ""), "exit": list(s.get("exit") or []),
                    "tables": list(s.get("tables") or []), "robust_level": s.get("robust_level"),
                    "next": {"id": nxt["id"], "title": nxt.get("title", "")} if nxt else None}
    return None


# ---- experience ---------------------------------------------------------------------------------

def _rows():
    return [r for r in (_exp() or {}).get("rows") or [] if isinstance(r, dict) and r.get("id")]


def settled(task=None, segment=None):
    items = [s for s in (_exp() or {}).get("settled") or [] if isinstance(s, dict)]
    # General rules first: the general table plus the general part of section 7 ("通").
    out = [s for s in items if s.get("segment") in (None, "通")]
    if segment is not None and segment not in (None, "通"):
        out += [s for s in items if s.get("segment") == segment]
    return out


def _tokens(query):
    toks = []
    for run in re.findall(r"[A-Za-z0-9]+|[\u4e00-\u9fff]+", str(query or "")):
        if re.match(r"[A-Za-z0-9]", run):
            toks.append(run.lower())
        elif len(run) == 1:
            toks.append(run)
        else:
            toks += [run[i:i + 2] for i in range(len(run) - 1)]
    return list(dict.fromkeys(toks))


def _score(row, toks):
    def has(text, t):
        return t in str(text or "").lower()
    adj = " ".join(str(a.get("text") or "") for a in row.get("adjustments") or [])
    score = 0
    for t in toks:
        score += 3 * has(row.get("phenomenon"), t)
        score += sum(has(f, t) for f in (row.get("judgment"), adj, row.get("tried"), row.get("confirm")))
    return score


def _fields(row):
    adj = " ".join(str(a.get("text") or "") for a in row.get("adjustments") or [])
    return (str(row.get("phenomenon") or "").lower(),
            " ".join(str(x or "") for x in (row.get("judgment"), adj, row.get("tried"), row.get("confirm"))).lower())


def _weighted(rows, toks):
    """Rarity-weighted scores: log(1 + N/df) per query word over the candidate rows; a word found in
    more than half of them counts as a stop word. A hit in the phenomenon counts 3, elsewhere 1."""
    fields = [_fields(r) for r in rows]
    n = len(rows)
    weight = {}
    for t in toks:
        df = sum(1 for ph, rest in fields if t in ph or t in rest)
        weight[t] = 0.0 if df == 0 or df > n / 2 else math.log(1 + n / df)
    return [sum(weight[t] * (3 if t in ph else 1 if t in rest else 0) for t in toks) for ph, rest in fields]


def lookup(task=None, step=None, stage=None, segment=None, query=None, row_id=None, limit=4):
    rows = _rows()
    if row_id is not None:
        return [r for r in rows if r["id"] == row_id][:1]
    stages, filtered = set(), False
    if step is not None:
        filtered = True
        card = step_card(step, task)
        stages |= set(card["tables"] if card else [])
    if stage is not None:
        filtered = True
        stages.add(stage)
    if segment is not None:
        filtered = True
    if filtered:
        pick = [r for r in rows if (r.get("layer") == "general" and r.get("stage") in stages)
                or (segment is not None and r.get("segment") == segment)]
    else:
        allowed = set(segments(task)) if task is not None else None
        pick = [r for r in rows if not r.get("segment") or allowed is None or r["segment"] in allowed]
    if query:
        toks = _tokens(query)
        scored = [(_score(r, toks), i, r) for i, r in enumerate(pick)] if len(pick) < 5 else \
            [(s, i, r) for i, (s, r) in enumerate(zip(_weighted(pick, toks), pick))]
        pick = [r for s, i, r in sorted(scored, key=lambda x: (-x[0], x[1])) if s > 0]
    return pick[:max(0, int(limit))] if limit is not None else pick


def index_text(task=None, step=None, stage=None, segment=None, exclude=(), limit_chars=1800):
    """One line per remaining phenomenon, so the agent can pick rows by id itself."""
    rows = _rows()
    if segment is not None:
        pick = [r for r in rows if r.get("segment") == segment]
    elif step is not None or stage is not None:
        card = step_card(step, task) if step is not None else None
        stages = set(card["tables"] if card else []) | ({stage} if stage is not None else set())
        pick = [r for r in rows if r.get("layer") == "general" and r.get("stage") in stages]
    else:
        return ""
    skip = set(exclude or ())
    pick = [r for r in pick if r["id"] not in skip]
    if not pick:
        return ""
    head = f"{'这一段' if segment is not None else '这一步'}同事还记过这些现象（要看哪条，用编号取全文）："
    lines = []
    for r in pick:
        ph = str(r.get("phenomenon") or "")
        lines.append(f"{r['id']} {ph[:36] + '…' if len(ph) > 36 else ph}")
    out, used = [head], len(head)
    for i, line in enumerate(lines):
        tail = f"还有 {len(lines) - i - 1} 条没列出"
        cost = used + 1 + len(line)
        if cost > limit_chars or (i < len(lines) - 1 and cost + 1 + len(tail) > limit_chars):
            out.append(f"还有 {len(lines) - i} 条没列出")
            break
        out.append(line)
        used = cost
    return "\n".join(out)


def for_funnel(task, first_failure):
    exp = _exp() or {}
    info = exp.get("segments") or {}
    segs = [s for s in _segs(task) if first_failure in (s.get("funnel_events") or [])]
    ids = [s["id"] for s in segs]
    return {"event": first_failure,
            "segments": [{"id": s["id"], "title": s.get("title", ""),
                          "key_points": (info.get(s["id"]) or {}).get("key_points", "")} for s in segs],
            "settled": [x for x in exp.get("settled") or [] if x.get("segment") in ids]}


# ---- rendering ----------------------------------------------------------------------------------

def route_text(task):
    wf = _wf()
    if wf is None:
        return ""
    lines = [f"推荐路线：{wf.get('title', '')}", wf.get("summary", ""), f"原则：{wf.get('principle', '')}"]
    for i, s in enumerate(_steps(), 1):
        lines.append(f"第 {i} 步 {s.get('title', '')}。{s.get('do', '')} 交出：{s.get('deliver', '')} "
                     f"算过：{'；'.join(s.get('exit') or [])}。")
    levels = "；".join(f"{r.get('id')} {r.get('test')}" for r in wf.get("robust_levels") or [])
    if levels:
        lines.append(f"鲁棒等级（{wf.get('robust_levels_note', '')}）：{levels}")
    segs = _segs(task)
    if segs:
        lines.append("这次任务的动作段：" + "；".join(f"{s['id']} {s.get('title', '')}" for s in segs))
    lines += [
        "怎么用这条路线：",
        "- 记录每次尝试时写上现在在第几步、哪个动作段：./research --step S3 --segment 推 ……；./remote run 同样有这两个参数；"
        "脚本里用 studio.record(step='S3', segment='推')。看到了什么现象可以加 --phenomenon \"一句话\"，平台会按它找同事遇到过的类似情况。",
        f"- {wf.get('review', '')}",
        "- 卡住时查同事的经验：studio_lab(action='experience', step='S3', segment='推', query='几个关键词')；按编号取全文用 row_id。",
        "- 整条路线、失败属于哪一层、已经定下来的事：studio_lab(action='route')。已经定下来的事直接当前提用，不用再探索。",
        "- 遇到同事没记过的现象，解决后用 studio_lab(action='experience_add', row={…}) 照同样的格式记回来。",
        wf.get("formal_acceptance", ""),
    ]
    return "\n".join(x for x in lines if x is not None)


def render_step(step, task=None):
    card = step_card(step, task)
    if card is None:
        return ""
    no = steps().index(card["id"]) + 1
    text = f"第 {no} 步 {card['title']}的出口检查：{'；'.join(card['exit'])}。"
    if card["next"]:
        text += f"\n下一步：第 {no + 1} 步 {card['next']['title']}（{card['next']['id']}）。"
    else:
        text += "\n这是最后一步。"
    return text


def _adjust_text(row):
    if "adjustments" not in row:
        return str(row.get("adjustment") or "")
    parts = []
    for a in row.get("adjustments") or []:
        mark = f"【{STATUS_ZH.get(a.get('status'), a.get('status'))}】" if a.get("status") else ""
        parts.append(mark + str(a.get("text") or ""))
    return "；".join(parts)


def render_row(row):
    lines = [f"[{row.get('id', '')}] 现象：{row.get('phenomenon', '')}",
             f"  判断：{row.get('judgment', '')}",
             f"  调法：{_adjust_text(row)}",
             f"  怎么确认：{row.get('confirm', '')}"]
    result = row.get("result_then") if "result_then" in row else row.get("result")
    if result not in EMPTY:
        lines.append(f"  当时的结果：{result}")
    if row.get("tried") not in EMPTY:
        lines.append(f"  当时试过、没留用的：{row['tried']}")
    src = row.get("sources") or row.get("evidence")
    if src not in EMPTY:
        lines.append(f"  出处：{src}")
    return "\n".join(lines)


def _fit(blocks, limit_chars, unit="行", how="用 row_id 取全文"):
    out, used = [], 0
    for i, block in enumerate(blocks):
        cost = len(block) + (1 if out else 0)
        if out and used + cost > limit_chars:
            out.append(f"（还有 {len(blocks) - i} {unit}，{how}）")
            break
        if not out and cost > limit_chars:
            block = block[:max(0, limit_chars - 1)] + "…"
            cost = len(block)
        out.append(block)
        used += cost
    return "\n".join(out)


def render_rows(rows, limit_chars=2600):
    return _fit([render_row(r) for r in rows or []], limit_chars)


def render_settled(items, limit_chars=1500):
    blocks = []
    for s in items or []:
        head = f"{s['object']}：" if s.get("object") else ""
        text = f"- {head}{s.get('decision', '')}"
        if s.get("rejected") not in EMPTY and s["rejected"] != "文档没有写":
            text += f"（不要：{s['rejected']}）"
        if s.get("how") not in EMPTY:
            text += f"〔{s['how']}〕"
        blocks.append(text)
    return _fit(blocks, limit_chars, unit="条", how="用 studio_lab(action='route') 看全部")


# ---- local records ------------------------------------------------------------------------------

def _append(file, line):
    file.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(line, ensure_ascii=False, allow_nan=False)
    with file.open("a", encoding="utf-8") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        try:
            f.write(text + "\n")
            f.flush()
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def _read(file):
    out = []
    try:
        lines = file.read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            out.append(item)
    return out


def log_push(root, attempt_id, row_ids, why):
    _append(Path(root) / PUSHED, {"at": now(), "attempt": attempt_id, "rows": list(row_ids or []), "why": why})


def pushed(root):
    return _read(Path(root) / PUSHED)


def add_row(root, row):
    if not isinstance(row, dict):
        raise ValueError("row 要是一个对象")
    unknown = set(row) - set(NEW_REQUIRED) - set(NEW_OPTIONAL)
    if unknown:
        raise ValueError("经验记录没有这些字段：" + "、".join(sorted(unknown)))
    missing = [k for k in NEW_REQUIRED if not str(row.get(k) or "").strip()]
    if missing:
        raise ValueError("经验记录缺少必填项：" + "、".join(missing))
    if not row.get("step") and not row.get("segment"):
        raise ValueError("经验记录要写 step（第几步）或 segment（哪个动作段），至少一个")
    known = steps()
    if row.get("step") and known and row["step"] not in known:
        raise ValueError(f"step 只能是 {'/'.join(known)}")
    if row.get("segment") and (not isinstance(row["segment"], str) or len(row["segment"]) > 20):
        raise ValueError("segment 是不超过 20 个字的短字符串")
    record = {"id": "new-" + E.make_id(), "at": now(), "origin": "agent"}
    record.update({k: row[k] for k in NEW_REQUIRED + NEW_OPTIONAL if k in row})
    _append(Path(root) / NEW, record)
    return record


def new_rows(root):
    return _read(Path(root) / NEW)


# ---- progress along the route -------------------------------------------------------------------

def _review_state(review):
    checks = [c for c in (review or {}).get("checks") or [] if isinstance(c, dict)]
    states = [c.get("state") for c in checks]
    if states and all(s == "pass" for s in states):
        return "pass"
    if "fail" in states:
        return "fail"
    return "partial"


def progress(attempts, task=None):
    """Where the attempts stand on the route. Attempts are taken in list order (oldest first)."""
    attempts = [a for a in attempts or [] if isinstance(a, dict)]
    unstaged = sum(1 for a in attempts if not a.get("step"))
    cards = _steps()
    if not cards:
        return {"steps": [], "current": None, "skipped": [], "unstaged": unstaged}
    out, current = [], None
    for a in attempts:
        if a.get("step"):
            current = a["step"]
    for s in cards:
        mine = [a for a in attempts if a.get("step") == s["id"]]
        reviewed = [a for a in mine if isinstance(a.get("review"), dict)]
        last = reviewed[-1] if reviewed else None
        out.append({"id": s["id"], "title": s.get("title", ""), "robust_level": s.get("robust_level"),
                    "attempts": len(mine), "last_status": mine[-1].get("status") if mine else None,
                    "review": _review_state(last["review"]) if last else "none",
                    "review_at": (last.get("finished") or last.get("started")) if last else None})
    ids = [s["id"] for s in out]
    skipped = []
    if current in ids:
        skipped = [s["id"] for s in out[:ids.index(current)] if s["review"] == "none"]
    return {"steps": out, "current": current, "skipped": skipped, "unstaged": unstaged}
