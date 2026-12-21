"""首用看板（fresh_view.write 生成的 index.html）：尝试记录、三态漏斗、曲线、同事基线、本机守护、未登记产物。

全部用构造的 attempts.jsonl / guard.jsonl / 曲线文件，不跑仿真、不连服务器。
"""
import json
import re

import numpy as np
import pytest

from studio_session import attempts as AT, env as E, fresh_view as V, lab_charts as C

RID="1221-110000-abcdef"
SID="studio-"+RID


@pytest.fixture
def room(tmp_path,monkeypatch):
    root=tmp_path/"room"
    kit=tmp_path/"kit"
    kit.mkdir()
    monkeypatch.setenv("CYBERSTUDIO_ROOM",str(root))
    root.mkdir()
    E.write(root/"room.json",dict(session=SID,fresh=True,package=str(kit),port=4343))
    ws=root/"workspace"/SID
    for d in ("out","notes","remote/run-1"):(ws/d).mkdir(parents=True)
    return E.home(),ws


def page(task=E.B,jobs=()):
    setup=dict(id=SID,task=task,title="双手拉出椅子",host="Claude Code",server="fuwuqi",gpu="3")
    state=dict(id=RID,status="running",events=[],delegations=[],gpu=dict(budget=dict(seconds=600),jobs=list(jobs)))
    V.write(setup,state)
    return (E.home()/"index.html").read_text(encoding="utf-8")


def jsonl(path,rows):
    path.write_text("".join(json.dumps(r)+"\n" for r in rows))


def build(root,ws):
    jsonl(ws/"out/train.jsonl",[dict(update=i,mean_return=i*1.5,pull_m=0.01*i) for i in range(20)])
    jsonl(ws/"notes/search.jsonl",[dict(round=i,scores=[0.02*i,0.01*i,0.015*i]) for i in range(12)])
    t=np.arange(0,4,0.02)
    names=["time","forward","left_load","right_load","nonhand_load"]
    np.savez_compressed(ws/"out/ep.npz",names=names,signals=np.c_[t,0.05*t,3+0*t,2+0*t,0*t],hz=50,qpos=np.zeros((len(t),3)))
    (ws/"out/walk.mp4").write_bytes(b"\0"*16)
    (ws/"remote/run-1/log.txt").write_text("x")
    (ws/"out/stray.npz").write_bytes(b"\0")
    (ws/"notes/stray.txt").write_text("x")
    (ws/"notes/.DS_Store").write_text("x")
    funnel=[dict(name="站稳",state="pass"),dict(name="走到椅旁",state="pass"),dict(name="双扶手受力",state="fail",value=0.2),
            dict(name="外拉",state="not_reached",value=0),dict(name="椅子静止",state="not_reached")]
    a=AT.start(root,where="server",method="policy-search",method_detail="对称扰动",title="<script>alert(1)</script> 手腕反馈搜索",
               reason="双手先同时受力再外拉",evidence="sim-server",control_source="agent",
               curves=[dict(kind="search",path="notes/search.jsonl",metric="pull_m"),dict(kind="training",path="out/train.jsonl"),
                       dict(kind="episode",path="out/ep.npz"),dict(kind="training",path="out/gone.jsonl")],
               artifacts=["out/ep.npz","out/walk.mp4","out/missing.npz","remote/run-1"])
    AT.update(a,root,status="finished",result=dict(funnel=funnel,metrics=dict(pull_m=0.12,both_loaded_frac=0.4)),
              cost=dict(wall_s=90,gpu_s=0,peak_rss_mb=812.4),verdict=dict(state="fail",criteria="lab_physics 冻结判据"))
    AT.start(root,where="local",method="rl-neural",title="PPO 试跑",evidence="sim-local",control_source="colleague-method")
    jsonl(root/"guard.jsonl",[dict(at="2026-12-21T11:00:00+08:00",pid=4242,pgid=4242,rss_mb=6100.0,command="python batch.py --pool 6",action="term",note="本机内存超过上限"),
                             dict(at="2026-12-21T11:01:00+08:00",pid=4300,pgid=4300,rss_mb=900.0,command="python check.py",action="warn",note="接近上限")])


