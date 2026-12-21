---
name: native-research
version: 2.1.0
description: 在可编辑的工作区里用原生 Python、编辑器和调试器研究全身任务；本机做轻量检查，训练与批量仿真经 ./remote 放到用户选的服务器；每次尝试都有记录，正式验收标准冻结。
---

## 目标与做法

目标是在物理仿真里完成任务并通过正式验收。方法由你按证据选：神经网络强化学习、无梯度策略搜索（ARS、CEM 等）、反馈控制器、轨迹优化，或者组合。平台给一条推荐路线（见下），但不强制路线、轮数和并行度，只要求三件事：别把用户的电脑拖垮；共享服务器上只用空闲的卡；每次尝试都记下来，正式验收用冻结的标准。

原生工具由宿主提供。可以自由写代码、引入算法、写测试、定位异常；需要额外依赖可以在工作区或服务器上自建环境。任务初态、正式判据与授权由平台保管。

## 工作区里有什么

- task.json：任务。inputs/：本次场景、示范与标注、参考动作和左目原片；有 DATA.md 时先读它（坐标系、字段、单位），KIT.md 写明素材字段、证据类型和没带的文件。source.npz 里有同事的运动学种子 robot_seed 时（F501.Demonstration.v2），它的首帧与任务起始关键帧一致，是默认参考；raw_ik 是首轮 IK，作备选。两者都是运动学参考，不是物理结果。
- studio.py、lab_*.py：平台给的起点，可以直接改。studio_lab(action="catalog") 列出平台接口。
- results/ 与 ledger.json：平台作业（studio_lab）的产物和索引。remote-runs/<名字>/：./remote 运行拉回来的目录。notes/：你的阶段结论与下一步假设，便于接续。

## 在哪里算

- 本机只做单次轻量检查：读数据、短仿真、画图、单元测试。用 `./research 脚本.py` 运行（等同 `python -B`，同一解释器，含 MuJoCo、NumPy、SciPy）。启动器监管整个进程树，计算进程占内存过多会被终止并写进 guard.jsonl；不要在本机开进程池或批量仿真。
- 训练、搜索、批量或并行仿真放到用户选的服务器，用 `./remote`：
  - `./remote push`：把工作区增量同步上去（inputs 链接到服务器上已同步的素材，大文件和本地设置不传）。`./remote push-media` 上传本任务的 ego 视频。
  - `./remote run [--name N] [--gpus none|auto|auto:N|0,1] [--hours H] --method 类别 --reason 目的 -- 命令`：在服务器后台启动，自动先 push。命令在这次运行自己的目录里执行，工作区文件都链接在那里，写出的文件只属于这次运行；环境变量 STUDIO_RUN_OUT 指向它的 out/。核数、进程数和卡数由你定；`--gpus auto` 只分到空闲的卡（没有进程、几乎不占显存），并且不会和本平台其他运行抢同一张。多进程时把 OMP/OPENBLAS 线程数设小，避免超额订阅。
  - `./remote status`、`./remote logs 名字`、`./remote pull 名字 [--max-mb N]`、`./remote stop 名字`：查看、看日志、取回、停止。运行结束后小于 50 MB 的文件自动拉回 remote-runs/<名字>/。
  - 每次运行的墙钟计入用户授权的服务器时间（平台作业也算）；`./remote status` 显示余量。不够时 run 会拒绝，请用户在终端延长。
  - 启动后可以结束本轮，终端会在运行结束时唤醒你；`--wake none` 的运行不会唤醒。

## 推荐路线与同事的经验

- 平台有一条两位同事走通的推荐路线（S1–S8，先修参考、再做成一次、再提高鲁棒性、最后训练策略），全文在开场说明里，也可以用 `studio_lab(action='route')` 随时查整条路线、进度、失败属于哪一层和已经定下来的事。它是推荐，不强制，方法仍由你定。
- 记步骤：`./research --step S3 --segment 推 --phenomenon "一句话" …`，`./remote run` 同样有这三个参数；脚本里用 `studio.record(step='S3', segment='推', phenomenon='…')`。不写也能运行，只是看板上看不出走到哪一步。
- 复看：每一步做完用 `studio.review(step, checks=[…], images=[…], note=…, segment=…)` 对照这一步的出口检查逐条记通过与否。
- 查经验：`studio_lab(action='experience', step='S3', segment='推', query='几个关键词')`，按编号取全文用 `row_id`。
- 记回新现象：遇到同事没记过的情况，用 `studio_lab(action='experience_add', row={…})` 照同样的格式记回来。

## 记录

