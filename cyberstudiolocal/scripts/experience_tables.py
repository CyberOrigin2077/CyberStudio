"""Convert the two human-reviewed experience tables (Markdown) into CyberStudio.Experience.v1 JSON.

    .venv/bin/python scripts/experience_tables.py \
        --general var/align-1221/经验表-通用层-1221.md \
        --ignite  var/align-1221/经验表-点火任务层-1221.md \
        --out     src/research_team/experience/f501.json

Structure only: cell text is kept verbatim (trimmed). Any table whose rows do not match its header,
a duplicate row id or an unknown status marker stops the conversion with file and line number.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

SCHEMA = "CyberStudio.Experience.v1"
STAGES = "ABCDEFGHIJ"
# Action segments of the ignite layer, keyed by the section title.
SEGMENTS = {"走近与站位": "站", "推枪到桌沿": "推", "下托与提起": "托", "食指入孔与扣压": "扣",
            "转场与三根蜡烛": "烛", "放枪、绕行、交接与拉椅": "椅"}
# Network training and general rules in section 7 of the general layer.
EXTRA = {"训练（网络）": "训", "通用": "通"}
STATUS = (("留用", "kept"), ("后续沿用", "carried"), ("有改善，未留用", "improved_not_kept"),
          ("只是打算", "planned"), ("没有留用的做法", "none_kept"), ("条目没有写是否留用", "unknown"),
          ("文档规定的做法", "prescribed"))
MARK = re.compile(r"【([^】]*)】")
LEAD = "；;。，,、 \t"
TRAIL = "；;，,、 \t"


class TableError(Exception):
    pass


def fail(file, line, msg):
    raise TableError(f"{file}:{line}: {msg}")


def split_row(text):
    body = text.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|") and not body.endswith("\\|"):
        body = body[:-1]
    cells, cur, i = [], [], 0
    while i < len(body):
        if body[i] == "\\" and i + 1 < len(body) and body[i + 1] == "|":
            cur.append("|")
            i += 2
            continue
        if body[i] == "|":
            cells.append("".join(cur).strip())
            cur = []
        else:
            cur.append(body[i])
        i += 1
    cells.append("".join(cur).strip())
    return cells


def blocks(file, lines):
    """Yield (kind, heading path, start line, payload) for tables, list items and paragraphs."""
    head = {2: "", 3: "", 4: ""}
    i = 0
    while i < len(lines):
        line = lines[i]
        m = re.match(r"^(#{1,4}) (.*)$", line)
        if m:
            level = len(m.group(1))
            for k in range(level, 5):
                head[k] = ""
            if level >= 2:
                head[level] = m.group(2).strip()
            i += 1
            continue
        if line.lstrip().startswith("|"):
            start = i
            rows = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                rows.append((i + 1, lines[i]))
                i += 1
            yield "table", dict(head), start + 1, rows
            continue
        if line.strip():
            yield "text", dict(head), i + 1, line.rstrip()
        i += 1


def parse_table(file, rows, ncols):
    if len(rows) < 2:
        fail(file, rows[0][0], "表格缺表头或分隔行")
    header = split_row(rows[0][1])
    if len(header) != ncols:
        fail(file, rows[0][0], f"表头有 {len(header)} 列，这里应当是 {ncols} 列")
    if not re.fullmatch(r"\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?", rows[1][1].strip()):
        fail(file, rows[1][0], "表头下面不是分隔行")
    out = []
    for no, text in rows[2:]:
        cells = split_row(text)
        if len(cells) != ncols:
            fail(file, no, f"这一行有 {len(cells)} 列，表头是 {ncols} 列")
        out.append((no, cells))
    return out


def adjustments(file, no, cell, marked):
    if not marked:
        return [{"status": None, "text": cell}]
    parts = MARK.split(cell)
    items = []
    lead = parts[0].strip(LEAD + TRAIL)
    if lead:
        items.append({"status": None, "text": lead})
    for k in range(1, len(parts), 2):
        label, rest = parts[k].strip(), parts[k + 1]
        status, extra = None, ""
        for zh, key in STATUS:
            if label == zh or label.startswith(zh + "，"):
                status = key
                extra = label[len(zh):].lstrip("，").strip()
                break
        if status is None:
            fail(file, no, f"不认识的状态标记【{label}】")
        allowed = {"carried": None, "prescribed": ("", "没有记录结果")}.get(status, ("",))
        if allowed is not None and extra not in allowed:
            fail(file, no, f"不认识的状态标记【{label}】")
        if status != "carried":
            extra = ""
        rest = rest.lstrip(LEAD).rstrip(TRAIL)
        if rest == "。":
            rest = ""
        if extra and rest:
            text = extra + ("" if rest.startswith("（") else " ") + rest
        else:
            text = extra or rest
        items.append({"status": status, "text": text})
    if not items:
        items.append({"status": None, "text": cell})
    return items


def row(file, no, layer, cells, kind, stage=None, segment=None):
    if kind == "general":
        rid, ph, ju, ad, co, res, app, src = cells
        tried, marked = None, False
    elif kind == "extra":
        rid, ph, ju, ad, co, tried, stage, src = cells
        res, app, marked = None, None, True
        if stage not in STAGES or len(stage) != 1:
            fail(file, no, f"对应通用阶段应当是 A–J 中的一个字母，这里是“{stage}”")
    else:
        rid, ph, ju, ad, co, tried, src = cells
        res, app, marked = None, None, True
    if not rid:
        fail(file, no, "编号是空的")
    if kind == "general" and not rid.startswith(stage + "-"):
        fail(file, no, f"编号 {rid} 不在 {stage} 阶段")
    if kind == "ignite" and not rid.startswith(segment + "-"):
        fail(file, no, f"编号 {rid} 不在“{segment}”这一段")
    return {"id": rid, "layer": layer, "stage": stage, "segment": segment if kind == "ignite" else None,
            "phenomenon": ph, "judgment": ju, "organizer_note": "整理时的理解" in ju,
            "adjustments": adjustments(file, no, ad, marked), "confirm": co, "result_then": res,
            "tried": tried, "applies": app, "sources": src, "_line": f"{file}:{no}"}


def section_kind(title):
    for key, kind in (("要点", "key_points"), ("已经定下来", "settled"), ("现象", "rows"),
                      ("怎么看", "look"), ("历史记录", "history"), ("对不上", "open")):
        if key in title:
            return kind
    return None


def history_item(layer, segment, text):
    item = {"layer": layer, "segment": segment, "who": None, "did": None, "condition": None,
            "result": None, "sources": None, "text": text}
    parts = [p.strip() for p in text.split(" · ")]
    if len(parts) >= 2 and parts[0].startswith("细"):
        item["sources"] = parts[0]
        item["did"] = parts[1]
        if len(parts) >= 3:
            item["result"] = " · ".join(parts[2:])
    return item


def list_text(line):
    m = re.match(r"^\s*(?:[-*]|\d+\.)\s+(.*)$", line)
    return m.group(1).strip() if m else None


class Out:
    def __init__(self):
        self.rows, self.settled, self.look, self.ask_human, self.history = [], [], [], [], []
        self.segments, self.open_questions = {}, []

    def segment(self, sid, title):
        return self.segments.setdefault(sid, {"title": title, "key_points": "", "open_questions": []})


def add_key_points(seg, text):
    seg["key_points"] = (seg["key_points"] + "\n" + text).strip() if seg["key_points"] else text.strip()


def scoped(out, file, lines, layer, head, kind, start, payload, sid, ncols_rows, rowkind, stage=None):
    """Handle one block that sits inside a segment-like section (ignite segment or section 7)."""
    sub = section_kind(head)
    seg = out.segments[sid]
    if sub is None:
        return
    if kind == "text":
        if sub == "key_points":
            add_key_points(seg, payload.strip())
        elif sub == "history":
            item = list_text(payload)
            if item is not None:
                out.history.append(history_item(layer, sid, item))
        elif sub == "open":
            item = list_text(payload)
            if item is not None:
                seg["open_questions"].append(item)
            elif seg["open_questions"]:
                seg["open_questions"][-1] += "\n" + payload.strip()
        return
    if sub == "settled":
        for no, c in parse_table(file, payload, 4):
            out.settled.append({"layer": layer, "segment": sid, "object": None, "decision": c[0],
                                "rejected": c[1], "how": c[2], "applies": None, "sources": c[3]})
    elif sub == "rows":
        for no, c in parse_table(file, payload, ncols_rows):
            out.rows.append(row(file, no, layer, c, rowkind, segment=sid))
    elif sub == "look":
        for no, c in parse_table(file, payload, 3):
            out.look.append({"layer": layer, "segment": sid, "when": None, "what": c[0],
                             "judge_by": c[1], "sources": c[2]})
    else:
        fail(file, start, f"“{head}”下面不该有表格")


def parse_general(path, out):
    file = path.name
    lines = path.read_text(encoding="utf-8").splitlines()
    for kind, head, start, payload in blocks(file, lines):
        h2 = head[2]
        if h2.startswith("一、"):
            if kind == "table":
                for no, c in parse_table(file, payload, 6):
                    out.settled.append({"layer": "general", "segment": None, "object": c[0], "decision": c[1],
                                        "rejected": c[2], "how": c[3], "applies": c[4], "sources": c[5]})
        elif h2.startswith("二、"):
            if kind == "table":
                m = re.match(r"^([A-J]) ", head[3])
                if not m:
                    fail(file, start, f"表格不在 A–J 的阶段小节里（小节：{head[3] or '无'}）")
                for no, c in parse_table(file, payload, 8):
                    out.rows.append(row(file, no, "general", c, "general", stage=m.group(1)))
        elif h2.startswith("三、"):
            if kind == "table":
                for no, c in parse_table(file, payload, 4):
                    out.look.append({"layer": "general", "segment": None, "when": c[0], "what": c[1],
                                     "judge_by": c[2], "sources": c[3]})
        elif h2.startswith("四、"):
            if kind == "table":
                for no, c in parse_table(file, payload, 4):
                    out.ask_human.append({"when": c[0], "ask": c[1], "then_change": c[2], "sources": c[3]})
        elif h2.startswith("五、"):
            if kind == "table":
                for no, c in parse_table(file, payload, 5):
                    text = " · ".join(x for x in c[:4] if x)
                    out.history.append({"layer": "general", "segment": None, "who": c[0], "did": c[1],
                                        "condition": c[2], "result": c[3], "sources": c[4], "text": text})
        elif h2.startswith("六、"):
            if kind == "table":
                fail(file, start, "第六节不该有表格")
            m = re.match(r"^\s*\d+\.\s+(.*)$", payload)
            if m:
                out.open_questions.append(m.group(1).strip())
            elif out.open_questions:
                out.open_questions[-1] += "\n" + payload.strip()
        elif h2.startswith("七、"):
            title = head[3]
            if not title:
                continue
            if title not in EXTRA:
                fail(file, start, f"第七节里不认识的小节“{title}”")
            sid = EXTRA[title]
            out.segment(sid, title)
            scoped(out, file, lines, "general", head[4], kind, start, payload, sid, 8, "extra")
        elif kind == "table":
            fail(file, start, f"不认识这张表所在的小节“{h2}”")


def parse_ignite(path, out):
    file = path.name
    lines = path.read_text(encoding="utf-8").splitlines()
    for kind, head, start, payload in blocks(file, lines):
        h2 = head[2]
        if not h2:
            if kind == "table":
                fail(file, start, "表格不在任何一段里")
            continue
        title = h2.split("、", 1)[1].strip() if "、" in h2 else h2
        if title not in SEGMENTS:
            fail(file, start, f"不认识的动作段“{h2}”")
        sid = SEGMENTS[title]
        out.segment(sid, title)
        if not head[3]:
            if kind == "table":
                fail(file, start, f"“{h2}”下面的表格不在小节里")
            continue
        scoped(out, file, lines, "ignite", head[3], kind, start, payload, sid, 7, "ignite")


def convert(general, ignite):
    out = Out()
    parse_general(Path(general), out)
    parse_ignite(Path(ignite), out)
    seen = {}
    for r in out.rows:
        if r["id"] in seen:
            raise TableError(f"{r['_line']}: 编号 {r['id']} 重复（先出现在 {seen[r['id']]}）")
        seen[r["id"]] = r["_line"]
    for r in out.rows:
        del r["_line"]
    counts = {
        "rows": len(out.rows),
        "rows_by_layer": _count(r["layer"] for r in out.rows),
        "rows_by_stage": _count(r["stage"] for r in out.rows if r["stage"]),
        "rows_by_segment": _count(r["segment"] for r in out.rows if r["segment"]),
        "adjustments_by_status": _count(a["status"] or "none" for r in out.rows for a in r["adjustments"]),
        "organizer_note": sum(r["organizer_note"] for r in out.rows),
        "settled": len(out.settled), "look": len(out.look), "ask_human": len(out.ask_human),
        "history": len(out.history), "open_questions": len(out.open_questions)
        + sum(len(s["open_questions"]) for s in out.segments.values()),
    }
    return {
        "schema": SCHEMA, "pack_id": "f501-colleagues", "version": 1,
        "generated_from": [{"file": Path(p).name, "sha256": hashlib.sha256(Path(p).read_bytes()).hexdigest()}
                           for p in (general, ignite)],
        "counts": counts, "rows": out.rows, "settled": out.settled, "look": out.look,
        "ask_human": out.ask_human, "history": out.history, "segments": out.segments,
        "open_questions": out.open_questions,
    }


def _count(values):
    out = {}
    for v in values:
        out[v] = out.get(v, 0) + 1
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="经验表（Markdown）→ CyberStudio.Experience.v1")
    ap.add_argument("--general", required=True)
    ap.add_argument("--ignite", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    try:
        data = convert(a.general, a.ignite)
    except TableError as e:
        print("解析失败：" + str(e), file=sys.stderr)
        return 2
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(data["counts"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
