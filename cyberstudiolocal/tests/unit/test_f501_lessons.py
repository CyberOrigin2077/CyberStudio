"""F501 research pack: explicit registration, scoped retrieval, and evidence boundaries."""
from __future__ import annotations

import json
import re

import pytest

from cyberstudio.agent import skills
from cyberstudio.agent.tools import call_tool
from cyberstudio.ids import digest
from cyberstudio.org import roles

provider = pytest.importorskip("research_team.provider")
IGNITE = "f501-new-ignite-lift-before-index"
CHAIR = "f501-new-chair-armrest"
GAIT = {"locomotion-"+k for k in ("stance","transfer","search","handoff")}
DYNAMICS_ROLES = {"cyberagent-lead", "cyber-mimic", "physics-diag", "physics-eval", "audit"}
# 12-21 起把单次或少数尝试写成结论的卡改成如实记录：做了什么、什么条件、结果、同事的分析与后来的做法
REWRITTEN = {"f501-dynamics-rl-route": 2, "f501-dynamics-policy-search": 2, "f501-dynamics-chair-controller": 2,
             "f501-dynamics-edge-pickup": 2, "f501-old-box-thumb-before-lift": 5, "more-iterations-vs-reference": 4,
             "old-lesson-used-to-skip-gates": 2, "lowest-cost-experiment-ladder": 4, "f501-dynamics-t2a": 2}
VERDICTS = ("没达标", "走通", "不要", "没用", "练不出", "才行", "不行", "只能")
# 注明来源的人确认约束可以保留规则式的写法，例如“（用户确认：……）”
SOURCED = re.compile(r"（[^（）]*(?:用户确认|已确认|人确认|task\.json)[^（）]*）")


def _verdicts(text: str) -> list[str]:
    return [w for w in VERDICTS if w in SOURCED.sub("", text)]


def test_registered_versions_are_traceable_and_setup_is_idempotent(env):
    platform, svc = env.svc("platform"), env.svc()
    before = provider.status(platform)
    assert not before["ready"] and not env.store.memory(kind="lesson")
    first = provider.setup(platform)["lessons"]
    pack = provider.lessons()
    assert first["new"] == len(pack) == len({c["lesson_id"] for c in pack})
    assert not first["conflicts"]
    assert provider.setup(platform)["lessons"]["duplicate"] == len(pack)
    assert all(r["ok"] for r in provider.status(platform)["checks"])
    entries = {c["lesson_id"]: c for c in svc.lesson_search(limit=200)}
    for doc in pack:
        entry = entries[doc["lesson_id"]]
        assert entry["version"] == doc["version"]
        full = svc.memory_read(entry["item_id"])
        assert full["lesson"] == doc
        assert full["status"] == "observed"
        assert full["lesson_sha256"] == entry["lesson_sha256"] == digest(doc)
    assert {s["name"] for s in skills.discover(env.store)} >= {"team-protocol", "training-handoff"}
    assert "studio_decide" in skills.read(env.store, "team-protocol")["content"]
    for f in provider.ROLES.glob("*.json"):
        role = roles.parse(json.loads(f.read_text()))
        assert role.version == ("0.6.0" if f.stem in {"cyber-mimic","physics-diag","cyberagent-lead","cyber-scribe","cyber-data","memory-curator"} else "0.4.0" if f.stem in DYNAMICS_ROLES else "0.3.0") and role.role == f.stem
        if f.stem in DYNAMICS_ROLES:
            assert "dynamics-research" in role.available_skills
            assert "dynamics" in role.lesson_tags