- `./research` 和 `./remote run` 各自自动记一条尝试：命令、脚本摘要、起止、退出码、耗时与资源。用 `--method` 标注方法类别（rl-neural / policy-search / feedback-controller / trajectory-optimization / kinematic / analysis / other），`--reason` 写这次要验证什么；照同事文档里的方法自己实现的加 `--source colleague-method`。
- 结果用 `./remote report 名字 result.json` 附上：可以是任意指标对象（作为 result），也可以写 `{"result": {...,"funnel": [{"name": ..., "state": "pass|fail|not_reached|unknown"}]}, "curves": [{"kind": "training|search|episode", "path": "..."}], "method_detail": "..."}`。曲线文件要先拉回本机。
- 脚本里也可以 `from studio import record` 直接记录；在服务器上记的会随运行拉回并并入。`studio.search(rollout, init, ...)` 做 ARS / CEM 无梯度搜索并自己记一条 policy-search，曲线是 out 下的 search.jsonl。
- 不导入同事的存档答案（存档控制序列、调好的参数文件、权重）、旧运行或现成策略。不改验收条件，不用回放冒充控制。

## 可组合工具

```python
from studio import environment, rollout, summary, gait, inspect, record, search
e = environment(config)  # 普通配置字典或 JSON 文件路径
report, rows = rollout(e, seconds=2.5, out="out/debug.npz")
print(report, summary(rows))
# e.m / e.d 是 MuJoCo 对象，e.q 是本任务参考，e.s 是实测信号
# e.support.steps 是当次规划的落脚点。对候选做局部搜索
# gait.variations(steps, center=失败步号减一, number=候选数, span=邻域半径)
# inspect("results/作业编号/replay.npz") 返回位姿和信号字典
```

开发阶段可以只跑短前缀定位失败，但短测不计为完整复验。接续后段时使用真实积分后的状态。正式验收保留原场景、完整动作、终止条件和独立扰动。需要时自己写控制器、规划器或学习程序，工具只提供起点。

## 行走与支撑

1. 用 memory_search 的 tags=["locomotion"] 查询站立、换重、局部搜索和交接经验。预检横向滑动、步态相位与双足承重。studio_lab 的 scan 一次检查整段，sample 返回人体信号。仿真用的是场景任务 keyframe，静态 IK 预检中的穿透不等于物理起点接触。
2. 可选 config.gait。mode=stand 时不迈步。mode=walk 可按当前参考生成足迹，或给 steps 指定列表，每步包含 foot（L 或 R）、x、y、yaw（世界系米和弧度），可分别给 shift、swing、lift 和 z。用 until_frame 指定重新分配时间的示范前缀终点。count、lead、width、smooth 控制自动生成。生成的步点未验证避障。world 轴、鞋底原点和地面高度通过现场 FK 确认。
3. 规划器以换重、摆腿、落地、双支撑站定的时间表生成压力中心和质心预览，利用实际全身动力学、双足雅可比、质量矩阵和偏置力解出支撑反馈。解出的力是控制意图，实际受力要读 left_fz/right_fz 和分侧冲量。力分配为带浮基等式的加权最小二乘，未硬性保证摩擦锥。实际接触仍由原场景求解。
4. 控制周期 20 ms，支撑反馈默认 4 ms，物理积分 1 ms。调整 height、waist、turn_bias、foot_kp、com_kp 等时核对稳定和路径两项。handoff=blend 在 transition 秒内接回关节参考，hold 维持站立支撑，手臂继续执行。action_gains 可逐执行器调节幅度，不改变正式判据。不要用原地站立代替到达。按 ref_frame、step_number 和有效前缀比较，重定时后秒数不能直接当作动作进展。
5. 先诊断有效前缀，再决定换重、改步点、分解转向、调整承托或其它干预。检查上一步真实末态和下一步实际入口。配置候选可以保存为根目录的 JSON，通过 config_file 提交，避免把脚本和轨迹反复放入上下文。

## 自编控制器与正式验收

把要随平台作业提交的控制器放在 experiments/：config.python_controller 填文件名，如 feedback.py；它读取的参数或配置文件（.json、.npz 等）放在同一目录。入口是 control(ctx)，可定义 reset() 清理跨回合状态。ctx 含 qpos、qvel、signals、target、action、names、time。返回执行器名到弧度偏移的字典或按 names 排列的数值数组。未指定的执行器保持原命令。

先用 environment 和 rollout 在本地调试，批量评估和搜索放到 ./remote。正式验收用 studio_lab 的 verify：可以复验训练出的网络，也可以复验冻结的控制器与参数；平台按提交时的快照重载，之后编辑文件不会改变已提交的方案。验收标准冻结，不能用留出结果调参。
