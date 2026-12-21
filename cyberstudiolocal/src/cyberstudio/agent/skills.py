"""技能：给代理读的做法说明（每个技能一个目录，里面一份 SKILL.md，开头可以有 name / description 的简短元数据）。

平台核心不认识任何具体的技能。技能目录由能力的提供方在安装步骤里登记（service.register_skills_dir），
另外读实验库目录下的 skills/ 和环境变量 CYBER_SKILLS_PATH 列出的目录。
"""
from __future__ import annotations

import os
from pathlib import Path

MAX_CHARS = 20000


def _dirs(store) -> list[tuple[str, Path]]:
    out = [(r["key"][len("skills_dir:"):], Path(r["value"]))
           for r in store.q("SELECT key, value FROM meta WHERE key LIKE 'skills_dir:%' ORDER BY key")]
    out.append(("local", Path(store.home) / "skills"))
    out += [("env", Path(p)) for p in (os.environ.get("CYBER_SKILLS_PATH") or "").split(os.pathsep) if p]
    return [(src, p) for src, p in out if p.is_dir()]


def _meta(text: str) -> dict:
    """SKILL.md 开头的元数据块（两行 --- 之间的 key: value）。没有就取第一个标题当名字。"""
    meta = {}
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        for ln in lines[1:]:
            if ln.strip() == "---":
                break
            k, sep, v = ln.partition(":")
            if sep:
                meta[k.strip()] = v.strip()
    return meta


def discover(store) -> list[dict]:
    rows, seen = [], set()
    for source, root in _dirs(store):
        for f in sorted(root.glob("*/SKILL.md")):
            text = f.read_text(errors="replace")
            m = _meta(text)
            name = m.get("name") or f.parent.name
            if name in seen:
                continue
            seen.add(name)
            rows.append({"name": name, "description": m.get("description", ""), "source": source, "path": str(f)})
    return rows


def read(store, name: str) -> dict:
    for s in discover(store):
        if s["name"] == name:
            text = Path(s["path"]).read_text(errors="replace")
            return s | {"content": text[:MAX_CHARS], "truncated": len(text) > MAX_CHARS}
    raise KeyError(f"没有这个技能：{name}（用 skill_list 查看）")
