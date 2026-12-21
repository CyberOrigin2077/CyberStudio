"""End to end through the real entry points: ./research, studio.record / studio.review, studio_lab route / experience /
experience_add, then the dashboard page, for one simulated 01_ignite research. Checks that what the real entry points
write is read back the same way by playbook.progress, studio_lab(action='route') and fresh_view.

Uses the real route and experience content (skipped when this install has none). No server, no simulation, no service.
Run as a script with a directory to keep the room for a look: ``python tests/unit/test_studio_route_e2e.py <目录>``.
"""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import re
import shutil
import struct
import sys
from urllib.parse import unquote
import zlib

import pytest

from studio_session import attempts as A, env as E, fresh_view as V, lab_tools as L, playbook as P, research_run as R

HERE = Path(A.__file__).resolve().parent
RID = "1221-000000-e2e0aa"
SID = "studio-" + RID
TASK = "01_ignite"
NAMES = ("studio", "lab_physics", "lab_program", "lab_gait", "lab_scan", "lab_pyctrl", "lab_search")
IMAGE = "out/review-s3.png"
S3_FAIL = ("松手后枪不动", "fail", "松手时把枪带偏 3 cm")
S5_PHEN = "提起时小指没有力，枪往下滑"
NEW_ROW = dict(phenomenon="提起时小指没有力，枪顺着手掌往下滑", judgment="小指没有伸到枪柄下方，承重只靠无名指",
               adjustment="下托时四指先进入枪柄下方再提起", confirm="提起后侧视看小指在枪柄下方、枪不下滑",
               result="枪稳定离桌", evidence="本机运动学检查", note="e2e 模拟", step="S5", segment="托")


def _png(path):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00")) + chunk(b"IEND", b""))


