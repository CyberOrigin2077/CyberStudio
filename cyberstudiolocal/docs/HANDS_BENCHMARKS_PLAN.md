# 多指绳驱手、标准任务与 Benchmark：可用性调研与接入计划

> 2026-12-06 · 施工 CC 起草，待 Codex 与负责人审阅。依据 Codex 的六条方向调整（保留 finger-v1 作回归、优先接入公开多指手、
> 复用已有 Benchmark、可插拔 Adapter 不冒充官方成绩、CyberHand 控制 SDK/Runtime、先做许可核查与接入计划）。
>
> **调研方法**：6 组研究代理只读一手来源（官方仓库的 README / LICENSE / MJCF、论文、标准文档）；2 个独立代理逐条复核
> 许可与可用性，共 132 项：112 项确认、17 项更正（已并入本文）、3 项无法核实。**没有下载、安装或运行任何外部代码**；
> 文中“能在本机 CPU MuJoCo 运行”的判断都还需要接入时实测。本机环境：Apple M4、无 NVIDIA GPU、Python 3.13、mujoco 4.1.0。

## 0. 结论

1. **唯一显式建模绳驱的公开 MuJoCo 手是 Aero Hand Open**（MuJoCo Menagerie `tetheria_aero_hand_open`，Apache-2.0）。
   它用 20 条 spatial tendon 绕圆柱（相当于滑轮）走线，6 个执行器直接伺服绳长；7 维控制量（4 指绳长、拇指外展角、
   拇指 2 根绳长）与实机 7 个电机编码器一一对应，可以直接作为仿真与真机共用的控制空间。
2. **ORCA Hand 的模型可用但没有绳驱**：`orcahand_description` 是 MIT，17 个关节用理想位置伺服表示，绳的弹性、摩擦、松弛都没建模。
   官方仿真任务 `orca_sim`（立方体朝向，带奖励与成功判据）**没有许可文件**；平台论文声称 MIT，需要维护者补上。
3. **POMDAR 不能直接接入**：仓库没有任何许可文件，仿真包 README 还写着“保密，仅供论文审稿”；评分代码、环境接口和
   人类基线时间都没发布，协议本身是遥操作（自主策略的协议列为未来工作）。能用的只有 CC BY 4.0 的论文。需要作者书面授权。
4. **因此建议调整 Codex 的优先级**：第一个可运行闭环用 **Aero Hand Open + MuJoCo Playground 的立方体绕 z 轴旋转任务**
   （任务代码也是 Apache-2.0，移植到 CPU 版并标为适配版）；ORCA 作为第二只手；POMDAR 先申请授权。
5. **Benchmark 复用的分层**：底层硬件与控制用 NIST SP 1227 与 NIST/UML RA-L 2020 协议（公有领域或可按公开描述复现），
   HAND ERC 指标目录只引用定义；多指控制与手内操作用 Gymnasium-Robotics 的 Shadow 任务；HORA、DexMimicAnything、
   DexMimic 只复用**评测设计**（代码依赖 IsaacGym 或未发布）；Dex-SuperMimic 没有许可且基于非商用框架，不碰。
6. **finger-v1 保留**为软件回归与基础辨识测试；所有报告、面板都要标注被试对象，注明“不代表 CyberHand 性能”。

## 1. 逐项结论

许可列中“可商用”指许可文本本身允许；“需确认”指没有许可文件、各处说法冲突或只有第三方说法。

