"""平台一侧：登记研究团队的角色模板、团队协议与研究技能，导入蒸馏出来的经验。

    cyber --as platform provider setup research_team                    # 全部
    cyber --as platform provider setup research_team --opt experience=0 # 对照组：只有角色与团队协议，不带研究技能与经验
    cyber team export --host claude-code --out <工作区>/.claude/agents     # 把角色写成 Claude Code 的子代理文件

    cyber --as platform provider setup research_team --opt experience=guidance  # 空库仅导入中性方法，不登记角色、技能、案例

只在用户显式 setup 时写库。已知旧发行版可升级，现场分支和同号异文保留并报告，交由人复核。
"""
from __future__ import annotations

import json
from pathlib import Path

from cyberstudio.ids import digest
from cyberstudio.lessons import parse

PACKAGE = Path(__file__).resolve().parent
ROLES, PROTOCOL, SKILLS, LESSONS = (PACKAGE / x for x in ("roles", "protocol", "skills", "lessons"))
SETUP = "cyber --as platform provider setup research_team"

PROVIDER = {
    "title": "研究团队与研究经验",
    "summary": "CyberAgent 研究团队的角色模板（数据、参考、训练、机器人、诊断、审核、验收、经验整理）、委派与回报的协议、研究技能，"
               "以及从圣诞树试用、旧 F501、新 F501 三次研究里蒸馏出来的经验",
    "capabilities": [],
    "try": "用 CyberStudio 组织一个研究团队：先查名册与经验，再按问题委派专业代理，最后把经验记下来。",
    "options": {"experience": "默认导入全部。0 只登记角色和协议。guidance 仅向独立空库导入不含场景和案例结论的研究方法"},
}


