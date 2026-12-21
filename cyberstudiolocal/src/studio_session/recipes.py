"""Apollo task definitions. These prescribe goals and evidence, not a sequence of agent calls."""
from __future__ import annotations

from dataclasses import dataclass
from . import env as E


@dataclass(frozen=True)
class Task:
    key: str
    title: str
    window: str
    goal: str
    criteria: str
    limits: str
    lesson: str
    modes: tuple[str,...]
    iterations: int|None
    asset: str
    task: str=E.A

    @property
    def remote(self):
        return self.key in ('pickup','full-chair','full-ignite')

    @property
    def device(self):
        return 'server' if self.remote else 'local'

    @property
    def scope(self):
        return 'gpu' if self.remote else 'dynamics'

    @property
    def option(self):
        return (self.scope,self.task,self.title,self.window)

    @property
    def budget(self):
        if self.remote:
            return '终端授权 GPU 时长，Agent 依据证据选择轮数和实验'
        return f'最多 2 次局部策略搜索，每次 {self.iterations} 轮，5 组配对复验'

    def brief(self):
        return dict(recipe=self.key,task=self.task,title=self.title,window=self.window,goal=self.goal,
                    criteria=self.criteria,limits=self.limits,budget=self.budget,
                    modes=list(self.modes),iterations=self.iterations,lesson=self.lesson)


# All four experiments use the second contributor's Training archive.
TASKS = (
    Task('pickup','取枪与按压','从桌面开始 · T2a / GPU',
         '用 Apollo 左手取起点火枪，调整抓握并用食指扣压。训练自己的策略，检查在扰动下能否完成。',
         '只统计终止前的有效轨迹。分开报告提离、持握、食指触发、末态成功和联合通过数。',
         '只覆盖 F240–426，未到三根蜡烛。仿真接触标签不能证明实际承重。',
         'f501-dynamics-t2a',('train-contact','train-base'),None,''),
    Task('press','在手承托与扣压','已握持 · 0.60 秒 / 本机',
         '保持工具在手，依据实际受力和滑块位置训练局部反馈，检验扰动下的持续承托与有效扣压。',
         '逐步检查承托、按压与超行程，记录配对改善和退化。',
         '已握持后的短窗，不覆盖取枪或点亮。',
         'f501-dynamics-support',('both','support','index'),6,'dynamics'),
    Task('release','放回工具并松手','圆桌交接 · 1.20 秒 / 本机',
         '将点火工具放回圆桌，训练撤手时的控制调整，检查桌面接住后能否松手并保持稳定。',
         '核对桌面支撑、最后一次手部接触、物体落点和撤手后漂移。报告邻物碰撞与失败样本。',
         '只测放置和松手短窗，开发判据不替代整段任务验收。',
         'f501-dynamics-handoff',('both','fingers','arm'),3,'release'),
    Task('chair','双手拉椅并撤手','双扶手 · 14.72 秒 / 本机',
         '让 Apollo 双手分别作用于两侧扶手，向外拉椅子，松手后保持直立稳定。禁止用腿顶椅子或抓靠背代偿。',
         '量化左右支撑、非手接触、外拉距离、撤手稳定。区分局部训练窗口和全椅段复验。',
         '从已交接状态开始，训练仅调整末段控制。不能由整椅受力推断双侧扶手分区承重。',
         'f501-dynamics-chair-load',('both','support','release'),2,'chair',E.B),
)
RESEARCH_TASKS=(
    Task("full-ignite","取枪点亮三根蜡烛并放回圆桌","F210–1099",
         "从任务起始状态出发，走近长桌，左手取起点火枪（拇指与中、无名、小指承重，离桌后食指入孔），按 3、2、1 依次点亮三根蜡烛，"
         "转身携枪走到圆桌放下，松手撤离。",
         "正式验收按冻结协议 F501.whole-window.sim.v4 逐个 1 ms 物理子步判定：左手握持（拇指接触，且中、无名、小指里至少一根接触）时枪比初始高出至少 2 cm；"
         "食指实际压在扳机滑块上、行程大于 4 mm 且枪尖距某根灯芯不超过 50 mm，这个条件对该灯芯连续成立 100 毫秒以上记点亮，"
         "每根只记一次，不必松开复位，可以扣住不放依次点，必须按 3、2、1 顺序；"
         "从提起到圆桌承重，每个子步都保持上述握持；圆桌先承重再松手，最后 1 秒手不碰枪，枪由圆桌支撑、"
         "线速度不超过 0.01 m/s、角速度不超过 0.1 rad/s；全程不跌倒，右手不碰枪，机器人和枪不碰烛台、蜡烛、电话、"
         "桌上杯瓶盘与椅子（话筒只记录接触力，不计入判定），不许外力、焊接或在物理步之外改写状态。每个事件报 pass / fail / not_reached 和最早失败项。"
         "同事的单次无扰动结果：15.828、17.436、20.158 s 依次点亮，抬起后握持不中断，放枪后中心误差约 6.7 mm。",
         "示范时长不是验收标准，可以整窗重新定时，探索时可指定回合时长或从保存的中段状态起步。"
         "正式验收从任务起始状态开始，回合上限不少于 60 s；仿真通过不代表真机。","f501-new-ignite-lift-before-index",(),None,"",E.A),
    Task("full-chair","绕行、双手拉椅并松手","F1100–1380",
         "从圆桌旁绕行到椅子，弯腰用双手分别握住两侧扶手，把椅子直立向外拉出约 35 cm，然后卸力松手撤离，椅子保持直立静止。",
         "正式验收按冻结协议 F501.whole-window.sim.v4 逐个 1 ms 物理子步判定：从椅子位移首次超过 1 cm 到位移达到 0.35 m，"
         "每一步左手对左扶手、右手对右扶手的力都大于 1 N，椅子直立度保持在 0.95 以上；结束时位移仍不少于 0.35 m、"
         "沿目标方向不少于 0.30 m；最后 1 秒手不碰椅，椅子线速度不超过 0.01 m/s、角速度不超过 0.1 rad/s；"
         "全程不跌倒，腿、躯干等非手部位和靠背零接触，不碰桌上邻物和点火枪，不许外力或在物理步之外改写状态。"
         "每个事件报 pass / fail / not_reached 和最早失败项。同事的单次无扰动结果：核心 5.12 s 双手每步都超过 1 N，"
         "移动 35.93 cm，非手触椅峰值 0 N，末秒已松手、椅子静止。",
         "示范时长不是验收标准，可以整窗重新定时，探索时可指定回合时长或从保存的中段状态起步。"
         "正式验收从任务起始状态开始，回合上限不少于 40 s；仿真通过不代表真机。","f501-new-chair-armrest",(),None,"",E.B))
