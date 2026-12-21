# 给开发代理的说明（Codex、Claude Code 及其他）

## 先读这个

**`docs/PROJECT_CHARTER.md` 是架构决策的共同依据。** 它定义项目的稳定目标、架构原则和研发边界。
改变核心定位、研发边界或关键架构原则的决定，要明确提出、记录理由，并得到项目负责人确认；
不要因为单个任务、单个机器人、单个算法或一次会话里的临时需求改变平台的方向。

一句话：CyberStudio 是 Real2Sim2Real 的开放式研发平台（Agent Harness），不是某个机器人算法。
**Wuji Hand 与 Dex-SuperMimic 是用来验证平台的内容，不是平台本身。** 我们不改进这些算法的内部
（网络结构、Reward、训练方法），除非它挡住了平台集成。

## 现状在哪里看

| 想知道 | 看 |
|---|---|
| 做到哪一步、每次交付的验证结果 | `docs/STATUS.md`（每次交付在最上面追加一节，旧记录不删） |
| 还没定的事项与施工中做出的设计决定 | `docs/PENDING.md` |
| 现有代码与目标架构之间的差距 | `docs/ARCH_GAP_ANALYSIS.md` |
| 实施路线图（开发基准）：五个里程碑、三大研究领域的生态建设与参考技术栈 | `docs/ROADMAP.md` |
| M1 的详细技术设计与收尾决定（M1 已结束，决定见第 9 节）：改了哪些文件、接口、数据迁移、测试与任务拆分 | `docs/M1_DESIGN.md` |
| RS-3（人手数据进仿真）的真实实现调研，没有选定 | `docs/RS3_SURVEY.md` |
| 目标架构（第一版讨论稿，负责人还没有确认；定稿前以纲领为准） | `docs/TARGET_ARCHITECTURE.md` |
| 算法清单、子进程适配器、数据协议怎么写 | `docs/CONTRACTS.md` |
| Wuji 这条验证路径怎么跑 | `docs/SIM2SIM_LAB.md` |
| 自带代理怎么用、由什么组成、密钥怎么处理 | `docs/AGENT.md` |
| 怎么安装、数据放在哪、内容提供方怎么登记 | `docs/INSTALL.md` |
| 产品 Demo：让 Claude Code / Codex 做一次真实的研究 | `docs/DEMO.md` |
| 各子系统的真实状态（面板据此显示） | `src/cyberstudio/modules.py` |
| 能力目录（阶段 → 能力 → 实现，状态如实区分） | `docs/AWESOME_R2S2R.md`（由 `cyber catalog --markdown` 生成，不手工编辑） |

## 工作约定

- **证据如实标注，不造数。** 产物与结论都带证据类型（`fixture` 合成 / `mock` 占位 / `sim` 仿真执行 V / `human` 真人数据 H 与它的派生 / `real` 真机执行 R）；
  仿真结果不当作真机验证；没有运行过、没有核对过的事直接写“没有”。标准只能收紧，不能为了让结果好看而放松。
- **正式评测与训练优化分开。** 不通过修改评测协议、阈值或种子来制造提升。
- **新能力按契约接入，不改核心。** 算法写清单（能力标识、执行环境、输入输出），经登记表与运行器执行；
  不要为某个算法在平台核心里加特例，也不要把机器相关的路径写进清单。
- **开发在分支上进行，不直接提交到 `main`。** 只在被要求时提交和推送。
- **不入库的东西**：`var/`、`vault/`（实验库、封存参数、令牌）；`third_party/*/checkout/`、`third_party/*/weights/`
  （上游源码与权重，许可见 PENDING 的 P-21）。
- **改内置实现要升版本**：动了 `src/singlefinger/` 的算法，或者核心里它用到的 `physics/`、`sysid/`、`bench.py`、`targets.py`，就在
  `src/singlefinger/ops/builtins.py` 里升用到它们的内置实现的版本号，并记进 `tests/unit/builtin_contents.json`（漏了测试会提示）。
  核心的其他改动不用升，已有的实验库由平台身份执行 `cyber init` 登记新的核心构建。
- **测试**：`.venv/bin/python -m pytest -q`（全量约 4 分钟）；面板：`node --test tests/web/*.test.mjs`。
  改了正式算法的执行路径，要重跑全量，还要跑参考技术栈的回归（默认不跑）：`.venv/bin/python -m pytest -m regression`（RS-2，约 1.5 分钟），
  与 `.venv/bin/python scripts/rs1_regress.py --platform`（RS-1，要有上游环境、权重与产物包，约 1.5 分钟）。里程碑交付时也要跑。
- **实验与回归脚本默认写临时目录、用独立的实验库**，不往数据根目录与正式实验库里写；清理时只删能明确归属本次实验的文件。
- **共用的 GPU 主机**（PENDING 的 P-22、P-27）：用之前看一眼占用，只用空闲的卡，作业目录用完清理。
- 受控的研究会话另有一份说明：`research/CLAUDE.md`（角色、预算与防护钩子），与这份不冲突。
