---
name: add-robot-hand
description: 把一只新的机器人手加进来（Robot Zoo），左手右手、绳驱的都行：准备厂家的 MJCF 与一份简短的说明，登记成 RobotModel，之后同一段人手数据、同样的重定向与评测都能换成它
---

# 加一只机器人手

登记之后，它和已有的手（例如 `shared/robot/allegro-right`）可以互换：人手数据、重定向算法、仿真执行、评测、回放都不用改，
只换运行规格里的 `robot`。

## 要准备的

1. 厂家给的 MJCF 和它用到的网格，留在原来的地方就行，不用改。只有 URDF 的，先用 MuJoCo 转成 MJCF，再补上驱动器。
2. 一份说明 `robot.json`，自己写，放在你能写的地方：

```json
{
 "title": "某某灵巧手 右手",
 "mjcf": "/绝对路径/right.xml",
 "wrist": {"body": "palm"},
 "fingers": {
  "thumb":  {"tip": "thumb_tip",  "knuckles": ["thumb_proximal", "thumb_middle", "thumb_distal"]},
  "index":  {"tip": "index_tip",  "knuckles": ["index_proximal", "index_middle", "index_distal"]},
  "middle": {"tip": "middle_tip", "knuckles": ["middle_proximal", "middle_middle", "middle_distal"]}
 },
 "source": "从哪来：仓库地址与提交，或者谁给的",
 "license": "许可；不知道就写“不清楚”"
}
```

| 项 | 写什么 |
|---|---|
| `hand` | 左手写 `"left"`；不写就是右手 |
| `mjcf` | 相对 `robot.json`，或者绝对路径 |
| `wrist.body` | 手掌那个刚体，在手腕关节的下面：写成前臂，手腕就固定不住了。可选 `offset`（手腕在这个刚体里的位置，米）、`quat`（手腕坐标系的朝向，w x y z） |
| `fingers` | 键只能是 `thumb`、`index`、`middle`、`ring`、`little`；至少前三根，有几根写几根 |
| `tip` | 指尖的 site 的名字；没有 site 就写 `{"body": "…", "offset": [x, y, z]}`，取指腹最前端 |
| `knuckles` | 从指根到末节的三个刚体，弯曲的三个关节各在其中一个上 |

手腕坐标系的朝向不给就自己算：Z 指向中指根，Y 在掌面里偏食指一侧，X 垂直掌面（右手的朝手心外，左手的朝手背外）。手有多长、重定向要的
URDF 也都自己算。

## 登记

用工具 `asset_register`：`kind` 写 `RobotModel`，`path` 写 `robot.json`（或它所在的文件夹），`name` 起个名字，例如 `wuji-hand2-2-right`。
返回的 `ref` 就是之后写在运行规格里的引用；同名再登记一次是新版本。

- **不合要求会说清楚缺什么**：名字写错时会列出模型里有哪些刚体、哪些 site，照着改。
- **看一眼 `picture`**：手心朝镜头、手指朝上才对，右手的拇指在右边、左手的在左边，小球要落在指尖上。不对就是 `wrist` 或 `tip` 写错了。
- `notes` 是能用但要留意的事，例如手指伸直时部件就互相穿进去，评测里的自碰撞会一直不为零。

## 模型要满足的

- 手腕以下的关节都是有限位的转动关节，都有名字，各有正好一个位置驱动器（`<position joint=… kp=…>`）。增益用厂家给的、或辨识过的；
  自己估的要说清楚是估的。
- 手腕以上的关节（手腕、手臂、freejoint）不用管：登记时自动固定在零位，不算进手里。

## 绳驱的手

先照上面登记，驱动器照样是位置驱动器。要把绳算进仿真，在 `robot.json` 里加一项 `"tendons": "tendons.json"`，旁边放一份绳的参数：

```json
{
 "source": "参数从哪来：实机标定的，还是通用值",
 "all": {"pulley": 0.006, "stiffness": 30000, "damping": 30, "pretension": 20, "max_tension": 130, "efficiency": 0.8},
 "joints": {"index_mcp": {}, "index_pip": {"pulley": 0.005}, "index_dip": {"passes": {"index_mcp": 0.002}}}
}
```

`joints` 列出由绳带动的关节（没列的还用位置驱动器），`all` 是每个关节都一样的参数，关节自己写的优先。每个关节当作一圈对拉的绳：两股都
只能拉、不能推，电机按目标角度收放绳，不看关节真的转到了哪里。

| 参数 | 意思 | 实机上怎么得到 |
|---|---|---|
| `pulley` | 关节滑轮的半径，米 | 量到绳的中心 |
| `stiffness` | 一股绳（电机到关节）的刚度，牛/米 | 锁住电机，给关节加已知的力矩，看转了多少：力矩 ÷ 角度 = 2 × 刚度 × 半径² |
| `damping` | 一股绳的阻尼，牛·秒/米 | 一般量不到；取刚度的千分之一 |
| `pretension` | 预紧，牛 | 装配时的张力 |
| `max_tension` | 一股绳最大的拉力，牛 | 电机最大的力矩 ÷ 线轮半径 |
| `efficiency` | 绳路传力的效率，0 到 1 | 电机那头拉 10 牛，关节这头用拉力计量到几牛就是零点几 |
| `passes` | 沿路绕过哪些关节、那里的力臂（米）。不写就当互不影响 | 看绳路。把这个关节往正方向拉的那股绳，也把沿路的关节往正方向拉，力臂就写正的，反过来写负的 |

上面的数是通用值，没有标定过就照实写在 `source` 里，评测报告会带上它。换了参数再登记一次，就是新版本。没有标定之前，结果只说明结构通不通：
刚度、摩擦、`passes` 换一组，误差能差一倍。

## 之后怎么用

- 把 `retarget` 与 `eval` 两个节点的 `robot` 换成新的引用，其余照旧（见技能 `human-hand-to-sim`）。
- 比两只手：分别跑，用 `compare_runs`，声明 `retarget.inputs.robot` 与 `eval.inputs.robot`。误差已按手的长度折算，只算共有的四指，
  可以直接比。参数最好各自在 `split=dev` 上调好再比，不然比的是“这组参数更适合谁”。
- 并排回放：`other` 换成另一只手的 `rollout`，它的模型写在 `other_robot`。
- 录像里是右手、机器人是左手（或反过来）也行，会自动左右镜像，不用另录。