@pytest.mark.parametrize("task, canonical, expected, question", [
    ("01_ignite", "igniter", IGNITE, "食指 入孔"),
    ("02_chair", "chair-pull", CHAIR, "扶手 靠背"),
])
def test_manifest_names_scene_boundaries_and_fallback(env, task, canonical, expected, question):
    provider.setup(env.svc("platform"))
    svc = env.svc()
    for alias in (task, canonical):
        for robot in ("Apollo", "Apollo + CyberHand", "apollo-cyberhand"):
            cards = svc.lesson_search(task=alias, robot=robot, scene="F501", limit=200)
            # 没有查询词时只按作用域分档：精确的在前、通配兜底在后；同一档内按登记时间，不代表相关性，不断言谁排第一。
            spread = [list(c["scope_match"].values()).count("any") for c in cards]
            assert spread == sorted(spread)
            # 相关性用任务自己的提问检验：人确认过答案的任务卡应排第一。
            assert svc.lesson_search(question, task=alias, robot=robot, scene="F501", limit=1)[0]["lesson_id"] == expected
            assert next(c for c in cards if c["layer"] == "case")["lesson_id"] == expected
            assert cards[0]["scope_match"]["scenes"] == "exact"
            assert "any" not in cards[0]["scope_match"].values()
            assert all(c["layer"] != "case" or c["lesson_id"] == expected for c in cards)
            assert any(set(c["scope_match"].values()) == {"any"} for c in cards)
    assert svc.lesson_search(task=task, robot="Apollo", layer="case", limit=1)[0]["lesson_id"] == expected
    old = svc.lesson_search(task=task, robot="Apollo", scene="F501-old", layer="case")
    assert not old
    assert not svc.lesson_search(task=task, robot="cyberdex", scene="F501", layer="case")
    assert svc.lesson_search(task=task, scene="F501-history", tags=["history"], limit=1)
    assert not svc.lesson_search(task=task, scene="F501", tags=["history"])
    assert not svc.lesson_search("utterly-unrelated-query", task=task, scene="F501")
    found = call_tool(svc, "memory_search", dict(task=task, robot="Apollo", scene="F501", layer="case"))
    assert found["ok"] and [c["lesson_id"] for c in found["result"]] == [expected]


def test_local_branches_are_not_overwritten_or_silently_downgraded(env):
    platform, svc = env.svc("platform"), env.svc()
    pack = {c["lesson_id"]: c for c in provider.lessons()}
    variants = {IGNITE: 2, CHAIR: pack[CHAIR]["version"], "regression-negative-samples": 17}
    before = {}
    for key, version in variants.items():
        local = dict(pack[key], title="现场修订", version=version)
        iid = svc.lesson_record(local)["item_id"]
        before[key] = (iid, digest(local))
    for _ in range(2):
        result = provider.setup(platform)["lessons"]
        assert result["superseded"] == 0
        assert {c["lesson_id"] for c in result["conflicts"]} == set(variants)
        for conflict in result["conflicts"]:
            key = conflict["lesson_id"]
            iid, sha = before[key]
            assert conflict["item_id"] == iid
            assert conflict["local_sha256"] == sha
            assert conflict["package_sha256"] == digest(pack[key])
            assert svc.memory_read(iid)["status"] == "observed"
    assert not provider.status(platform)["checks"][1]["ok"]
    assert len(env.store.memory(kind="lesson")) == len(pack)


@pytest.mark.parametrize("old_version", [1, 3])  # 最早的 v1 与 12-20 的改写版都按版本升级到随包新版
def test_known_release_upgrade_preserves_parent_and_digest(env, monkeypatch, old_version):
    platform, svc = env.svc("platform"), env.svc()
    pack = {c["lesson_id"]: c for c in provider.lessons()}
    v1 = dict(pack[IGNITE], title="已知发布版", version=old_version)
    monkeypatch.setitem(provider._RELEASED, IGNITE, {digest(v1)})
    iid = svc.lesson_record(v1)["item_id"]
    assert not provider.status(platform)["checks"][1]["ok"]  # read only
    assert svc.memory_read(iid)["status"] == "observed"
    setup = provider.setup(platform)["lessons"]
    assert setup["superseded"] == 1 and not setup["conflicts"]
    prior = svc.memory_read(iid)
    assert prior["status"] == "superseded"
    now = svc.memory_read(prior["latest_version"])
    assert iid in now["replaces"] and now["lesson_sha256"] == digest(pack[IGNITE])


def test_released_digests_only_upgrade_to_newer_package_cards():
    pack = {c["lesson_id"]: c for c in provider.lessons()}
    assert set(provider._RELEASED) <= set(pack)
    # 12-21 改写的卡都登记了上一版；此前只发行过 v1 的，登记一份摘要即可
    assert set(REWRITTEN) <= set(provider._RELEASED)
    for key, shas in provider._RELEASED.items():
        assert shas and all(len(s) == 64 for s in shas)
        # 随包版本本身不在旧发行表里：不会再把一版自动换成另一版旧内容
        assert digest(pack[key]) not in shas


