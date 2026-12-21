# RS-3 的真实实现调研（E-1）

> 日期：2026-12-10 · 状态：调研记录，**不选定任何实现**；没有下载或运行任何实现、权重、数据集。
>
> 事实来自公开网页（官方仓库的说明、许可与源码，官方文档，论文，数据集主页），方括号里的编号对应文末的来源。平台自身的情况来自本仓库，写明路径。没有核对过的写“没核对”。
> 由调研子代理读公开网页写成；施工会话抽查过：wuji-retargeting 的归档日期与许可、MANO 的许可、dex-retargeting 的版本与 Python 要求、EgoHand 的许可与系统要求，都与原网页一致，其余没有逐条复核。

## 结论

- **两项能力都找得到两个来源不同的真实实现，但都还没有在我们的机器上跑过。**
- **换运动重定向，障碍较少。** dex-retargeting 与 Wuji 官方的重定向都是 MIT 许可，按依赖看只用 CPU，输入都是 21 个手部关键点。要留意：Wuji 官方的仓库自述基于 DexRetargeting 算法，两者不算完全独立；它在 2026-08-31 归档，接替它的 SDK 只在 Linux 上提供重定向。要更独立，可以换成 mink、PyRoki 或 TopoRetarget，但前两个要自己补一层，后一个必须有物体位姿。
- **换手部姿态估计，许可与硬件的障碍更大。** 常见的 HaMeR、WiLoR、HaWoR 都要用 MANO 手模型，MANO 只许非商用、不许转发。不用 MANO、许可又宽松的有两个：Google 的 MediaPipe（Mac 能装），和 NVIDIA 今年 10 月发布的 EgoHand（官方只写了 Linux 加 NVIDIA 显卡）。
- **接口对得上。** dex-retargeting、wuji-retargeting、TopoRetarget 都用 MediaPipe 的 21 点，连定手腕坐标系的算法都一样，可以拿它做两层之间的共同约定。
- **平台这边基本够用。** `RobotReference.v1` 放得下 20 个关节角，执行端可以用平台已有的 Wuji Hand 2.2 模型，多数指标不需要物体。先限定“手腕固定、单手、缺帧先补上”，就不用改协议。
- **要你确认的**：用途算不算商用，用哪段人手数据，执行端用哪只手，怎样算“来源不同”，要不要先试跑（第 7.3 节）。

两种换法的差别：

| | 换运动重定向 | 换手部姿态估计 |
|---|---|---|
| 不动的部分 | 同一段关键点；仿真执行与评测 | 重定向；仿真执行与评测 |
| 真实视频 | 不需要，可以用公开的关键点数据 | 需要，涉及同意与隐私 |
| 显卡 | 不需要 | EgoHand 必须有；HaMeR 等的说明也以显卡为例 |
| 主要障碍 | 两个实现都要能驱动同一只手 | MANO 的许可，或 EgoHand 的显卡要求 |

## 1. 手部姿态估计

输入单目彩色视频，输出手的关键点或手模型参数。

| 实现（来源） | 许可：代码 / 权重 | 要 MANO | 每只手的输出 | 运行环境 |
|---|---|---|---|---|
| MediaPipe（Google） | Apache-2.0 / Apache-2.0 [2][3] | 否 | 21 点：图像坐标，以及以米为单位的坐标 | CPU；Mac（Apple 芯片）、Linux、Windows；Python 3.9–3.14 [1] |
| EgoHand（NVIDIA） | OpenMDW-1.1 / OpenMDW-1.1 [4][5] | 否 | 25 点、网格、手腕在相机坐标系里的位置（米） | Ubuntu 24.04、NVIDIA 显卡、Python 3.12 [4] |
| HaMeR（加州大学伯克利分校等） | MIT / 没有写 [8] | 是 | 21 点、MANO 参数、网格 | Python 3.10，以 CUDA 11.7 为例；没有显卡时代码退回 CPU [8] |
| WiLoR（帝国理工、上海交大） | CC BY-NC-ND 4.0；权重页另标 CC BY-NC 4.0 [9] | 是 | 同 HaMeR | Python 3.10、CUDA 11.7 [9] |
| HaWoR（上海交大、帝国理工） | CC BY-NC-ND 4.0 [10] | 是 | 世界坐标系里的手部轨迹 | Python 3.10、CUDA 11.7 [10] |

