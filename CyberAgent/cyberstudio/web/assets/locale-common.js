(()=>{
const nav={
 'Grasp test':'抓取测试','Test a library object with Wuji Hand 2.2':'用 Wuji Hand 2.2 测试物体库里的物体',
 Pipeline:'总览',Data:'数据',Scribe:'标注',Physics:'物理',Mimic:'模仿',Memory:'经验库',Deploy:'部署',Docs:'手册',Challenges:'挑战',Objects:'物体库',Attributes:'抓取测试',
 'Pinch reference':'Pinch 参考动作',Try:'Try · 试做',Diagnostics:'物理诊断',Diag:'诊断',Library:'录制库',Scene:'三维场景',Annotate:'标注',Hands:'双手动作','Whole body':'全身动作',Chain:'动作衔接',Experience:'经验',Decisions:'决策',Deposits:'已收录',Workspace:'工作台',Replay:'回放',Arena:'练习榜',Pinch:'Pinch',Fit:'摩擦拟合',Slide:'滑动实验',
 'Christmas practice':'圣诞组装练习','Reference replay':'参考回放','Practice scores':'练习成绩','Friction fit':'指尖摩擦拟合','Plate slide':'餐盘滑动','Try Pinch':'试试 Pinch','Run Codex':'让 Codex 尝试','Play · Results':'Play · 评测','Local board':'本机榜','Physics tools':'物理工具','More tools':'更多工具','Object challenges':'物体挑战','Back to trial':'回到试做','Built-in search':'内置搜索','Share & history':'分享与历史'
};
const words={
 ...nav,Flow:'研发流程','in parallel with':'与之并行','The source of CyberStudio on GitHub':'在 GitHub 查看 CyberStudio 源码','The manual, at the page about this screen':'查看当前页面的使用说明','The manual: tutorials, guides and reference':'查看教程、指南与参考资料',
 'Learned side by side: each feeds the other':'物理参数校准和动作学习互相提供反馈','Scenes & recordings':'场景与录制','Contact annotation':'接触标注','Contact & calibration':'接触与参数校准','Demonstrations & policies':'示范与策略','Guides & decisions':'经验与决策','Deployment on the CyberDex hand':'CyberDex 实机部署','Deployment on the CyberDex hand · not built yet':'真机部署尚未开放','Christmas assembly':'圣诞树组装',
 'CyberData':'CyberData','CyberScribe':'CyberScribe','CyberPhysics':'CyberPhysics','CyberMimic':'CyberMimic','CyberMemory':'CyberMemory','CyberStudio home':'CyberStudio 首页',
 'CyberData · Scenes & recordings · 1 recording followed':'数据 · 已接入一条真人录制',
 'CyberScribe · Contact annotation · 39 sub-clips cut by touch, 22 steps moved onto CyberDex':'标注 · 根据接触切出 39 段，映射成 22 个机器人步骤',
 "CyberPhysics · Contact & calibration · fingertip friction fitted to the recording: 0.7 carries the piece from 6 of 9 starts; the hand model's 0.3 does not lift it":'物理 · 指尖摩擦系数拟合到 0.7 后，9 个起点有 6 个成功。使用默认值 0.3 时未能抬起。',
 'CyberMimic · Demonstrations & policies · 20 of 22 steps have a trained policy, 2 have none yet':'模仿 · 22 步中已有 20 步训练出了策略，2 步待完成。',
 'CyberMemory · Guides & decisions · 18 rules found by the agent, with steps still open':'经验库 · 已整理 18 条规则，部分步骤仍待完成。',
 'CyberStudio · Pipeline':'CyberStudio · 流程总览','Challenges · CyberStudio':'挑战 · CyberStudio','CyberStudio · CyberPhysics · Objects':'CyberStudio · 物体库',
 'Slope':'坡度','Asset':'资产','Model':'模型','Simulation':'仿真','SIMULATION':'仿真','Single condition':'单一条件','This machine':'本机',
 'Scene types and the recordings filed under them':'按场景查看相关录制','The room of the recording in 3D: the person as recorded, the room and its objects as a twin':'在三维场景中查看人物动作、房间和物体',
 'The measure of the stage: one grasp, the glove against simulated contact, touch by touch':'对比真人手套记录与仿真指尖接触','Pinch · a single condition':'在一个条件下试做捏取','Pinch · the 63-condition grid':'在 63 种条件下评测捏取策略',
 'Browse objects and recordings, inspect physical properties and download assets':'浏览物体和实录、查看物理属性、下载仿真资产','Hand attributes: named ways for a hand to take an object, each tried on every object of the package':'查看不同抓法和物体组合的试验结果',
 'The probe bench: friction, contact force and soft bodies, one material at a time':'检查材料的摩擦、接触力和软体响应','Fingertip friction, fitted at an assumed mass so that the replay carries the piece':'在假设质量下拟合能完成搬运的指尖摩擦系数',
 'The sliding friction of the plate, fitted to the frames in which it coasts, and replayed in simulation':'用餐盘自由滑动的片段拟合滑动摩擦系数并仿真回放',
 'The 22 steps of the recording as references for two CyberDex hands, and the policies learned from them':'查看双手的 22 步参考动作及训练结果','Four whole-body tasks of the same recording, replayed with planned control':'回放同一段录制中规划控制的 4 个全身动作',
 'The steps in the order of the recording: each policy against the person, and which steps run on into the next':'逐步对照真人动作，检查哪些步骤可以直接衔接','Apollo · 300 whole-body simulation demonstrations, five tasks':'Apollo · 5 项任务，300 条全身仿真示范',
 'Two CyberDex hands in 3D on the practice model, opened by the command line and the MCP tools':'通过命令行或 MCP 打开的仿真双手练习台','The recorded reference a skill of the bench learns from':'查看技能学习所用的参考动作','What each agent reached on the practice model, per skill and for the chain':'查看各 Agent 的单项与连续练习成绩',
 'Simulation results':'仿真结果','Related CyberPhysics evidence':'相关的物理实验','Related CyberMimic evidence':'相关的模仿学习结果',
 'Sends fitted contact parameters':'提供拟合后的接触参数','Gets fitted contact parameters':'使用拟合后的接触参数','Sends policy rollouts':'提供策略回放','Gets policy rollouts':'查看策略回放',
 'For the three-finger pinch: fingertip friction 0.7 or more at 50 g (hand model: 0.3). The replay then carries the piece from 6 of 9 starts; the other 3 are left for a policy.':'三指捏取 · 假设质量为 50 克，拟合指尖摩擦系数至少为 0.7，默认值为 0.3。参考动作通过了 9 个起点中的 6 个，其余 3 个需要策略修正。',
 "20 trained policies, each replayed against the person's motion. 7 of 21 joins between steps run on without a reset.":'20 个已训练策略可与真人动作逐一对比。21 处衔接中有 7 处可连续完成。',
 'Explore related challenges':'浏览相关挑战','Pinch example →':'查看捏取示例 →','Scribe ↺':'返回标注 ↺','What is kept comes back to the next annotation':'把已整理的经验用于后续标注',
 'RECORDED':'已录制','Recorded':'已录制','COMPUTED HERE':'本机计算','NOT RUN':'未运行','NOT TESTED':'未测试','UNAVAILABLE':'不可用','KEYFRAME PREVIEW':'关键帧预览','PRACTICE MODEL':'练习模型','RECORDED SIMULATION':'仿真回放','Recorded simulation':'仿真回放','SIMULATED JUST NOW':'刚刚仿真','SIMULATED JUST NOW · THIS MACHINE':'本机仿真','MEASURED ON A REAL HAND':'真机实测',
 'A motion shown pose by pose. No physics: nothing checked that the object follows.':'逐帧预览动作，尚未验证物体能否跟随。','A simplified model for practice. No physics, and the numbers are synthetic.':'简化练习模型，使用合成数据。','A physics simulation that was run earlier and is replayed. Nothing is computed now.':'正在回放之前的仿真记录。','A physics simulation run now, on this machine.':'刚刚在本机执行的物理仿真。','Measured on a physical hand. The flow is built to reach it, and no result has it yet.':'真机上的测量结果。当前尚无此类结果。',
 Cancel:'取消',Close:'关闭',Done:'完成',DONE:'完成',Passed:'通过',PASSED:'通过',Failed:'失败',FAILED:'失败',FAIL:'失败',PASS:'通过',REVIEW:'需复核',PENDING:'待完成',
 'NOT LIFTED':'未抬起',NOTHING:'暂无',RECORDED:'已录制',PLAY:'播放',Play:'播放',Pause:'暂停',Resume:'继续',Stop:'停止',Restart:'重新开始','Start over':'重新开始',Reset:'重置',Continue:'继续',Search:'搜索',Ready:'就绪',READY:'就绪',Loading:'加载中','Loading…':'加载中…','Loading...':'加载中…',
 'Playhead':'播放位置','Time':'时间','Speed':'速度','Name':'名称','Author':'作者','Source':'来源','Status':'状态','Evidence':'依据','Controls':'操作','Settings':'设置','Step':'步骤','Steps':'步骤','Result':'结果','Results':'结果','None':'无','Copy':'复制','Copied':'已复制','Unknown':'未知','Back':'返回','Save':'保存','Open':'打开','Left':'左','Right':'右','Left hand':'左手','Right hand':'右手','Hand':'手部','Grip':'抓法','Object':'物体','Target':'目标','Finger':'手指','Force':'力','Mass':'质量','Friction':'摩擦系数','Contact':'接触','Thumb':'拇指','Index':'食指','Middle':'中指','Ring':'无名指','Little':'小指','Inner palm':'掌心内侧','Center palm':'掌心','Outer palm':'掌心外侧','Palm edge':'掌缘','Palm heel':'掌根','Thumb base':'拇指根部','Palm':'手掌',
 'TRAINED POLICY':'已训练策略','PLANNED MOTION':'规划动作','PLANNED':'规划动作','Policy':'策略','Estimate':'估计值','Details':'详情','Practice':'练习','Local':'本机','History':'历史','Version':'版本','Show details':'展开详情','Hide details':'收起详情',
 'Bottle cap':'瓶盖','PET bottle':'PET 瓶','Spatula':'锅铲','Light three candles':'点燃三根蜡烛','Pull out a chair':'拉出椅子','Carry and open boxes':'搬盒开盖','Pour two glasses':'换手倒酒','Light the cake candle':'点燃蛋糕蜡烛',
 'Grasp':'抓取','Lift':'抬起','Carry':'搬运','Place':'放置','Hold':'持稳','Release':'松开','Open the Studio':'打开工作台','Open this screen':'打开此页面'
};
const names={...nav,Play:'评测',Objects:'物体库',Attributes:'抓取测试','CyberHand-Bench':'CyberHand-Bench',Manual:'手册','Handbench':'示范集',Home:'首页', 'CyberStudio':'CyberStudio','Physics/recordings':'物体库'};
const steps=['拿起电话','点燃蜡烛','移动椅子','搬运盒子','打开胶枪','把盒子拉近','打开盒盖','取出底座','取出圣诞树','取出树顶装饰','把盒子放到一边','给树涂胶','装上树顶装饰','对准底座','把树和底座接合','把盒子拿回来','把树放入盒中','合上盒盖','搬运装好的盒子','双手交接酒瓶','放回点火枪','关闭胶枪'];
const translateStep=(n,tail)=>'第 '+n+' 步 · '+steps[n-1]+(tail.includes('passed by a person')?' · 人工验收，Agent 已复核':'');
StudioLocale.register({enToZh:words,rules:[
 [/^(?:← |Back to |Return to )(.+)$/, (s,name)=>names[name]?(s.startsWith('←')?'← ':'返回')+names[name]:s],
 [/^(.+) →$/, (s,n)=>names[n]?names[n]+' →':s],
 [/^(?:Step )?(\d{1,2})(?: · |: )([a-zA-Z].*)$/, (s,n,tail)=>steps[n-1]&&/^(?:Pick up the phone|Light the candles|Move the chair|Carry the box|Glue gun|Pull the box closer|Open the lid|Take out the|Set the box aside|Glue the tree|Fit the topper|Aim at the base|Join tree and base|Bring the box back|Put the tree in|Close the lid|Move the full box|Pass the wine bottle|Put the lighter back)/i.test(tail)?translateStep(n,tail):s],
 [/^(CyberData|CyberPhysics|CyberScribe|CyberMimic|CyberMemory) views$/,(_,name)=>words[name]+'视图'],
 [/^CyberStudio · (Cyber\w+)(?: · (.+))?$/,(_,n,part)=>'CyberStudio · '+(words[n]||n)+(part?' · '+(words[part]||part):'')],
 [/^(Cyber\w+) · (Scenes & recordings|Demonstrations & policies|Contact & calibration|Contact annotation|Guides & decisions)$/,(_,n,t)=>(words[n]||n)+' · '+words[t]],
 [/^(\d+) of (\d+)$/,'$1 / $2'],[/^of (\d+)$/,'/ $1'],[/^(\d+) steps$/,'$1 步'],[/^(\d+) policies$/,'$1 个策略'],
 [/^(\d+) rules$/,'$1 条规则'],[/^(\d+) sub-clips$/,'$1 段'],[/^(\d+) of (\d+) joins$/,'$1 / $2 处衔接'],
 [/^(\d+(?:\.\d+)?) \/ (\d+(?:\.\d+)?) s$/,'$1 / $2 秒']
]});
})();