# 此前发行过的版本：现场库里的内容与其中之一相同、版本号又低于随包版本，才自动升级；其余一律当现场分支报告，交人复核。
# 每项是最早的 v1 与 12-20 的改写版（点火、拉椅等卡的改写把人确认的原因与具体数值换成了泛化表述）。12-21 起两者都升级到
# 按同事文档重写的新版，不再把 v1 自动换成改写版。12-21 又把几张把单次或少数尝试写成结论的卡（网络 RL、策略搜索、拉椅控制器、
# 取枪、搬盒、加轮数、跳过门检，以及分级实验、T2a 判读两张卡里的同类措辞）改成如实记录，它们的上一版也登记在这里。摘要针对规范化的 Lesson.v1，不能拿原文件的空白或键顺序判冲突。
_RELEASED = {
    "locomotion-stance": {  # v1、v2
        "4add0b8c8dbb2711459dffd4190a3624246ab3708afffeeab6b9e2e5a3f30763",
        "d8ad318724618f99eec2f53dc2c5efd7bc2873690963455ef78132f4a9308aee",
    },
    "locomotion-transfer": {  # v1、v2
        "9c8edbf0d34386d2995bd652bd9fd68ff0490bdf1df5ea40e5377b44adc44baa",
        "a406644a3e6cbcf9c757b2ea7a9c8a0407f370f2e8913ab9bab82c7fd7bf14c2",
    },
    "locomotion-search": {  # v1、v2
        "e14b9f8f2e31dfdc6348f9aee073ffe6bd4c1b1c8240cc43a7e5df13bfa916a0",
        "f4dec09589e6581213cde067e5d79c96019726601f2a81b99df4d4b24a6d1a5b",
    },
    "locomotion-handoff": {  # v1、v2
        "549e062740122357f520c41e27a77191d15fc02e74744ee905d9a1074eaa1bd7",
        "6f0f3702eb8065d1eff666f2307ce642214b94d1694f711592c4a1e3cec2a06c",
    },
    "f501-new-ignite-lift-before-index": {  # v1、v3
        "ecb300ea35894c0e5d5385a118f4d1512e5193f117ce4fd9a72941f3b00f3670",
        "edeadb22226c0d6ca5ac33537113544c4d116c16bca187e252efdf4fa3a25d91",
    },
    "f501-new-chair-armrest": {  # v1、v2
        "1db9016b439e25eb3ed73162bb069aee9f6a318b8e8e62cb095e8d8087a85141",
        "32e664228b21f8291f14677b2a9fe4da4d9b0aea821088bff369313a3173f7eb",
    },
    "ask-only-decisive-ambiguity": {  # v1、v2
        "2691ae9cfdd397125d76b83bf7ac80fe0ce860222d327e06b9224e59200893e6",
        "a91a9ab6e11874e08a692a16f73076c91a3c264e00b7228ffd3e3b1b7b081252",
    },
    "earliest-necessary-event-funnel": {  # v1、v2
        "8b5bab0caa035eeffd7ead444ae4b6ddafedb1ea397dc706fc4f2c635430139d",
        "5a6257608ff71e1e54a6db79071fea3ce16aee70fd855170268c592ef47e1923",
    },
    "lowest-cost-experiment-ladder": {  # v1、v2、v3
        "d5e35362554742e59e1b3e4e1431d37c3ff66901eae4d110bb6a573151fd2755",
        "e39a120ac5b3a9bc3bcd7ccece8a1eba9ad25d271cf8c942a62d9e0c867164d9",
        "b9bb09bf2146b7b648acf3419273e67c4b62ed20580ee77812368af3f6464cb7",
    },
    "preserve-accepted-scope": {  # v1、v2
        "f7f8d08e95db700da47657870ad0475daa093789149727e24eb94da5a4e987f0",
        "55c6ab60cca51f77e00c8bcbc010dcff011b1bb465dc168639d039027efd1442",
    },
    "regression-negative-samples": {  # v1、v3
        "2246fba3e97d6bfae8daff11620d161d97b3be284d436a9e2af3ecfbe3116650",
        "77b154e7e6a42763ffebe5b4462ac8aa54568d754265bedabe2ac0052c150414",
    },
    "tactile-positive-only": {  # v1、v2
        "015e6bb39b80c98ab55da12a748063cace5b9c50fef169f508b1b4aa4c84dda8",
        "a0c7aecb0942a98f46b827c628d6b771e52996aa3bd9eae3f1ce2e3c314d6e9c",
    },
    "dangerous-improvements": {  # v1、v2
        "f94e45f280dc4ad31b983937d219177f4c5bf906f076e77c93bd23c030ef01a7",
        "6349806a3d79f9012963fe5b4dcaa9dc7a42ba4ff12a2ea657b36fb3eef182e9",
    },
    "evidence-tiers": {  # v1、v2
        "1724d9b6c65153ea8fda3f5735719bafdc49183981056e022e020adc508a24fc",
        "d0b906c1895033ec7b27acf4b82be898b9efeeba8b05a248b9753b9ddb9228f1",
    },
    "human-intent-code-split": {  # v1、v2
        "9cfa1a2c2548be2e2ad5c30fa7fec718128e14fdcffd02936c408aeda172640c",
        "8397f6189d1b4ebca1848981b8bf1d3cac3d0091f579810a169e3afc793a8377",
    },
    "f501-old-box-thumb-before-lift": {  # v1、v3、v4
        "453ba1af749ba697b616e27b80de5f18bbfa4ba043ef24ad34de32f9ac8959d6",
        "abb4af48b6982b14e301a4eb6beb9948a985cb60fbc643d20265cb467794cf15",
        "ff093171cdaf06603a3d29c5d7e7a37dadbb8e974a4a4662213ba251a4789468",
    },
    "more-iterations-vs-reference": {  # v1、v2、v3
        "b0a4898a3f406223b4fd4b187b04e6b70cd1bee69258d5d74d2400b8ccfc89ae",
        "c3980b07328276daa0c54ebe0540972fa4b8763a033f2569676d74f10221ca9b",
        "e99e2b0753b256ea3abfe0476b469b98b88bc91c230db809ce0e07bf481e7c93",
    },
    "old-lesson-used-to-skip-gates": {  # v1
        "e8adfdee63bd40110e6807871d017d639d4d708ba75ee1c40fdd19bc8647e571",
    },
    "f501-dynamics-rl-route": {  # v1
        "9f883aac3c1ed5c5949cd4a57e216abdf0de5517496f1ee2bcebdf6c1dfebd26",
    },
    "f501-dynamics-policy-search": {  # v1
        "c6ec6de6dbe5c00a23c0a1fda67198a8f43d5288ef775197184abea08e9ffe4c",
    },
    "f501-dynamics-chair-controller": {  # v1
        "ebe9b3ced82841a506424b78642a72284096a1a227b8708bb846cde32df5fc9c",
    },
    "f501-dynamics-edge-pickup": {  # v1
        "d1fb196d3366488fbfd18e5a2932bed0e6c08ddc64725871a5ec4461f819b9f5",
    },
    "f501-dynamics-t2a": {  # v1
        "5e91b0cd548fb3b6c729bb56fd37807009a3b4cc3f0bb931e1adb03dd5b01948",
    },
}


