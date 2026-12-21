# CyberStudio

CyberStudio 是 Real2Sim2Real 的开放式研发平台。真实的机器人算法、仿真与素材，在这里都是代理能调用的**能力**；每次运行、对照与结论
都留下证据和来历。接上 Claude Code 或 Codex，说一句话，它就能做一次机器人研究，你在面板上看得见整个过程。

## 上手

```bash
uv build --wheel && uv tool install dist/cyberstudio-0.2.0-py3-none-any.whl     # 还没有发布到软件源，从仓库构建
cyber onboard                                                  # 建实验库，检查环境
cyber --as platform provider setup hand2sim --opt fetch=1      # 取第一份内容：人手录像 → 仿真灵巧手（约 400 MB）
cyber mcp config                                               # 给出接 Claude Code、Codex 的那一条命令
cyber serve                                                    # 面板：http://127.0.0.1:8765
```

`cyberstudio` 与 `cyber` 是同一个命令，两种写法都能用。

接好之后，在 Claude Code 或 Codex 里说：“平台里有一段人手录像，怎样让仿真里的 Allegro 灵巧手做得最像？像做研究那样做。”
完整的例子与验证到哪一步，见 [docs/DEMO.md](docs/DEMO.md)；安装见 [docs/INSTALL.md](docs/INSTALL.md)，代理怎么接见 [docs/AGENT.md](docs/AGENT.md)。

> 定位与架构决策的依据是 [docs/PROJECT_CHARTER.md](docs/PROJECT_CHARTER.md)。状态记录见 [docs/STATUS.md](docs/STATUS.md)，
> 路线图见 [docs/ROADMAP.md](docs/ROADMAP.md)，待确认事项见 [docs/PENDING.md](docs/PENDING.md)。
>
> 下面写于更早的“三引擎”阶段（依据《三大核心引擎联合研发总规划》与架构原型 `CyberStudio-v0.1.html`），内容仍然准确，组织方式以纲领为准。

## 两阶段 MVP（均已跑通）

| 阶段 | 内容 | 证据类型 |
|---|---|---|
| 1 · Mock 框架验证 | 合成 Episode → Mock Retarget → RobotReference → Mock Mimic 训练/导出 → 执行 → 评分 → 技能/失败证据；管线 B 用解析响应替身走通 Source / Hidden / 拟合 / 留出 / Audit 接口 | `fixture` |
| 2 · MuJoCo 单指 | 参数化单指 MJCF（MCP/PIP 伺服 + DIP 绳驱耦合）上，用基础控制器完成真实 Source / Hidden Target 探测、轨迹比较、参数拟合、留出验证，再检验“模型改善 → 控制改善”；**不依赖 Retarget 与 Mimic 插件** | `sim` |

本机真实库演示（修复后的代码；隐藏参数随机且不公开）：留出预测 RMSE 0.0483 → 0.0030 rad（残差尺度 1.01，即达到传感器噪声水平）；
在辨识 Twin 上整定的控制器在隐藏目标 T0 上 15/15 通过（平均滞后 4.1 ms，RMSE 0.0051 rad），在名义 Twin 上整定的只有 6/15
（滞后 20.2 ms，RMSE 0.0142 rad；2026-12-07 用当前代码复跑为 5/15——名义控制器的平均滞后贴近 20 ms 阈值，通过数在各轮间波动，
跟踪误差稳定）。E15：3 次探测预算下固定与主动探测无差别；1 次预算下主动探测 3/3 种子更优（预注册主张经证据门槛确认）。
以上均为单指仿真结果，不代表 CyberHand；T0 阈值仍是草案。审查与修正记录见 docs/STATUS.md。

## v0.4 · Sim2Sim Research Lab（公开参考手）

冻结策略的跨仿真后端对照：公开 Dex-SuperMimic 的 Wuji Hand 2 方块翻转任务与公开权重，Source = 上游 mjlab / MuJoCo Warp（GPU），
Deploy = 本仓库 `src/sim2sim/deploy` 的 CPU MuJoCo 独立部署回路，外加 Hidden Target 与 Independent Audit。S01–S06 已真实运行，
S07 只有探测规划。设计、协议与接入新任务 / CyberHand 的步骤见 [docs/SIM2SIM_LAB.md](docs/SIM2SIM_LAB.md)，结果见
[docs/reports/case-s2s-wuji-reorient.md](docs/reports/case-s2s-wuji-reorient.md) 与面板“仿真实验 → Sim2Sim 实验室”。
上游源码与权重按 `scripts/fetch_dex_supermimic.sh` 拉取到本地，不进仓库（许可见 PENDING P-21）。

