# CyberStudio · 本地平台（cyberstudiolocal）

这个文件夹是 CyberStudio 平台本体：算法与能力的登记表、运行器、给 Claude Code 和 Codex 用的 MCP 入口、研究会话、研究团队的角色与经验、面板。
它能在一台机器上独立运行，研究里的训练可以发到一台共用的 GPU 服务器。
同仓库里的 `CyberMimic/` 是训练代码（Dex-SuperMimic），平台把它当作一种能力来调用；`CyberStudioWeb/` 是给研究者看的独立展示版，只读本地素材。

## 理想中的架构

![架构图](docs/architecture.png)

*图来自官网首页，标着 Proposed architecture，是设计目标，不是现状。*

研究者用一句话给出研究目标（经 MCP 或 SDK）。CyberAgent 负责编排：先从 CyberMemory 取已有的工具和结论，再把活分给五个专业代理：数据、Real2Sim、训练、机器人、诊断。
每一步的结果先由诊断找出哪里出错，再由独立审核复查过程，最后交封存的案例库验收。做成的方法和踩过的坑沉淀回 CyberMemory，下一次研究直接用。
缺工具时，代理在沙箱里自己造，交独立审核后再用。

| 节点 | 职责 | 平台里对应的东西 |
|---|---|---|
| Research goal（MCP · SDK） | 研究者提目标的入口 | `cyber mcp`（MCP 服务）、命令行与 Python SDK |
| CyberAgent（Orchestration） | 理解目标、组队、委派、汇总、定下一步 | 角色 `cyberagent-lead`；智能由宿主（Claude Code、Codex）提供 |
| CyberData（Human PPU） | 查询、选择人的数据，核对同步与质量 | 角色 `cyber-data`；人手录像适配器（`src/hand2sim/`） |
| CyberScribe（Real2Sim） | 人、物体、场景进仿真，做重定向和参考 | 角色 `cyber-scribe`；单手重定向的两种算法 |
| CyberMimic（Virtual PPU） | 训练策略 | 角色 `cyber-mimic`；Dex-SuperMimic 按契约接入；F501 用通用 PPO / A2C |
| CyberDex（Robotic PPU） | 机器人模型、驱动、真机实验 | 角色 `cyber-dex`；机器人手登记（Allegro、Wuji、cyberDex V1） |
| Diagnosis（CyberPhysics-Diag） | 找最早出错的事件，分清是哪一层的问题 | 角色 `physics-diag`；物理基线作业只能由它提交 |
| Audit（Independent review） | 独立复查过程和结论 | 角色 `audit` 和审核清单 |
| CyberPhysics-Eval（Sealed cases） | 冻结标准，独立验收 | 角色 `physics-eval`；正式复验只能由它提交 |
| CyberMemory（Shared experience） | 共享的经验与结论 | SQLite 实验库、内容寻址资产库、经验卡、按步骤排的同事经验 |

九个角色模板在 [src/research_team/roles/](src/research_team/roles/)，比图上多一个 `memory-curator`（经验整理）。

图下方的八个阶段：

1. **Define**：把一句话的目标写成可检查的研究目标。
2. **Compose**：按目标组建代理团队，取出能用的工具和经验。
3. **Dispatch**：把活委派给专业代理，带上预算和权限。
4. **Diagnose**：失败时找最早出错的环节。
5. **Redirect**：按诊断结果改方向，转交给对应的代理。
6. **Audit**：独立复查过程，看有没有作弊、漏条件。
7. **Qualify**：用冻结的标准正式验收。
8. **Reuse**：把方法和经验存下来，下次复用。

## 现在做到哪一步，做了哪些妥协

架构里的每个节点在平台里都有对应的角色或代码，但大多只做了最小的一版。主要的限制是：数据只有一份、没有真机、算力是一台共用服务器、真正跑过的研究还很少。