除 MediaPipe 外，其余四个的说明都没有提到 macOS。能横向比的速度只有一组：EgoHand 论文在 NVIDIA L40 上测得每帧 EgoHand 21.25、HaMeR 26.00、HaWoR 26.64、WiLoR 27.43 毫秒，都不含找手，EgoHand 含 2.90 毫秒后处理 [7]；是作者自己的评测。

**MediaPipe。** 每只手 21 点，带左右手标签与得分；以米为单位的那组坐标，原点在手的几何中心；视频模式用上一帧的框跟踪 [1]。没有全局轨迹，也没有手模型参数。模型卡写明三维坐标来自合成数据，所以只评了二维精度；手上拿着东西、戴手套、被遮挡，都不在适用范围 [2]。接入时有两个问题：旧的 `mp.solutions` 接口从 0.10.30 起移除 [3]，而 dex-retargeting 与 wuji-retargeting 自带的视频示例都还在用它 [14][16]；新接口会向 Google 发送性能与使用统计，画面本身不出本机 [3]。在维护，最新 1.3.0（2026-12-03）[1]。

**EgoHand。** 为第一视角视频做的；NVIDIA 的 GEM-X 也能加载同一份权重，支持第三人称视频，示例同样用显卡 [4]。每只手 25 点，相对手腕，单位是米；另给手腕在相机坐标系里的位置（x 右、y 下、z 前）；默认做平滑，要世界坐标系里的轨迹得另给相机轨迹 [4]。绝对尺度取决于相机内参：不给内参就按图像长边估焦距，深度随焦距一起缩放 [4]。只存有预测的帧，帧号另存；手离开画面再回来可能认错，结果里不会标出来 [4]。文档列的显卡是 RTX 6000 Ada、L40、L20、RTX PRO 6000 [4]，我们共用主机上的 RTX 4090 与 RTX 5060 Ti 能不能跑，没核对。权重 10.7 GB，Hugging Face 的接口显示不需要申请 [5]。论文自报在 H2O 数据上关键点平均误差 13.12 毫米，WiLoR 是 17.77 毫米；对齐掉整体的位移、旋转与缩放之后，WiLoR 更准（6.06 比 6.87），评测用的是真值手框 [7]。很新，模型页最近更新 2026-10-27 [5]。

**HaMeR。** 单张图逐帧估计，没有时序。21 点按 OpenPose 的次序排 [8]，与 MediaPipe 是否逐点一致没核对。手到相机的距离由固定的焦距常数推出来，不能当真实距离；左手靠镜像处理；输出里没有置信度 [8]。MANO 要自己注册下载。最近提交 2026-02-07，只改了说明 [8]。

**WiLoR。** 自带找手的检测器（依赖 Ultralytics，AGPL-3.0），其余输出与 HaMeR 同一形式 [9]。示例脚本算出了三维关键点但没有存盘 [9]，接入要自己加。最近提交 2026-04-07 [9]。

**HaWoR。** 五个里只有它直接给世界坐标系里的轨迹，手出画面的帧会补上 [10]；尺度准不准没核对。依赖最重：要自己编译 DROID-SLAM，另下 Metric3D 权重和左右手两份 MANO [10]。它与 WiLoR 有共同作者，用的是 WiLoR 的检测器权重 [10]，**不能和 WiLoR 算两个来源**。最近提交 2026-04-16 [10]。

没有细看的：SAM 3D Body（Meta，不用 MANO，权重要申请）[12]；RTMW3D（OpenMMLab，代码 Apache-2.0，有的权重用非商用数据训练）[13]。

## 2. 运动重定向

输入人手的关键点或手模型参数，输出机器人手的关节角。

| 实现（来源） | 许可 | 输入 | 输出与支持的手 | 求解方式与环境 |
|---|---|---|---|---|
| dex-retargeting（源自 AnyTeleop） | MIT | 21 点 | 关节角；自带 Shadow、Allegro、LEAP、SVH、Ability、Inspire 的配置 | 逐帧优化；Python 3.7–3.12 [14] |
| Wuji 官方：wuji-retargeting、wuji-sdk | MIT | 21 点，米 | 20 个关节角，拇指到小指、每指 4 个；Wuji 手 | 逐帧优化；文档只列 Linux [16][17][18] |
| TopoRetarget（清华，代码在 Wuji 名下） | MIT | 21 点、物体位姿与网格 | 手腕位姿与 20 个关节角，带关节名；Wuji Hand 2.2 | 整段离线；CPU；Linux x86-64，MuJoCo 3.4 起 [21] |
| GeoRT（Meta、伯克利） | CC BY-NC 4.0 | 关键点，掌心坐标系 | 关节角，次序由配置定，读 URDF；自带 Allegro 右手 | 每只手先训练几分钟，再逐帧 [23] |
| mink（Kevin Zakka） | Apache-2.0 | 指尖等目标位姿 | 任何 MuJoCo 模型的关节角 | 逐帧逆运动学；有 Mac 说明；Python 3.11 起 [24] |