def test_attempts_funnel_curves_baseline_guard(room):
    root,ws=room
    build(root,ws)
    html=page()
    # 来源、方法、证据、地点都用中文徽标
    for text in ("策略搜索 · 对称扰动","神经网络 RL","代理自写","同事方法（移植）","服务器物理仿真","本机物理仿真","服务器","本机","假设与理由：双手先同时受力再外拉"):
        assert text in html,text
    assert "<script>alert(1)" not in html and "&lt;script&gt;alert(1)" in html
    # 三态：没走到不显示成失败，也不带数值 0
    assert '<li class="s-fail"><span>双扶手受力</span><em>失败</em>' in html
    assert '<li class="s-not_reached"><span>外拉</span><em>没走到</em></li>' in html
    assert '<li class="s-not_reached"><span>椅子静止</span><em>没走到</em></li>' in html
    assert "首个失败事件：双扶手受力（漏斗里第一个失败项）" in html
    assert "墙钟 90.0 秒" in html and "GPU 0.0 秒" in html and "峰值内存 812 MB" in html
    assert "GPU 未记录" in html and "没有记录验收漏斗" in html
    assert "正式验收（冻结标准）：<b>未通过</b>" in html
    # 产物：存在的链接，缺失的如实标注，服务器尝试提示可能未同步
    assert "视频 · walk.mp4" in html and "数据 · ep.npz" in html and "目录 · run-1" in html
    assert "missing.npz · 文件缺失（服务器尝试，可能还没同步到本机）" in html
    assert "服务器物理仿真 · 代理自写" in html  # 视频进入回放选择，带证据类型
    # 曲线：搜索曲线画最优与均值，外拉指标画同事虚线；缺失文件如实显示
    curves=html[html.index('id="attempt-curves"'):]
    assert "每轮最优 · best" in curves and "每轮均值 · mean" in curves
    assert 'class="ref"' in curves and "同事 35.93 cm" in curves and 'stroke-dasharray="9 7"' in curves
    assert "更新次数" in curves and "沿目标方向外拉 · m" in curves and "左扶手法向力 · N" in curves
    assert "文件缺失（服务器尝试，可能还没同步到本机） · out/gone.jsonl" in curves
    # 同事基线单列，标明来源与边界
    base=html[html.index('class="baseline"'):]
    base=base[:base.index("</aside>")]
    assert C.BASELINE_NOTE in base and "椅子移动 35.93 cm" in base and "核心 5.12 s 双手每步均超 1 N" in base
    assert "其他身体部位对椅接触力峰值 0 N" in base and "末秒已松手，椅子静止" in base and "第 450 行" in base
    # 本机守护
    assert "本机守护终止过 1 个进程" in html and "已终止（TERM）" in html and "告警" in html and "本机内存超过上限" in html
    # 未登记产物：stray.npz 和 stray.txt；隐藏文件、被引用的文件和目录不算
    assert re.search(r"下有 2 个文件没有被任何尝试的产物或曲线引用",html)
    assert "out/stray.npz" in html and "notes/stray.txt" in html and "studio.record" in html and "./remote report" in html
    assert "尝试 2 次（本机 1 / 服务器 1）" in html


def test_empty_room_and_ignite_baseline(room):
    html=page(task=E.A)
    assert "还没有尝试记录" in html and "还没有尝试登记曲线文件" in html
    assert "本机守护终止" in html and 'id="guard"' not in html and 'class="hint"' not in html
    base=html[html.index('class="baseline"'):]
    assert "15.828、17.436、20.158 s 依次点亮 3、2、1" in base and "第 447 行" in base and C.BASELINE_NOTE in base
    assert "椅子移动" not in base


def test_unreadable_lines_and_outside_paths(room,tmp_path):
    root,ws=room
    outside=tmp_path/"elsewhere.jsonl"
    jsonl(outside,[dict(step=1,loss=1.0)])
    AT.start(root,where="local",method="analysis",title="外部文件",curves=[dict(kind="training",path=str(outside))])
    with (root/"attempts.jsonl").open("a") as f:f.write("{broken\n")
    jsonl(ws/"out/half.jsonl",[dict(step=1,loss=1.0),dict(step=2,loss=0.5)])
    with (ws/"out/half.jsonl").open("a") as f:f.write("not json\n")
    AT.start(root,where="local",method="analysis",title="半坏曲线",curves=[dict(kind="training",path="out/half.jsonl")])
    (root/"guard.jsonl").write_text("oops\n")
    html=page()
    assert "attempts.jsonl 有 1 行无法解析" in html
    assert "在研究目录外，未读取" in html
    assert "1 行无法解析，已跳过" in html
    assert "guard.jsonl 有 1 行无法解析" in html