| 项目 | 是什么 | 仿真 / 格式 | 本机可否直接用 | 代码 | 模型 / 网格 | CAD / 数据 | 定位 |
|---|---|---|---|---|---|---|---|
| **Aero Hand Open 模型**（Menagerie） | 低成本开源绳驱手的 MJCF | MuJoCo MJCF | 应可（未实测；需 4.1 vs 3.3.7 绳长回归） | — | Apache-2.0 | 硬件 CAD 为 CC BY-NC-SA（非商用） | **首个绳驱手** |
| Playground `AeroCubeRotateZAxis` | 立方体绕 z 轴旋转（PPO） | MJX/JAX | 原版需 JAX；可移植 CPU | Apache-2.0 | 同上 | 无官方权重（硬件仓库另有一份） | **首个标准任务（适配）** |
| Aero 硬件仓库（SDK、固件、ROS 2） | 实机控制与 sim2real 映射 | — | SDK 可读 | Apache-2.0 | URDF 为 CC BY-SA 4.0 | CAD 非商用 | SDK 设计参考 |
| **ORCA Hand 模型**（`orcahand_description`） | ETH/ORCA Dexterity 17 自由度绳驱手 | MJCF + URDF | 应可（未实测） | — | MIT | CAD 为 CC BY 4.0（ETH 页面仍写“非商用”，需书面确认） | 第二只手（关节空间） |
| `orca_sim` | 官方 Gymnasium 环境，立方体朝向任务 | MuJoCo | 应可（未实测） | **无许可文件** | 同上（旧命名） | — | 授权后可接官方口径 |
| `orca_core` | 官方 Python 控制 SDK | — | 是（硬件部分需串口） | MIT | — | — | SDK 设计参考 |
| **POMDAR** | ORCA 上的 18 个灵巧操作任务 | MuJoCo（ORCA v1，无绳驱） | 不应接入 | **无许可**，标注保密 | **无许可** | 论文 CC BY 4.0；人类基线未发布 | 申请授权；先只引用论文 |
| Gymnasium-Robotics Shadow | HandReach、HandManipulate* 等 | MuJoCo（官方绑定） | 应可（需锁 v1.4.3 并冒烟测试） | MIT | 来源为 Shadow 的 GPL-2.0 描述，许可不清 | — | 多指控制与手内操作（官方口径） |
| Menagerie `shadow_hand` | Shadow E3M5 模型 | MJCF | 应可 | — | Apache-2.0（Shadow Robot 提供） | — | 自定义任务的干净模型 |
| NIST SP 1227（草案）等 | 手部性能指标与测试方法 | 无仿真版 | 指标可在仿真实现 | 公有领域 | 公有领域 | 公有领域 | **硬件/控制底层指标** |
| NIST/UML RA-L 2020 协议 | 抓握力、循环时间、指力、重复性 | 物理协议 | 指标可在仿真实现 | 文件无许可 | — | 用公开尺寸自建几何 | 硬件/控制底层指标 |
| ASTM F3756 | 分体测力装置标准 | 物理、付费 | — | ASTM 版权；**禁止对其文本使用 AI** | — | — | 将来真机认证目标 |
| HAND ERC 指标目录（v1 alpha） | 系统/手/部件多层 benchmark | 物理定义（JSONC） | 指标可在仿真实现 | **无许可** | — | — | 只引用指标定义 |
| HORA | Allegro 手内旋转（RMA） | IsaacGym（仅内部研究评估许可、需 NVIDIA GPU） | 否 | MIT | 不清 | 不清 | 只复用评测设计 |
| UniLab + sharpa_rl_unilab | HORA 式任务的 CPU MuJoCo 实现 | MuJoCo | 部分（训练用 GPU） | Apache-2.0 | 不重新授权 | — | 评测流程参考 |
| SuperMimic（官方） | 人形整身跟踪（世界模型） | mjlab / MuJoCo Warp（CUDA） | 否 | Apache-2.0 | — | — | 方法参考，非手部 benchmark |
| Dex-SuperMimic | 社区复现（Wuji Hand） | MuJoCo Warp（CUDA） | 否 | **无许可**，底座 CC BY-NC | Wuji 模型 MIT | — | **不碰** |
| DexMimicAnything | 手-物协同跟踪（Wuji Hand 2） | MuJoCo Warp | 否（代码未发布） | 未发布 | — | 数据未发布 | 只复用评测设计 |

## 2. 关键技术事实

### 2.1 Aero Hand Open 的绳驱建模

- 16 个 hinge 关节（四指 MCP/PIP/DIP、拇指 CMC 外展/屈曲、MCP、IP），手固定在底座上。
- 20 条 spatial tendon：6 条受驱绳（绕近节与 DIP 处的圆柱，wrap 指定 sidesite 决定绕向）；4 条 PIP–DIP 耦合绳只是几何
  （无刚度、无执行器，实际耦合由 5 个 joint equality 实现：四指 PIP=DIP、拇指 MCP=IP）；10 条弹簧绳负责伸展回位
  （例如四指远端弹簧 4000 N/m、MCP 弹簧 352 N/m）。
- 7 个 position 执行器：4 指绳长（kp=10000 N/m）、拇指两根绳长、拇指外展关节（kp=1）；**没有力限幅**
  （实机舵机约 0.59 N·m、9 mm 线轴，折合约 65 N 绳拉力，这是调研者的换算）。传感器：6 个绳长 + 1 个外展角。
