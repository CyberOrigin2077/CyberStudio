# 科研 CC 接口指南（CLI / Python SDK）

外部科研会话在 `research/` 中工作（见 `research/CLAUDE.md`）。所有接口经过同一服务层，权限、预算、记录与证据规则一致。

## 1. 身份与会话

```bash
export CYBER_SESSION=sysid-lowbudget     # 会话名进入运行、预算流水、记忆条目
cyber whoami                             # researcher@sysid-lowbudget
```

## 2. 看清现状

```bash
cyber --json status                      # 总览：运行、任务、目标、预算、模块状态
cyber target list                        # Source / Hidden / Audit / Mock / Real 与承诺摘要
cyber budget --target hidden/finger-h1   # 科研共享额度：已用 / 授予 / 剩余
cyber bench list && cyber bench show T0  # 协议版本、阈值、冻结状态、评测种子
cyber twin list                          # Twin 主版本、候选与晋升历史
cyber modules                            # PDF 34 子系统在代码中的真实状态
cyber runs --session-filter <会话>        # 运行历史；cyber status <run> 看节点、尝试、预算流水
cyber events <run> --follow              # 实时事件
```

## 3. 探测与辨识（管线 B）

```bash
# 单次探测（Hidden 扣 1 次；安全校验在目标侧执行：限位裕量、阶跃幅值、指令变化率、时长）
cyber probe hidden/finger-h1 --kind chirp --channels mcp,pip --amplitude 0.15 --duration 3
cyber probe source --kind step --channels mcp --amplitude 0.25        # Source 不扣预算、含特权观测
# 标准管线：同输入双支 → 比较 → 拟合 → 留出 → 两个 Twin 上整定控制器 → 隐藏目标评测 → 冻结 → Mock
cyber plan fixtures/specs/pipeline_b_finger.json
cyber run  fixtures/specs/pipeline_b_finger.json
# 只改拟合白名单，复用已有观测（Partial）
cyber run my_b.json --mode partial --nodes fit --from-run <run>
```

可调项（以 `cyber --json registry list` 中的 `config` 为准）：`builtin.sysid.fit.params`（白名单，`default` = 模板
`fit_default`）、`multistart`、`max_nfev`；`builtin.sysid.active_fit.strategy`（`dopt`/`fixed`）、`budget_probes`、
`fixed_schedule`；`builtin.probe.design.probe_ids`/`custom`；`builtin.controller.tune.max_nfev`/`n_train_refs`。
`finger-v1` 参数与先验见 `cyber --json twin list` 的 `param_specs`（默认白名单不含 `mass_scale`、`damping_dip`、`force_limit`）。

拟合报告（`FitReport`）的诊断：`residual_scale`（≈1 表示达到噪声水平；>3 标记 model_mismatch）、`std`（近似标准差）、
`correlation`、`flags`（`weak_direction` 整体缩放类弱方向、`coupled`、`weakly_identifiable`、`at_prior_bound`）、
`delay_profile`、`alternatives`（代价相近但参数显著不同的多组解）。

## 4. 实验与对照（通用）

ExperimentSpec 用**覆盖路径**声明干预：`<node>.config.<key>`、`<node>.op`、`<node>.inputs.<name>`、`budget.<res>`；
换模块时可整体替换 `<node>.config` / `<node>.inputs`（值为对象），干预声明写 `<node>` 即覆盖其全部子路径。
`fixed` 声明必须一致的命名条件：`task`、`scorer`、`domain`、`eval_seeds`、`robot`、`hardware`、`budget`。

```bash
cyber experiment run research/templates/experiment_template.json
cyber experiment report <exp>        # 每个 arm vs 对照：有效配对数、model / control / cost 三段、逐种子、证据类型
cyber compare <A> <B> --interventions fit.config.params    # 任意两份运行；差异超出声明 → 仅描述性并列
cyber compare <A> <B> --interventions retarget.op          # 换实现：它自带的代码、独有的参数不用再列；两边都有的参数不同仍要列
cyber comparisons                                          # 做过的两两对照，与它们的报告现在过没过期
# 对照签名包含：算子版本、清单与代码摘要、环境锁、解析后配置、锁定输入、固定输出 <node>.outputs.<name>、预算与种子；
# 种子不同要声明 seed；Replay/Partial 与基线比较时，相同的固定输出不算差异
```

典型对照类型：
- Retarget：`reference.config.smooth_weight`，或 `reference.op` 换成团队候选（固定冻结控制器做 Replay）。
- Mimic：`train.op` / `train.config.*`（同预算、同种子重训）。
- Physics：`ctrl.inputs.twin`（名义 vs 辨识 Twin），同时报告 `model.holdout_rmse_rad` 与 `control.*`。
- Robustness：`eval.config.target`（`hidden/finger-h1` vs `hidden/finger-h1-perturbed`），或 `eval.config.split`（`dev` vs `heldout_unseen`）。
- Sim2Real：Real 适配器到位前只能登记计划（PENDING P-9）。

