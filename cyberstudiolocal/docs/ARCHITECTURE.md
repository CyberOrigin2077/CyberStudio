# 架构与模块边界

沿用 `CyberStudio-v0.1.html` 已审查的总体架构：一个施工 CC 建 CLI、适配器、运行记录和面板；
按研究问题另开外部 CC，通过同一 CLI/SDK 读取证据、提交受预算约束的实验。首版不接 LLM API。

## 1. 分层

```
            CLI (cyber)        Python SDK (cyberstudio.sdk)        Web 面板 (cyber serve)
                  └──────────────────────┬─────────────────────────────────┘
                                 service.Cyber（统一服务层：权限 · 记录 · 证据规则）
        ┌───────────────┬───────────────┼─────────────────┬──────────────────┬────────────────┐
   registry        graph / runner   experiments        memory / feedback   bench           targets
 (清单·版本·配置)  (依赖图·锁·缓存·   (ExperimentSpec·     (研究记忆·           (TaskSpec·判定·   (Source/Hidden/
                  执行·恢复)        通用对照)            反馈导出)           成功率口径)       Audit/Mock/Real)
                         │
                       ops/（内置实现的登记表 · 外部适配 external.py）◄── content.py ◄── singlefinger/（自带的内容：单指系统辨识）
                         │
          physics/（CyberTwin 模板的接口 · 仿真回路 · 探测 · 控制器）   sysid/（比较 · 拟合 · 主动探测）
                         │
                  store/（SQLite 索引 + 内容寻址资产 + 血缘 + 预算账本 + 事件）
```

| 模块 | 职责 | 不负责 |
|---|---|---|
| `schemas/` | PDF 六协议 + 平台契约（AlgorithmManifest、RunSpec、ExperimentSpec、TaskSpec、TwinSpec、ProbeSpec、EvaluationReport…），字段级校验，`cyber schema export` 导出 JSON Schema | 业务逻辑 |
| `store/` | `var/cyber.db`（WAL）+ `var/assets/sha256/<hash>` 不可变文件；临时文件→fsync→校验→原子重命名→单事务登记索引与事件 | 权限判断 |
| `physics/` | 孪生模板的注册表（模板由内容登记）；统一 rollout（ZOH 指令、1 kHz 物理步、分数时延、传感器噪声/量化）；探测波形与安全校验；基础控制器与兼容性检查；离屏渲染 | 预算、记录 |
| `sysid/` | 同输入响应对齐与比较；归一化有界最小二乘（时延为连续参数）；协方差/相关/弱方向/贴边/模型失配诊断；D-optimal 激励选择 | 访问隐藏参数 |
| `targets.py` | Source 全观测；Hidden 预算受理 + 只返回编码器读数 + 承诺摘要；Audit 只受理 auditor；Mock 协议演练；Real `unavailable` | 拟合 |
| `bench.py` | 任务协议的冻结与开新版本；成功率口径 | 任务本身（由内容登记） |
| `ops/` | 内置实现的登记表与代码摘要（实现由内容登记）；算子上下文；外部适配、作业与作业环境 | 调度 |
| `content.py` | 加载自带的内容：入口组 `cyberstudio.bundled`，登记它们的孪生模板、内置实现、初始化步骤、子命令与面板用的名字。核心不认识任何一份内容，没有内容也能启动 | 第三方的包（见 `providers.py`） |
| `graph.py` | 解析输入来源（上游/固定产物/命名版本）、版本锁（含协议版本与默认种子）、Full/Partial/Replay、缓存键、预算预检 | 执行 |
| `runner.py` | 状态机、幂等提交、attempt/事件、缓存复用、中断后从持久状态恢复、取消、正式算法代码完整性 | 规划 |
| `experiments.py` | 覆盖路径展开 arm×seed；有效配置差异 vs 声明干预；固定条件核验；model/control/cost 分段；逐 episode 配对 | 统计显著性检验（只给计数与均值） |
| `memory.py` | 假设/发现/失败/知识；supported/refuted 必须附有效对照 | 自动推理 |
| `projects.py` | 研究项目（可选）：目标与备注的修订、挂在下面的运行/实验/对照/研究记忆；只追加，归属不进运行规格 | 状态机、预算、按项目授权 |
| `org/` | 组织观测与科研过程：`observations.py` 只追加的观测表，`calls.py` MCP 网关把每次工具调用记进去，`hosts.py` 宿主钩子的适配，`process.py` 把调用、运行、对照、研究记忆按时间排到一起给面板看 | 授权；推测宿主没有报的 |
| `security.py` | 角色→动作权限，拒绝写 access_log | 进程级隔离（见 §6） |
| `hand2sim/`（独立包） | 人手录像 → 仿真灵巧手：MediaPipe、dex-retargeting、mink、MuJoCo 的适配器与清单，公开素材的固定来源，一份组合 Skill，见 `docs/DEMO.md` | 算法本身（装在各自的公开发行包里） |
| `singlefinger/`（自带的内容） | 单指系统辨识，一份示例：`finger-v1`（MuJoCo）与 `fixture-linear-v1`（解析替身）两个模板；19 个内置实现（管线 A：fixture/mock 数据·重定向·训练 + 正式回放/执行/评分/登记；管线 B：探测设计/执行、比较、拟合、主动拟合、留出、控制器整定、评测、冻结、审计、Mock 演练）；T0–T6 任务（T0 可执行；T1–T3 判定器用合成测例核对，阻塞原因显式列出）与隐藏/审计目标 | 平台的规则（权限、预算、记录都在核心） |
| `sim2sim/`（独立包，v0.4） | 冻结策略跨仿真后端对照：Source（上游 mjlab 记录器）、Deploy（CPU MuJoCo 部署回路）、Hidden / Audit、S01–S07、统一产物协议 Sim2SimBundle.v1、分析与研究案例；`integrate.py` 经上表各模块的公开接口导入实验库；`provider.py` 把它登记成内容提供方，也带着它的命令行与面板（网页在 `web/`） | 修改 cyberstudio 正式算法（因此不进其代码摘要）；见 `docs/SIM2SIM_LAB.md` |