- 仿真设置：timestep 0.01、Euler、iterations 5（为 MJX 速度所设，复现原任务要保持原值）。碰撞用 box 原语，网格只做视觉。
- **风险**：MuJoCo 4.0 改了 sidesite 的绕向语义，而这个模型大量依赖 sidesite（还有两处退化用法）；Menagerie 的 CI 只检查
  能编译、能步进，查不出绳长和力臂变化。接入第一步必须在 mujoco 3.3.7 与 4.1.0 下扫描关节网格，对比 20 条绳的长度与
  执行器力臂。偏差明显时，4.1.0 下的结果只能标为适配版，或者给这只手单独锁定 MuJoCo 3.x。
- 实机对标（论文 arXiv:2608.28578 与厂商文档）：手指绳跟踪 RMS 0.29–0.45 mm、行程失配 0.04–1.40 mm，拇指两根绳失配约 31–33%；
  sim2real 映射代码（关节→绳长的线性模型、仿真绳长↔16 位舵机命令）在硬件仓库，Apache-2.0。

### 2.2 Playground 的 `AeroCubeRotateZAxis`（首个标准任务的原始定义）

固定在 commit `1bd244f`（硬件仓库的子模块也指向它；HEAD 上的训练脚本很可能因配置锁定报错）。
- 时间：物理 0.01 s、控制 20 Hz（每步 5 个子步）、每回合 500 步（25 s）。
- 动作：7 维，tanh 后乘 action_scale = [0.02×4, 0.7, 0.003, 0.012] 加在 home 控制量 [0.09×4, 0.75, 0.035, 0.1] 上。
- 观测：策略用 14 维（6 个绳长带 ±5 mm 均匀噪声、外展角带 ±0.05 rad 噪声、上一步动作）；价值网络用 81 维特权状态。
- 奖励（每步乘 dt）：+1.0 × 立方体绕 z 角速度 − 1.0 × 动作变化平方和 − 100 × 掉落。掉落条件：立方体 z < −0.05 m。
- **官方没有成功判据**，只看回报；论文另有口径：在部署设置的“纯 MuJoCo 复刻”里跑一个 15 s 回合，累计转角 7.64 rad、平均 0.51 rad/s。
- 域随机化：指尖摩擦、立方体惯量与质心、关节零位、摩擦、阻尼、质量、执行器 kp 等（立方体摩擦与质量实际未随机化）。

### 2.3 ORCA Hand

- v2 模型：17 个 hinge（腕 1、拇指 4、其余四指各 3，DIP 固定），17 个 position 执行器（kp 2、±1 N·m），**无 tendon、无传感器**；
  2026-11 的 PR 把所有关节改了名（附映射表）。最新 commit `78580a5`（2026-11-12，v2.1 外形与碰撞）。
- `orca_core` 的 `BaseHand` 只要求子类实现“读关节位置 / 写关节位置”两个方法，限幅、插值、命名姿态都在上层——
  这就是“同一接口连接仿真与真机”的最小形态，可作为 CyberHand SDK 的参考（MIT）。
- `orca_sim` 立方体朝向任务（官方口径）：51 维观测、17 维关节目标；成功 = 红面朝上偏差 ≤ 15°；掉落 z < 0.05 m；200 步截断。
  仍用旧关节名，基本停更（最后代码提交 2026-03）。

### 2.4 POMDAR

18 个任务：竖直（V1–V3）、连续（C1–C4）、水平（H1–H5）、抓取（G1–G6），场景里有转轮、剪刀、筷子、螺纹等机构。
每任务得分 = 0.8 × 正确度 + 0.2 × 速度（速度相对人类基线，基线数值未公布）。正确度：竖直按刻度、水平按曲线段、
连续按转角/360°、抓取按“举起 / 举起后掉落 / 完成搬运”。没有评分代码；ORCA 模型是 v1、无绳驱。
若获授权：从模型状态提取正确度（适配），速度项在作者公布基线前只报正确度。

### 2.5 Benchmark 的口径要点

- **Shadow（Gymnasium-Robotics）**：成功按代码判定——Reach 为 15 维指尖向量距离 < 0.01；Manipulate 为位置 < 0.01 m 且
  旋转 < 0.1 rad（Pen 位置阈值 0.05 m，忽略绕笔轴旋转）；环境不终止，50/100 步截断。新版绑定的 `relative_control` 等设置
  有未合并的 bug（PR #349），统一接口若用相对控制会受影响。建议锁 GitHub tag v1.4.3，先做 MuJoCo 4.1 冒烟测试。
