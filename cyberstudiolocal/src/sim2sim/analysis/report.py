"""Research Case → 分析报告（Markdown）。报告固定四段：客观结果、分析发现、候选原因、建议实验。

候选原因的状态只能取 CAUSE_STATUS 里的值；“未验证”的原因在报告里显示为待验证，不写成结论。
"""
from __future__ import annotations

CAUSE_STATUS = {"untested": "未验证", "supported": "有对照支持", "refuted": "被对照否定", "partial": "部分支持"}
STATUS_WORD = {"open": "进行中", "closed": "已结题", "paused": "暂停"}


def _fmt(v, digits=2):
    """同一列数字用同样的小数位（均值、区间统一两位小数；很小的数用两位有效数字的科学计数）。"""
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.{digits}f}" if v == 0 or abs(v) >= 0.01 else f"{v:.2g}"
    if isinstance(v, (list, tuple)) and len(v) == 2:
        return f"[{_fmt(v[0], digits)}, {_fmt(v[1], digits)}]"
    return str(v)


def markdown(doc: dict) -> str:
    L = []
    L.append(f"# {doc['title']}")
    L.append("")
    L.append(f"- 研究问题：{doc.get('question', '')}")
    subj = doc.get("subject") or {}
    L.append(f"- 被试：{subj.get('robot', '')}；任务：{subj.get('task', '')}；证据：{subj.get('evidence', '仿真')}")
    L.append(f"- 状态：{STATUS_WORD.get(doc.get('status'), doc.get('status', ''))}；版本 v{doc.get('_version', '?')}"
             f"；更新于 {doc.get('updated_at', '')}")
    L.append("")
    L.append("## 1. 客观结果")
    L.append("")
    L.append("| 实验 | 指标 | 结果 | 95% 区间 | 样本 | 运行 |")
    L.append("|---|---|---|---|---|---|")
    for r in doc.get("results", []):
        L.append(f"| {r.get('experiment', '')} | {r.get('metric', '')} | {_fmt(r.get('value'))} | "
                 f"{_fmt(r.get('ci95'))} | {r.get('n', '—')} | {', '.join(r.get('runs', []))} |")
    L.append("")
    L.append("## 2. 分析发现")
    L.append("")
    for f in doc.get("findings", []):
        ev = "；".join(f.get("evidence", []))
        L.append(f"- {f['text']}" + (f"（依据：{ev}）" if ev else ""))
    L.append("")
    L.append("## 3. 候选原因（未经对照验证的不作结论）")
    L.append("")
    L.append("| 候选原因 | 验证状态 | 现有证据 | 怎么验证 |")
    L.append("|---|---|---|---|")
    for c in doc.get("candidate_causes", []):
        if not c.get("cause"):                   # 模板里的空占位行不输出
            continue
        L.append(f"| {c['cause']} | {CAUSE_STATUS.get(c.get('status'), c.get('status'))} | "
                 f"{c.get('evidence', '')} | {c.get('test', '')} |")
    L.append("")
    L.append("## 4. 建议实验")
    L.append("")
    for i, s in enumerate(doc.get("suggested_experiments", []), 1):
        L.append(f"{i}. **{s['title']}**：{s.get('why', '')}" + (f" 预期产出：{s['output']}" if s.get("output") else ""))
    L.append("")
    if any(d.get("experiment") for d in doc.get("decisions") or []):
        L.append("## 实验决策")
        L.append("")
        for d in doc["decisions"]:
            if d.get("experiment"):
                L.append(f"- **{d['experiment']}**：{d.get('why_first', '')}；预算 {d.get('budget', '—')}；"
                         f"尚未排除：{'、'.join(d.get('not_yet_excluded') or []) or '—'}")
        L.append("")
    if any(c.get("candidate_id") for c in doc.get("candidates") or []):
        L.append("## 候选改进")
        L.append("")
        L.append("| 候选 | 状态 | 名义对基线 | 扰动 | Hidden 探测 | 留出集 |")
        L.append("|---|---|---|---|---|---|")
        for c in doc["candidates"]:
            if not c.get("candidate_id"):
                continue
            ev = c.get("evaluations") or {}
            L.append(f"| {c['candidate_id']} | {c.get('status', '')} | {_fmt(ev.get('nominal_vs_baseline'))} | "
                     f"{_fmt(ev.get('perturbed'))} | {_fmt(ev.get('hidden_probe'))} | {_fmt(ev.get('holdout'))} |")
        L.append("")
    if any(v.get("result") is not None for v in doc.get("validation") or []):
        L.append("## 独立验证")
        L.append("")
        for v in doc["validation"]:
            if v.get("result") is not None:
                L.append(f"- {v.get('what', '')}：{v['result']}（{v.get('conditions', '')}）")
        L.append("")
    if any(n.get("runs") for n in doc.get("negative_results") or []):
        L.append("## 无效或有副作用的尝试")
        L.append("")
        for n in doc["negative_results"]:
            if n.get("runs"):
                L.append(f"- {n.get('what', '')}（{', '.join(n['runs'])}）")
        L.append("")
    if any(r.get("name") for r in doc.get("reusable_assets") or []):
        L.append("## 沉淀的可复用资产")
        L.append("")
        for r in doc["reusable_assets"]:
            if r.get("name"):
                L.append(f"- {r.get('kind', '')}：{r['name']}（{r.get('where', '')}）")
        L.append("")
    if doc.get("limitations"):
        L.append("## 局限与未完成能力")
        L.append("")
        for x in doc["limitations"]:
            L.append(f"- {x}")
        L.append("")
    if doc.get("expert_feedback"):
        L.append("## 专家反馈")
        L.append("")
        for fb in doc["expert_feedback"]:
            L.append(f"- {fb['at']} {fb['author']}：{fb['text']}" + (f"（针对 {fb['about']}）" if fb.get("about") else ""))
        L.append("")
    if doc.get("lineage"):
        L.append("## 版本与血缘")
        L.append("")
        for k, v in doc["lineage"].items():
            L.append(f"- {k}：`{v}`")
        L.append("")
    return "\n".join(L)