| 理想 | 现在的做法 | 为什么 | 补上需要什么 |
|---|---|---|---|
| 五个专业代理分工 | 九个角色模板都在，写了职责、边界、输入、权限、预算、产出和交回规则。12 月 21 日两次试跑里子代理起过，共登记 15 次委派。但 433 次尝试里记了角色的只有 3 次，都在平台强制的两道门上：物理基线由诊断角色提交，正式复验由验收角色提交。本机和服务器上的尝试不记是谁做的，所以实际的分工比例现在量不出来 | 一次研究由一个宿主对话来跑，每起一个子代理都要花钱、要协调；团队协议有摩擦，试跑里挡住过一次正式复验 | 按 12 月 21 日复盘的改法减少协议摩擦（如自动授予提交平台作业的权限）；让本机尝试也记下是谁做的 |
| CyberData：从大量录像里查询、选择 | F501 研究只有一段录像，素材包由平台预先做好，研究时没有可选的；12 月 21 日两次试跑都没派数据角色；采集设备录到的腕部触觉原始值平台还不读 | 数据量和标注还没到位 | 多段录像和标注；读采集设备的原始格式（MCAP、触觉） |
| CyberDex：仿真验证过的策略上真机，结果回流 | 没有真机，全部结果是仿真；机器人角色只做模型接入和适配；Sim2Real 一段没有运行过 | 没有可用的真机实验单元 | 真机和它的接口；平台里 Real 目标现在是“不可用”状态 |
| CyberScribe：人、物体、场景自动进仿真 | 单手的手部重定向接了两种真实算法（dex-retargeting、mink IK），不带物体；双手带物体、全身重定向没做。F501 的参考来自同事整理的素材包，修参考由研究代理按推荐路线自己做 | 双手带物体的做法只在试用工具里，还没接进平台 | 把双手、物体、全身重定向按契约接进来 |
| CyberMimic：按需调度的算力 | 一台多人共用的 8 卡服务器，经 ssh 使用，只用空闲的卡；按授权的墙钟时间记账，不够时要人在终端里延长；F501 研究在服务器上用 CPU 跑物理，GPU 只更新策略；本机只做轻量检查 | 没有集群和调度器；卡是共用的 | GPU 排队调度；F501 的搜索和训练接入 GPU 批量仿真（复盘提议，未做） |
| CyberPhysics-Eval：封存的案例库 | 有实际用途的冻结验收标准只有 F501 的点火和拉椅，都在仿真里。最早做框架测试时给单指任务和 Wuji 翻方块也定过冻结协议，那只是用来验证平台，没有实际用途。同事建议的鲁棒分级（路线里叫 R0–R4）还没有对应的验收作业 | 案例要人一项项定标准，现在只定了这些 | 更多封存案例；分级验收按冻结标准的变更流程由人确认（P-47） |
| Diagnosis：平台判定每一步是否过关 | 只有正式验收由平台按冻结标准判。推荐路线里每一步的出口检查，由代理自己复看、自己记录 | 哪些检查做成机器判据，口径要人定 | 定下口径，把候选检查做成平台的机器检查（P-44） |
| Audit：独立代理复查过程和结论 | 有审核角色和清单，结案时用；审核必须引用作业和复验的记录。F501 没有自动的独立复跑。最早的单指测试里做过一个封存的审计环境，只是框架测试 | 每个任务的复跑条件要单独写 | 给 F501 写独立复跑的条件 |
| CyberMemory：跨任务共享、能检索的经验库 | 本地 SQLite 加内容寻址的资产库。经验有两套并存：早先的经验卡，和 12 月 21 日按步骤整理的同事经验。查询是字面关键词加现象目录，没有语义检索。代理记回的新现象留在会话目录里，等人核对。推荐路线只有 F501 这一条 | 只有一个任务的经验，看不出怎么通用 | 两套经验定一套（P-48）；语义检索（P-49）；新现象的并入流程（P-45） |
| 一个代理系统跑完每一步 | 不自己造代理循环。Claude Code、Codex 经 MCP 接进来，获得平台的领域能力；自带的代理很薄，模型外接 | 三家宿主已经有子代理和编排，自己造是重复劳动 | 纲领相关条文待负责人确认（P-34） |
| 缺工具时在沙箱里造，交独立审核 | 研究代理可以在自己的工作区写脚本和工具；候选算法可以登记在 `research.*` 命名空间，版本不可变。没有沙箱测试，也没有“造出来的工具经审核后进入平台”的流程；接新的优化器仍要开发者登记适配器 | 先把已有能力跑通 | 沙箱测试和发布流程 |

