# Sim2Sim Research Lab（v0.4）：设计、实验协议与接入说明

> 首版交付：2026-12-07 · 维护：施工 CC · 结果与结论见研究案例 `case-s2s-wuji-reorient`（面板 → 仿真实验 → Sim2Sim 实验室；
> 或 `cyber sim2sim report case-s2s-wuji-reorient`）。本文只写“怎么做、怎么算、怎么接入”，不写结论。

## 1. 目标与范围

与 CyberMimic 团队的 Sim2Sim 联合研发框架。首版**不等**同事的新 checkpoint、也**不等** CyberHand：直接用公开
Dex-SuperMimic 的 Wuji Hand 2 方块翻转任务（`hand2-reorient`）和公开预训练策略搭第一个真实闭环。

| 首版做了 | 首版没做（明确留空） |
|---|---|
| 原版权重在原版 mjlab 环境回放（Linux GPU 与 Mac CPU 各一份） | 重新训练、改 Mimic 核心算法（按要求不做） |
| CPU MuJoCo 独立部署环境（Deploy），观测 / 控制 / 任务逻辑全部自实现并逐项核对 | Source 侧的动力学扫描（扫描只在 Deploy 上做） |
| S01–S06 全部真实运行；S07 只做确定性探测规划并声明接口 | 系统辨识、候选模型验证（S07 接口已声明，未实现） |
| 统一产物协议、导入 CyberAgent（血缘 / 账本 / 研究案例）、面板 Sim2Sim 实验室 | 真机；CyberHand；同事的新任务（接入步骤见 §9、§10） |

## 2. 被试与来源（全部写在 `third_party/dex_supermimic/SOURCE.json`）

- 上游：`CumulusAlpha/Dex-Supermimic`。**固定在发布标签 `pretrained-wuji-v2` 指向的 commit `9d70d455`**，不是 HEAD：
  HEAD（`2becb738`）把 Actor 的归一化层从 RunningNorm 改成 EmpiricalNorm（键名与公式都变了），官方 `dex-supermimic-play`
  严格载入发布权重失败（证据 `var/sim2sim/evidence/s01a_head_entry.log`）。`9d70d455` → HEAD 之间 hand2-reorient 的任务、
  资产与锁文件没有改动。
- 权重：`model_hand2_reorient_8000.pt`，sha256 `269144cc…f1497`，116,072,932 字节；载入前静态列出 pickle 全局引用
  （只有 torch 张量重建、numpy 数组与 OrderedDict），再用 `weights_only=True` 载入。
- 编译模型：实际仿真的是 mjlab 运行时组装并编译的模型（手 + 任务装配 + 方块 + 地面 + 61 个原生接触传感器）。每个
  Source 产物包都导出这份 MJB 并记摘要；Deploy 直接载入同一份 MJB，保证机器人与任务的模型语义一致。
- 许可：任务代码 Apache-2.0（Wuji Technology），Wuji 手模型 MIT；**根目录其余代码与权重未声明许可**（pyproject 指向的
  LICENSE 文件不存在）。上游源码、权重、导出的 ONNX 只放在本机忽略目录；Deploy 移植的是 Apache-2.0 的任务逻辑，
  许可与 NOTICE 随附在 `third_party/dex_supermimic/`。对外发布前需向作者确认（PENDING P-21）。

## 3. 四类环境

| 环境 | 实现 | 设备 | 与 Source 的差别 |
|---|---|---|---|
| **Source** | 上游 `make_env_cfg(play=True)` 原样构建的 mjlab 环境；记录器只读，唯一可选干预是“目标注入” | Linux GPU（bendi，RTX 5060 Ti，CUDA）；Mac 可用 Warp CPU | — |
| **Deploy** | `sim2sim/deploy/`：CPU MuJoCo 3.11（float64）+ ONNX Runtime / numpy；不导入 mjlab / torch | 本机 CPU | 物理后端（Warp float32 → C float64）、接触管线、策略推理后端 |
| **Hidden Target** | Deploy + 封存的物理差异（摩擦、质量、Kp、Kd、观测/执行延迟），参数在 `vault/sim2sim/`，产物包只记承诺摘要 | 本机 CPU | 受控物理差异，分析代码读不到参数 |
| **Independent Audit** | Deploy + 封存的独立初态种子、目标种子与 2 个扰动变体；只在冻结候选后评测一次 | 本机 CPU | 独立于诊断与优化 |