**Wuji 手有没有公开的重定向？有。** 官方两个（wuji-retargeting 与 wuji-sdk）和 TopoRetarget，都是 MIT。NVIDIA Isaac Capture 里的 Wuji 重定向只是套了 wuji-sdk [19]，第三方的 AnyDexRetarget 致谢了 wuji-retargeting [20]，都不算另一个来源。

**dex-retargeting。** 可以对齐位置、对齐向量，或用 DexPilot 的办法。输入要先换算：手腕移到原点，用手腕、食指根、中指根三点定出手的朝向，转到 MANO 的坐标约定。输出次序由 URDF 决定，官方建议按关节名对齐。没有 Wuji 的配置，要自己写一份。示例里没检测到手的帧直接跳过、不留空位，时间会错位，接入时要改 [14]。自带手模型的许可不一：Shadow 是 GPL-3.0，Inspire 是 CC BY-NC-SA 4.0，Ability 没有写 [15]。主干最近提交 2025-04-05，版本 0.5.0 [14]；NVIDIA 的 Isaac Capture 仍在用它 [19]。

**Wuji 官方。** 有两种形态：
- `wuji-retargeting`：源码公开，捏合时对齐指尖、张开时对齐全手，可以用配置换成别的 URDF 与 MJCF [17]。自带的 Hand 2 配置指向旧的 Beta 1 模型 [16]，用到 2.2 要改。系统要求只写 Linux，常见问题里又有 macOS 的跑法 [17]，能不能在 Mac 上跑没核对。
- `wuji-sdk` 的 `RetargetSession`：官方现在推荐的，以二进制发布，只支持 Hand 2、只在 Linux 上有。内置模型随版本变，官方写明同样的输入、输出可能变 [18]，用就要固定版本。在维护，最新 v2026.12.7。

**TopoRetarget。** 保留手与物体的接触关系，不追求关节角像人；逐帧求解，不用训练。必须有物体的位姿与网格；没有物体的手势能不能用，没核对。2026-10-23 首次公开 [21]。

**GeoRT。** 学习式，论文称约 1 千赫。README 强烈建议用手套采的数据，视频输入只作演示。最近提交 2025-07-21 [23]。

**mink。** 是逆运动学库，不是现成的重定向：“人手关键点 → 指尖目标与缩放”这一层要自己写。好处是直接读 MuJoCo 模型，限位与碰撞可以写成约束。在维护，1.4.0（2026-10-31）[24]。

没有细看的：PyRoki（MIT，示例是把 DexYCB 的手整段优化到 Shadow 手）、SPIDER（Meta，CC BY-NC 4.0，名单里没有 Wuji）[25]。

**MuJoCo Menagerie 里的灵巧手** [26]：Shadow Hand E3M5（Apache-2.0，24 自由度）、Shadow DEX-EE（Apache-2.0，12）、Allegro V3（BSD-2-Clause，16）、LEAP（MIT，16）、Sharpa Wave（Apache-2.0，22）、Aero Hand Open（Apache-2.0，16，绳驱）。没有 Wuji；Wuji 的 MuJoCo 模型在官方的 wuji-description，MIT [27]。

**选哪只手，决定了有哪些实现可用。** Wuji Hand 2.2：TopoRetarget 现成，dex-retargeting 与 wuji-retargeting 各要改配置。Shadow、Allegro、LEAP：dex-retargeting 自带，第二个可以是 mink 或 PyRoki，Allegro 还有 GeoRT（非商用）。

## 3. 现成的人手动作数据

不做姿态估计，直接拿现成的手部动作做重定向。

