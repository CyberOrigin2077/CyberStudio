# 从原始示范开始一次研究

## 在已登记的机器上

运行 `cyberstudio`，选择 Claude Code 或 Codex，再选点烛或拉椅。「看示范和首轮 IK」仅打开本地对照视频。授权时间包含训练机加载场景、物理基线、训练和评测。模型调用消耗宿主账户的额度，单独计量。「开始新研究」创建新的项目、数据库、角色工作区和实验目录。终端会显示本次离线进度页。浏览器按刷新查看最新回执。未启动本地 HTTP 服务。

项目内可用原始 Ego 左目、人体与双手、触觉、重建物体轨迹、任务语义、场景与首次重定向结果。场景保留原包的独立任务初态。拉椅从 F1100 圆桌旁开始，点烛从 F210 到 F1099 包含放回。两个任务独立初始化。旧实验库、优化种子、Flow15、verified、soft2400、V17、同事的专用控制器及训练脚本均不参与本入口。经验的来源字段可以提到旧文件名，历史观察只作为假设。

## 交付与安装

内部使用前准备 Python 3.11 或以上、FFmpeg 和 ffprobe、SSH、rsync、所选宿主。服务器需已授权的空闲 NVIDIA GPU、Linux、可用的 CUDA PyTorch 及 MuJoCo 3.17.0、NumPy、Pandas 和 Pillow。服务器部署仅在独立目录增加优化器依赖，保留原环境。项目目录、暂存和安装缓存应位于外接盘。

```sh
cyberstudio studio research-lab prepare --training "$TRAINING" --research "$RESEARCH" \
  --kit "$EXTERNAL/kit" --runs "$EXTERNAL/runs" \
  --server "$SSH_ALIAS" --work "$REMOTE_JOBS" --python "$REMOTE_PYTHON" --gpu "$GPU_ID" \
  --install-backend --activate
```

四项训练机参数为 SSH 别名、可写作业目录、解释器和分配卡号。也可以省略全部四项来使用已保存的服务器配置。新入口不会读取该服务器的同事训练目录。部署将写入作业目录同级的 openlab-v1。首次整理素材按白名单从授权的两份包提取。用户已取得整理好的素材包时省略 --training 与 --research 即可。不要把同事包、权重或私有录像放入代码发行包。保管好 kit、工作区及包含原始视频的离线页。

可在终端显式发起研究。以下例子会实际调用模型与服务器。

```sh
cyberstudio studio research-lab start --host codex --task chair --minutes 10 --execute
```

查询、恢复和停止需要本次研究编号。

```sh
cyberstudio studio research-lab status <session>
cyberstudio studio research-lab resume <session>
cyberstudio studio research-lab stop <session>
```

恢复沿用原作业和原授权。Ctrl+C 停止当前终端流程并尝试终止对应的远端作业。若远程连接不可用，恢复网络后再用 stop 核实。单纯关闭终端不会保证远程作业停止。超时中断后，只有已写入且校验通过的检查点可用。

## Agent 的权限与职责

团队从实际的 memory_search 两个范围提取经验，分别为 F501 与 F501-history。每个角色的委派回报和经验引用写入项目。host-events.jsonl 单列宿主上报的事件类型、调用量与子代理启动数。只根据有实际事件的记录判断是否启动了子代理。

studio_lab 提供 sample、scan、geometry、program、test、baseline、train、probe、verify、poll、inspect 与 catalog。主代理选择具体方法和顺序。scan 一次检查选定范围所有参考帧并返回关键时刻。inspect 可通过 sample_times、compare_job_id 选择两个实测回放的共同时间点。geometry 支持关节窗口和阻尼最小二乘位置 IK。program 接受有名字的数值赋值程序，支持算术、比较、条件表达式和允许的数学函数。工具可用于观测、奖励与指定关节的反馈控制，不会把模型生成的任意 shell 或 Python 文件放上共享训练机执行。扩展新的优化器仍需开发者登记适配器。

原始 IK 用来生成运动学参考及可选残差控制目标。所有策略 rollout 都由 MuJoCo 积分。控制步 20 ms，物理步 1 ms。原始场景 74 个执行器均保留。Stable-Baselines3 的 PPO 和 A2C 可选，CPU 计算物理，PyTorch 在指定 GPU 更新策略。用户策略首次随机初始化。只有同项目的训练权重可用于分支或续训。续训恢复网络与优化器，重新采样。steps 是控制步，须为 rollout 的整数倍，与优化轮、物理步和示范帧有不同含义。

## 推荐路线与同事的经验

开场说明里有一页推荐路线（`src/research_team/workflows/f501-reference-first.json`，S1–S8）：先锁定输入、对齐示范定接触顺序，再修参考、做物理检查，无扰动完整执行一次，然后逐级提高鲁棒性（R0–R4），最后训练网络策略。它按两位同事的做法排，是推荐，不强制；不写步骤、跳步都照常运行，最多给一句提示。`studio_lab(action='route')` 随时查整条路线、进度、失败分层和已经定下来的事。

记录时可以写 `./research --step S3 --segment 推 --phenomenon "一句话"`，`./remote run` 同样有这三个参数；脚本里用 `studio.record(step=…, segment=…, phenomenon=…)`。运行结束后终端打印这一步的出口检查和下一步。报了现象时，平台从两位同事的经验数据（`src/research_team/experience/f501.json`）里给出最相近的几行全文，加这一段其余现象的目录。一步做完用 `studio.review` 对照出口检查逐条记通过与否；这是代理自己复看、自己记录，平台不判定。查经验用 `studio_lab(action='experience', step=…, segment=…, query=…)`；遇到新现象用 `studio_lab(action='experience_add', row={…})` 记回来，写在会话目录的 `experience-new.jsonl`，标明是代理记的，不会并入随包经验。

## 怎么读结果

- index.html 显示角色、经验、研究动作、可视化和产物。audit.json 记录初始素材和可检索卡片。每个研究的 sessions 下保留 run.json，作业目录保留回执与实际取回的策略、轨迹。
- 进度页的“推荐路线走到哪一步”一块显示走到哪一步、每步的复看结果、有没有跳步，下面列出平台给过代理的同事经验和这次新记下的现象。没写步骤的尝试不计入流程进度。
- baseline 是零策略输入时对控制参考的诊断。训练前后回放分别来自 initial.npz 与 replay.npz。probe 的三个开发条件和 verify 的五个正式条件分开。verify 在新进程中校验并重载指定权重，封存后不再允许本项目选参。
- 每个条件从任务独立初态开始，早停就是未完成。只要缺一项必要条件，记录失败。当前自动检查不覆盖全部几何和受力验收，未发现违规时保留未知。正式验收仍需检查连续双侧承重、桌椅几何和邻物，不能仅凭任务归档、位移或回报宣称通过。这里的任务结果均为仿真。



## 数据流与可复核性

新项目通过平台登记 ext.f501.open-research@0.1.0。运行器把绑定了输入清单摘要、任务、训练代码摘要、参数和父策略的请求保存为 F501LaunchPlan。该记录只证明计划已生成。服务器运行器另行检查场景、数据、指定显卡和版本。以远程退出回执、本地文件摘要、演员网络参数变化和复验加载摘要核对实际执行。

角色可以提议暂缓、拒绝或接手其他委派。约束由委派预算和独立验收共同执行。网络连接中断时，终端按原作业号查询。只在作业未确认启动且服务器没有预留目录时重发原请求，已有作业禁止重复占用。服务器工作目录和用户的实验目录都应独立保管。
