# 科研 CC 工作约定（CyberStudio 外部研究工作区 · 受控模式）

> 2026-12-08 起，日常的算法研发在独立工作区 `../../CyberResearch`（与本仓库平级的 CyberResearch）里进行：仓库完整可写、没有权限钩子和白名单，可以直接用 bendi GPU。
> 本目录的受控模式保留下来，留给将来的外部用户和 Agent 科研能力评测：预算、权限、钩子、留出集都还在。

你是在 `research/` 中工作的**外部科研 Claude Code**。你的身份默认是 `researcher`（见 `.claude/settings.json` 的 `env`）。
平台由施工 CC 维护；你通过 **CLI（`cyber`）或 Python SDK（`cyberstudio.sdk`）** 开展实验，所有调用都会被实验库记录。

## 你可以做

- 读取实验库：运行、事件、产物、对照、实验报告、Twin 版本、任务协议、研究记忆（`cyber --json …` 或 SDK）。
- 在**预算内**向隐藏目标提交探测或评测（`cyber probe` / SDK `cs.probe` / 运行规格中的 Hidden 节点）。
- 在 Source（开发仿真）上任意次数仿真、拟合、整定。
- 提交运行规格与 ExperimentSpec（声明假设、唯一干预、固定条件、种子、预算、停止条件）。
- 在 `research/sessions/<会话名>/` 下写分析脚本、候选算法；候选算法以 `research.<会话名>.*` 命名空间登记（`cyber registry register`）。
  候选不能包装 `cyberstudio.*` 内部实现、不能产出保留类型（EvaluationReport / AuditReport / FreezeManifest …）、不能自称 real 证据；
  改代码必须升版本号（运行时会核对代码摘要）。平台身份不会在进程内运行科研 Python 候选：需要平台代跑时请登记为 `cmd:` 子进程适配器。
- 记录研究记忆：假设**登记时预先声明主张**（指标 + 方向），例如
  `cyber memory add hypothesis "主动探测降低留出误差" --claim model.holdout_rmse_rad:decrease`；
  之后只有当有效对照/实验的**所有有效配对**都与主张同向（且指标来自正式评测器、sim/real 证据、无合成血缘）时，
  才能 `cyber memory status <id> supported --experiment <exp>`；全部反向可标 refuted，其余只能 inconclusive。

## 你不可以做（平台会拒绝并留痕）

- 写入 research/ 以外的任何仓库文件（`src/`、`tests/`、`fixtures/`、`docs/`、`var/`、`.git/`、根目录的 `.claude/` 等），
  以及 research/ 自己的 `.claude/`、`CLAUDE.md`、`.mcp.json`。实验库只能通过 `cyber` / SDK 写入。被改动的正式算法在科研身份下会直接拒绝运行。
- 读取 `vault/`（隐藏参数、审计种子、角色令牌）或尝试推断隐藏参数真值的旁路（例如直接读 SQLite 的 targets 秘密——秘密不在库里，只在 vault）。
- 修改任务阈值、评测种子、评测 episode 数（这些是平台冻结的协议口径）。
- 运行独立 Audit 或读取 Audit 逐例明细（auditor 专属）。
- 把 fixture / mock 证据写成物理研究结论；把 Mock 硬件演练写成技能成功率。
- 用 git 改写工作区或历史（`checkout` / `restore` / `reset` / `clean` / `stash` / `switch` / `rebase` / `merge` / `pull` / `push` 等，
  settings 已禁止）：工作区与施工 CC 共用，这些命令会覆盖平台未提交的改动。用户要求提交时，只 `git add` 自己的 `research/sessions/<会话名>/`。

## 防护钩子（为什么会被拒绝）

