# M1 详细技术设计：稳定底座

> 状态：2026-12-10 写成，同日按评审收敛（第 9 节），作为 M1 的开发依据。第一批（T01、T02、T03、E-1）与第二批（T04、T05、T08、T13、T18）已通过代码评审，第三批（T06、T07、T09、T10、T15、T16）已通过代码评审，第四批（T11、T12、T14）与 T17 已通过评审。**M1 结束（2026-12-10）。** 做法与设计有出入的地方改在各工作包里。
> 依据：`docs/ROADMAP.md` 的 M1（路线图已作为开发基准）；各差距项的现状、目标与验收见 `docs/ARCH_GAP_ANALYSIS.md` 第 6 节。
> 现状核对于提交 `fedc855`，文中的行号以它为准；开发时以当时的代码为准，行号对不上不等于设计失效。没写目录的源码路径都在 `src/cyberstudio/` 下，测试在仓库根的 `tests/` 下。
> 标注：用户定下的标【已对齐】；这份设计里新定、可以否决的决定标【待确认（施工会话提出）】。涉及纲领与负责人尚未批准的事项（路线图第 8 节）不在这里定。

## 1. 范围

M1 只做三类事【已对齐】：

1. 必要的缺陷：G02 的必要部分、G08、G09、G13、G16a、G29（默认拒绝与认证报错）、G32；G30 里授予数额不检查的缺陷；G36 里 `third_party` 的忽略规则；G37 里 SDK 与 `invalidate()` 的测试。
2. 核心与内容解耦：G07a。
3. 三个闭环共用的最小底座：G01 的最小骨架、G17 的最小研究状态、G22a 观测记录与写入接口。

另外，生态一侧并行开始 RS-3 的真实实现调研（不写进核心）【已对齐】。

M1 不做【已对齐】：完整的资产体系（许可、提供方与贡献者等完整字段，契约、数据集、模型等新类型）；新的调度器；团队部署；完整的权限系统；遥测；任何新的科研功能；父子运行与完整的分层预算（G10a、G30a、G30b）：它们不阻塞绑定时展开的最小工作流，已有的预算约束照旧保留。

M1 交给后面的东西：

- M2：资产登记的通用骨架（M2 在上面加契约与工作流两类）；可信的版本、来源记录与运行时记录；按白名单构造的作业环境（G07b 的前提）；与内容解耦的核心（新实现按内容接入）。
- M3：研究项目（委派挂在它下面）；观测记录的写入与查询接口（两家宿主的适配写进它）。
- M4：失效能传到对照与结论；研究项目。


## 2. 共同约定

- 保留可靠的底座，逐组件改。每个工作包只改它需要的文件；新代码尽量放进新模块（`store/migrations.py`、`assets.py`、`projects.py`、`org/observations.py`、`ops/jobenv.py`、`content.py`），减少同一个文件上的冲突。
- 改表只走 M1-0 的迁移。新代码不自动迁移已有的实验库，迁移由显式的命令执行、默认只在副本上演练；M1 期间不对正式实验库执行迁移【已对齐】。
- 每个开发任务一个分支，独立提交，可审查、可测试；M1 期间不合入 `main`【已对齐】。任务分支测试通过之后合进集成分支 `claude/m1`，后面的任务从它切出。合入之前跑全量测试（`.venv/bin/python -m pytest -q`，约 4 分钟）与面板测试（`node --test tests/web/*.test.mjs`）；改动正式算法执行路径的（M1-1 的记录校验、M1-2、M1-3、M1-4、M1-6），还要跑 RS-1、RS-2 的回归（M1-10）。
- 行为有意改变的地方（同版本重新登记被拒、默认拒绝、认证失败报错、作业环境白名单、入口点要重装、旧实验库要先迁移），写进合入说明、提示文字与 `docs/STATUS.md`。
- 每次交付在 `docs/STATUS.md` 的最上面记一节：做了什么、怎样验证、证据类型；没有运行过的写“没有”。
- 现状里引用的事实，由施工会话分头核对代码得来，关键的几处又抽查过；开发时以当时的代码为准。
- M1 期间不修改纲领，不提前开展 M2 到 M5 的产品功能开发【已对齐】。

## 3. 工作包

| 编号 | 内容 | 差距项 | 主要的文件 | 依赖 |
|---|---|---|---|---|
| M1-0 | 实验库的迁移机制 | G13 的一部分 | `store/migrations.py`（新）、`store/__init__.py` | 无 |
| M1-1 | 记录可信：报告血缘、过期显示、研究记忆的证据有效性、运行时记录的校验 | G13、G16a、G37 的一部分 | `experiments.py`、`memory.py`、`store/__init__.py`、`schemas/core.py`、`server.py`、`agent/tools.py` | M1-0 |
| M1-2 | 资产登记的最小骨架与版本完整性 | G01 的骨架、G02 的必要部分 | `assets.py`（新）、`registry.py`、`store/__init__.py`、`runner.py`、`ops/__init__.py`、`ops/common.py`、`graph.py`、`service.py` | M1-0；M1-4 的执行环境摘要 |
| M1-3 | 运行器的失联与恢复 | G08 | `runner.py`、`ops/jobs.py`、`ops/common.py`、`store/__init__.py` | M1-1 的事件校验、M1-11；排在 M1-4 之后 |
| M1-4 | 作业环境的白名单与密钥 | G09、G32 | `ops/jobenv.py`（新）、`ops/external.py`、`ops/jobs.py`、`service.py`、`store/__init__.py`、`src/sim2sim/integrate.py` | M1-0、M1-11 |
| M1-5 | 默认拒绝、认证报错与授予检查 | G29 的第一轮部分、G30 的授予检查 | `security.py`、`config.py`、`service.py`、`experiments.py`、`feedback.py`、`server.py`、`onboard.py` | 无 |
| M1-6 | 核心与内容解耦 | G07a | `cli.py`、`server.py`、`providers.py`、`content.py`（新）、`src/singlefinger/`（新）、`web/`、`src/sim2sim/provider.py` | 第 2 部分在 M1-2 与 RS-2 金标准之后 |
| M1-7 | 最小研究状态 | G17 | `projects.py`（新）、`service.py`、`cli.py`、`agent/tools.py` | M1-0、M1-5 |
| M1-8 | 组织观测记录与写入接口 | G22a | `org/observations.py`（新）、`service.py`、`cli.py` | M1-0、M1-5 |
| M1-9 | SDK 的测试与忽略规则 | G37、G36 的一部分 | `tests/unit/test_sdk.py`（新）、`.gitignore` | 无 |
| M1-11 | 测试基础设施：假远程主机 | G08、G09 的测试 | `tests/fake_remote.py`（新）、`tests/conftest.py` | 无 |
| M1-10 | RS-1、RS-2 的回归基准 | 回归 | `scripts/`、`tests/regression/`（新）、`src/sim2sim/baselines/` | 无（金标准在 M1-6 第 2 部分之前生成） |
| E-1 | RS-3 的真实实现调研 | G38（生态） | `docs/RS3_SURVEY.md`（新） | 无 |


### M1-0 实验库的迁移机制（G13 的一部分）

- 目标：实验库的表结构可以迁移；其余工作包对表的改动都走它，所以最先合入。
- 现状：
  - 实验库是 SQLite 的 `<home>/cyber.db`，WAL 模式，`tx()` 用 `BEGIN IMMEDIATE`（`src/cyberstudio/store/__init__.py:101`、`:116`）；home 取 `CYBER_HOME`，没有时取数据根下的 `var/`（`config.py:38-54`）。
  - 23 张表写在一段建表语句里，每次打开都执行 `CREATE TABLE IF NOT EXISTS`（`store/__init__.py:19-82`、`:109`）。`SCHEMA_VERSION = 1` 只写进 `meta` 一次，没有地方读（`:17`、`:110`）。
  - `put_feedback` 按位置插入（`:688`），给反馈表加列就会出错。
- 改动：
  - 新建 `src/cyberstudio/store/migrations.py`：`MIGRATIONS` 是按编号排列的步骤，每步有编号、名称、`apply(conn)`，以及执行之后仍能打开这个库的最低程序版本 `compat`。`apply` 只用 `conn.execute`（`executescript` 会先提交事务）。现有的建表语句冻结为第 1 版，以后不改；新表、新列、新索引都写成迁移步骤。
  - 版本记在现有的 `meta.schema_version`；新增表 `schema_migrations(number, name, applied_at, program_version)` 记历史，`meta.schema_compat` 记最低程序版本。
  - 打开实验库时，不自动迁移已有的库【已对齐】：
    - 新库：建好第 1 版的表，再走完全部迁移。
    - 已有的库版本较旧：抛 `StoreMigrationRequired`，提示运行 `cyber store migrate`。
    - 库的版本比程序新：`schema_compat` 不高于程序版本就照常打开，否则抛 `StoreTooNew`。
  - 新增命令 `cyber store status`（只读，显示库的版本与待执行的步骤）与 `cyber store migrate`（平台身份，权限项 `store.migrate`）：
    - 默认只演练：用 SQLite 的备份接口把库复制到临时目录（600），在副本上执行全部步骤，核对完整性与每张表迁移前后的行数，报告结果，然后删掉这份副本。原来的库只读打开。
    - `--apply` 才执行：要用 `--backup <路径>` 选定备份（600），或明确 `--no-backup`。每一步在一个 `tx()` 里执行，进事务后重读版本；出错就回滚，抛 `StoreMigrationError`，库停在上一版。
    - 执行在维护窗口里进行【已对齐】（T08，`migrations.upgrade`）：
      - 独占：切出 WAL 再换成独占锁，拿着不放。每个打开的连接都占着库文件的共享锁，所以只要还有别的进程开着这个库（新旧程序都一样）就立刻失败，报 `StoreBusy` 并尽力列出是谁；拿到之后别的进程读写不了，旧进程与新提交插不进来。靠 SQLite 的锁，不靠约定，也不看是哪个程序。
      - 未了结的运行：正在本机执行的拒绝；状态不明的（执行它的进程不在了，或在别的主机上）也拒绝，操作者确认作业停了，用 `--confirm-stopped <运行>` 逐个点名才放行，记进访问日志。只登记、没开始的不挡。
      - 备份、在副本上演练全部步骤，都在窗口里、真正执行之前做；演练没通过，库一步也不动。
    - 每一步必须自己写明 `compat`，没有默认值；`meta.schema_compat` 只升不降。前一步兼容旧程序，不能推出后一步也兼容【已对齐】。
  - 恢复策略【已对齐】：迁移没有反向步骤。要退回时，停掉使用这个库的进程，把备份拷回 `cyber.db`，删掉 `cyber.db-wal` 与 `cyber.db-shm`。备份里可能留着 M1-4 要清掉的密钥值：平台不删备份，留多久由用户定。
  - M1 只做增量迁移：新表、带默认值的新列、索引；例外是 M1-2 把旧算法表改名保留、M1-4 清掉执行环境登记里的密钥值。`put_feedback` 改成按列名插入。
  - 迁移编号在合并时按顺序分配；各工作包的分支里先用占位号。
- 接口：`Store(home, migrate=False)`；`Store.schema_version` 只读；`migrations.migrate(store) -> list[int]`、`migrations.rehearse(db_path) -> dict`；异常 `StoreMigrationRequired`、`StoreMigrationError`、`StoreTooNew`；`cyber store status|migrate`；`cyber doctor` 多显示库的版本与待执行的迁移。
- 测试：新建 `tests/unit/test_store_migrations.py`：
  - 新库直接到最新版。
  - 用测试里冻结的第 1 版建表语句建旧库，插入样例行：普通打开被拒，库没有变化；执行迁移之后数据不变，每张表的列（`PRAGMA table_info`）与新库一致。
  - 重开不重复迁移；注入一个失败的步骤，确认回滚、版本不变，修好之后能接着迁；`schema_compat` 高于程序时拒绝打开；两个线程同时迁移，每一步只执行一次。
  - `cyber store migrate` 默认只演练，原来的库不变；`--apply` 没有选定备份被拒；备份是 600、停在旧版本、能打开；旧库上普通命令的报错与退出码。
- 依赖：无。
- 验收：上面的测试通过；用真实实验库的一份副本演练并执行升级，之后现有的命令（`runs`、`artifacts`、`compare`、`memory list`）与面板照常；M1 之前的代码能打开升级后的副本（第 4 节的兼容表）；正式实验库没有被迁移【已对齐】。

### M1-1 记录可信（G13 的其余部分、G16a；G37 里 `invalidate()` 的测试）

- 目标：对照报告与实验报告带上游血缘，失效能传到对照、实验与研究记忆的结论；运行时记录按结构定义校验。
- 现状：
  - 两种报告都在运行器之外登记（运行编号为空）。对照报告显式传 `parents=None`（`experiments.py:351`），实验报告不传（`:414`），所以失效传不过去。信封上的证据类型取的是实际的最弱值（`:348`、`:416`）；写死成 fixture 的是来源记录里的那一份（`:350`、`:418`），没有地方读它。实验内部的配对不写进对照表（`:381`）；实验的 `report_artifact` 每生成一次报告就被覆盖（`:420`）。
  - 失效只写 `invalidations` 表，不检查编号是否存在（`store/__init__.py:291-295`）。过期沿祖先找两种原因：被作废，或者命名版本已经前移（`:297-318`）；缓存不复用作废的产物（`:449`）。命令行的产物列表、MCP 的产物查询与面板的产物页已经显示过期（`cli.py:405`、`agent/tools.py:187`、`:200`）；对照与实验的接口不算过期（`server.py:812-852`）。
  - 研究记忆的结论把依据记成对照或实验的编号（`memory.py:165`），不记报告产物。读的出口是 `service.memory`（`service.py:619`）；面板的研究线与 `_exp_claims` 直接读库（`server.py:1660`、`:1362`）。
  - 运行时的产物信封、事件与结果都是手拼的字典（`store/__init__.py:212`、`:163`，`runner.py:410`）。结构定义是严格的 pydantic 模型（`schemas/core.py:37-114`），运行时从不调用。结果多出两个结构定义里没有的字段（`runner.py:412-413`，`experiments.py:179` 与 `memory.py:112` 在用）；恢复路径写的两处结果缺 `attempt`（`runner.py:495`、`:509`）。
  - 事件类型表（`schemas/core.py:70`）没有被引用，漏了 `job.launched`、`job.attached`、`job.gpu`、`job.killed`（`ops/jobs.py:399`、`:418`、`:435`）。外部适配器可以写任意类型的事件，包括冒充 `run.finished`（`ops/external.py:120`）。
  - 差距分析没写到的：Sim2Sim 有 6 处来源记录不符合结构定义（`src/sim2sim/integrate.py:85`、`:118`、`:172`、`:202`、`:236`，`provider.py:289`），导入运行的结果也不是 RunResult（`integrate.py:82`）；直接严格校验会让 Sim2Sim 出错。
