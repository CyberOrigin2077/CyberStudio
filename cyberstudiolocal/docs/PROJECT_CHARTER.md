# CyberStudio Project Charter v1.0

> 项目纲领 · 2026.12.08
> 来源：项目负责人 2026-12-08 提供的文本，原样收录。本文件的修改按第 9 节执行。
> 现状与差距不写在这里：做到哪一步见 `docs/STATUS.md`，差距与迁移顺序见 `docs/ARCH_GAP_ANALYSIS.md`，未定事项见 `docs/PENDING.md`。

## 1. North Star — 项目北极星

**CyberStudio: The OpenClaw for Real2Sim2Real.**

CyberStudio 是面向物理智能研发的开源 Agent Harness 与软件基础设施，旨在使 Real2Sim、Sim2Sim 和 Sim2Real 领域的数据、算法、
模型、仿真环境及机器人实验资源能够被统一发现、调用、组合、执行、评测和持续改进。

长期科学愿景源于《CyberStudio: From GPU to PPU》：Making Physical Experience Programmable，即让物理经验成为可编程、可调度、
可度量和可复用的研发资源。

## 2. 项目定位

CyberStudio 是一个开放式研发平台，而不是某个特定机器人算法、训练框架、灵巧手控制器或固定的自主研究工作流。

平台面向整个 R2S2R 研究社区，支持研究人员从任意技术阶段进入，直接使用已有的上下游数据、算法和物理资产，并贡献自己的研究成果。

项目不以商业化为当前目标。

公司已有的 Ego 数据、感知、触觉处理、视频分割和语义标注等独家技术，通过公开数据或 API 向社区提供能力；其底层算法、源码、
模型权重和内部生产流程不要求公开。

其他技术领域优先筛选、复现、验证并封装成熟的第三方技术。

## 3. 核心架构

CyberStudio 由以下逻辑层组成：

### 3.1 CyberAgent Runtime

平台拥有自己的代理执行循环，不依赖使用者必须安装 Claude Code、Codex 或其他外部 Agent。

通用大模型通过 Model Adapter 接入，平台不负责研发通用基础大模型。

核心职责包括：

- Agent Loop、Tool Calling、Context、Session。
- 动态能力发现、Skill 与 Workflow 执行。
- 任务状态、权限、预算、异常恢复。
- 普通任务执行与自主科研。

通用代理基础设施优先复用成熟实现，不重复建设无领域差异的组件。

### 3.2 R2S2R Domain Harness

统一组织领域能力，包括：

- Capability Registry 与 Algorithm Manifest。
- Artifact Protocol。
- Task Template 与 Objective Spec。
- Evaluation Protocol。
- Research Skills 与 Workflow。
- Experiment Runtime 与 Research State。

基于已有实现渐进扩展，不因概念命名变化而重复建设已有模块。

### 3.3 R2S2R Capability Ecosystem

按照 Real2Sim、Sim2Sim、Sim2Real 建立可扩展的技术分类和能力目录。

每项能力可以拥有多个 Provider，包括：

- CyberOrigin 自研 API。
- 第三方开源算法。
- 本地执行程序。
- 远程 GPU 任务。
- 外部服务。
- 仿真和真实机器人接口。

算法实现应能够独立注册、替换和组合。

Awesome R2S2R 是技术知识目录，也是可执行能力生态的基础。已收录、已运行、已集成、已验证等状态必须如实区分，并尽可能由实际登记
及验证证据生成。

### 3.4 Execution Infrastructure

统一管理本地、远程、异步和物理实验任务。

Human PPU、Virtual PPU 和 Robotic PPU 构成物理经验的异构执行资源，PCC 是其部署基础设施。

执行系统应支持任务提交、状态查询、日志、预算、取消、结果登记以及适用情况下的恢复。

集群调度与真实机器人本地实时控制、安全保护保持分离。

### 3.5 Shared Data, Memory and Evaluation

统一管理数据、模型、轨迹、场景、实验结果和研究知识。

保留原生 Artifact，并通过标准化协议支持跨算法交换。

严格保留人类观测（H）、虚拟生成（V）和机器人测量（R）的证据来源与派生关系，不将模拟结果视为真实物理验证。

## 4. 两种核心运行模式

### Task Mode

面向普通研发任务，Agent 根据用户目标发现、选择并组合已有能力，执行任务并交付结果。