顺序按要求：先验证同物理配置下跨后端的执行一致性（S02–S04），再引入动力学变化（S05–S06）。

## 4. Policy Adapter：逐项核对清单

| 检查项 | 上游定义（hand2-reorient，50 Hz） | Deploy 的实现与核对方式 |
|---|---|---|
| 关节与执行器顺序 | 20 个关节按 `robot/right_finger{1..5}_joint{1..4}`；执行器 ctrl 下标同序 | 从运行中的环境按名字导出（环境画像 `robot.joint_names / qpos_adr / ctrl_ids`），不写死数量 |
| 观测构造 | 每帧 69 维：归一化关节角 20、关节角 − EMA 目标 20、方块在腕部标签系的位置 3、相对目标的旋转误差（矩阵后两行）6、上一步原始动作 20 | `deploy/env.py` 逐项移植；S03 把 Source 每一步状态写入 Deploy 重算，最大差 ≤ 6×10⁻⁷ |
| 历史窗口 | 每项各自堆 3 帧（从旧到新），重置后首帧填满 | 同；单测覆盖 |
| 归一化 | 关节按软限位（区间 × 0.9）中心与半幅归一并截断；网络输入经 RunningNorm（ε=0.01） | ONNX 含 RunningNorm；numpy 参考实现同公式；S02 对照 |
| 坐标系与目标姿态 | 位置、姿态误差都在腕部标签系；目标在标签系内 SO(3) 均匀抽样 | 同；配对实验改为注入世界系均匀目标（同分布，见 §5） |
| 动作缩放 / EMA / 限幅 / 预热 | `raw = clip(q0 + 0.5·clip(a,−1,1), 软限位)`；`c = 0.3·raw + 0.7·c_prev`；前 0.4 s（20 步）`c = q0`；`u = c − 编码器偏置` | 同；单测覆盖预热与 EMA；**网络输出 a、EMA 目标 c、执行器目标 u 分开记录** |
| 控制频率 / 物理步长 / decimation | 50 Hz；物理 0.01 s；每控制步 2 个物理子步；Newton、implicitfast、10 / 20 次迭代 | 同一份 MJB（含求解器选项） |
| 重置 | 手俯仰 U(−0.4, 0.1) rad（绕安装点）；关节默认值加偏移；方块位置 ±1 cm、姿态均匀；速度 0 | 配对实验直接用 Source 记录的初态；Deploy 自抽样版本也已实现 |
| 目标切换 | 误差 < 0.2 rad 并保持 13 步记达成一次；进入 50 步成功窗口后切换下一目标；重置时也更新一次 | 状态机逐行移植；单测覆盖 |
| 终止 | 掉落：方块离开手部包围盒的计数（出 +1、回 −0.5，上限 37.5）≥ 25；判定读的是**上一步**的计数；60 s 超时 | 同（含“读上一步计数”的时序）；另加数值发散检测（MuJoCo 发散会自动重置状态，必须识别） |
| 同一步内时序 | 处理动作 → 2 个子步 → 判结束（派生量滞后一个子步）→ 更新笼计数 → 重置 → forward → 目标更新 → 观测 | 同；写在环境画像 `step_semantics` |

## 5. 实验协议（实验前登记）

**指标**（`sim2sim/analysis/metrics.py`；两套口径分开统计）：
- 连续目标计数（原任务口径）：一个回合（最长 60 s）内连续达成的目标数，直到掉落或超时。
- 独立回合成功率：每个回合从新初态出发，“首个目标在 20 s 内达成且此前未掉落”记为成功；给 Wilson 区间。
- 掉落率、首个目标用时、接触占比（全程与掉落前 1 s）。均值区间用固定种子 bootstrap；只给计数、均值与区间，不做显著性检验结论。