def test_formats_written_by_platform_remote_and_search(room):
    """平台作业、./remote、lab_search、lab_worker 各自写的字段都要读对，不把卡号当 GPU 秒。"""
    root,ws=room
    run=ws/"remote-runs/s1"
    (run/"out").mkdir(parents=True)
    (run/"out/roll.mp4").write_bytes(b"\0")
    (run/"run.log").write_text("x")
    a=AT.start(root,where="server",method="policy-search",title="服务器搜索",evidence="sim-server")
    AT.update(a,root,status="finished",cost=dict(wall_s=7200.0,gpu_ids=[],gpu_seconds=0.0,reserved_s=9000),
              artifacts=dict(pulled_to="remote-runs/s1",files={"out/roll.mp4":dict(sha256="x",bytes=1),"run.log":dict(sha256="y",bytes=1)},
                             not_pulled=[dict(path="out/big.npz",bytes=9<<30)],note=None))
    jsonl(ws/"out/search.jsonl",[dict(iteration=i,best=0.1*i,mean=0.05*i,min=0.,center=0.08*i,best_so_far=0.1*i,sigma=0.1,evals=10*i,
                                      failed=0,seconds=1.0,params=dict(n=16,norm=1.0),scores=[0.1*i,None]) for i in range(1,9)])
    AT.update(a,root,curves=[dict(kind="search",path="out/search.jsonl",label="ARS",x="iteration")])
    folder=E.run_path(RID)/"1221-110001-abcdef"
    folder.mkdir(parents=True)
    jsonl(folder/"train_log.jsonl",[dict(rollout=i,steps=2048*i,ep_return=float(i),fall_rate=0.5,losses=dict(value_loss=1.0/i),
                                         reward_terms=dict(track=0.1),updates=i,wall_s=3.0*i) for i in range(1,6)])
    b=AT.start(root,where="platform-job",method="rl-neural",title="平台复验",evidence="sim-server",control_source="platform",job_id="1221-110001-abcdef")
    AT.update(b,root,status="finished",cost=dict(server_seconds=120,queued_seconds=4,reserved_seconds=600,device="cuda",gpu=3),
              result=dict(funnel=[dict(name="不跌倒",state="pass")],task_success=True),
              verdict="正式复验（训练出的策略，parent x，5 个固定扰动回合）：通过 5/5；任务成功（仿真）",
              curves=[dict(kind="training",path=f"sessions/{RID}/1221-110001-abcdef/train_log.jsonl")])
    html=page()
    assert "服务器运行拉回 · 2 个文件" in html and "视频 · out/roll.mp4" in html
    assert "1 个大文件留在服务器 · 只在服务器上" in html
    assert 'class="hint"' not in html  # 拉回目录、被引用的曲线都不算未登记
    assert "墙钟 2.00 小时" in html and "GPU 0.0 秒" in html and "GPU 卡 []" not in html
    assert "墙钟 2.0 分钟（服务器作业时长）" in html and "GPU 卡号 3" in html and "排队 4.0 秒" in html
    card=html[html.index("#2　平台复验"):]
    assert "GPU 未记录" in card[:card.index("</article>")]
    assert "正式验收（冻结标准）：<b>通过</b> · 正式复验（训练出的策略" in html and "正式验收通过 1" in html
    curves=html[html.index('id="attempt-curves"'):]
    assert "迄今最优" in curves and "当前参数" in curves and ">迭代<" in curves
    assert "回合回报均值" in curves and "损失 · value_loss" in curves and ">步数<" in curves
    train=curves[curves.index("平台复验"):]
    assert train.index("回合回报均值")<train.index("损失 · value_loss")<train.index("采样批次")


def test_changed_signals_new_records(room):
    root,_=room
    seen={}
    assert V.changed(seen) and not V.changed(seen)
    AT.start(root,where="local",method="other",title="x")
    assert V.changed(seen) and not V.changed(seen)
    jsonl(root/"guard.jsonl",[dict(action="warn")])
    assert V.changed(seen)
    seen["dashboard"]=(seen["dashboard"][0],seen["dashboard"][1]-60)
    assert V.changed(seen)  # 有尝试时定期刷新，曲线文件变长也能看到


def test_episode_lights_reference_uses_colleague_clock(tmp_path):
    t=np.arange(0,22,0.5)
    f=tmp_path/"ep.npz"
    np.savez(f,names=["time","lit"],signals=np.c_[t,(t>16)+(t>18)+(t>21)])
    html=C.curve_panel("episode",f,"out/ep.npz","点火",E.A)
    assert "已点亮蜡烛数" in html and '<polyline class="ref"' in html and "Flow15 自己的时钟" in html
    assert C.curve_panel("episode",None,"out/x.npz","点火",E.A).count("文件缺失")==1