| 数据 | 许可 | 怎么拿 | 手的格式 | 物体位姿 |
|---|---|---|---|---|
| TopoRetarget 自带的转笔片段 [21] | MIT | 在仓库里，不用注册 | 21 点，MediaPipe 次序；右手，一段 231 帧 | 有 |
| HO-Cap [34] | CC BY 4.0；工具 GPL-3.0 | 直接下载，约 100 GB，可按人分开 | 三维关键点、MANO 参数 | 有 |
| DexYCB [33] | CC BY-NC 4.0；工具 GPL-3.0 | 直接下载，119 GB，可按人分开 | 21 点（相机坐标系）、MANO 参数 | 有 |
| GRAB [31] | 只许非商用研究 | 注册并接受许可 | MANO 参数，120 帧/秒 | 有，另有逐帧接触 |
| HOT3D [35] | 手部标注 CC BY-NC-SA 4.0，序列 CC BY-SA 4.0 | 注册，下载链接 14 天有效 | MANO 或 UmeTrack 参数 | 有 |
| EgoDex [36] | CC BY-NC-ND | 直接下载，测试集 16 GB | 每只手 25 个关节的位姿，30 帧/秒 | 没有 |

- 许可最宽的是转笔片段与 HO-Cap。转笔只有一段，够跑通流程，不够做比较。
- GRAB 与 HOT3D 给的是手模型参数，取关键点要先过手模型，走 MANO 就回到它的许可。DexYCB、HO-Cap、EgoDex 直接给关键点；前两个的工具在安装时仍要求下 MANO，只读标注文件能不能完全绕开，没核对。

## 4. 输入输出约定与契约

### 4.1 差在哪里

| 项 | 各家的做法 |
|---|---|
| 点 | MediaPipe、HaMeR、WiLoR 是 21 点；EgoHand、EgoDex 是 25 点（四指各 5 点、拇指 4 点、手腕 1 点）；SAM 3D Body 是 21 点，但从指尖往手腕排 |
| 原点与坐标系 | MediaPipe 在手的几何中心，轴向没有写；EgoHand 在手腕，x 右、y 下、z 前；HaMeR、WiLoR 要加上相机平移才是相机坐标系；HaWoR 是世界坐标系；GeoRT 在掌心，+Y 朝拇指；TopoRetarget 是世界坐标系，Z 向上 |
| 尺度 | 来历不同：MediaPipe 来自合成数据；EgoHand 取决于相机内参；HaMeR、WiLoR 的相机距离按假定的焦距推 |
| 左右手 | MediaPipe 给标签，画面镜像会标反；EgoHand 左右各一个文件；HaMeR、WiLoR 把左手镜像处理 |
| 缺帧 | EgoHand 只存有预测的帧；HaWoR 会补帧；dex-retargeting 的示例直接丢帧 [14]；wuji-retargeting 的视频示例沿用上一帧 [16]；wuji-sdk 遇到全零或 NaN 报错 [18] |
| 时间 | MediaPipe 的视频模式要毫秒时间戳；EgoHand 用帧号，写明不是时间戳；逐帧的重定向只认先后次序 |
| 状态 | dex-retargeting 与 Wuji 官方以上一帧的解为初值，还做低通滤波：要按顺序送，换段要重置 [14][18] |

### 4.2 契约至少要写定什么

**关键点序列**（姿态估计的输出，也是重定向的输入）：
1. 点：21 个，MediaPipe 的编号（0 手腕，1–4 拇指，5–8 食指，9–12 中指，13–16 无名指，17–20 小指）。25 点的实现要写明去掉哪四个点（推断是四指最靠手腕的那个，没核对）。
2. 坐标系：手腕为原点，朝向用 dex-retargeting 那套算法；wuji-retargeting 有相同的函数，TopoRetarget 写明沿用 [16][21]。要用手腕的运动时，另给一条手腕位姿。
3. 单位与尺度：米，并写明尺度是测得的、模型估的，还是按参考长度缩放的。
4. 左右手：以被拍的人为准；一条序列一只手；镜像过的要写明。
5. 时间：每帧一个时间戳和标称帧率；不许丢帧，缺的帧留着、标成无效。
6. 有效性与置信度：逐帧给；实现没有置信度就写“没有”，不填 1。
7. 来源：实现与版本、权重摘要、输入摘要、做过的平滑与补帧。

**参考轨迹**（重定向的输出，也是仿真的输入）：
1. 机器人：型号、左右手，加模型文件的摘要。只写关节名不够：现用的上游代码把 Hand 2.2 的关节改成了一代手的名字，同叫 `right_finger2_joint2`，限位一个是 ±0.37，一个是 ±0.698 弧度 [27][30]。
2. 关节：名字、次序、单位（弧度），以及超出限位被截掉多少。
3. 时间：固定步长，写明从多少帧率、用什么方法重采样；哪些段有效、哪些帧求解失败。
4. 缩放系数、滤波系数与配置摘要。