**配对设计**：S04–S06 全部用 S04 Source 包的 64 个初态与预先抽样的目标序列（每回合 128 个世界系均匀目标，
`goals.npz`）。上游目标是“标签系内均匀”；SO(3) 均匀分布左乘固定旋转仍均匀，所以注入不改变目标分布。
逐条轨迹约 1 s 后就会分叉（S03），所以两边只比较**分布**，不拿单个回合下结论。

| 实验 | 内容 | 样本 |
|---|---|---|
| S01 | 官方 `dex-supermimic-play` 原样回放（HEAD 与发布标签各一次）+ 逐回合记录器（原样目标） | 32 环境 × 60 s；记录器 32 回合 |
| S02 | 同一批真实观测上 PyTorch（CPU / CUDA）、ONNX Runtime、numpy 两两比较；网络输出与实际执行量分开统计 | S01 全部观测 |
| S03 | 同初态、同执行器目标序列：Source 对 Deploy；Warp CPU 对 Warp CUDA；Deploy 自身给 10⁻⁹ rad 初值差 | 32 / 6 / 32 回合 |
| S04 | 冻结策略闭环：Source（CUDA）对 Deploy（ONNX；另做 numpy 推理一组） | 64 对回合 |
| S05 | 单因素扫描（Deploy）：摩擦、物体质量、Kp、Kd、观测延迟、执行延迟；摩擦 × 质量网格 | 每档 64 回合；网格每格 32 |
| S06 | 训练随机化范围内联合扰动（每回合一组，128 组）；Hidden Target | 128 + 64 回合 |
| AUDIT | 独立初态 / 目标 + 名义与 2 个扰动变体 | 每变体 64 回合 |
| S07 | 按“训练范围内的表现损失”给参数排序，输出探测计划；声明辨识与候选模型验证接口 | — |

**扰动定义**（与上游训练时域随机化同一语义，`sim2sim/deploy/model.py`）：摩擦 = 机器人掌心与手指碰撞体的滑动摩擦 × s；
物体质量 = 方块质量与惯量同乘 s，**并用 `mj_setConst` 重算派生常数**（上游 `RecomputeLevel.set_const`；漏掉这一步会
制造假的质量敏感性，首轮施工中出现过、已修复并加测试）；Kp = gainprm[0] 与 biasprm[1] × s；Kd = biasprm[2] × s；
观测延迟只作用于传感量（关节角、方块位姿），不作用于动作历史；执行延迟作用于执行器目标。

## 6. 统一产物协议与 CyberAgent 接入

- 产物包 `Sim2SimBundle.v1`（`sim2sim/bundle.py`）：`manifest.json`（实验、问题、配置、血缘、各组、回合索引、资源、逐文件
  摘要）+ `profile.json` + `episodes/<组>/ep_*.npz` + `summary.json`（可重算）。任何机器跑出的结果都是这个格式。
- 血缘：上游 commit、权重摘要、编译模型摘要、环境画像摘要、策略文件摘要、来源 Source 包、实验代码摘要
  （`sim2sim` 包中与实验相关的 .py；只做展示 / 导入的模块不计入）。
- 导入：`cyber sim2sim import <包…>`（幂等）：逐文件摘要校验 → 登记运行（pipeline `S2S`）→ 产物进内容寻址存储并连血缘
  → 事件 → 资源账本（`compute:sim2sim:<设备>:wall_s / sim_s`）。复用既有 runs / artifacts / lineage / ledgers / memory / refs，
  不改 cyberstudio 正式算法，finger-v1 基线照常可配对。
- 命令行与面板由 Sim2Sim 自己带，平台核心不认识它：`cyber sim2sim …` 与面板的 `#lab/sim2sim` 都在 `src/sim2sim/provider.py`（`cli` 与
  `panel`），网页在 `src/sim2sim/web/`；面板的只读接口是 `/api/ext/sim2sim`、`/api/ext/sim2sim/pair/<回合>` 与
  `/api/ext/sim2sim/media/<文件>`（原来的 `/api/sim2sim…` 已经去掉）。
