import importlib.util
import json
import math
import re
from pathlib import Path

import pytest

from studio_session import playbook as P

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "src" / "research_team" / "experience" / "f501.json"


def _script():
    spec = importlib.util.spec_from_file_location("experience_tables", ROOT / "scripts" / "experience_tables.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


GENERAL = """# 通用层

## 一、已经定下来的事

| 对象或任务 | 定下来的做法 | 被淘汰的做法或反例 | 怎么定的 | 适用 | 出处 |
|---|---|---|---|---|---|
| 点火枪握法 | 拇指在对侧 | 指尖勾住 | 人确认 | 仅该物体 | PLAYBOOK:1 |

## 二、按阶段：现象、判断、调法、怎么确认

### C 修参考：握法与承重

| 编号 | 现象（怎么看出来） | 判断 | 调法 | 怎么确认调好了 | 当时的结果 | 适用 | 出处 |
|---|---|---|---|---|---|---|---|
| C-01 | 小指托不上 | 同事原话。整理时的理解：掌心偏了 | 改用 a \\| b 两种 | 看小指受力 | 成功 | 通用 | PLAYBOOK:2 |
| C-02 | 枪滑转 | 握点偏 | 先修握点 | 看转角 | 没有 | 通用 | PLAYBOOK:3 |

## 三、每个阶段做完之后怎么看

| 阶段 | 看什么（画面或量） | 用什么判定 | 出处 |
|---|---|---|---|
| 修握法之后 | 每根手指受力 | 不只看拇指 | LESSONS:16 |

## 四、什么时候停下来问人

| 什么时候停 | 问什么 | 回答之后要改什么 | 出处 |
|---|---|---|---|
| 多种抓姿 | 能拍照吗 | 标接触侧 | PLAYBOOK:246 |

## 五、历史记录

| 谁 | 做了什么 | 条件 | 结果 | 出处 |
|---|---|---|---|---|
| 同事一 | 加握力 | 两点对捏 | 更差 | G08 |

## 六、没核对到或两边对不上的地方

1. **第一条。** 说明。
2. 第二条。

## 七、同事二细条目里的网络训练与通用部分

### 训练（网络）

#### 这一段的要点
网络训练没有成功点火。

#### 已经定下来的事
| 定下来的做法 | 被淘汰的做法或反例 | 怎么定的 | 出处 |
|---|---|---|---|
| 加推的奖励 | — | 用户选 | 细 215 |

#### 现象、判断、调法、怎么确认
| 编号 | 现象（怎么看出来） | 判断 | 调法 | 怎么确认调好了 | 当时试过、没留用的 | 对应通用阶段 | 出处 |
|---|---|---|---|---|---|---|---|
| 训-01 | 策略悬停 | 参考做不到 | 【后续沿用，见细 225、226】（第十一轮起）残差；【只是打算】加奖励 | 从头评测 | v7 失败 | G | 细 224 |

#### 怎么看、怎么验
| 看什么或量什么 | 判定口径 | 出处 |
|---|---|---|
| 训练日志 | 看走势 | 细 220 |

#### 没放进上面表里的历史记录
- 细 221 · 推不动时的备选 · 没有结果。
"""

IGNITE = """# 点火任务层

## 三、下托与提起

### 这一段的要点
1. 小指最难。
2. 离桌易滑。

### 已经定下来的事

| 定下来的做法 | 被淘汰的做法或反例 | 怎么定的 | 出处 |
|---|---|---|---|
| 先托后扣 | 先入孔 | 用户确认 | 细 078 |

### 现象、判断、调法、怎么确认

| 编号 | 现象（怎么看出来） | 判断 | 调法 | 怎么确认调好了 | 当时试过、没留用的 | 出处 |
|---|---|---|---|---|---|---|
| 托-01 | 小指托不上枪 | 同事文档没有写原因。整理时的理解：太晚 | 【留用】提前合指；【有改善，未留用】加大力 | 看受力 | 单调小指 → 无效 | 细 098 |
| 托-02 | 枪掉桌 | 起步晚 | 【没有留用的做法】。【只是打算】换路线 | 看掉桌数 | — | 细 099 |
| 托-03 | 扳机提前触发 | 手指碰到 | 【文档规定的做法，没有记录结果】先查碰撞 | 看行程 | — | 细 100 |

### 怎么看、怎么验

| 看什么或量什么 | 判定口径 | 出处 |
|---|---|---|
| 掌内滑移 | 分开两个口径 | 细 095 |

### 没放进上面表里的历史记录

- 细 077 · 早期三组持握对照 · 都不在握。
- 一条拆不开的记录

### 这一段里对不上的地方

- 拇指位置有四种说法。
"""


def _write(tmp_path, general=GENERAL, ignite=IGNITE):
    g, i = tmp_path / "g.md", tmp_path / "i.md"
    g.write_text(general, encoding="utf-8")
    i.write_text(ignite, encoding="utf-8")
    return g, i


# ---- conversion -----------------------------------------------------------------------------------

def test_convert_small_tables(tmp_path):
    g, i = _write(tmp_path)
    out = tmp_path / "out.json"
    assert _script().main(["--general", str(g), "--ignite", str(i), "--out", str(out)]) == 0
    d = json.loads(out.read_text(encoding="utf-8"))
    assert d["schema"] == "CyberStudio.Experience.v1" and d["pack_id"] == "f501-colleagues"
    assert [x["file"] for x in d["generated_from"]] == ["g.md", "i.md"]
    rows = {r["id"]: r for r in d["rows"]}
    assert list(rows) == ["C-01", "C-02", "训-01", "托-01", "托-02", "托-03"]
    c1 = rows["C-01"]
    assert c1["layer"] == "general" and c1["stage"] == "C" and c1["segment"] is None
    assert c1["adjustments"] == [{"status": None, "text": "改用 a | b 两种"}]
    assert c1["organizer_note"] is True and rows["C-02"]["organizer_note"] is False
    assert c1["result_then"] == "成功" and c1["tried"] is None and c1["applies"] == "通用"
    t1 = rows["托-01"]
    assert t1["segment"] == "托" and t1["stage"] is None and t1["layer"] == "ignite"
    assert t1["adjustments"] == [{"status": "kept", "text": "提前合指"},
                                 {"status": "improved_not_kept", "text": "加大力"}]
    assert t1["tried"] == "单调小指 → 无效" and t1["result_then"] is None and t1["organizer_note"]
    assert rows["托-02"]["adjustments"] == [{"status": "none_kept", "text": ""},
                                           {"status": "planned", "text": "换路线"}]
    assert rows["托-03"]["adjustments"][0]["status"] == "prescribed"
    x1 = rows["训-01"]
    assert x1["layer"] == "general" and x1["stage"] == "G" and x1["segment"] is None
    assert x1["adjustments"][0] == {"status": "carried", "text": "见细 225、226（第十一轮起）残差"}
    assert x1["adjustments"][1]["status"] == "planned" and x1["tried"] == "v7 失败"
    assert d["settled"][0]["object"] == "点火枪握法" and d["settled"][0]["segment"] is None
    assert {(s["segment"], s["object"]) for s in d["settled"][1:]} == {("训", None), ("托", None)}
    assert d["look"][0]["when"] == "修握法之后" and {l["segment"] for l in d["look"][1:]} == {"训", "托"}
    assert d["ask_human"] == [{"when": "多种抓姿", "ask": "能拍照吗", "then_change": "标接触侧",
                               "sources": "PLAYBOOK:246"}]
    hist = d["history"]
    assert hist[0]["who"] == "同事一" and hist[0]["result"] == "更差"
    split = [h for h in hist if h["sources"] == "细 077"][0]
    assert split["did"] == "早期三组持握对照" and split["result"] == "都不在握。" and split["segment"] == "托"
    raw = [h for h in hist if h["text"] == "一条拆不开的记录"][0]
    assert raw["did"] is None and raw["sources"] is None
    assert d["segments"]["托"]["title"] == "下托与提起"
    assert "小指最难" in d["segments"]["托"]["key_points"] and "离桌易滑" in d["segments"]["托"]["key_points"]
    assert d["segments"]["托"]["open_questions"] == ["拇指位置有四种说法。"]
    assert d["segments"]["训"]["key_points"] == "网络训练没有成功点火。"
    assert d["open_questions"] == ["**第一条。** 说明。", "第二条。"]
    assert d["counts"]["rows_by_layer"] == {"general": 3, "ignite": 3}


def test_convert_rejects_bad_tables(tmp_path):
    mod = _script()
    bad = GENERAL.replace("| C-02 | 枪滑转 | 握点偏 |", "| C-02 | 枪滑转 |")
    g, i = _write(tmp_path, general=bad)
    with pytest.raises(mod.TableError, match=r"g\.md:\d+: .*列"):
        mod.convert(g, i)
    g, i = _write(tmp_path, ignite=IGNITE.replace("| 托-02 |", "| 托-01 |"))
    with pytest.raises(mod.TableError, match="重复"):
        mod.convert(g, i)
    g, i = _write(tmp_path, ignite=IGNITE.replace("【留用】", "【大概留用】"))
    with pytest.raises(mod.TableError, match=r"i\.md:\d+: 不认识的状态标记"):
        mod.convert(g, i)
    assert mod.main(["--general", str(g), "--ignite", str(i), "--out", str(tmp_path / "x.json")]) == 2
    assert not (tmp_path / "x.json").exists()


# ---- real content ---------------------------------------------------------------------------------

def test_route_has_eight_steps_with_rows():
    assert P.steps() == tuple(f"S{i}" for i in range(1, 9))
    stages = {r["stage"] for r in json.loads(DATA.read_text(encoding="utf-8"))["rows"] if r["stage"]}
    for s in P.steps():
        card = P.step_card(s)
        assert card["tables"] and set(card["tables"]) <= stages
        assert P.lookup(step=s, limit=1)
    assert P.step_card("S8")["next"] is None and P.step_card("S1")["next"] == {"id": "S2", "title": "对齐示范，定下接触顺序"}
    assert P.segments("01_ignite") == ("站", "推", "托", "扣", "烛", "椅")
    assert P.workflow("nope")["tasks"] == {"nope": {"segments": []}}


def test_real_lookup_and_funnel():
    rows = P.lookup(task="01_ignite", segment="托", query="小指 托不上")
    assert rows and any(r["id"].startswith("托-") for r in rows)
    f = P.for_funnel("01_ignite", "index_on_slider")
    assert [s["id"] for s in f["segments"]] == ["扣"] and f["segments"][0]["key_points"]
    assert P.for_funnel("01_ignite", "no_such_event")["segments"] == []
    assert P.lookup(row_id="推-03")[0]["id"] == "推-03"


def test_route_text():
    text = P.route_text("01_ignite")
    for s in P.steps():
        assert P.step_card(s)["title"] in text
    for seg in ("站 走近与站位", "推 推枪到桌沿", "托 下托与提起", "扣 食指入孔与扣压", "烛 转场与三根蜡烛",
                "椅 放枪、绕行、交接与拉椅"):
        assert seg in text
    assert "R0 原始初态" in text and "studio_lab(action='experience'" in text
    assert "这次任务的动作段" not in P.route_text("no_task")
    step = P.render_step("S3")
    assert "出口检查" in step and "参考的物理检查" in step


def test_generated_data_is_clean():
    text = DATA.read_text(encoding="utf-8")
    assert "baseline03/solution" not in text
    assert not re.search(r"\b[LR]_J\d+", text)
    d = json.loads(text)
    assert d["schema"] == "CyberStudio.Experience.v1"
    ids = [r["id"] for r in d["rows"]]
    assert len(ids) == len(set(ids))


# ---- synthetic lookup / rendering -----------------------------------------------------------------

def _fake(tmp_path, monkeypatch):
    pkg = tmp_path / "pkg"
    (pkg / "workflows").mkdir(parents=True)
    (pkg / "experience").mkdir()
    wf = {"schema": "CyberStudio.Workflow.v1", "title": "T", "summary": "S", "principle": "P", "review": "R",
          "formal_acceptance": "F", "robust_levels_note": "N", "robust_levels": [{"id": "R0", "test": "无扰动"}],
          "steps": [{"id": "S1", "title": "一", "do": "做", "deliver": "交", "exit": ["e1"], "tables": ["A"]},
                    {"id": "S2", "title": "二", "do": "做", "deliver": "交", "exit": ["e2"], "tables": ["B", "C"]}],
          "tasks": {"t": {"segments": [{"id": "推", "title": "推", "funnel_events": ["ev"]}]}}}
    def r(i, stage=None, seg=None, ph="", ju="", adj="", tried=None):
        return {"id": i, "layer": "ignite" if seg else "general", "stage": stage, "segment": seg,
                "phenomenon": ph, "judgment": ju, "organizer_note": False,
                "adjustments": [{"status": "kept" if seg else None, "text": adj}], "confirm": "c",
                "result_then": None if seg else "当时", "tried": tried, "applies": None, "sources": "src"}
    exp = {"schema": "CyberStudio.Experience.v1",
           "rows": [r("A-01", "A", ph="小指 abc"), r("B-01", "B", ju="小指"), r("C-01", "C", ph="小指托不上"),
                    r("推-01", seg="推", adj="托不上 ABC", tried="试过"), r("扣-01", seg="扣", ph="小指")],
           "settled": [{"segment": None, "object": "枪", "decision": "d0", "rejected": "x", "how": "人"},
                       {"segment": "推", "object": None, "decision": "d1", "rejected": "—", "how": "人"}],
           "segments": {"推": {"title": "推", "key_points": "kp", "open_questions": []}}}
    (pkg / "workflows" / "f501-reference-first.json").write_text(json.dumps(wf, ensure_ascii=False), encoding="utf-8")
    (pkg / "experience" / "f501.json").write_text(json.dumps(exp, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(P, "_package", lambda: pkg)
    return pkg


def test_lookup_filter_and_rank(tmp_path, monkeypatch):
    _fake(tmp_path, monkeypatch)
    ids = lambda rows: [x["id"] for x in rows]
    assert ids(P.lookup(step="S2")) == ["B-01", "C-01"]
    assert ids(P.lookup(stage="A")) == ["A-01"]
    assert ids(P.lookup(step="S1", segment="推")) == ["A-01", "推-01"]
    assert ids(P.lookup(limit=10)) == ["A-01", "B-01", "C-01", "推-01", "扣-01"]
    assert ids(P.lookup(task="t", limit=10)) == ["A-01", "B-01", "C-01", "推-01"]
    # 5 candidates: rarity weighted. "小指" is in 4 of 5 rows -> stop word (weight 0);
    # "托不"/"不上" are in 2 rows -> log(1 + 5/2), x3 in the phenomenon, x1 elsewhere.
    assert ids(P.lookup(query="小指 托不上", limit=10)) == ["C-01", "推-01"]
    assert ids(P.lookup(query="abc", limit=10)) == ["A-01", "推-01"]
    assert P.lookup(query="小指", limit=10) == []
    scores = P._weighted(P.lookup(limit=10), P._tokens("托不上"))
    assert scores[2] == pytest.approx(6 * math.log(1 + 5 / 2)) and scores[3] == pytest.approx(2 * math.log(3.5))
    # fewer than 5 candidates: plain scoring (phenomenon 3, each other field 1), ties keep table order
    assert ids(P.lookup(step="S2", query="小指")) == ["C-01", "B-01"]
    assert ids(P.lookup(step="S1", segment="推", query="小指 托不上")) == ["A-01", "推-01"]
    assert P.lookup(query="不存在的词") == []
    assert P.settled() == [P.settled()[0]] and len(P.settled("t", "推")) == 2
    f = P.for_funnel("t", "ev")
    assert f["segments"] == [{"id": "推", "title": "推", "key_points": "kp"}] and f["settled"][0]["decision"] == "d1"


def test_index_text(tmp_path, monkeypatch):
    _fake(tmp_path, monkeypatch)
    text = P.index_text(task="t", segment="推")
    assert text.splitlines() == ["这一段同事还记过这些现象（要看哪条，用编号取全文）：", "推-01 "]
    step = P.index_text(step="S2", exclude=("B-01",))
    assert step.splitlines() == ["这一步同事还记过这些现象（要看哪条，用编号取全文）：", "C-01 小指托不上"]
    assert P.index_text(task="t") == "" and P.index_text(segment="推", exclude=("推-01",)) == ""
    assert P.index_text(segment="不存在") == ""
    real = P._package
    monkeypatch.setattr(P, "_package", lambda: ROOT / "src" / "research_team")
    full = P.index_text(segment="托")
    assert len(full.splitlines()) == 1 + 28 and all(len(l.split(" ", 1)[1]) <= 37 for l in full.splitlines()[1:])
    cut = P.index_text(segment="托", limit_chars=200)
    lines = cut.splitlines()
    assert len(cut) <= 200 and re.fullmatch(r"还有 \d+ 条没列出", lines[-1])
    assert len(lines) - 2 + int(re.search(r"\d+", lines[-1]).group()) == 28
    monkeypatch.setattr(P, "_package", real)


def test_render_rows(tmp_path, monkeypatch):
    _fake(tmp_path, monkeypatch)
    text = P.render_rows(P.lookup(limit=10))
    assert "[推-01] 现象：" in text and "调法：【留用】托不上 ABC" in text
    assert "当时试过、没留用的：试过" in text and "当时的结果：当时" in text
    assert "调法：【" not in text.split("[B-01]")[1].split("[C-01]")[0]
    short = P.render_rows(P.lookup(limit=10), limit_chars=60)
    assert "还有 4 行，用 row_id 取全文" in short
    s = P.render_settled(P.settled("t", "推"))
    assert "枪：d0" in s and "d1" in s and "不要：—" not in s


def test_add_row_and_push(tmp_path, monkeypatch):
    _fake(tmp_path, monkeypatch)
    root = tmp_path / "ws"
    good = {"phenomenon": "p", "judgment": "j", "adjustment": "a", "confirm": "c", "result": "r", "step": "S2"}
    with pytest.raises(ValueError, match="缺少必填项：.*confirm"):
        P.add_row(root, {k: v for k, v in good.items() if k != "confirm"})
    with pytest.raises(ValueError, match="step.*segment"):
        P.add_row(root, {k: v for k, v in good.items() if k != "step"})
    with pytest.raises(ValueError, match="step 只能是"):
        P.add_row(root, dict(good, step="S9"))
    rec = P.add_row(root, dict(good, segment="新段", attempt="att-1"))
    assert rec["id"].startswith("new-") and rec["origin"] == "agent" and rec["at"]
    assert P.new_rows(root) == [rec]
    assert "[new-" in P.render_rows(P.new_rows(root))
    P.log_push(root, "att-1", ["推-01", "A-01"], "检查没过")
    pushed = P.pushed(root)
    assert pushed[0]["attempt"] == "att-1" and pushed[0]["rows"] == ["推-01", "A-01"] and pushed[0]["why"] == "检查没过"
    assert P.pushed(tmp_path / "none") == [] and P.new_rows(tmp_path / "none") == []


def test_missing_content_is_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "_package", lambda: tmp_path / "empty")
    assert P.workflow() is None and P.workflow("01_ignite") is None
    assert P.steps() == () and P.segments("01_ignite") == ()
    assert P.step_card("S1") is None and P.settled("01_ignite", "推") == []
    assert P.lookup(task="01_ignite", segment="托", query="小指") == [] and P.lookup(row_id="托-01") == []
    assert P.for_funnel("01_ignite", "index_on_slider") == {"event": "index_on_slider", "segments": [], "settled": []}
    assert P.route_text("01_ignite") == "" and P.render_step("S1") == ""
    assert P.index_text(segment="托") == "" and P.index_text(step="S3") == ""
    assert P.render_rows([]) == "" and P.render_settled([]) == ""
    assert P.progress([{"step": None}, {}]) == {"steps": [], "current": None, "skipped": [], "unstaged": 2}
    bad = tmp_path / "bad"
    (bad / "workflows").mkdir(parents=True)
    (bad / "workflows" / "f501-reference-first.json").write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(P, "_package", lambda: bad)
    assert P.workflow() is None and P.steps() == ()


def test_progress(tmp_path, monkeypatch):
    _fake(tmp_path, monkeypatch)
    ok = {"checks": [{"name": "a", "state": "pass"}], "images": []}
    attempts = [
        {"step": "S2", "status": "failed", "started": "t1", "review": {"checks": [{"name": "a", "state": "fail"}]}},
        {"step": "S2", "status": "finished", "started": "t2", "finished": "t3", "review": ok},
        {"step": "S2", "status": "running", "started": "t4"},
        {"status": "finished"},
    ]
    p = P.progress(attempts)
    s1, s2 = p["steps"]
    assert s1 == {"id": "S1", "title": "一", "robust_level": None, "attempts": 0, "last_status": None,
                  "review": "none", "review_at": None}
    assert s2["attempts"] == 3 and s2["last_status"] == "running" and s2["review"] == "pass" and s2["review_at"] == "t3"
    assert p["current"] == "S2" and p["skipped"] == ["S1"] and p["unstaged"] == 1
    attempts.append({"step": "S2", "status": "finished", "review": {
        "checks": [{"name": "a", "state": "pass"}, {"name": "b", "state": "unknown"}]}})
    attempts.append({"step": "S1", "status": "failed", "review": {"checks": [
        {"name": "a", "state": "pass"}, {"name": "b", "state": "fail"}]}})
    p = P.progress(attempts)
    assert [s["review"] for s in p["steps"]] == ["fail", "partial"]
    assert p["current"] == "S1" and p["skipped"] == []
