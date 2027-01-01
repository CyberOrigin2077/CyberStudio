StudioLocale.register({enToZh:{
 'From human motion to robot skills':'从真人动作到机器人技能','Objects & CyberHand-Bench':'Objects 与 CyberHand-Bench','Object challenges and whole-body demonstrations':'查看抓取测试、指间转筷和全身动作示范',
 'recorded':'已采集','human recording':'真人录制','annotated':'已标注','Learning loop':'仿真与学习','physics first':'先校准物理参数','fitted in simulation':'仿真拟合','fitted fingertip friction':'指尖摩擦系数拟合值','steps with trained policies':'已训练出 Policy 的步骤','steps still open':'仍有步骤待完成','no policy yet':'暂无策略','trained':'已训练','reviewed rules':'已复核的规则','not built':'未开放','Hardware testing planned':'计划进行真机测试','Use reviewed rules in Scribe':'将复核后的经验用于下一次标注','Recording review':'录制回顾','Pipeline progress':'流程进度','Annotated and cut':'标注与切分','Moved onto CyberDex':'映射到 CyberDex','Policy trained':'已训练策略','Runs on without a reset':'可直接衔接','Fingertip friction fitted':'指尖摩擦系数','Kept in memory':'已保存经验','Deployed on a CyberDex hand':'部署到 CyberDex 真机','next':'待验证','Recording & training details':'采集和训练详情',
 'One recording followed from start to end: first-person video, body and hand tracking, an 11-site tactile glove on each hand.':'一条完整录制包含第一人称视频、身体与手部轨迹。左右手各有 11 个触觉测点。',
 'Its CyberScribe labels: subtasks, actions, and what each hand does.':'已标注子任务、动作及双手分工。',
 'Contact events, sub-clips, the CyberDex reference of the pinch, its comparison and the fit are computed here.':'本机计算接触事件和片段，生成捏取参考动作，并完成对比和参数拟合。',
 'Limitations':'当前限制','2 steps have no policy yet: light the candles and aim at the base.':'点燃蜡烛和对准底座这两步仍没有可用策略。',
 'The friction estimate comes from a single recorded grasp.':'摩擦系数根据一次抓取录像拟合。',
 "With the hand model's own friction, the replayed pinch does not lift the piece.":'使用手模型的默认摩擦系数回放时，未能捏起物体。',
 'The gloves record contact timing. Contact forces come from simulation.':'手套记录接触时刻，接触力来自仿真。',
 'Five of the six scene types are coming soon. No recording is filed under them yet.':'6 类场景中，另 5 类暂无录制。',
 'Terminology':'术语对照','Human PPU: episode replay':'真人 PPU · 片段回放','Annotation, Real2Sim':'动作标注、从现实到仿真','Measurement: Diag, Eval':'测量、诊断和评测','Policies from references':'从参考动作学习 Policy','Experience Memory':'经验记忆',
 'Opening recording…':'正在载入录制…','Recording preview unavailable':'无法预览录制','Open this step in the chain':'对比这一步的真人动作与机器人动作','Run':'运行记录','Compare with recording →':'对照原片 →','Inspect recorded steps →':'查看录制步骤 →',
 'Choose an object and test a grip against 20 simulated conditions.':'选一个物体，看看同一种抓法在 20 种仿真条件下能成功几次。',
 '20 TESTS':'20 次测试','Physics simulation · Local board':'物理仿真 · 本机榜','Pick up the bottle cap':'拿起瓶盖','Find a stable grip on a small object. Select the fingers, reach and squeeze.':'选择抓法、手指伸入深度和闭合量，试着稳稳拿起这个小物体。',
 'Pick up the bottle':'抓起瓶子','Test whether the bottle stays in the hand. Rotation is measured separately.':'握住瓶子，保持稳定。系统会另外记录瓶子的转角。','Balance the spatula':'拿稳锅铲','Pick up the handle and keep the long end from swinging as you lift.':'握住手柄抬起锅铲，尽量别让铲头晃动。',
 'Test this grip →':'开始抓取测试 →','Object library →':'查看物体库 →','How to score':'怎样算成功？','Lift at least 96 mm and clear the table.':'物体离开桌面，抬升至少 96 毫米。','Hold for 1 second with less than 10 mm drift.':'持稳 1 秒，物体相对手的漂移小于 10 毫米。','Finish with relative speed below 20 mm/s.':'结束时，物体相对手的速度低于 20 毫米/秒。',
 'How are grips ranked?':'怎样排名？','Each object has a separate board. Scores count stable holds over 4 frictions × 5 starts. Rotation ≤30° is a second metric. These trials isolate pickup and holding from the original recording.':'每个物体单独排名。4 档摩擦系数各测 5 个起点，按持稳次数排名，另列转角不超过 30° 的持稳次数。这里仅测试拿起和持稳，不评原片的完整任务。',
 'New here? Start with Pinch':'第一次来？从 Pinch 开始','Compare two grips, let Codex improve one, and enter a local leaderboard.':'比较两种抓法，让 Codex 改进其中一种，再参加本机排名。','Last Codex run →':'上次 Codex 的成绩 →','Try Pinch →':'试试 Pinch →','Collection':'任务分类','Select a task':'选择任务',
 'Five whole-body tasks · 300 selected simulation demonstrations':'5 项全身任务，300 条筛选后的成功仿真示范','Demonstrations · Ranking pending':'示范已开放 · 暂未开榜',
 'Pick up the lighter, light all three candles in order, then put it back.':'拿起点火枪，按顺序点燃三根蜡烛，再把点火枪放回原处。','Watch demonstration →':'观看示范 →','Dataset ↗':'数据集 ↗','What the task checks':'验收条件','Pick up from the table, then adjust the grip.':'从桌上拿起点火枪，在手中调整握姿。','Light 3 → 2 → 1. Check sustained flame.':'按 3 → 2 → 1 的顺序点燃，检查火焰是否持续。','Return within 14 mm and 12°, then release.':'放回误差不超过 14 毫米和 12°，然后松手。','What is needed for a leaderboard?':'开榜还缺什么？',
 'Support both armrests, lift the chair and set it down at the target.':'双手托住扶手，把椅子抬起并放到指定位置。','Support both sides throughout the lift.':'抬升时双侧扶手都要持续受到支撑。','Pull to the target without tipping.':'拉到目标位置，避免倾倒。','Set down and release.':'放稳后松手。',
 'Move the stack onto the table, separate the red box, sit, move the glue gun and open the lid.':'把整摞盒子搬上桌，取下红盒，坐下后移开胶枪并打开盒盖。','Carry three empty boxes together.':'一次搬动三个叠放的空盒。','Separate the red box and clear the lid.':'取下红盒，为开盖留出空间。','Avoid moving nearby objects.':'避免碰动周围物体。',
 'Pass the bottle between hands and fill glass B, then glass A.':'双手交接酒瓶，先倒 B 杯，再倒 A 杯。','Left hand pours B, then right hand pours A.':'左手倒 B 杯，右手倒 A 杯。','Target one third of each glass, within ±10%.':'每杯目标为可用容量的三分之一，允许相对误差 ±10%。','Spill at most 5 mL and put the bottle down.':'总洒出量不超过 5 毫升，最后放稳酒瓶。',
 'Stay seated. Hold the lighter, press and release its trigger, then pull back.':'保持坐姿，握住点火枪，扣下扳机并松开，再把枪口移开。','Use the index finger on the trigger.':'用食指扣压扳机。','Still holding the tool, withdraw at least 50 mm.':'保持握枪，枪口撤离至少 50 毫米。','Check for 2 seconds of independent burning.':'蜡烛须独立燃烧至少 2 秒。',
 'Requires the original contact and flame models, a layout reset and an executable judge.':'需要原版接触和火焰模型、场景复位接口及可执行的判分程序。','Target and tilt thresholds are pending. The distances in these examples describe successful demonstrations.':'落点和倾角阈值待确定。示范中的移动距离仅供参考。','The evaluator needs clearance and disturbance limits plus the original collision models.':'需要原版碰撞模型、最小间隙和周围物体的允许位移。','Volume is estimated in simulation. New runs require the same volume observer and a scene reset.':'液体体积由仿真估算。新评测需使用同一套体积估算程序和场景复位接口。','Requires the full trigger, hand contact and candle state checks.':'需要完整的扳机、手部接触和蜡烛状态检查程序。'
},rules:[
 [/^(.+\.) These are selected successes\. A future board should measure complete success on unseen layouts per task\.$/,(_,msg)=>StudioLocale.t(msg)+'当前只收录了成功示范。正式榜将按每项任务在未见布局中的完整成功率排名。'],
 [/^(A[1-5]) · (\d+) demos$/,'$1 · $2 条示范'],
 [/^contact clips · (\d+) robot steps$/,'接触片段 · $1 步动作'],[/^friction ≥ (.+)$/,'摩擦系数 ≥ $1'],[/^(\d+) still open$/,'$1 步待完成'],
 [/^Compare step (\d+) →$/,'对照第 $1 步 →'],[/^Automatic pass · Peak error (.*) mm$/,'自动通过 · 最大误差 $1 毫米'],[/^Manually accepted · Peak error (.*) mm$/,'人工放行 · 最大误差 $1 毫米'],
 [/^(\d+) policies trained on a GPU, one per step, and their runs in physics simulation\.$/,'$1 个策略在 GPU 上分步训练，并在物理仿真中回放。'],
 [/^The recording does not run through in one go: (\d+) of (\d+) joins between steps still need a reset\.$/,'目前无法从头连续执行到底。$2 处衔接中有 $1 处仍需重置场景。'],
 [/^(\d+) steps · (\d+) policies · Simulation$/,'$1 个步骤 · $2 个策略 · 仿真']
]})

