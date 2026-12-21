---
name: wuji-reorient-train-export-eval
description: Wuji Hand 2 方块翻转：训练策略、导出成部署格式、在固定协议上评测并与冻结基线比较
---

# Wuji Hand 2 方块翻转：训练 → 导出 → 评测

这条流程是用来验证平台的内容。被试是公开参考手 Wuji Hand 2，不是 CyberHand；全部结果的证据类型是仿真。

## 用到的三项能力

| 能力 | 做什么 | 在哪里跑 | 大约多久 |
|---|---|---|---|
| `s2s/policy-training` | 用上游 Dex-SuperMimic 训练策略，交出最终检查点 | 带显卡的主机 | 30 次迭代约 3 分钟；8000 次迭代（上游发布权重的长度）约 3 到 6 小时 |
| `s2s/policy-export` | 检查点 → ONNX 策略包 | 本机 | 十秒以内 |
| `s2s/policy-evaluation` | 在 64 个固定的初态与目标序列上闭环评测 | 本机 | 约 20 秒 |

具体的算法 id、配置项和取值范围以 `capability_describe` 返回的为准，不要照抄这里的例子去猜参数。

## 写成一份运行规格

三个节点靠产物相连：检查点交给导出，导出包交给评测。评测的协议输入用命名引用 `ref:s2s/protocol/wuji-reorient-v1`
（冻结基线登记的那份初态、目标序列与编译模型）。

```json
{"schema_version": "RunSpec.v1", "title": "训练→导出→评测", "seed": 42,
 "nodes": [
   {"id": "train", "op": "ext.dex-supermimic.train",
    "config": {"upstream_task": "hand2-reorient", "seed": 42, "max_iterations": 8000, "save_interval": 1000}},
   {"id": "export", "op": "ext.dex-supermimic.export", "inputs": {"checkpoint": "train.checkpoint"}},
   {"id": "eval", "op": "builtin.sim2sim.reorient-deploy-eval",
    "inputs": {"source": "ref:s2s/protocol/wuji-reorient-v1", "policy": "export.bundle"},
    "config": {"baseline": "wuji-reorient-v1"}}]}
```

只评一个已有的检查点：去掉 `train` 节点，把导出的输入写成 `artifact:<检查点产物的 id>`（用 `artifact_search` 按类型
`PolicyCheckpoint` 找）。只评冻结基线自己的策略：只留 `eval` 节点，`policy` 写 `ref:s2s/policy/wuji-reorient-v1`。

## 要注意的

- 训练是长作业。提交后确认它起来了（`run_wait` 等几十秒，看到主机与显卡、有进度消息）就可以结束这一轮，
  把运行编号告诉用户；之后用 `run_status` 查。不要为了等结果一直占着。
- 上游默认开头的 500 次迭代只训练世界模型（配置项 `wm_only_iters`），策略网络从第 501 次才开始更新。所以总迭代数不超过 500 的训练，策略根本没有训练过，评出来目标数是 0；这说明链路通了，不说明策略好坏，也不是“还没收敛”。
  想在短训练里看到策略被更新，要把 `wm_only_iters` 设得比总迭代数小。
- 评测结果看三个数，不要只看一个：连续目标数（`control.goals_mean`）、掉落率（`control.drop_rate`）、
  每分钟目标数（`control.goals_per_min_mean`）。冻结基线（公开权重）的参考值是 13.97、0.53、18.7。
- `config.baseline` 只能在名义条件下用（没有扰动、没有延迟），评测会顺带给出与基线逐回合比对的结果。
  要比较两个策略或两个控制器，各评一次，再用 `compare_runs`，声明的干预写成 `eval.inputs.policy` 或 `eval.inputs.controller`。
- 训练在显卡上不是逐位确定的：同样的配置和种子，两次训练出的检查点不完全相同。单次训练的差别不要解读成改动的效果。
- 不改评测的协议输入、回合数和成功口径来让结果变好。