- 改动：
  1. 报告的血缘（`experiments.py`）：对照报告的上游取两侧运行的输出产物，角色写成 `a:<节点>.<输出>` 与 `b:<节点>.<输出>`；实验报告取已配对运行的输出，角色写成 `<运行编号>:<节点>.<输出>`。来源记录里的证据类型改取实际值，并补上合成输入的血缘标记。
  2. 过期显示：新增 `Store.comparison(cid)`；对照与实验的列表、详情返回报告的 `staleness`（不用 `report_stale` 这个名字，`server.py:837` 已经用它表示报告不完整）。`invalidate` 对不存在的编号报错，返回受影响的对照、实验与研究记忆条目。命令行、MCP 与面板（对照、实验、研究线）显示过期，作废与“命名版本前移”分开显示。
  3. G16a 研究记忆的证据有效性，在读取时计算，历史结论保留不改【已对齐】：
     - 新增 `memory.evidence_status(store, item)`：从每条依据找到报告产物，看它的过期状态。新下的结论在 `set_status` 时把报告产物的编号一起记进依据；旧条目按对照表的 `report_artifact` 找，实验按状态变更时刻之前最新的实验报告找；也查 `links.artifacts`。
     - 结果分三种：依据被作废，显示“待复核”；只是命名版本前移，显示“依据有新版本”；找不到报告，显示“不可追溯”。依据已作废时，拒绝再用它下结论。
     - 证据要精确引用【已对齐】：作废与版本前移分开，不覆盖原来的结论；找不准的如实显示“不可追溯”，不拿现在的最新版本顶替历史证据。
       - 新下的结论记下当时用的那一份报告产物。
       - 旧结论：对照与报告一一对应，按对照表找。实验每生成一次报告就换一份，所以按产物记录找“下结论那一刻之前最后生成的那一份”，并核对它里面主张指标的差值与依据里记下的差值一致；对不上、找不到，就是不可追溯。
       - 报告自己没有登记上游（T05 之前的旧报告，还没有补录）：失效传不到它，也算不可追溯。
     - 接到 `service.memory`、面板的研究线与 `_exp_claims`；MCP 的 `memory_search` 多返回这个字段，不加新工具。
     - 实现时补充（T06）【待确认（施工会话提出）】：
       - 一条结论有几份依据时，按 待复核、不可追溯、有新版本、有效 的次序取最要紧的，细节都列出来。不可追溯的依据也不能再拿来下结论。
       - 重新下过结论之后，已经作废或不可追溯的旧依据由新依据接替，不再算进状态，仍然列在条目里。不然照提示重做了对照、重新下了结论，
         条目还会一直显示待复核。
       - 对照与实验的列表、详情另给“不可追溯”：报告没有登记上游时，过期原因是空的，不说出来会被当成没有过期。
       - 研究项目的摘要（M1-7）也带上结论依据的现状。
     - 理由：写时标记要在作废与命名版本前移两处挂钩，补录的血缘不会回溯，还要替别的会话改条目；读时计算不改历史。
  4. 运行时记录按结构定义校验，放在存储层：
     - `put_artifact` 写入前校验信封；来源记录里结构定义没有的键，归到新增的 `Provenance.extra`，Sim2Sim 的旧写法因此不报错。
     - `add_event` 校验类型：在事件类型表里，或者是带命名空间的扩展类型（例如 `sim2sim.imported`）。`run.`、`attempt.`、`node.`、`artifact.`、`budget.`、`access.`、`job.` 这几个前缀只许平台写；外部适配器写来的，改记为 `log`，原类型留在内容里。
     - `update_run` 写结果时按 RunResult 校验（`create_run` 不校验，Sim2Sim 的导入不受影响）；RunResult 补上那两个字段。恢复路径的两处结果缺 `attempt`，由重写恢复路径的 M1-3 补上，这里不动恢复路径。
     - 事件类型表补上 `job.*` 与 M1-3 新增的事件。
  5. 历史报告补血缘：平台身份手动执行 `cyber --as platform lineage-backfill`，默认只演练，加 `--apply` 才写（第 4 节）。
     - 只补能可靠还原的【已对齐】：报告里写着用了哪些运行，这些运行都还在、都已结束、结束时间不晚于报告的生成时间（之后重试过的，结果已经不是当时那一份），报告里记的指标值与运行的结果一致，输出产物都还在。有一条不满足就不补，说明原因，显示为不可追溯；不拿运行后来的结果或命名版本的最新产物顶替。
     - 每补一份报告在访问日志里记一条：谁补的、补了哪些运行的几条。
     - 实现时补充（T07）【待确认（施工会话提出）】：另外核对报告里记的证据类型与运行状态；报告写到的每个运行都要满足，实验里没有配成对的
       运行后来重试过，整份也不补；演练也要平台身份。
- 测试：
  - `tests/unit/test_core.py`：在链状与菱形的血缘上测 `invalidate`：返回的后代、本身作废与祖先作废、重复作废、缓存不复用、权限与访问日志、未知编号（G37）；非法的证据类型与事件类型被拒；外部适配器写保留前缀的事件被改记为 `log`。
  - `tests/unit/test_formal_provider.py`：结论标为 supported 之后，作废基线运行的评测产物，对照报告显示作废、研究记忆显示待复核、再下结论被拒；实验路径同样走一遍；`/api/comparisons/<id>`、`/api/research` 与 MCP 的 `memory_search` 各断言一次。
  - 补血缘：删掉报告的血缘行模拟旧数据，演练与写入各测一次；改运行的结束时间，造出“不可追溯”的情形。
- 依赖：M1-0。
- 验收：使一个运行的产物失效后，引用它的对照报告、实验报告与研究记忆的结论都显示过期，再下结论被拒；新写的产物、事件与结果都通过结构校验；有测试。
- 不做：知识模块、四类主张与跨会话检索（G16b，M4）；写时标记；把 Sim2Sim 的来源记录改成标准写法（它作为内容整理时再做）；过期查询改成递归联表（报告的上游多了以后再看性能）。

### M1-2 资产登记的最小骨架与版本完整性（G01 的骨架、G02 的必要部分）

- 目标：一套通用的资产身份、版本与内容摘要，现有的实现登记迁上去；同一版本号不对应两份内容，“最新”只有一种算法，来源记录如实。M1 只有“实现”一类资产【已对齐】。
- 现状：
  - 清单定义在 `schemas/core.py:167-233`；命名空间取算法标识的第一段：builtin、fixture、mock、ext、research（`:120`、`:228`）。提供方不是命名空间，Sim2Sim 把能力登记在 `builtin.*` 与 `ext.*` 下（`src/sim2sim/provider.py:163`）。研究者只能登记 `research.<会话>.*`（`registry.py:92-96`）。
  - 版本不可变只对清单摘要各命名空间都查（`registry.py:128-133`）；代码摘要的比较豁免了 builtin、fixture、mock（`:134`），builtin 的外部实现留一条记录后原版本覆盖（`:137-139`）；写入用 `INSERT OR REPLACE`（`store/__init__.py:562-567`），所以内容相同的重复登记也会把已停用的实现悄悄启用、刷新登记时间。
  - 进程内的 19 个内置实现把 CORE_DEPS（核心包里除展示层、`agent/`、`catalog/` 之外的 38 个文件）写进清单的代码路径（`ops/__init__.py:13-19`、`:42`），摘要完全相同。`init` 与平台身份的运行发现代码变了，就原版本覆盖登记（`registry.py:150-161`，`runner.py:149-156`）。
  - 外部实现没写代码路径时，推断入口所在的单个模块文件，推不出就摘要为空；运行时对空摘要或没有记录路径的跳过检查（`registry.py:50-70`，`runner.py:141`）。非 builtin 命名空间里代码路径指向不存在的文件也能登记（`registry.py:69`、`:123`）。
  - “最新”两种取法：查询能力按登记时间（`service.py:112-115`），解析引用按一个有错的版本排序（`store/__init__.py:575-576`：`1.0.0-rc1` 与 `1.0.0` 同序，`1.2.3+x` 当成 `1.2.0`）；`service.capability` 混用两种（`service.py:144-154`）。
  - 运行锁在规划时记摘要（`graph.py:319`），平台身份的运行先刷新再执行新代码，运行锁与产物的来源记录对不上（`runner.py:150-155`）。
  - 缓存键由算法引用、清单摘要、表里的代码摘要、平台进程的环境锁、解析后的配置、输入产物的摘要、节点种子、作用域与任务摘要组成（`graph.py:75-87`），不含子进程入口的执行环境登记（`ops/external.py:59-72`）。来源记录的适配器写死为 python、环境锁取平台进程的，子进程与远程作业的产物也一样（`ops/common.py:95-96`，`ops/external.py:150-152`）。
- 改动：
  1. 新建 `assets` 表（迁移步骤），列：资产类型、资产标识、版本、命名空间、负责人、规格、规格摘要、各部分的摘要、内容摘要、位置、状态、登记时间、登记者；主键是前三列。旧的算法表迁进来（见“数据迁移”）。
  2. 新模块 `src/cyberstudio/assets.py`：资产类型表（M1 只有 `implementation`；以后加类型时补各自的清单校验与摘要组成）、SemVer 2.0 的比较、内容摘要的计算。
  3. 存储层新增 `put_asset`（主键冲突时，内容相同不写、返回已有记录；内容不同抛 `AssetConflict`）、`asset`、`assets`、`latest`、`set_asset_status`。旧的 `put_algorithm`、`algorithm`、`algorithms` 保留为包装函数，返回的形状不变，十几处调用方不用改。服务层新增按类型查询 `assets(asset_type)`；停用实现改走存储层（`service.py:84-91`）。
  4. 登记规则（`registry.py`，T09 已做）：去掉对代码摘要比较的豁免与原版本覆盖；子进程入口在所有命名空间都必须写代码路径，文件都要存在；Python 入口定位不到文件就拒绝；不许给进程内内置实现的标识登记新版本；只差构建号（`+…`）的两个版本视为冲突；位置以资产行的 `location` 为准，程序只读它。meta 里的两个旧键只是给 M1 之前的程序看的副本【已对齐】：由存储层在写 `location` 的同一个事务里写，别处不许写，所以两边不会不一致；和 `algorithms_v1` 一起在 M2 结束时去掉。
     - 实现时补充（T09）【待确认（施工会话提出）】：子进程命令行里点名的、清单目录下存在的文件，也必须列进 `code_paths`，不然入口脚本改了都发现不了。
     - 实现时补充（T09）【待确认（施工会话提出）】：Python 入口执行的必须是登记的那个文件。原来同一个进程里先后跑两个模块同名的算法，
       或者升了版本再跑，执行的会是内存里留着的旧代码，而记录写的是新的；现在每次重新加载，跑完清掉，加载到别处的同名文件就拒绝。
  5. 内置实现自己的内容与核心构建分开记【已对齐】：
     - 实现自己的内容：每个内置实现声明自己的逻辑在哪些模块里（`impl_modules`，例如辨识类是 `ops/sysid.py` 与 `physics/`，技能类是 `ops/skill.py`），资产行的内容摘要由清单与这些模块一起算。同一版本号下这部分变了就是 `AssetConflict`，必须升版本；更新核心构建不能代替。
     - 核心构建 `core_build()`：只算基础设施的模块（运行器、存储、登记、执行图、结构定义、适配器、权限与配置等），也就是现在的 CORE_DEPS 去掉只属于实现的模块；新表 `core_builds` 只追加。两边分不清的模块（例如 `targets.py`：隐藏目标与预算的规则，和单指的任务规格写在一起）两边都算，宁可多升版本。测试断言 CORE_DEPS 里的每个文件至少算进一边，新加的文件漏了就失败。
     - 清单里不再放代码路径（`ops/__init__.py:42`），入口改为与代码位置无关的写法（运行器本来就按算法标识从进程内的表里取函数，`runner.py:345`，入口串只是说明；格式在实现时定，要过清单校验，`registry.py:21-23`）。
     - 运行时的完整性检查（`runner.py:134-159`）改为：实现自己的内容与登记的不符，任何身份都拒绝，提示升版本；核心构建没有登记过，平台身份追加一条并留痕，其他身份拒绝。
     - 实现时补充（T09）【待确认（施工会话提出）】：
       - 入口写成 `builtin:<算法标识>`。执行哪个函数算进实现自己的内容（同一组模块里换一个函数，也是换了内容）。
       - 一个内置实现的内容，按“函数所在的模块，加上它在包内一路引用到的模块”算，测试核对没有漏；所以动 `physics/`、`bench.py`、
         `targets.py` 时，几乎所有内置实现都要升版本。核心构建是执行路径上其余的全部文件，新加的文件自动算进去。
       - 源码只在进程导入时读一遍：之后磁盘上的文件换了，这个进程记的还是它真正在跑的那一份。
       - 内置实现只有程序带的那一版有代码。旧版本的登记留着，执行时拒绝，不悄悄换成新的；从基线固定、不执行的节点不受影响。
         不点名版本时用程序带的版本，程序退回旧版也一样。
       - 核心构建进平台进程里执行的节点（内置实现、Python 入口）的运行锁、缓存键与来源记录；子进程实现不带。理由：子进程实现的结果
         由它自己的代码算出，带上的话，平台一升级，跑了一半的远程训练就接不回来，外部算法的缓存也全部作废。但不论哪种实现，
         核心构建没有登记过，都只有平台身份能运行。
       - 每个内置实现版本的内容是哪一份，记在 `tests/unit/builtin_contents.json`，只加不改：改了内容没升版本，测试就不过。
         不然要到升级已有的实验库时才会发现。
     - 摘要一致：新增 `registry.load(ref)`，给出实现的内容摘要与当前核心构建的摘要；规划、运行器（`runner.py:297`）、服务层的列表与面板都改用它。两个摘要在规划时写进运行锁，缓存键与来源记录都取运行锁里的值；执行时重算，不一致就按完整性错误失败，重新提交即可。
     - 理由：只去掉原版本覆盖的话，核心每改一次，19 个内置实现都要升版本；把构建号写进版本号，能力目录的运行计数会归零（`catalog/__init__.py:32`），重放也解析不到旧的引用（`graph.py:115-118`）；只记核心构建、不记实现自己的内容，算法的改动就能绕过版本不可变。
  6. 选“最新”与版本先后分开【已对齐】：版本先后只按 SemVer 2.0 算（含预发布版本）；选最新另有一条规则：有稳定版取最高的稳定版，全是预发布版才取最高的预发布版，点名的版本照常可用。`0.x` 没有预发布标记，算稳定版。存储层、引用解析与能力查询共用这条规则；版本号的格式收紧到 SemVer（`schemas/core.py:216`）。
  7. 运行时，登记时摘要为空或者没有记录路径的实现一律拒绝（`runner.py:141`），提示登记新版本。
  8. 来源记录如实：`OpContext` 加 `adapter` 字段，运行器按实际的分派填 `builtin`、`python` 或 `cmd`，远程作业填 `cmd-remote`（`runner.py:341-350`、`ops/external.py:78`），`ops/common.py:95` 改用它；子进程与远程作业的来源记录与缓存键，加上执行环境登记的摘要（不含密钥的值，由 M1-4 提供）。
     - 新运行的缓存判定与作业的恢复分开【已对齐】：缓存键看执行环境的登记与平台里起作业的那几个文件（`ops.ADAPTER_FILES`），换了其中
       一样就重新算；接回还在跑的作业只看作业的身份，平台升级、执行环境改了登记，照样接得回来。接回的作业是按当时的环境起的，
       来源记录写当时的，结果不给以后的运行当缓存。
