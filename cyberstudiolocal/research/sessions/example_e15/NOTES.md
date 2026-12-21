# 研究笔记 · example_e15（示例）

- 研究问题：在单指 finger-v1、隐藏目标 `hidden/finger-h1` 上，主动探测（D-optimal）是否在同等探测预算下得到更准的 Source？
- 假设（可证伪）：预算 3 次时，dopt 组留出 RMSE 低于 fixed 组。
- 唯一干预：`fit.config.strategy`（fixed ↔ dopt）
- 固定条件：同一份共享留出观测（artifact 固定）、同一 Twin 基线、同目标、同预算；种子 0/1/2。
- 预算：每组每种子 hidden_probes = 3

## 结果（施工阶段的 demo 运行，见 `cyber experiment list`）
- 已观察：两组都把留出 RMSE 降到约 0.003 rad（≈ 传感器噪声 0.003 rad），差值在噪声内 —— **有效的零增益**。
- 解读（待验证假设）：3 次探测已足以辨识默认白名单；主动选择的优势若存在，应出现在更低预算（1–2 次）
  或白名单更大（加入 `mass_scale`，此时存在整体力/惯量缩放的弱方向）时。

## 低预算追加实验（2026-12-06，会话 e15-lowbudget，规格 `e15_budget1.json`）
- `exp-20261206-055033-5ed761`：1 次探测预算，3/3 有效配对。
  - fixed（`step-mcp-s` 单通道阶跃）：留出 RMSE 0.0191 / 0.0034 / 0.0140 rad（种子间波动大，PIP 相关参数欠定）
  - active（D-optimal）：0.0031 / 0.0031 / 0.0031 rad（三个种子都到噪声水平）
  - 均值差 −0.0091 rad，3/3 同号。研究记忆 `mem-20261206-055114-49c92e` 已按实验证据标记 supported。
- 结论边界：单指仿真、单个隐藏目标、3 个种子、未做显著性检验；不外推到 CyberHand。

## 下一步
1. 预算 2 次；换隐藏目标（`hidden/finger-h1-perturbed`）检验结论是否稳定。
2. 加入第三组 `research.example_e15.random_probe_fit`（本目录候选算法）作为随机基线：
   `cyber registry register sessions/example_e15/manifest.json`（需 CYBER_SESSION=example_e15）。
3. 把结论写入研究记忆；只有 `valid_pairs>0` 的实验可以把假设标记为 supported/refuted。

## 复跑（修复后的代码，2026-12-06 下午）
- 先预注册主张：`--claim model.holdout_rmse_rad:decrease` → `mem-20261206-065930-635c4c`
- `exp-20261206-065930-b677e6`：固定 0.0065/0.0054/0.0166 vs 主动 0.0031/0.0031/0.0031 rad，3/3 有效配对全部同向 → 门槛通过，supported。
- 旧条目 `mem-20261206-055114-49c92e`（旧门槛下标记）已标 superseded。
