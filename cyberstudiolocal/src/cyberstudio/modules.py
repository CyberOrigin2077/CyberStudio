"""PDF 34 个二级子系统在本代码库中的真实状态（面板据此显示，不生成虚假性能数据）。

状态：implemented（已实现，有测试）· partial（部分实现）· mock（占位实现，仅验证接口）·
interface（契约已定义，等待外部交付）· external（由其他团队交付）· not_started（未开始）。

2026-12-14 按代码与 docs/STATUS.md 逐条重新核对过。只在试用工具（平台之外）里有的做法，写明“未接入”，不算进状态。
"""
from __future__ import annotations

S = "implemented"
P = "partial"
M = "mock"
I = "interface"
X = "external"
N = "not_started"

MODULES = [
    # CyberAgent
    ("A01", "Agent Harness", "A", P, "实验状态机、预算账本、异常恢复（recover/retry）、幂等提交已实现；研究项目有最小的一版（目标与修订、挂着的运行与假设，跨会话接着做）；代理的智能由宿主（Claude Code、Codex）经 MCP 提供，自带代理（agent/）保留可用、不再投入（P-33）；Claude Code 的钩子能把会话、子代理与平台工具调用记进组织观测；研究团队的协作契约已有（9 个角色模板、委派与回报、现场定义的临时角色与晋升，导出成 Claude Code / Codex 的子代理文件；平台核对预算、权限与不变条件，经命令行与 MCP 查看），12/20 六组桌面应用会话实际用过；面板上的组织视图、修参考的能力、研究策略的可替换未做",
     ["runner.py", "graph.py", "projects.py", "org/hosts.py"]),
    ("A02", "Agentic to SDK", "A", S, "CLI + Python SDK 共用服务层；算法登记、Schema 字段级校验、角色权限、回执与事件；能力发现与能力目录（capabilities / catalog）；装成包可用（数据目录、安装引导 onboard、内容提供方按入口点接入）；外部代理入口 MCP 服务（cyber mcp，官方 SDK）：Codex 与 Claude Code 都真实用过（Codex 在空实验库上做过一次研究，Claude Code 在试用里经 MCP 做了圣诞树任务），Antigravity 未实测；一次连接最多提交 12 次（为共用显卡设的上限，试用中撞到过）；远程连接与外部代理一侧的隔离未做",
     ["service.py", "sdk.py", "cli.py", "registry.py", "agent/mcp_server.py"]),
    ("A03", "Semantic Task Engine", "A", I, "TaskSpec（阶段、判据、阈值版本）已定义；Task Graph / Recovery Graph 未实现",
     ["singlefinger/bench.py"]),
    ("A04", "Experiment Planner", "A", P, "ExperimentSpec（假设/干预/固定条件/种子/预算/停止）与 D-optimal 信息增益探测选择已实现；假设生成交外部 CC",
     ["experiments.py", "sysid/active.py"]),
    ("A05", "Probe & Optimize", "A", P, "物理参数拟合、可辨识性诊断、控制器整定已实现；难例搜索与训练配置优化未开始",
     ["sysid/fit.py", "singlefinger/ops/skill.py"]),
    ("A06", "Agentic Sim2Sim", "A", S, "单指 Source / Hidden / 预算 / 可观测限制 / 留出验证 / 迁移评测已在 MuJoCo 上跑通；Wuji 翻方块的训练→导出→评测经平台跑通（8000 次迭代，远程 GPU 上 6.9 小时，证据 sim）",
     ["targets.py", "singlefinger/ops/sysid.py", "sim2sim/"]),
    ("A07", "Research Memory", "A", S, "假设、发现、失败、知识条目；supported/refuted 必须附有效对照证据；结构化的研究经验（lesson）：来源与依据、适用范围、检查与做法，按编号与版本去重、新版本接替旧版本、被用过的记录（管不管用）随卡片一起查到；首批 30 条蒸馏自三次研究", ["memory.py", "lessons.py"]),
    ("A08", "Evolving SDK", "A", P, "research.* 命名空间登记候选算法、版本不可变、代码摘要；沙箱单测与发布流水线未实现",
     ["registry.py", "research/"]),
    ("A09", "Independent Audit", "A", S, "封存审计环境、只收冻结候选与已冻结协议、对科研端只给汇总、逐例明细仅 auditor 可读（单机为协议级隔离）",
     ["singlefinger/ops/sysid.py", "targets.py", "security.py"]),
    # CyberRetarget
    ("R01", "Multimodal Adapter", "R", P, "人手录像（普通视频文件）→ MediaPipe 手势估计已接入（hand2sim，一次一只手）；单指用合成 HumanEpisode（含缺帧、22 通道触觉缺测）；公司采集设备的 MCAP（多相机、头部位姿、双手关键点、腕部触觉）平台还读不了，试用工具能拆，未接入",
     ["hand2sim/adapters/mediapipe_hand.py", "hand2sim/human.py", "singlefinger/ops/skill.py"]),
    ("R02", "Tactile Processing", "R", I, "缺测掩码与置信度字段已入协议；公司的采集设备已录到腕部触觉原始值，平台还不读；通道布局/标定/漂移处理待触觉团队", ["schemas/protocols.py"]),
    ("R03", "Human Interaction Graph", "R", M, "按触觉阈值切分接触阶段（占位）→ InteractionSpec；按指尖离物体的远近起草接触、再看画面改，只在试用工具里，未接入", ["singlefinger/ops/skill.py"]),
    ("R04", "Body Retargeting", "R", N, "手腕的 6D 位姿随手部重定向一起求（见 R05）；机械臂、人形全身的重定向未开始", []),
    ("R05", "Hand Retargeting", "R", P, "两种真实算法已接入：dex-retargeting（vector / dexpilot）与 mink IK，Allegro、Wuji 2.2、cyberDex 都能用；只做单手、不带物体；双手带物体的重定向在试用工具里，未接入",
     ["hand2sim/adapters/dex_retarget.py", "hand2sim/adapters/mink_retarget.py"]),
    ("R06", "Contact Retargeting", "R", I, "RobotReference 可声明 contact 通道；按接触把指尖贴到物体表面（双手）在试用工具里，未接入", ["schemas/protocols.py"]),
    ("R07", "Physics Retargeting", "R", P, "参考物理可行性回放（Source Twin 上执行、限位与误差判定）已实现；SPIDER 未接入（许可待核）",
     ["singlefinger/ops/skill.py"]),
    ("R08", "Reference & Demonstration", "R", P, "RobotReference/示范协议与通道兼容检查已实现；由真人录像重定向出的参考可以产出、回放、评测（hand2sim，单手、不带物体）",
     ["schemas/protocols.py", "hand2sim/adapters/playback.py"]),
    ("R09", "Interaction Memory", "R", N, "产物索引可检索参考与失败片段；抓握模式/跨构型检索未开始", []),
    # CyberMimic
    ("M01", "Base Reproduction", "M", P, "Dex-SuperMimic 的训练与导出按契约接入（上游源码固定版本、不入库），Wuji 翻方块经平台完整训练过一次；SuperMimic 与公平的 PPO 基线未接入；算法本身的改进不在平台范围",
     ["sim2sim/adapters/dex_supermimic.py", "sim2sim/capabilities/"]),
    ("M02", "Tendon State Model", "M", P, "finger-v1 单指绳驱（DIP 耦合、被动刚度、时延与力矩上限）；cyberDex V1 左手已按绳驱接入（每个关节两股对拉的绳、电机开环收放，参数用通用值，实机到了再换）；真实绳路与电机映射待 CyberHand 资料",
     ["singlefinger/physics/finger.py", "hand2sim/tendon.py"]),
    ("M03", "Temporal Dynamics", "M", N, "History MLP / GRU 未开始（可由 RobotTransition 数据集驱动）", []),
    ("M04", "Hand-Object World Model", "M", N, "未开始", []),
    ("M05", "Dynamics Conditioning", "M", P, "参数化物理分布、隐藏/扰动目标族已实现；动力学隐变量与共享模型未开始", ["targets.py"]),
    ("M06", "Experience Memory", "M", P, "仿真实际执行的 RobotTransition 与参考分开登记；Replay Buffer 与失败采样未开始", ["singlefinger/ops/skill.py"]),
    ("M07", "Policy Optimization", "M", P, "多指：经能力接入的 Dex-SuperMimic（PPO）做过真实训练；单指：预瞄前馈控制器的数值整定（占位，打通训练→导出→执行）；BPTT 未开始",
     ["sim2sim/adapters/cyber_train.py", "singlefinger/ops/skill.py"]),
    ("M08", "Interaction-conditioned Policy", "M", I, "ControllerPackage 契约（观测/动作/频率/参考通道）与执行前兼容检查已实现", ["physics/controllers.py"]),
    ("M09", "Robust & Adaptive Learning", "M", I, "dynamics_perturbed 评测划分已可用；RMA/师生训练待 Mimic；少量适配评测已预留", ["singlefinger/bench.py"]),
    ("M10", "Skill Registry & Export", "M", P, "SkillPackage 登记与评测报告关联；策略导出为 ONNX 已接入（dex-supermimic-export，重导出与原导出的摘要一致）",
     ["singlefinger/ops/skill.py", "sim2sim/adapters/cyber_export.py"]),
    # Shared
    ("S01", "CyberTwin", "S", S, "参数化单指 MJCF（12 个参数、机械先验范围、版本 ref 与晋升记录）；URDF/MJCF 到件检查（cyber twin inspect）；机器人手登记（add-robot-hand）：Allegro（公开）、Wuji 2.2、cyberDex V1 左手（厂家文件不入库）；cyberDex 的限位是占位的，拇指装反待确认（P-38）",
     ["singlefinger/physics/finger.py", "physics/inspect.py", "hand2sim/zoo.py"]),
    ("S02", "CyberSim", "S", P, "MuJoCo CPU 仿真 + 离屏渲染；GPU 并行训练靠 Dex-SuperMimic 自带的 mjlab / MuJoCo Warp 环境，在远程主机上跑；平台自己没有 GPU 仿真封装", ["physics/"]),
    ("S03", "CyberMemory", "S", P, "SQLite 索引 + 内容寻址资产 + 血缘；pgvector/Zarr/对象存储待扩容时迁移", ["store/"]),
    ("S04", "CyberBench", "S", P, "T0 可执行（多种子成功率、失败窗、冻结协议）；T1–T3 判定器已用合成测例核对；多指：参考跟踪评测（指尖误差，hand2sim）与 Wuji 翻方块的冻结协议评测已可用",
     ["bench.py", "singlefinger/bench.py", "hand2sim/adapters/tracking_eval.py"]),
    ("S05", "Target Adapter", "S", S, "Source / Hidden / Audit / Mock 已实现；Real 为 unavailable 状态等待真机", ["targets.py"]),
    ("S06", "Experiment Infrastructure", "S", P, "版本锁、缓存、失效传播、运行清单、资源账本、回归测试已实现；子进程作业可轮询、可取消，可发到登记的远程主机后台运行并在中断后接回；试用中撞到、还没修的：输入整个目录推到共用主机（录像也会上去）、同一主机上的并发作业共用代码目录会互相覆盖、提前停的作业不取回已有的产物；GPU 排队调度与容器未开始",
     ["graph.py", "runner.py", "ops/jobs.py", "tests/"]),
]


def modules() -> list[dict]:
    return [{"id": m[0], "name": m[1], "engine": m[2], "status": m[3], "detail": m[4], "code": m[5]} for m in MODULES]


def summary() -> dict:
    out: dict[str, dict[str, int]] = {}
    for m in MODULES:
        out.setdefault(m[2], {}).setdefault(m[3], 0)
        out[m[2]][m[3]] += 1
    return out