- 研究案例 `ResearchCase.v1`：研究问题、假设与理由、实验与运行、客观结果、分析发现、候选原因（带验证状态）、建议实验、
  局限、专家反馈、后续验证。每次更新是一个新版本（`refs: case/<id>`）。专家反馈：
  `cyber sim2sim feedback <case_id> "内容" --author 名字`（同步一条研究记忆）；报告：`cyber sim2sim report <case_id>`。
- 研究 SDK 与 Skill：经测试的分析工具在 `sim2sim/analysis/`（指标、配对、轨迹分叉、接触时序、报告）；验证过的诊断流程
  以研究记忆 `procedure` 登记（见研究案例）。与 PPU 文章的设计对齐：Workload = 产物包（实验 + 组 + 回合），证据分类
  （`evidence_kind=sim`，公开参考手单独标注），资源账本，版本血缘。

## 7. 怎么跑

```bash
# 1. 获取上游（固定 commit、校验权重与锁文件、安装锁定环境 + onnxruntime）；Mac 与 Linux GPU 通用
scripts/fetch_dex_supermimic.sh
# 2. Source（GPU 工作站）：S01 原样目标 / S04 注入目标，产物包写到 --out
cd third_party/dex_supermimic/checkout
PYTHONPATH=../../../src .venv/bin/python -m sim2sim.experiments source --device cuda:0 --num-envs 32 \
  --episodes 64 --goals injected --record-obs --experiment S04
# 3. 拉回产物包后在本机跑 Deploy 侧（S02 导出、S03、S04、S05、网格、S06、AUDIT），见 var/sim2sim/run_deploy_batch.sh
# 4. 导入实验库、整理面板数据、渲染同步回放
.venv/bin/cyber sim2sim import var/sim2sim/runs/s2s-*
PYTHONPATH=src third_party/dex_supermimic/checkout/.venv/bin/python -m sim2sim.labdata
PYTHONPATH=src third_party/dex_supermimic/checkout/.venv/bin/python -m sim2sim.render --source <S04 Source 包> \
  --deploy <S04 Deploy 包> --episode 0 --out-dir var/sim2sim/lab/media
```

Mac 没有 NVIDIA GPU：原版环境可以用 Warp CPU 跑（约 21 ms/步，单环境），作为 Source 的 CPU 对照；正式 Source 数据以
GPU 为准。GPU 工作站暂用 bendi（与他人共用：工作目录 `/data/ssd/cyberagent_sim2sim`，限制 CPU 线程，见 PENDING P-22）。

## 8. 资源（首轮实测）

Source（bendi，32 环境并行）约 15–17 ms/步；Deploy（M4，单进程）约 0.3 ms/步，60 s 回合 < 1 s；S05 全扫描 32 档 × 64 回合
约 8 分钟（8 进程）。Source 扫描（S05S，bendi，64 环境并行，29 档 × 64 回合，含每档重新构建环境）共 21 分钟，约 14 ms/步。
每个产物包的 `resources` 记墙钟、CPU 时间、仿真时长与设备，导入后进资源账本。

## 9. 接入同事的新任务与新权重

1. **新权重、同一任务**：把权重放到 `weights/`、在 `SOURCE.json` 登记摘要；`sim2sim.adapters.dex_supermimic.describe` 会给出
   归一化类型与网络结构——与上游 Actor 类不一致时会直接报错（不做静默换算），需要换用与权重匹配的上游 commit。然后
   照 §7 重跑 S01–S06：同一批初态与目标序列（S04 Source 包）可直接复用，结果与本轮逐回合配对。
2. **新任务（同一 Wuji 2.2 手）**：Source 侧在 `source/mjlab_env.py` 的 `build_env` 换任务名，`extract_profile` 会把观测项、
   动作项、目标与终止参数写进环境画像；Deploy 侧若出现新的观测函数或任务逻辑，`DeployEnv` 会报
   `NotImplementedError(<函数名>)`——在 `deploy/env.py` 的 `_term` 与任务状态机里补实现，并用 S03 的运动学逐项核对验收
   （最大差应在 float32 舍入量级）。
3. **改进的 Mimic 算法**：只要导出的推理入口不变（观测 → 网络 → 动作），Policy Adapter 不变；若加了新的动作后处理，
   在 `controller` 段登记并在 Deploy 里实现，S02 继续把“网络输出”与“实际执行量”分开记录。