- **NIST SP 1227 / RA-L 2020**：指力、抓握力（分体圆柱，0° 与 90°）、滑移阻力、抓握循环时间、触觉灵敏度、抓握效率、
  力标定、指力跟踪、手内操作、重复性。RA-L 2020 的统计口径（≥32 次循环、去掉首尾 10%、均值/标准差/95% 置信区间）
  可以同时处理仿真轨迹和将来的测力计 CSV——**同一指标接口服务仿真与真机**。分体圆柱按公开尺寸自建，不用无许可的 STL。
- **HAND ERC**：指尖力控精度（RMS）、力控带宽（−3 dB）、起动力、反驱力、等效质量/刚度/阻尼、重复性，以及系统级任务
  （Box & Blocks、手内重定向等）。这些正好是绳驱手的回归指标（起动力需要关节或绳的干摩擦）。目录无许可，只引用定义。
- **HORA 评测设计**：从稳定抓握开始绕 z 轴旋转，20 Hz、每回合 400 步（20 s），指标 TTF（掉落前存活比例）、RotR（平均角速度）、
  ObjVel、Torque，分训练分布与分布外（更宽的物理随机化、新形状）。
- **DexMimicAnything 评测设计**：参考轨迹跟踪；两个留出集（已见物体的未见参考、未见物体）；成功 = 每一帧物体位姿误差在
  50 mm 与 45° 内；指标 SR、E_pos、E_rot、E_tip、E_joint；评测时不加域随机化。**DexMimic** 另给了三级划分（相似轨迹 /
  未见轨迹 / 未见物体）和按时间平均的多阈值判据——两者可作为 ExperimentSpec 里两套带标签的泛化评测配置。
- **ASTM**：只有按付费标准搭建的实物装置才能称为 F3756；ASTM 禁止对其标准文本使用 AI，因此标准原文不能进入任何代理的
  记忆、检索库或提示，只保留标准号与引用，由工程师人工实现。

### 2.6 MuJoCo 4.x 的破坏性变更（与本仓库直接相关）

4.0.0（2026-11-06）：sidesite 绕向语义改变；移除 composite 与 cable 插件；拒绝 divisor≤0 的 pulley；去掉 Python 3.10；
Python 包拆成 mujoco-core / mujoco-studio / mujoco 元包。4.1.0（2026-12-01）：springlength 为 “0 L” 的 cable 改为只拉不推
（含阻尼）；新增连续圆柱 wrap（idler chain）；移除 per-geom solmix。**3.x 与 4.x 的结果不能混报**；外部模型要记录调参时的版本。

## 3. 接入架构（在 v0.2 上增加什么）

### 3.1 被试对象标注（subject）
每个 Twin 模板、评测报告与运行结果都带 `subject = {hand_id, class, source, license, real}`，class 取
`regression-model`（finger-v1）、`public-hand`（Aero、ORCA、Shadow…）、`cyberhand-sim`、`cyberhand-real`。
面板与报告对前两类固定显示“不代表 CyberHand 性能”。这是 schema 变更（会改变正式算法代码摘要），建议并入 v0.3 一次性升级。

### 3.2 外部机器人资产登记
`third_party/<name>/SOURCE.json` 记录上游 URL、commit、各组件许可、逐文件 SHA-256、调参时的 MuJoCo 版本；资产按清单拉取
（`cyber assets fetch <name>`，校验摘要），**默认不提交二进制网格**，保持仓库轻量、来源清楚。到件检查复用 `cyber twin inspect`。

### 3.3 通用 MJCF 手模板
新增 `mjcf-hand` 后端：按名字映射执行器（关节或绳长）、关节、绳、指尖 site；用 MjSpec 覆盖可辨识参数（弹簧绳刚度、
关节阻尼/摩擦/惯量、执行器 kp、质量缩放、时延、传感噪声）。沿用现有 rollout（ZOH、分数时延、噪声）、T0 判分与辨识诊断，
把 finger-v1 的单指流程推广到 N 个执行器。