StudioLocale.register({enToZh:{'Open Scribe →':'打开标注 →','Inspect Pinch contact →':'查看 Pinch 接触 →','All challenges →':'全部挑战 →','Pinch example':'Pinch 原始标注','Session ID':'会话 ID','Changed joints':'调整过的关节','Watch the tuned grip →':'看看调整后能否拿起 →','Rotation exceeded the limit':'物体转角超限','From Motion to Control':'从动作到控制'},rules:[
 [/^Replay failure at (.+) s$/,'看第 $1 秒发生了什么'],
 [/^Run (\d+) rounds? with Codex$/,'让 Codex 试 $1 轮'],
 [/^Friction ([\d.]+) · Position (\d+) of (\d+)$/,'摩擦系数 $1 · 第 $2 个起点，共 $3 个'],
 [/^Simulate reference grip$/,'仿真 Reference 抓法']
]})

// Words shown to people describe what will happen, not the worker's internal state.
StudioLocale.register({enToZh:{
 'Technical details':'技术详情','20 tests run':'已测 20 次','Test grasp':'测试抓法','Results ready':'查看结果','View result':'查看结果',
 'Watching grip':'正在回放','Copy the motion':'Reference · 直接模仿','Adjust the grip':'Random Search · 调参',
 'A stronger grip':'比起始抓法通过更多测试','No change in score':'得分与起始抓法相同','The starting grip scored higher':'这次没有超过起始抓法',
 'In progress':'进行中','Connect to Codex':'连接 Codex','Adjust finger positions':'调整手指位置','Test 63 conditions':'测试 63 种条件','Compare scores':'比较前后成绩',
 'Runs on this computer. You can leave this page.':'任务在本机继续运行，可以离开页面。','Best result across all attempts':'最佳抓法通过的测试数',
 'Could not finish this run. Your previous results are safe.':'本次未完成，已有成绩仍保留。','Passed at 40 mm':'标准目标 40 毫米 · 通过',
 'The board retests this grip on 84 other starts.':'参加本机排名时，会换 84 个起点重新测试。','All 63 tests passed.':'全部 63 个条件都通过了。',
 'See how the tuned grip changes the outcome.':'看看调整抓法以后有什么变化。','Grid · 40 mm':'评测半径 · 40 毫米',
 'The board uses a different set of starts.':'本机榜会换一批起点。'
},rules:[
 [/^Round (\d+) of (\d+)$/,'第 $1 / $2 轮'],
 [/^Compare (\d+) rounds? with the starting grip$/,'对比起始抓法与 $1 轮结果'],
 [/^No successful grasps at friction ([\d.]+) or below\. Review a failed start to see why\.$/,'摩擦系数降到 $1 或更低时，没有一次抓取成功。可以从失败回放里找原因。'],
 [/^(\d+) of 63 conditions still fail\. Inspect a failure to plan the next attempt\.$/,'仍有 $1 种条件没有通过。查看失败回放，再决定怎么改。'],
 [/^Personal target · (\d+) mm · (Pass|Fail|on the boundary|unavailable)$/,(_,mm,v)=>'个人目标 '+mm+' 毫米 · '+({Pass:'通过',Fail:'未通过','on the boundary':'压线待复测',unavailable:'暂无结果'})[v]],
 [/^(.+) is a local trial\. (.+)$/,'$1 是本机练习。$2']
]});

StudioLocale.register({enToZh:{'CyberMemory · Object skills and research notes':'CyberMemory · 物体技能与研究记录'}});