例如数据检索、感知 API 调用、视频处理、场景生成、重定向、策略评测等。

普通任务不强制经过 Research Loop。

### Research Mode

面向持续优化和自主研究，支持目标定义、候选假设、实验设计、执行、独立评测、证据分析及下一轮决策。

Research Strategy 与执行底座解耦，可以使用固定计划、随机策略、数值优化器或 LLM 驱动的决策策略。

研究状态应可持久化、可恢复、可审计。

## 5. 统一接口原则

1. 用户可以从 R2S、S2S、S2R 任意阶段进入，不强制运行完整 Pipeline。
2. Native Agent、External Agent、CLI 与 SDK 共享同一套领域能力和执行底座。
3. Agent 使用少量稳定工具动词与动态能力发现，不为每个算法重复构建工具接口。
4. 算法内部实现与平台编排逻辑解耦。
5. 标准化资产支持跨算法流转，同时保留第三方原生输出。
6. 统一评测协议，不强制所有算法使用统一 Loss 或 Reward。
7. 正式评测与训练优化分离，Agent 不得通过修改评价标准制造虚假提升。
8. 自研 API 与第三方技术采用统一的能力契约。
9. 安装和使用平台不应要求用户掌握整个 R2S2R 技术链。

## 6. Agentic 团队的研发边界

### 核心职责

- 建设 CyberStudio Agent Harness。
- 维护 R2S2R 能力分类、注册和发现机制。
- 集成公司已有的数据和 API。
- 封装成熟第三方算法。
- 建设通用实验执行、远程作业和资产管理。
- 建设 Task Mode 与 Research Mode。
- 支持仿真资产、机器人接口及 CyberHand 的接入。
- 建设可复现的评测和社区贡献机制。

### 非当前核心职责

- 自主研发通用大语言模型。
- 重复研发已有成熟物理引擎。
- 以提升某个特定 Policy 的成功率作为平台主要交付目标。
- 主动改进 SuperMimic 的网络结构、Reward、训练算法及世界模型，除非涉及平台集成所需的适配。
- 重新实现其他公司研发团队负责的核心算法。

公司其他研发团队的 CyberMimic、CyberRetarget、CyberWM 和 CyberHand 等成果，可以持续作为新能力接入平台。

## 7. 当前研发策略

**Framework First, Algorithm Integration Second, Algorithm Innovation as Needed.**

现有 Wuji / Dex-SuperMimic 研究线是平台的第一条真实验证路径，而不是 CyberStudio 的最终产品边界。

近期重点：

- 将真实算法接入通用 Registry 与 Runner。
- 建设轻量 Native Agent，实现自然语言驱动的真实任务执行。
- 建设本地及远程异步实验作业能力。
- 并行建设 Awesome R2S2R 能力分类目录。
- 接入公司真实数据或 API，验证非训练型任务。
- 通过性质不同的真实能力验证平台通用性。
- 在统一底座上逐步完善自主研究循环。

不等待所有算法研发完成才发布平台，也不为追求理论上的完美架构而停止真实集成。

第三方算法的运行集成与公开再分发是不同事项；开源发布时应遵守各自的代码、模型及资产许可。

## 8. 成功标准

CyberStudio 的阶段性成功应体现为：

- 用户可以通过自然语言、CLI 或 SDK 执行真实机器人研发任务。
- 新算法可以按照统一契约接入，不需要修改 Agent 核心。
- 不同算法产生的标准化资产可以被其他能力消费。
- 用户可以独立开展 R2S、S2S 或 S2R 研究。
- 本地和远程任务具有统一的执行与结果管理方式。
- 自主研究能够进行可恢复、可复现、可评测的实验迭代。
- 平台具有清晰的开放贡献路径和真实能力验证记录。

长期科学目标是通过人类、虚拟和机器人经验的协同调度，降低获得独立验证的物理智能能力所需要的时间和资源。

## 9. 架构治理

本文件定义项目稳定目标、架构原则和研发边界，不定义不可变的具体代码结构。

允许根据真实集成经验调整接口、模块、依赖、技术选型和开发顺序。

任何改变项目核心定位、研发边界或关键架构原则的决策，需要明确提出、记录理由，并获得项目负责人确认。

不得因为单个任务、单个机器人、单个算法或一次会话中的临时需求，改变整个平台的长期方向。

所有开发代理应将本文件作为架构决策的共同依据。