def test_restored_cards_keep_confirmed_causes_and_numbers():
    docs = {c["lesson_id"]: c for c in provider.lessons()}
    ign, chair = docs[IGNITE], docs[CHAIR]
    assert ign["version"] >= 4 and chair["version"] >= 3
    assert "扳机孔从下方被桌面挡住" in ign["cause_hypothesis"] and "31 mm" in ign["cause_hypothesis"]
    assert "不要再问" in ign["human_judgment"] and "F294" in ign["counterexamples"] and "F358" in ign["counterexamples"]
    assert any("F501_PLAYBOOK.md:229" in e for e in ign["source"]["evidence"])
    assert any(c["threshold"] == "preset f501-apollo/01_ignite" for c in ign["checks"])
    assert "F1238" in chair["counterexamples"] and "不要再问" in chair["human_judgment"]
    assert any((c["threshold"] or "").startswith("preset f501-apollo/02_chair") for c in chair["checks"])
    loaded = next(c for c in chair["checks"] if c["name"] == "双手持续承重")
    assert ">1 N" in loaded["how"] and "35 cm" in json.dumps(chair["checks"], ensure_ascii=False)
    for key in ("ask-only-decisive-ambiguity", "dangerous-improvements", "preserve-accepted-scope", "tactile-positive-only"):
        assert docs[key]["version"] >= 3
    assert "71–74 像素" in docs["ask-only-decisive-ambiguity"]["recommended_fix"]
    assert "1.008→1.056" in docs["dangerous-improvements"]["recommended_fix"]
    assert "示例指令" in docs["preserve-accepted-scope"]["counterexamples"]
    assert "T9" in docs["tactile-positive-only"]["counterexamples"]
    assert "23.9 mm" in docs["f501-old-box-thumb-before-lift"]["cause_hypothesis"]
    assert "停止加训" in docs["more-iterations-vs-reference"]["recommended_fix"]
    # 不引用对话记录；同事文档里人确认的内容逐条带出处
    for c in docs.values():
        assert not any("F501.jsonl" in e for e in c["source"]["evidence"]), c["lesson_id"]


def test_rewritten_cards_record_facts_not_verdicts():
    assert _verdicts("走通的路线：分段反馈") == ["走通"] and _verdicts("网络 RL 没达标，不要再训") == ["没达标", "不要"]
    assert not _verdicts("先承重离桌再入孔（用户确认：不要提前入孔）")
    docs = {c["lesson_id"]: c for c in provider.lessons()}
    for key, version in REWRITTEN.items():
        c = docs[key]
        assert c["version"] == version, key
        assert not _verdicts(c["title"]) and not _verdicts(c["trigger"]), (key, _verdicts(c["title"] + c["trigger"]))
        assert c["boundary"] and c["validity"]
    # 人确认过的约束仍写成规则，并注明来源
    ign, chair = docs[IGNITE], docs[CHAIR]
    assert "已确认" in ign["title"] and any("task.json" in e for e in ign["source"]["evidence"])
    assert "已确认" in chair["human_judgment"] and any("task.json" in e for e in chair["source"]["evidence"])
    assert "用户确认" in docs["f501-dynamics-edge-pickup"]["title"]
    # 同事做过的网络训练写成事实：方法、规模、条件、结果，不写“网络不行”
    rl = docs["f501-dynamics-rl-route"]
    for fact in ("2048", "v13–v17", "0/32", "XMimic", "4000 轮", "0.39%"):
        assert fact in rl["title"], fact
    assert "14.65 mm" in rl["earliest_failure"] and "中途起步" in rl["recommended_fix"]
    assert "不说明加轮数" in docs["more-iterations-vs-reference"]["boundary"]
    assert "不说明加轮数" in docs["f501-old-box-thumb-before-lift"]["boundary"]
    # 同事在第一根蜡烛的手指段做过反馈策略与固定指令、传统反馈的配对对比，不能写成“同事没做”
    search = docs["f501-dynamics-policy-search"]
    assert "都没有执行过" not in rl["recommended_fix"] and "这类对比同事没有做" not in search["boundary"]
    assert "冻结积分基准 1 组" in search["boundary"] and "README:3" in search["boundary"]
    assert "交叉熵" in rl["recommended_fix"] and "f501-dynamics-policy-search" in rl["recommended_fix"]
    assert "落桌弹跳" in docs["old-lesson-used-to-skip-gates"]["title"]
    assert "训练只会更熟练地失败" not in docs["lowest-cost-experiment-ladder"]["cause_hypothesis"]
    t2a = docs["f501-dynamics-t2a"]["recommended_fix"]
    assert "仅偶发成功才查探索" not in t2a and ":264" in t2a and "回退" in t2a