**验证范围。** 真正拿来做研究的是两类内容：F501 的 Apollo 加 CyberHand 两个任务（点火、拉椅）；人手录像到仿真灵巧手（hand2sim，单手）。单指系统辨识和 Wuji 翻方块是最早用来验证平台框架的测试，没有实际用途，现在只当回归测试留着。
F501 两个任务的试跑都没有通过正式验收。带推荐路线的第一次真实研究（点火）在 12 月 22 日刚启动，还没有结果。

**证据边界。** 所有结果都是仿真或合成数据上的，没有真机证据。F501 的素材包随文件夹放在 `assets/f501-kit/`（见 [assets/README.md](assets/README.md)）。不在仓库里的有：上游源码与权重、采集设备的完整原始录像、cyberDex V1 的厂家模型。
所以平台本身、测试、随包的示例和 F501 的素材都在这里；做 F501 研究还要自己准备一台 GPU 服务器。

## 能独立运行的范围

不需要私有素材就能跑的：

- 安装、建实验库、面板（`cyber onboard`、`cyber serve`）。
- MCP 入口，接 Claude Code 或 Codex（`cyber mcp config`）。
- 终端欢迎界面：在终端里直接输入 `cyberstudio`，会打开圣诞版的欢迎界面，可以选 Claude Code、Codex、本机演练或打开工作台。界面本身不需要素材；F501 的任务要先登记素材包，见下面“用它做一次研究”。
- 最早的框架测试（单指示例）：`cyber --as platform demo all`，可以用来确认安装没问题。
- 人手录像到仿真灵巧手：公开的手模型、示例录像和权重由命令下载（约 400 MB）。
- 单元测试（`.venv/bin/python -m pytest -q`），需要私有素材的测试会自动跳过。

需要另外准备的：

- F501 研究：素材包已随带（`assets/f501-kit/`），还要一台装好 CUDA PyTorch 与 MuJoCo 3.17.0 的 Linux GPU 服务器。
- Wuji 翻方块的训练与回归：上游 Dex-SuperMimic 源码与权重（`scripts/fetch_dex_supermimic.sh` 拉到本地，许可见 PENDING 的 P-21）。
- cyberDex V1 手：厂家导出的模型文件，不入库。

## 上手

```bash
uv build --wheel && uv tool install dist/cyberstudio-0.2.0-py3-none-any.whl     # 还没有发布到软件源，从仓库构建
cyber onboard                                                  # 建实验库，检查环境
cyber --as platform provider setup hand2sim --opt fetch=1      # 取第一份内容：人手录像 → 仿真灵巧手（约 400 MB）
cyber mcp config                                               # 给出接 Claude Code、Codex 的那一条命令
cyber serve                                                    # 面板：http://127.0.0.1:8765
```

`cyberstudio` 与 `cyber` 是同一个命令。接好之后，在 Claude Code 或 Codex 里说：“平台里有一段人手录像，怎样让仿真里的 Allegro 灵巧手做得最像？像做研究那样做。”
完整的例子见 [docs/DEMO.md](docs/DEMO.md)，安装见 [docs/INSTALL.md](docs/INSTALL.md)，代理怎么接见 [docs/AGENT.md](docs/AGENT.md)。

