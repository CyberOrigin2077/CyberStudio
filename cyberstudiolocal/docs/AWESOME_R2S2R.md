# Awesome R2S2R：能力目录

> 本文件由 `cyber catalog --markdown` 生成，不要手工编辑；数据在 `src/cyberstudio/catalog/data/`。
> 生成时间 2026-12-08T12:29Z。已登记实现的状态取自生成时这台机器的实验库。

分类树 28 项能力；收录的第三方技术 40 条；已登记的实现 3 个（已验证 3，已运行 0，已集成 0）。

## 状态怎么读

| 状态 | 含义 | 从哪里来 |
|---|---|---|
| 已收录 | 只收录了公开信息：做什么、在哪里、什么许可。没有运行过，没有接入过 | 目录数据文件 |
| 已集成 | 按平台的算法清单登记了，可以被发现和调用 | 算法登记表 |
| 已运行 | 在这个实验库里成功执行过 | 运行记录 |
| 已验证 | 它的产物进入过正式评测，或它本身是成功运行过的正式评测实现 | 产物血缘 |

“已验证”说的是这个实现走通了平台的正式评测这一环，不表示结果好；结果要看对应的评测报告。

许可一栏是 2026-12-08 逐条打开各仓库的许可文件核对的，读的是网页摘录，没有经过人工通读；代码与模型权重、资产的许可常常不同，见各条目的备注。**使用或再分发之前请以各项目自己的许可文件为准。**

## Real2Sim（r2s）

把人和真实世界的数据（图像、视频、动捕、传感器读数）变成仿真里可用的资产：场景与物体的三维表示、人手与人体的运动、物体位姿、语义标签，以及重定向到机器人的参考轨迹。

### 三维重建 · `r2s/3d-reconstruction`