def test_gait_cards_follow_playbook_and_fix_search_claim():
    docs = {c["lesson_id"]: c for c in provider.lessons() if c["lesson_id"] in GAIT}
    assert set(docs) == GAIT and all(c["version"] >= 3 for c in docs.values())
    for c in docs.values():
        assert any("F501_PLAYBOOK.md:" in e for e in c["source"]["evidence"])
    assert any("PLAYBOOK.md:231" in e for e in docs["locomotion-stance"]["source"]["evidence"])
    assert any("PLAYBOOK.md:309" in e for e in docs["locomotion-stance"]["source"]["evidence"])
    search = docs["locomotion-search"]
    assert "换重时长" not in search["earliest_failure"] + search["recommended_fix"]
    assert "learn_around.py:9" in search["counterexamples"] and "方差为 0" in search["counterexamples"]
    assert any("return_chair/README.md:17" in e for e in search["source"]["evidence"])


NEW_METHODS = {"f501-dynamics-rl-route", "f501-dynamics-policy-search", "f501-dynamics-chair-controller",
               "f501-dynamics-edge-pickup", "f501-dynamics-scene-switch", "f501-compute-parallel-search"}


def test_colleague_method_cards_are_methods_not_answers():
    fresh = pytest.importorskip("studio_session.fresh")
    docs = {c["lesson_id"]: c for c in provider.lessons()}
    assert NEW_METHODS <= set(docs)
    for key in NEW_METHODS:
        c = docs[key]
        assert c["source"]["experiment"] in fresh.ALLOWED and c["applies_to"]["scenes"] == ["F501"]
        assert c["trigger"] and c["recommended_fix"] and c["counterexamples"] and c["validity"] and c["boundary"]
        assert len(c["checks"]) >= 3 and len(c["source"]["evidence"]) >= 3
        assert all(any(ch.isdigit() for ch in e.split(":")[-1][:12]) for e in c["source"]["evidence"] if ".md:" in e)
        actionable = json.dumps([c["recommended_fix"], c["human_judgment"], c["checks"]], ensure_ascii=False)
        for answer in (".npz", ".pt", "seed.json", "report.json", "ckpt_"):
            assert answer not in actionable, (key, answer)
    rl, search = docs["f501-dynamics-rl-route"], docs["f501-dynamics-policy-search"]
    assert "0/32" in rl["title"] and "0.39%" in rl["counterexamples"] + json.dumps(rl["source"], ensure_ascii=False)
    # 如实记录同事做了什么、在什么条件下、结果和同事自己的分析；写明条件变了要重新评估
    assert "BPTT" in rl["title"] and "4000 轮" in rl["title"] and "30.9%" in rl["counterexamples"]
    assert "36 mm" in rl["cause_hypothesis"] and "同事自己的分析" in rl["cause_hypothesis"]
    assert "candle_contact" in rl["recommended_fix"] and "没有写改路线的原因" in rl["recommended_fix"]
    for condition in ("物理上可行", "训练起点", "奖励", "残差", "不说明网络 RL 在 F501 上做不到"):
        assert condition in rl["boundary"], condition
    assert "同事最终交付用的方法" in search["title"] and "不说明它比网络策略好" in search["boundary"]
    assert "对称扰动" in search["recommended_fix"] and "交叉熵" in search["recommended_fix"] and "回退" in search["recommended_fix"]
    assert "未验证" in search["validity"] or "尚未验证" in search["validity"]
    assert "逆动力学" in docs["f501-dynamics-chair-controller"]["title"]
    assert "不说明网络做不到" in docs["f501-dynamics-chair-controller"]["boundary"]
    assert "设计建议" in json.dumps(docs["f501-dynamics-chair-controller"]["checks"], ensure_ascii=False)
    pick = docs["f501-dynamics-edge-pickup"]
    assert "15–25 mm" in pick["recommended_fix"] and "还没有给用户确认" in pick["validity"]
    switch = docs["f501-dynamics-scene-switch"]
    for number in ("6.44 mm", "5183", "1232", "solref"):
        assert number in json.dumps(switch, ensure_ascii=False)
    compute = docs["f501-compute-parallel-search"]
    assert "空闲" in compute["recommended_fix"] and "本机只做单次短检查" in compute["recommended_fix"]
    assert any("Pool(12)" in e for e in compute["source"]["evidence"])


def test_neutral_guidance_and_unexposed_controls(env):
    platform = env.svc("platform")
    out = provider.setup(platform, experience="guidance")
    methods = provider.lessons(guidance_only=True)
    assert methods and out["lessons"]["new"] == len(methods)
    assert not {"roles", "skills", "protocol"}.intersection(out)
    assert all(row["layer"] == "playbook" and "method-only" in row["tags"] for row in methods)
    text = json.dumps(methods, ensure_ascii=False).lower()
    for forbidden in ("f501", "chair", "igniter", "shear", "link2", "滑块", "扶手", ".json", ".npz", "盲测"):
        assert forbidden not in text
    provider.setup(platform)
    before = len(env.store.memory(kind="lesson"))
    with pytest.raises(ValueError, match="独立空库"):
        provider.setup(platform, experience="guidance")
    assert len(env.store.memory(kind="lesson")) == before