`sdk.pipelines` 提供构造器：`pipeline_a`、`pipeline_b`、`holdout_setup`、`e15_experiment`、`physics_experiment`、
`robustness_experiment(controller, dimension="dynamics"|"reference")`（同一冻结控制器：名义 vs 扰动动力学；已见 vs 未见参考族）。
与隐藏目标交互的节点（探测、hidden 域执行/评测）是非确定性的：每次都是新样本并扣预算，默认不读缓存。

## 5. Python SDK

```python
from cyberstudio import sdk
cs = sdk.connect()                                     # 身份取自环境变量
r = cs.probe("hidden/finger-h1", sdk.probe("my-chirp", "chirp", ["mcp", "pip"], amplitude=0.12, f0=1, f1=7))
obs = cs.observation(r["observations"])                # [{probe, t, cmd, q_obs}]
out = cs.run(sdk.pipelines.pipeline_b(fit_params=["default", ...]))
rep = cs.compare(run_a, run_b, interventions=["fit.config.params"])
h = cs.memory_add("hypothesis", "加入 mass_scale 后留出误差不变但参数漂移", links={"runs": [run_a, run_b]})
cs.memory_status(h["item_id"], "supported", {"comparison_id": rep["comparison_id"]})   # 仅 valid 对照可用
fb = cs.feedback_export(run_id)                        # 给负责人的证据包（版本差异、失败窗、待检验原因、复现命令）
```

示例脚本：`research/templates/analysis_example.py`。

## 6. 候选算法（Evolving SDK）

在 `research/sessions/<会话>/` 写 Python 函数 `fn(ctx)`（与内置算子同签名，例子见 `src/singlefinger/ops/`），
清单 `algorithm_id` 必须是 `research.<会话名>.*`，然后 `cyber registry register <manifest.json>`。
示例：`research/sessions/example_e15/`（随机激励基线）。候选通过对照验证后，由平台组复核、补测试、升为 `builtin.*`。

## 7. 研究记忆

```bash
cyber memory add hypothesis "<假设>" --claim model.holdout_rmse_rad:decrease --link runs=<run1> --tag E15
cyber memory status <item> supported --experiment <exp>      # 或 --comparison <cmp>
cyber memory list
```

门槛（服务端执行）：主张必须在登记时声明且不可修改；证据须为有效且非平凡的对照（两份不同运行、确有声明的干预差异、
固定了 task/scorer/robot/hardware/budget）或含有效配对的完成实验；被引用指标须由 `builtin.*` 正式算子产出、证据为 sim/real、
无合成血缘；所有有效配对与主张同向才可 supported，全部反向才可 refuted，否则只能 inconclusive。哪个会话都能接着改状态，谁改的记在条目的历史里。
证据的报告已经作废、或者不可追溯的，不能再拿来下结论；只是命名版本前移，不妨碍。

下过的结论不改。它的依据后来出了问题，`cyber memory list`、MCP 的 `memory_search` 与面板的科研中心会在旁边标出来：

- **待复核**：当时的报告，或它用到的产物，被作废了；
- **依据有新版本**：没有作废，只是用到的命名版本前移了；
- **不可追溯**：找不准当时用的是哪一份报告，或者那份报告没有登记上游（作废传不到它）。不拿现在的最新报告顶替。
  没有登记上游的旧报告，能可靠还原的，平台可以用 `cyber --as platform lineage-backfill` 补上。

重新做一次对照、再下一次结论，就按新的依据算；原来的依据仍然留在条目里。

### 研究项目（可选）

要做好几次会话的研究，可以建一个研究项目，把目标、运行、对照与假设放在一起，换会话接着做（用法与规则见 `docs/AGENT.md`）：

```bash
cyber project create "<标题>" --goal "<目标>"                # 得到项目编号；之后 run、experiment run、compare、memory add 加 --project <编号>
cyber project show <编号>                                    # 接着做之前先看：目标、跑过什么、哪些假设有了结论
```

SDK 同名：`cs.create_project(标题, 目标)`、`cs.run(spec, project_id=…)`、`cs.project(编号)`。

## 8. 预算与失败

Hidden 的每次探测/评测 episode 都扣两本账：运行预登记预算 + 目标科研共享额度；任一不足即拒绝并在两处留痕。
失败与重试都计入真实消耗；中断后恢复的运行不重复扣已落盘节点的预算。需要更多额度请平台组 `cyber budget grant`。

运行停在“失联”（`cyber status <运行>` 里尝试是 `lost` 或 `cancelling`）：它的作业可能还在跑，只是现在弄不清。后面写着原因与下一步，
多半是 `cyber recover`：连得上主机就把作业接回来，不会重复提交。不要另外提交一个。