def lessons(*, guidance_only: bool = False) -> list[dict]:
    """导入前先校验整份内容，避免半途发现重号或字段异常。"""
    out = {}
    files = [LESSONS / "methods.json"] if guidance_only else sorted(LESSONS.glob("*.json"))
    for f in files:
        doc = json.loads(f.read_text(encoding="utf-8"))
        for row in doc if isinstance(doc, list) else [doc]:
            c = parse(row)
            if c["lesson_id"] in out:
                raise ValueError(f"随包经验重复：{c['lesson_id']}")
            out[c["lesson_id"]] = c
    return list(out.values())


def _review(svc, cards: list[dict]) -> tuple[list[dict], list[dict], int]:
    """仅比较，不写库。现场另有修订时，不凭版本号替换其内容。"""
    existing = {}
    for m in svc.store.memory(kind="lesson", limit=5000):
        c = (m.get("links") or {}).get("lesson")
        if c and m["status"] != "superseded":
            existing[c["lesson_id"]] = (m["item_id"], c)

    pending, conflicts, same = [], [], 0
    for c in cards:
        key = c["lesson_id"]
        if key not in existing:
            pending.append(c)
            continue
        item, old = existing[key]
        have, incoming = digest(old), digest(c)
        if have == incoming:
            same += 1
        elif old["version"] < c["version"] and have in _RELEASED.get(key, ()):
            pending.append(c)
        else:
            conflicts.append({"lesson_id": key, "item_id": item, "local_version": old["version"],
                              "local_sha256": have, "package_version": c["version"], "package_sha256": incoming,
                              "reason": "同号异文" if old["version"] == c["version"] else "现场另有版本"})
    return pending, conflicts, same


def status(svc) -> dict:
    names = {r["role"]: r for r in svc.team_roles()}
    mine = sorted(p.stem for p in ROLES.glob("*.json"))
    missing = [r for r in mine if r not in names]
    broken = [r for r in mine if names.get(r, {}).get("status") == "broken"]
    todo, conflicts, same = _review(svc, lessons())
    checks = [{"name": "角色模板", "ok": not missing and not broken, "optional": False,
               "detail": f"缺 {'、'.join(missing)}" if missing else f"有坏的 {'、'.join(broken)}" if broken else f"{len(mine)} 个已登记", "hint": SETUP},
              {"name": "研究经验", "ok": not todo and not conflicts, "optional": True,
               "detail": f"{same} 条与发行版一致，{len(todo)} 条待导入，{len(conflicts)} 条现场版本待核",
               "hint": "保留现场版本，按 item_id 和摘要核对后另发新版本" if conflicts else SETUP}]
    return {"ready": checks[0]["ok"], "checks": checks, "conflicts": conflicts}


def setup(svc, experience: str | None = None, **unknown) -> dict:
    if unknown:
        raise ValueError(f"不认识的选项：{sorted(unknown)}。可用的：{sorted(PROVIDER['options'])}")
    mode = str(experience if experience is not None else "1").lower()
    only_methods = mode == "guidance"
    if mode not in ("0", "1", "false", "true", "no", "yes", "guidance"):
        raise ValueError("experience 请选择 1、0 或 guidance")
    out = {}
    if only_methods:
        # 只提供中性材料，宿主的工作区和工具仍须在题外隔离。禁止拿旧库伪装成方法组。
        cards = lessons(guidance_only=True)
        allowed = {digest(c) for c in cards}
        if any(digest((m.get("links") or {}).get("lesson")) not in allowed for m in svc.store.memory(limit=5000)):
            raise ValueError("guidance 仅适用于独立空库或同版方法库，原库未更改")
        out["experience"] = "仅导入通用方法，未登记角色、协议、研究技能或案例。使用前仍须隔离工作区与工具。"
    else:
        out = {"roles": svc.register_roles_dir("research_team", ROLES),
               "protocol": svc.register_skills_dir("research_team_protocol", PROTOCOL)}
        if mode in ("0", "false", "no"):
            out["experience"] = "没有登记研究技能与经验（对照组）"
            return out
        cards = lessons()
        out["skills"] = svc.register_skills_dir("research_team", SKILLS)
    pending, conflicts, same = _review(svc, cards)
    res = [svc.lesson_record(c) for c in pending]
    out["lessons"] = {"new": sum(not r["duplicate"] for r in res), "duplicate": same + sum(r["duplicate"] for r in res),
                      "superseded": sum(len(r["superseded"]) for r in res), "conflicts": conflicts}
    return out
