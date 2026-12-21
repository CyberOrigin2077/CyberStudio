# 团队接入契约（R / M / 机械 / 数据 / 评测）

同事在自己的仓库与本地 AI 中开发；每个候选版本交一份 **AlgorithmManifest** + 可调用入口 + 最小样例 + 变更说明。
平台负责输入校验、调用、产物收集、失败回传与证据记录。JSON Schema 见 `docs/schemas/`（`cyber schema export` 生成）。

## 1. AlgorithmManifest.v1（`cyber registry validate|register`）

```json
{
  "schema_version": "AlgorithmManifest.v1",
  "algorithm_id": "ext.retarget-spider",          // 命名空间：builtin|fixture|mock|ext|research
  "version": "0.3.0", "revision": "<git sha>", "owner": "retarget",
  "entrypoint": "cmd:python run.py",               // 或 "pkg.module:function"（fn(ctx)，同内置算子）
  "inputs": {"episode": "HumanEpisode", "interaction": "InteractionSpec"},
  "optional_inputs": ["interaction"],
  "outputs": {"reference": "RobotReference"},
  "capabilities": ["generate"], "stage": "reference",
  "supports": {"robots": ["finger-v1"], "channels": ["joint_pos", "contact"]},
  "config": {"smooth_weight": {"type": "number", "range": [0, 1], "default": 0.5, "unit": "",
                               "stage": "generate_reference", "impact": ["reference", "execute", "evaluation"],
                               "owner": "retarget", "tunable_by": ["researcher", "owner", "platform"]}},
  "deterministic": true, "evidence_kind": "sim", "code_paths": ["run.py"], "timeout_s": 3600,
  "changelog": "本版改动", "known_limits": ["…"],
  "pending": [{"field": "outputs.reference.channels", "owner": "Retarget 负责人", "question": "…"}]
}
```

规则：字段级错误随 `validate` 返回；`pending` 列出未定案字段与负责人（不要猜默认值）；`tunable_by` 决定科研 CC 能否改该参数。

版本的规则，各命名空间都一样：

- **同一个版本号不对应两份内容。** 改了清单或代码，就要升版本号再登记；同一个版本号登记不同的内容会被拒绝，平台身份也不例外。
  内容相同的可以重复登记，什么都不会变（停用的不会重新启用；换了目录只更新位置）。
- **登记时要说得清代码在哪里。** 子进程入口必须写 `code_paths`，文件都要存在，命令行里点名的文件（例如 `run.py`）也要列进去；
  进程内入口（`模块:函数`）的模块要在清单所在的目录里，不写 `code_paths` 时就算这一个文件。运行前会按这些文件核对，
  代码变了而版本没变就拒绝运行。没有写进 `code_paths` 的文件不在核对范围里。
- **版本号用 SemVer 2.0**，例如 `0.3.0`、`1.0.0-rc.1`。规格里不点名版本时，有稳定版用最高的稳定版，全是预发布版才用最高的预发布版；
  只差构建号（`1.0.0` 与 `1.0.0+x`）不算两个版本。
- 平台自带的内置实现（自带的内容登记的，例如 `src/singlefinger/ops/builtins.py` 里的那些）不能另外登记版本。它们的内容分两部分：算法自己的逻辑变了，
  要升它的版本号；平台的基础设施变了，不用升，由平台身份执行 `cyber init` 登记新的核心构建，登记之前其他身份不能运行。

两个可选字段（2026-12-08 起）：

```json
  "capability": "s2s/policy-evaluation",          // 能力标识：<r2s|s2s|s2r|shared>/<能力>；同一能力可以有多个实现
  "runtime": {"env": "dex-supermimic"}            // 执行环境的名字；空表示用平台自己的解释器
```

- `runtime.env` 只写名字。名字对应哪个解释器由平台在每台机器上登记：
  `cyber --as platform runtime set <名字> --python <解释器> [--pythonpath 目录…]`，`cyber runtime list` 查看。
  `cmd:` 入口里的 `python` 会换成这个解释器。依赖不同版本的仿真器或深度学习框架的实现，用这个字段各跑各的环境。
- 正式实现也可以是子进程：由通过认证的平台身份登记到 `builtin.*`，必须是 `cmd:` 入口并声明 `code_paths`。
  它可以产出保留类型（`EvaluationReport` 等），指标被研究记忆认作正式证据；`ext.*` 与 `research.*` 不能产出保留类型。

## 2. 子进程适配器协议（任何语言）

平台写 `var/runs/<run>/work/<node>-a<attempt>/input.json`：