def test_no_experience_does_not_import_the_corpus(env):
    out = provider.setup(env.svc("platform"), experience="0")
    assert "roles" in out and "protocol" in out
    assert "lessons" not in out and not env.store.memory(kind="lesson")
    assert "skills" not in out



@pytest.mark.parametrize("task,expected", [
    ("01_ignite", {"support", "index-feedback", "t2a", "handoff", "rl-route", "policy-search", "edge-pickup", "scene-switch"}),
    ("02_chair", {"chair-load", "handoff", "rl-route", "policy-search", "chair-controller", "scene-switch"}),
])
def test_dynamics_methods_reachable_in_active_scene(env, task, expected):
    provider.setup(env.svc("platform"))
    svc = env.svc()
    args = dict(task=task, scene="F501", robot="Apollo")
    expected_ids = {"f501-dynamics-" + name for name in expected}
    if task=="02_chair":
        expected_ids |= GAIT
    # 不带标签的普通查询也覆盖这些方法；MCP 输出按大小截断时只给前几条，其余要靠更具体的查询。
    assert expected_ids <= {c["lesson_id"] for c in svc.lesson_search(**args, limit=200)}
    without_tag = call_tool(svc, "memory_search", args)
    assert without_tag["ok"]
    result = without_tag["result"]
    rows = result["items"] if isinstance(result, dict) else result
    assert rows and all(set(x["scope_match"].values()) <= {"exact", "family"} for x in rows)
    found = call_tool(svc, "memory_search", dict(args, tags=["dynamics"]))
    shown = found["result"]["items"] if isinstance(found["result"], dict) else found["result"]
    assert found["ok"] and shown and {x["lesson_id"] for x in shown} <= expected_ids
    cards = svc.lesson_search(**args, tags=["dynamics"], limit=200)
    assert {x["lesson_id"] for x in cards} == expected_ids
    for item in cards:
        assert item["scope_match"]["tasks"] == item["scope_match"]["scenes"] == "exact"
        full = call_tool(svc, "memory_search", {"item_id": item["item_id"]})["result"]
        card = full["lesson"]
        assert item["lesson_sha256"] == digest(card) and item["status"] == "observed"
        assert card["layer"] == "skill" and "history" not in card["tags"]
        assert "sim" in card["source"]["evidence_kind"] and "历史" in card["source"]["result_type"]
        assert len(card["source"]["evidence"]) >= 3 and len(card["checks"]) >= 3
        assert card["cause_hypothesis"] and card["earliest_failure"] and card["cheapest_validation"]
        assert "回退" in card["recommended_fix"] and card["counterexamples"] and card["boundary"]
    for mismatch in ({"robot": "cyberdex"}, {"scene": "F501-old"}, {"scene": "F501-history"}):
        assert not svc.lesson_search(**(args | mismatch), tags=["dynamics"])


def test_dynamics_uses_correct_experiment_and_evidence_boundaries(env):
    provider.setup(env.svc("platform"))
    instructions = skills.read(env.store, "dynamics-research")
    assert not instructions["truncated"]
    body = instructions["content"]
    for text in ("studio_dynamics", 'action="baseline"', 'action="train"', 'action="evaluate"', "policy_id",
                 "support", "index", "both", "studio_gpu", 'action="check"', 'action="plan"',
                 "studio_step", "运动学辅助", "task_success", "5.001 mm", "回退"):
        assert text in body
    for name in ("team-protocol", "audit-checklist"):
        protocol = skills.read(env.store, name)["content"]
        assert "accept_dynamics" in protocol and "accept_kinematics" in protocol
    docs = {c["lesson_id"]: c for c in provider.lessons()}
    assert "25/48→23/48" in docs["f501-dynamics-index-feedback"]["counterexamples"]
    assert "510.43 N" in docs["f501-dynamics-chair-load"]["counterexamples"]
    assert "F426" in docs["f501-dynamics-t2a"]["boundary"]
    assert "0/32" in docs["f501-dynamics-t2a"]["validity"]
    assert not any("dynamics" in card["tags"] for card in provider.lessons(guidance_only=True))