**一个容易漏掉的耦合**：重定向的参数是按上游调的。wuji-retargeting 给单目视频单独配了一套：深度放大 2.5 倍，手腕到中指根按 9 厘米定尺度，再补一次旋转 [16]。只换姿态估计时，要么两边用同一套不带补偿的参数，要么各自在开发片段上调好再冻结，并写明比的是整个组合。

TopoRetarget 公开的数据格式（21 点、Z 向上、米、50 Hz、时间戳、左右手、`[x y z qw qx qy qz]` 的物体位姿 [21]）已经覆盖了上面大半，定契约时可以参考。

### 4.3 平台现有协议够不够

| 协议 | 放得下 | 缺 |
|---|---|---|
| `HumanEpisode.v1` | 关键点序列可以装进 `hand_pose` 轨道（21 点 × 3 个通道），带频率、单位、坐标系、有效区间、按通道的缺失标记 | 左右手；逐帧置信度；相机内参；缺帧的正式写法（合成样例另用了一个键 `hand_pose_frames`）；是测得的还是模型估的；许可与同意 |
| `RobotReference.v1` | 20 路关节角（`joint_pos`，rad）、指尖位置（`fingertip_pos`，每指三路）、接触、物体位姿 | 手腕位姿没有对应的 `kind`；逐帧有效性没有位置，`values` 不许空，缺帧只能先补；机器人只有一个字符串 `robot_version`；左右手、原始帧率、四元数次序没有约定 |

所以：重定向的输出**放得进** `RobotReference.v1`。手腕固定、单手、缺帧先补并在 `quality_labels` 里记下，现在就能用；要让手腕动起来，或者公平地比较缺帧多的实现，就要补上面的字段。改不改，留到定契约时决定。

## 5. 仿真里执行与评测

### 5.1 怎样执行

1. **模型。** 平台已有 Wuji Hand 2.2 右手的 MuJoCo 模型（`third_party/dex_supermimic/SOURCE.json`，MIT）：20 个关节各一个位置执行器，五个指尖有标记点，自带 15 对不算碰撞的部件。现有 Sim2Sim 用 MuJoCo 3.11.0，平台自己的环境是 4.1.0，这份模型在 4.1.0 下没核对。
2. **运动学回放。** 把参考角度直接写成关节位置，只算正运动学。看重定向本身好不好，与控制无关。
3. **动力学跟踪。** 手腕固定，参考重采样到固定的控制频率（建议 50 Hz，与现有任务、TopoRetarget 的数据一致），作为位置执行器的目标，按固定步长推进。看这条参考在物理上跟不跟得住。
4. **增益。** 先用模型自带的。官方仿真仓库写明关节摩擦与阻尼没有辨识、力矩上限没在硬件上确认 [28]，所以跟踪误差只用来比较实现，不代表真手。

可以参考、不能照搬的：管线 A 的 `reference_replay`（`src/singlefinger/ops/skill.py`）流程相同，但模板是两个关节的 finger-v1；wuji-retargeting 的 `teleop_sim.py` 也在 MuJoCo 里跑，但每来一帧只走一个仿真步、循环速率不固定 [16]，只能看动作，不能当评测。

### 5.2 指标

| 指标 | 怎么算 | 要物体位姿 |
|---|---|---|
| 关节越限 | 截断之前，超出模型限位的帧占比与最大超出量 | 否 |
| 自碰撞 | 手自身部件之间的接触次数与最大穿透深度（MuJoCo 里接触距离为负就是穿透 [29]；GeoRT 把避免自碰撞当作目标 [23]） | 否 |
| 重定向误差 | 参考经正运动学得到的指尖，与按同一比例缩放的人手指尖之差 | 否 |
| 跟踪误差 | 仿真里的关节角、指尖，与参考之差 | 否 |
| 抖动 | 关节角加速度的均方根（EgoHand 论文也用加速度误差 [7]）；输入的关键点也算一份作对照 | 否 |
| 捏合保持 | 人手拇指与某指捏合的帧里，机器人手也捏合的占比（GeoRT 的目标之一 [23]） | 否 |
| 覆盖率与耗时 | 有效帧占比、求解失败的帧数、每帧耗时 | 否 |
| 物体跟踪、成功率 | 物体的平移与旋转偏差；例如 ManipTrans 以平移 3 厘米、旋转 30 度、指尖 6 厘米等为门槛 [37] | 要 |
| 接触精度、手物穿透 | 接触部位相对物体的偏移、穿透深度；例如 TopoRetarget 的做法 [22] | 要 |

### 5.3 比较两个实现时的规矩