def test_job_chart_draws_colleague_lines_for_chair(tmp_path):
    jid="1221-110001-abcdef"
    loc=tmp_path/jid
    loc.mkdir()
    t=np.arange(0,1,0.02)
    np.savez(loc/"replay.npz",names=["time","root_error","height","left_load","right_load","forward"],signals=np.c_[t,t,t,t,t,t])
    E.write(loc/"receipt.json",dict(replay_sha=E.sha(loc/"replay.npz")))
    job=dict(id=jid,action="verify",request=dict(config=dict(edits=[])),receipt_sha=E.sha(loc/"receipt.json"))
    html=C.chart(tmp_path,[job],E.B)
    refs=json.loads(re.search(r"refs=(\{.*?\});",html).group(1))
    assert refs["3"][0]["y"]==1.0 and refs["5"][0]["label"]=="同事 35.93 cm"
    assert C.BASELINE_NOTE in html
    assert "refs={}" in C.chart(tmp_path,[job],E.A)


# ---- 推荐路线：流程块、卡片上的步骤与复看、推送记录、新现象 ----

STEPS=[("S1","锁定与输入检查",None),("S2","对齐示范，定下接触顺序",None),("S3","修参考（运动学）",None),("S4","参考的物理检查",None),
       ("S5","无扰动的完整执行","R0"),("S6","小扰动下仍能完成","R1、R2"),("S7","物理参数变化下仍能完成","R3"),("S8","训练网络策略并测泛化","R4")]


def staged(root,ws):
    """自造的尝试：前两步复看通过，第 3 步复看有一项没过，第 5 步有尝试没复看，一条没标步骤。"""
    (ws/"out/s3-front.png").write_bytes(b"\x89PNG")
    ok=dict(checks=[dict(name="输入齐全",state="pass")])
    rows=[dict(id="att-1",where="local",method="analysis",title="锁定输入",step="S1",status="finished",review=ok),
          dict(id="att-2",where="local",method="analysis",title="接触顺序",step="S2",status="finished",review=ok),
          dict(id="att-3",where="local",method="kinematic",title="修推枪参考",step="S3",segment="推",phenomenon="<script>x</script>拇指顶起枪身",status="finished",
               review=dict(checks=[dict(name="穿透不超过 1 mm",state="pass",note="最大 0.6 mm"),dict(name="没有手接触时物体不动",state="fail",note="枪体被顶起 <b>7 mm</b>")],
                           images=["out/s3-front.png","out/none.png"])),
          dict(id="att-4",where="server",method="policy-search",title="无扰动执行",step="S5",segment="推",status="running"),
          dict(id="att-5",where="local",method="other",title="随手试试",status="finished")]
    jsonl(root/"attempts.jsonl",[dict(schema=AT.SCHEMA,op="start",at="2026-12-21T10:00:00+08:00",**r) for r in rows])
    return rows


def stub(monkeypatch,root):
    from studio_session import playbook as P
    def progress(attempts,task=None):
        steps=[dict(id=i,title=t,robust_level=lv,attempts=0,last_status=None,review="none",review_at=None) for i,t,lv in STEPS]
        for s,(n,r) in zip(steps,[(1,"pass"),(1,"pass"),(1,"fail"),(0,"none"),(1,"none")]):s.update(attempts=n,review=r)
        return dict(steps=steps,current="S5",skipped=["S4"],unstaged=1)
    monkeypatch.setattr(P,"progress",progress)
    monkeypatch.setattr(P,"workflow",lambda task=None:dict(tasks={task:dict(segments=[dict(id="推",title="推枪到桌沿")])}))
    monkeypatch.setattr(P,"step_card",lambda step,task=None:dict(id=step,title="t",do=f"{step} 要做的事",deliver="交付物",exit=["关键帧有解","<i>穿透</i>"]))
    monkeypatch.setattr(P,"pushed",lambda r:[dict(at="2026-12-21T10:05:00+08:00",attempt="att-3",rows=["C-3","D-1"],why="review"),
                                             dict(at="2026-12-21T10:09:00+08:00",attempt=None,rows=["C-9"],why="funnel:双扶手受力")])
    monkeypatch.setattr(P,"lookup",lambda **kw:[dict(id=kw["row_id"],phenomenon="拇指伸直时枪体被顶起约 7 mm，"+"后面很长"*20)] if kw.get("row_id")!="C-9" else [])
    monkeypatch.setattr(P,"new_rows",lambda r:[dict(id="new-1",at="2026-12-21T10:10:00+08:00",phenomenon="<script>alert(2)</script>枪口侧翻",
                                                     judgment="推得太快",adjustment="后撤 20 mm 再推",confirm="看侧视",result="平放伸出",step="S3",segment="推",attempt="att-3")])