- 摘要范围按实现缩小，不进 M1：能列出依赖的只有文件级的静态分析，运行器、存储、登记、结构定义这些执行语义模块只能手工计入，38 个文件里只能剔除 6 个左右；M1 改的正是这些模块，缩小以后研究者的运行照样常被拒，而这时误复用缓存的风险最大。等 G07a 之后在 M2 做，算不出时退回整个核心（G02 的约束【已对齐】）。
- 数据迁移：
  - T08 的一步（编号 3）只搬家、不改内容：行逐条复制，位置从 meta 键读进资产行，这些键留着（M1 之前的程序靠它们核对外部实现的代码，删了它会不核对就跑），和 `algorithms_v1` 一起在 M2 结束时去掉。位置不算内容：同样的内容换个目录重新登记，只更新位置。下面改内容的部分由 T09 另起一步。
  - T09 的一步（编号 4，`core_builds`，`compat` 4：第 3 版的程序会把内置实现在原版本上改回旧的内容）：只改版本号与这份程序相同的内置实现，
    别的行一个字都不动。原来的两个摘要进 `legacy_json` 列，访问日志每行记一条 `registry.rebased`。M1 之前的程序拦不住它打开：
    外部实现与研究记忆照常，内置实现跑不了（不会用旧代码冒充新登记）。
  - 迁移步骤在一个事务里逐行复制：外部实现的摘要拆成清单与代码两部分；进程内实现去掉清单里的代码路径、入口改成新的写法、按实现自己的模块重算内容摘要，旧的两个摘要留在 legacy 字段，旧的代码摘要写进 `core_builds`（登记者记为 migration）。状态、登记时间与登记者照搬。旧表改名为 `algorithms_v1`，保留到 M2 结束；原来的名字 `algorithms` 换成只读的视图，旧代码读得到，写会报错，不会悄悄另建一张表。
  - 历史上被原版本覆盖的内容只留在运行锁、产物的来源记录与访问日志里，不改写。迁移时扫描运行锁，与迁移后的行对不上的按引用汇总，在访问日志里记一条 `registry.legacy_conflict`。
  - 摘要为空的旧行保留，运行时拒绝。
  - 后果：进程内实现的缓存全部失效，这是有意的保守处理；跨越迁移的对照会多出一项清单差异（`experiments.py:124`）。
- 测试：
  - 新建 `tests/unit/test_assets.py`：
    - `init` 之后按类型查到 19 个内置实现；包装函数返回的形状不变；查未知类型报错。
    - 对五个命名空间做参数化（在临时目录复制 `fixtures/adapters/fake_eval_cli.py`）：同版本改代码或改清单都被拒，升版本后通过，旧行不变；先停用、再用相同内容登记，状态与登记时间都不变。
    - 依次登记 0.9.0、0.10.0、1.0.0-rc.1，再重复登记 0.9.0：按版本先后 1.0.0-rc.1 最高，选最新时存储层、引用解析、能力列表与单项能力查询都拿到 0.10.0；只登记 1.0.0-rc.1 与 1.0.0-rc.2 时拿到 1.0.0-rc.2；点名 1.0.0-rc.1 能用；`1.0.0+x` 与 `1.0.0` 冲突。
    - 子进程入口不写代码路径、文件缺失、Python 入口定位不到，三种都被拒；直接插入一行空摘要，运行以完整性错误失败。
    - 替换 `core_build`：研究者的运行被拒，资产行不变；平台身份的运行通过，`core_builds` 追加一条并留痕。改一个内置实现自己的模块而不升版本：平台身份的运行也被拒，`init` 报 `AssetConflict`，升版本之后通过。运行锁、缓存键与来源记录里的两个摘要相同；不命中旧摘要的缓存。
    - 改内置表里某个清单而不升版本，`init` 报 `AssetConflict`。
    - 来源记录的适配器：内置实现为 builtin，`ext.retarget-demo` 为 cmd，研究者的 Python 实现为 python；`tests/unit/test_jobs.py` 的远程夹具里为 cmd-remote。
  - 迁移测试放进 `test_store_migrations.py`：用旧的建表语句建库，插入算法行与 meta 键，打开后核对包装函数、位置与外部摘要的读取、`registry.legacy_conflict`；再打开一次核对可重复执行。
  - 要改的现有测试：`test_formal_provider.py:101-115`（同版本重新登记改为预期被拒，升到 0.1.1 后通过）；`tests/acceptance/test_scenarios.py:225`（改为提供真实的模块文件）与 `:239`（替换目标改为 `core_build`）；`test_server.py:720`、`:1141`（改用 `registry.load` 取摘要）。
- 依赖：M1-0；执行环境的摘要来自 M1-4（M1-4 没合入时先不接这一项）。
- 验收：G02 第一轮的部分：改实现的代码或清单而不升版本，各命名空间都拒绝登记；“最新”在查询与解析里一致；两次只差执行环境的运行，缓存键与来源记录不同；来源记录的适配器如实。G01 的骨架：按类型查到全部已登记的实现，同一版本号不对应两份内容。都有测试。
- 不做：许可、提供方与贡献者等字段；契约等新类型；摘要范围按实现缩小；能力目录、技能与提供方并入资产登记。
- 已知问题，M1 不改：`builtin.compare@1` 这类没有登记的伪引用占着 builtin 命名空间（`experiments.py:349`、`:417`，`feedback.py:53`，`seed.py:52`），而研究记忆按 `builtin.` 前缀认定正式证据（`memory.py:60`）；随 G16b 一起整理。
- 对内容的影响：Sim2Sim 的代码每改一次，都要升 `src/sim2sim/capabilities/*.json` 里的版本，否则内容安装时登记失败（deploy-eval 的代码路径覆盖整个包，`tests/sim2sim/test_platform_capability.py:30-51`）。这是不可变规则对内容的正常要求。

### M1-3 运行器的失联与恢复（G08）

- 目标：失联、租约过期与确认停止分开；状态不明时不重新提交；确认停止之后才释放显卡锁。
- 现状：
  - 心跳在认领尝试时写（`runner.py:229`），每次写事件也会刷新（`store/__init__.py:170-172`），别的进程写的取消、恢复事件同样会刷新它，所以当不了租约；远程轮询时反而不写。`recover` 只看进程号与主机名（`runner.py:481`），过期参数没有用上（`:473`）。
  - `recover` 只扫 running 的运行（`:478`）。worker 不在时，先把尝试记为 interrupted（`:489`），然后：有取消请求就直接记 cancelled，不碰远程作业（`:493-498`）；续跑就在本进程执行或另起 worker（`:499-506`）；不续跑就记 failed，也不碰远程作业（`:507-513`）。
  - 远程作业的目录按尝试号建（`ops/jobs.py:357`）。新的尝试读上一次的 `remote.json`：在跑或成功结束就接回；查询出错记为 unknown，然后直接重新提交（`:360-366`）。`remote.json` 在启动之后才写（`:396`），启动与写入之间进程被杀，恢复时也会重复提交。
  - 取消：轮询里发现取消请求就调 `_kill`（`:427`、`:199-210`）。它不看退出码，连接断了也照样记 `job.killed`（`:432-435`）；不确认进程组已经退出，就写退出码 137、删掉显卡锁（`:206-208`）；存活只查组长进程（`:182`、`:245`、`:302`）。
  - 显卡锁在远程主机的 `locks/gpuN` 下，由包装脚本、`_kill`、挑卡时的清扫（没启动的作业有 120 秒宽限）与 gc 删除（`:271-272`、`:241-252`、`:335-339`）。远程作业没有预算预留，探测在节点里直接扣（`targets.py:173-189`），所以 M1 里要管的只有显卡锁。
  - 差距分析没写到的：本机的前台子进程自成会话（`ops/jobs.py:129-130`），worker 被杀后它还在跑，恢复时会再起一个；`_claim` 遇到不认识的尝试状态会复用原来的尝试号（`runner.py:225`）。
  - 现有的“假远程”只有 localhost（`tests/unit/test_jobs.py:51-61`），不经过 ssh，也没法注入故障；运行器自己的故障注入会被 `spawn_worker` 去掉（`runner.py:98-103`、`:451`）。
- 改动：
  - 状态：运行的状态不变；尝试与节点加 `lost`（失联，状态不明）与 `cancelling`（已请求停止，还没确认）。`cyber status` 与 MCP 的 `run_status` 已经显示尝试与节点的状态（`cli.py:355`，`agent/tools.py:216`），面板加这两个状态的标签（`web/js/core.js:199-200`、`:506`）。不给运行加新状态，免得牵动 MCP 工具与面板的大量代码。
  - `ops/common.py`：新增异常 `JobUnconfirmed(reason, host, job)`。
  - `ops/jobs.py`：
    - 先写 `remote.json`（phase=preparing），启动之后改为 launched；localhost 也由包装脚本写进程号。
    - 新增 `reconcile(handle)`，返回 running、succeeded、stopped 或 unknown：ssh 失败，或者 preparing 而没有进程号、未满 120 秒，都算 unknown。存活改查整个进程组（`kill -0 -- -<pgid>`）。
    - `_kill` 改为 `_stop`：检查退出码，确认进程组已经退出，才写退出码、删显卡锁，返回是否确认。
    - 四种情况抛 `JobUnconfirmed`，并记 `job.stop_unconfirmed`：接回时查询结果为 unknown（`:363` 处）；失联超过 `lost_after_s`；取消或超时之后没能确认停止；启动作业的回执几次都没收到（T18 实测：现在会把运行记成 failed，作业却还在跑、占着显卡锁，再重试就起第二个）。
    - `lost_after_s` 和 `poll_s` 一样写进执行环境的登记：worker 子进程里的测试才调得小。
    - localhost 的作业结束后会成为 worker 的僵尸子进程，`kill -0` 仍当它活着（T18 实测：`_kill` 每次等满 20 秒）；判断存活时要排除僵尸，否则改查进程组之后可能一直确认不了停止。
    - 每轮轮询续租。
  - 存储层：写事件不再刷新心跳；新增 `renew_lease(run_id, attempt)`，只有持有这个尝试的 worker 调用。
  - `runner.py`：
    - 执行时捕获 `JobUnconfirmed`，把节点与尝试记为 `lost` 或 `cancelling` 后返回，不终结运行；`_claim`（`:225`）认识这两个状态。
    - 新增 `_finish(run_id, status, …)`，作为终结运行的唯一出口（以后预算的结算挂在这里）。
    - `recover`：同一台主机看进程号，不同主机看租约是否过期（用上 `stale_s`）。对当前尝试的作业句柄做 `reconcile`：unknown 就记 `lost` 并跳过，不重新提交；有取消请求时先 `_stop`，确认停止才 `_finish(cancelled)`，否则记 `cancelling`；不续跑时同理。
    - 本机的孤儿进程组：旧尝试的进程组还在同一台主机上时，`recover` 核对身份之后停掉它，确认退出再续跑；核对不上或停不掉，就记 `lost`，不发信号，不续跑【已对齐】。核对的办法：
      - 启动作业时写下作业的身份（本机写 `job.json`，远程写 `remote.json`）：主机的启动标识、进程号、进程组号、进程启动时刻、作业目录与尝试号。取这些的脚本要同时认 Linux（`/proc`）与 macOS（`sysctl`、`ps`）。
      - 主机的启动标识变了：主机重启过，作业已经停了。进程号在、启动时刻一致：就是这个作业，可以停。进程号在、启动时刻不一致：进程号已被别的进程用了；还在用的进程组号不会被系统重新分配（POSIX 的规定），所以原来的组已经空了，作业已经停了。组长已经退出、组里还有成员：每个成员的工作目录或命令行都含作业目录才停。其余情况，包括拿不到任何一项信息，都算核对不上。
    - 旧尝试迟到的结果不覆盖新尝试【已对齐】：节点与运行结果的提交带上尝试号，在事务里核对它仍是当前尝试，不是就拒收，记 `attempt.late_result`。作业的输出目录本来就按尝试分开。
    - 人工出口：`cyber recover --confirm-stopped <运行> --reason <理由>`，权限项 `run.recover:confirm`，只给平台身份；确认之后才释放显卡锁、终结运行。
    - `_claim` 遇到另一台主机上没有过期的租约时报 `RunBusy`。
  - 迁移前的作业检查（`store/migrations.py` 的 `unsettled_runs`）同步完善【已对齐】：现在只看 running 的运行，而 T18 测出过运行已经记成 failed、远程作业还活着的情况。改为按作业句柄核对：不论运行记成什么状态，只要它的作业没有确认停止，都算状态不明。
  - 事件类型表补上 `job.preparing`、`job.stop_unconfirmed`、`attempt.lost`、`attempt.late_result`（M1-1 的校验要认它们）。
  - MCP 的 `run_wait` 遇到 `lost` 时在返回里指向 `recover`，不一直等到超时。
- 数据迁移：不改表结构；旧的 `remote.json` 没有 phase 字段，按 launched 处理。
- 测试：
  - 用 M1-11 的假远程夹具。
  - `tests/unit/test_jobs.py` 新增：
    1. 平台进程在启动作业之后、写句柄之前被杀：`recover` 接回，远程主机上只有一个作业。
    2. 状态查询失败：`recover` 记 `lost`，运行仍是 running，显卡锁还在；清掉故障后接回成功。
    3. 取消时连接断开：没有 `job.killed`，状态是 `cancelling`，作业仍在跑，锁还在；清掉故障后 `recover` 得到 cancelled，锁被删掉。
    4. 失联超时；另一台主机的租约；`--confirm-stopped` 的权限。
    5. 本机 worker 被杀、子进程仍在执行【已对齐】：子进程自成会话、持续运行；杀掉 worker 之后 `recover` 停掉子进程组、确认退出再续跑，只有一份结果。
    6. 身份核对不上：改写 `job.json` 里的启动时刻（模拟进程号复用）或删掉它，`recover` 记 `lost`，不发信号，那个进程还活着，不续跑。
    7. 旧尝试迟到的结果：旧尝试的 worker 没有死（用信号停住），人工确认之后开新尝试；恢复旧 worker，它的提交被拒，新尝试的结果不变，留下 `attempt.late_result`。
  - 现有的 `test_jobs.py:145`（取消）、`:159`（接回）、`tests/acceptance/test_scenarios.py:125`（S4 崩溃恢复）、`test_hardening.py:91` 照常通过。
  - 面板：`tests/web/core.test.mjs` 加两个状态的标签。
- 依赖：M1-1 的事件校验（新的事件类型要进表）；M1-11 的假远程夹具；与 M1-4 同改 `ops/jobs.py`，排在它之后。
- 验收：G08 的验收：假远程上三种情况，`recover` 都不重复提交，状态如实记为失联或待确认，接回后继续；确认停止之后才释放显卡锁；本机 worker 被杀时不误杀无关的进程，旧尝试迟到的结果不覆盖新尝试；有自动化测试。
- 不做：排队与调度；预算的预留与结算（G30a）；ssh 之外的探活方式。
- T10 留给这一项的：用到密钥的本机作业，日志经过 worker 打码再落盘，worker 被杀之后它一打印就会出错退出；接回作业时平台不取密钥，
  环境里恰好还有才拿来打码。
- 风险：进程号复用靠启动时刻与主机启动标识核对，核对不上就记失联、让人确认，不误杀；运行可能长时间停在 running 加 lost，要靠 `recover` 或人工确认收尾。