BY_ID={t.key:t for t in TASKS+RESEARCH_TASKS}


def grant(seconds):
    return f"GPU 授权 {seconds/3600:g} 小时 · 团队按证据安排轮数、分支与复验"


def mission(cfg):
    if cfg.get("fresh"):
        return (cfg["mission"]["goal"]+" 请使用原生编程工具和研究团队开展这次全新的独立研究，先阅读本工作区 AGENTS.md、RESEARCH.md、ledger.json 和 inputs 里的数据说明（KIT.md、DATA.md），看一下 BRIEF 或 RESEARCH 里的推荐路线，说明打算从第几步做起。"
                "根据已有素材、经验、工具和算力自己决定方法、实验顺序和并行规模：神经网络强化学习、无梯度策略搜索、反馈控制、轨迹优化或它们的组合都可以。"
                "重计算放在已选服务器，本机只做单次轻量检查；共享服务器只用空闲的卡；每次尝试都记录下来。"
                "正式验收用冻结的判据，从任务起始状态开始。根据证据安排回溯、改进与停止，无需为了耗尽预算而重复训练。")
    t=BY_ID[cfg['recipe']]
    if cfg.get('gpu_seconds'):
        prior=cfg.get('imported')
        start=(f"从用户在终端选择的 {prior['action']} 作业 {prior['id']} 第 {prior['iteration']} 轮接续。" if prior
               else "从同事的 V17 model_5500 权重开始。")
        return (f"开始 CyberStudio 自主研究。Apollo × CyberHand（CyberDex）。{t.goal}{t.criteria}"
                f"{grant(cfg['gpu_seconds'])}。{start}读取当前状态、团队、研究技能与经验，依据实测调度专业子代理，在服务器训练用户自己的策略。"
                "如遇错误，检查诊断，决定重试、修改参考或回溯，保留失败。选择策略并独立复验、审核、归档。"
                "有作业在跑就交还终端等待。只向用户报告关键进度、证据、下一步。")
    method=('依照旧会话的原始授权和已有作业接续，提交后可把等待交给工作台。'
            if t.remote else '按基线暴露的物理问题选择反馈通道，训练并独立重载复验。')
    return (f"开始 CyberStudio 研究。F501 · Apollo + CyberHand（CyberDex）。{t.goal}"
            f"{t.criteria} {method} 预算为{cfg['mission']['budget']}。请实际调度专业子代理，读取技能和有来源的经验，"
            "根据证据决定分工、回溯或有依据地停止。给出工作台链接、实测结果和未解决项。")