```json
{"schema_version": "AdapterInput.v1", "run_id": "…", "attempt": 1, "node": "reference", "seed": 123,
 "config": {…已解析、已校验…},
 "inputs": {"episode": {"artifact_id": "a-…", "kind": "HumanEpisode", "media_type": "application/json",
                        "sha256": "…", "path": "<只读 CAS 路径>"}},
 "output_dir": "<…/out>", "declared_outputs": {"reference": "RobotReference"}}
```

调用 `<命令行> --input <input.json>`；适配器写 `out/outputs.json`：

```json
{"outputs": {"reference": {"path": "reference.json", "kind": "RobotReference", "summary": {…}}},
 "metrics": {"retarget.n_frames": 400},
 "events": [{"seq": 1, "type": "log", "payload": {"message": "…"}}],
 "evidence_kind": "sim"}
```

平台校验声明的输出齐全、JSON 内容按 `schema_version` 校验，登记产物（父链 = 输入），事件按 `(run, attempt, node, seq)` 去重；
非零退出码/超时/缺输出 → 运行失败并标明 `return_to = owner`。样例：`fixtures/adapters/retarget_cli.py` + `fixtures/manifests/ext_retarget_demo.json`。

补充（2026-12-08 起）：
- 平台有协议的产物类型（`RobotReference`、`EvaluationReport` 等，即第 3 节和 `cyber schema export` 里的那些）必须带
  `schema_version` 并通过校验。实现方自己的产物类型，平台按不透明内容登记，只记下它声明的 `schema_version`。
- `outputs.json` 可以带 `"metric_units": {"<指标>": "<单位>"}`。
- `events` 里的类型用 `log`，或带命名空间的自定义类型（例如 `vendor.step`）。`run.`、`attempt.`、`node.`、`artifact.`、
  `budget.`、`access.`、`job.` 开头的描述运行的真实状态，只由平台写：适配器发来的会改记为 `log`，原来的类型留在内容里。
- 评测类实现想让两次运行按回合配对：在 `EvaluationReport.v1` 的每个回合里写数值指标（`episodes[].metrics`），并让运行级指标
  按约定命名，`control.<名字>_mean` 或 `control.<名字>_rate` 是逐回合指标 `<名字>` 的均值。通用对照会给出配对差值的 95% 区间。
  正式实现的样例：`fixtures/adapters/fake_eval_cli.py` + `fixtures/manifests/builtin_fake_eval.json`；
  真实的例子：`src/sim2sim/adapters/cyber_ops.py` + `src/sim2sim/capabilities/reorient-deploy-eval.json`。
- 样本怎么算、结论能说到哪，由评测协议写在报告的 `statistics` 里，平台照着标，不另设统一的门槛：
  `{"sample": "个 1 秒片段", "independent": false, "scope": "这一段录像，MuJoCo 仿真", "enough": 5, "by_metric": {"pinch_error_mm": {"sample": "次捏合"}}}`。
  `sample` 接在数目后面念（“3 次捏合”）；样本不到 `enough` 个的标成描述性的（`strength` 为 `descriptive`）：照样可以下结论，
  只就观测到的这几次说。它们跟着对照与研究记忆的结论一起记下。
- `evidence_kind` 按数据从哪来写：真人的录像与由它估计、重定向出来的是 `human`；在仿真里执行得到的是 `sim`；真机由平台写。
- 进度：适配器可以在 `output_dir` 里逐行追加 `progress.jsonl`，每行 `{"fraction": 0~1, "message": "…"}`，平台转成进度事件。
- 取消与超时：平台先给作业的整个进程组发中断信号（SIGINT），20 秒后仍未退出才强制结束，整个组都退出了才算停。长作业应当在收到中断时
  保存现场再退出；它起的子进程要留在同一个进程组里（不要自己 `setsid`），不然平台停不到，也不知道它还在。
- 工作目录：子进程入口在**清单所在的目录**里启动，入口命令里的相对路径按它解析（例如清单旁边放 `run.py`，入口写
  `cmd:python run.py`）；`code_paths` 也相对清单目录。清单可以放在任何地方，不依赖平台的源码目录。
  进程内入口（`模块:函数`）从清单所在目录导入模块。