### M1-4 作业环境的白名单与密钥（G09、G32）

- 目标：作业环境按明确的白名单构造，不只是剔除 `CYBER_` 前缀；本机、localhost 与远程一致；执行环境登记与实验库里不存密钥的值【已对齐】。
- 现状：
  - 本机：平台进程的环境去掉 `CYBER_` 开头的，再加三个作业标识（`ops/external.py:97-99`）；登记的变量去掉 `CYBER_` 开头的（`:100-101`）；`PYTHONPATH` 拼上继承来的值（`:102-103`）。
  - localhost：用同一份基础环境（`ops/jobs.py:275`），再加上启动脚本里没有过滤的登记变量（`:384-391`），所以登记里的 `CYBER_` 变量在 localhost 上进得了作业。
  - SSH：作业带着远程主机的整个登录环境（`ops/jobs.py:282-289`），里面有没有 SSH 代理的套接字取决于 ssh 的配置，没核对。
  - 执行环境登记存在 meta 表，键是 `runtime_env:<名字>`，值是 JSON，变量的值原样存（`ops/external.py:28-38`；远程在 `service.py:303`，本机在 `:316-317`，后者差距分析漏了）。读取的地方有 `ops/external.py:59-72`、`service.py:265-269`（连值一起返回）、`onboard.py:105-113`、`src/sim2sim/provider.py:49`；启动脚本 `command.sh` 里也写着这些值（`ops/jobs.py:389-391`）。
  - 现有登记用到的变量：本机 `SIM2SIM_ROOT`、`SIM2SIM_UPSTREAM`（`src/sim2sim/provider.py:109-111`）；GPU 端 `CUDA_VISIBLE_DEVICES=auto`、`OMP_NUM_THREADS`、`WARP_CACHE_PATH`、`MUJOCO_GL`、`DEX_SUPERMIMIC_DIR`（`:250-255`）。Sim2Sim 的适配器还从继承的环境里读 `SIM2SIM_RUNS_DIR`、`SIM2SIM_BUNDLE_ROOTS`、`SIM2SIM_WORKERS`（`src/sim2sim/adapters/cyber_ops.py:41-45`、`:121`），有测试依赖这一点。
  - Sim2Sim 读封存参数的平台子进程继承完整的环境（`src/sim2sim/integrate.py:293`），实际只需要 `PYTHONPATH`、`SIM2SIM_ROOT`、线程数，外加可选的 `SIM2SIM_VAULT`。
  - 挑卡取第一张空闲的卡（`ops/jobs.py:256-261`），帮助文字写“最空”的有两处（`cli.py:1142`、`src/sim2sim/provider.py:227`）。
  - 文件权限：`var/` 是 755，`cyber.db` 是 644，存储层不设权限（`store/__init__.py:97-110`）。
- 改动：
  - 新建 `src/cyberstudio/ops/jobenv.py`，`build_job_env(spec, ctx, host)` 给本机、localhost、SSH 与 Sim2Sim 的平台子进程共用。白名单分四类【已对齐】：
    - A 取执行主机自己的值：`PATH`、`HOME`、`USER`、`LOGNAME`、`SHELL`、`LANG`、`LC_ALL`、`LC_CTYPE`、`TZ`、`TMPDIR`。
    - B 由平台构造：`CYBER_ADAPTER=1`、`CYBER_RUN_ID`、`CYBER_ROLE=researcher`；有显卡时 `CYBER_GPU`，再由它导出 `CUDA_VISIBLE_DEVICES`；`PYTHONPATH` 只取平台为适配器加的路径与登记的值，不拼继承来的。
    - C 来自执行环境登记：`env`，非敏感的字面值；`pass_env`，只记名字，值取执行主机的环境（Sim2Sim 填 `SIM2SIM_RUNS_DIR`、`SIM2SIM_BUNDLE_ROOTS`、`SIM2SIM_WORKERS`，需要时加 `LD_LIBRARY_PATH`、`CUDA_HOME`、`CONDA_PREFIX` 与代理变量）；`secret_env`，名字到引用的映射，M1 只支持 `env:<变量名>`，值在启动前才从平台进程的环境里取。引用要先经平台授权：平台身份用 `cyber --as platform secret grant <变量名> --runtime <执行环境>` 登记哪个执行环境可以用哪把密钥（权限项 `secret.grant`，与登记执行环境的 `runtime.configure` 分开），登记与启动时都核对，没有授权就拒绝。`CYBER_` 开头的、模型配置里用到的密钥变量名不能授权。所以只在登记里声明变量名，拿不到任何平台密钥【已对齐】。
    - D 启动前的末检：B 之外的任何 `CYBER_` 变量，以及 `SSH_AUTH_SOCK`、`SSH_AGENT_PID`、`SSH_CONNECTION`、`SSH_CLIENT`，出现一个就拒绝启动。
    - 两套环境配置【已对齐】：普通作业与第三方适配器用上面的白名单（`job`）；平台自己的封存评测子进程（Sim2Sim 读封存参数的那一个）用 `sealed`，另给 vault 的路径 `SIM2SIM_VAULT`。`sealed` 只由平台代码里固定的调用点使用，登记与清单都选不了；普通作业的环境里没有 vault 的路径，也没有平台的令牌。
  - 远程：白名单在远程主机上执行。`_launch` 经标准输入发过去的脚本，先取 A 类的值、清空其余的变量（`env -i`），再导出 B、C 与密钥，然后 `setsid`。密钥不写进 `command.sh`，也不进命令行参数；接回已有作业时不再解析密钥；缺变量在启动前报错。
  - 密钥不进日志、命令行、启动脚本与普通的运行记录【已对齐】：不写进 `command.sh`、命令行参数、事件、运行规格、运行锁与来源记录；报错只写变量名；作业的标准输出与错误、平台脚本出错时带进运行记录的那段标准错误，入库之前都把这次注入的密钥值按字面换成 `***`（只处理平台自己注入的值）。变量名在登记时就按标识符校验：T18 实测，名字不合法时 bash 会把“名字=值”整条打到标准错误里。
  - 登记校验（`set_runtime_env`）：拒绝 `CYBER_` 开头的名字、A 与 B 里的名字、敏感的名字与像密钥的值，提示改用 `secret_env`。敏感的名字按 `(^|_)((API|ACCESS|PRIVATE|SECRET)_?KEY|TOKEN|SECRET|PASSW(OR)?D|CREDENTIALS?)$` 判断（不会误伤 `TOKENIZERS_PARALLELISM`）；像密钥的值以 `sk-`、`ghp_`、`hf_`、`AKIA`、`-----BEGIN` 开头。模型配置的 options 与 base_url 里的用户信息同样校验。读到旧格式的登记时丢掉这些值，迁移之前也不会下发。
  - 执行环境的摘要：`runtime_env_digest(name)` 只对名字、字面值与引用算摘要，不含密钥的值，给 M1-2 的缓存键与来源记录用。
  - Sim2Sim 的平台子进程（`src/sim2sim/integrate.py:293`）改用 `sealed` 配置：A 类，加 `PYTHONPATH`、`SIM2SIM_ROOT` 与线程数，再透传 `SIM2SIM_VAULT`、`SIM2SIM_UPSTREAM`、`SIM2SIM_RUNS_DIR`、`MUJOCO_GL`；`_ensure_runtime` 发现旧登记缺 `pass_env` 时重新登记（`src/sim2sim/provider.py:102-103`）。
  - 命令行：`cyber runtime set` 加 `--pass-env` 与 `--secret-env`；两处帮助文字改成“编号最小的空闲卡”。`service.py:265-269` 返回的登记里只有引用，没有值。
  - 文件权限：新建 home 时设 700；`cyber.db` 先以 600 建好再连接。
  - 实现时补充（T10）【待确认（施工会话提出）】：
    - ssh 上去掉名单之外的变量用 `env -u <名字>…`，命令行上只有名字。没用 `env -i 名=值`：密钥会出现在命令行里；也没用 unset：
      只读的变量、导出的函数、名字不合法的去不掉。看不到登录环境里有哪些变量，就不启动。
    - 密钥按用户的授权范围给【已对齐，第四轮评审】：授权给一个执行环境，用这个环境的实现都能用，包括科研会话自己登记的 `research.*`。
      平台自己的变量与模型配置用的密钥照旧不能授权。（原来写的是 `research.*` 一律不能用。）
    - 密钥的值不到 8 个字符就不给作业：打码会误伤正常的内容，不打码会漏。
    - 打码按字面换，覆盖作业的日志、事件、指标、摘要、失败信息与平台脚本的报错；产物文件的内容、经过编码或拆开打印的，不管。
      用到密钥的作业，主机上的作业目录设成 700，那里的日志是原文。
    - 迁移里改文件的事（权限、旧启动脚本、重整库文件）放在“收尾”里：只由 `upgrade()` 在提交之后、维护窗口里做，演练时只报告；
      没做完的记着，再执行一次 `cyber store migrate --apply` 接着做。
- 数据迁移（一个迁移步骤）：
  - meta 里的执行环境登记从 v1 升到 v2：删掉 `CYBER_` 变量；敏感项改成 `secret_env` 的 `env:<同名>` 引用，并标 `needs_secret`，`cyber doctor` 据此提示；补上 `pass_env`。改写在 `PRAGMA secure_delete=ON` 下进行，之后 `wal_checkpoint(TRUNCATE)`，旧值不留在空闲页与日志里。
  - home 改为 700；`cyber.db`、`-wal`、`-shm` 改为 600。
  - `runs/*/work/*/command.sh` 里敏感变量的值换成占位；远程主机上的副本只列出清单，未经批准不删【已对齐】。
  - 不承诺擦除历史副本【已对齐】：其他工作树的 `var/`、手工备份与文件系统快照里可能还有旧值；只列出已知的位置写进 `docs/STATUS.md`，未经批准不删。存过的密钥，建议在服务方那里更换。
- 测试：
  - 新建 `tests/unit/test_job_env.py`：给 `fixtures/adapters/slow_job_cli.py` 加一个选项，只输出变量名，以及每个虚构值的摘要有没有出现，不输出值。在父进程里放虚构的 `CYBER_TOKEN`、`MIMO_API_KEY`、`X_SERVICE_TOKEN` 与 `SSH_AUTH_SOCK`，本机、localhost、假远程（M1-11 的夹具）各跑一次：禁止的集合为空，允许的变量齐全，除 A 类之外三处的名单一致；声明为 `secret_env` 的虚构密钥只送到作业；没有授权的引用与模型配置的密钥变量名都被拒；普通作业看不到 `SIM2SIM_VAULT`；适配器把密钥值打印出来，入库的日志里只有 `***`。登记被拒的几种情况。扫描 home 下全部文件（含 `cyber.db` 与 `-wal`），找不到任何一个虚构值。文件权限。v1 登记的迁移。Sim2Sim 平台子进程的环境。
  - 要改的现有测试：`tests/unit/test_install.py:85` 改为期望登记 `CYBER_TOKEN` 被拒；`test_jobs.py:192-200` 的挑卡断言不变。
- 依赖：M1-0；M1-11 的假远程夹具。
- 验收：G09、G32 的验收【已对齐】：按白名单构造环境，本机与远程一致；虚构的密钥到不了作业，在实验库里也查不到；帮助与实际挑卡一致；有测试。
- 没有验证的：ssh 路径只在假主机（macOS）上测过，没在真实的 Linux 主机上测；fuwuqi 上新旧环境的变量名单没有比（不占用共享主机），
  第一次在那里跑之前要比：`ssh fuwuqi 'bash -s' <<< 'compgen -e | sort'`，只打印名字。白名单不是隔离：作业与平台是同一个系统用户，
  能读它的文件；进程内的 Python 入口直接看得到平台进程的全部环境变量。
- 不做：`vault:<名字>` 形式的密钥引用（无人值守的恢复要用，以后做）；通用的日志与产物脱敏（平台自己注入的密钥除外）；容器级的隔离（G12）。
- 风险：白名单会丢掉远程登录环境里的代理、`LD_LIBRARY_PATH` 这类变量。切换之前先在 fuwuqi 上比一次新旧环境的变量名单（只比名字，不读值），缺的加进执行环境登记的 `pass_env`。`env:` 引用在另一个终端里恢复时可能缺变量，启动前报错。

### M1-5 默认拒绝、认证报错与授予检查（G29 的第一轮部分、G30 里授予数额的检查）

- 现状：
  - 权限表里没有的操作默认允许（`security.py:44-48`）。核对之后，现有 `check` 用到的操作名都在表里，默认允许还没有被触发过；真正的缺口是完全不查权限的写操作：模型配置（`service.py:191`、`:233`）、内容安装（`:245`）、实验先写记录后查权限（`experiments.py:71`，查在 `:89`）、对照与实验报告（`:347-353`、`:414-420`）、失败反馈（`feedback.py:51-58`）、查看远程作业时连主机（`service.py:332`）。差距分析只写了默认允许，这里补上。
  - `--as platform`：能读到登记的 vault 就自动取令牌（`config.py:112-114`）；令牌对不上就降为未认证的研究者（`:120-121`），只有遇到特权操作才以退出码 3 结束（`cli.py:1222`），读命令照常以研究者身份跑。面板的取消（`server.py:2022-2024`）与引导（`onboard.py:136-139`）依赖这个静默降级。
  - 授予预算不查数额，也不查账本是否存在，账本不存在时仍记一条流水（`service.py:551-557`）；命令行不给数额时抛 TypeError（`cli.py:546`）；Sim2Sim 的授予放过 NaN（`src/sim2sim/integrate.py:268`）。
- 改动：
  - `security.allowed`：表里没有的操作返回 False。
  - 补权限项，并在各自的入口检查：`model.configure`（researcher、platform、owner）；`provider.setup`（platform）；`record.write`（对照报告、实验报告与失败反馈；researcher、platform、owner、auditor）；`runtime.inspect`（researcher、platform、owner）；`run.recover:confirm`（platform，M1-3 用）；实验入口先查 `run.submit` 再写记录。M1-7、M1-8 的新操作也登记进来。
  - `config.py` 新增 `AuthenticationError(PermissionError)`：显式要求特权身份（`--as` 或 `CYBER_ROLE`）而认证失败时直接抛出，命令行以退出码 3 结束；面板的取消捕获它、返回 403（`server.py:2022`）；引导捕获它、给出原来的提示（`onboard.py:136`）。不只在命令行入口判断，因为 SDK 与 `CYBER_ROLE` 也会走到静默降级。
  - “能读 vault 就自动取令牌”的便利保留（`CYBER_STRICT_TOKENS=1` 时必须显式给令牌）：它不是降级，M1 不改。
  - 授予预算：数额必须是有限的正数，账本必须存在；命令行校验参数；`src/sim2sim/integrate.py:268` 加有限数检查。
