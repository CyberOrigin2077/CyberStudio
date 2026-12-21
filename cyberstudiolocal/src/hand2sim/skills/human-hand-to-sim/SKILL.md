---
name: human-hand-to-sim
description: 从一段人手录像到仿真里的灵巧手：估计手势、重定向、在 MuJoCo 里执行并评测；比较重定向的算法或参数，找出误差从哪里来
---

# 人手录像 → 仿真灵巧手

从真人的一段录像出发（R2S），得到机器人手的参考轨迹，放进物理仿真里执行并打分（S2S）。录像、估计出来的关键点与参考轨迹是真人数据（H）
与它的派生，没有执行过；评测是仿真执行（V）。

## 一条链，四项能力

| 节点 | 能力 | 做什么 | 现有的实现 | 大约多久 |
|---|---|---|---|---|
| `pose` | `r2s/hand-pose-estimation` | 录像 → 每帧 21 个手部关键点 | MediaPipe | 20 秒的录像 10 秒；之后走缓存 |
| `retarget` | `r2s/motion-retargeting` | 关键点 → 机器人手的关节参考 | dex-retargeting、mink，可以互换 | 几秒 |
| `eval` | `s2s/reference-tracking` | 在 MuJoCo 里执行参考，量误差与代价 | 平台的正式评测 | 1 秒 |
| `play` | `shared/visualization` | 录像与仿真并排的回放视频，给人看的 | 回放 | 几秒 |

算法 id、参数与取值范围以 `capability_search`、`capability_describe` 返回的为准，不要照着例子猜。

```json
{"schema_version": "RunSpec.v1", "title": "人手录像 → Allegro · dex-retargeting", "pipeline": "hand2sim",
 "nodes": [
   {"id": "pose", "op": "ext.hand2sim.mediapipe-hand", "inputs": {"video": "ref:r2s/clip/dex-retargeting-demo"}},
   {"id": "retarget", "op": "ext.hand2sim.dex-retargeting",
    "inputs": {"episode": "pose.episode", "robot": "ref:shared/robot/allegro-right"}, "config": {}},
   {"id": "eval", "op": "builtin.hand2sim.reference-tracking",
    "inputs": {"reference": "retarget.reference", "episode": "pose.episode", "robot": "ref:shared/robot/allegro-right"},
    "config": {"split": "dev"}}]}
```

- 素材用命名引用：`ref:r2s/clip/dex-retargeting-demo` 是一段公开录像（一只右手，20.7 秒），`ref:shared/robot/allegro-right` 是 Allegro 右手。
  现在登记了哪些录像、哪些机器人手，看 `capability_describe` 里 `video`、`robot` 的 `available`。
- 用户自己的录像用 `asset_register`（`kind` 写 `HumanVideo`）登记；换一只平台里没有的机器人手，看技能 `add-robot-hand`。
- 默认取录像里的右手；要取左手，`pose` 节点的 `config` 写 `{"hand": "left"}`。两只手都要，就跑两次。机器人与人手不是同一侧的，会自动左右镜像。
- 换算法改 `retarget` 的 `op`，换参数改它的 `config`，换手改 `retarget` 与 `eval` 的 `robot`。两个算法共有的参数同名、默认值相同，
  `scaling` 是相对两只手的长度之比的，换哪只手都是同一个意思。
- 回放另开一次运行，输入用评测那次的产物编号（`run_status` 里有）：`video`、`episode`、`robot`、`rollout`，要并排第二个再加 `other`；
  两段是不同的手时，`other` 那只的模型写在 `other_robot`。做好之后用 `artifact_describe` 看视频产物，把其中的 `file`（本机上能直接打开的文件）告诉用户。

## 看哪些数

| 指标 | 意思 |
|---|---|
| `control.tip_error_mm_mean` | **主要看它。** 仿真里机器人的指尖离人手的指尖多远，已按两只手的长度比折算成人手的尺度；只算共有的四指，不同的手可以直接比 |
| `control.thumb_error_mm_mean` 等 | 每根手指各自的误差（`thumb`、`index`、`middle`、`ring`，五指的手还有 `little`）。先看误差主要出在哪根手指上 |
| `control.curl_error_deg_mean` | 食指、中指、无名指弯曲的程度差多少度。指尖到了位、手指的样子不一定像，两个都要看 |
| `control.reference_error_mm_mean` | 同一个误差，但机器人手照参考摆好，不经过物理。与上一项的差，是执行时没跟上的部分 |
| `control.pinch_error_mm_mean` | 人手捏合的时候，机器人拇指与那根手指的间距平均比人手多出多少，折算成人手的尺度；0 是捏上了。捏合了几次看 `control.n_pinches`，没有捏合就没有这个数 |
| `control.jitter_mean`、`control.self_collision_rate` | 代价：参考有多抖（关节角加速度）、执行时手指互相碰到的时间占比 |
| `control.cable_tension_n_mean`、`control.cable_slack_rate` | 绳驱的手才有：每秒里拉得最紧的那股绳多少牛；有多少时间绳是松的 |
| `retarget.out_of_reach_rate` | 有多少指尖目标落在这只手够不到的地方 |
| `retarget.target_gap_mm` | 离它自己的目标多远。目标随参数变，不同参数之间不可比 |

## 怎么做研究

1. **先摸底**：用默认参数跑一次，把主要误差拆开看（重定向的、执行的），再决定查哪里。
2. **一次只改一处**，用 `compare_runs` 比，声明改了什么：换算法写 `retarget.op`，换参数写 `retarget.config.<名字>`。
   没有声明的差异会让对照作废，这时不要改说法，改实验。
3. **先登记假设再做对照**：`memory_add` 的 `claim` 写明哪个指标、该升还是该降。结论用 `comparison_id` 作依据；
   95% 区间没有整个落在一侧，就是证据不足，如实写 inconclusive。换手写 `retarget.inputs.robot`、`eval.inputs.robot`。
4. **调参用 `split=dev`，下结论用 `split=test`**：前者是录像的前一半，后者是后一半。两次运行的 `split` 要相同才能比。
5. **说清代价**：误差降了，抖动、碰撞变了多少，一起报。
6. **比的双方都要调过参数**：各自在 `dev` 上挑好再到 `test` 上比。默认参数不代表一个方法的水平，`low_pass_alpha` 默认 0.2 就滞后很大。

## 别过度解读

- 一段录像、一个人、一只手。各片来自同一段录像，互相不独立：区间不能推广到别的录像。
- 只有几次的事，只就这几次说：那段公开录像里只有三次捏合，全在后一半，前一半没得调。`compare_runs` 会标成 `descriptive`。
  可以说“这三次里它都更近”，不说“它捏合更好”；要说后者，请用户录一段捏合多的。
- 误差小了不等于做到了。下结论之前看一眼数的大小：捏合的间距还多出二三十毫米，就是没捏上，照实说。
- 人手的关键点是模型估计的，没有真值。误差说的是“像不像估计出来的人手”，不是“估计得准不准”。同一段录像左右翻转之后再估计一遍，指尖
  就差 10 毫米左右（中位）：同一份估计上可以比高低，几毫米的误差本身别当真。
- 执行器（绳驱的手，还有绳）的参数用模型自带的，没有按真手辨识过；没有物体，不说明能不能抓。这些结果都不代表真机。
- 成功率的门槛是草拟的，没有依据，不要拿它下结论。