- **环境变量是白名单**：适配器（本机、`localhost` 与 ssh 主机一样）只看得到下面这些，不继承平台进程与主机登录环境里的其他变量。
  适配器要用别的变量，由平台登记在执行环境里。

  | 来源 | 变量 |
  |---|---|
  | 执行主机自己的 | `PATH`、`HOME`、`USER`、`LOGNAME`、`SHELL`、`LANG`、`LC_ALL`、`LC_CTYPE`、`TZ`、`TMPDIR` |
  | 平台给的 | `CYBER_ADAPTER=1`、`CYBER_RUN_ID`、`CYBER_ROLE=researcher`；选了显卡时 `CYBER_GPU` 与 `CUDA_VISIBLE_DEVICES`；`PYTHONPATH` 只有登记的搜索路径 |
  | `runtime set --env 名字=值` | 普通变量，值存在登记里。名字或值像密钥的会被拒绝 |
  | `runtime set --pass-env 名字…` | 只登记名字，值取执行主机自己的，例如 `LD_LIBRARY_PATH`、`HTTPS_PROXY`。密钥不能这样带 |
  | `runtime set --secret-env 名字=env:变量名` | 密钥。值在启动时才从平台进程的环境变量里取，要先授权（下一条） |

- **密钥要单独授权**：`cyber --as platform secret grant <变量名> --runtime <执行环境>`；`secret list` 看授权了什么，`secret revoke` 收回。
  没有授权就登记不了、也启动不了。授权给了一个执行环境，用这个环境的实现都能用到它，包括科研会话自己登记的 `research.*`。
  平台自己的 `CYBER_` 变量、模型配置用的密钥不能授权。
  值不进实验库、启动脚本与命令行；适配器把它打印出来的，日志、事件、指标与失败信息里都换成 `***`。
  恢复时接回主机上的作业，如果这个终端的环境里没有那把密钥，没法打码，日志就留在主机上、不取回来。
  产物文件的内容不改，不要把密钥写进产物。值不到 8 个字符的不给：没法可靠地打码。
- 白名单只管平台给不给，不是隔离：作业与平台是同一个系统用户，这个用户的文件它都读得到。进程内入口更不受它限制。
- 远程执行：执行环境登记了主机时，作业不在清单目录里启动，输入产物的 `path` 与 `output_dir` 都是那台主机上的路径。
  所以入口要用模块名（`cmd:python -m 包.模块`）或绝对路径，不要用相对路径；适配器不能假设能读到本机的其他文件。
- 配置项的名字有几个被平台占用，含义固定，不要另作他用：`task`、`task_version`（评测任务的登记 id 与版本）、
  `domain`、`target`（执行或评测的域与目标，影响缓存域与预算）、`seeds`、`episodes_per_seed`、`robot`、`template`。
  例如上游训练入口的 `--task`，在清单里叫 `upstream_task`。

## 3. 六份数据协议（PDF 第 8 页）

| 协议 | 生产 → 消费 | 关键字段（见 schemas） |
|---|---|---|
| HumanEpisode.v1 | 数据 → R/A | dataset_version、episode_id、tracks（模态/频率/单位/坐标系/可用性/缺测原因）、时间基、标定版本、质量标签、有效区间、缺失掩码 |
| InteractionSpec.v1 | R/A → R/M | episode_id、object_id、phases、contacts（部位/对象/时段/置信度/区域）、重建来源、观测掩码 |
| RobotReference.v1 | R → M | robot_version、dt、n、channels（joint_pos / fingertip_pos / contact / object_pose；单位、坐标系）、values、producer、quality_labels、split |
| RobotTransition.v1 | Sim → M/A | NPZ：state、action、next_state、contact、dt、terminated、truncated；只收仿真实际执行所得 |
| ExperimentSpec.v1 | A → R/M/Bench | 假设、kind、base RunSpec、arms（覆盖）、interventions、fixed、seeds、metrics（model/control/cost）、budget、stop |
| SkillPackage.v1 | M → A/Deploy | 控制器产物、权重摘要、观测/动作定义、频率、参考通道、兼容机器人、限制、评测报告引用、证据类型 |

控制器（ControllerPackage.v1）：`action{dim,names,units,type,range}`、`observation{names,set(deployable|privileged),history}`、
`reference_channels`、`rate_hz`、`params`、`trained_on`、`owner`。执行前检查机器人、动作维度/名称、频率、观测集、参考通道；
不兼容时返回字段与 `return_to`（M 或 R）。

## 4. 各团队第一次对接要交的东西