- 数据迁移：没有。
- 测试：新建 `tests/unit/test_security.py`：用语法树扫描 `src/` 里所有 `check` 的操作名，确认都在权限表里（以后新加的操作漏了登记，这个测试会失败）；表外的操作被拒；viewer 的写操作被拒；`main(["--as", "platform", "whoami"])` 令牌错误时退出码 3；面板没有令牌时返回 403；授予 0、负数、NaN 与不存在的账本都被拒。要改的现有测试：`tests/acceptance/test_hardening.py:21-30` 改为期望 `AuthenticationError`。
- 依赖：无；建议早合入，之后各工作包的新操作直接登记。合入之前要跑全量测试（G29 的约定）。
- 验收：G29 第一轮的验收：未定义的受保护操作被拒；`--as platform` 的令牌错误时报错退出；全量测试通过。授予负数被拒。都有测试。
- 不做：按项目的权限、审批与预先授权、各团队的令牌（G29 的其余部分）；预算的预留（G30a）。

### M1-6 核心与内容解耦（G07a）

- 目标：核心不导入 Sim2Sim 与单指的内容；卸掉 Sim2Sim 之后，核心的命令行、面板与测试都正常；单指系统辨识（RS-2）的结果不变【已对齐】。只做让核心不依赖内容的最小办法，不做完整的扩展机制（G07c）。
- 现状：
  - Sim2Sim：命令行里有 8 处导入（`cli.py:777-925`，解析器在 `:1179-1207`），面板一处（`server.py:1637`）。缺包时 `cyber sim2sim` 抛出没人接的导入错误，面板只是这一块报错。另外写死的有：数据目录（`server.py:1622-1623`）、路由（`:2150-2155`）、文档白名单（`server.py:105`、`web/js/app.js:19`）、按 `s2s-` 列预算（`service.py:548`）；网页有 `web/js/pages/sim2sim.js`、`app.js:11-19`、`lab.js:219-221` 与 `css/pages.css:9`。两个包在同一个发行包里（`pyproject.toml:26-27`、`:35`）；Sim2Sim 已经通过入口组 `cyberstudio.providers` 登记为内容提供方。
  - 单指写死在核心逻辑里的：面板的通道、管线映射、审计任务与目标、算法名（`server.py:48-90`、`:1397`、`:1584-1588`）；服务层与命令行的默认值（`service.py:519`、`:583`，`cli.py:1086`、`:1153`）；渲染自检直接导入单指模型（`cli.py:166`、`onboard.py:47`）；`targets.py:68` 按 finger-v1 分支、`:244` 写死 T0；`physics/__init__.py:14`、`:68-80`；`bench.py:213`；`ops/sysid.py:321`、`:360`、`:412`、`:466`；`sdk.py:16-17` 重新导出单指内容，`:29` 写死默认的初始姿态。
  - 可以整块挪走的演示内容：模型与探测（`physics/finger.py`、`physics/analytic.py`、`physics/probes.py:127-160`、`physics/render.py:22-43`）；任务与评分（`bench.py:16-18`、`:42-101`、`:144-247`、`:265-318`）；19 个内置算子（`ops/skill.py`、`ops/sysid.py`，清单在 `ops/__init__.py:55-191`）；目标与规格（`seed.py:15-23`、`targets.py:141-151`、`:283-324`、`pipelines.py`、`demo.py`、`cli.py:942-959`）。
  - 测试：用到 `env` 夹具的测试都经 `tests/conftest.py:31` 的初始化依赖单指；直接导入单指模块的有 `conftest.py:37`、`:45`，`test_core.py:7`，`test_inspect.py:6`，`tests/acceptance/test_hardening.py:12-15`、`:50`，`test_physics.py:7-9`。
- 改动，分两次合入：
  1. Sim2Sim 解耦。只改不计入摘要的文件，核心与 Sim2Sim 的摘要都不变，RS-1 的来源记录也不变：
     - Sim2Sim 的命令行与面板视图挂在它已有的提供方模块 `src/sim2sim/provider.py` 上（Sim2Sim 把它算作展示层，改它不动 Sim2Sim 的摘要）：模块提供可选的 `cli(argv, ctx)` 与 `panel`（只读接口与静态文件）。【已对齐】
     - 核心的 `providers.py` 新增 `cli_extensions()` 与 `panel_extensions()`：只读入口点的元数据，命令或路由被用到时才导入。M1 只认同一个发行包（`cyberstudio`）里的提供方；第三方的命令行与面板扩展归 G07c。未受信任的第三方入口不自动导入、不执行【已对齐】：`provider list`、`doctor` 与 `onboard` 对发行包不是 `cyberstudio` 的提供方只列元数据（名字、包、版本）；只有平台身份显式执行 `provider setup <名字>` 才导入，导入之前先核对身份。现状是列出提供方就会导入它（`providers.py` 的 `describe` 会调 `load`）。
     - `cli.py` 删掉 `:777-925` 与 `:1179-1207`，为每个扩展加一个子命令，参数原样转给扩展，`cyber sim2sim …` 的写法不变；`ctx` 只给服务对象与输出函数。
     - `server.py` 删掉 `:1621-1649`、`:2150-2155` 与 `:105` 里的 Sim2Sim 部分，新增 `/api/ext`（列出扩展）、`/api/ext/<名字>/…`（转给扩展的只读接口）与 `/ext/<名字>/<文件>`（静态文件）；`sim2sim.js` 与它的样式挪到 `src/sim2sim/web/`，`app.js`、`lab.js` 按 `/api/ext` 生成导航与页面。外部脚本调 `/api/sim2sim*` 的要改路径。
     - `service.py:548` 的预算列表改为列 `target:` 与 `budget:` 两种前缀（Sim2Sim 的账本已经是 `budget:s2s:…`，不用迁移）。
     - 另一种做法是另起一个 `cyber-sim2sim` 命令、不加任何机制：要改文档、研究区说明与技能里约 90 处命令写法，面板也失去这个入口，所以不采用。
  2. 单指挪成内容：
     - 用 `git mv` 把上面列的演示内容原样移到同一发行包里的新包 `src/singlefinger/`，连同面板常量与 `fixtures`、`demo` 两个命令（经内容的登记表挂到命令行，写法不变）。新入口组 `cyberstudio.bundled`（`singlefinger = "singlefinger.content:register"`），M1 只认本发行包。【已对齐】
     - 核心新增 `src/cyberstudio/content.py`：可以重复调用的 `ensure_loaded()`，以及模板、内置实现、初始化步骤、命令行子命令、面板常量与 SDK 名字几张登记表。清单的构造函数挪到 `ops/manifest.py`，避免循环导入；`ops/__init__` 末尾加载内容，后台 worker 走同一条路（`runner.py:438`）。
     - 核心改为读内容的声明：孪生模板加隐藏参数的抽样、默认初始姿态、关节范围、运动学与渲染；`targets.episode_hidden` 由内容给出回合函数；`seed.init` 调用内容的初始化步骤，隐藏参数的种子写死成现在算出的值（`init 种子 × 100 + 原来的序号`，按目标逐个列出），不再依赖列表的顺序；服务层的模板与审计目标默认值改由目标与候选推出；`sdk` 从登记表取名字，`sdk.pipelines` 照旧能用；“不能包装平台实现”的规则扩到内容包（`registry.py:100-103`，`test_hardening.py:50`）。
     - 算法标识与命名空间不改（`registry.py:33`、`:106`，`ops/sysid.py:441`、`:457`，`server.py:1838` 都按标识识别）；挪动改了实现文件的内容，按 M1-2 的规则，涉及的内置实现各升一次补丁版本，RS-2 金标准证明结果不变。核心构建与实现内容的归属改为按新的包划分；缓存失效一次。
     - 为了 RS-2 不变，挪动时逐字保留：数值代码与随机数的消耗顺序（`targets.py:65-87`）、节点标识、探测库的种子（`physics/probes.py:132-154`）、T0 的规格、种子与阈值、名义孪生的内容、模板参数的顺序与范围。
- “卸掉 Sim2Sim”的操作定义：`import sim2sim` 抛 `ModuleNotFoundError`，入口组里也没有它。真正拆成单独的发行包会牵动 `src/sim2sim/paths.py:22-25` 与上游说明里的相对路径，留给 G36、G07c。
- 数据迁移：第 1 部分没有；第 2 部分不改表，只让核心构建变一次（由平台身份登记，M1-2）。
- 测试：
  - 新建 `tests/unit/test_decoupling.py`：
    - 用语法树扫描 `src/cyberstudio/**/*.py`，不许导入 `sim2sim` 或 `singlefinger`；`src/cyberstudio/web` 里不许出现 sim2sim。
    - 在子进程里装上导入拦截（`sys.meta_path`，同时过滤入口点），跑 `cyber --help`、`init`、`doctor`、`provider list` 与 `run fixtures/specs/pipeline_b_fixture.json`；起 `make_server(port=0)`，取 `/`、`/api/overview` 与 `/api/ext`，`/api/sim2sim` 返回 404。
    - 再把 `singlefinger` 也挡住，跑最小的一组（`--help`、`init`、`doctor`、面板总览），确认没有任何内容时核心也能启动。
    - 造一个第三方发行包的元数据，它的入口模块一导入就写一个标记文件：`provider list`、`doctor`、`onboard` 之后标记文件不存在；平台身份显式 `provider setup` 之后才存在。
  - `tests/conftest.py` 读 `CYBER_TEST_BLOCK`（例如 `sim2sim`），装上拦截并跳过 `tests/sim2sim`；`CYBER_TEST_BLOCK=sim2sim pytest tests/unit tests/acceptance` 作为解耦的回归。
  - 挪动的测试：`test_install.py` 里关于 Sim2Sim 的断言移到 `tests/sim2sim/test_packaging.py`；新增 `tests/sim2sim/test_cli_ext.py` 与 `test_panel_ext.py`；单指的纯单元测试（`test_core.py:97`、`:116`、`:141`、`:162`，`test_inspect.py:19`，`test_hardening.py:116`、`:133`）移到 `tests/singlefinger/`；`test_physics.py:25` 与 `test_scenarios.py:42` 改名，去掉 sim2sim 字样（它们测的是单指辨识）。
  - RS-2 的前后比较见 M1-10。
- 依赖：第 1 部分不依赖别的。第 2 部分在 RS-2 的金标准生成之后（M1-10），并排在 M1-2 的登记规则合入之后（都改 `ops/__init__.py` 与 `registry.py`）。
- 验收：卸掉 Sim2Sim 之后，核心的命令行、面板与测试都正常；没有任何内容时核心也能启动；RS-2 的结果与挪动之前逐位一致；有测试。
- 不做：第三方的命令行与面板扩展、提供方的完整清单与版本、多个来源的安装与更新（G07c）；提供方的信任边界（G07b，M2）；把 Sim2Sim 拆成单独的发行包。
- 评审记下的 G07b 前置修复项【已对齐】，M2 接入新的第三方实现之前解决，M1 不扩大范围：第一方只按发行包的名字认，自称 `cyberstudio` 的包就会被自动导入；`provider setup` 一旦执行，就把平台身份的服务对象整个交给提供方的代码。
- 风险：改了入口点之后要重装（`.venv/bin/pip install -e .`），否则内置实现为空，`cyber doctor` 检查到内置内容没有加载时提示重装；可能出现循环导入，或者 worker、MCP 进程没有加载内容，测试要覆盖命令行、worker 与 MCP 三种进程。

### M1-7 最小研究状态（G17）

- 目标：宿主里的代理经命令行与 MCP 建一个研究项目，之后的运行、实验、对照与研究记忆挂在它下面，能按项目列出；可以修改，历史不覆盖。
- 设计约束：纲领 3.2 节 Task Template 与 Objective Spec 的含义待负责人确认（目标架构第 4 节，路线图第 8 节）。研究项目只记目标、假设与关联，不建 Objective Spec，也不关联任务协议，不预设那个结论。研究项目是过程记录，不是资产，不进资产登记（目标架构第 4 节）。
- 现状：
  - 没有研究项目或研究目标的对象。实验规格里的假设只是一个字符串（`schemas/core.py:294`）；研究记忆里 kind=hypothesis 的条目带预先登记的主张，结论的门槛在 `set_status` 里（`memory.py:28-46`、`:125-173`）。
  - 现有两种保留历史的写法：当前行加追加日志（研究记忆，`store/__init__.py:70-73`、`:691-699`），以及每个版本一行（任务协议，`:78-79`）。
  - 运行表只有 principal、role 与 session 三个身份列（`store/__init__.py:43-48`，写入在 `runner.py:50-55`）。
  - 写操作先 `check(store, principal, 动作)`（`service.py:552`）；MCP 工具用 `@tool(name, desc, effect)` 定义（`agent/tools.py:60-65`），测试限定工具不超过 16 个，现在 15 个（`tests/unit/test_agent_runtime.py:77`）。
- 改动：
  - 新建 `src/cyberstudio/projects.py`，三张只追加的表（迁移步骤）：
    - `research_projects(project_id, created_at, created_by, session)`。
    - `research_project_revisions(project_id, revision, doc_json, doc_sha, reason, by, session, at)`，主键是项目与修订号，修订号最大的一行是当前内容。
    - `research_links(id, project_id, ref_kind, ref_id, op, reason, project_revision, by, session, at)`：`ref_kind` 取 run、experiment、comparison、memory；`op` 取 link 或 unlink，取消关联也是追加一行。
  - 项目内容 `ResearchProject.v1`：title、goal（文字）、notes。假设与结论不另起一套：假设是挂在项目下、kind=hypothesis 的研究记忆条目（带预先登记的主张），结论是这些条目的状态。【已对齐】
  - 项目始终可选，支持跨会话接着研究，不把项目归属写进运行规格【已对齐】。
  - 关联用关联表，不在运行表加列，也不写进运行规格：一个基线运行可以属于两个项目；可以事后补挂；不动现有的表，也不影响缓存键与对照（`graph.py:75-87`，`experiments.py:114-132`）。
  - 服务层：
    - 新增 `create_project(title, goal, notes="")`、`revise_project(pid, *, base_revision, reason, …)`（缺理由，或者 `base_revision` 不是最新，就拒绝，防止两个会话互相覆盖）、`link_project(pid, ref_kind, ref_id, *, reason="", unlink=False)`、`project(pid)`、`projects()`。
    - `run`、`experiment`、`compare`、`memory_add`（`service.py:357`、`:594`、`:603`、`:610`）加可选参数 `project_id`：先核对项目存在，提交成功之后写关联。`runs`、`memory`（`:411`、`:619`）加按项目过滤。
    - 新的权限项 `project.create`、`project.revise`、`project.link`，给 researcher、platform 与 owner。不按会话限制谁能改：同一宿主的会话现在分不开，而且研究要能换宿主接着做。按项目授权以后归 G29。
  - 命令行：新增 `cyber project create|revise|link|show|list`；`run`、`experiment run`、`compare`、`memory add`、`runs`、`memory list` 加 `--project`。
  - MCP：新增 `project_describe`（只读；不给编号时列出全部）与 `project_update`（写；操作分 create、revise、link），工具的上限从 16 改为 17，同步改 `docs/AGENT.md` 里“15 个工具”的说法；`run_submit`、`compare_runs`、`memory_add`、`run_list`、`memory_search` 加 `project_id` 参数。【已对齐】上限 17 是测试里的提醒线，不是永久的架构约束；原则是一个工具对应一项稳定的领域操作，不随算法数量增长。
    - 理由：研究状态是目标架构里的一项领域操作，不随算法数量增长，符合上限的本意；合成一个工具可以不改上限，但只读的操作也会被标成写，宿主每次都要人批准。M2 的工具对齐会整体再看一遍。
  - 导出的结构定义：`ResearchProject.v1` 放进单独的记录类结构（例如 `RECORD_SCHEMAS`），由 `cyber schema export` 一并写出，不混进适配器输出要校验的协议类型（`schemas/__init__.py:19-37`，`ops/external.py:27`）。
  - 实现时补充（T15）【待确认（施工会话提出）】：
    - 运行与实验在登记好、开始执行之前就挂上，执行中途出事也不漏；被拒的不挂，幂等键重复的挂上原来那个。带着项目编号做事要先有往里挂的权限，
      所以 auditor 带项目提交会直接被拒。
    - 挂上一个实验，它展开的运行都算在项目里，不逐个记；这样算进来的运行不能单独取消。取消关联要写理由。
    - 内容有长度上限（标题 120、目标 1000、备注 3000 字）：整份会交给接着做的会话，大段的材料写进研究记忆或文件。
      `project_describe` 每一类给总数与最要紧的几条，装不下就少列几条，不截成半截。
  - 研究记忆在同一个用户的多个代理、多个会话之间共享【已对齐，第四轮评审】：哪个会话都能改假设的状态、补链接，谁改的留在条目的历史里，
    证据的门槛不变。代理在 MCP 里用 `memory_update` 下结论。