在源码检出里开发：

```bash
uv venv .venv && uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/cyber --as platform init            # 实验库 var/、vault/（不入库）
.venv/bin/cyber --as platform demo all        # 最早的框架测试，确认安装没问题
.venv/bin/python -m pytest -q                 # 测试
```

## 用它做一次研究（F501）

先登记素材包和服务器（一次即可），再让平台准备一个研究工作区：

```bash
cyberstudio studio research-lab prepare --kit assets/f501-kit --runs "$RUNS" \
  --server "$SSH_ALIAS" --work "$REMOTE_JOBS" --python "$REMOTE_PYTHON" --gpu "$GPU_ID" --install-backend --activate
cyberstudio studio research-lab prepare-app --task ignite --minutes 180   # 建工作区和说明，打印会话号与工作区位置
```

在 Claude 桌面 app 里新开一个对话，工作目录选上面打印的工作区，它就是这次研究的宿主。旁边开一个终端起守护和看板：

```bash
cyberstudio studio research-lab watch <session>              # 看守本机内存、服务器运行与平台作业，刷新看板
cyberstudio studio research-lab extend <session> --minutes 60 # 服务器时间不够时由人在终端延长
cyberstudio studio research-lab status <session>
```

也可以不用 app，直接在终端发起：`cyberstudio studio research-lab start --host claude --task ignite --minutes 180 --execute`。
细节见 [docs/FIRST_USE.md](docs/FIRST_USE.md)。

## 推荐路线与同事的经验

- 推荐路线 [f501-reference-first.json](src/research_team/workflows/f501-reference-first.json) 有 8 步：锁定输入，对齐示范定接触顺序，修参考，参考的物理检查，无扰动完整执行，小扰动，物理参数变化，训练网络策略。顺序按两位同事的做法排。它是推荐，不强制，跳步照常运行。
- 经验数据 [f501.json](src/research_team/experience/f501.json) 共 273 行，来自两位同事的调试文档，按步骤、动作段和现象排，每行带出处。
- 研究中查：`studio_lab(action='route')` 看路线和进度，`studio_lab(action='experience', step=…, segment=…, query=…)` 查经验；`./research --step S3 --phenomenon "一句话"` 记录时会自动给出最相近的几行。
- 记回：`studio_lab(action='experience_add', row={…})` 写到会话目录，标明是代理记的，人核对后才会并入随包经验。

## 文档

| 想知道 | 看 |
|---|---|
| 定位与架构原则 | [docs/PROJECT_CHARTER.md](docs/PROJECT_CHARTER.md) |
| 做到哪一步、每次交付的验证结果 | [docs/STATUS.md](docs/STATUS.md) |
| 还没定的事项 | [docs/PENDING.md](docs/PENDING.md) |
| 现有代码与目标架构的差距 | [docs/ARCH_GAP_ANALYSIS.md](docs/ARCH_GAP_ANALYSIS.md) |
| 目标架构讨论稿 | [docs/TARGET_ARCHITECTURE.md](docs/TARGET_ARCHITECTURE.md) |
| 路线图 | [docs/ROADMAP.md](docs/ROADMAP.md) |
| 算法清单、适配器、数据协议怎么写 | [docs/CONTRACTS.md](docs/CONTRACTS.md) |
| 安装与数据位置 | [docs/INSTALL.md](docs/INSTALL.md) |
| 代理怎么接 | [docs/AGENT.md](docs/AGENT.md) |
| F501 研究入口 | [docs/FIRST_USE.md](docs/FIRST_USE.md) |
| 各子系统的真实状态 | [src/cyberstudio/modules.py](src/cyberstudio/modules.py) |
| 给开发代理的说明 | [AGENTS.md](AGENTS.md) |

更早阶段（两阶段 MVP、Sim2Sim 实验室、常用命令）的总览保留在 [docs/README_M1.md](docs/README_M1.md)。
