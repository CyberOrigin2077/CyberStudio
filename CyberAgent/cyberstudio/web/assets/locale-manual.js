/* Chinese reading guides for the local app. Technical source material stays in the generated manual. */
(() => {
  const pages = Object.create(null);
  const add = (id,title,lead,steps,links,tags='') => {
    pages[id]={id,title,lead,steps,links,tags};
  };
  const trial='/try?c=pinch-2-1&run=random-search&circle=10';
  const grid='/play?c=pinch-2-1&run=random-search&circle=10';
  const codex=trial+'&tool=codex';
  const lab='/workspace?c=pinch-2-1&run=random-search&circle=10';
  const board=grid+'&panel=boards';
  const links={
    挑战:'/challenges',试一题:trial,综合评测:grid,用Codex做题:codex,编辑策略:grid+'&panel=policy',本机榜:board,
    Pinch工作台:lab,组装练习:'/workspace',练习榜:'/arena',示范回放:'/replay?skill=cut-tape',总览:'/',
    录制库:'/data',三维场景:'/scene',标注:'/scribe',参考动作:'/pinch',摩擦拟合:'/fit',物体库:'/physics/recordings',
    抓取测试:'/attributes',诊断:'/physics',双手动作:'/mimic#hand',全身动作:'/mimic#body',动作衔接:'/measure',
    'CyberHand-Bench':'/mimic/bench',经验库:'/memory',
    快速上手:'/manual/start/quickstart/',安装说明:'/manual/start/install/',核心概念:'/manual/start/concepts/',
    看懂判定:'/manual/tutorials/first-screen/',评测自己的策略:'/manual/tutorials/first-policy/',搜索预算:'/manual/tutorials/budgeted-task/',
    接入Agent:'/manual/tutorials/connect-agent/',练习与复核:'/manual/tutorials/practice-and-verify/',静态版:'/manual/tutorials/static-copy/',
    模块索引:'/manual/modules/',技能包:'/manual/modules/skill-packages/',工具速查:'/manual/reference/',MCP工具:'/manual/reference/mcp/',
    命令行:'/manual/reference/cli/',HTTP接口:'/manual/reference/http/',Python接口:'/manual/reference/python/',
    文件格式:'/manual/reference/formats/',证据类型:'/manual/reference/evidence/',项目进展:'/manual/project/status/',系统架构:'/manual/project/architecture/',
    测试方法:'/manual/project/tests/',常见问题:'/manual/project/faq/'
  };
  add('','CyberStudio 使用手册','从一条示范，到可复查的仿真成绩。先按你想完成的事选择入口。',[
    '想看一道题怎么判分，先打开「试一题」。想看还有哪些任务，打开「挑战」对比数据来源和可执行操作。',
    '想测自己的 Agent，先看「接入 Agent」，再用同一套条件比较策略。',
    '想弄清真人录制如何变成参考动作和训练任务，从「模块索引」顺着看。'
  ],['试一题','挑战','接入Agent','模块索引'],'首页 入门 使用指南 开始');
  add('start/install','安装与启动','浏览器能直接看已有回放。要执行新策略，需要本机服务和物理仿真依赖。',[
    '如果已经在使用本机版，可直接试做。新安装时按下方英文原文选择安装方式，命令与下载地址可直接复制。',
    '在运行 CyberStudio 的同一 Python 环境安装 numpy 和 mujoco。工作台能打开，只能说明网页服务正常。',
    '启动后使用终端实际打印的地址。多份副本共存时，确认端口和 CYBERSTUDIO_HOME 指向同一份运行记录。'
  ],['试一题','快速上手','命令行'],'安装依赖 环境 启动 端口 服务器 Python MuJoCo 报错');
  add('start/quickstart','快速上手','先看一次抓取，再决定是改动作、改目标，还是测试自己的策略。',[
    '在「试一题」回放 Pinch，依次看抬起、搬运、放置。点击切换抓法，保持起点和摩擦条件一致。',
    '去「综合评测」查看同一策略在 63 个条件下的结果。点击任意格子检查对应的回放。',
    '若想练习完整组装流程，进入「组装练习」。那里的成功率来自简化练习模型。'
  ],['试一题','综合评测','组装练习'],'快速开始 第一次使用 入门 新手');
  add('start/concepts','核心概念','任务说明要做什么，Policy 决定手怎么动，评测器根据运动结果逐项判定。',[
    '示范给出参考动作。Policy 可以在每个控制步修正关节目标，完成任务的方法可有多种。',
    '一个测试条件由摩擦系数和起点确定。一次仿真给出该条件的结果，一张网格汇总同一策略在所有条件下的表现。',
    'run 标识一次保存的策略结果，entry 是榜单条目。比较之前确认题目版本、测试集和证据类型一致。'
  ],['看懂判定','证据类型','文件格式'],'术语 标准答案 裁判 判分 抓法 Agent 策略 轨迹 证书 run entry');
  add('tutorials','按目标选教程','仅看回放不需要连接 Agent。需要产生新动作时，再选内置搜索、手写策略或模型。',[
    '先从 Pinch 的单次判定入手，再练习修改 Policy 和查看整张网格。',
    '要让外部 Agent 做题，阅读连接教程。要限制本机搜索的计算量，阅读搜索预算。',
    '其余教程涵盖组装练习、手与物体的抓取测试，以及静态版发布。'
  ],['看懂判定','评测自己的策略','搜索预算','接入Agent'],'教程列表 操作步骤 教程索引');
  add('tutorials/first-screen','1 · 看懂 Pinch 的判定','用同一段仿真回放，分清动作本身与评分标准。',[
    '打开下方示例。调整后的抓法最终偏离中心 12 毫米，在自定的 10 毫米圈外，因此放置未通过。',
    '抬起至少达到示范高度的 80%。搬运期间路径偏差不超过 30 毫米，转角不超过 30°。放置时还要满足最终速度不超过 20 毫米/秒。',
    '把圈调回标准的 40 毫米，这条记录就能通过。圈变大不会让动作变好，也不会改写标准网格成绩。'
  ],['试一题','综合评测','核心概念'],'Pinch 捏取 捏取判定 捏取评分 怎么算成功 Try 单题 单次 回放 为什么失败 判断成功 判分 阈值 旋转 偏移 圈 半径 评分规则');
  add('tutorials/first-policy','2 · 评测自己的 Policy','从参考抓法开始，每次只改一处关节控制，记录改动对整张网格的影响。',[
    '进入「编辑策略」，查看示例 JSON。schedule 用时间点定义关节修正量，linear 和 mlp 可根据观测反馈调整。',
    '本机用 MuJoCo 测试 7 档摩擦系数和 9 个起点，共 63 项。先看总通过数，再检查哪些条件有改善或退步。',
    '保留 run 编号与证书以便复核。本机榜另测 84 项，公开榜另测 240 项。公开投稿会共享策略，需单独发起。'
  ],['编辑策略','综合评测','本机榜','文件格式'],'Play Pinch 捏取策略 综合评测 网格 评分 跑分 重新评测 策略 JSON policy.json policy.py 证书 verify 63 84 240 打榜');
  add('tutorials/budgeted-task','3 · 给搜索设上限','内置搜索在本机按规则试不同动作，不需要调用 Codex。预算是上限，可能提前结束。',[
    '先选起始抓法、目标半径和改进范围。若物体根本没抬起来，只调松手位置解决不了这个问题。',
    '确认仿真次数上限，再启动搜索。搜索运行期间可以查看用量、候选数或请求停止。关闭页面后任务可能继续。',
    '比较前后落点与标准网格通过数，确认其他条件是否退步，再决定是否保存新抓法。'
  ],['Pinch工作台','试一题','接入Agent'],'预算 内置搜索 本机搜索 优化 仿真次数 停止 恢复 保存 撤销 task');
  add('tutorials/connect-agent','4 · 接入自己的 Agent 或 Codex','可直接让 Codex 写一版动作，也可以让外部 Agent 自行读取题目、设计策略并提交测试。',[
    '网页做题：打开「用 Codex 做题」，确认账号、模型、轮数和消耗后再启动。模型提出关节修正，本机 MuJoCo 逐轮打分。模型请求使用你的账号。',
    '外部 Agent：把下方本机 MCP 地址交给支持 HTTP 的客户端。先调用 get_physics_level，再把自写的 JSON 传给 run_physics_policy，查看返回的 run、失败项和网格。',
    '只想本机自动试参数，可选内置搜索。接入成功仅说明工具可用，成绩要看实际返回的测试结果。英文原文还列出 Claude Code 的连接检查。'
  ],['用Codex做题','MCP工具','综合评测'],'接入Agent 连接Agent 接入自己的Agent 接入自己的 Agent 外部智能体 连接模型 模型配置 自己的模型 个人账号 Codex Claude Code ChatGPT MCP 授权 我的Agent 调用 API');
  add('tutorials/practice-and-verify','5 · 练习、复核与练习榜','圣诞树组装练习用简化模型估算成功率，适合熟悉整套操作流程。',[
    '在工作台选择虚拟手，选一项技能或完整的 12 步，再设置练习轮数。',
    '检查每轮完成率和最常失败的步骤。需要复现时，按英文示例使用 cyberstudio verify 复核本机证书。',
    '进入练习榜，选择同一个工作台名称和技能。这个榜与 Pinch 的物理仿真成绩分开。'
  ],['组装练习','练习榜','证据类型'],'Christmas Arena surrogate 练习榜 验证 报告 双手');
  add('tutorials/attributes','6 · 查看手与物体的抓取结果','矩阵中的一格表示一个物体和一种抓法。看整行能比较抓法，看整列能比较物体。',[
    '选择物体和抓法，先看已有记录的接触、抬升与稳定情况。矩阵包含 16 个物体和 24 种抓法。',
    '需要复测时，核对所选组合和参数后在本机运行。记录物体、抓法与评测条件，才能与之前的结果对比。'
  ],['抓取测试','物体库','挑战'],'Attributes 手物交互 抓取矩阵 物体属性 抓取练习');
  add('tutorials/static-copy','7 · 构建静态版','静态版适合分享页面和预先生成的回放。新仿真、写文件与连接本机 Agent 需要本机服务。',[
    '在源码仓库的 CyberAgent 目录按英文原文构建。输出目录会被替换，先选独立目录。',
    '用本地 HTTP 服务检查资源路径和回放。部署到子目录时要核对公共路径。'
  ],['安装说明','项目进展'],'静态站点 发布 部署 网页 离线 打包 Pages');
  add('modules','模块与数据流','从录制出发，先确定动作分段与接触，再对齐物理参数和示范，最后检查策略能否衔接。',[
    'CyberData 管理场景与录制，CyberScribe 按接触拆分动作。',
    'CyberPhysics 检查物体和接触参数，CyberMimic 对照参考动作与策略。两者需要互相核对。',
    'CyberMemory 保存经验和决策。下次标注或复核时，可追溯当时的依据。'
  ],['总览','录制库','标注','动作衔接'],'模块 总览 研发流程 真实数据 仿真 R2S2R 流水线');
  add('modules/cyberdata','CyberData · 录制与场景','先确认录制编号，再沿同一条时间线查看场景、人物动作和物体。',[
    '从录制库选择场景和片段，核对摄像头画面、手部数据和时间范围。',
    '打开三维场景比较采集画面与重建结果。看清接触发生的时刻，再进入标注。'
  ],['录制库','三维场景','标注'],'真人采集 数据集 房间 重建 视频 F501');
  add('modules/cyberscribe','CyberScribe · 接触标注','从手碰到物体到松开，选出可独立复核的一段动作。',[
    '对照画面和接触信号调整时间范围，确认是哪只手接触哪个物体。',
    '核对映射到 CyberDex 的参考动作。重定向后能播放，还需要用物理仿真检查能否带动物体。'
  ],['标注','参考动作','双手动作'],'动作切分 接触计划 标注 重定向 retarget');
  add('modules/cyberphysics','CyberPhysics · 接触与参数','用真人参考动作核查仿真中的接触、摩擦与滑动。',[
    '从 Pinch 参考页对照手套与仿真的接触时间。摩擦拟合要结合设定的质量解读。',
    '从物体库查看单个物体，再去抓取测试比较不同抓法。若只想诊断某一个物理因素，进入诊断页。'
  ],['参考动作','摩擦拟合','物体库','诊断'],'物理 引擎 摩擦系数 材质 标定 参数 拟合 手套 MuJoCo');
  add('modules/cybermimic','CyberMimic · 从示范到策略','先看参考动作，再对照独立运行的策略。双手与全身动作分开查看。',[
    '选一个步骤，对照人手、映射到机械手的示范和实际仿真结果。没有策略的步骤要单独标出。',
    '进入动作衔接页检查上一步的结束状态能否供下一步使用。CyberHand-Bench 可单独浏览同事交付的示范。'
  ],['双手动作','全身动作','动作衔接','CyberHand-Bench'],'模仿学习 灵巧手 全身 动作链 参考轨迹 Apollo Bench 示范集');
  add('modules/cybermemory','CyberMemory · 经验与决策','把一次判断和它依据的片段、任务与结果放在一起看。',[
    '先选记录，再查看当时的经验、关联任务和判断依据。检查建议是否仍适用于当前物体、起点和版本。',
    '回到标注或策略页面验证建议，再决定是否采纳。'
  ],['经验库','标注','动作衔接'],'记忆 经验库 指南 复用 决策');
  add('modules/cyberagent','CyberAgent · 工作台与外部控制','工作台用名字区分不同虚拟手。每双手有自己的配置、记忆和技能文件。',[
    '在组装练习中查看 BODY.yaml、MEMORY.md 和 skills。先确认当前虚拟手，再编辑或练习。',
    '从 Pinch 打开工作台则保留当前抓法、起点和目标圈。要接入自己的模型，进入 Agent 教程。'
  ],['组装练习','Pinch工作台','接入Agent'],'Agent Harness 智能体 机器人 虚拟手 body MCP 工作台');
  add('modules/first-screen','Pinch · 各入口怎么选','同一条抓法可以在不同页面查看，关键是明确当前是在看单次动作、评测整套条件，还是修改策略。',[
    '「试一题」看一个条件，调目标圈后可重看同一动作。「综合评测」查看 63 个条件和不同策略。',
    '工作台提供内置搜索和保存操作。若要比较不同来源的数据或任务，从「挑战」进入。'
  ],['试一题','综合评测','Pinch工作台','挑战'],'捏取入口 入口区别 Try Play Workspace 单格 题库');
  add('modules/arena','Arena · 练习榜与物理榜','先认清测试集，再看名次。组装练习、Pinch 网格、本机榜和公开榜的分数不能互相替换。',[
    '组装练习按技能和完整流程分别评分。练习模型估算与从物理评测日志导入的结果分开显示。',
    'Pinch 的 63 项网格用于调试，84 项本机榜另行评分，公开榜使用 240 项测试。作者与模型名称为提交人提供。'
  ],['练习榜','本机榜','证据类型'],'排行榜 打榜 参赛 成绩 公开榜 提交 作者 Agent 归属');
  add('modules/skill-packages','技能包','一个技能包把动作说明、输入输出与可用证据放在同一个版本下。',[
    '先看技能编号、适用的手和起始条件，再检查包里有示范、可执行策略还是评测日志。',
    '在工作台核对安装状态。只有参考回放的技能，仍需另做策略训练和独立评测。'
  ],['组装练习','示范回放','文件格式'],'封装 技能包 CyberHub skill 安装 协议');
  add('reference','接口速查','按使用方式选择入口。网页、命令行和 MCP 可以访问同一份本机数据。',[
    '让外部 Agent 调用工具，查 MCP。自己在终端跑评测，查命令行。开发界面或脚本，查 HTTP 与 Python。',
    '跨入口对照结果时，先核对本机服务地址、数据目录、题目版本与 run 编号。'
  ],['MCP工具','命令行','HTTP接口','Python接口'],'API 开发工具 参考文档 SDK');
  add('reference/mcp','MCP 工具','外部 Agent 先读取任务，再提交策略。只填模型名称不会调用那个模型。',[
    '用 get_physics_level 查看观测、关节、策略格式和判据。用 run_physics_policy 提交 Policy JSON，并通过 challenge 关联题目。',
    '根据返回的 cells 和 failed_checks 修改策略。explain_physics_run 用于分析某个条件。start_physics_task 请求有预算的内置搜索。',
    '本机报名使用 submit_physics_policy。先确认作者、策略版本以及是否打算公开，再执行单独的投稿操作。'
  ],['接入Agent','编辑策略','本机榜'],'MCP 工具列表 server 模型 get_physics_level run_physics_policy start_physics_task submit_physics_policy');
  add('reference/cli','命令行速查','常用命令以 cyberstudio 开头。先检查运行环境和数据目录，再执行会写入文件的操作。',[
    '用 cyberstudio play info --json 查看题目。用 cyberstudio play run policy.json --json 运行自己的策略并获取网格成绩。',
    '使用结果中的证书路径运行 cyberstudio verify。网页找不到 run 时，检查 CLI 与网页服务的 CYBERSTUDIO_HOME 是否相同。'
  ],['编辑策略','文件格式','安装说明'],'CLI 命令 参数 终端 运行脚本 verify python');
  add('reference/http','HTTP 接口','本机地址使用当前网页的协议、主机和端口。展开原文可查每个接口的参数和返回值。',[
    '先读 /api/play/level 查看当前版本、网格与本机记录，读 /api/play/challenge 查看可用题目。',
    '计分、搜索、保存和报名会产生新的操作记录。接入前核对请求方法、预算以及返回的 run 或 entry。'
  ],['工具速查','MCP工具','文件格式'],'HTTP API 地址 路由 端点 REST GET POST 端口');
  add('reference/python','Python 包与模块','左侧可直接选择具体模块，展开英文原文查看公开函数、类和签名。',[
    '理解 Pinch 的执行过程，可从 play.level、play.policy、play.run 与 play.board 依次查看。',
    '要找网页和外部工具分别如何调用本地程序，查看 server 和 mcp_server。'
  ],['HTTP接口','MCP工具','系统架构'],'Python API 函数 类 SDK 源码');
  add('reference/formats','文件与数据格式','先认清文件里保存的是策略、一次测试的证书，还是单独的榜单条目。',[
    'cyberstudio.policy/v1 是策略数据格式。读取证书时核对题目版本、策略指纹和评分网格。',
    '向同事交接可复查的结果时，保留策略、证书与所用测试条件。只发截图无法重新运行。'
  ],['评测自己的策略','技能包','证据类型'],'协议 文件路径 格式 证书 JSON schema 导出 打包');
  add('reference/events','事件记录','事件记录用于观察访客走到了哪一步。判断任务是否通过，请查结果和证书。',[
    '本机版把事件写到运行目录的 events.jsonl。可在 /api/events 查看汇总。',
    '对照原文确认各个事件名和允许的字段。静态版是否上报事件取决于构建配置。'
  ],['HTTP接口','静态版'],'事件 日志 统计 埋点 隐私 上报');
  add('reference/evidence','证据类型与结果边界','引用成绩或分享回放前，先确认结果来自哪种测试。',[
    'keyframe_preview 是关键帧预览，kinematic_reference 是动作映射。surrogate 表示简化练习模型的估算值。',
    'teacher_replay 是录制的仿真示范。physics_rollout 表示给定策略的物理仿真，policy_evaluation 表示已训练策略独立运行的评测。',
    '只有 real_hardware 对应真机测量。现有练习模型分数和仿真成绩都不能作为真机成绩。'
  ],['核心概念','示范回放','综合评测'],'证据等级 真实 真机 数据来源 模拟 仿真 示教 独立评测');
  add('project/milestones','里程碑','按交付状态区分已完成的功能、下一步计划与长期目标。',[
    '阅读每一项时同时看它解决的问题和衡量进展的指标。分数对比需要相同版本与评测条件。',
    '对外引用前，检查当前版本是否包含相应数据和执行入口。'
  ],['项目进展','证据类型'],'计划 路线图 版本 交付 roadmap');
  add('project/status','当前进展','区分能浏览的记录、能在本机复跑的任务和仍在规划的功能。',[
    '本机能否运行新策略，取决于仿真依赖与可用资产。展示过示范的任务未必已有自动判题。',
    '例如 Pinch 可评测，CyberHand-Bench 可浏览示范。进入「挑战」查看每项任务当前提供的操作。'
  ],['挑战','CyberHand-Bench','测试方法'],'现状 已支持 功能 进度 可用 交付 未验证');
  add('project/architecture','系统架构','网页负责展示和操作，Agent 可以通过工具调用同一套本机能力。评测由相应模块执行。',[
    '先沿录制、标注、物理、模仿和经验模块追踪数据流。再沿 HTTP、MCP 或 CLI 确认调用入口。',
    '调试跨模块问题时，从录制编号、片段时间和 run 编号回查输入与输出。'
  ],['模块索引','工具速查','文件格式'],'架构图 数据流 组件 存储 目录');
  add('project/tests','测试与复核','软件测试验证程序行为。物理准确性和真实机器人表现还需要各自的测量。',[
    '按改动范围选择 Python 单元测试、本机页面测试、静态版测试或打包测试。',
    '复核具体策略时，使用对应证书和相同版本的评测器。手册链接可按下方说明单独检查。'
  ],['证据类型','命令行'],'测试用例 验证 回归 检查 手册构建');
  add('project/faq','常见问题','遇到入口不一致或成绩对不上，通常先核对以下几处。',[
    '只能看回放时，确认是否处于静态版，或本机缺少物理仿真依赖。',
    '找不到策略时，核对服务端口、数据目录和 run 编号。成绩不一致时，核对条件、目标圈和榜单测试集。'
  ],['安装说明','看懂判定','接入Agent','证据类型'],'FAQ 常见问题 故障 排查 找不到结果 分数不同');
  const topics={
    agent_bridge:'Agent 授权与会话隔离',arena:'组装练习评分',attributes:'手与物体抓取',backends:'执行后端',certs:'证书与模型署名',
    cli:'命令行',codex_play:'Codex 生成 Pinch 策略',connect:'连接外部工具',cybermemory:'经验库',doctor:'环境检查',engine:'练习模型',
    events:'事件记录',feishu:'飞书报告',intent:'指令识别',manual:'本机手册',mcp_server:'MCP 工具',object_trial:'物体抓取试验',
    paths:'数据目录',play:'Pinch 物理评测',report:'练习报告',server:'本机网页服务',skillpack:'技能包',workspace:'工作台'
  };
  function get(id) {
    if(pages[id])return pages[id];
    if(!id.startsWith('reference/python/'))return null;
    const name=id.split('/').pop(), part=name.split('.')[1];
    return {id,title:name,lead:(topics[part]||'Python 接口')+'模块。下方英文原文列出由本版源码生成的接口说明。',steps:['按函数名检索，核对参数、返回值和适用条件。示例中的模块名和代码可直接复制。'],links:['Python接口','系统架构'],tags:name};
  }
  window.ManualLocale={pages,get,links};
  window.StudioLocale.register({enToZh:{
    'Get started':'开始使用',Tutorials:'教程',Modules:'模块',Reference:'接口速查',Project:'项目',Manual:'手册',
    'Skip to the page':'跳到正文','Parts of the manual':'手册分区',Contents:'目录','Search the manual':'搜索手册',
    'Search tools, commands, functions, pages':'搜索中文标题、工具、命令或函数','Open the Studio':'打开工作台','Live demo':'在线演示',
    '← Back to the Studio':'← 返回工作台','On this page':'英文原文目录','Previous and next page':'上一篇与下一篇',Previous:'上一篇',Next:'下一篇',
    'From a real recording, through simulation, to a real hand. Today the robot side of CyberStudio runs in simulation.':'当前机器人结果来自仿真。真机验证需单独进行。',
    'Source of this page:':'本页来源','to move ·':'移动 ·','to open ·':'打开 ·','to close':'关闭',
    'Type a tool, a command, a function or a word.':'可输入“捏取”“接入 Agent”“评分”或具体工具名。','Reading the index.':'正在读取索引…',
    'Nothing in the manual has all of these words.':'没有匹配的页面。请缩短关键词，或尝试英文工具名。',
    'written from the code when the manual is built':'由本版本源码生成','Back to Challenges':'返回挑战','Back to Play':'返回综合评测','Back to Try':'返回试一题'
  }});
})();