| 团队 | 交付 | 平台已备好的位置 |
|---|---|---|
| 数据/触觉 | 一条可分发 Episode 的引用、时间基/坐标系、物体位姿来源、双手 22 通道布局与标定、缺测与可见范围 | `HumanEpisode.v1`；`fixture.human_episode` 是占位 |
| Retarget | 求解器/专用策略/混合；训练权重、推理入口、输出模态、机器人版本、单位、可调白名单 | 管线 A `reference` 节点（换 `op`）；Replay 冻结控制器做参考对照 |
| Mimic | 通用跟踪控制器的模态、观测/动作、顺序、历史窗、频率、归一化、导出与失配条件；PPO 与 MBRL 预算分列 | 管线 A `train` 节点；`ControllerPackage.v1`；`builtin.policy.execute` 兼容检查 |
| 机械 + 仿真负责人 | URDF 交付日与许可、关节顺序、绳路、传动比、张力/行程、电机与传感器映射；MJCF/显式绳驱维护人 | `physics/` 模板注册；`ParamSpec` 先验范围；辨识接口 |
| 评测/Shared | Hidden/Audit 持有人；阈值、物体与初始化、分割、试验数、预算与报告口径 | `src/singlefinger/bench.py`（任务与判定器）、`cyber bench freeze`、Audit 角色 |
| 硬件 | 到件时间、通信/时钟、控制频率、动作限制、急停责任人、现场可做的探测、放行条件 | `targets.py` Real/Mock 适配器 |

## 5. 加一个新的数字孪生模板（例如 CyberHand）

模板属于内容，不进核心：放在自带的内容包里（第 7 节），例子是 `src/singlefinger/physics/`。

1. 新建 `physics/<template>.py`：`PARAM_SPECS`（名义值、先验范围、尺度、是否默认辨识、负责人）、`mjcf(params)`、
   `Plant`（`reset/step(u, n)/q/qd/act_force/tip/qpos_full`）、`joint_init`。
2. 造一个 `cyberstudio.physics.TwinTemplate`，在内容的 `register(c)` 里 `c.template(…)`；`cyber --as platform init` 生成名义 Twin
   （`ref:twin/<template>`）。默认的探测姿态（`q0`）、隐藏目标上怎么跑一个回合（`run_episode`）、隐藏参数怎么抽
   （`sample_hidden`）、面板画骨架用的尺寸（`kinematics`）也写在模板上。
3. 按需在内容的初始化步骤里创建该模板的隐藏/审计目标（`targets.create_hidden`），探测库与留出集按新执行器通道扩展。
4. 单元测试：渲染、时延连续性、限位、名义参数在先验范围内。URDF 先验几何/运动学，再分版本加入电机、绳索、摩擦与时延。

## 6. 内容提供方（把一组能力打成一个可安装的包）

单个算法按第 1、2 节登记就够了。要把一组能力连同技能、执行环境、数据一起交付，并且让使用者“装上包就能看到”，就做成
内容提供方：一个普通的 Python 包，在元数据里声明一个入口点，指向一个模块。平台核心不需要改，也不认识任何具体的提供方。

**第三方的提供方不自动导入。** 发行包不是 `cyberstudio` 的都算第三方：`cyber provider list`、`cyber doctor` 与 `cyber onboard`
只列它的元数据（名字、模块、包与版本）；平台身份执行 `cyber --as platform provider setup <名字>`，核对过身份之后才导入它的代码。

```toml
# 提供方自己的 pyproject.toml
[project.entry-points."cyberstudio.providers"]
myhand = "myhand_pkg.provider"
```

模块要给出三样（约定见 `src/cyberstudio/providers.py`，真实的例子是 `src/sim2sim/provider.py`）：

```python
PROVIDER = {"title": "…", "summary": "一句话说明带来什么",
            "capabilities": ["s2s/policy-evaluation"],          # 能力标识，见第 1 节
            "options": {"upstream": "这个选项是什么意思"}}       # setup 接受的选项，给 provider show 显示

def status(svc) -> dict:
    """只读。{"ready": bool, "checks": [{"name", "ok", "detail", "hint", "optional"}]}"""

def setup(svc, **options) -> dict:
    """登记清单（svc.register(doc, base_dir=清单目录)）、技能目录（svc.register_skills_dir）、执行环境（svc.set_runtime_env）等。"""
```

可选：用户能自己登记哪几类资产（换一只机器人手、换一段录像）。核心不认识这些东西，只管叫提供方来读、起个名字、存下来：

```python
ASSETS = {"RobotModel": {"title": "机器人手", "prefix": "shared/robot/", "what": "一句话：要准备什么", "read": read_robot}}

def read_robot(path, name) -> dict:
    """{"payload": bytes, "media_type", "evidence_kind", "summary", "provenance", "notes": [要留意的事], "picture": PNG 或 None}
    用不了就抛 ValueError，说清楚缺什么、该怎么改：读它的往往是代理，照着改一遍就过。"""
```