- 冻结输入片段、机器人模型、仿真设置、控制频率、增益、指标与门槛；参数只在开发片段上调。仿真设置也要写死：平台现用的 Hand 2.2 模型文件与官方最新版，连积分方法都不一样 [27]。
- 误差由外层统一算，不用实现自报的数：dex-retargeting 给 Shadow 手用 1.2 倍缩放 [14]，wuji-retargeting 按指节分别给 0.97–1.15 倍 [16]，自报的误差不可比。
- 这类逐帧优化没有随机性（推断），同一段重复跑没有意义；要多段，按片段统计。
- 没有真值就不报姿态估计的精度，只报骨长是否稳定、缺帧、左右手是否认反；要报精度，用带真值的 DexYCB 或 HO-Cap。
- 结果的证据类型一律是 `sim`；人手输入写明是模型估计的。

## 6. 与三段主线的连接

- **R2S**：人手视频或公开数据 → `HumanEpisode.v1` → 关键点序列。许可、同意、“测得的还是估的”在这一段记。
- **S2S**：关键点序列 → 重定向 → `RobotReference.v1` → 仿真执行与评测。RS-3 到这里为止。往后接训练，公开的先例是 TopoRetarget 到 wuji-mjlab 的转笔，限一支笔、右手 Hand 2、50 Hz [21]。
- **S2R 还缺**：真机（P-1、P-9、P-20）；在线、低延迟的运行方式；按真手实际可达范围收紧的限位（官方说装上外皮后部分关节弯不到表中的角度 [27]）；零位标定、力矩与温度保护、急停。Hand 2.3 的仿真模型官方还没公开 [27]。TopoRetarget 论文报告了在 Wuji 真手上转方块、转笔，靠的是用参考训练出来的策略，不是直接回放关节角 [22]。

## 7. 许可与待确认

### 7.1 许可风险

以下是按许可文字的理解，不是法律意见。

- **MANO**：只许非商用的研究、教育与艺术用途，不许转发，不许用来训练商用的模型，商用要另谈 [11]。HaMeR、WiLoR、HaWoR 都绕不开，GRAB 的手部数据也是。
- **非商用的代码与权重**：WiLoR、HaWoR 是 CC BY-NC-ND 4.0，改过的版本不能分发；GeoRT、SPIDER 是 CC BY-NC 4.0。
- **有附加条件的依赖**：Ultralytics 是 AGPL-3.0（WiLoR）；HO-Cap、DexYCB 的工具是 GPL-3.0；NLopt 整体是 LGPL [38]（dex-retargeting 与 wuji-retargeting）。
- **EgoHand 也有疑问**：主干网络由 SAM 3D Body 初始化，又依赖 DINOv3，两者的许可都限制军事等用途；随附的 MHR 资产，它自己的清单写着许可还待确认 [6]。
- **对开源平台的影响与办法**：平台只收适配器与清单，不收第三方的代码、权重、手模型与数据，沿用 `third_party/dex_supermimic` 的做法。清单里把代码、权重、手模型、数据的许可分开写，非商用的标出来。每个实现单独一个运行环境、以子进程接入；平台现在用 Python 3.13，dex-retargeting 只到 3.12，本来也装不进同一个环境。

### 7.2 真实人类视频

- 个人信息保护法把生物识别列为敏感个人信息，处理要取得单独同意，同意可以撤回 [39]。有报道说，能提取掌纹的手部照片也应按生物识别信息对待 [40]；国家标准的原文没核对。
- GRAB、ARCTIC 的许可写明参与者撤回同意就要删数据或改变用途 [31][32]。所以登记人类数据，要能按参与者找到并删除，包括由它产生的产物。
- 拍摄时避开人脸、旁人、屏幕与证件，去掉声音，尽量拍手背。放到共用 GPU 主机上跑就是数据离开本机，要先说明，用完清理。

### 7.3 要你确认的

> 评审意见（2026-12-10）【已对齐】：调研通过。RS-3 倾向先做**运动重定向**，依赖、算力与数据许可都好处理一些；具体用哪两个实现留到 M2 定，
> 看三条：算法是否独立、有没有共同的手（构型）可以比、在我们的机器上是不是真能跑。公司项目的首批参考技术栈，优先用许可允许预期用途的代码、
> 模型与数据，正式采用之前核对许可原文。下面几条到 M2 开始时再定，第 1、4 条按这个意见办。