- 数据迁移：只新增表，旧的运行不挂项目（项目是可选的），不回填。
- 测试：
  - 新建 `tests/unit/test_projects.py`：缺理由与版本过期的修改被拒，旧修订仍可读；带 `project_id` 的运行、实验、对照与研究记忆都挂上，项目不存在时不建运行；取消关联留痕；viewer 被拒并记进访问日志；命令行从建项目到按项目列出走一遍。
  - `tests/unit/test_mcp.py`：经网关建项目、`run_submit` 挂上、`run_list` 按项目列出；在起子进程的完整协议测试里再调一次。
  - `tests/unit/test_agent_runtime.py:77` 的上限改为 17。
- 依赖：M1-0；权限项要在 M1-5 的权限表里登记。
- 验收：经命令行与 MCP 各建一个研究项目，运行、对照与研究记忆挂在它下面，能按项目列出；修改留下修订，旧修订可读；有测试。
- 不做：状态机、计划、预算与评测要求；面板上的项目视图（随 M3 的组织视图 G27）；按项目的权限；Objective Spec 与任务协议的关联。

### M1-8 组织观测记录与写入接口（G22a）

- 目标：一套与宿主无关的观测记录，能由一个测试用的写入方写入，按会话、代理实例与父子链查询；拿不到的维度记为未知。M3 里 MCP 网关（G23a）与两家宿主的观测钩子（G24a）都写进这个接口。
- 现状：
  - 没有观测记录。MCP 网关的会话名依次取 `--session`、`CYBER_SESSION` 与默认的 `mcp`，`cyber mcp config` 生成的启动命令把它写成宿主名（`cli.py:233`，`agent/mcp_server.py:205-217`），身份记成 `researcher@<会话>`，同一宿主的会话分不开。
  - 目标架构定的六个观测维度（第 9 节）：宿主、宿主会话、代理类型、代理实例、父代理实例、调用标识；附录 C.5 实测：Codex 命令行从调用的元数据拿到会话、线程与父线程；Claude Code 桌面应用从调用标识与钩子拼出代理实例与父子关系。
- 改动：
  - 新建包 `src/cyberstudio/org/`，模块 `observations.py`，一张表 `org_observations`（迁移步骤）：
    - 基本列：obs_id、recorded_at、observed_at、writer（写入者的身份）、trust（platform 或 observed）、kind、outcome、tool、run_id、payload_json、dedupe_key（唯一，钩子重发只记一次，写法同事件表，`store/__init__.py:155-160`）。
    - kind 取 `session.started`、`session.ended`、`agent.started`、`agent.stopped`、`agent.spawned`、`call.started`、`call.finished`；outcome 取 ok、error、timeout、cancelled、unknown。
    - 六个维度各一列值、一列状态：host（另记 host_client 与 host_version）、host_session、agent_type、agent_instance、parent_instance、call_id。状态取 known（有值）、absent（确知没有，例如主代理没有父级）、unknown（拿不到）；缺省是 unknown，不推测。
    - payload 只放标识、类型与摘要，不放提示词与工具的输入（目标架构第 9 节）。
  - 写入：内部函数 `record(store, principal, obs, trust)`；服务方法 `Cyber.observe(obs 或列表)`，权限项 `org.observe`（researcher、platform、owner），外部写入一律记为 trust=observed；trust=platform 只留给网关进程内的路径（M3）。命令行 `cyber org observe -` 从标准输入读 JSONL，给 M3 的钩子用。不开 MCP 工具：模型看得见就能伪造观测，也占工具的名额。观测只用于记录与显示，不用于授权【已对齐】：宿主自报的身份不作依据。
  - 查询：`observations(host, host_session, agent_instance, call_id, run_id)`；`org_agents(host, host_session)`；`agent_chain(host, host_session, agent_instance)` 沿父级向上找，返回链条、是否完整，以及停在哪里（root、unknown 或 conflict；遇到多个父级时如实返回，不替用户挑）。命令行 `cyber org list|agents|chain`。
  - 约定：主代理的代理实例就是宿主会话本身（absent 的父级）。附录 C.5 里 Codex 一级子代理的父线程等于会话标识，Claude Code 的主代理没有代理标识；M3 的两家适配都按这个约定写。
  - 测试用的写入方：`tests/unit/org_writers.py`，按脚本写三种序列：Codex 那样每次调用带元数据的、Claude Code 那样调用标识加钩子拼接的、不认识的宿主（维度大多未知）。
  - 与运行记录的关联：观测带 run_id 与 call_id，运行表不改；委派与运行的关联归 G22b（M3）。
  - 实现时补充（T16）【待确认（施工会话提出）】：
    - 一批里有一条不合格，整批拒绝，说清第几条、哪个字段，不回显内容。trust、writer、编号与入库时间由平台记，写了就拒绝。
    - 去重键按来源分开唯一：全局唯一的话，外部先占一个键，就能顶掉平台自己写的那一条。
    - 父级链停在 root，要有观测明确说过“没有父级”；代理编号等于会话编号，不据此推断它是主代理。
    - 空串与写成 unknown 之类的状态词不算值，拒绝（Claude Code 的钩子会给出空的 agent_type，M3 的适配要注意）。
      outcome 只有结束类的观测才有。`agent.spawned` 说的是新生的那个代理。
    - 命令行写一次约 0.4 秒，M3 的钩子要是每次调用都同步写，会慢这么多。有终端的代理仍能用命令行伪造观测；能保证的是它只记成
      observed，不影响权限。
- 数据迁移：只新增表；旧的运行里以宿主名记的会话不推成宿主会话，一律记为未知。
- 测试：新建 `tests/unit/test_org_observations.py`：三种写入方各写一遍；按会话、按代理实例、按父子链查询，链条的三种停法都有；未知与“没有”不混；去重；拒绝提示词、工具输入这类字段与超长的内容；按 run_id 查得到；viewer 不能写；`cyber org observe -` 能写入。
- 依赖：M1-0；权限项要在 M1-5 的权限表里登记。
- 验收：G22a 的验收：测试用的写入方写入，按会话、代理实例与父子链查到，拿不到的维度记为未知；有测试。
- 不做：委派与回报的记录（G22b）；网关与钩子的适配（G23a、G24a）；面板上的组织视图（G27）；MCP 的观测工具。
- 留给 M3 的挂接点：`agent/mcp_server.py:139-142` 的 `call(ctx, params)` 是唯一拿得到调用元数据（`_meta`）与客户端信息的地方，现在只把工具名与参数传下去；`Gateway.call`（`:76-94`）与协议无关、能直接测，已经拿得到 `run_submit` 返回的运行编号。

### M1-9 SDK 的测试与忽略规则（G37、G36 的一部分）

- SDK 的测试：
  - 现状：`sdk.py` 公开 `connect`、`probe`、`pipelines`、`Cyber`、`RunSpec`、`ExperimentSpec`、`ProbeSpec`、`standard_probe_library` 与 `holdout_probe_set`（`sdk.py:22-34`），在进程内调服务层，不走网络；没有任何测试。
  - 新建 `tests/unit/test_sdk.py`，复用 `env` 夹具（`tests/conftest.py:21-33` 设好 `CYBER_HOME`、`CYBER_VAULT`，并 `init(seed=7)`）：公开的名字不变；身份取自环境变量，严格令牌模式生效；`probe()` 的结果通过结构校验；研究者探测 `hidden/fixture-h1` 扣一次预算，观测能读；跑两次 `fixture_b` 之后对照有效，`memory_add` 能关联运行；登记 builtin、追加预算与读封存产物都被拒；各个管线构造函数的产物都通过结构校验。
  - 这组测试先于 M1-5、M1-6 合入：那两个工作包会改令牌的处理与 SDK 的重新导出，测试能接住意外的回归；有意改变的行为随那两个工作包一起改测试。
- 忽略规则：
  - 现状：工作树里的 `third_party/dex_supermimic/checkout` 与 `weights` 是指向主检出的符号链接；`.gitignore:25-26` 带尾斜杠，只匹配目录，所以只看 `.gitignore` 时这两个链接会被列为未跟踪。本机看不出问题，是因为共享的 `.git/info/exclude` 写了不带斜杠的版本，而这个文件不随克隆走。拉取脚本建的是真目录（`src/sim2sim/upstream/fetch_dex_supermimic.sh:23-25`），这时现有的规则有效。`var/`、`vault/`、`.venv/` 有同样的问题（`.gitignore:2-3`、`:6`）。
  - 会被误提交的是链接本身（内容是本机的绝对路径），不是链接后面的源码与权重；这一点按 git 的行为推断，没核对。路线图里原来写“可能误提交上游的源码与权重”，不准确，已改正。
  - 改动：去掉这五条规则的尾斜杠。
  - 测试：新建 `tests/unit/test_repo_hygiene.py`：在临时目录 `git init`，拷入 `.gitignore`，各建一个符号链接与一个真目录；把 `HOME`、`XDG_CONFIG_HOME` 指向临时目录，设 `GIT_CONFIG_NOSYSTEM=1`，跑 `git status --porcelain --ignored -uall`，断言两者都被忽略、`SOURCE.json` 没有被忽略；再断言已跟踪的符号链接都指向仓库内部。
- 依赖：无。
- 验收：SDK 有测试；干净的克隆里，符号链接与真目录都被忽略。

### M1-11 测试基础设施：假远程主机【已对齐】

- 目标：测试不连真实主机，也能走 ssh 的路径跑远程作业，并能注入故障。T10 与 T12 都要用它，所以单独做、先做。
- 现状：测试里的“远程”只有 localhost（`tests/unit/test_jobs.py:51-61`），不经过 ssh，也没法注入故障；运行器自己的故障注入会被 `spawn_worker` 去掉（`runner.py:98-103`、`:451`）。
- 改动：新建 `tests/fake_remote.py`，提供夹具 `fake_remote`：
  - 临时目录的 `bin/` 排在 PATH 最前，里面放一个 `ssh` 脚本（跳过选项与主机名；`bash -s` 用 `env -i` 造一个登录环境，里面有 `SSH_CONNECTION`、`SSH_AUTH_SOCK` 与一个虚构的令牌；其他命令用 `sh -c` 执行，给 rsync 用），再放一个 `setsid` 垫片（macOS 没有 setsid）。
  - 故障用三种标记文件注入：全部失败（返回 255）；脚本里含某个字样时失败（例如查询状态、发停止信号）；启动作业之后杀掉父进程。被杀的进程要 `waitpid`，否则僵尸进程会被当成还活着。
- 测试：新建 `tests/unit/test_fake_remote.py`：经它跑一个远程作业到结束，结果能取回；登录环境里看得到那几个变量；三种故障各自生效，清掉标记文件后恢复正常。
- 依赖：无。
- 验收：上面的测试通过；现有的 `test_jobs.py` 照常通过。
- 不做：真实 ssh 的测试；多台主机。

### M1-10 回归基准：RS-1 与 RS-2

- 目标：M1 里改动正式算法执行路径的合入（见第 2 节），以及 M1 交付时，RS-1 与 RS-2 的回归有可执行的步骤与预先写定的判定标准【已对齐】。
- RS-1 的现状：
  - 命令都用上游环境的解释器（`third_party/dex_supermimic/checkout/.venv/bin/python`，加 `PYTHONPATH=src`），在本机 CPU 上跑，不需要 GPU。导出：`-m sim2sim.experiments onnx --out <目录>`（`src/sim2sim/experiments/__main__.py:1276-1279`，约 4 秒）。评测：`baseline-verify --id wuji-reorient-v1`（`:1126-1161`），或 `deploy … --baseline wuji-reorient-v1`（`:1288-1306`）；64 回合约 11–15 秒（8 个进程），经运行器约 19 秒（`docs/STATUS.md:318`）。
  - 基线文件记了上游提交、权重与锁文件的摘要，编译模型与环境画像的摘要、MuJoCo 3.11.0，ONNX 与 numpy 参数的摘要，协议（64 回合、目标序列的摘要），汇总，逐回合的四项（目标数、结束原因、步数、整条 qpos 的摘要），以及结果的总摘要（`src/sim2sim/baselines/wuji-reorient-v1.json:10-86`、`:530`）。没记 Python、numpy、onnxruntime 的版本，也没记操作系统与 CPU。
  - `baseline-verify` 先核对摘要，再逐回合比四项，不一致时退出码 3（`src/sim2sim/baseline.py:82-111`，`__main__.py:1159-1160`）。`--baseline` 与经平台的评测只报告一致的回合数，不判失败（`__main__.py:441-452`，`src/sim2sim/adapters/cyber_ops.py:170-172`）。测试只评 6 回合与 4 回合，缺上游环境、产物包或权重时跳过（`tests/sim2sim/test_platform_capability.py:21-27`、`:92-97`、`:187-208`）。
  - 已有的实测：64 个回合全部一致，ONNX 逐字节相同（`docs/STATUS.md:109`，`docs/SIM2SIM_LAB.md:195`）。参考结果出自 macOS arm64、Python 3.13.5；Linux 没有验证过。
  - 平台运行记下的环境锁是平台自己的解释器（MuJoCo 4.1.0），不是执行环境的（`config.py:127-139`）；M1-2 接上执行环境的摘要之后才如实。