## 10. 接入 CyberHand URDF（预计 12/10 前后，未经机械团队确认）

1. 先在 mjlab 里用 CyberHand 的 MJCF / URDF 建同一个任务（手的实体配置、装配、接触传感器），让 Source 能跑；
2. `extract_profile` 按名字导出关节、执行器、软限位、默认姿态、标签与掌心、笼式包围盒刚体——**公共框架里没有任何
   Wuji 的关节数或参数**，全部来自画像；
3. 导出 MJB，Deploy 直接载入；跑 S03 运动学逐项核对与 S04 闭环对照，作为新手部模型的 Sim2Sim 验收；
4. 扰动范围（`TRAIN_DR`）按 CyberHand 训练配置更新；Hidden Target 与 Audit 重新封存。

## 11. 局限与未完成能力

- 被试是公开参考手，**不是 CyberHand**；全部证据是仿真。
- Source 侧（GPU）的同档位扫描已做（S05S，§12），并在同一批回合上与 Deploy 逐回合配对（S05X）；观测延迟目前只在 Deploy
  中实现，Source 侧没有扫这一项。MuJoCo Warp 在 GPU 上不是逐位确定的：同一配置跑两次，单个回合的结果会变（S05S 里重复的名义
  条件给出这一噪声底），所以 Source 侧只比较分布，不比较单条轨迹。
- 观测噪声与异常值注入（训练时有、回放配置关闭）没有作为扫描因素。
- S07 只规划，不辨识；候选模型验证未实现（P1）。Hidden 黑盒探测接口已可用（闭环 / 开环执行器序列），辨识算法本身未做。
- Hidden / Audit 的封存参数与分析进程属同一系统用户：隔离依赖协议与承诺摘要，不是进程级隔离（与 v0.2 相同，见 P-12）。
- 发布权重 v1（`model_8000.pt`）未取回，README 称 v2 是同一权重改名，两份文件摘要不同，未核对网络参数是否一致（P-25）。

## 12. 优化研发线（P0 平台能力，2026-12-07）

研究问题从“为什么掉”推进到“能否不重训就改善”。平台会话（施工）提供受控的能力，研究会话（`research/`，researcher 角色）
在这些能力内做研究；研究会话的用法见 `research/CLAUDE.md` 的“Sim2Sim 优化研发线”。

| 能力 | 入口 | 约束 |
|---|---|---|
| 冻结基线 `wuji-reorient-v1` | `src/sim2sim/baselines/wuji-reorient-v1.json`；`cyber --as platform sim2sim baseline register`；核验 `python -m sim2sim.experiments baseline-verify --id wuji-reorient-v1` | 固定模型（MJB）、策略导出（ONNX）、64 个初态与目标序列、评测协议与逐回合参考指纹（目标数、结束原因、步数、qpos 摘要）；核验不一致退出码 3。不可变：新基线用新 id |
| 候选控制器 `ControllerCandidate.v1` | `src/sim2sim/controllers.py`；`cyber sim2sim candidate register/list/show` | 只改网络输出到执行器目标之间：动作缩放、EMA 系数、预热步数、目标变化限幅、观测时延补偿（线性外推，仅 Deploy）；按 id 不可变，参数等于基线的候选逐位复现基线（测试覆盖） |
| Deploy 名义对基线 | `deploy --controller <文件> --baseline wuji-reorient-v1` | 输出 `vs_baseline`：逐回合配对差与 95% 区间、掉落变化、与基线逐位相同的回合数；不限次数 |
| Source（GPU）候选与扫描 | `source --controller`；`source-sweep`（S05S） | 扰动用上游训练时同一个随机化函数与同一组几何体 / 刚体 / 执行器（startup 事件，区间退化为单点），构建后读回实际生效的模型参数；执行延迟由候选动作项实现，语义与 Deploy 一致；各档位同一批初态（构建后重新播种，逐回合核对）；末尾重复一次名义条件，估计 GPU 非确定性的噪声底 |
| 跨平台敏感度对照 | `sweep --source <S05S 包> --source-arm nominal` 后 `xsweep`（S05X） | 两边每档同初态、同目标，逐回合配对；相对名义比例的差按回合联合自助抽样给 95% 区间 |
| Hidden Target 黑盒探测 | `cyber sim2sim probe <HiddenProbeRequest.v1>` | researcher / platform；只接受已登记候选或基线；预算 `budget:s2s:hidden/wuji-reorient-h1:episodes`（每回合 1 单位，同一请求不重复扣费，执行失败退回）；封存参数只在平台子进程里读取，产物包只有可观测量与承诺摘要 |
| 优化留出集 | `cyber sim2sim holdout-eval <候选>` | 新封存（与 Hidden / Audit 独立）：64 个新初态与目标 × 名义 + 3 个封存变体；每个候选一次、只给汇总、不存逐回合数据；总次数 `budget:s2s:holdout-opt:evals` |
| 工具需求 | `cyber sim2sim tool-request` / `tool-requests` | 研究记忆 `question` 条目，标签 `tool-request` 与优先级；平台会话据此施工 |
| 研究案例模板 | `cyber sim2sim case-new <id> <文件>` | 在 ResearchCase.v1 上增加：实验决策（为什么先做、预算、未排除的原因）、候选及逐级评测、独立验证、负结果、可复用资产 |