### 3.4 Benchmark Adapter 契约
```
adapter:   id、上游（URL、commit、论文、逐组件许可）、原始协议（任务、指标公式、阈值、回合数与种子——按上游原样）
run:       用上游的指标函数（原样引用或在许可允许时原样拷贝）计算逐回合结果
conformance: official —— 只有用上游 harness、上游资产与协议、未做任何修改时才可标
             adapted  —— 其余一律标，并附 deviations: [{字段, 上游值, 我们的值, 原因}]
```
上游任务登记为冻结的 TaskSpec（`source: external`，记录协议摘要）；我们的变体用新任务 ID（如 `playground/AeroCubeRotateZAxis@1bd244f-cpu`）。
对照（compare）拒绝把 official 与 adapted 配对，除非声明为干预；研究记忆的证据门槛要求主张写明口径；面板显示“官方口径 / 适配版（非官方成绩）”。
许可门禁：非商用资产在资产登记里标出，发布包与对外材料自动排除。

### 3.5 CyberHand 控制 SDK 与 Runtime（仿真与真机同一接口）
参考宇树 `unitree_sdk2` + `unitree_mujoco` 的做法：仿真器暴露与真机相同的消息接口，控制代码不关心后端。

- **接口 `HandInterface`**（先 Python，实时部分以后用 C++）：`info()`（型号、关节、电机、绳、传感器、支持的控制模式、额定频率、
  标定 ID、证据类型 sim/real）；`read()`（单调时钟时间戳、序号、关节位置/速度（测量或估计并标注）、电机位置/速度/电流、
  绳长/绳力（若有）、触觉、温度、故障）；`command()`（模式：关节位置、电机位置、电机电流、绳长；带有效期，过期由看门狗接管）；
  `enable / disable / estop / clear_faults`。限幅、斜率、电流与温度保护在接口内部始终生效。
- **后端**：`MujocoBackend`（通用 MJCF 手，参数来自 TwinSpec，可注入时延与噪声，仿真时钟锁步或按实时节拍）、`MockBackend`
  （协议演练，已有）、`ReplayBackend`（日志回放）、`RealBackend`（定义线协议；硬件到位前返回 unavailable）。
- **Runtime**：固定频率循环（100 Hz–1 kHz）、ZOH、截止期统计、安全滤波、按现有 NPZ 产物格式记录；控制器插件接口
  `step(obs) -> command`（ControllerPackage，可导出 ONNX）；观测分“仿真特权 / 真机可部署”两套（与 bench 现有口径一致）。
- **进程模型**：测试与仿真在进程内；对外提供“虚拟手服务”（同一消息 schema，经本地传输），外部控制器（C++、ROS 2）可接入。
- **与 CyberAgent 的关系**：探测、执行、评测节点都经 `HandInterface` 调用，同一份 ExperimentSpec 现在跑 MujocoBackend、
  将来跑 RealBackend；证据类型由后端给出。独立包 `cyberhand`（不依赖 cyberstudio）；正式算子引用它时，其源码纳入代码摘要。

### 3.6 与现有系统的连接
新增正式算子 `builtin.bench.external`（运行 Adapter 任务）与 `builtin.hand.rollout`（经 HandInterface 执行控制器）；
ExperimentSpec 可把“手（subject）”“任务口径（official/adapted）”“评测配置（HORA 式 / DMA 式 / DexMimic 式）”作为干预或固定条件；
面板新增被试对象与口径徽标、绳长与执行器轨迹回放。代码摘要会变化，现有基线需重跑或在对照中声明代码为干预。

## 4. 建议的第一个可运行闭环（P0，约 1–1.5 周）

**目标**：在本机 CPU 上，用真实存在的多指绳驱手（Aero Hand Open）、一个有上游定义的标准任务、统一控制接口，跑通
“资产登记 → 仿真执行 → 评测 → 实验记录 → 面板”的完整闭环，所有结果标为 sim、public-hand、adapted。