输入多视角图像或视频；输出相机位姿、点云、网格，或 3D Gaussian Splatting / NeRF 这类可渲染的场景与物体表示。

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [COLMAP](https://github.com/colmap/colmap) | BSD-3-Clause | 通用的运动恢复结构（SfM）与多视图立体（MVS）重建流水线，带图形界面和命令行。常被用来给后续的 NeRF / 3D Gaussian Splatting 训练提供相机位姿。 备注：LICENSE 原文写明 COLMAP 本体采用 new BSD 许可（三条款）。同一段还提醒：依赖库各自单独许可，带这些依赖一起构建可能影响最终产物的许可。 |
| [gsplat](https://github.com/nerfstudio-project/gsplat) | Apache-2.0 | 用 CUDA 加速的高斯光栅化库，带 Python 绑定，可用来训练和渲染 3D Gaussian Splatting 场景；自带在 COLMAP 采集数据上训练的示例脚本。 备注：评测脚本会下载 mipnerf_360 基准数据，该数据的许可在仓库页面上没有说明。 |

### 手部姿态估计 · `r2s/hand-pose-estimation`

输入图像或视频；输出手部关键点，或参数化手模型（如 MANO）的姿态与网格。

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [HaMeR](https://github.com/geopavlakos/hamer) | MIT | 基于 Transformer 的三维手部网格恢复模型：从图像中重建手的三维网格，使用 MANO 参数化手模型。 备注：LICENSE.md 为 MIT，覆盖的是代码。运行还需要 MANO 手模型文件 MANO_RIGHT.pkl，须到 MANO 官网注册后下载，受 MANO 自身许可约束（其条款本次未核对）。README 没有单独说明预训练权重和训练数据的许可。 |
| [MediaPipe](https://github.com/google-ai-edge/mediapipe) | Apache-2.0 | Google 的跨平台端侧机器学习方案框架，提供现成的手部、人体、面部关键点检测等视觉任务，可实时运行。 备注：LICENSE 为 Apache-2.0（文件内另附 utf/ 目录的一段单独许可声明）。仓库页面和官方方案指南页面都没有说明预训练模型的许可，使用前需到各模型的说明页另行确认。 |
| [WiLoR](https://github.com/rolpotamias/WiLoR) | CC-BY-NC-ND-4.0 | 面向自然场景图像的手部定位与三维重建模型（CVPR 2025），一个流程里完成找手和恢复手部网格。 备注：限制很强，使用前务必注意：README 写明 WiLoR 模型采用 CC-BY-NC-ND 许可；仓库唯一的许可文件 license.txt 是 CC BY-NC-ND 4.0 全文，即仅限非商用，且不得分发改编后的版本。该文件没有区分代码与权重。另外，README 要求同时遵守所依赖的 Ultralytics 库和 MANO 模型各自的许可（这两份条款本次未核对）。 |

### 人体姿态与运动估计 · `r2s/human-pose-estimation`

输入图像或视频；输出人体关键点，或参数化人体模型（如 SMPL）的姿态、形状与世界坐标系下的全局轨迹。

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [GVHMR](https://github.com/zju3dv/GVHMR) | LicenseRef-ZJU3DV-NonCommercial | 从单目视频恢复带全局轨迹的人体运动（SIGGRAPH Asia 2024）：先在“重力-视角”坐标系里估计姿态，再结合相机运动变换到世界坐标系。 备注：LICENSE 是浙江大学 CAD&CG 国家重点实验室三维视觉组的自定义许可，没有对应的 SPDX 标识，这里用 LicenseRef- 前缀表示。要点：仅限教育、科研和非营利用途；基于本工作的修改必须开源且禁止商用；商用需邮件联系作者。README 首页没有说明所依赖的人体模型与权重的许可，本次未核对。 |
| [MediaPipe](https://github.com/google-ai-edge/mediapipe) | Apache-2.0 | Google 的跨平台端侧机器学习方案框架，提供现成的手部、人体、面部关键点检测等视觉任务，可实时运行。 备注：LICENSE 为 Apache-2.0（文件内另附 utf/ 目录的一段单独许可声明）。仓库页面和官方方案指南页面都没有说明预训练模型的许可，使用前需到各模型的说明页另行确认。 |

### 头部姿态与面部跟踪 · `r2s/head-pose-estimation`

输入图像、视频或头戴设备数据；输出头部位姿、面部关键点等，用于还原操作者的视角与注视方向。

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [MediaPipe](https://github.com/google-ai-edge/mediapipe) | Apache-2.0 | Google 的跨平台端侧机器学习方案框架，提供现成的手部、人体、面部关键点检测等视觉任务，可实时运行。 备注：LICENSE 为 Apache-2.0（文件内另附 utf/ 目录的一段单独许可声明）。仓库页面和官方方案指南页面都没有说明预训练模型的许可，使用前需到各模型的说明页另行确认。 |

### 物体位姿估计与跟踪 · `r2s/object-pose-estimation`

输入 RGB 或 RGB-D 序列，加上物体模型或少量参考图；输出物体逐帧的六自由度位姿。

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [FoundationPose](https://github.com/NVlabs/FoundationPose) | LicenseRef-NVIDIA-Source-Code-License | 针对没见过的新物体做六自由度位姿估计与跟踪的统一模型（CVPR 2024）：给出物体的 CAD 模型，或只给少量参考图像，就能在首帧估计位姿并在后续帧跟踪。 备注：仅限非商用：README 写明代码和数据按 NVIDIA Source Code License 发布；LICENSE 原文限定作品及其衍生作品只能非商业使用，并把“非商业”定义为仅用于研究或评估（NVIDIA 及其关联公司除外）。该许可没有 SPDX 标识，这里用 LicenseRef- 前缀表示。README 还说明：因 Stable Diffusion / LAION 的法律限制，没有发布扩散增强的数据和用它训练的权重，公开的是未用该数据训练的版本，性能略低。 |

### 视频分割 · `r2s/video-segmentation`

输入视频与提示（点、框、首帧掩码或文本）；输出逐帧掩码，并保持同一目标跨帧编号一致。

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [SAM 2 (Segment Anything Model 2)](https://github.com/facebookresearch/sam2) | Apache-2.0 | Meta 的图像与视频可提示分割模型：在某一帧用点或框指定目标，模型给出掩码并在整段视频里跟踪传播。 备注：README 写明模型权重、演示代码和训练代码都是 Apache 2.0；演示里用到的 Inter 字体和 Noto Color Emoji 是 SIL OFL 1.1；连通域算法改自 cc_torch，另有 LICENSE_cctorch（所以仓库侧栏同时显示 Apache-2.0 与 BSD-3-Clause）。SA-V 数据集的许可写在单独的 README 里，本次未读。 |

### 语义标注 · `r2s/semantic-annotation`

输入图像或视频，加上文本词表或描述；输出带类别或短语标签的检测框、掩码或文字描述，用来给数据自动打语义标签。

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [Grounding DINO](https://github.com/IDEA-Research/GroundingDINO) | Apache-2.0 | 开放词表目标检测器：给一张图和一段文字描述，输出与文字短语对应的检测框，可用来给数据自动打语义标签。 备注：README 没有单独说明预训练权重的许可。注意区分：同一团队更新的 Grounding DINO 1.5 / 1.6、DINO-X 在 Grounded-SAM-2 的 README 中被描述为需要申请 API token 才能调用的模型，不属于本条目。 |

### 接触与触觉重建 · `r2s/contact-tactile-reconstruction`

输入手物交互视频、触觉传感器读数等；输出接触区域、接触力，或融合了触觉信息的物体形状与位姿估计。

（还没有已登记的实现，也没有收录到合适的开源实现。）

### 运动重定向 · `r2s/motion-retargeting`

输入人手或人体的运动（关键点、MANO / SMPL 参数、动捕文件）；输出目标机器人手或人形机器人的关节轨迹。

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [dex-retargeting](https://github.com/dexsuite/dex-retargeting) | MIT | 把人手运动转换成机器人灵巧手运动的一组重定向优化器，源自 AnyTeleop。既可用于遥操作，也可用于把人手数据后处理成机器人模仿数据。 备注：机器人手模型来自子模块 dex-urdf，其许可在本仓库页面上没有说明，本次未核对。 |
| [GMR (General Motion Retargeting)](https://github.com/YanjieZe/GMR) | MIT | 把人体运动数据实时重定向到多种人形机器人的工具，在 CPU 上即可运行；支持多种动捕与人体模型格式，也能直接读取 GVHMR 从单目视频估计的结果。 备注：README 写明仓库为 MIT。但部分机器人模型有各自的许可（例如 Berkeley Humanoid Lite 为 CC-BY-SA-4.0，另有若干机器人没有注明许可）；SMPL-X、AMASS、OMOMO、LAFAN1 等人体模型与动作数据需用户自行从原站获取并遵守其许可。 |

## Sim2Sim（s2s）

仿真内部的全部工作：物理仿真、场景与轨迹的生成、策略的训练与模仿、导出，以及在仿真里的评测（含跨仿真器对照）。

### 物理仿真器 · `s2s/physics-simulation`

输入机器人与场景的模型描述和控制指令；输出随时间推进的物理状态、接触信息与传感器（含渲染）读数。

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [NVIDIA Isaac Sim](https://github.com/isaac-sim/IsaacSim) | Apache-2.0 | 基于 NVIDIA Omniverse 的机器人仿真平台，用于在虚拟环境里开发、测试和训练机器人，覆盖合成数据生成、强化学习、ROS 集成等流程。 备注：源码开源，但完整可运行的产品并非全部是 Apache-2.0：LICENSE 开头写明本仓库的 Isaac Sim 软件为 Apache 2.0，同时说明构建或使用它还需要其他条款下的附加组件，包括 Omniverse Kit SDK 以及三维模型与贴图，这些 NVIDIA 组件适用单独的 Isaac Sim Additional Software and Materials License（该附加许可的条款本次未读）。README 还提到首次运行时需接受 Omniverse 许可条款。 |
| [MuJoCo](https://github.com/google-deepmind/mujoco) | Apache-2.0 | Google DeepMind 维护的通用物理引擎，面向机器人、生物力学等带接触的关节体仿真。官方仓库的 Python 包里还带一个系统辨识工具 mujoco.sysid：给定 MuJoCo 模型和实测传感器数据，寻找让仿真贴近真实的参数。 备注：README 写明源码为 Apache-2.0，doc 目录下的文档为 CC BY 4.0。 |
| [Newton](https://github.com/newton-physics/newton) | Apache-2.0 | 构建在 NVIDIA Warp 之上的 GPU 加速物理仿真引擎，面向机器人与仿真研究，以 MuJoCo Warp 为主要后端，支持 OpenUSD。 备注：README 写明代码为 Apache-2.0、文档为 CC-BY-4.0，其他第三方许可文本放在 newton/licenses 目录。 |

### 场景生成 · `s2s/scene-generation`

输入生成规则、文本描述或随机种子；输出可直接用于仿真或渲染的三维场景与物体资产。

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [Infinigen](https://github.com/princeton-vl/infinigen) | BSD-3-Clause | 用程序化生成方式制造逼真三维世界的系统，覆盖自然场景、室内场景，以及可用于仿真的铰接物体资产，并可导出到外部文件格式和物理仿真器。 备注：README 说明其中部分程序化代码取自网上的 CC-0 内容，已在代码注释里标出。 |

### 运动模仿与跟踪控制 · `s2s/motion-imitation`

输入参考运动（人体或机器人的关节轨迹）；输出能在物理仿真中跟踪这些运动的控制策略。

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [ASAP](https://github.com/LeCAR-Lab/ASAP) | MIT | 通过对齐仿真与真实物理来训练人形机器人敏捷全身技能的研究代码（基于 HumanoidVerse，面向 Unitree G1）：先训练运动跟踪策略，再训练一个“增量动作模型”来补偿仿真与真实的动力学差异，并据此微调策略。 备注：README 写明项目为 MIT。SMPL 与 AMASS 需自行从原站下载，它们的许可 README 没有说明。 |
| [mjlab](https://github.com/mujocolab/mjlab) | Apache-2.0 | 把 Isaac Lab 的 manager 式环境接口搬到 MuJoCo Warp 上的轻量强化学习框架，自带速度跟踪与参考运动模仿（跟踪）任务。BeyondMimic 的运动跟踪训练仓库已归档，并指明后续工作在这里继续。 备注：README 写明 mjlab 为 Apache-2.0；src/mjlab/utils/lab_api/ 下的工具代码取自 NVIDIA Isaac Lab，保留其 BSD-3-Clause 许可（见各文件头）。 |
| [ProtoMotions](https://github.com/NVlabs/ProtoMotions) | Apache-2.0 | NVIDIA 的 GPU 加速框架（当前为 ProtoMotions3），用来训练物理仿真里的数字人和人形机器人控制器，包含运动跟踪、MaskedMimic 等方法，并带一个把人体运动重定向到机器人的优化器。 备注：代码与权重许可不同：README 写明源码为 Apache-2.0；NVIDIA 提供的预训练模型按 NVIDIA Open Model License 发布（除非模型卡片另有说明）。legal/ 目录里有涉及 Unitree、BeyondMimic、Isaac Lab、SMPL / SMPL-H 的第三方声明（本次未读）。所用动作数据集的许可需另行确认。 |

### 轨迹生成与扩增 · `s2s/trajectory-generation`

输入少量示教、目标位姿或任务约束；输出规划得到的或成批扩增出的机器人运动轨迹与演示数据。

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [cuRobo](https://github.com/NVlabs/curobo) | Apache-2.0 | NVIDIA 的 CUDA 加速机器人运动生成库，在 GPU 上并行完成运动学、碰撞检测、逆运动学、轨迹优化和无碰撞运动规划。 备注：许可随版本不同，使用前要按版本确认：当前主分支的 README 与 LICENSE 都是 Apache-2.0（cuRoboV2，是一次大幅重写，公共 API 与 v1 不同，需要 v1 的用户被指向 v0.7.8 标签）。但 Isaac Lab 的 README 仍称其 isaaclab_mimic 所依赖的 cuRobo 采用专有许可条款——旧版本的许可本次未核对。示例资产另见 LICENSE_ASSETS（franka_description 为 Apache-2.0，g1 与 ur_description 为 BSD-3-Clause）。 |
| [MimicGen](https://github.com/NVlabs/mimicgen) | LicenseRef-NVIDIA-License | 从少量人类示教自动生成大量机器人操作演示数据的系统（CoRL 2023）。仓库包含数据生成代码、仿真环境和已生成的数据集（12 个任务、4.8 万多条演示）。 备注：代码仅限非商用，且代码与数据许可不同：README 写明代码按 NVIDIA Source Code License 发布、数据集按 CC-BY 4.0 发布。LICENSE 文件标题为 NVIDIA License，原文限定作品及衍生作品只能非商业使用，并把“非商业”定义为仅用于研究或评估（NVIDIA 及其关联公司除外）。该许可没有 SPDX 标识，这里用 LicenseRef- 前缀表示。 |

### 灵巧操作 · `s2s/dexterous-manipulation`

输入灵巧手模型与操作任务定义；输出可训练的灵巧操作环境、基准任务以及配套的算法基线。

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [Bi-DexHands](https://github.com/PKU-MARL/DexterousHands) | Apache-2.0 | 基于 Isaac Gym 的双手灵巧操作任务集与强化学习基准：每个任务用两只 Shadow Hand，附带单智能体、多智能体、多任务和元强化学习算法的实现。 备注：README 写明采用 Apache 许可。运行依赖 NVIDIA Isaac Gym 预览版，Isaac Gym 的许可本次未核对。 |
| [ManiSkill](https://github.com/haosulab/ManiSkill) | Apache-2.0 | 基于 SAPIEN 的开源机器人操作仿真与训练框架（ManiSkill3），提供 GPU 并行仿真与渲染，任务覆盖桌面操作、灵巧操作、移动操作、人形等，并带强化学习、模仿学习和 VLA 基线。 备注：代码与资产许可不同：LICENSE 为 Apache-2.0，README 写明刚体环境采用宽松许可（如 Apache-2.0），但资产采用 CC BY-NC 4.0（非商用）。部分资产与算法来自其他来源，另见 LICENSE-3RD-PARTY（本次未读）。 |

### 世界模型 · `s2s/world-model`

输入观测与动作（或文本、图像、视频条件）；输出对未来状态、画面或奖励的预测，用于规划、在想象中训练或生成合成数据。

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [DreamerV3](https://github.com/danijar/dreamerv3) | MIT | 基于世界模型的通用强化学习算法：从经验中学一个能预测未来表征与奖励的世界模型，再在模型“想象”出的轨迹上训练行动者-评论家策略。本仓库在 Danijar Hafner 的账号下（LICENSE 的版权人也是他），README 称其为重新实现，并声明与 Google / DeepMind 无关。 |
| [NVIDIA Cosmos](https://github.com/NVIDIA/Cosmos) | LicenseRef-OpenMDW-1.1 | NVIDIA 面向物理 AI 的开放世界模型平台，当前模型家族为 Cosmos 3：包含做世界理解与任务规划的 Reasoner，和做世界仿真、未来预测、合成数据生成的 Generator，并给出了机器人策略的示例。 备注：README 写明源码与模型都按 OpenMDW-1.1 发布；LICENSE 文件标题为 OpenMDW License Agreement, version 1.1 (OpenMDW-1.1)，其中“Model Materials”的定义同时涵盖模型参数和相关的软件、数据、文档，条文里没有非商用限制。本次访问 spdx.org/licenses/OpenMDW-1.1.html 返回 404，所以这里用 LicenseRef- 前缀，而没有把它当作已登记的 SPDX 标识。另外注意新旧两代许可不同：上一代 Cosmos-Predict2.5 仓库是代码 Apache-2.0、模型 NVIDIA Open Model License，其 README 标明已不再积极开发并指向本仓库。 |
| [TD-MPC2](https://github.com/nicklashansen/tdmpc2) | MIT | 面向连续控制的基于模型的强化学习算法（ICLR 2024）官方实现，既能训练单任务在线智能体，也能训练多任务离线智能体。 备注：README 写明项目为 MIT，并提示所依赖的第三方代码各自适用其许可。README 没有单独说明所发布的模型权重与数据集的许可。 |

### 策略训练 · `s2s/policy-training`

输入并行仿真环境或演示数据；输出训练好的策略网络。包含强化学习环境框架与算法库，也包含模仿学习训练。

| 已登记的实现 | 状态 | 成功运行 | 执行环境 |
|---|---|---|---|
| `ext.dex-supermimic.train@0.1.0` | 已验证 | 3 次 | dex-supermimic-gpu（fuwuqi） |

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [Isaac Lab](https://github.com/isaac-sim/IsaacLab) | BSD-3-Clause | NVIDIA 开源的 GPU 加速机器人学习框架，提供并行环境、传感器与任务定义，支持强化学习、模仿学习等流程，可对接 RSL-RL、SKRL、RL Games、Stable Baselines 等训练库。 备注：LICENSE 正文带 SPDX-License-Identifier: BSD-3-Clause，README 也写明框架为 BSD-3。但有几处例外需要注意：isaaclab_mimic 扩展及其脚本为 Apache 2.0（另有 LICENSE-mimic），且 README 称它依赖的 cuRobo 采用专有许可条款；部分需要 Isaac Sim 的流程包含专有许可的组件；没有在 docs/licenses 里列出的资产适用 Isaac Sim 的许可。此外，仓库侧栏显示的许可标签是 Apache-2.0，与 LICENSE 正文不一致，这里以 LICENSE 正文为准。 |
| [mjlab](https://github.com/mujocolab/mjlab) | Apache-2.0 | 把 Isaac Lab 的 manager 式环境接口搬到 MuJoCo Warp 上的轻量强化学习框架，自带速度跟踪与参考运动模仿（跟踪）任务。BeyondMimic 的运动跟踪训练仓库已归档，并指明后续工作在这里继续。 备注：README 写明 mjlab 为 Apache-2.0；src/mjlab/utils/lab_api/ 下的工具代码取自 NVIDIA Isaac Lab，保留其 BSD-3-Clause 许可（见各文件头）。 |
| [RSL-RL](https://github.com/leggedrobotics/rsl_rl) | BSD-3-Clause | 面向机器人研究的轻量 GPU 强化学习库，代码紧凑、便于改动，提供 PPO、SAC 和师生蒸馏，原生支持多 GPU 训练。 备注：LICENSE 正文为 BSD 3-Clause（版权人 ETH Zurich 与 NVIDIA）；各依赖的许可放在 licenses/dependencies 目录（本次未读）。 |
| [LeRobot](https://github.com/huggingface/lerobot) | Apache-2.0 | Hugging Face 的真实世界机器人学习库（PyTorch），同时提供数据集格式 LeRobotDataset、一批模仿学习 / 强化学习 / VLA 策略的实现，以及若干低成本机器人和遥操作设备的驱动与采集工具。 备注：LICENSE 为 Apache-2.0，文件内还附有所借用代码的 MIT / Apache 声明（Diffusion Policy、ALOHA、DETR 等）。README 没有说明 Hugging Face Hub 上各数据集与模型权重的许可，需逐个到其页面查看，不能默认与代码相同。 |

### 策略导出 · `s2s/policy-export`

输入训练框架内的策略网络；输出与训练框架无关、可交给推理引擎加载的部署格式文件（如 ONNX）。

| 已登记的实现 | 状态 | 成功运行 | 执行环境 |
|---|---|---|---|
| `ext.dex-supermimic.export@0.1.0` | 已验证 | 2 次 | dex-supermimic |

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [ONNX](https://github.com/onnx/onnx) | Apache-2.0 | 开放的神经网络模型交换格式及其工具库：定义计算图、内置算子和标准数据类型，让训练框架里得到的策略网络可以存成与框架无关的文件，再交给推理引擎运行。 |

### 策略评测 · `s2s/policy-evaluation`

输入待评测的策略与任务集；输出成功率等指标、回放记录，以及跨环境或跨仿真器的对照结果。

| 已登记的实现 | 状态 | 成功运行 | 执行环境 |
|---|---|---|---|
| `builtin.sim2sim.reorient-deploy-eval@0.1.2`（正式） | 已验证 | 2 次 | dex-supermimic |

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [ManiSkill](https://github.com/haosulab/ManiSkill) | Apache-2.0 | 基于 SAPIEN 的开源机器人操作仿真与训练框架（ManiSkill3），提供 GPU 并行仿真与渲染，任务覆盖桌面操作、灵巧操作、移动操作、人形等，并带强化学习、模仿学习和 VLA 基线。 备注：代码与资产许可不同：LICENSE 为 Apache-2.0，README 写明刚体环境采用宽松许可（如 Apache-2.0），但资产采用 CC BY-NC 4.0（非商用）。部分资产与算法来自其他来源，另见 LICENSE-3RD-PARTY（本次未读）。 |
| [SimplerEnv](https://github.com/simpler-env/SimplerEnv) | MIT | 在仿真里评测真实机器人操作策略的框架：为 Google Robot 和 WidowX 搭建与真机评测对应的仿真环境，并提供衡量“仿真里的排名与真机排名是否一致”的指标。 备注：子模块 ManiSkill2_real2sim 的许可本次未核对。 |

## Sim2Real（s2r）

把仿真里得到的策略送上真机：辨识真实系统的参数、弥补仿真与真实的动力学差异、在机载或边缘硬件上推理、对接硬件接口，并在真机上评测。

### 系统辨识 · `s2r/system-identification`

输入真机采集的控制与传感器时间序列，加上待标定的仿真模型；输出让仿真贴近真机的物理参数（摩擦、阻尼、质量、执行器增益等）及拟合报告。

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [MuJoCo](https://github.com/google-deepmind/mujoco) | Apache-2.0 | Google DeepMind 维护的通用物理引擎，面向机器人、生物力学等带接触的关节体仿真。官方仓库的 Python 包里还带一个系统辨识工具 mujoco.sysid：给定 MuJoCo 模型和实测传感器数据，寻找让仿真贴近真实的参数。 备注：README 写明源码为 Apache-2.0，doc 目录下的文档为 CC BY 4.0。 |

### 动力学适配 · `s2r/dynamics-adaptation`

输入仿真环境的参数分布，或真机运行数据；输出对动力学差异不敏感的策略，或用于补偿差异的模型。包含域随机化、执行器建模与在线适配。

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [ASAP](https://github.com/LeCAR-Lab/ASAP) | MIT | 通过对齐仿真与真实物理来训练人形机器人敏捷全身技能的研究代码（基于 HumanoidVerse，面向 Unitree G1）：先训练运动跟踪策略，再训练一个“增量动作模型”来补偿仿真与真实的动力学差异，并据此微调策略。 备注：README 写明项目为 MIT。SMPL 与 AMASS 需自行从原站下载，它们的许可 README 没有说明。 |
| [legged_gym](https://github.com/leggedrobotics/legged_gym) | BSD-3-Clause | ETH 的足式机器人强化学习训练环境（基于 Isaac Gym）。为了让策略能迁移到真机，README 说明它内置了摩擦与质量随机化、带噪声的观测、训练中的随机推扰和执行器网络，是域随机化式 sim-to-real 的常用参考实现。 备注：LICENSE 正文为 BSD 3-Clause（版权人 ETH Zurich / Nikita Rudin 与 NVIDIA）。所依赖的 Isaac Gym 预览版的许可本次未核对。 |

### 策略部署与推理 · `s2r/policy-deployment`

输入导出的策略文件与机器人实时观测；输出满足控制频率要求的动作指令，包含推理引擎与部署运行框架。

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [ONNX Runtime](https://github.com/microsoft/onnxruntime) | MIT | 微软的跨平台模型推理加速引擎：加载 ONNX 格式的模型，在不同硬件、驱动和操作系统上运行，并在可用时调用硬件加速器。 备注：第三方组件的声明见 ThirdPartyNotices.txt（本次未读）。 |
| [rl_sar](https://github.com/fan-ziqi/rl_sar) | Apache-2.0 | 把强化学习策略先在仿真里验证、再部署到真实机器人的框架（sar 即 simulation and real），覆盖四足、轮足和人形机器人。 备注：致谢里列出的第三方仓库（unitree_sdk2、MuJoCo 等）各自的许可，README 没有逐一说明。 |

### 硬件接口 · `s2r/hardware-interface`

输入上层控制器的指令；输出对电机、传感器等硬件的读写，把不同厂商的设备统一成状态接口和命令接口。

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [ros2_control](https://github.com/ros-controls/ros2_control) | Apache-2.0 | ROS 2 的通用控制框架，把机器人控制拆成“硬件抽象”和“控制器”两侧：硬件组件对外暴露状态接口和命令接口，控制器管理器负责把控制器与硬件接起来并运行控制循环。 |
| [Unitree SDK2](https://github.com/unitreerobotics/unitree_sdk2) | BSD-3-Clause | 宇树（Unitree）机器人官方 SDK 第 2 版。README 本身只有一句话说明和构建环境要求，支持的机型与接口细节要查宇树文档中心（本次未读）。本目录内 rl_sar 的致谢里列有它，ASAP 的真机部署用的是其 Python 版 unitree_sdk2_python。 备注：LICENSE 为 BSD 3-Clause（版权人 Unitree Robotics）。仓库根目录还有 lib/、thirdparty/ 与 licenses/ 目录，其中是否包含预编译库以及它们各自的许可，本次没有逐一核对。 |
| [LeRobot](https://github.com/huggingface/lerobot) | Apache-2.0 | Hugging Face 的真实世界机器人学习库（PyTorch），同时提供数据集格式 LeRobotDataset、一批模仿学习 / 强化学习 / VLA 策略的实现，以及若干低成本机器人和遥操作设备的驱动与采集工具。 备注：LICENSE 为 Apache-2.0，文件内还附有所借用代码的 MIT / Apache 声明（Diffusion Policy、ALOHA、DETR 等）。README 没有说明 Hugging Face Hub 上各数据集与模型权重的许可，需逐个到其页面查看，不能默认与代码相同。 |

### 真机评测 · `s2r/real-world-evaluation`

输入部署到真机的策略与评测任务；输出真机上的成功率、与仿真结果的差异等指标，以及可复现的评测流程。

（还没有已登记的实现，也没有收录到合适的开源实现。）

## 跨段共用（shared）

三个阶段都要用到的基础能力：数据怎么存、怎么看、怎么采，机器人模型怎么描述，以及运动学与动力学的基础计算。

### 数据集格式 · `shared/dataset-format`

输入多路按时间对齐的观测、状态与动作记录；输出可存储、可分享、可被训练代码直接读取的标准化数据集。

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [LeRobot](https://github.com/huggingface/lerobot) | Apache-2.0 | Hugging Face 的真实世界机器人学习库（PyTorch），同时提供数据集格式 LeRobotDataset、一批模仿学习 / 强化学习 / VLA 策略的实现，以及若干低成本机器人和遥操作设备的驱动与采集工具。 备注：LICENSE 为 Apache-2.0，文件内还附有所借用代码的 MIT / Apache 声明（Diffusion Policy、ALOHA、DETR 等）。README 没有说明 Hugging Face Hub 上各数据集与模型权重的许可，需逐个到其页面查看，不能默认与代码相同。 |

### 可视化 · `shared/visualization`

输入图像、点云、位姿、关节状态、时间序列等多模态数据；输出可按时间回放、可交互查看的可视化。

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [Rerun](https://github.com/rerun-io/rerun) | MIT OR Apache-2.0 | 面向物理 AI 的多模态数据记录、查询与可视化工具：用 SDK 把图像、点云、变换、时间序列、关节状态、视频等按时间记录下来，在自带的查看器里回放和检查。 备注：二选一的双许可：仓库同时有 LICENSE-MIT 与 LICENSE-APACHE 两个文件（正文都已核对），Cargo.toml 的 license 字段写的是 MIT OR Apache-2.0。README 说明项目是 open-core 模式：本仓库里的内容保持开源免费，另有商业产品（数据目录 Rerun DB）不在本仓库内。 |

### 遥操作采集 · `shared/teleoperation`

输入操作者的手部、头部或主手设备的实时动作；输出驱动仿真或真实机器人的指令，以及同步录制的演示数据。

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [LeRobot](https://github.com/huggingface/lerobot) | Apache-2.0 | Hugging Face 的真实世界机器人学习库（PyTorch），同时提供数据集格式 LeRobotDataset、一批模仿学习 / 强化学习 / VLA 策略的实现，以及若干低成本机器人和遥操作设备的驱动与采集工具。 备注：LICENSE 为 Apache-2.0，文件内还附有所借用代码的 MIT / Apache 声明（Diffusion Policy、ALOHA、DETR 等）。README 没有说明 Hugging Face Hub 上各数据集与模型权重的许可，需逐个到其页面查看，不能默认与代码相同。 |
| [VisionProTeleop](https://github.com/Improbable-AI/VisionProTeleop) | MIT | 把 Apple Vision Pro 用于机器人研究的一套工具：头显上的应用把手部骨架、头部位姿等跟踪数据流式传到 Python 端，可用于真机遥操作、仿真内遥操作和第一视角数据录制。 备注：LICENSE 为 MIT，覆盖仓库代码。头显端的应用通过 App Store 分发，应用本身的使用条款本次未核对。 |

### 机器人描述与模型资产 · `shared/robot-description`

输入机器人的结构与参数；输出仿真器可直接加载的模型文件（URDF、MJCF、USD 等）及网格资产。

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [MuJoCo Menagerie](https://github.com/google-deepmind/mujoco_menagerie) | Apache-2.0 AND BSD-3-Clause AND BSD-2-Clause AND BSD-3-Clause-Clear AND MIT | Google DeepMind 维护的 MuJoCo 高质量机器人模型合集，按人形、四足、机械臂、末端执行器等分类，力求开箱即用；末端执行器里包含多款灵巧手。 备注：每个模型各有许可，不能一概而论：README 的 License 一节写明，模型的 XML 与资产文件适用各自子目录里的 LICENSE，其余内容为 Apache-2.0。README 的模型表里出现的许可有 BSD-3-Clause、Apache-2.0、MIT、BSD-2-Clause、BSD-3-Clause-Clear，spdx 字段据此写成 AND 组合。根目录的 LICENSE 是把各目录许可拼在一起的长文件，本次只读了开头约五分之一，后面可能还有其他许可——用哪个模型就要看哪个模型目录下的 LICENSE。 |

### 运动学与动力学计算 · `shared/kinematics-dynamics`

输入机器人模型与关节状态或目标位姿；输出正逆运动学、动力学量及其导数，供重定向、规划与控制调用。

| 收录的第三方技术 | 许可 | 做什么 |
|---|---|---|
| [mink](https://github.com/kevinzakka/mink) | Apache-2.0 | 基于 MuJoCo 的微分逆运动学 Python 库：每一步求解一个二次规划，得到在满足限位等约束的前提下尽量减小任务误差的关节速度。本目录内 GMR 把它列为人形重定向的依赖。 |
| [Pinocchio](https://github.com/stack-of-tasks/pinocchio) | BSD-2-Clause | 刚体动力学算法库（C++，带 Python 接口），实现正运动学、正逆动力学、质心动力学、接触求解等算法及其解析导数，是许多机器人控制、规划与重定向工具的底层依赖。 |