防护：研究会话的钩子拒绝直接运行 `seal`、`audit`、`s06`、`hidden-probe`、`holdout-eval` 子命令（会绕过预算直接读封存参数），
提示改走 `cyber` 入口；与既有隔离一样依赖协议与钩子，不是进程级隔离（P-12）。

仪表盘：Sim2Sim 实验室页“优化研发线”区块（基线与核验、留出集基线、Hidden 预算、候选逐级评测、留出集与探测记录、
工具需求）；S05 区块增加 Source 与 Deploy 的敏感度对照（有 S05X 数据时显示）。

## 13. 独立研发工作区 CyberResearch（2026-12-08）

开发期的研究方式改为“我们自己当第一个用户”：Mimic 团队独立推进；我们在与本仓库平级的
`/Volumes/meow/CyberStudio/CyberResearch` 里亲手做 Mimic 侧研究（训练、Reward、域随机化、网络、鲁棒与适配、辨识），
边做边把好用的东西沉淀成 CyberAgent 的 SDK、Memory 与 Skills，CyberHand 模型到了以后据此快速适配。蓝图里的预算、
权限隔离和验收指标是系统成型后的产品能力，不作为开发期对研究方法的限制。

- 仓库：上游 Dex-SuperMimic @ 9d70d455 原样导入（标签 `upstream-9d70d455`），研究改动是之后的提交。
  手模型是上游自带的 `packages/wuji-description`，即 Wuji 官方 Hand 2.2 右手（MIT）。v0.4 的全部实验用的也是这只手。
- 环境：本机 `dex_supermimic/.venv`（版本与本仓库的上游检出相同）。bendi 工作目录 `/data/ssd/cyberresearch`，用
  `tools/bendi.sh` 同步、建环境、后台运行与取回，运行目录记 git 版本与未提交改动。
- 结果交回：`tools/eval.py <检查点>` 依次导出 ONNX、在 Deploy 上与冻结基线逐回合配对、导入本仓库。凡是从 CyberResearch
  导出的产物包，血缘里都有 `research_commit`、`research_dirty`、`research_diff_sha256` 和相对上游改了哪些文件。
  公开权重从 CyberResearch 导出的 ONNX 与基线逐字节相同，Deploy 上 64/64 回合逐位一致。
- 正式结论：探索随意。要下正式结论时，先与冻结基线配对；最终候选再用 `cyber sim2sim holdout-eval --policy <导出包>`
  在封存留出集上评测，每个“控制器 + 策略”组合只评一次，执行失败退回次数。Hidden 探测请求也可以带 `policy_bundle`。
- 面板：优化研发线区块新增“科研策略（CyberResearch）”表，显示策略导出包、研究版本、迭代次数、配对结果、扫描、探测与留出集。
- `research/` 受控模式保留，用于将来的外部用户与 Agent 科研能力评测。

