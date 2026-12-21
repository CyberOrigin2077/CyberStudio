---
name: sim2sim-diagnosis
description: 冻结策略跨仿真后端（Source=mjlab/MuJoCo Warp，Deploy=CPU MuJoCo）的诊断流程。用于“新权重 / 新任务 / 新手模型能不能直接部署、对哪些物理差异敏感”这类问题；首次在 Wuji Hand 2 方块翻转上验证（研究案例 case-s2s-wuji-reorient）。
---

# Sim2Sim 诊断流程（已在 case-s2s-wuji-reorient 上验证）

设计、指标与扰动定义以 `../docs/SIM2SIM_LAB.md` 为准；这里只写顺序、判据和你（researcher）能做什么。

## 你能做 / 不能做

- 能做：S02、S03、S04（Deploy 侧）、S05、网格、S07 规划；读任何已导入的产物包与研究案例。
- 优化研发线（不重训，改控制执行层）：登记候选控制器、Deploy 上与冻结基线 `wuji-reorient-v1` 逐回合配对、
  `cyber sim2sim probe` 在预算内黑盒探测 Hidden Target、`cyber sim2sim holdout-eval` 在封存留出集上做最终确认（每个候选一次）。
  具体命令见 `research/CLAUDE.md` 的“Sim2Sim 优化研发线”。
- **不能做**：直接运行 `seal`、`audit`、`s06`、`hidden-probe`、`holdout-eval` 子命令（它们读 `vault/` 里的封存参数，钩子会拒绝）。
  Hidden Target 只能经 `cyber sim2sim probe` 受预算地探测，独立验收只由平台 / auditor 运行。不要试图从结果反推封存参数。
- 产物包写到自己的会话目录（`--out sessions/<会话>/sim2sim_runs`），再用 `cyber sim2sim import <包>` 登记；不要写 `../var/`。
- 上游环境：`../third_party/dex_supermimic/checkout/.venv/bin/python`，加 `PYTHONPATH=../src`。

## 顺序与判据（每一步都要过了再往下）

1. **S02 推理一致性**：同一批真实观测上 PyTorch / ONNX Runtime / numpy 两两最大差应在 1e-5 以内（输出在 [−1,1]）。
   不过关先查归一化层（RunningNorm 与 EmpiricalNorm 公式不同）与导出入口。
2. **S03 运动学逐项核对**：把 Source 每一步的状态写进 Deploy 重算观测，各项最大差应在 float32 舍入量级（≤ 1e-5）。
   不过关说明观测构造、坐标系或模型不一致——**先修这个，后面的闭环对照都没有意义**。
3. **S03 分叉基线**：同初态、同控制序列下，Source 对 Deploy 的分叉时间要和“同一后端换设备”“float64 自身 1e-9 扰动”放在一起看。
   跨后端分叉不比换设备快，就不要把单条轨迹的差异当成后端语义差异。
4. **S04 闭环对照**：同一批初态与目标序列（复用 Source 包的 `goals.npz`），比较分布：配对差的 95% 区间跨 0 写“未检出差异”，
   不写“相同”；同时报两套指标（连续目标计数、独立回合成功率）。**不要用单个回合或单个种子下结论。**
5. **S05 / 网格**：单因素扫描每档至少 64 回合；标出训练随机化范围；改质量必须重算派生常数（已在 `deploy/model.py` 实现，
   自己写扰动时照做），并检查回合结束原因里有没有 `unstable`（数值发散）。
6. **S07**：按“训练范围内的表现损失”排序，输出探测计划。Hidden 黑盒探测已可用（闭环 / 开环执行器序列，`cyber sim2sim probe`）；
   多指系统辨识与候选模型验证尚未实现（P1）。
7. **改进候选**：先在 Deploy 名义条件上与基线配对（`--baseline wuji-reorient-v1`），再看扰动下（`sweep` / `grid --controller`），
   再用少量 Hidden 预算确认方向，最后才上留出集。参数与基线相同的候选应逐位复现基线（`trajectory_identical` = 回合数），
   不是的话先查实现。改善若只出现在单一条件或区间跨 0，写“未检出改善”。

## 写进研究案例的规矩

- 结果、发现、候选原因、建议实验四段分开；候选原因必须带状态：未验证 / 部分支持 / 有对照支持 / 被对照否定，
  只有做过对照实验才能离开“未验证”。
- 公开参考手、仿真证据、未完成能力要写明；没有的数据写“未运行 / 未评测”，不补数。
- 专家反馈用 `cyber sim2sim feedback <case_id> "内容" --author 名字` 追加（会生成新版本并同步研究记忆）。
