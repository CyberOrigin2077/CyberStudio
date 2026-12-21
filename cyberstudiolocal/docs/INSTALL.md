# 安装与引导

装上包、运行一条引导命令，就能用命令行、SDK、面板，并让外部代理（或自带代理）用自然语言下任务。不需要源码检出。

## 装上

```bash
uv tool install cyberstudio-0.2.0-py3-none-any.whl     # 或：pip install cyberstudio-0.2.0-py3-none-any.whl
cyber onboard                                          # 引导；重复执行是安全的，升级之后也再运行一次
cyber doctor                                           # 随时查看安装状态和接下来该做什么
```

安装包还没有发布到软件源，目前从仓库构建：`uv build --wheel`，产物在 `dist/`。依赖是 numpy、scipy、pydantic、mujoco，以及 MCP 的官方 SDK（`mcp`）。

装好后有两个等价的命令：`cyber`，和与包同名的 `cyberstudio`。文档和提示都写简写 `cyber`，`cyber mcp config` 给出的配置也用 `cyber` 的绝对路径；换成 `cyberstudio` 效果相同。

`cyber onboard` 做五件事：

| 步骤 | 做什么 |
|---|---|
| ① 数据目录 | 建实验库与 vault，登记内置能力 |
| ② 运行环境 | 检查解释器、MuJoCo、离屏渲染，以及内容提供方会用到的外部工具（uv、git、ssh、rsync） |
| ③ 模型 | 给自带代理登记一个模型配置并设为默认（只用外部代理的话可以跳过）。只记“放密钥的环境变量叫什么”，密钥本身不问、不存、不显示 |
| ④ 内容 | 把随平台发行的内容提供方的能力登记进来。只做登记，不下载任何东西；第三方的只列出来，不导入 |
| ⑤ 下一步 | 按现状给出接下来该敲的命令 |

在终端里直接运行时，缺的信息会问；加 `--yes`、`--json` 或者不在终端里运行时不提问，缺的步骤跳过并在“下一步”里说明。
每一步都可以用参数给定：

```bash
cyber onboard --yes --model-name <模型名> --base-url https://…/v1 --api-key-env MY_MODEL_KEY
export MY_MODEL_KEY=…                                  # 在自己的终端里设置；不要写进仓库里的任何文件
cyber onboard --check-model                            # 可选：向默认模型发一次很短的测试请求（消耗少量额度）
cyber agent run "<任务>"                               # 不给 --model 时用默认配置
```

## 让 Claude Code、Codex、Antigravity 接进来

装好并引导之后，通用代理可以通过 MCP 用上平台的能力（它们自己的文件、终端等能力照常使用）：

```bash
cyber mcp config                                       # 给出各客户端的接入命令与配置片段；只输出文本，不改任何文件
```

照着输出执行一次，然后在客户端里直接用自然语言下任务。细节见 `docs/AGENT.md`。

## 数据放在哪里

| 怎么运行 | 数据根目录 |
|---|---|
| 装成包 | `~/.cyberstudio` |
| 源码检出（含 `pip install -e`） | 仓库根目录（与以前一样） |
| 任何时候 | 设了 `CYBER_ROOT` 就用它 |

实验库是根目录下的 `var/`，vault（角色令牌、封存参数）是 `vault/`，内容提供方下载的东西也放在根目录下。
`CYBER_HOME`、`CYBER_VAULT` 可以单独指定这两个目录，优先于 `CYBER_ROOT`。安装目录里不写任何数据。

## 内容提供方

平台本身是通用框架，随包带一份示例内容（单指系统辨识）。别的能力由**内容提供方**带进来：一个 Python 包，
在自己的元数据里声明入口点组 `cyberstudio.providers`。装上包以后：

```bash
cyber provider list                                    # 装了哪些、各自能不能用、缺什么、怎么补
cyber provider show <名字>                             # 它带来的能力与可用的选项
cyber --as platform provider setup <名字> [--opt 键=值 …]
```

要联网下载、要占用别的主机的步骤都由选项显式打开，`cyber onboard` 不会替你执行。怎么写一个提供方见 `docs/CONTRACTS.md` 第 6 节。

第三方的提供方（发行包不是 `cyberstudio`）装上以后，前两条命令、`cyber doctor` 与 `cyber onboard` 都只列它的元数据，不导入它的代码；
只有上面第三条（平台身份）会导入并执行它。信得过再执行。

随包带着两份内容。先用 `hand2sim`（人手录像 → 仿真灵巧手）：公开的算法与素材，只用 CPU，一条命令就绪，怎么用见 `docs/DEMO.md`。

```bash
cyber --as platform provider setup hand2sim --opt fetch=1   # 建 Python 3.12 的环境、取素材：下载约 400 MB，占盘约 1.5 GB，要有 uv
```

另一份是 `sim2sim`（Wuji Hand 方块翻转，Dex-SuperMimic），平台的验证内容；把它用起来需要三样：