def instructions(cfg):
    if cfg.get("fresh"):
        from .fresh import guide
        return guide(cfg)
    t=BY_ID[cfg['recipe']]
    common=(f"当前已确认研究为 {t.title}（{t.key}），{t.window}。{t.goal}{t.criteria}{t.limits}\n"
            f"先用 studio_status 读取本会话，若尚无项目则 studio_open 仅传 goal，其他字段已由终端确定。"
            f"读 team-protocol、dynamics-research、training-handoff。用 memory_search(task='{t.task}',"
            f"robot='Apollo',scene='F501',tags=['dynamics'])，重点核对 {t.lesson} 的全文和适用条件。\n"
            "主代理用 team_delegate 分派，from_instance 用 lead_instance_id。实际使用宿主子代理，若无法启动如实说明兼任。"
            "用户可见回答最多三行，只写当前状态、关键结果和接下来要做的事。完整证据记入平台。按委派号 team_report，写明决策依据和证据。处理每次 hand_back 并按需重新委派。根委派也要回报。"
            "状态、计划、历史材料不算本次运行。原生工具可用于本地编程和调试。服务器预算按已确认的作业入口结算。\n")
    if cfg.get('gpu_seconds'):
        return common+(
            f"本项目授权 {cfg['server']} GPU {cfg['gpu']}，{grant(cfg['gpu_seconds'])}。"
            "用 studio_gpu(action='plan') 查看原训练器参数，studio_status 查看 gpu.available_seconds、历史实验、委派。"
            "训练与评测由主实例直接 team_delegate，执行者每份委派执行一项实验，budget.runs=1，按剩余时间给 gpu_hours，给复验留足时间。"
            "完成后 team_report 引用 evidence.memory 中的作业 memory_id，下一委派可回收未用时长。"
            "studio_gpu(action='submit',job=...,reason=...,delegation_id=...)。异步提交后直接把等待交还终端，不轮询。"
            "由 cyber-mimic 选 train-base 或 train-contact，必须传 iterations=本次新增轮数。可用 options 指定计划中列出的原生参数。"
            "注意 wm_only_iters，save_interval 影响检查点频率。根据证据选择初始、续训 mode=resume 或分支 mode=fork，后两者传 parent_job_id，"
            "可传 checkpoint=已有轮数，否则用最新。若有 imported，首轮使用用户所选父策略。resume 恢复原网络和优化器，回放池、随机数状态重新初始化。"
            "action=reference 用 sample 查询采样点、阶段和关节，edits=[{joint,start,peak,end,delta_rad}] 可在副本试修。新训练或 fork 提交相同 edits 才实际使用，"
            "fork 默认继承父参考，传 [] 回到原参考。action=inspect,job_id 查看日志或按阶段统计的有效前缀与接触诊断。错误时按证据另派、回溯或说明阻塞。"
            "physics-eval 的 eval 可查原权重，probe(parent_job_id,checkpoint) 用独立开发初态诊断，用于比较候选。"
            "选定后由 physics-eval 提交 recheck 指定 parent_job_id 和可选 checkpoint，固定 32 回合、原参考、种子 123，正式复验后冻结，不能再调参。"
            "audit 独立回报必须同时引用所选训练和正式复验的 memory_id。审核证据可用则 done 且顶层 review_verdict=accept_dynamics，不代表任务成功。"
            "处理所有交接和根回报，studio_finish(project_id,conclusion) 归档。无法推进请明确缺口。")
    if t.remote:
        return common+(
            f"用户已在终端授权本项目使用 {cfg['server']} GPU {cfg['gpu']}，{cfg['mission']['budget']}。"
            "通过 studio_gpu(action='submit',job=...,delegation_id=...,reason=...) 启动单项。"
            "可选先由 physics-eval 评测原 V17 的 eval。主代理依据经验选择 train-contact 或 train-base 的一个交给 cyber-mimic。"
            "每次都新委派，budget.runs=1。训练预算 gpu_hours=2，评测各 0.5。"
            "作业独立异步执行。提交后不要重复提交或反复查询。向工作台交还等待，系统会等完成再通知主代理。"
            "续接时用 studio_status 取回执，将已完工的 memory_id 放入执行者 team_report 的 evidence.memory，不要填进 runs。"
            "委派 physics-eval 用 recheck 复验本轮权重。审核者 audit 的 done 回报必须 evidence.memory 引用训练和复验两项，顶层 review_verdict=accept_dynamics。"
            "最后 studio_finish 只传 project_id 与 conclusion 保存。有效性不足也归档。")
    return common+(
        f"仅使用本机 studio_dynamics。可选的训练 mode 为 {', '.join(t.modes)}。{t.budget}。"
        "用 baseline 复算初态与控制，根据实测决定 train 的方案。可以在开发扰动下改派，再做一次有依据的训练。"
        "独立委派 evaluate(policy_id=所选策略编号)，只评一次。每位执行者在 evidence.runs 引用自己的真实运行。"
        "audit 给 done 回报，顶层 review_verdict=accept_dynamics，同时引用所选训练和复验运行。"
        "最后 studio_finish 指定 training_run、inspection_run 和结论。失败或阻塞可只留结论。")