- RS-1 在固定执行环境下的回归（零容差）。先确认基线稳定【已对齐】：在固定环境里完整重复三次导出与评测，ONNX 的摘要、64 个回合与结果的总摘要每次都与基线一致。之后每次回归：
  0. 环境指纹：上游提交与锁文件、Python、numpy、onnxruntime、torch、onnx 与 MuJoCo 的版本、操作系统与 CPU 架构、线程设置（ONNX Runtime 与 OMP 都是 1）。基线按标识不可变，指纹另存一份 `tests/regression/rs1_env.json`（只给回归用，不进安装包；也不放在 `src/sim2sim/baselines/`，那里的 JSON 都会被当成基线读），在现在的参考机器上生成。指纹有任何一项不同，改用下面的等价标准。
  1. 导出：ONNX 的摘要必须是 `9220bd19…`（基线文件第 25 行）。
  2. `deploy … --onnx-bundle <新导出> --baseline wuji-reorient-v1`：64 个回合全部一致。
  3. `baseline-verify --id wuji-reorient-v1`：退出码 0，64 个回合一致，结果的总摘要是 `12b62872…`（基线文件第 530 行）。
  4. 经平台：`cyber sim2sim export-eval <权重>`（M1-6 之后由 Sim2Sim 内容提供，写法不变），满足第 1、2 步的条件。
  - 新增 `scripts/rs1_regress.py`：按上面的步骤执行并写回归记录（`--repeat 3` 重复三遍，`--platform` 另外经平台的登记、运行器与正式评测跑一遍，用临时的实验库）；缺上游环境、权重或产物包时报错退出，不当作通过；产物包只写临时目录，不写数据根目录。执行环境和指纹不同、结果又不一致时，报告“不作结论”（退出码 4）。
- RS-1 在执行环境变化时的数值等价标准：分 E0 到 E4 五层，全部满足才算等价【已对齐】。下面的数值由 T03 校准过（2026-12-10，见后面的“校准”）：
  - E0 输入：新评测实际用的编译模型、环境画像、策略与目标序列的摘要与基线相同（评测开跑时现算，记进产物包）；条件是名义的（无扰动、无延迟、基线控制器、步数上限不变）；64 个回合齐全、编号不重复，初态与轨迹里的目标序列和基线逐回合相同。策略要用基线的那份 ONNX：新环境重新导出的摘要不同，E0 就不过。也就是说，这套标准只管同一份策略换环境执行；跨环境重新导出的模型等不等价，另行验证【已对齐】。
  - E1 策略输出：在 S04 Source 产物包的全部观测（132,409 帧）上，新环境的 ONNX 输出与固定环境里冻结的参考输出相比，最大绝对误差不超过 1e-5，99.9% 分位不超过 2e-6。依据：同一份 ONNX 换线程数、关图优化，最大差 6.0e-8；换成 numpy 推理，最大差 2.8e-6、99.9% 分位 1.0e-6；输出范围是 [−1, 1]。
  - E2 运动学：S03 逐项重算的最大差不超过 2e-6（重测 6.02e-7，16 个回合）。
  - E3 前段轨迹：前 30 个控制步里，逐回合取 20 个手指关节与参考产物包的最大差。64 个回合的中位数不超过 1e-5 rad，超过 1e-2 rad 的回合不超过 4 个。依据：零改动时，中位数最大 1.1e-6 rad，超过 1e-2 rad 的回合最多 2 个；扰动时，中位数最小 3.9e-2 rad，超过 1e-2 rad 的回合至少 62 个。原来的候选“前 20 步不超过 1e-6、前 30 步最大不超过 1e-3”作废：物理积分的舍入差就会超过它们（前 20 步到 4.8e-4；个别回合因为接触的时刻错开，到 4.1e-2）。
  - E4 结果分布（64 回合，与基线逐回合配对）：没有失稳或截断的回合；平均目标数之差的绝对值不超过 2.5，掉落率之差不超过 0.17，每分钟目标数之差不超过 2.0；首目标成功不少于 58 个回合，并且逐回合一致的不少于 58 个。依据：零改动时，目标数差 −1.5 到 +0.3、掉落率差 −0.13 到 +0.03、每分钟目标数差 −0.7 到 +0.4，首目标成功不少于 61 个。只靠 E4 认不出摩擦 ×0.92、质量 ×0.85 这类小改动（64 回合只能检出约 3 个目标以上的分布变化），主要靠 E3。95% 区间只报告，不作判据。
  - 校准（T03，2026-12-10）【已对齐】：`scripts/rs1_equiv.py calibrate`，记录在 `docs/regression/m1-t03-rs1-calibration.json`。
    - 零改动 13 次，要求五层全过：推理后端（ONNX Runtime 换线程数、关图优化，numpy）、进程数，以及用微小噪声模拟浮点误差（策略输出 ±3e-6，状态相对 1e-12、1e-10，各三个种子）。
    - 扰动 11 种，要求每一种至少一层不过，幅度与得出候选值时不同：摩擦 ×0.92、×1.1，质量 ×0.85、×1.15，Kp ×0.9、×1.1，Kd ×1.2，平滑系数 0.33，动作幅度 0.53，执行或观测延迟一步。
    - 结果：全部符合预期；E3 的判据因此改过（见上）。之后只能收紧。
    - 只在这台 Mac 上模拟过，没有在另一台机器上跑过（换 Linux 主机要占用共用主机，先征得同意），所以仍不宣称跨环境等价已经验证过，也不阻塞固定环境的回归。
  - 换环境时：在固定环境里用 `rs1_equiv.py freeze` 导出 E1 的参考输出（衍生自许可未定的权重，P-21，不进版本库；摘要记在校准记录里），在新环境里跑评测，再在同一个环境里用 `rs1_equiv.py judge` 判定。E3 的参考是基线的评测产物包。
  - 判定只有三种结果【已对齐】：五层都判了、都过，才说“等价”（退出码 0）；有一层不过，是“不等价”（1）；缺 E1 的参考、参考不是冻结的那一份、回合不齐、产物包没有记录实际用到的文件、不在跑评测的环境里，都是“没判完，不作结论”（4）。反例在 `tests/sim2sim/test_rs1_equiv.py`。
- RS-2 的现状：
  - 复现：`cyber run fixtures/specs/pipeline_b_finger.json`（就是 `pipelines.py:41-86` 的默认管线）与 `cyber demo physics|e15`；测试只断言改善大于 0.5、残差尺度小于 3（`tests/acceptance/test_physics.py:25-49`）。全部在 CPU 上跑，不需要外部权重；管线 B 约 35 秒，E15 每次 4–15 秒。
  - 没有固定种子的金标准数值。`docs/STATUS.md` 里的数字（留出 RMSE 从 0.0483 或 0.0589 降到 0.0030）出自隐藏参数随机、不公开的实验库（`targets.py:111`）。
  - 同一个实验库里重跑不会逐位复现：隐藏目标的噪声种子带一个库内递增的计数（`targets.py:192-197`、`:229`、`:252`），探测节点也不进缓存。新建的库、同样的 init 种子与运行顺序、同样的环境锁，逐位一致（T03 实测：三个新进程、三个新的实验库）。报告的摘要含产物编号与时间，本来就会变（`ops/sysid.py:296`、`:374`、`:416-419`）。
- RS-2 的回归（同一环境里逐位比较）：
  - 新增 `scripts/rs2_fingerprint.py`：新建一个临时实验库，`init(seed=7)`，按固定顺序跑管线 B、留出设置与 E15（种子 0–2、预算 3）。输出 T0 的摘要、名义孪生的编号、各节点的指标、观测集、探测集与残差的内容摘要、拟合报告的参数、标准差与评估次数、孪生候选的参数、留出报告的两组 RMSE、改善与是否接受、评测逐回合的结果、误差与滞后、E15 选中的探测，以及环境锁。不比产物编号，也不比那三类报告的摘要。
  - 在 M1-6 第 2 部分之前生成金标准 `tests/regression/rs2_golden.json`；生成之后，在新建的实验库里至少再跑两次逐位核对，一致才入库，不能只凭代码推断【已对齐】。`tests/regression/test_rs2_golden.py` 在环境锁相同时逐位比较（浮点用 `==`）；环境锁不同时明确失败、说明原因，不静默跳过。
  - 这组测试加 pytest 标记 `regression`，默认的全量测试不跑（`pyproject.toml` 的 `addopts` 加 `-m "not regression"`），里程碑回归时用 `pytest -m regression` 显式跑；`AGENTS.md` 的测试说明加一行。正式算法执行路径的改动（第 2 节列出的工作包）与 M1 的最终交付，必须显式跑【已对齐】。
  - 执行环境变化时 RS-2 的等价标准还没有校准，M1 不定；要用时先写定再跑。
- 回归记录：每次里程碑回归留一份机器可读的记录，`docs/regression/<里程碑>-rs1.json` 与 `-rs2.json`：提交、环境指纹、命令、产物包编号、ONNX 与结果的摘要、E0–E4 的数值与结论（用到时）、日期。产物包用 `cyber sim2sim import` 入库，`docs/STATUS.md` 记运行编号。
- 能自动化的与只能手动的：RS-2 全自动，只用 CPU。RS-1 固定环境的部分能自动跑，但只能在有上游环境（数 GB）、权重（116 MB）与三个产物包（236 MB）的机器上；测试被跳过不算通过。执行环境变化时的等价判定按上面的标准手动执行。
- 风险：onnxruntime 不在上游的锁文件里，悄悄升级会让逐位比较失败而查不出原因，所以指纹里要记下它；E1、E3 的参考数据衍生自许可未定的权重（P-21）；只在 macOS arm64 上验证过。

### E-1 RS-3 的真实实现调研（生态，与 M1 并行）【已对齐】

- 内容：手部姿态估计与运动重定向两项能力，各找至少两个来源不同的真实实现，记下来源、许可、数据与权重能不能拿到、能不能在本机或共用 GPU 主机上跑、输入输出的约定与差异。
- 交付：`docs/RS3_SURVEY.md`，只是调研记录，不写代码进核心，不预先选定；M2 开始时据此选定能力与两个实现（路线图第 5.2 节）。
- 约束：调研阶段只读公开的说明、论文与许可，不下载权重与数据；要试跑的，先征得用户同意，并核对许可；用共用 GPU 主机之前看占用，只用空闲的卡（P-22、P-27）。


## 4. 数据迁移汇总

建议的顺序（编号在合入时按顺序分配）：

| 编号 | 来自 | 内容 | `compat` | 说明 |
|---|---|---|---|---|
| 2 | M1-0（T01，已合入） | 迁移历史表 `schema_migrations`，`meta.schema_compat` | 1 | 第 1 版就是原来的建表语句 |
| 3 | M1-2（T08，已合入） | 资产表 `assets`；旧算法表的行迁入，旧表改名 `algorithms_v1` 保留到 M2 结束，原名换成只读视图；扫描运行锁，记下 `registry.legacy_conflict` | 3 | 只搬家，内容与摘要不变 |
| 4 | M1-2（T09，已合入） | 核心构建表 `core_builds`；进程内实现的行改成按自己的内容算摘要，原来的摘要留在 `legacy_json` | 4 | 进程内实现的缓存失效一次 |
| 5 | M1-8（T16，已合入） | 观测记录表 `org_observations` | 3 | 只新增 |
| 6 | M1-7（T15，已合入） | 研究项目的三张表 | 3 | 只新增 |
| 7 | M1-4（T10，已合入） | 执行环境登记 v1 → v2，清掉密钥的值；收尾：home 与库文件的权限，`command.sh` 里的密钥换成占位 | 7 | 唯一丢弃数据的一步，丢的是不该存的密钥值 |

- 不是迁移、要手动执行的：历史报告补血缘（M1-1，`cyber --as platform lineage-backfill`，默认只演练）；M1-6 第 2 部分之后，平台身份登记一次新的核心构建与升过版本的内置实现（`cyber --as platform init`）。
- 其他工作树与手工备份里的旧库，要用新代码时各自执行一次 `cyber store migrate`；不再用的，是否删由用户决定【已对齐】。
- 先演练再执行【已对齐】：每个新步骤都先在真实实验库的一份副本上演练。正式实验库在 M1 期间不迁移，什么时候迁由用户决定。

旧程序（例如其他工作树里的）打开第 3 版的库，T08 用仓库历史里真正的旧程序实测过（`tests/unit/test_asset_migration.py`；另在正式实验库的副本上演练过）：

| 程序 | 读 | 写 |
|---|---|---|
| M1 之前（不检查版本，拦不住） | 照常：运行、产物、来源记录、算法登记、对照、研究记忆，迁移前后逐项一致（内置实现的摘要除外，第 4 步换了算法） | 登记与停用算法、`init` 会报错（写视图），不会悄悄另建一张表。内置实现：研究者被完整性检查拦下；平台身份拦不住——T14 之后，新程序 `init` 过的库里，旧程序用平台身份跑内置实现，会把旧代码的结果记成新版本。按第四轮评审的意见没有为旧程序加兼容，所以迁移之后不要再用旧程序写这个库。外部实现与研究记忆照常，外部实现的代码变了照样拦得住 |
| M1 第一批、第二批（认到第 2、3 版） | 打不开，提示换用更新的程序 | 打不开 |

第 7 步之后，M1 之前的程序起作业照常，但登记里的密钥不再到作业手里；它登记执行环境会把值明文写回库里，拦不住，新程序读到不下发、
不显示，`cyber doctor` 会提示，重新登记即可。迁移之后不要再用旧程序写这个库。

历史的追溯：运行锁与产物的来源记录都不改写。以前允许同一版本号原地换内容，历史运行用的内容和现在登记的对不上时，迁移按引用汇总记进访问日志（`registry.legacy_conflict`）：登记的是哪份、历史上用过哪几份、各有哪些运行。

## 5. 接口汇总

- 服务层：
  - 新增：`assets(asset_type)`；`create_project`、`revise_project`、`link_project`、`project`、`projects`；`observe`、`observations`、`org_agents`、`agent_chain`。
  - 改变：`run`、`experiment`、`compare`、`memory_add` 加可选的 `project_id`；`runs`、`memory` 可以按项目过滤；`memory` 的条目带证据的有效性；`invalidate` 对未知编号报错，并返回受影响的对照、实验与研究记忆；`grant` 校验数额与账本；`set_runtime_env` 加 `pass_env`、`secret_env` 与登记校验，返回的登记不含密钥的值。
- 命令行：新增 `cyber store status|migrate`、`cyber secret grant`、`cyber project …`、`cyber org observe|list|agents|chain`、`cyber store migrate --confirm-stopped`、`cyber recover --confirm-stopped`、`cyber --as platform lineage-backfill [--apply]`；`cyber runtime set` 加 `--pass-env`、`--secret-env`；`run`、`experiment run`、`compare`、`memory add`、`runs`、`memory list` 加 `--project`；`cyber sim2sim …` 改由内容提供，写法不变；`cyber doctor` 多查库的版本、待执行的迁移、需要补的密钥与内置内容是否加载。
- MCP：新增 `project_describe`、`project_update`（工具上限 16 → 17）；`run_submit`、`compare_runs`、`memory_add`、`run_list`、`memory_search` 加 `project_id`；`memory_search` 返回证据的有效性；`run_wait` 遇到失联时指向 `recover`。
- 面板：新增 `/api/ext`、`/api/ext/<名字>/…`、`/ext/<名字>/<文件>`，去掉 `/api/sim2sim*`；对照、实验与研究线带过期状态；尝试与节点的两个新状态。
- 结构定义：RunResult 补两个字段；`Provenance.extra`；事件类型表补全；`ResearchProject.v1`；观测记录；版本号的格式收紧到 SemVer。各工作包合入之后，统一用 `cyber schema export` 重新导出 `docs/schemas/` 一次。
- 表：`schema_migrations`、`assets`、`core_builds`、`algorithms_v1`（旧表改名）、`research_projects`、`research_project_revisions`、`research_links`、`org_observations`。
- 入口组：新增 `cyberstudio.bundled`（M1 只认本发行包）；`cyberstudio.providers` 里的提供方可以带命令行与面板视图（M1 只认本发行包）。
- 新的异常：`StoreMigrationRequired`、`StoreMigrationError`、`StoreTooNew`、`StoreBusy`、`AssetConflict`、`JobUnconfirmed`、`RunBusy`、`AuthenticationError`。