```bash
# 1. 上游源码与它的虚拟环境：指到已有的检出，或者联网拉取（约数 GB，需要 uv 与 git）
cyber --as platform provider setup sim2sim --opt upstream=<已有的检出目录>
cyber --as platform provider setup sim2sim --opt fetch=1
# 2. 冻结基线依赖的产物包（评测协议与基线策略）：从一个目录安装
cyber --as platform provider setup sim2sim --opt content=<含产物包的目录>
# 3. 训练另外需要一台带 GPU 的主机（评测与导出不需要）
cyber --as platform sim2sim setup-remote <ssh 主机别名> <主机上的工作目录>
```

第 2 步的产物包目前没有公开的下载地址：它们来自上游未声明许可的代码与权重，怎么分发留到公开发布时决定（PENDING 的 P-21）。
在此之前，新机器上的这份内容要从已有的实验库目录复制。

## 升级实验库

程序升级之后，先由平台身份执行一次 `cyber --as platform init`：它登记新的核心构建与内置实现的新版本，在这之前其他身份不能运行
（平台的代码变了，要由平台认可）。重复执行是安全的。在源码检出里更新代码的，先重装一次（`pip install -e .`）：自带的内容靠包的
入口点找到，入口点变了而没有重装，内置实现就是空的，`cyber doctor` 会提示。

实验库的表结构也可能要变。新程序打开旧库时会报错并提示，**不会自动改库**，这时要先迁移再 `init`：

```bash
cyber store status                                     # 实验库是第几版，这份程序要第几版
cyber store migrate                                    # 演练：在副本上迁移并核对，原来的库不动
cyber --as platform store migrate --apply --backup ~/cyber-before.db    # 执行；先备份，或明确 --no-backup
```

执行时有一个维护窗口：

- **先关掉所有开着这个库的程序**：面板（`cyber serve`）、代理会话与 MCP 服务、后台执行的运行，旧版本的程序也算。
  只要还有一个开着，就不迁移，并列出是谁；迁移期间库被独占，别的程序既读不了也写不了，所以新提交插不进来。
- **先了结运行**：正在执行的，等它结束或取消；状态不明的（执行它的进程不在了、或者在别的主机上，它起的作业可能还在跑；运行已经结束、
  作业却没有确认停止的也算），先弄清作业停没停，在别的主机上的到那台主机上看。确认停了，加 `--confirm-stopped <运行>` 逐个点名，会留痕。
- 备份与一次完整的演练都在窗口里做，演练没有通过就不动库。

其他：

- 每一步在一个事务里执行，失败就回滚，库停在上一版；没有反向步骤。
- 要退回：停掉使用这个库的程序，把备份拷回 `var/cyber.db`，删掉旁边的 `cyber.db-wal` 与 `cyber.db-shm`。
- 备份里可能有执行环境登记里的密钥值（权限是 600），留多久由你决定；平台不会删它。
- 以前登记在执行环境里的密钥（例如 `--env X_TOKEN=…`），迁移之后只留名字：在启动平台的终端里设好这个环境变量，再授权一次
  （见下面“给作业用的密钥”）；`cyber doctor` 会列出还缺哪些。
- 迁移顺带收紧文件：实验库目录 700，`cyber.db` 600；运行目录里旧的启动脚本去掉密钥的值。演练会先列出要改什么。
  主机上的作业目录、备份、别的工作树里可能还有旧值，平台不动也不承诺擦干净；存过的密钥，建议在服务方那里换一把。
- 迁移之后不要再用旧版本的程序写这个库。M1 之前的程序不检查版本，拦不住：它读得到，登记算法会报错；内置实现研究者跑不了，平台身份
  跑得了、却会把旧代码的结果记成新版本；其余照常写——它登记执行环境会把密钥的值又写回库里，起的作业也拿不到改成引用的密钥。
  M1 第一批、第二批的程序会提示库太新，打不开。

## 给作业用的密钥

要用密钥的算法（例如调用一项付费服务），密钥放在启动平台的终端的环境变量里，平台只记名字：

```bash
export MY_SERVICE_KEY=…                                                     # 在自己的终端里设置，不要写进文件
cyber --as platform secret grant MY_SERVICE_KEY --runtime <执行环境>         # 允许这个执行环境的作业用它
cyber --as platform runtime set <执行环境> --python <解释器> --secret-env API_KEY=env:MY_SERVICE_KEY
```

作业里看到的是 `API_KEY`。作业能看到的其他环境变量也是一份白名单，见 `docs/CONTRACTS.md` 第 2 节。

**旧报告的血缘。** 早先生成的对照报告与实验报告没有登记上游：它们用到的产物作废了传不过来，面板上标“不可追溯”，也不能再拿来
下结论。能可靠还原的可以补上：

```bash
cyber --as platform lineage-backfill                   # 演练：逐份列出能不能补、补几条、不能补的原因
cyber --as platform lineage-backfill --apply           # 执行；每补一份，访问日志里记一条
```

报告里写着的运行都还在、报告生成之后没有再跑过、记下的数值与运行的结果逐项一致、输出产物都还在，才算能可靠还原；
有一条不满足就不补，仍标“不可追溯”。

## 还没有的

- 没有发布到软件源，没有一行命令的安装脚本。
- 只在 macOS（Apple 芯片）上装进干净环境验证过；Linux 上没有试过，Windows 不支持（提供方的搜索路径用了软链接）。
- 受控的研究工作区（`research/`）和文档页面只在源码检出里有，装成包时面板的“文档”一栏是空的。