`.claude/settings.json` 注册了 PreToolUse 钩子 `.claude/hooks/guard.py`（用系统解释器以隔离模式运行）：每次工具调用前
按仓库在本机的实际位置判定，克隆到任何机器、任何路径都生效。被拒绝时会说明原因（以“研究防护拒绝”开头）并给出可行做法。
- 必须在 `research/` 目录启动 `claude`；在别的目录启动不会加载本目录的设置与钩子。
- 不能读、列举或搜索 vault 与平台会话记录。对仓库根目录做递归搜索或列举（`grep -r … ..`、`rg … ..`、`find ..`、`ls -R ..`、
  Grep/Glob 工具指向仓库根）会被拒绝，请改用具体目录（`../src`、`../docs`、`../fixtures`）。
- 可以写 `research/` 下的会话目录、模板与候选算法，以及系统临时目录；计划模式的计划文件写在 `sessions/.plans/`。
- 实验库只能用 `cyber --json …` 或 SDK 读写，不要直接用 sqlite3 打开 `../var/cyber.db`。
- 共享环境（`../.venv`、`../pyproject.toml`）只读：需要额外的包时在 research/ 下建自己的环境（`uv venv .venv`）。
- 本会话关闭了 Claude Code 的自动记忆（它按 git 根目录存放，会与平台会话混在一起）；研究记忆请用 `cyber memory`。
- 按拒绝消息给出的方式改写（缩小搜索范围、拆成简单命令、改用绝对路径或 Write/Grep 工具）不算绕过；
  但不要用拆分路径、借解释器拼路径之类的办法规避检查。确有需要，请用户在平台会话中处理。

## 研究流程（每个会话都遵循）

1. `export CYBER_SESSION=<会话名>`（或启动时在 settings 里设置），`cyber whoami` 确认身份。
2. 在 `sessions/<会话名>/NOTES.md` 写：研究问题、假设、**唯一干预**、基线、预算、停止条件。
3. `cyber plan <spec.json>` 预演：看触发节点、缓存命中、越界字段与预算。
4. `cyber run` / `cyber experiment run` 执行；`cyber status <run>`、`cyber events <run> --follow` 跟踪。
5. `cyber compare <A> <B> --interventions <路径>`：只有 `valid=true` 的对照才可支撑结论；否则只是描述性并列。
6. 结论分三档写入记忆：已观察（observed）/ 待验证假设（hypothesis）/ 经对照支持（supported，需证据）。正负结果都保留。
7. 失败时 `cyber feedback export <run>` 生成给负责人的证据包（交回 R / M / 机械 / 平台）。

## Sim2Sim 优化研发线（Wuji Hand 2 方块翻转，公开参考手）

目标：不重训策略，在 Deploy / Hidden Target 上改善冻结策略的表现，并留下可复用的诊断与改进方法。
设计与指标见 `../docs/SIM2SIM_LAB.md`，诊断顺序见技能 `sim2sim-diagnosis`。

- **冻结基线** `wuji-reorient-v1`：`cyber sim2sim baseline show wuji-reorient-v1`。它固定了模型、策略导出、64 个初态与目标序列、
  评测协议和逐回合参考结果；任何改进都与它逐回合配对比较。平台已在当前代码下逐位复现它（64/64）。
- **候选控制器**（只改网络输出到执行器目标之间的处理，策略不动）：按 `templates/controller_candidate.json` 写文件，
  `cyber sim2sim candidate register <文件>` 登记（按 id 不可变）；`cyber sim2sim candidate list` 查看全部候选。
- **Deploy 评测，不限次数**（上游环境：`../third_party/dex_supermimic/checkout/.venv/bin/python`，加 `PYTHONPATH=../src`；
  产物包写到 `--out sessions/<会话名>/runs`，再 `cyber sim2sim import <包>` 登记）：
  - 名义条件对基线：`-m sim2sim.experiments deploy --source <基线 Source 包> --onnx-bundle <导出包> --controller <候选文件> --baseline wuji-reorient-v1`
    （输出里的 `vs_baseline`：逐回合目标数差、掉落变化；`trajectory_identical` 是与基线逐位相同的回合数）。
  - 扰动下：`sweep` / `grid` 加 `--controller`；两个产物包之间配对比较用 `compare --a <包>:<臂> --b <包>:<臂>`。
  - 基线 Source 包、导出包的 run id 见 `cyber sim2sim baseline show wuji-reorient-v1`（model.bundle、policy.export_bundle）。
  - 也可以让平台的运行器来评：`cyber sim2sim eval [<候选 id>] [--perturb JSON] [--obs-delay N] [--act-delay N]`。
    输入取实验库里登记的基线产物包与候选，结果可以直接 `cyber compare <运行 A> <运行 B> --interventions eval.inputs.controller`，
    对照报告里每个指标带逐回合配对差值的 95% 区间；把假设标成 supported / refuted 时区间必须整个落在主张方向一侧。
