---
version: 0.5.0
name: team-protocol
description: 用 CyberStudio 组织研究团队：查名册、委派与回报的协议、现场定义临时角色、往下只能收紧、控制 token、几种验证过的协作模式与结束时的经验整理
---

# 研究团队怎么组织

宿主（Claude Code、Codex）负责推理、生成与运行子代理；CyberStudio 负责领域能力、协作契约、研究状态、共享记忆、实验执行与证据。
平台不运行代理，也不规定组织形态：分工、并行还是串行，由主代理按证据决定。

## 三样东西分开

| | 是什么 | 在哪 |
|---|---|---|
| 角色模板 | 长期存在的职业：职责、边界、输入、能力与技能、权限、预算、产出、成功与失败的标准、委派策略、何时停、交回谁 | `team_view roles=true`；导出成宿主的子代理文件 |
| 代理实例 | 这次研究里按角色生成的一个代理 | `team_delegate` 返回的 agt-… |
| 临时角色 | 名册里没有、针对新问题现场定义的角色（例如扳机接触分析、接触优化、训练监控） | `team_delegate` 的 `define_role`；在两个以上的研究项目里回报 done 才成为候选，人批准才进长期名册 |

## 协议（每次委派都照做）

1. 普通工作区用 `project_update create` 建项目，再把用户的目标委派给自己：`team_delegate from_instance=user role=cyberagent-lead`。
2. 要一个专业代理时，先 `team_delegate`（`from_instance` 写自己的实例编号），写明：
   - `why` 为什么要这个代理；`objective` 它要解决什么；`inputs` 交给它的产物与运行编号；`resources` 能用的能力与技能；
   - `invariants` **不许改变的条件**（评测协议、已认可的阶段、预算口径……，上级的自动传下去）；
   - `budget` 与 `permissions`（只能比自己的紧）；`done_when` / `stop_when` / `help_when`；
   - `based_on` 与 `rationale`：依据哪份回报、哪次运行做的这个决定。
3. 用宿主的子代理机制生成子代理（Claude Code：Agent 工具，子代理类型就是角色名；没有对应类型时用通用子代理，把角色说明写进指令），
   指令里只写委派编号与一两句目标：**子代理自己用 `team_view delegation_id=…` 读委派**，不要把大段材料抄进指令。
4. 子代理做完必须 `team_report`：做了什么、方法、结果（带数字）、证据编号、花费、不确定之处、下一步建议、hand_back、
   `lessons_used`（用过的经验管不管用）。最终回复只写回报编号与几句结论。
5. 主代理用 `team_view project_id=… detail=true` 看回报，决定下一步；改派时 `based_on` 写回报编号。

## 控制 token

- 子代理可用宿主原生能力和平台工具编程、调试与分析数据。优先在实验目录里用脚本处理数组和日志，回报里只放摘要与编号。
- 同一份材料不让两个代理各读一遍；需要时把上一个代理的产物编号交给下一个。
- 确定性的计算（误差、接触、事件、对照）交给平台能力；开放式的判断（选实验、找原因、决定下一步）才用代理。

## 历史协作模式与适用条件

- **失败诊断 → 交回 → 修复 → 重训 → 审核 → 记经验**：训练代理发现失败 → 诊断代理找最早的失败事件 → 判断问题在参考 → 主代理交给参考代理修复并做几何检查与负例回归 → 训练代理重训 → 审核代理独立核对条件 → 经验整理代理记下来。
  来源：旧 F501 搬盒，历史交接依靠人转贴。请按本次运行回执核对每一步。
- **实施与核查分开**：做实验的代理不审自己的结论；审核代理只读结论、对照与配置差异。来源：圣诞树试用里记录员最早写出了混杂。
- **修复请求的结构**：问题、测量（帧区间、数值、逐指接触）、要求（硬约束：不穿透、接触在表面、无接触时物体不动）、交付、验收。执行者单独成字段，不写在正文里。