## 14. 经通用框架运行（2026-12-08 起，先迁了 Deploy 评测）

Wuji 这条线改作平台的第一条真实验证路径（背景见 `docs/ARCH_GAP_ANALYSIS.md`）。Deploy 评测现在是一项登记在算法表里的能力
（`builtin.sim2sim.reorient-deploy-eval`，能力标识 `s2s/policy-evaluation`），由通用运行器执行，实现与
`python -m sim2sim.experiments deploy` 是同一份代码。

```bash
cyber --as platform sim2sim setup          # 登记执行环境 dex-supermimic 与能力清单；sim2sim 代码更新后再执行一次
cyber sim2sim eval                         # 基线策略 + 基线控制器，名义条件，顺带与冻结基线逐回合比对
cyber sim2sim eval <候选 id>               # 已登记的候选控制器（cyber sim2sim candidate register <文件>）
cyber sim2sim eval <候选 id> --perturb '{"friction": 0.7}' --act-delay 2
cyber sim2sim eval --policy-run <导出包 run_id>   # 换一个已导入实验库的策略导出包
cyber compare <运行 A> <运行 B> --interventions eval.inputs.controller
```

与原来的入口相比多出来的东西：输入以实验库里的产物引用，进入血缘和缓存键（同一规格再提交直接复用）；运行有状态、事件、
失败分类和恢复；两次运行可以用通用对照配对，报告里每个指标带逐回合配对差值的 95% 区间；研究记忆里的假设可以引用这份对照，
区间跨过 0 时只能标 inconclusive。

训练也接成了能力（`ext.dex-supermimic.train`，能力标识 `s2s/policy-training`），在带 GPU 的主机上后台运行：

```bash
cyber --as platform sim2sim setup-remote fuwuqi /data/users/szk/cyberstudio   # 在主机上建环境并登记为 dex-supermimic-gpu（一次）
cyber --as platform sim2sim setup                                              # 登记能力清单
cyber sim2sim train --iterations 8000 --seed 42 --save-interval 1000 --detach  # 提交后立即返回
cyber status <运行>        # 状态与进度
cyber events <运行> --follow
cyber cancel <运行>        # 训练会先保存 model_interrupted.pt 再退出
cyber recover              # 本机的轮询进程中断过，或者和主机失联了：接回主机上的作业，不会重复提交
```

训练、导出、评测也可以写成一份运行规格，一条命令提交（节点之间只靠产物相连，训练在带显卡的主机上，导出与评测在本机）：

```bash
cyber sim2sim train-eval --iterations 8000 --seed 42 --save-interval 1000 --detach   # 训练 → 导出 → 评测
cyber sim2sim export-eval <检查点文件 .pt>                                            # 已有的检查点：登记 → 导出 → 评测
cyber runtime jobs dex-supermimic-gpu                        # 主机上的作业目录：状态、占用空间
cyber --as platform runtime gc dex-supermimic-gpu --dry-run  # 预演清理；去掉 --dry-run 才真的删，默认只删 7 天前结束的
```

训练作业看不到主机登录环境里的其他变量（白名单见 `docs/CONTRACTS.md` 第 2 节），`setup-remote` 登记时带上了 `LD_LIBRARY_PATH`；
主机上还要靠别的变量（例如代理）才能跑的，用 `cyber --as platform runtime set … --pass-env` 加进去。

运行成功后产出最终检查点（`PolicyCheckpoint`，约 117 MB，已取回本机实验库）和训练报告；中间检查点与 TensorBoard 记录留在
主机的 `<工作目录>/jobs/<运行>/<节点>/logs/` 下。训练日志里的指标不是评测结果。

限制：Deploy 评测与导出的执行环境在本机，输入的产物包要在本机的产物包目录里。扰动扫描、Hidden 探测、留出集评测没有迁
（按纲领，Wuji 的专项功能暂不继续迁移），
仍用第 7 节和第 12 节的入口。面板“优化研发线”区块暂时看不到经运行器跑的评测，用 `cyber runs` 与 `cyber status <运行>` 查看。