## 在源码检出里开发

```bash
git clone https://github.com/zhikangSu/CyberAgent.git && cd CyberAgent   # 私有仓库；var/、vault/ 不在仓库里，由 init 生成
uv venv .venv && uv pip install --python .venv/bin/python -e ".[dev]"   # numpy / scipy / pydantic / mujoco
.venv/bin/cyber --as platform init            # 实验库 var/、vault/（隐藏参数、审计种子、角色令牌）
.venv/bin/cyber --as platform demo all        # Mock 阶段 + MuJoCo 阶段 + E15 对照
.venv/bin/cyber serve                         # 可视化研发控制中心 http://127.0.0.1:8765（默认只读；--allow-cancel 开启取消）
.venv/bin/python -m pytest -q                 # 单元 + 验收 + 加固回归，共 46 项（约 1.5 分钟）
```

常用命令（`--json` 输出机器可读结果）：

```bash
cyber status                                  # 总览；cyber status <run> 看单个运行
cyber plan fixtures/specs/pipeline_b_finger.json          # 预演：触发节点、缓存命中、越界、预算
cyber run  fixtures/specs/pipeline_b_finger.json --key k1 # Full；重复提交同一幂等键返回既有运行
cyber run  spec.json --mode partial --nodes fit --from-run <run>
cyber replay <run> [--env hidden] [--pin reference.reference=<artifact>]   # 训练调用为零
cyber recover                                 # 运行中断、或者和它的作业失联了：接着做，不会重复提交
cyber compare <runA> <runB> --interventions fit.config.params
cyber experiment run exp.json && cyber experiment report <exp>
cyber probe hidden/finger-h1 --kind chirp --channels mcp,pip --amplitude 0.15   # 扣 1 次预算
cyber feedback export <run>                   # 给负责人的证据包
cyber --as auditor audit <candidate>          # 独立 Audit（需冻结协议：cyber --as platform bench freeze T0）
cyber --as platform bench propose T0 --changes th.json   # 评测负责人在冻结前修订阈值（开新草案版本）
cyber twin inspect cyberhand.urdf --png p.png # URDF/MJCF 到件检查：关节/质量/惯量/执行器/绳驱/碰撞
cyber --as platform init                      # 也用于代码更新后刷新正式算法登记（代码摘要）
```

## 目录

```
src/cyberstudio/      平台代码（正式算法，受保护）——模块边界见 docs/ARCHITECTURE.md
src/singlefinger/     自带的示例内容：单指系统辨识（内置实现、任务、管线 A 与 B）
src/cyberstudio/web/  可视化研发控制中心（cyber serve；随包安装）：总览 / 仿真实验 / 研发管线 / 性能演进 / 科研中心 + 开发者工具，见 docs/DASHBOARD_REDESIGN.md
fixtures/specs/       标准运行规格（cyber fixtures 生成）   fixtures/manifests/  算法清单样例
fixtures/adapters/    外部团队子进程适配器样例
research/             外部科研 CC 工作区·受控模式（CLAUDE.md、.claude/settings.json、模板、会话目录）
../CyberResearch/     独立算法研发工作区（完整可写；上游 Dex-SuperMimic + Wuji Hand 2.2；bendi GPU；结果导入本仓库）
docs/                 ARCHITECTURE / RESEARCH_GUIDE / CONTRACTS / STATUS / PENDING / schemas/
tests/                单元测试 + HTML 首轮验收场景 1–5 + 物理阶段验收
var/  vault/          本地实验库与隐藏参数（不入库）
```

## 身份

`CYBER_ROLE`（默认 `researcher`）· `CYBER_SESSION`（研究会话名）· 特权角色 `platform` / `auditor` / `owner:<team>`
需 vault 令牌（能读 vault 的操作员自动取得；`CYBER_STRICT_TOKENS=1` 时须显式 `CYBER_TOKEN`）。
点名要特权身份却没有通过认证时直接报错退出（退出码 3），不会降成研究者继续执行；权限表里没有登记的操作一律拒绝。
单机部署时隔离是协议级的（拒绝留痕、承诺摘要、科研 CC 权限配置）；需要强隔离时把 `CYBER_VAULT` 放到另一系统用户或主机。