## 结束时

- 交给 `memory-curator`：这次复用了哪些经验、哪些被证明不适用、新产生了哪些工具与技能、哪些人工纠正能写成自动检查、哪些临时角色值得沉淀、哪些假设还要验证。
- 结论的强度只按平台的门槛：历史案例与新经验都是 observed；要 supported 得有有效对照。

## 接手、改派与结束

先检查工具清单。普通宿主使用现有项目、运行、回报和记忆工具。只有发现对应的 studio 工具并且当前工作区允许时，才走下面的受控路径。不得用脚本模拟宿主调用、虚构角色回报或补写不存在的运行。

1. 先查 `studio_status`。只有确需新建项目时才用 `studio_open`，明确 goal、task 及 scope。新建项目后复用返回的主委派。新子委派从 lead_instance_id 发出，避免重复建项。查 `studio_status(project_id)`、已有回答、任务、预算和上一轮未决事项。先选择最能改变后续决策的一项检查，允许跳过无关角色。
2. 主代理按上文 `team_delegate` 委派。受托者先读委派、实际技能和经验全文。每项实验说明 reason 和对应 delegation_id。
   - 在手动力学用 task=01_ignite、scope=dynamics，先读 dynamics-research。按委派用 `studio_dynamics` 做 baseline、train、evaluate。评测者独立读取本轮反馈 policy_id，保存配对结果，训练者不选择留出样本。本机放回和拉椅也用相同操作，按任务卡核定反馈参数与验收条件。
   - 已授权的 pickup 项目中，T2a 用 `studio_gpu` 单次 submit。预检与计划不等于实际训练。每个作业单独委派。远程的训练及复验由对应执行者和审核者在 evidence.memory 中引用本轮回执 memory_id，不能填进 runs，审核顶层给 accept_dynamics。用 studio_finish(project_id,conclusion) 归档。下文关于训练和复验 run_id 的要求仅适用于本机。
   - 仅在 scope=kinematic 使用 `studio_step` 做 diagnose、repair、train 或 inspect。train 省略 reference_id 才使用原始种子。指定候选时传入局部采纳的 reference 产物。inspect 用 policy_id，选填的 poses_id 必须来自同一训练。不要用路径猜编号。
   - 每次 `team_report` 关联本次证据，说明差异、未解决项和 hand_back 的理由。
3. 主代理对含 `hand_back` 的回报逐条处置。接受时先检查权限和预算，用原回报编号作 `based_on` 发出真实新委派，再以 `studio_decide(project_id, report_id, decision="accept", reason=..., next_delegation_id=...)` 关联新委派。暂缓用 `defer` 写明欠缺与恢复条件。拒绝用 `reject` 写反证和替代方向。禁止将“接收”当成运行完成。未提供处置工具时，把同样的证据、决定及编号记进项目与回报，说明缺少结构化处置。
4. 拿到权重后让另一角色核对实际加载摘要、回放和验收范围。局部通过但首个阻塞未消失时保留候选，不宣称整段成功。根据复验选择是否重做、补数据或停止。没有新假设、无授权或预算不足时不重复提交。
5. 记下复用的 item_id、版本与摘要，正反结果分别写入证据。用 `studio_finish(project_id, conclusion, ...)` 汇报，training_run 与 inspection_run 仅引用本次匹配的真实运行。导出策略前由 audit 独立复核两个运行并给出 done 回报，evidence.runs 同时列这两个 run_id。不得为了导出而冒报完成。无法验证时不选策略，只传结论。缺测、失败或未执行的阶段逐项说明。

受控工作台的审核委派应在 team_report 的顶层给出 review_verdict，与 report 并列。accept_dynamics 仅认可本次局部仿真记录完整，不能直接放行三烛、放回或拉椅。accept_kinematics 仅适用于运动学结果，reject 为拒绝，insufficient 为缺证。仅写 done 不代表认可。主代理另需交回根委派。