def test_route_flow_cards_pushes_and_new_rows(room,monkeypatch):
    root,ws=room
    staged(root,ws)
    stub(monkeypatch,root)
    html=page(task=E.A)
    flow=html[html.index('id="flow"'):html.index('id="attempts"')]
    for i,(sid,title,_) in enumerate(STEPS,1):assert f"第 {i} 步　{esc_(title)}" in flow
    assert flow.count('class="fs ')==8 and flow.count(" cur")==1 and "当前在这一步" in flow
    cur=flow[flow.index(" cur"):]
    assert "第 5 步" in cur[:cur.index("</div></details>")+200]
    assert "鲁棒等级 R0" in flow and "已复看 · 通过" in flow and "已复看 · 有没过的项" in flow and "有 1 次尝试 · 还没复看" in flow and "还没开始" in flow
    assert "第 4 步还没有复看记录，已经在做第 5 步。" in flow and "有 1 次尝试没有标步骤，不计入上面的进度。" in flow
    assert "S5 要做的事" in flow and "&lt;i&gt;穿透&lt;/i&gt;" in flow
    assert 'class="alert"' not in flow and "违规" not in html and "错误" not in flow
    # 卡片：步骤、动作段、现象、复看检查项与图
    card=html[html.index('id="att-3"'):]
    card=card[:card.index("</article>")]
    assert "第 3 步 修参考（运动学）" in card and "推 · 推枪到桌沿" in card
    assert "看到的现象：&lt;script&gt;x&lt;/script&gt;拇指顶起枪身" in card
    assert "穿透不超过 1 mm" in card and "最大 0.6 mm" in card and ">没过<" in card and "枪体被顶起 &lt;b&gt;7 mm&lt;/b&gt;" in card
    assert '<img src="workspace/' in card and "s3-front.png" in card and "none.png · 文件缺失" in card and "file://" not in html
    plain=html[html.index('id="att-5"'):]
    plain=plain[:plain.index("</article>")]
    assert 'class="tag step"' not in plain and "看到的现象" not in plain and 'class="review"' not in plain
    # 推送记录：倒序、原因大白话、行编号后跟现象前 40 字，取不到只写编号
    pushed=html[html.index('id="pushed"'):]
    pushed=pushed[:pushed.index("</section>")]
    assert pushed.index("验收漏斗里「双扶手受力」没过")<pushed.index("复看有没过的项")
    assert "#3" in pushed and "<code>C-3</code> 拇指伸直时枪体被顶起约 7 mm" in pushed and "<code>C-9</code></td>" in pushed
    assert "后面很长"*20 not in pushed and "funnel" not in pushed
    # 新现象：转义、标注未经人核对
    new=html[html.index('id="new-rows"'):]
    new=new[:new.index("</section>")]
    assert "&lt;script&gt;alert(2)&lt;/script&gt;枪口侧翻" in new and "<script>alert(2)" not in html
    assert "还没有经人核对" in new and "后撤 20 mm 再推" in new and "第 3 步 修参考（运动学）" in new and "#3" in new


def esc_(s):
    from html import escape
    return escape(s)


def test_route_empty_or_broken_playbook_keeps_page(room,monkeypatch):
    root,ws=room
    staged(root,ws)
    from studio_session import playbook as P
    monkeypatch.setattr(P,"progress",lambda attempts,task=None:dict(steps=[],current=None,skipped=[],unstaged=1))
    monkeypatch.setattr(P,"pushed",lambda r:[])
    monkeypatch.setattr(P,"new_rows",lambda r:[])
    monkeypatch.setattr(P,"workflow",lambda task=None:None)
    html=page(task=E.A)
    assert 'id="flow"' not in html and 'id="pushed"' not in html and 'id="new-rows"' not in html
    assert "修推枪参考" in html and "步骤 S3" in html and "动作段 推" in html  # 没有路线时卡片照常，只标原值
    def boom(*a,**k):raise RuntimeError("坏了")
    monkeypatch.setattr(P,"progress",boom)
    html=page(task=E.A)
    assert 'id="flow"' not in html and "修推枪参考" in html and "穿透不超过 1 mm" in html


def test_route_with_real_playbook(room):
    from studio_session import playbook as P
    if not P.steps():pytest.skip("路线内容文件还不在")
    root,ws=room
    staged(root,ws)
    html=page(task=E.A)
    flow=html[html.index('id="flow"'):html.index('id="attempts"')]
    for i,s in enumerate(P.steps(),1):
        assert f"第 {i} 步　{esc_(P.step_card(s)['title'])}" in flow
    assert flow.count('class="fs ')==8 and "推 · 推枪到桌沿" in html