用户用 `cyber asset register <类型> <文件或文件夹> <名字>`，代理用工具 `asset_register`；登记完的在面板的“资产库”里。

随平台一起发行的提供方还可以带命令行与面板（都是可选的；第三方的以后再支持）。平台只按入口点的元数据挂上名字，命令或页面真的被用到时才导入模块：

```python
def cli(argv, ctx) -> None:
    """cyber <名字> …：名字后面的参数原样交过来，自己解析（包括 --help）。
    ctx.svc 是服务对象（用到才打开实验库）；ctx.out(对象, 人读的写法) 按 --json 选一种打印；ctx.show_run 是运行结果的人读写法。"""

panel = {
    "title": "页面的标题", "workspace": "lab",                           # 页面地址是 #lab/<名字>；现在只有仿真实验（lab）会列出入口
    "nav": {"tag": "H2", "label": "入口上的名字", "note": "一句说明"},   # 那一行入口
    "web": WEB_DIR, "files": ("hand.js", "hand.css"),                    # 静态文件：只有列出来的能从 /ext/<名字>/<文件> 取到
    "page": "hand.js", "style": "hand.css",                              # 页面模块默认导出 {render(root, 地址段), update, destroy}
    "docs": {"hand-guide": ("HAND.md", "说明")},                         # docs/ 下的文件，加进面板的文档列表
    "get": panel_get,                                                    # panel_get(svc, 地址段)：只读接口 /api/ext/<名字>/…
}
```

`panel_get` 拿到的是只读身份的服务对象；返回能写成 JSON 的对象，或者一个文件的 `Path`（按文件发送，支持 Range）；没有这样东西就抛
`cyberstudio.providers.NotFound`。页面用绝对路径导入面板的公共模块（`/js/core.js`、`/js/charts.js` 等）。`GET /api/ext` 列出全部扩展，
前端据此生成导航与子页面；一个扩展加载失败只影响它自己。例子是 `src/sim2sim/provider.py` 与 `src/sim2sim/web/`。

要求：

- `setup` 重复执行必须安全；不认识的选项要报错，不要悄悄忽略。
- **默认只做登记。** 联网下载、在别的主机上建环境、复制大文件，都要由选项显式打开（`--opt fetch=1` 这样）。
  `cyber onboard` 会对每个随平台发行的提供方执行不带选项的 `setup`。
- `status` 不改实验库。每一项没满足的检查都在 `hint` 里给出要执行的命令；不影响主要能力的检查标 `optional`。
- 清单、技能、基线这些文件要写进包的 package-data，装成包以后才在。提供方自己的数据放在平台的数据根目录下
  （`cyberstudio.config.data_root()`），不要放进安装目录。
- 算法在另一个解释器环境里运行时，不要把平台的 site-packages 加进它的搜索路径（两边的依赖版本通常不同），
  只给它自己需要的那个包目录；需要让它知道数据在哪，用执行环境的环境变量。
- 权限照常：`provider setup` 本身（权限项 `provider.setup`）、登记 `builtin.*` 正式实现和执行环境，都需要平台身份。

## 7. 自带的内容（带内置实现的包）

内容提供方的算法在自己的进程里跑。要在平台进程里跑的内置实现、孪生模板与任务，由**自带的内容**登记：本发行包里的一个 Python 包，
在入口组 `cyberstudio.bundled` 里指向一个函数。只认本发行包的，第三方的不加载。例子是 `src/singlefinger/`（单指系统辨识）。

```toml
[project.entry-points."cyberstudio.bundled"]
singlefinger = "singlefinger.content:register"
```

```python
def register(c):                  # c 是 cyberstudio.content，完整的约定写在它的开头
    c.template(…)                 # 孪生模板
    c.builtin(…)                  # 内置实现：清单、函数、它自己的内容在哪些模块里（cyberstudio/ops/manifest.py）
    c.on_init(…)                  # cyber init 时登记任务与目标
    c.panel(…); c.sdk(…)          # 面板要认的名字；sdk 里多出来的名字
```

核心一启动就加载，所以命令行、后台 worker、MCP 服务与面板都有这些内置实现；一份加载不了不影响别的，`cyber doctor` 会说原因。
改了入口点之后要重装（源码检出里是 `pip install -e .`），不然内置实现是空的。