1. **用途算不算商用？** 公司平台加对外开源，按非商用研究算还是按商用算？按商用算，MANO 系与 CC BY-NC 系都不能用，第 1 节表里的姿态估计只剩 MediaPipe 与 EgoHand。
2. **用哪段人手数据？** 公开数据里许可最宽的是转笔片段与 HO-Cap；自己录，要先有书面同意。
3. **执行端用哪只手？** Wuji Hand 2.2 最省事；但路线图第 5.3 节写了 S2S 要加内容就选不是 Wuji 的，Menagerie 里的手也可以。
4. **怎样算“来源不同”？** 维护的机构不同就算，还是算法渊源也要不同？按后者，dex-retargeting 与 wuji-retargeting 不算一对。用 mink 的话，自己写的那一层算不算“真实实现”？
5. **要不要先试跑？** 建议选定之前，候选各装一次、跑通一段：Mac 上试 MediaPipe、dex-retargeting、wuji-retargeting，共用 GPU 主机上试 EgoHand。按 M1 设计 E-1 的约束，要先征得你同意。

### 7.4 没核对的

- 所有实现在我们机器上能不能装、能不能跑；特别是 wuji-retargeting 在 macOS 上、EgoHand 在 RTX 4090 与 RTX 5060 Ti 上。
- HaMeR 权重的许可；wuji-sdk 内置的 Hand 2 是 2.1、2.2 还是 2.3；TopoRetarget 没有物体时能不能用。
- EgoHand 的 25 点怎样变成 21 点；HaMeR 的 21 点与 MediaPipe 是否逐点一致；HO-Cap、DexYCB 关键点的单位，以及不装 MANO 能不能读。
- 许可文件是用网页抓取工具读的，抓到的是摘要，没有逐字通读，正式采用前要再看原文。只看了说明页、没看许可文件的：wuji-sdk、dex-urdf、HO-Cap、DexYCB、EgoDex，以及 Menagerie 里除 Shadow Hand 之外的几只手。

能力目录（`docs/AWESOME_R2S2R.md`）里写着没核对的三处许可，这次查到了：MANO（上文）、MediaPipe 的模型（Apache-2.0 [2]）、dex-urdf 的各只手 [15]。EgoHand、HaWoR、Wuji 官方的重定向、TopoRetarget、GeoRT 目录里还没有收录。

## 来源（访问日期都是 2026-12-10）