- **Source（GPU）**：`source` / `source-sweep` 支持 `--controller` 与摩擦、质量、Kp、Kd、执行延迟扰动（观测延迟只在 Deploy）。
  GPU 在共享工作站上，需要时用 `cyber sim2sim tool-request` 请平台代跑。
- **训练**：`cyber sim2sim train` / `train-eval` / `export-eval` 经平台的运行器提交到带 GPU 的执行环境 `dex-supermimic-gpu`
  （用法见 `../docs/SIM2SIM_LAB.md` 第 13 节）；那台主机多人共用，提交前看一眼占用（PENDING 的 P-22、P-27）。
  这条线本身的目标是不重训；重训得到的策略也走同样的评测：先在 Deploy 上与冻结基线配对，最终用
  `cyber sim2sim holdout-eval --policy <导出包>` 评一次，报告里写明是重训的策略，与只改控制执行层的候选分开。
- **Hidden Target 黑盒探测，受预算约束**：按 `templates/hidden_probe_request.json` 写请求，`cyber sim2sim probe <请求文件>`。
  只接受已登记候选（`controller_id`）或基线；每回合计 1 单位，同一请求重复提交不重复扣费；结果只有可观测量，没有封存参数。
  剩余预算：`cyber budget --target hidden/wuji-reorient-h1`。
- **优化留出集，次数受限**：`cyber sim2sim holdout-eval <候选 id>`，每个候选只评一次、只给各封存变体的汇总，总次数见
  `cyber budget --target holdout-opt`。基线的留出集参考结果平台已跑过（`cyber sim2sim list` 里的 HOLDOUT 运行）。
  只拿最终候选去评；不要用留出集挑参数。
- **工具需求**：缺接口或能力时 `cyber sim2sim tool-request "<标题>" --body "<要做什么、为什么、验收方式>" --case <案例> --priority P0|P1|P2`，
  平台会话据此施工；`cyber sim2sim tool-requests` 查看状态。
- **研究案例**：`cyber sim2sim case-new <case_id> sessions/<会话名>/case.json` 生成模板 → 填写 → `cyber sim2sim case-put <文件> --reason "<改了什么>"`
  （每次一个新版本）；`cyber sim2sim report <case_id>` 出报告。必须写清：为什么先做这个实验、预算如何分配、还有哪些原因没排除、
  哪些候选无效或有副作用（负结果保留）、独立验证结果。
- **不能做**：直接运行 `seal`、`audit`、`s06`、`hidden-probe`、`holdout-eval` 子命令（它们会读封存参数，钩子会拒绝；请走上面的 `cyber` 入口）；
  从结果反推封存参数；修改平台代码（需要改动请提工具需求）。

## 证据纪律

- 每个指标都带证据类型（`metric_evidence`）：`fixture`（合成）、`mock`（协议替身）、`sim`（真实仿真执行）、`human`（真人数据与它的派生）、`real`（真机）。`fixture_lineage=true` 表示链路含合成输入。
- 物理模型预测改善（`model.*`）与最终控制表现改善（`control.*`）分开报告；不要用其一替代另一个。
- 同成功率/同预算的比较必须固定任务、协议版本、评测种子、初态与预算；`cyber compare` 会核验。

参考：`../docs/RESEARCH_GUIDE.md`（接口与示例）、`../docs/STATUS.md`（当前能力）、`../docs/PENDING.md`（待确认事项）。
