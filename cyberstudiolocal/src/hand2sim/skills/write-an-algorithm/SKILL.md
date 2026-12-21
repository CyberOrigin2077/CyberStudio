---
name: write-an-algorithm
description: 自己写一个算法接进来（例如新的重定向方法），和平台里已有的实现放在同一套评测下比
---

# 自己写一个算法

现有的实现不够好、或者想验证一个想法时，自己写一个。登记之后它和已有的实现可以互换，用同一套正式评测打分，
谁好谁坏由 `compare_runs` 说了算。代码放在你自己的目录里，随便改、随便调试。

## 两个文件

一个新的重定向方法，最少这样。`retarget.py`：

```python
import numpy as np
from hand2sim import human
from hand2sim.adapters.retarget import low_pass, run


def solve(hand, points, scale, cfg):
    """hand 是机器人手，points 是 (帧数, 21, 3) 的人手关键点（手腕坐标系，米），scale 是人手放大到机器人手的倍数，cfg 是参数。
    返回 (关节角 (帧数, 关节数)，求解失败的帧数)。"""
    target = scale * human.fingertips(points, hand.fingers)        # 每根手指的指尖该在哪 (帧数, 手指数, 3)
    lo, hi = hand.model.jnt_range.T                                # hand.model 是 MuJoCo 的模型
    q = np.repeat(((lo + hi) / 2)[None], len(points), axis=0)      # 换成你的方法
    # hand.fingertips(q)：关节角 → 指尖位置，和 target 同一个坐标系，可以直接比
    return low_pass(q, cfg["low_pass_alpha"]), 0


if __name__ == "__main__":
    run("my-method", solve)
```

同一个文件夹里的 `manifest.json`：

```json
{
 "schema_version": "AlgorithmManifest.v1",
 "version": "0.1.0",
 "entrypoint": "cmd:python retarget.py",
 "capability": "r2s/motion-retargeting",
 "runtime": {"env": "hand2sim"},
 "inputs": {"episode": "HumanEpisode", "robot": "RobotModel"},
 "outputs": {"reference": "RobotReference"},
 "stage": "retarget",
 "evidence_kind": "human",
 "code_paths": ["retarget.py"],
 "config": {
  "scaling": {"type": "number", "range": [0.4, 2.0], "default": 1.0, "stage": "retarget", "impact": ["reference"], "description": "相对两只手的长度之比"},
  "low_pass_alpha": {"type": "number", "range": [0.01, 1.0], "default": 0.2, "stage": "retarget", "impact": ["reference"], "description": "低通滤波，1 表示不滤波"}
 },
 "changelog": "一句话：这是什么方法",
 "known_limits": ["已知的不足"]
}
```

`config` 里要有 `scaling` 与 `low_pass_alpha`（前后处理要用），别的参数自己加，从 `cfg` 里取。名字与默认值照这样写，就能和已有的实现
单独比方法。执行环境 `hand2sim` 里有 MuJoCo、NumPy、SciPy、mink、dex-retargeting（带 PyTorch、Pinocchio、NLopt）、OpenCV；不联网，别的包没有。

## 登记与使用

1. `asset_register`：`kind` 写 `Algorithm`，`path` 写这个文件夹，`name` 起个名字。返回的 `ref`（形如 `research.<会话>.<名字>@0.1.0`）
   写进运行规格的 `op`。
2. 换实现做对照：`compare_runs` 声明 `retarget.op`。你自己加的参数不用另外声明。
3. **改了代码要升 `version` 再登记**，不然会被拒绝：同一个版本号只对应一份代码，以前的结果才对得上号。

## 调试

- 先在自己的目录里跑通再登记：执行环境的解释器与搜索路径在 `capability_describe` 的 `runtime` 里（`python`、`pythonpath`）。
  也可以直接登记了跑一次，出错时 `run_status` 的 `failure` 里有最后几行报错。
- 人手数据与机器人模型的内容，用 `artifact_describe` 找到产物，`artifact <产物> --export <目录>`（命令行）导出来看。
- 在 `split=dev` 上调，定下来再到 `split=test` 上比一次。别为了让分数好看去改评测。

## 比得公平

- **基线也要调。** 现有实现的默认参数不一定合适（例如 `low_pass_alpha` 默认 0.2，滞后很大）：先在 `dev` 上给它们挑好参数再比，
  不然赢的只是没调过的基线。几个指标互相牵制时（跟得准与抖动），看同样抖动下谁更准。
- **用到了后面的帧要说清楚。** 离线平滑、整段优化没有滞后，和逐帧的方法比占便宜，实时的场合也用不了。
