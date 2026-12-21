---
version: 0.4.0
name: physical-diagnosis
description: 用平台的物理过程诊断能力（s2s/physical-diagnosis）复算误差、接触、事件顺序，找最早的失败事件；比较两个版本；松手后看稳不稳；缺受力时如实报未知
---

# 物理过程诊断

有动力学委派时先读 `dynamics-research`。用 `studio_dynamics` 的 baseline 或委派中已有的物理回放，区分承托先断、滑轴力不足、轨迹通道被挡。按受力来源和物理时间报告。拉椅另查左右指定区域、非手冲量、脚滑、朝向、松手漂移。只看到几何接触时，不判断承重或谁在推动。

五项检查都是确定的程序（`ext.physdiag.*`），在本机 CPU 上几秒内算完。先算再判断，不要凭视频或曲线猜。

| 检查 | 输入 | 回答什么 |
|---|---|---|
| `ext.physdiag.tracking-error` | 一条策略回放（ManipulationReplay） | 物体位置、姿态、关键点误差逐帧复算（与回放里记录的对得上才可信）；误差第一次越过 10/25/50 mm 在哪一刻、哪一段；参考里有没有“物体在动、却没有手碰着”的时段 |
| `ext.physdiag.event-check` | 回放，或样例包 + 任务（运动学参考） | 按事件规格判：哪些事件发生了、顺序对不对、有没有禁止项或风险信号（例如只碰护圈、腿触椅）、最早的失败事件、是哪两块东西碰上了；任务需要的关节在不在 |
| `ext.physdiag.replay-compare` | 两条回放 | 训练配置是不是只差参考文件；参考差在哪几段；训练轮次与结果的关系（多练有没有用） |
| `ext.physdiag.settle-check` | 样例包 + 任务，或回放 | 机器人挪开后物体放几秒稳不稳（移了多少、转了多少） |
| `ext.physdiag.spec-selftest` | 同 event-check | 事件规格的负例自检：造几个“机制错了、结果看着对”的轨迹，必须都被判出来。改了规格先跑它 |

平台带的事件规格（`config.preset`）：`f501-apollo/01_ignite`、`f501-apollo/02_chair`（新 F501，Apollo + CyberHand，运动学参考）；
`f501-cyberdex/igniter`、`f501-cyberdex/box`（旧 F501，CyberDex 双手，策略回放）。规格不对题时自己写（`config.spec`，技能 `human-correction-to-check`）。

```json
{"schema_version": "RunSpec.v1", "title": "点火：事件检查",
 "nodes": [{"id": "check", "op": "ext.physdiag.event-check",
            "inputs": {"package": "ref:s2s/scene-package/f501-apollo", "task": "ref:s2s/task/f501-01-ignite"},
            "config": {"preset": "f501-apollo/01_ignite"}}]}
```

引用名以 `capability_describe` 里各输入的 `available` 为准。结果在产物 `report`（PhysDiagnosis.v1）里：用 `artifact_describe` 读，
大的报告先看运行级指标（`diag.*`）与 `earliest_failure`。

## 怎么读

- **earliest_failure** 是候选里帧号最小的一个：禁止的行为、顺序错、必要事件没发生；`structure` 类（任务需要的关节缺失）排在最前。
- 事件的状态：`occurred` 发生了；`missing` 没发生；`unknown` 输入里没有要的信息（运动学参考没有受力，“承重”“点亮”只能是未知）；
  `not_checked` 它的前置事件没发生。未知就报未知，**不要拿几何接触顶替受力**。
- `touching` 写着是哪两块东西碰上了（例如 `l_knee_fe_link–chair0`）：区分是脚碰到椅子腿，还是大腿顶着椅面。
- 运动学参考上的发现说的是**参考本身**（候选动作在几何上对不对），不是策略能不能做到；策略回放上的发现说的是那一条回放（单种子、标称起点）。
- 回放的误差对着它自己那一版参考算：不同版本不能直接比谁更像人，只能比谁跟上了自己的参考。

## 常见的判断

- 误差在很短的时间里从几毫米涨到中止线，同时姿态误差很大：先比较物体与掌的相对姿态、局部触点、支撑和测量时钟，排除跟踪与标定问题。
- 参考要求某根手指接触，回放里它几乎不受力：核对力的采样、接触面、区域与执行器饱和。参考有可重复的冲突再交给参考角色。
- 两个版本配置只差参考、少练的反而好：只可报告差异。先比参考内容及同一版本早晚检查点，再做仅改一个因素的配对复测。
- 结构检查不过（例如扳机没有关节）：任务在这个场景里根本没被建模，先改场景，任何训练都没用。

- `order.ok` 只说明已测事件未检出逆序。逐项核对必需项是否发生、是否持续、是否有可测输入。缺测和未到达单列，分母为零时停止对该段下结论。
- 在运动学辅助项目中，受托者可用 `studio_step` 的 diagnose。区分原帧、片段索引、接触子步与控制时钟，记录轨迹版本和判据版本。