def _said(fn, *a, **k):
    """Python-level stdout of one call (the ./research child writes to the real fd and is not in it)."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        value = fn(*a, **k)
    return value, buf.getvalue()


def scenario(base, mp):
    """Steps 1–7 in a fresh room under ``base``; ``mp`` is a pytest MonkeyPatch. Returns what each step gave back."""
    base = Path(base)
    room, kit = base / "room", base / "kit"
    room.mkdir(parents=True)
    kit.mkdir()
    mp.setenv("CYBERSTUDIO_ROOM", str(room))
    for k in ("CYBERSTUDIO_WHERE", "CYBERSTUDIO_SEARCH_WORKERS"):mp.delenv(k, raising=False)
    E.write(room / "room.json", dict(session=SID, fresh=True, package=str(kit), port=4343))
    ws = room / "workspace" / SID
    ws.mkdir(parents=True)
    shutil.copyfile(HERE / "lab_sdk.py", ws / "studio.py")
    for name in ("lab_physics.py", "lab_program.py", "lab_gait.py", "lab_scan.py", "lab_pyctrl.py"):
        shutil.copyfile(HERE / name, ws / name)
    (ws / "task.json").write_text(json.dumps(dict(task=TASK)))
    (ws / "one.py").write_text("print('脚本自己的输出')\n")
    _png(ws / IMAGE)
    mp.chdir(ws)
    mp.syspath_prepend(str(ws))
    for n in NAMES:mp.delitem(sys.modules, n, raising=False)
    spec = importlib.util.spec_from_file_location("studio", ws / "studio.py")
    studio = importlib.util.module_from_spec(spec)
    mp.setitem(sys.modules, "studio", studio)
    spec.loader.exec_module(studio)
    # studio_lab: the same active research the platform would have; the fresh-room authorisation check is bypassed
    # like in test_studio_route_records (it needs the server profile digest).
    setup = dict(id=SID, task=TASK, approved=True, state="active", active_run=RID, gpu_seconds=3600, project_id="proj-e2e")
    E.write(E.run_path(RID) / "run.json", dict(id=RID, host_session=SID, project_id="proj-e2e", started=0, events=[], reports={},
                                                gpu=dict(jobs=[], budget=dict(seconds=3600), available_seconds=3600)))
    mp.setattr(L.selection, "validate", lambda setup: None)

    def lab(**args):
        return L.dispatch(None, setup, L.Lab.model_validate(args))

    o = dict(room=room, ws=ws, codes=[], said={})
    # 1
    code, o["said"]["research_s1"] = _said(R.run, ["--step", "S1", "--", "one.py"], cwd=ws)
    o["codes"].append(code)
    # 2
    o["review_s1"], o["said"]["review_s1"] = _said(studio.review, "S1", [("输入文件齐全", "pass"), ("首帧与任务起始关键帧一致", "pass")])
    # 3
    o["record_s3"], o["said"]["record_s3"] = _said(studio.record, title="修推枪参考", method="kinematic", step="S3", segment="推",
                                                   phenomenon="松手时把枪带偏")
    o["review_s3"], o["said"]["review_s3"] = _said(studio.review, "S3", [("穿透不超过 1 mm", "pass", "最大 0.6 mm"), S3_FAIL],
                                                   segment="推", images=[IMAGE])
    # 4
    code, o["said"]["research_s5"] = _said(R.run, ["--step", "S5", "--segment", "托", "--phenomenon", S5_PHEN, "one.py"], cwd=ws)
    o["codes"].append(code)
    # 5
    code, o["said"]["research_none"] = _said(R.run, ["one.py"], cwd=ws)
    o["codes"].append(code)
    # 6
    o["route"] = lab(action="route")
    o["exp_query"] = lab(action="experience", segment="托", query="小指 没有力")
    o["exp_row"] = lab(action="experience", row_id="托-18")
    o["s5_attempt"] = A.load()[4]["id"]
    o["added"] = lab(action="experience_add", row=dict(NEW_ROW, attempt=o["s5_attempt"]))
    # 7
    page = dict(id=SID, task=TASK, title="点燃三根蜡烛", host="Claude Code", server="fuwuqi", gpu="3")
    V.write(page, dict(id=RID, status="running", events=[], delegations=[], gpu=dict(budget=dict(seconds=600), jobs=[])))
    o["page"] = room / "index.html"
    o["html"] = o["page"].read_text(encoding="utf-8")
    return o


def _full(rows_ids, text):
    """Ids among ``rows_ids`` whose whole rendered row is not in ``text``."""
    out = []
    for rid in rows_ids:
        hit = P.lookup(row_id=rid)
        if not hit or P.render_row(hit[0]) not in text:out.append(rid)
    return out


def _cells(flow):
    return ['<div class="fs ' + c for c in flow.split('<div class="fs ')[1:]]


def check(o):
    """{"a": [problems], …}; an empty list means the item is right."""
    root, bad = o["room"], {k: [] for k in ("a", "b", "c", "c_record", "d", "e", "f", "g")}
    att = A.load(root)
    ids = [a["id"] for a in att]
    # a. records
    want = [dict(step="S1"), dict(step="S1", review=True), dict(step="S3", segment="推", phenomenon="松手时把枪带偏"),
            dict(step="S3", segment="推", review=True), dict(step="S5", segment="托", phenomenon=S5_PHEN), dict()]
    if len(att) != len(want):bad["a"].append(f"应有 {len(want)} 条尝试，实际 {len(att)} 条")
    for i, (a, w) in enumerate(zip(att, want), 1):
        for key in ("step", "segment", "phenomenon"):
            if a.get(key) != w.get(key):bad["a"].append(f"#{i} {key}={a.get(key)!r}，应为 {w.get(key)!r}")
        if w.get("review"):
            r = a.get("review") or {}
            if not (a.get("result") or {}).get("funnel"):bad["a"].append(f"#{i} 复看记录没有 result.funnel")
            if [c.get("state") for c in r.get("checks") or []] != (["pass", "pass"] if a["step"] == "S1" else ["pass", "fail"]):
                bad["a"].append(f"#{i} 复看检查项不对：{r.get('checks')}")
            if a["step"] == "S3" and (r.get("images") != [IMAGE] or r["checks"][1].get("note") != S3_FAIL[2]):
                bad["a"].append(f"#{i} 复看的图片或备注不对：{r}")
        elif "review" in a:bad["a"].append(f"#{i} 不该有 review")
    if [a.get("method") for a in att[1:4]] != ["analysis", "kinematic", "analysis"]:bad["a"].append("方法类别不对")
    # b. progress
    prog = P.progress(att, TASK)
    st = {s["id"]: s for s in prog["steps"]}
    for sid, review, n in (("S1", "pass", 2), ("S2", "none", 0), ("S3", "fail", 2), ("S4", "none", 0), ("S5", "none", 1)):
        if (st.get(sid, {}).get("review"), st.get(sid, {}).get("attempts")) != (review, n):
            bad["b"].append(f"{sid}: review={st.get(sid, {}).get('review')} attempts={st.get(sid, {}).get('attempts')}，应为 {review} / {n}")
    order = [s["id"] for s in prog["steps"]]
    defined = [s["id"] for s in prog["steps"][:order.index(prog["current"])] if s["review"] == "none"] if prog["current"] in order else None
    if prog["current"] != "S5":bad["b"].append(f"current={prog['current']}")
    if prog["skipped"] != ["S2", "S4"] or prog["skipped"] != defined:bad["b"].append(f"skipped={prog['skipped']}，按定义算是 {defined}")
    if prog["unstaged"] != 1:bad["b"].append(f"unstaged={prog['unstaged']}")
    # c. pushes: why, attempt, and only rows whose full text was shown in that reply
    pushes = P.pushed(root)
    said = o["said"]
    expect = [("review", ids[3], said["review_s3"]),
              ("phenomenon", ids[4], said["research_s5"]), ("lookup", None, o["exp_query"]["text"]),
              ("lookup", None, o["exp_row"]["text"])]
    got = [(p.get("why"), p.get("attempt")) for p in pushes]
    left = list(pushes)
    for why, aid, text in expect:
        hit = [p for p in left if (p.get("why"), p.get("attempt")) == (why, aid)]
        if not hit:
            bad["c"].append(f"缺一条 why={why} attempt={aid}（实际：{got}）")
            continue
        p = hit[0]
        left.remove(p)
        if not p.get("rows"):bad["c"].append(f"why={why} attempt={aid} 的 rows 为空")
        cut = _full(p.get("rows") or [], text)
        if cut:bad["c"].append(f"why={why} attempt={aid} 的 rows 里 {cut} 没有在那次回话里给出全文")
    # studio.record(phenomenon=…) is an entry where the agent reports a phenomenon (共同约定 第 2 步), but it neither prints
    # nor logs colleagues' rows; kept apart so the gap shows as an expected failure until it is decided.
    if not [p for p in pushes if (p.get("why"), p.get("attempt")) == ("phenomenon", ids[2])]:
        bad["c_record"].append("studio.record(phenomenon=…) 没有给同事经验，也没有记推送")
    if len(pushes) != len(expect) + 1:bad["c"].append(f"共 {len(pushes)} 条推送，预期 {len(expect) + 1} 条：{got}")
    if o["exp_row"]["rows"] and [p for p in pushes if p.get("rows") == ["托-18"]] == []:bad["c"].append("按编号取托-18 没有记推送")
    # d. new rows
    new = P.new_rows(root)
    if len(new) != 1:bad["d"].append(f"experience-new.jsonl 有 {len(new)} 条")
    else:
        row = new[0]
        need = dict(NEW_ROW, attempt=o["s5_attempt"], task=TASK, origin="agent")
        diff = {k: row.get(k) for k, v in need.items() if row.get(k) != v}
        if diff or not row.get("id") or not row.get("at"):bad["d"].append(f"字段不对：{diff}，id={row.get('id')} at={row.get('at')}")
    # e. page
    html = o["html"]
    if 'id="flow"' not in html:bad["e"].append("页面没有流程块")
    else:
        flow = html[html.index('id="flow"'):html.index('id="attempts"')]
        cells = _cells(flow)
        if len(cells) != 8:bad["e"].append(f"流程块有 {len(cells)} 步")
        for i, s in enumerate(P.steps(), 1):
            if f"第 {i} 步　{V.esc(P.step_card(s)['title'])}" not in flow:bad["e"].append(f"流程块缺第 {i} 步")
        if len(cells) == 8:
            for i, text in ((0, "已复看 · 通过"), (2, "已复看 · 有没过的项"), (4, "当前在这一步"), (4, "有 1 次尝试 · 还没复看")):
                if text not in cells[i]:bad["e"].append(f"第 {i + 1} 步没有「{text}」")
            if sum("当前在这一步" in c for c in cells) != 1:bad["e"].append("「当前在这一步」不止一处")
        for text in ("第 2、4 步还没有复看记录，已经在做第 5 步。", "有 1 次尝试没有标步骤，不计入上面的进度。"):
            if text not in flow:bad["e"].append(f"流程块没有「{text}」")
    cards = html[html.index('id="attempts"'):html.index('class="baseline"')]
    for text in ('class="tag step">第 3 步 修参考（运动学）', "推 · 推枪到桌沿", "托 · 下托与提起", "看到的现象：松手时把枪带偏",
                 f"看到的现象：{S5_PHEN}", "<td>松手后枪不动</td>", ">没过</td>", f"<td>{S3_FAIL[2]}</td>"):
        if text not in cards:bad["e"].append(f"尝试卡片里没有「{text}」")
    imgs = re.findall(r'<div class="shots"><a href="([^"]+)"><img src="([^"]+)"', cards)
    if not imgs:bad["e"].append("复看没有图片链接")
    for href, src in imgs:
        if href.startswith("file:") or src.startswith("file:"):bad["e"].append(f"图片链接是 file://：{href}")
        if not (root / unquote(href)).is_file():bad["e"].append(f"图片链接指向的文件不存在：{href}")
    if 'id="pushed"' not in html:bad["e"].append("页面没有「平台给过代理的同事经验」")
    else:
        part = html[html.index('id="pushed"'):]
        part = part[:part.index("</section>")]
        for p in pushes:
            for rid in p.get("rows") or []:
                m = re.search(rf"<code>{re.escape(rid)}</code>( [^<]+)?", part)
                if not m or not (m.group(1) or "").strip():bad["e"].append(f"推送表里 {rid} 后面没有现象摘要")
    if 'id="new-rows"' not in html or V.esc(NEW_ROW["phenomenon"]) not in html[html.index('id="new-rows"'):]:
        bad["e"].append("「这次新记下的现象」里没有新记的那一条")
    # f. exit codes and leaked text in the route blocks
    if o["codes"] != [0, 0, 0]:bad["f"].append(f"./research 退出码 {o['codes']}")
    for name, text in said.items():
        for leak in ("Traceback", "None", "流程提示没能生成", "Error"):
            if leak in text:bad["f"].append(f"{name} 的输出里有「{leak}」")
    for name in ("research_s1", "research_s5", "research_none"):
        if R.HEAD not in said[name]:bad["f"].append(f"{name} 没有流程块")
    if 'id="flow"' in html and re.search(r"None|Traceback", html[html.index('id="flow"'):html.index('id="attempts"')]):
        bad["f"].append("页面流程块里有 None 或报错")
    # g. route action
    route = o["route"]
    if route.get("progress") != prog:bad["g"].append("route 的 progress 和 playbook.progress 不一致")
    if route.get("text") != P.route_text(TASK):bad["g"].append("route 的 text 不是 playbook.route_text")
    return bad


@pytest.mark.skipif(not P.steps() or not P.lookup(row_id="托-18"), reason="这个安装没有随包的推荐路线或经验数据")
def test_route_end_to_end(tmp_path, monkeypatch):
    o = scenario(tmp_path / "e2e", monkeypatch)
    bad = check(o)
    assert {k: v for k, v in bad.items() if v and k != "c_record"} == {}


@pytest.mark.skipif(not P.steps() or not P.lookup(row_id="托-18"), reason="这个安装没有随包的推荐路线或经验数据")
def test_record_with_a_phenomenon_pushes_experience(tmp_path, monkeypatch):
    assert check(scenario(tmp_path / "e2e", monkeypatch))["c_record"] == []


if __name__ == "__main__":
    with pytest.MonkeyPatch.context() as mp:
        o = scenario(Path(sys.argv[1]).resolve(), mp)
        for k, v in check(o).items():
            print(k, "对" if not v else "不对：" + "；".join(v))
        for name, text in o["said"].items():
            print(f"==== {name}\n{text}")
        print("页面：", o["page"])
