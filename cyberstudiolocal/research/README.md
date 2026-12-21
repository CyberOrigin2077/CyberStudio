# research/ — 外部科研 CC 工作区（受控模式）

> 日常算法研发已改到与本仓库平级的独立工作区 `CyberResearch`（完整可写，不用钩子）。这里的受控模式保留，用于将来的外部用户与 Agent 科研能力评测。

这里给“按研究问题另开的 Claude Code / Codex 会话”使用。平台（`src/`）、评测（`bench`/Audit）与隐藏参数（`vault/`）受保护；
研究会话只通过 `cyber` CLI 或 `cyberstudio.sdk` 读写共享实验库。

## 开一个研究会话

```bash
source .venv/bin/activate                  # 在项目根目录激活虚拟环境（cyber 命令）
cd research
export CYBER_SESSION=sysid-lowbudget      # 会话名：出现在所有运行、预算流水与记忆条目里
mkdir -p sessions/$CYBER_SESSION && cp templates/NOTES.md sessions/$CYBER_SESSION/
claude                                     # 必须在本目录启动：.claude/settings.json 固定 researcher 身份并注册防护钩子
```

防护由 `.claude/hooks/guard.py`（PreToolUse 钩子）在每次工具调用前按仓库在本机的实际位置判定，克隆到任何机器、
任何路径都生效：不能读 vault 与平台会话记录，仓库内只能写 research/（其防护配置除外）。钩子固定用 `/usr/bin/python3`
（macOS 需装 Xcode 命令行工具；没有时退回 PATH 上的 python3），以 `-I -S` 隔离模式启动，不受用户级启动文件与 PATH 影响；
解释器缺失或钩子出错时所有工具调用一律拒绝。本目录的设置还关闭了自动记忆（它按 git 根目录存放，会与平台会话共用），
并把计划文件放到 `sessions/.plans/`。新机器上先确认：

```bash
cyber doctor                               # 看 research_guard 一项：按本机路径核对判定逻辑
bash ../tests/e2e/research_guard_e2e.sh    # 用本机已登录的 claude 发起真实调用，核对钩子确实生效（消耗少量额度）
```

这些规则与 `CYBER_STRICT_TOKENS=1` 是协议级保护（Bash 部分是尽力而为的文本分析），真正的强隔离见 `../docs/ARCHITECTURE.md` §6。

会话里先读 `CLAUDE.md`（工作约定）、`../docs/RESEARCH_GUIDE.md`（接口）、`../docs/STATUS.md`（能力边界）。

## 目录

- `templates/`：研究笔记、ExperimentSpec 模板、SDK 分析示例；Sim2Sim 优化研发线的候选控制器
  （`controller_candidate.json`）与 Hidden 黑盒探测请求（`hidden_probe_request.json`）模板，用法见 `CLAUDE.md`。
- `sessions/<会话名>/`：该会话的笔记、脚本、候选算法（Python 模块名用下划线）。
- `candidates/`：准备提交平台评审的候选（Evolving SDK：平台组复核、补单测后才能升为 builtin）。

## 示例

`sessions/example_e15/`：E15（固定 vs 主动探测）在 3 次探测预算下的零增益结果与下一步计划，
以及一个以 `research.example_e15.*` 登记的候选算法（随机选择激励的对照基线）。
