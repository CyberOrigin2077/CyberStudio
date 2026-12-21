---
name: open-research
version: 2.0.0
description: 从原始示范、标注、运动学参考和同事经验出发，按证据选方法完成全任务；服务器算力经 ./remote 使用，每次尝试有记录，正式验收标准冻结。
---

## 从问题决定实验

先读 studio_status，用 memory_search 查本任务经验并按 item_id 读全文。区分同事的历史观察、本次运动学检查、仿真试验和独立证据。经验卡写的做法可以借鉴，自己实现时在记录里标 control_source=colleague-method；不导入同事的存档答案（存档控制序列、调好的参数文件、权重）。

方法不限：神经网络强化学习、无梯度策略搜索、反馈控制器、轨迹优化或组合，按首次失败发生在哪个阶段、哪种手段最可能修好来选，证据变了就换。如实标注每次尝试的方法类别。

## 算力与工具

- 本机只做单次轻量检查，用 ./research 运行 Python。训练、搜索、批量或并行仿真用 ./remote 放到用户选的服务器，并行度、核数和卡数自己定；显卡只分到空闲的。用法见工作区 RESEARCH.md（native-research）。
- studio_lab 的 catalog 给出平台接口、信号和默认值。sample(frame) 查人类输入，geometry(frame,config) 检查关节或修改参考，scan 一次检查整段。参考改动是针对原始输入的一组窗口，后续实验须明确沿用修改。物体在几何检查中处于任务初态。触觉是人类示范的先验，不能当作策略的实时受力。
- program(name,code,reason) 用多行数值赋值编写可组合的公式工具，test(tool_id,signals) 用自定数值测试（只是公式测试）。tool_id 可传给训练用作 features 或 reward 的键，也可直接传 config.program。完整的 Python 工具、控制器和测试用宿主原生编辑与命令行编写。
- 平台作业：baseline 用关节参考驱动真实物理做诊断（零策略动作）；train 是平台内置的单环境 PPO / A2C 训练，必填 steps；probe 供开发比较；verify 是正式验收。模拟 1 ms，控制 20 ms，每个回合从任务起点开始，跌倒终止并保留有效前缀。续训和分支仅限本项目：resume 重载网络和优化器，fork 只继承形状兼容的网络。这些作业和 ./remote 运行一样计入授权的服务器时间。

## 记录与独立检验

- 每次尝试都要有记录：./research、./remote run、平台作业自动记；结果、漏斗和曲线用 ./remote report 或 studio.record 补上。
- 团队：主代理按分工 team_delegate 并实际调度子代理，不能创建子代理时记录兼任。baseline 通常给 physics-diag，训练或搜索给 cyber-mimic，probe 和 verify 给 physics-eval。每个委派做多少次实验由执行者按证据决定；提交平台作业传 delegation_id 和 reason。完成后 team_report 交回证据编号并说明下一步。
- 正式验收：verify 复验冻结的方案，可以是训练出的网络，也可以是冻结的控制器与参数；独立重载，按留出条件检查，不能用留出结果调参。审核检查真实的方法与更新、任务达成情况和缺测项。任何必要条件失败都要明确记录；不到达、跌倒、载荷未知、未复验都不算通过。