StudioLocale.register({enToZh:{
 'Christmas assembly · Case study':'圣诞树组装 · 研发案例','Try a three-finger pinch':'试试三指捏取','Grasp · Spin · Whole body':'抓取 · 转筷 · 全身动作','Step replays':'分步回放','Object library →':'查看物体库 →','5 Bench tasks →':'查看 5 项示范 →','Reviewed rules can guide annotation':'标注时可参考已复核的经验','Fingertip friction · single grasp':'单次抓取拟合的指尖摩擦系数','Planned motion · No trained policy':'规划动作 · 暂无可用策略','steps with trained policies':'已有训练策略的步骤','Human PPU: episode replay':'人类示范与同步采集数据','Policies from references':'根据参考动作训练控制策略',
 'Hardware':'硬件库','Grasp tests':'抓取测试','Spin a chopstick':'指间转筷','Try another task':'试试三指捏取','Compare two ways to lift the tree base and place it in a circle.':'把圣诞树底座放进目标圈，对比两种抓法的效果。','Test 20 conditions':'测 20 种条件'
},rules:[[/^(\d+) of (\d+) steps have policies\. (\d+) of (\d+) transitions work without a reset\.$/,'已训练 $1/$2 步，$3/$4 处衔接无需重置。']]})

StudioLocale.register({enToZh:{
 'From human motion to robot skills':'从真人示范到机器人技能',
 'CyberStudio brings first-person video, touch and 3D models together to teach robots physical skills.':'CyberStudio 将第一视角录像、手部触觉与三维物体模型结合起来，让机器人在仿真中学习操作。',
 'Resources':'资源','Object library':'物体库',
 'Explore physics models and interact with Christmas Cottage objects':'浏览物理模型，动手操作圣诞小屋里的物体',
 '5 demos with downloadable trajectories':'查看 5 项任务示范，下载参考轨迹',
 'Case study':'研发案例','Christmas Cottage · Multi-task Manipulation':'圣诞小屋 · 多任务操作','Christmas Cottage · step replays':'圣诞小屋 · 分步回放',
 'Record a person':'采集真人动作','Head camera and tactile gloves':'头戴相机与触觉手套同步记录','View recording':'查看录像',
 'Label the actions':'标注动作','Find contacts and split the recording':'按接触时刻切分动作','See labels':'查看标注',
 'Calibrate physics':'校准物理参数','Adjust fingertip friction to reproduce a grasp':'调整指尖摩擦，复现抓取动作','Compare grasps':'对比抓取效果',
 'Train the robot':'训练机器人','Learn a policy for each step':'逐步训练控制策略','Watch policies':'回放训练结果',
 'Review the results':'总结经验','Keep what worked for future experiments':'整理实验中的有效方法','Read findings':'查看经验',
 'Test on hardware':'真机验证','Planned':'计划中','Simulation and learning':'仿真与学习','Compare clips':'动作对照',
 'Reuse the same skills at new positions':'物体换了位置，仍可复用同一套操作技能','Fit friction':'摩擦拟合'
},rules:[
 [/^(\d+) contact clips · (\d+) steps$/,'$1 个接触片段，$2 步操作'],
 [/^(\d+) of (\d+) steps have a policy$/,'$2 步中有 $1 步已训练出策略'],
 [/^(\d+) rules from the experiment$/,'从实验中整理出 $1 条规则']
]})