## 2. 两条管线与共享资产

```
管线 A  episode → interaction → reference → replay(物理可行性) → train → execute → score → register
                                                    └──────────── evaluate(T0 多种子)
管线 B  probes → source_obs ┐
              → hidden_obs ┴→ compare → fit → holdout(留出激励, 从不参与拟合)
                                         ├→ ctrl_nominal / ctrl_fit(在两个 Twin 上整定) → eval_nominal / eval_fit(隐藏目标)
                                         └→ freeze(候选封存) → mock(协议演练) ……→ audit(auditor, 独立保留环境)
```

共享：机器人资产与 Twin（`ref:twin/<模板>` 命名版本，晋升记录在 ref_log）、控制器（ControllerPackage）、
Benchmark（TaskSpec 版本）、实验库。管线 B 只用 `builtin.*` 算子，禁用全部 R/M 插件仍可运行（验收测试覆盖）。

## 3. 依赖图、版本锁、缓存与失效传播

- **输入来源**：`"<node>.<output>"` | `"artifact:<id>"` | `"ref:<name>[@版本]"`（计划时解析并写入锁）。
- **版本锁**（`var/runs/<id>/lock.json`）：每个节点的算子版本、清单摘要、代码摘要、解析后配置（含**具体的协议版本与默认评测种子**）、输入。
- **缓存键** = 算子版本 + 清单摘要 + 代码摘要 + 环境锁 + 配置 + 输入**内容**摘要 + 种子 + 角色域 + 协议摘要/状态。
  非确定性节点（Hidden 探测/评测）默认不缓存：每次都是新样本并扣预算；`cache: "reuse"` 才复用并保留原运行 ID。
- **模式**：Full（全图，命中缓存则复用）· Partial（指定节点及后继，祖先从 `--from-run` 固定）·
  Replay（执行/评测/登记类节点及后继，其余固定——训练调用为零）· Compare（读取两份报告，核验对照签名）。
  任何模式都可 `--pin node.output=artifact`。
- **失效传播**：产物不可变；“过期”是计算属性——祖先被显式作废（`cyber invalidate`），或祖先所属命名版本已前移
  （例如 Twin 晋升后，旧 Twin 派生的控制器与评测标记 `ref_advanced`）。两者分开说，前移不等于作废。缓存因输入摘要变化自然失效。
  对照与实验的报告以各次运行的输出为上游，跟着过期；研究记忆的结论看它当时用的那一份报告（`memory.evidence_status`），
  读取时标出待复核、依据有新版本或不可追溯，结论本身不改。

## 4. 运行语义

`submitted → running → succeeded | failed | cancelled`；重试复用 run_id、增加 attempt；事件按 `(run_id, attempt, seq)`
排序，外部适配器事件按 dedupe 键去重；只有文件落盘且校验完成后才登记节点成功；中断后 `cyber recover` 接着做，
已成功的节点直接复用（不重复扣预算）。`CYBER_FAULT_INJECT=crash_after:<node>` 用于验收测试。

作业停没停说不准时（连不上主机、认不出进程）不重新提交：运行仍是 `running`，尝试与节点记成 `lost`（失联），请求过取消的记成
`cancelling`。`cyber recover` 再核对：主机上的作业还在跑、或者已经跑完的接回来，确认停了的才另起一个；本机的子进程核对身份之后，
先停掉再重跑。作业的整个进程组都退出了才算停，这时才释放显卡、终结运行。再也弄不清的，由平台身份说它停了：
`cyber --as platform recover --confirm-stopped <运行> --reason <理由>`。旧尝试迟到的结果不收（`attempt.late_result`）。

## 5. 证据纪律