## 6. 开发任务、依赖与并行

| 任务 | 内容 | 工作包 | 前置 |
|---|---|---|---|
| T01 | 迁移机制 | M1-0 | 无 |
| T02 | SDK 的测试；忽略规则 | M1-9 | 无 |
| T03 | RS-2 的金标准；RS-1 的环境指纹与 E1、E3 的参考数据；两个回归脚本 | M1-10 | 无；T14 之前完成 |
| T04 | 默认拒绝、认证报错、授予检查 | M1-5 | T02 |
| T05 | 报告的血缘与证据类型；运行时记录的校验；事件类型表 | M1-1 | T01 |
| T06 | 过期显示；研究记忆的证据有效性 | M1-1 | T05 |
| T07 | 历史报告补血缘的命令 | M1-1 | T05 |
| T08 | 资产骨架与旧表的迁移 | M1-2 | T01 |
| T09 | 登记规则、核心构建、“最新”、空摘要 | M1-2 | T08 |
| T10 | 作业环境的白名单、密钥引用、执行环境摘要、文件权限 | M1-4 | T01、T18 |
| T11 | 来源记录的适配器与执行环境摘要接进缓存键 | M1-2 | T09、T10 |
| T12 | 运行器的失联与恢复 | M1-3 | T05、T10、T18 |
| T13 | Sim2Sim 解耦 | M1-6 第 1 部分 | 无 |
| T14 | 单指挪成内容 | M1-6 第 2 部分 | T03、T09、T13 |
| T15 | 研究项目 | M1-7 | T01、T04 |
| T16 | 观测记录 | M1-8 | T01、T04 |
| T17 | M1 的回归与交付记录 | M1-10 | 全部 |
| T18 | 假远程夹具（T10、T12 共用） | M1-11 | 无 |
| E-1 | RS-3 的真实实现调研 | 生态 | 无 |

- 第一批【已对齐】：T01、T02、T03、E-1，已完成（2026-12-10，`docs/STATUS.md`）。建立迁移与回归的保护之后，再扩大并行。
- 第二批【已对齐】：T04、T05、T08、T13、T18，已完成（2026-12-10，`docs/STATUS.md`）。第三批【已对齐】：T06、T07、T09、T10、T15、T16（T15、T16 的权限项按 T04 的表登记），已完成（2026-12-10，`docs/STATUS.md`）。第四批：T11、T12、T14，与最后的 T17，已完成（2026-12-10，`docs/STATUS.md`）。
- 同一个文件上的约定：
  - `store/__init__.py`（T01、T05、T06、T08、T12）：表结构只经迁移；新的查询放进各自的新模块，这里只加小的挂钩。
  - `runner.py`（T05、T09、T11、T12）：恢复路径只由 T12 改，T05 的校验放在存储层；终结运行只走 T12 的 `_finish`。
  - `service.py`、`cli.py`（几乎每个任务）：只追加方法与子命令，不重排；T13 先删 Sim2Sim 的那一段。
  - `security.py`：T04 之后，新的操作在各自的任务里登记，T04 的语法树测试兜底。
  - `ops/jobs.py`：T10 在前，T12 在后。
  - `ops/__init__.py`、`registry.py`：T09 在前，T14 在后。
  - `schemas/core.py`：T05 先改结果、事件与来源记录，T09、T12 再加。
- 每个任务的验收，就是它所属工作包里对应的验收与测试。

## 7. M1 的端到端验收

对应路线图 M1 的验收【已对齐】：

1. 回归：RS-1 在固定执行环境下导出与评测和基线逐字节、逐回合一致；执行环境变化时按 E0–E4 判定（数值先经 T03 校准）。RS-2 的结果与金标准逐位一致，显式跑 `regression` 标记。全量测试与面板测试通过。（T17）
2. 远程作业失联的三种情况都不重复提交，状态如实记为失联或待确认，确认停止之后才释放显卡锁。（T12）
3. 作业环境按白名单构造，本机与远程一致；虚构的密钥到不了作业，在实验库里也查不到。（T10）
4. 使一个产物失效后，引用它的对照与研究记忆的结论都显示为过期。（T05、T06）
5. 卸掉 Sim2Sim 之后，核心的命令行、面板与测试都正常。（T13、T14）
6. 经命令行与 MCP 各建一个研究项目，运行挂在它下面。（T15）

另外，各工作包自己的验收也要满足：版本完整性（M1-2）、默认拒绝与认证报错（M1-5）、观测记录（M1-8）、SDK 与忽略规则（M1-9）。交付时在 `docs/STATUS.md` 记一节，回归记录放进 `docs/regression/`。

## 8. 评审结果与风险

用户定下的九项决定【已对齐】，做法写在各工作包里：

1. 研究记忆的证据有效性在读取时计算，历史结论保留不改，区分作废、有新版本与不可追溯（M1-1）。
2. 核心构建与实现自己的内容分开记：核心变了更新核心构建，算法自己的逻辑变了必须升版本；运行锁、缓存与来源记录用同一组摘要；选最新（稳定版优先）与版本先后分开（M1-2）。
3. 研究项目的假设用研究记忆的条目；项目的修订与关联保留历史，项目可选（M1-7）。
4. MCP 新增两个项目工具，上限改为 17；原则是工具对应稳定的领域操作，17 不是永久约束（M1-7）。
5. Sim2Sim 与单指经本发行包的内容入口接入；不建第三方扩展系统，未受信任的第三方入口不自动导入、不执行（M1-6）。
6. 本机的孤儿进程组，`recover` 核对身份之后停掉再续跑，核对不上就记失联；旧尝试迟到的结果不覆盖新尝试；有专门的测试（M1-3）。
7. 作业环境用白名单；`pass_env` 与 `secret_env` 分开授权；封存评测的子进程与普通作业用不同的配置；密钥不进日志、命令行、启动脚本与普通的运行记录（M1-4）。
8. RS-1 的等价标准分 E0 到 E4 五层，数值是候选，由 T03 校准；没校准完不下结论，也不阻塞固定环境的回归（M1-10）。
9. RS-2 的金标准用 `regression` 标记，默认不跑；正式算法执行路径的改动与 M1 交付时必须显式跑；入库之前先实际重复验证（M1-10）。

另外定下的【已对齐】：

- 父子运行与完整的分层预算延后，不阻塞绑定时展开的最小工作流；已有的预算约束保留。
- 迁移先在副本上演练，写明旧程序的兼容与恢复策略（M1-0、第 4 节）；不承诺擦除密钥的历史副本；未经批准不删其他工作树、备份与远程文件。
- 假远程夹具单独做（M1-11、T18）。
- 第一批是 T01、T02、T03 与 E-1，建立迁移与回归的保护之后再扩大并行；每项改动独立提交、可审查、可测试。
- 暂不对正式实验库执行迁移，不修改纲领，不合入 `main`，不提前开展 M2 到 M5 的产品功能开发。

仍待负责人确认、M1 不预设的：纲领 3.2 节 Task Template 与 Objective Spec 的含义（M1-7 只记目标、假设与关联）；证据字段的拆分（G14，不在 M1）；Dex-SuperMimic 的许可（P-21，RS-1 的参考数据只放本机）。

风险：

- M1 的改动集中在运行器、存储与登记，几个任务同时改：按第 6 节的顺序与约定合入，每次合入跑全量测试。
- 行为改变会让现有的用法报错：同版本重新登记被拒、默认拒绝、认证失败报错、环境白名单、入口点要重装、旧实验库要先迁移；提示文字要说清楚怎么办。
- 内置实现的缓存在 M1-2 的迁移与 M1-6 的挪动时各失效一次；跨越迁移的对照会多出一项清单差异。
- 共用的 GPU 主机：白名单切换之前，在 fuwuqi 上比一次新旧环境的变量名单（只比名字）；用之前看占用，只用空闲的卡，作业目录用完清理（P-22、P-27）。
- M1 不碰宿主的适配；附录 C.5 的结论只对实测的版本成立，M3 开始时再核对宿主的版本。

## 9. 评审记录

**第一轮（2026-12-10，提交 `cbe9bad`）**：评审读了全文与路线图的修订，总体认可，九项决定都同意，附加的要求写进各工作包（第 8 节）。收敛之后开始第一批任务，后面按代码差异、测试结果与参考技术栈的运行结果评审，不再逐项确认设计。

施工会话据此做的连带调整，第二轮评审都认可【已对齐】：

- 旧实验库由显式的 `cyber store migrate` 迁移，打开时不自动迁移（M1-0）：否则任何一条新代码的命令都可能误迁正式实验库。
- 旧的算法表名换成只读视图（M1-2、第 4 节）：旧代码写登记时会报错，而不是悄悄另建一张表。实测过：SQLite 里，`CREATE TABLE IF NOT EXISTS` 遇到同名视图什么也不做，写视图会报错。
- 单指内容挪动之后，内置实现各升一次补丁版本（M1-6）：挪动会改实现文件的内容。

**第二轮（2026-12-10，提交 `dc5b25b`，第一批的代码）**：评审核查了代码差异、迁移模块、回归脚本、校准记录与 RS-3 调研，第一批总体通过，开始第二批。补充的要求【已对齐】，与处理：

- 迁移：表结构真要变时，要有明确的维护窗口，核对正在运行与状态不明的作业，避免旧进程或新提交与迁移并发；第 2 版的向后兼容，不能推出后面的步骤也兼容。→ M1-0 与第 4 节，T08 已做。
- T08 要验证旧程序的实际读写与历史记录的追溯。→ 第 4 节，用仓库历史里真正的旧程序测。
- RS-1 的等价判定补四处：E0 核对新评测实际用的模型、策略、配置与目标序列；E3、E4 配对之前核对 64 个回合的完整性，不靠 zip；缺 E1 的参考时明说没判完；补反例测试。→ M1-10，已补。跨机器的等价仍未验证，现在不占用共用的 GPU 主机。
- RS-3 倾向先做运动重定向，两个实现留到 M2 定；首批参考技术栈优先用许可允许预期用途的代码、模型与数据。→ `docs/ROADMAP.md` 第 5.2 节、`docs/RS3_SURVEY.md` 第 7.3 节。
- 实验脚本默认写临时目录、用独立的实验库，不清理不能明确归属本次实验的文件。→ `AGENTS.md` 的工作约定。
- 第二批按依赖并行，每项任务独立提交、测试并在集成分支上验证；完成后给出提交、实际测试结果与存在的缺陷，继续按代码评审。

**第三轮（2026-12-10，提交 `c967e8e`，第二批的代码）**：评审核查了提交差异、STATUS、资产登记、迁移、权限、提供方、报告血缘与 RS-1 判定的源码，第二批总体通过，开始第三批。第二批的三项新决定都认可【已对齐】：旧的位置记录保留作过渡；迁移时逐个确认状态不明的运行已经停止；E0 要求相同的 ONNX 摘要，限定为同一份策略的跨环境执行验证，跨环境重新导出的等价性另行验证。补充的要求【已对齐】：

- 迁移前的作业检查要覆盖“运行已经记成 failed、远程作业还活着”的情形，随 T12 做。→ M1-3。
- T09 完成版本不可变，去掉过渡用的 `replace=True`；核心构建与实现自己的内容分别记录；资产位置有唯一的权威记录。→ M1-2。
- 提供方按发行包名字识别、特权 `setup`，还不是完整的信任边界，记为 G07b 的前置修复项，M2 接入新的第三方实现之前解决。→ M1-6、`docs/ARCH_GAP_ANALYSIS.md` 的 G07。
- T06、T07：历史证据要精确引用；还原不了的显示不可追溯，不拿最新版本顶替；作废与版本前移分开，不覆盖原来的结论。→ M1-1。
- T10 用 T18 的夹具核对本机与 SSH 两条路径的白名单；普通变量、授权的密钥、受信任的封存评测环境分开。→ M1-4。
- T15 的项目保持可选，支持跨会话继续；T16 区分观测到的、没有的与未知的，宿主自报的身份不作授权依据，暂不接具体宿主。→ M1-7、M1-8。

**第四轮（2026-12-10，提交 `a3f2a3f`，第三批的代码）**：第三批总体认可。同时指出一个要调整的开发倾向：不把本机开发环境遇到的问题、已有实验库的历史兼容，以及 Claude Code 自动模式的限制，当成所有 CyberStudio 用户都会遇到的产品问题；未来的用户可能从一个全新的实验库开始。六项决定【已对齐】，与处理：

- T07 在获得正常的合并授权后合入；自动模式的拦截属于宿主环境，不因此改产品架构，也不绕过授权。历史报告补录作为可选的兼容工具保留，不再扩大。→ 已合入。
- 同意跨会话继续研究与更新假设：优先解决同一用户的多个代理、多个会话共享科研状态，证据门槛不变，不提前建设团队权限。→ M1-7，已做。
- 区分远程作业的恢复与新运行的缓存判定，不为支持其中一个损害另一个。→ M1-2 第 8 条，已做（T11）。
- 密钥按资源与用户的授权范围处理：平台特权密钥要保护，用户自行授权的科研接口不因为实现属于 `research.*` 就不能用。→ M1-4，已做。
- 不再扩大人为改坏代码的测试规模，不开展大量额外的跨机器实验。
- 完成剩余的 M1 任务，不再增加范围；同时开始产品 Demo：新用户、空实验库、公共科研资产、可调用的真实算法、跨 R2S/S2S 的组合 Skill，以及真实的代理科研过程可视化。后续以自己实际使用 CyberStudio 的反馈为主要迭代依据。→ `docs/DEMO.md`。

**第五轮（2026-12-10，提交 `c760a78`，第四批与产品 Demo）**：总体通过，M1 结束。接下来转向真实科研能力的生态与产品使用，不再扩大底座的建设
范围。决定：

- 下一步接入 Wuji 2.2，目标是验证机器人资产可以替换：同一段人手数据、同一组重定向能力，能选 Allegro 或 Wuji，执行与评测尽可能复用，
  借此形成 Robot Zoo；不另写一套 Wuji 专用的管线。→ 已做，`docs/DEMO.md`。
- 尽可能让科研代理自己尝试跨机器人适配；平台按真实遇到的能力缺口调整，不提前替它做完科研工作。→ 这次就这么做的。
- P-35、P-36、P-37 的答复见 `docs/PENDING.md`。→ 已做。
- 两次超出授权的下载已知晓，装好的依赖暂时保留。以后子代理必须继承准确的授权范围。
- 后续重点：Robot Zoo、真实手物交互数据、物体与场景重建、R2S 到 Mimic 的训练数据衔接、代理真实组织过程的可视化。→ `docs/ROADMAP.md` 第 9 节。
- 用户亲自用 Claude Code 接入做科研测试，之后主要按实际体验发现问题，不再做大量与当前使用无关的工程验证。
- 不合入 `main`，不迁移正式库，不擅自占用共享 GPU 主机；保持科研代理原生的搜索、编码、调试和自主决策能力。