| 步骤 | 内容 | 验收 |
|---|---|---|
| A | 拉取 Menagerie `tetheria_aero_hand_open`（锁 commit，记录摘要与许可）；在 mujoco 4.1.0 加载 | 加载、步进无 warning；SOURCE.json 完整 |
| B | 版本回归：临时环境装 mujoco 3.3.7，与 4.1.0 对比关节网格上 20 条绳的长度与执行器力臂、ctrlrange 端点可达性 | 给出偏差表与结论（锁 3.x 或标适配） |
| C | `mjcf-hand` 模板与 `HandInterface` v0（MujocoBackend：7 维绳长/外展命令，读 7 个编码器量） | 单元测试；绳长阶跃响应可复现 |
| D | 移植 `AeroCubeRotateZAxis` 到 CPU（保留全部配置值、奖励项与随机化；在 NOTICE 中注明来源与修改） | 关噪声与随机化时，同一初态与动作序列下各奖励项可解释；逐项列出与原版的偏离 |
| E | 基础控制器：脚本化指法（开环周期绳长）作基线；可选：用硬件仓库的预训练权重（Apache-2.0）回放检验接口 | 回报、各奖励项、掉落率、15 s 累计转角（论文口径）都能算出 |
| F | 接入 Runner / ExperimentSpec / 面板：新算子、被试对象与口径标注；再加一个绳长跟踪任务（沿用 T0 判分） | `cyber run` 跑通；面板显示“公开手 · 适配版 · sim” |

**需要下载的文件**（下载前需你确认）：
1. MuJoCo Menagerie `tetheria_aero_hand_open/`（google-deepmind/mujoco_menagerie，Apache-2.0，目录最后改动 `fb36886`，2026-11-02）：
   XML 与说明约 0.6 MB，网格 57 个文件共 8.5 MB（只取右手约 4.3 MB）。
2. MuJoCo Playground 任务源码 `mujoco_playground/_src/manipulation/aero_hand/`（google-deepmind/mujoco_playground @ `1bd244f`，
   Apache-2.0）：代码约 30 KB，场景 XML 约 50 KB，另有立方体贴图。
3. 版本回归用的 mujoco 3.3.7（PyPI，装在临时虚拟环境，不动项目环境）。

## 5. 分阶段计划

| 阶段 | 内容 |
|---|---|
| P0 | 第 4 节的闭环（Aero + 立方体旋转适配版 + HandInterface v0 + Runner/面板） |
| P1 | ORCA v2（MIT）作第二只手：关节空间伺服；可选自建绳驱层（MuJoCo 4.1 的 cable 与圆柱 wrap，标为适配体）；按公开语义 clean-room 实现立方体朝向任务（`orca_sim` 获授权后改接官方口径）。NIST/RA-L 式仿真测试（指力、分体圆柱抓握力、循环时间、重复性）与 HAND ERC 式指标（力控带宽、起动力/反驱力）先在 Aero 与 finger-v1 上实现 |
| P2 | Shadow：Gymnasium-Robotics 官方 harness（官方口径）与 Menagerie `shadow_hand` 自定义任务（适配）；HORA 式、DMA 式、DexMimic 式三套泛化评测配置进入 ExperimentSpec；POMDAR 获授权后接入（只报正确度，直到作者公布人类基线） |
| P3 | CyberHand 模型到件：同一流水线（资产登记 → `mjcf-hand` → 辨识 → 任务）；RealBackend 与线协议；GPU 训练（Playground/MJX 或 mjlab）视算力安排（P-10） |

## 6. 需要确认的事项（同步记入 PENDING）

- 是否按建议把首个闭环从 ORCA/POMDAR 改为 Aero Hand Open（Codex 与负责人）。
- 向 ETH SRL 申请 POMDAR 的书面许可；请 ORCA Dexterity 为 `orca_sim`、`orca_teleop` 补许可，并书面确认 CAD 条款（ETH 页面与仓库冲突）。
- 外部资产是提交进仓库还是按清单拉取（建议拉取）；外部模型的 MuJoCo 版本策略（逐模型锁定或统一 4.1 并标适配）。
- CyberHand SDK 的语言与传输（建议先 Python + 进程内，再加本地消息服务；实时部分 C++）。
- 训练算力：CPU 上训练 PPO 很慢，P0 只做脚本化基线与回放；正式训练需要 GPU（与 P-10 合并）。

## 7. 风险

- Aero 模型在 MuJoCo 4.x 下的绳长与力臂可能已变（sidesite 语义），这是 P0 第一项要排除的风险。
- 公开手的数值参数多为估计值（ORCA 明说阻尼、摩擦是估计；Aero 执行器无力限幅），任务结果不代表实机能力。
- 上游活跃变动：ORCA 2026-11 全量改名；Playground 1.0 起 PyPI 包不再含 MJX 环境；必须逐项锁 commit。
- 许可：Aero 硬件 CAD 非商用（只用其 Apache-2.0 的仿真模型）；Shadow 的 Gymnasium 模型来源是 GPL-2.0 描述包，产品内再分发前需法务确认。