每个产物带 `evidence_kind ∈ {fixture, mock, sim, human, real}`（后三种是来源 V、H、R：仿真执行、真人数据与它的派生、真机执行）与 `provenance.fixture_lineage`；每个指标继承所属节点输出的
最弱证据（`RunResult.metric_evidence`）。运行级显示证据集合（如 `sim+mock`）。对照与实验报告逐指标显示证据。
仿真研究结论只接受 `sim` 且无 fixture 血缘的指标；Mock 只证明协议链路；真机结果需真实硬件回执（Real 未接入）。

## 6. 保护与隔离

| 对象 | 机制 |
|---|---|
| 正式算法（`builtin.*`） | 只有 platform 可登记；运行前核对代码摘要，科研身份遇到被改动的正式算法直接拒绝（integrity） |
| 版本 | 同版本号内容不可变，算法的代码变化必须升版本；平台基础设施的变化另记核心构建 |
| 配置 | 每个参数声明 `tunable_by`；评测种子、episode 数、任务版本、审计目标仅限平台/审计角色 |
| 隐藏参数 | 只在 `vault/`（0600），库内只有承诺摘要；Hidden 只返回编码器读数；没有任何 API 角色可读 vault |
| 评测协议 | 冻结后不可改，改阈值须开新版本；Audit 只受理冻结协议与冻结候选，同一候选一份报告 |
| 作业的环境 | 子进程算法只看得到白名单里的环境变量（`ops/jobenv.py`）：没有平台的令牌、模型的密钥与 vault 的位置；给作业的密钥要平台授权，只存引用，日志与记录里打码。读封存参数的平台子进程另用一份只有平台代码能选的名单 |
| 预算 | 运行账本（预登记）+ 目标账本（科研共享额度）原子同扣；不足时拒绝并记 `rejected` |
| 科研 CC | `research/.claude/settings.json` 固定 researcher 并注册 PreToolUse 钩子 `hooks/guard.py`，运行时按仓库实际位置判定（克隆到任何机器都生效）：禁止读、列举、搜索 vault 与平台会话记录（含符号链接、别名路径、硬链接）；仓库内只允许写 research/（其 .claude/、CLAUDE.md、.mcp.json 除外）；禁止写用户级 Claude Code 配置；Bash 尽力而为（路径、cd、通配符、递归读取、常见改写命令）；钩子缺失、出错或分析超时一律拒绝；钩子固定用 /usr/bin/python3 以 -I -S 启动，PATH 与解释器目录只读。科研会话关闭自动记忆（按 git 根目录存放，会与平台共用）、计划文件放 research/sessions/.plans。静态规则只保留可移植的部分（改写工作区或历史的 git 命令、特权身份、research 内的控制文件）。`cyber doctor` 与 `tests/e2e/research_guard_e2e.sh` 自检 |

2026-12-06 对抗式审查后的加固（见 STATUS.md）：
- 特权令牌按**实验库登记的摘要**校验，vault 路径以初始化时登记的为准（调用方改 `CYBER_VAULT` 无效）；隐藏/审计秘密每次加载都核对公开承诺摘要。
  点名要特权身份却没有通过认证时报错退出，不降成研究者继续。权限表（`security.py`）里没有登记的操作默认拒绝。
- 预算幂等键精确匹配；重复请求拒绝而不是重新采样；派生目标（扰动族）扣基目标的额度。
- 恢复/重试以**提交者身份**执行；代为恢复其他身份的运行时放到独立 worker（剥离令牌、严格模式）；执行权原子认领，不会并发两个尝试。
- 特权进程不在进程内运行非正式 Python 算法；非正式算法的输出类型必须与清单声明一致，保留类型（评测/审计/冻结）只能由正式算子产出；
  审计复用只认 auditor 运行中正式审计算子写下的记录，候选必须来自正式冻结算子且 ID 由内容重算。
- 审计种子不进任何事件；审计缓存域含调用者角色，权限检查先于缓存。
- 面板默认只读：取消需 `cyber serve --allow-cancel`，并校验 Host/Origin 与自定义请求头（防 DNS 重绑定与跨站请求）。
- 科研 CC 防护改为运行时判定的钩子（原拒绝规则写死本机绝对路径，换机器即失效；Claude Code 的规则语法无法指向上级目录）。
  用户级默认权限模式为 bypassPermissions 时，Claude Code 自带的 `.claude` 写保护不生效，钩子与 deny 规则是主要防线；
  Bash 文本分析不是安全边界（官方文档同样说明），强隔离仍依赖 P-3 / P-12。

单机时上述隔离仍是**协议级**的（同一系统用户理论上能直接读写 vault 与 SQLite 文件）。强隔离：把 `CYBER_VAULT` 放到另一系统用户/主机，
`CYBER_STRICT_TOKENS=1`，并让 Hidden/Audit 以独立进程服务（接口已按适配器边界设计，见 PENDING P-12）。