1. MediaPipe 说明 https://developers.google.com/edge/mediapipe/solutions/vision/hand_landmarker ；安装 https://developers.google.com/edge/mediapipe/solutions/setup_python ；https://pypi.org/project/mediapipe/
2. MediaPipe 模型卡 https://huggingface.co/litert-community/MediaPipe-HandLandmarker-Full ；2021 年版 https://storage.googleapis.com/mediapipe-assets/Model%20Card%20Hand%20Tracking%20(Lite_Full)%20with%20Fairness%20Oct%202021.pdf
3. MediaPipe 仓库（许可、隐私说明）https://github.com/google-ai-edge/mediapipe ；旧接口移除 https://github.com/google-ai-edge/mediapipe/issues/6192
4. EgoHand 文档 https://nvidia.github.io/IsaacCapture/main/ego_post_processing/egohand.html ；GEM-X https://github.com/NVlabs/GEM-X
5. EgoHand 模型页 https://huggingface.co/nvidia/EgoHand-v1 ；接口 https://huggingface.co/api/models/nvidia/EgoHand-v1
6. EgoHand 第三方许可 https://github.com/NVIDIA/IsaacCapture/blob/main/src/python/isaaccapture_egopost/THIRD_PARTY_LICENSES.md ；OpenMDW-1.1 https://openmdw.ai/license/1-1/
7. EgoHand 论文 https://arxiv.org/abs/2610.30293
8. HaMeR https://github.com/geopavlakos/hamer （README、LICENSE.md、提交记录、demo.py、hamer/models/hamer.py 与 mano_wrapper.py）；项目页 https://geopavlakos.github.io/hamer/
9. WiLoR https://github.com/rolpotamias/WiLoR （README、license.txt、提交记录、demo.py）；权重页 https://huggingface.co/rolpotamias/WiLoR ；项目页 https://rolpotamias.github.io/WiLoR/ ；Ultralytics 许可 https://github.com/ultralytics/ultralytics/blob/main/LICENSE
10. HaWoR https://github.com/ThunderVVV/HaWoR （README、license.txt、提交记录、demo.py）；论文 https://arxiv.org/abs/2501.02973 ；项目页 https://hawor-project.github.io/
11. MANO 许可 https://mano.is.tue.mpg.de/license.html
12. SAM 3D Body https://github.com/facebookresearch/sam-3d-body （README、sam_3d_body/metadata/mhr70.py）；权重页 https://huggingface.co/facebook/sam-3d-body-dinov3
13. rtmlib（RTMW3D）https://github.com/Tau-J/rtmlib
14. dex-retargeting https://github.com/dexsuite/dex-retargeting （README、LICENSE、提交记录，src/dex_retargeting 下的 constants.py、optimizer.py、seq_retarget.py、shadow_hand_right.yml，example/vector_retargeting 下的 single_hand_detector.py、detect_from_video.py）；https://pypi.org/pypi/dex-retargeting/json
15. dex-urdf https://github.com/dexsuite/dex-urdf
16. wuji-retargeting https://github.com/wuji-technology/wuji-retargeting （README、LICENSE、提交记录，wuji_retargeting/mediapipe.py，example 下的 teleop_sim.py、input_devices/video_mediapipe.py 与 config）
17. wuji-retargeting 文档 https://docs.wuji.tech/docs/zh/wuji-retargeting/latest/index.md （同目录 installation.md、api.md、appendix.md）
18. wuji-sdk https://github.com/wuji-technology/wuji-sdk ；重定向 https://docs.wuji.tech/docs/zh/wuji-sdk/latest/api/retargeting.md ；兼容性 https://docs.wuji.tech/docs/en/wuji-sdk/latest/compatibility.md
19. Isaac Capture 重定向 https://nvidia.github.io/IsaacCapture/main/references/retargeting/index.html ；Wuji https://nvidia.github.io/IsaacCapture/main/references/retargeting/wuji.html
20. AnyDexRetarget https://github.com/qqsq12321/AnyDexRetarget
21. TopoRetarget https://github.com/wuji-technology/toporetarget （README、LICENSE、THIRD_PARTY_NOTICES.md、docs/datasets/README.md、提交记录）；文档 https://docs.wuji.tech/docs/zh/toporetarget/latest/index.md ；项目页 https://toporetarget2026.github.io/TopoRetarget/
22. TopoRetarget 论文 https://arxiv.org/abs/2606.16272 ；论文介绍 https://docs.wuji.tech/docs/zh/resources/papers/toporetarget.md
23. GeoRT https://github.com/facebookresearch/GeoRT （README、LICENSE、提交记录）；论文 https://arxiv.org/abs/2503.07541
24. mink https://github.com/kevinzakka/mink （README、LICENSE、pyproject.toml、发布记录）
25. PyRoki https://github.com/chungmin99/pyroki ；SPIDER https://github.com/facebookresearch/spider
26. MuJoCo Menagerie https://github.com/google-deepmind/mujoco_menagerie
27. wuji-description https://github.com/wuji-technology/wuji-description （LICENSE，hand2/hand2_2 与 hand 两代的 right.xml）；Hand 2.3 关节表 https://docs.wuji.tech/docs/zh/wuji-hand2/v2.3/joint-table.md ；模型 https://docs.wuji.tech/docs/zh/wuji-hand2/v2.3/load-model.md
28. wuji-sim https://github.com/wuji-technology/wuji-sim
29. MuJoCo 文档 https://mujoco.readthedocs.io/en/stable/computation/index.html
30. Dex-SuperMimic 的关节改名 https://github.com/CumulusAlpha/Dex-Supermimic/blob/main/src/dex_supermimic/assets/wuji_hand2.py
31. GRAB 许可 https://grab.is.tue.mpg.de/license.html ；仓库 https://github.com/otaheri/GRAB
32. ARCTIC 许可 https://arctic.is.tue.mpg.de/license.html
33. DexYCB https://dex-ycb.github.io/ ；工具 https://github.com/NVlabs/dex-ycb-toolkit
34. HO-Cap https://irvlutd.github.io/HOCap/ ；工具 https://github.com/IRVLUTD/HO-Cap
35. HOT3D 许可 https://www.projectaria.com/datasets/hot3d/license/ ；仓库 https://github.com/facebookresearch/hot3d
36. EgoDex https://github.com/apple/ml-egodex
37. ManipTrans 论文 https://arxiv.org/abs/2503.21860
38. NLopt 许可 https://nlopt.readthedocs.io/en/latest/NLopt_License_and_Copyright/
39. 个人信息保护法 https://www.cac.gov.cn/2021-08/20/c_1631050028355286.htm
40. 手部照片与掌纹的报道 https://m.mp.oeeee.com/a/BAAFRD0000202605191592982.html
