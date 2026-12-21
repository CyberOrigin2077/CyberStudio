import {createViewer} from './viewer/viewer.js'

const $=(sel,e=document)=>e.querySelector(sel),$$=(sel,e=document)=>[...e.querySelectorAll(sel)]
const escapeHTML=s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;').replaceAll("'","&#39;")
const h=escapeHTML
const icons={
 history:'M3 4v6h6M3.3 10a9 9 0 1 1 1.9 8M12 7v5l3 2',
 plus:'M12 5v14M5 12h14',expand:'M8 4H4v4m12-4h4v4m0 8v4h-4M8 20H4v-4',cross:'M4 4l16 16M20 4L4 20',
 play:'M7 4v16l13-8z',pause:'M6 4h4v16H6zM14 4h4v16h-4z',
 arrow:'M4 12h16m-6-6 6 6-6 6',next:'M9 5l7 7-7 7',down:'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5',
 chevron:'M6 9l6 6 6-6',check:'M4 12l5 5L20 6',x:'M5 5l14 14M5 19 19 5',
 up:'M6 18 18 6H7m11 0v11',term:'M4 5l7 7-7 7m8-1h8',book:'M4 4h12a3 3 0 0 1 3 3v13H6a2 2 0 1 1 0-4h13M4 4v14m4-9h7',
 compare:'M3 4h18v16H3ZM12 2v20M6 12h3m6 0h3',auto:'M2 6h5l2-3h6l2 3h5v14H2ZM8 13a4 4 0 1 0 8 0 4 4 0 1 0-8 0',
 reroute:'M9 4H4v5m0-5 8 8M5 20l15-15m-5 0h5v5M15 15l5 5m0-5v5h-5',
 cpu:'M5 5h14v14H5zM8 2v3m8-3v3M8 19v3m8-3v3M2 8h3m-3 8h3m14-8h3m-3 8h3M9 9h6v6H9z',
 prompt:'M4 5l6 7-6 7m8-1h8',attention:'M12 3 2 21h20ZM12 9v5m0 3v1',point:'M12 3a9 9 0 1 0 .1 0M12 9a3 3 0 1 0 .1 0',
 layer:'M2 7l10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5',reset:'M4 4v6h6M4 10a8.5 8.5 0 1 1 1 7'
}
function ic(k,n=16){return `<svg aria-hidden="true" width="${n}" height="${n}" viewBox="0 0 24 24" class="ic"><path d="${icons[k]}" ${['play','pause'].includes(k)?'fill="currentColor" stroke="none"':''}/></svg>`}
const btn=(act,txt,cls='',v='')=>`<button data-act="${act}" data-v="${h(v)}" class="${cls}">${txt}</button>`
const chips=(act,obj,current)=>`<div class="chips">${Object.entries(obj).map(([k,v])=>`<button data-act="${act}" data-v="${k}" aria-pressed="${String(current)===k}">${v}</button>`).join('')}</div>`
const opts=(o,sel)=>Object.entries(o).map(([k,title])=>`<option value="${h(k)}" ${String(sel)===k?'selected':''}>${h(title)}</option>`).join('')
const field=(key,label,body,wide=false)=>`<label class="field ${wide?'wide':''}"><span>${label}</span><span class="select"><select id="${key}">${body}</select>${ic('chevron',14)}</span></label>`
const pad=n=>String(n).padStart(2,'0'),deg=n=>Number.isFinite(n)?n.toFixed(2)+'°':'—'
const A='01_ignite',B='02_chair'
let catalog,view,twin,split=false,activeTask='all',camera='auto',fr=495,playing=false,lo=210,hi=1380,base=0,clock=0,speed=1,series='seed',run=null,folder='',pollTimer,rows=new Map(),runKey=0,animation=0,viewerToken=0,toastTimer,autoFollow=true
const windows=[],defaults=()=>({task:'all',host:'本机演练',robot:'Apollo',hand:'CyberHand',ref:catalog?.has_mj?'review':'seed',method:'event',device:'local',epochs:80,folder:'',alias:''})
let referenceTrack=null,referenceToken=0
let cfg={},dynamics=false,trajectory=null,replayError='',pairToken=0,lastResultMarkup=''
// A recipe describes a physical experiment. The source task ID alone covers several experiments.
const recipes={
 pickup:{task:A,title:'取枪与按压',label:'T2a',range:[240,426],preview:344,
   description:'在 GPU 上验证取枪与按压。范围止于 F426，尚未进入点亮窗口。'},
 press:{task:A,title:'在手承托与扣压',label:'Flow15',range:[453,667],preview:495,dt:.002,frames:300,width:89,source:'dynamics',
   description:'起点已握住工具。按压窗口 0.60 秒，检查持续承托、扣压与超行程。'},
 release:{task:A,title:'放回工具并松手',label:'释放',range:[901,1099],preview:1056,dt:.002,frames:600,width:89,source:'release',
   description:'从放置阶段开始复验 1.20 秒，检查桌面支撑、手部脱离和工具漂移。'},
 chair:{task:B,title:'双手拉椅',label:'双手协作',range:[1226,1380],preview:1256,dt:.02,frames:736,width:88,source:'chair',
   description:'复验覆盖 14.72 秒。观察两手受力、非手接触、拉出位置与撤手后的稳定性。'}
}
function recipeKey(s=cfg){
 if(s.scope==='gpu')return 'pickup'
 return Object.hasOwn(recipes,s.recipe)?s.recipe:'press'
}
const recipe=(s=cfg)=>recipes[recipeKey(s)]
const gpuRun=()=>run?.scope==='gpu'
const modes={support:'承托',index:'食指',both:'联合'}
const feedbackName=(key,setting)=>({press:modes,release:{fingers:'松指',arm:'手臂',both:'手臂与手指'},
 chair:{support:'承托',release:'撤手',both:'承托与撤手'}}[key]?.[setting]||'待选择')
const dynGoal='保持左手承托，让食指按下滑块，比较训练前后在相同扰动下的表现。'
const started=()=>!!run&&run.status==='running',trained=()=>!dynamics&&!gpuRun()&&run?.status==='done'
function alertUI(t){clearTimeout(toastTimer);$('#toast').hidden=false;$('#toast').textContent=t;toastTimer=setTimeout(()=>$('#toast').hidden=true,4500)}
async function api(path,body){
 const r=await fetch('/api/'+path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{cache:'no-store'})
 const data=await r.json()
 if(!r.ok)throw Error(data.error||'操作失败')
 return data
}
function sheet(title,html,film=false){
 stopGuide()
 pause();$('#dialogTitle').textContent=title;$('#sheet').innerHTML=html;$('#details').classList.toggle('film',film)
 if(!$('#details').open)$('#details').showModal()
 $('#sheet').scrollTop=0
}
function close(){if($('#details').open)$('#details').close();$('#sheet').replaceChildren()}
$('#details').onclose=()=>$('#sheet').replaceChildren()
$('#details').onclick=e=>{if(e.target===$('#details'))close()}
function note(label,text){return `<div class="info"><b>${label}</b><div>${text}</div></div>`}
function media(p){
 const videoFrame=referenceTrack?.frames?Math.round(referenceTrack.frames[fr]):(trajectory||referenceTrack?recipe().preview:fr)
 sheet(p?'历史分段仿真':'人体示范重建',`<iframe src="/${p?'simulation.html#'+(trajectory||referenceTrack?recipe().task:fr>=1100?B:A):'replay.html#frame='+videoFrame+'&task='+(cfg.task==='pickup'?A:cfg.task)}" title="参考画面"></iframe>`,true)}
async function createScene(){
 try{
 view=await createViewer($('#renderer'),{camera,frame:fr});$('#loading').hidden=true
 setFrame(fr)
 if(trajectory&&fr===0&&!playing&&!matchMedia('(prefers-reduced-motion: reduce)').matches&&!$('#details').open)play()
 }catch(ex){$('#loading').textContent='三维场景未能载入，可查看示范双视角。';console.error(ex)}
}
function pose(k){return rows.get(k)?.subarray((fr-lo)*81,(fr-lo+1)*81)||null}
function setFrame(n){
 fr=Math.max(lo,Math.min(hi,Math.round(n)))
 if(trajectory){
  const elapsedMs=Math.round((fr+1)*trajectory.dt*1000)
  $('#stage').textContent='留出样本  /  种子 '+trajectory.seed
  $('#counter').textContent=hi*trajectory.dt>2?(elapsedMs/1000).toFixed(2)+' s':elapsedMs+' ms'
  $('#time').value=fr
  $('#time').style.setProperty('--p',100*fr/hi+'%')
  view?.setPose(fr,trajectory[series][fr],{source:recipe().source})
  if(split)twin?.setPose(fr,trajectory.baseline[fr],{source:recipe().source})
  updateSensor()
  return
 }
 if(referenceTrack){
  const t=referenceTrack
  if(!t.qpos)return
  const source=t.key==='pickup'?'pickup':recipes[t.key].source
  const original=t.frames?.[fr]
  const stage={reach:'接近',descend:'下探',press:'推压',release:'释放',under:'下托',close:'合拢',hold:'持握',trigger:'扣压'}
  $('#stage').textContent=t.frames?(stage[t.phases[fr]]||t.phases[fr])+'  /  F'+original.toFixed(1):recipes[t.key].label+' · 同事归档'
  $('#counter').textContent=(fr/t.hz).toFixed(2)+' / '+(hi/t.hz).toFixed(2)+' s'
  $('#time').value=fr
  $('#time').style.setProperty('--p',100*fr/Math.max(1,hi)+'%')
  view?.setPose(original??recipes[t.key].preview,t.qpos[fr],{source})
  return
 }
 const win=windows.find(w=>w.first<=fr&&w.last>=fr)
 $('#stage').textContent=win?`${pad(win.num)}  /  ${win.action}`:'准备'
 $('#counter').textContent=`F${fr}  /  ${hi}`
 $('#time').value=fr
 $('#time').style.setProperty('--p',100*(fr-lo)/(hi-lo)+'%')
 view?.setPose(fr,pose(series))
 if(split)twin?.setPose(fr,null)
 $$('.chapter').forEach(b=>b.classList.toggle('on',+b.dataset.v===win?.first))
}
function updateCamera(){
 $('#camera').innerHTML=chips('camera',{auto:'跟随',wide:'全景',hand:'手部',front:'正面'},camera)
 view?.setCamera(camera);twin?.setCamera(camera)
}
function pause(){
 playing=false;cancelAnimationFrame(animation)
 $('#play').innerHTML=ic('play',18);$('#play').setAttribute('aria-label','播放')
}
function play(){
 if(referenceTrack&&!referenceTrack.qpos&&!trajectory)return
 if(playing){pause();return}
 if(fr>=hi)setFrame(lo)
 playing=true;clock=performance.now();base=fr
 $('#play').innerHTML=ic('pause',18);$('#play').setAttribute('aria-label','暂停')
 function frame(t){
  if(!playing)return
  const now=Math.floor((t-clock)/1000*speed*(trajectory?1/trajectory.dt:(referenceTrack?.hz||15625/519)))+base
  if(now!==fr)setFrame(now)
  if(now>=hi){pause();return}
  animation=requestAnimationFrame(frame)
 }
 animation=requestAnimationFrame(frame)
}
function setSourceTitle(){
 const t=series.startsWith('trial')?run.rounds[+series.slice(5)].name+' · 末轮':series==='seed'?'原始机器人参考':series==='reference'?run.actual_ref:`第 ${series} 轮 · 预测姿态`
 $('#sourceTitle').textContent=split?'原始参考 / '+t:t
 $('#originlabels').innerHTML=`<span>左 · 原始参考</span><span>右 · ${t}</span>`
}
function transport(){
 if(referenceTrack&&!trajectory){
  const t=referenceTrack, gpu=t.key==='pickup'
  const result=t.kind==='sim_replay'
  $('#sourceTitle').textContent=result?(t.development?'开发诊断':'独立复验')+' · 回合 '+(t.episode+1):gpu?(t.job?'本次训练参考':'T2a · 原始训练参考'):'同事归档 · 控制轨迹'
  $('#streams').textContent=t.qpos?t.hz+' Hz · '+t.qpos.length+' 帧':''
  $('#scope').textContent=t.qpos?(gpu?'thumb_down/candidate.npz · 训练目标，未记录滑块行程。':t.source.split('/').at(-1)+' · 本次仿真结果另行显示。'):(t.error||'正在校验对应轨迹…')
  if(t.job&&t.qpos)$('#scope').textContent=t.job+' · '+(result?(t.terminated?'仅播放至首次终止前':t.combined?'联合通过':'未联合通过'):'本次训练实际读取的轨迹，未记录滑块行程')
  $('#scope').title=t.sha256?'SHA-256 '+t.sha256:''
  return
 }
 if(dynamics&&recipeKey()!=='pickup'){dynTransport();return}
 if(gpuRun()||cfg.scope==='gpu'||(dynamics&&recipeKey()==='pickup')){
  $('#sourceTitle').textContent='取枪与按压 · 示范轨迹'
  $('#streams').innerHTML='<span class="sub">F240–426　/　示范参考</span>'
  $('#scope').innerHTML=ic('point',14)+'<span>画面仅显示原始参考。远程实验以服务器返回的记录为准。</span>'
  return
 }
 setSourceTitle()
 const model=trained()
 $('#streams').innerHTML=model?
 `<div class="runs">${[['seed','原始'],['reference','训练参考'],...run.metrics.checkpoints.map(n=>[String(n),n+' 轮'])].map(([key,text])=>`<button class="ck" data-act="epoch" data-v="${key}" aria-pressed="${key===series}">${text}</button>`).join('')}</div>${btn('split',ic('compare')+(split?'单画面':'并排'),'link')}`:
 `<span class="sub">旋转拖动 · 滚轮缩放</span>${btn('legacy','历史分段仿真 '+ic('up',14),'link')}`
 $('#scope').innerHTML=ic('point',14)+`<span>${model?'机器人显示所选轮次的预测或参考姿态，物体沿示范移动。':'机器人与物体沿参考轨迹移动。'}尚未验证物理任务成功。</span>`
}
async function setCompare(on){
 split=on;$('#viewport').classList.toggle('split',split);$('#compare').hidden=!on;$('#originlabels').hidden=!on
 if(on&&!twin){twin=await createViewer($('#compare'),{camera,frame:fr})}
 setFrame(fr);transport()
}
async function chooseModel(k){
 if(k==='seed'&&split)await setCompare(false)
 const token=++viewerToken
 if(!rows.has(k)&&k!=='seed'){
  if(run.remote)throw Error('交接文件缺少该项数据。')
  const res=await fetch(folder+k+'.bin')
  if(!res.ok)throw Error('没有找到此轮回放')
  const points=new Float32Array(await res.arrayBuffer())
  if(points.length!==(hi-lo+1)*81)throw Error('姿态数量不符合任务范围')
  if(token!==viewerToken)return
  rows.set(k,points)
 }
 series=k;setFrame(fr);transport();updateGraphPoint()
}
function stageTask(t,reset=true){
 activeTask=t;[lo,hi]=catalog.ranges[t];$('#time').min=lo;$('#time').max=hi
 const slice=windows.filter(w=>w.first>=lo&&w.last<=hi)
 $('#ticks').innerHTML=slice.slice(1).map(w=>`<i style="left:${(w.first-lo)/(hi-lo)*100}%"></i>`).join('')
 $('#goal').textContent=catalog.titles[t]
 if(reset){pause();setFrame(t===B?1256:t==='pickup'?344:495)}
 if(!run){
   $('#phase').textContent='F501　 /　参考准备 · 运动学模仿'
   $('#below').innerHTML=`<div class="pathCard box"><div class="row"><h3>动作路径</h3><span class="sub">${slice.length} 段 · ${hi-lo+1} 帧</span></div>
   <div class="chapters">${slice.map((w,i)=>btn('jump',`<em>${pad(i+1)}</em><span>${w.action}</span><time>F${w.first}</time>`,'chapter',w.first)).join('')}</div></div>`
   setFrame(fr)
 }
 transport()
}
async function stagePreview(s,job='',episode=0){
 pause()
 const request=++referenceToken
 if(s.scope==='kinematic'){stageTask(s.task);return}
 const key=recipeKey(s), experiment=recipes[key]
 activeTask=experiment.task
 referenceTrack={key}
 $('#renderer').style.visibility='hidden'
 $('#time').disabled=true
 $('#time').ariaLabel='参考采样序号'
 $('#ticks').innerHTML=''
 $('#stage').textContent='校验参考'
 $('#counter').textContent='—'
 transport()
 try{
  const t=await api(job?'gpu-track/'+run.id+'/'+job+'/'+episode:'reference/'+key)
  t.job=job
  if(request!==referenceToken||trajectory)return
  const gpu=key==='pickup'
  const shape={pickup:[423,88,50],press:[300,89,500],release:[600,89,500],chair:[737,88,50]}[key]
  if(job&&t.kind==='sim_replay'){
   if(t.qpos.length<1||t.qpos.length>423||t.episode!==episode)throw Error('复验回合不符')
   shape[0]=t.qpos.length;shape[1]=89
  }
  if(t.key!==key||t.hz!==shape[2]||t.qpos?.length!==shape[0]||!t.qpos.every(x=>x.length===shape[1]&&x.every(Number.isFinite))||
     (gpu&&(!['training_reference','sim_replay'].includes(t.kind)||t.frames?.length!==shape[0]||t.phases?.length!==shape[0])))throw Error('实验参考与采样时钟不符')
  referenceTrack=t;lo=0;hi=t.qpos.length-1
  $('#time').min=lo;$('#time').max=hi;$('#time').disabled=false
  if(hi===0)$('#time').disabled=true
  setFrame(gpu?0:({chair:414,press:166,release:142}[key]))
  transport()
  $('#renderer').style.visibility=''
 }catch(error){
  if(request!==referenceToken||trajectory)return
  referenceTrack={key,error:error.message}
  $('#stage').textContent='参考不可用'
  transport()
 }
}
function settings(){
 $('#new').hidden=true
 $('#sessionType').textContent='本机实验库'
 $('#controls').innerHTML=`<div class="pad config">
 <div class="row host"><b>${ic('term',18)} 运行</b>${chips('host',{'本机演练':'本机演练','Claude Code':'Claude Code','Codex':'Codex'},cfg.host)}</div>
 <p class="hint" id="modeText"></p>
 <div class="command"><span>${ic('prompt',17)}</span><textarea rows="2" aria-label="研究指令" maxlength="150" id="prompt">${h(cfg.prompt)}</textarea>${btn('match','↵','match')}</div>
 <div class="row label"><b>任务范围</b><button class="link quiet" data-act="about">素材说明 ${ic('up',13)}</button></div>
 <div class="tasks">${[['all','完整路径','组合'],[A,'点火与放回','01'],[B,'双手拉椅','02']].map(([id,t,k])=>`<button data-act="task" data-v="${id}" aria-pressed="${cfg.task===id}"><small>${k}</small><span>${t}</span></button>`).join('')}</div>
 <div class="fields">
 ${field('robot','机器人',opts({Apollo:'Apollo'},'Apollo'))}
 ${field('hand','灵巧手',opts({CyberHand:'CyberHand'},'CyberHand')+'<option disabled>Wuji · 待接入</option><option disabled>灵心巧手 · 待接入</option>')}
 </div><div class="hint micro">模型以交付清单为准 · 自研双手</div>
 <div class="fields">
 ${field('ref','参考轨迹',opts(catalog.references,cfg.ref))}
 ${field('method','训练方法',opts(catalog.methods,cfg.method))}
 ${field('epochs','训练轮次',opts({40:'40 轮',80:'80 轮',120:'120 轮'},cfg.epochs))}
 ${field('device','计算环境',opts(catalog.devices,cfg.device))}
 </div>
 <div id="remote" ${cfg.device==='server'?'':'hidden'}>
 <div class="fields"><label class="field"><span>SSH 主机别名</span><input id="alias" placeholder="lab-gpu" autocomplete="off" value="${h(cfg.alias)}"></label><label class="field"><span>服务器工作目录</span><input id="folder" placeholder="/work/f501" autocomplete="off" value="${h(cfg.folder)}"></label></div>
 <p class="hint">只生成离线训练包。无需密码，不会自动连接或发送数据。</p></div>
 <div class="explain" id="explain"></div>
 <button class="primary start" data-act="start"></button>
 ${catalog.gpu_bundle?btn('gpu','取枪短程强化学习 · GPU 交接 '+ic('up',14),'link gpuEntry'):''}
 </div>`
 $('#headAction').innerHTML=btn('start','','primary start')
 $('#prompt').onkeydown=ev=>{if(ev.key==='Enter'&&!ev.shiftKey&&!ev.isComposing){ev.preventDefault();match().catch(ex=>alertUI(ex.message))}}
 $('.match')?.setAttribute('aria-label','匹配任务')
 $$('.config select,.config input').forEach(el=>el.onchange=()=>{cfg[el.id]=el.id==='epochs'?+el.value:el.value;settingsHint()})
 settingsHint();stageTask(cfg.task)
 $('#review').innerHTML=`<div class="row tail"><div><h3>同事的原始实验是怎样跑的？</h3><p>从第一次 IK 到短程强化学习，分别查看失败数据与分段控制回放。</p></div>${btn('history','打开历史实验 '+ic('arrow'),'outline')}</div>`
}
function settingsHint(){
 if(dynamics){dynHint();return}
 const real=cfg.host!=='本机演练'
 $('#device').disabled=real
 if(real){$('#device').value='local';cfg.device='local'}
 $('#remote').hidden=cfg.device!=='server'
 $('#ref').disabled=cfg.device==='server'
 $('#modeText').textContent=real?'生成本次终端命令 · 由你启动并授权宿主':'使用平台工具执行固定示例，免登录，不调用模型'
 $('#explain').textContent=cfg.device==='server'?'离线包使用原始机器人种子，不包含本机几何编辑。':real?'任务与预算交给宿主。它根据观察选择下一步。':(cfg.ref==='review'?(catalog.has_mj?'先诊断，局部复测通过后才保留候选。':'无 MuJoCo，直接学习原始种子。'):'保持原始种子，建立对照。')+(cfg.method==='event'?'接触窗口的训练权重为 3 倍。':'对所有训练帧等权拟合。')
 $$('.start').forEach(b=>b.innerHTML=(real?'获取启动命令':cfg.device==='server'?'生成交接包':'运行演练')+ic('arrow'))
}
function pick(task,resetText=true){
 cfg.task=task
 if(resetText)cfg.prompt=$('#prompt').value=catalog.prompts[task]
 $$('[data-act=task]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.v===task)))
 stageTask(task)
}
async function match(){
 const text=$('#prompt').value.trim()
 if(!text)throw Error('先写下想做的任务')
 const res=await api('match',{text})
 if(!res.task){$('#prompt').focus();throw Error('暂时支持取枪、点火、放回与拉椅，请换一种描述。')}
 cfg.prompt=text;pick(res.task,false);alertUI('已选择 · '+catalog.titles[res.task]);return true
}


function elapsed(r){return (r.elapsed||0).toFixed(1)+' s'}
function lineEvent(e,extra=''){
 return `<button class="event ${h(e.tag)} ${extra}" data-act="event" data-v="${h(e.no)}"><i>${ic(e.tag==='return'?'reroute':e.tag==='alert'?'attention':e.tag==='warn'?'point':'check',13)}</i><div><div class="row"><em>${h(e.role_name)}</em><time>+${elapsed(e)}</time></div><b>${h(e.title)}</b>${extra==='last'?`<p>${h(e.text)}</p>`:''}${e.skill||e.lesson?`<small>${e.skill?ic('layer',12)+h(e.skill_name):''}${e.lesson?ic('book',12)+' 经验 v'+e.lesson.version:''}</small>`:''}</div>${ic('next',13)}</button>`
}
function renderRun(){
 const done=trained(),pending=started(),failed=['error','stopped'].includes(run.status)
 const prepared=run.status==='prepared'
 $('#new').hidden=false
 $('#phase').textContent=pending?'训练实验　/　执行中':prepared?'服务器交接　/　等待运行':failed?'训练实验　/　已中止':(run.remote?'已导入　/　':'本机实验　/　')+run.id
 $('#sessionType').textContent=run.origin==='mcp'?'MCP 工具回执':run.origin==='demo'?'规则演练':'离线交接'
 $('#headAction').innerHTML=done?btn('export',ic('down')+' 下载策略','primary'):pending?`<span class="progresslabel"><i></i> ${elapsed(run)}　运行中</span>`:prepared?`<a class="primary" download href="${folder}handoff.zip">${ic('down')} 训练包</a>`:btn('retry','重新配置','primary')
 const events=run.events||[],prior=$('.feed'),distance=prior?prior.scrollHeight-prior.clientHeight-prior.scrollTop:0
 const progress=['route','diagnose','revise','train','audit','memory'],current=progress.indexOf(events.at(-1)?.phase)
 $('#controls').innerHTML=`<div class="pad runhead"><div class="row"><b class="strong">${ic('term')} CyberAgent</b><span class="hint">${h(cfg.host)} · ${run.origin==='mcp'?'MCP':'CPU'}</span></div><p>“${h(cfg.prompt)}”</p>
 ${run.origin==='mcp'?'<p class="hint">平台委派 '+Object.keys(run.delegations||{}).length+' 条 · 回报 '+Object.keys(run.reports||{}).length+' 条<br>'+(run.host_observations?.length?'宿主观测到 '+new Set(run.host_observations.map(i=>i.agent)).size+' 个子代理实例':'暂无子代理启停或线程元数据')+'</p>':''}
 <div class="progress">${['分派','诊断','回溯','训练','复核','留存'].map((t,i)=>`<span class="${events.some(e=>e.phase===progress[i])?'lit':''} ${current===i?'now':''}">${t}</span>`).join('')}</div></div>
 <div class="feed">${events.map((e,i)=>lineEvent(e,i===events.length-1?'last':'')).join('')}${pending?'<div class="thinking"><i></i> 等待下一项回执</div>':''}</div>
 <div class="row toolbar">${btn('runtrace','查看全部 '+events.length+' 条','link')}${btn('history','历史实验 '+ic('up',14),'link')}</div>`
 const feed=$('.feed')
 feed.onscroll=()=>{autoFollow=feed.scrollTop+feed.clientHeight>=feed.scrollHeight-40}
 feed.scrollTop=autoFollow?feed.scrollHeight:Math.max(0,feed.scrollHeight-feed.clientHeight-distance)
 if(gpuRun()){gpuResult();return}
 if(dynamics){dynResult();return}
 $('#below').innerHTML=done?graph():prepared?handoff():failed?`<div class="box block">${h(run.error||run.conclusion)}</div>`:liveState()
 $('#review').innerHTML=done?comparison():''
}
function liveState(){
 let e=run.events.at(-1)
 return `<div class="box block live"><div class="overline">${ic('cpu')} ${h(e?.role_name||'CyberAgent')}  /  本机计算</div><h3>${h(e?.title||'准备实验')}</h3><p>${h(e?.text||cfg.prompt)}</p></div>`
}
function graph(){
 const m=run.metrics,arr=run.history,final=m.final
 const high=Math.max(1,...arr.map(d=>d.holdout_deg))
 const points=arr.map(d=>`${d.epoch/m.epochs*760},${98-90*Math.log1p(d.holdout_deg)/Math.log1p(high)}`).join(' ')
 const curve=arr.map(d=>`${d.epoch/m.epochs*760},${98-90*Math.log1p(d.train_deg)/Math.log1p(high)}`).join(' ')
 return `<div class="box graph block"><div class="row"><h3>${run.rounds?.length>1?'保留轮次 · ':''}学习曲线</h3><span class="hint">${m.train_frames} 训练帧　${m.holdout_frames} 留出帧</span></div>
 <div class="figures"><div>初始误差<strong>${deg(m.first.holdout_deg)}</strong></div><div>留出帧误差<strong class="mint">${deg(final.holdout_deg)}</strong></div><div>交互窗口<strong>${deg(final.event_deg)}</strong></div></div>
 <div class="plot"><svg viewBox="0 0 760 105" preserveAspectRatio="none" aria-label="逐轮关节平均绝对误差"><path d="M0 10H760M0 54H760M0 98H760" stroke="#2a453b" stroke-dasharray="2 5"/><polyline points="${curve}" fill="none" stroke="#d7ad6e" stroke-width="1.8" vector-effect="non-scaling-stroke"/><polyline points="${points}" fill="none" stroke="#70ecb3" stroke-width="2.6" vector-effect="non-scaling-stroke"/></svg><div id="cursor"></div><div id="tooltip"></div></div>
 <div class="row legends"><span>0</span><span class="mint">● 留出　<span class="gold">● 训练</span></span><span>${m.epochs} 轮</span></div>
 <p class="hint">同一条示范内留出部分帧，计算 74 个关节的平均绝对误差。曲线采用 log(1 + 误差) 纵轴，数值为角度。</p>
 <div class="row graphFoot">${btn('method','训练与评测口径 '+ic('up',14),'link')}${run.remote?'':`<a class="link" href="${folder}metrics.json" download>逐轮数据 ${ic('down',14)}</a>`}</div>
 </div>`
}
function updateGraphPoint(n=Number(series)){
 if(!$('#cursor')||!trained())return
 if(!Number.isFinite(n))n=run.metrics.epochs
 const a=run.history.find(p=>p.epoch===n)||run.history.at(-1)
 const pc=100*a.epoch/run.metrics.epochs
 $('#cursor').style.left=pc+'%';$('#tooltip').style.left=Math.min(76,Math.max(0,pc-12))+'%'
 $('#tooltip').textContent=`${a.epoch} 轮 · ${deg(a.holdout_deg)}`
}
function bindPlot(){
 const plot=$('.plot')
 if(!plot)return
 const pos=e=>Math.min(run.metrics.epochs,Math.max(0,Math.round((e.clientX-plot.getBoundingClientRect().x)/plot.clientWidth*run.metrics.epochs)))
 plot.onpointermove=e=>updateGraphPoint(pos(e))
 plot.onpointerleave=()=>updateGraphPoint()
 plot.onclick=e=>{const n=pos(e);chooseModel(String(run.metrics.checkpoints.reduce((a,b)=>Math.abs(a-n)<Math.abs(b-n)?a:b)))}
 updateGraphPoint()
}
function mark(n){return n==null?'未知':'F'+n}
function comparison(){
 const repairs=Object.entries(run.repairs)
 let details=repairs.map(([k,d])=>{
   const isA=k===A,orig=d.before,after=d.after
   const from=isA?mark(orig.events.index_on_slider):orig.counts.leg_push+' 帧'
   const to=isA?mark(after.events.index_on_slider):after.counts.leg_push+' 帧'
   const predicted=run.predicted[k]
   const val=isA?mark(predicted?.index_on_slider?.frame):(predicted?.leg_push?.status==='clear'?'未检出':mark(predicted?.leg_push?.frame))
   const focus=isA?orig.events.index_on_slider:orig.events.leg_push
   return `<article class="box block fix"><div class="row"><span class="overline">${isA?'01 / 连续触滑块起点':'02 / 腿部触椅'}</span><span class="hint">${d.accepted?'局部已采纳':'已回滚'}</span></div>
   <div class="change"><strong>${from}</strong>${ic('arrow',24)}<strong class="mint">${to}</strong><small>修改参考后</small></div><p>${h(d.reason)}</p>
   <div class="verdict">重建轨迹复检 · ${isA?'连续接触':'首次触椅'} ${h(val)}${run.remote?'（服务器结果未复检）':''}</div>
   <div class="row">${btn('inspect','在画面查看 '+ic('up',14),'link',focus||d.window[0])}${btn('repair','复验细节 '+ic('next',14),'link',k)}</div></article>`
 }).join('')
 const rounds=run.rounds||[]
 const trial=rounds.length>1?`<div class="box block trials"><h3>为什么又训练了一轮？</h3><p>${h(run.retry_reason)}</p>${rounds.map((t,i)=>`<div class="trial row"><span>0${i+1}　${h(t.name)}</span><b>${deg(t.error)}</b><span>${h(t.note)}</span>${btn('trial',t.chosen?'看保留版':'看对照版','link',i)}</div>`).join('')}<p class="hint">按原来的事件规格复测，保留的版本仍需独立物理验证。</p></div>`:''
 return `${evidenceCheck()}<div class="sectionTitle"><h2>回溯与复验</h2><p>参考轨迹改好后，还要检查模型有没有学到。</p></div>
 ${details?`<div class="fixes">${details}</div>`:'<div class="box block">本次使用原始机器人参考，没有应用局部候选。</div>'}
 ${trial}
 <div class="row tail"><div><h3>下一步 · 动力学验收</h3><p>把姿态目标交给控制器，核验接触力、扳机行程、物体支撑和撤手稳定性。</p></div>${btn('legacy','看历史仿真 '+ic('up',14),'outline')}</div>`
}
function handoff(){
 return `<section class="block box"><h3>训练包已准备</h3><p>${h(cfg.alias)}　/　${h(cfg.folder)}</p>
 <p>本机保留所有材料，尚未联网。将交接包放到你授权的服务器并解压，在该目录执行 <code>python train.py</code>。需要 Python 3.11+ 和 NumPy。</p>
 <p>下载权重 <code>results/policy.npz</code>。选择 <code>results/return.json</code> 即可在本页对比各轮姿态。</p>
 <div class="row"><a class="link" download href="${folder}handoff.zip">训练包 ${ic('down')}</a><label class="outline">载入返回结果<input type="file" hidden id="upload" accept=".json"></label></div></section>`
}
function importReturn(data){
 const c=run.config,m=data.metrics,frames=hi-lo+1
 if(!Number.isSafeInteger(m.parameter_count)||typeof m.split!=='string'||typeof m.metric!=='string')throw Error('返回文件元数据无效')
 if(data.job.run!==run.id||m.task!==c.task||m.epochs!==c.epochs||m.method!==c.method||m.start!==lo||m.end!==hi||data.history.length!==c.epochs+1)throw Error('结果与当前实验不匹配')
 if(!Array.isArray(m.checkpoints)||m.checkpoints.length>10||m.checkpoints.some(x=>!Number.isInteger(x)||x<0||x>c.epochs)||!m.checkpoints.includes(c.epochs))throw Error('检查点不完整')
 const ints=[m.train_frames,m.holdout_frames,m.epochs]
 if(!ints.every(Number.isInteger)||!data.history.every((p,i)=>p.epoch===i&&Number.isFinite(p.holdout_deg)&&Number.isFinite(p.train_deg)))throw Error('缺少逐轮测量')
 function unpack(b64){
  const u=Uint8Array.from(atob(b64),c=>c.charCodeAt(0)),arr=new Float32Array(u.buffer)
  if(arr.length!==81*frames||!arr.every(n=>Number.isFinite(n)&&Math.abs(n)<100))throw Error('回放姿态数据错误')
  return arr
 }
 const imported=new Map([['reference',unpack(data.reference)]])
 for(const k of m.checkpoints)imported.set(String(k),unpack(data.predictions[k]))
 rows=imported
 run={...run,remote:true,status:'done',metrics:m,history:data.history,rounds:[]}
 renderRun();guidePanel();bindPlot();chooseModel(String(m.epochs));alertUI('只在浏览器内读取了实验结果')
}
async function start(){
 if(run)return
 if(cfg.host!=='本机演练'){openHost();return}
 if($('#prompt').value.trim()!==cfg.prompt)await match()
 for(const key of ['folder','alias'])cfg[key]=$('#'+key).value.trim()
 if(cfg.device==='server'&&(!cfg.alias||!cfg.folder)){alertUI('请填写主机别名和服务器工作目录');$('#alias').focus();return}
 $$('.start').forEach(b=>b.disabled=true)
 try{const result=await api('start',cfg);location.hash='run/'+result.id}
 catch(ex){$$('.start').forEach(b=>b.disabled=false);throw ex}
}
// Session URLs never infer an owner from the most recent experiment.
const sessionId=/^studio-\d{4}-\d{6}-[a-f0-9]{6}$/
const runId=/^\d{4}-\d{6}-[a-f0-9]{6}$/
const cliScopes={dynamics:'动力学实验',kinematic:'参考准备',gpu:'T2a · GPU 强化学习'}
const cliTasks={all:'点火、放回与拉椅',[A]:'点火与放回',[B]:'双手拉椅'}

function cliNotice(title,description,icon='term'){
 if($('#cliStatus').textContent===title&&$('#cliHint').textContent===description)return
 $('#cliStatus').textContent=title
 $('#cliHint').textContent=description
 $('.cliIcon').innerHTML=ic(icon,19)
}
function cliGPU(study){
 const el=$('#gpuStudy')
 el.hidden=!study?.id
 if(el.hidden){
  cliNotice('等待研究目标','在终端输入目标，由研究团队选择评测、训练或复验。收到作业回执后在此更新。')
  return
 }
 const stage={base:'Base 训练',base_check:'Base 复验',contact:'Contact 训练',contact_check:'Contact 复验',...gpuActions}
 const state={running:'运行中',completed:'已完成',failed:'已失败',interrupted:'等待终端接续'}
 const stats=[]
 if(Number.isFinite(study.iteration))stats.push('迭代 '+study.iteration)
 if(Number.isFinite(study.sim_steps))stats.push(study.sim_steps.toLocaleString('zh-CN')+' 仿真步')
 const result=study.result
 const valid=r=>Number.isInteger(r?.n)&&r.n>0&&Number.isInteger(r.combined)&&r.combined>=0&&r.combined<=r.n
 const complete=study.status==='completed'&&valid(result?.base)&&valid(result?.contact)&&Number.isFinite(result?.delta_pp)
 const table=complete?'<table><thead><tr><th>复验</th><th>持枪并扣压通过</th></tr></thead><tbody>'+
  ['base','contact'].map(k=>'<tr><th>'+({base:'Base',contact:'Contact'})[k]+'</th><td>'+result[k].combined+' / '+result[k].n+'</td></tr>').join('')+
  '</tbody></table><p>Contact 相对 Base　'+(result.delta_pp>0?'+':'')+fmtValue(result.delta_pp,2)+' 个百分点</p>':''
 const card='<div class="gpuLine"><b>'+h(stage[study.stage]||'GPU 作业')+'</b><span>'+h(state[study.status]||'待确认')+'</span></div>'+
  (stats.length?'<p>'+stats.join('　·　')+'</p>':'')+table+'<code>'+h(study.id)+'</code>'
 if(el.innerHTML!==card)el.innerHTML=card
 cliNotice('GPU 作业'+(state[study.status]||'状态待确认'),
  study.status==='failed'?'请回到终端检查本次作业。网页不会重新提交。':'本会话的 T2a 作业只覆盖取枪与按压，不包含三烛点亮。','cpu')
}
const gpuActions={probe:'开发诊断 · 保留独立复验','train-base':'基础奖励训练','train-contact':'接触奖励训练',eval:'既有策略评测',recheck:'训练后复验'}
const gpuStates={partial:'中断 · 已恢复检查点',reserved:'已登记，待确认',running:'运行中',completed:'已完成',succeeded:'已完成',done:'已完成',failed:'失败',interrupted:'等待重新查询',submitted:'已提交',launch_requested:'已请求启动',pending:'等待回执',error:'已中止',blocked:'阻塞'}
function gpuCard(j){
 const terminal=['completed','succeeded','done','partial'].includes(j.status)
 const name=gpuActions[j.action]||'作业'
 const meta=[]
 if(j.spec?.target)meta.push(({resume:'继续训练',fork:'分支热启动',initial:'V17 热启动'}[j.spec.mode]||'训练')+' · '+j.spec.start+' → '+j.spec.target+' 轮')
 if(Number.isInteger(j.iteration))meta.push((terminal?'检查点 ':'日志迭代 ')+j.iteration)
 if(Number.isInteger(j.sim_steps??j.summary?.steps))meta.push(numberText(j.sim_steps??j.summary.steps)+(terminal&&j.spec?' 仿真步':' 日志仿真步'))
 const checkpoint=j.summary?.checkpoint_sha256
 const points={actor_500:'500 轮',actor_3000:'3000 轮',model_5500:'5500 轮',trained:'新策略'}
 const entries=Object.keys(points).filter(k=>Number.isInteger(j.summary?.[k]?.n))
 const measurements=terminal&&entries.length?`<table><thead><tr><th>策略</th><th>完成</th><th>持握</th><th>有效扣压</th><th>联合通过</th></tr></thead><tbody>
   ${entries.map(k=>{
    const row=j.summary[k]
    return `<tr><th>${points[k]}</th>${['completed','held','index_press_while_held','combined'].map(field=>`<td>${numberText(row[field])} / ${row.n}</td>`).join('')}</tr>`
   }).join('')}</tbody></table>`:''
 return `<article class="jobRow"><div class="row"><b>${h(name)}</b><span class="${terminal?'mint':'gold'}">${h(gpuStates[j.status]||j.status||'待确认')}</span></div>
 ${meta.length?`<p>${h(meta.join(' · '))}</p>`:''}
 ${j.reason?`<p>${h(j.reason)}</p>`:''}
 ${j.error?`<p class="gold">${h(j.error)}</p>`:''}
 ${j.status==='interrupted'?'<p class="gold">等待终端恢复连接。请保留原作业编号。</p>':''}
 ${j.status==='failed'?'<p class="gold">未获有效结果，请核对终端日志与失败回报。</p>':''}
 ${j.parent?`<code>来源 · ${h(j.parent)}${j.spec?.source_iteration?` · 第 ${j.spec.source_iteration} 轮`:''}</code>`:''}
 ${measurements?`<div class="jobTable">${measurements}</div>`:''}
 ${terminal&&checkpoint?`<p>已收到训练权重摘要。策略表现以独立复验为准。</p><code>SHA-256 ${h(checkpoint)}</code>`:''}
 ${terminal&&j.spec&&checkpoint?`<div class="row">${btn('gpuTrack','查看训练参考','link',j.id)}</div><code>cyberstudio studio gpu fetch ${h(j.id)}</code>`:''}
 ${terminal&&j.spec&&j.parent&&measurements?`<div class="row">${btn('gpuTrack','播放仿真结果','link',j.id)}<select aria-label="回合编号" id="ep-${h(j.id)}">${Array.from({length:32},(_,k)=>`<option value="${k}">回合 ${k+1}${j.summary.trained.combined_ids.includes(k)?' · 联合通过':''}</option>`).join('')}</select></div>`:''}
 ${j.id?`<code>作业 ${h(j.id)}</code>`:''}
 ${j.memory_id?`<code>记忆 ${h(j.memory_id)}</code>`:''}</article>`
}
function gpuResult(){
 const jobs=run.gpu?.jobs||[],budget=run.gpu?.budget
 const label=[cfg.server,cfg.gpu!=null?'GPU '+cfg.gpu:''].filter(Boolean).join(' · ')
 $('#goal').textContent=recipes.pickup.title
 $('#phase').textContent='T2a　/　远程强化学习　/　'+(label||run.id)
 const latest=jobs.at(-1)
 const paused=run.session_state==='returned'&&started()
 const running=paused?'已离开终端 · 可接续':latest&&started()?gpuStates[latest.status]:''
 if(started())$('#headAction').innerHTML=`<span class="progresslabel"><i></i> ${h(running?'最近作业 · '+running:'等待作业')}</span>`
 else $('#headAction').innerHTML=btn('dynExport',ic('down')+' 下载记录','primary')
 const bounds=budget?.seconds?`<p class="hint">GPU 授权 ${numberText(budget.seconds/3600)} 小时 · 未分配 ${Math.floor(run.gpu.available_seconds/60)} 分钟 · 正式复验 32 回合</p>`:budget?`<p class="hint">本次上限　训练 ${numberText(budget.train)} 次 · 每次 ${numberText(budget.iterations)} 轮　评测 ${numberText(budget.eval)} 次 · 复验 ${numberText(budget.recheck)} 次</p>`:''
 const list=jobs.length?[...jobs].reverse().map(gpuCard).join(''):'<p>尚无远程作业回执。</p>'
 const panel=`<div class="box block dynResult"><div class="row"><h3>GPU 作业 · ${jobs.length}</h3>${btn('about','评测范围 '+ic('up',14),'link')}</div>
 ${run.gpu?.selected?`<p class="mint">已复验 · ${h(run.gpu.selected.training)} · 第 ${run.gpu.selected.checkpoint} 轮</p>`:jobs.some(j=>j.summary?.checkpoint_sha256)?'<p class="gold">已有策略，尚未完成正式复验。</p>':''}
 ${bounds}${list}${run.error?`<p class="gold">${h(run.error)}</p>`:''}</div>${conclusion()}`
 if($('#below').innerHTML!==panel)$('#below').innerHTML=panel
 $('#review').innerHTML=`<div class="row tail"><div><h3>判读范围</h3><p>动作止于 F426，未进入点亮窗口。联合通过要求同时满足轨迹有效、末态持握与有效扣压。训练日志不能替代评测。</p></div></div>`
}

function cliConfig(s){
 const gpu=s.scope==='gpu',dynamic=s.scope==='dynamics'
 cfg={...defaults(),...s}
 labMode(gpu?null:dynamic)
 stagePreview(s)
 $('#phase').textContent='F501　/　终端会话　/　'+cliScopes[s.scope]
 $('#goal').textContent=s.title||(gpu||dynamic?recipe().title:cliTasks[s.task])
 $('#sessionType').textContent='终端配置'
 $('#below').innerHTML=dynamic||gpu?`<div class="box block taskBrief"><div class="overline">本次实验范围 · ${h(recipe().label)}</div><h3>${h(recipe().title)}</h3><p>${h(recipe().description)}</p></div>`:''
 if(s.scope==='kinematic')transport()
 const device=gpu||s.device==='server'
  ?[s.server||(s.device==='local'?'本机':'服务器'),s.gpu!=null?'GPU '+s.gpu:gpu?'GPU 待指定':''].filter(Boolean).join(' · ')
  :'本机 CPU'
 const fields=[['实验任务',gpu||dynamic?recipe().title:cliTasks[s.task]],['本体与灵巧手',s.robot+' + '+s.hand],['计算设备',device],['宿主选择',s.host]]
 if(s.mission?.budget)fields.push(['实验预算',s.mission.budget])
 else if(dynamic){
  fields.push(['反馈控制',feedbackName(recipeKey(s),s.mode)])
  if(Number.isInteger(s.iterations))fields.push(['迭代上限',s.iterations+' 轮'])
 }
 $('#cliSettings').innerHTML=fields.map(([label,v])=>'<div><dt>'+label+'</dt><dd>'+h(v)+'</dd></div>').join('')
 document.body.classList.remove('cliLoading')
}
function watchSession(id,token){
 const active=()=>token===runKey&&location.hash==='#session/'+id
 run=null;cfg=defaults();folder=''
 labMode(null)
 $('#new').hidden=false
 $('#phase').textContent='F501　/　终端会话'
 $('#goal').textContent='正在读取终端配置'
 $('#sessionType').textContent='只读'
 for(const key of ['headAction','controls','cliSettings','review','below','gpuStudy'])$('#'+key).replaceChildren()
 $('#gpuStudy').hidden=true
 $('#cliSession').hidden=false
 $('#cliId').textContent=id
 document.body.classList.add('cliWaiting','cliLoading')
 if(!sessionId.test(id)){
  $('#goal').textContent='会话链接无效'
  cliNotice('无法识别会话编号','请从终端重新打开完整的工作台链接。','attention')
  return
 }
 cliNotice('正在核对会话','只读取本次终端选择。')
 let last=''
 async function refresh(){
  if(!active())return
  try{
   const s=await api('session/'+id)
   if(!active())return
   if(s.id!==id||!Object.hasOwn(cliScopes,s.scope)||!Object.hasOwn(cliTasks,s.task)||
      (s.recipe!=null&&(!Object.hasOwn(recipes,s.recipe)||recipes[s.recipe].task!==s.task)))
    throw Error('会话信息不匹配，请核对终端中的工作台地址。')
   const key=JSON.stringify([s.host,s.robot,s.hand,s.task,s.title,s.recipe,s.approved,s.scope,s.device,s.server,s.gpu,s.mode,s.iterations])
   if(key!==last){cliConfig(s);last=key}
   if(s.active_run){
    if(!runId.test(s.active_run))throw Error('当前会话的实验编号无效。')
    const project=await api('run/'+s.active_run)
    if(!active())return
    if(project.host_session!==id||project.id!==s.active_run||project.origin!=='mcp'||
       project.scope!==s.scope||project.config?.task!==s.task||(s.recipe&&project.config?.recipe!==s.recipe))
     throw Error('实验记录与当前终端会话不匹配，已保留此页。')
    history.replaceState(null,'','#run/'+s.active_run)
    return route(project)
   }else if(s.recipe){
    if(s.state==='returned')cliNotice('会话已返回','本次尚无项目记录，可从终端继续。')
    else if(!s.approved)cliNotice('等待你在终端确认','确认后，主代理才能为这项任务安排实验。')
    else cliNotice('等待项目回执','终端已确认这项任务。收到本次研究记录后自动切换。')
   }else if(s.scope==='gpu'){
    cliGPU(s.gpu_study)
   }else if(s.state==='returned'){
    cliNotice('终端会话已返回','未收到本次会话的项目记录。可以从终端重新进入，或选择新实验。')
   }else{
    cliNotice('等待建立研究项目','在 CyberStudio 终端输入研究目标。'+s.host+' 建立项目后，此页会自动显示实验进度。')
   }
   // A terminal may exit while its GPU job is still running.
   const waiting=s.scope!=='gpu'||!['completed','failed'].includes(s.gpu_study?.status)
   if(active()&&waiting)pollTimer=setTimeout(refresh,1500)
  }catch(err){
   if(!active())return
   if(!last)$('#goal').textContent='暂时无法读取终端会话'
   $('#gpuStudy').hidden=true
   cliNotice('正在等待会话信息',err.message+' 稍后将自动重试。','attention')
   pollTimer=setTimeout(refresh,4000)
  }
 }
 return refresh()
}
async function route(initialRun=null){
 stopGuide();$("#guide").hidden=true
 lastResultMarkup=''
 let token=++runKey;viewerToken++;clearTimeout(pollTimer);close();pause()
 $('#recipeList')?.remove()
 if(split)await setCompare(false)
 if(token!==runKey)return
 $('#cliSession').hidden=true
 document.body.classList.remove('cliWaiting','cliLoading')
 ++referenceToken;referenceTrack=null;$('#time').disabled=false;$('#renderer').style.visibility=''
 trajectory=null;replayError='';$('#scope').title='';resetSpeed(1);$('#time').ariaLabel='原始帧号'
 series='seed';rows.clear();autoFollow=true;camera='auto';updateCamera()
 const session=location.hash.match(/^#session(?:\/(.*))?$/)
 if(session)return watchSession(session[1]||'',token)
 const selected=location.hash.slice(5)
 const id=location.hash.startsWith('#run/')&&runId.test(selected)?selected:null
 if(!id){
   run=null;cfg=defaults()
   labMode(location.hash!=='#reference')
   if(dynamics){preferredHost='本机演练';dynSettings();return}
   cfg.prompt=catalog.prompts.all;settings();return
 }
 folder='/api/run/'+id+'/'
 let first=true,lastEvent=0,lastGpuTrack=''
 async function update(){
  try{
   const fresh=first&&initialRun?.id===id?initialRun:await api('run/'+id)
   if(token!==runKey)return
   if(fresh.id!==id||!fresh.config)throw Error('实验编号或配置不符')
   run=fresh;cfg={...run.config,scope:run.scope}
   if(first)labMode(gpuRun()?null:run.scope==='dynamics')
   if(gpuRun()){
    const latestTraining=run.gpu?.jobs?.filter(j=>j.spec?.target).at(-1)
    const latestTrack=run.gpu?.jobs?.filter(j=>j.replay_available).at(-1)
    const active=latestTrack&&(!latestTraining||run.gpu.jobs.indexOf(latestTrack)>=run.gpu.jobs.indexOf(latestTraining))?latestTrack.id:''
    if(first||active!==lastGpuTrack){
     lastGpuTrack=active
     stagePreview(cfg,active)
     if(first)window.scrollTo(0,0)
     first=false
    }
    renderRun()
    if(started())pollTimer=setTimeout(update,1500)
    return
   }
   if(dynamics){
    if(first){stagePreview(cfg);window.scrollTo(0,0)}
    first=false
    renderRun()
    if(run.dynamics?.evaluate&&!trajectory&&!replayError)await loadPair(token)
    if(token===runKey&&started())pollTimer=setTimeout(update,600)
    return
   }
   if(run.metrics){cfg.epochs=run.metrics.epochs;cfg.method=run.metrics.method}
   if(first){stageTask(cfg.task);first=false;window.scrollTo(0,0)}
   if(lastEvent!==run.events.length&&started()){
    const mark=run.events.at(-1)?.frame
    if(mark&&!playing&&autoFollow)setFrame(mark)
   }
   renderRun();lastEvent=run.events.length
   if(started()){pollTimer=setTimeout(update,400);return}
   if(trained()){
    guidePanel();bindPlot()
    setFrame(cfg.task===B?1256:cfg.task==='pickup'?346:495)
    await chooseModel(String(run.metrics.epochs))
   }else if(run.status==='prepared'){
    $('#upload').onchange=async e=>{try{const f=e.target.files[0];if(!f)return;if(f.size>9000000)throw Error('返回文件过大');importReturn(JSON.parse(await f.text()))}catch(err){alertUI(err.message)}}
   }
  }catch(err){if(token!==runKey)return;alertUI(err.message);if(first)location.hash=''}
 }
 await update()
}


function showEvent(i){
 const e=run.events[i-1]
 if(!e)return
 const l=e.lesson
 const report=run.reports?.[e.artifact]
 const delegation=e.delegation||report?.delegation_id
 sheet('研究记录 · '+pad(i),`<div class="overline">${h(e.role_name)}　/　${elapsed(e)}</div><h2>${h(e.title)}</h2><p>${h(e.text)}</p>
 ${e.frame&&!dynamics?btn('goto','定位 F'+e.frame+' '+ic('up'),'outline',e.frame):''}
 ${note('记录来源',h(e.source||'实验库')+'  /  '+h(e.role)+(e.role_version?' · v'+h(e.role_version):''))}
 ${delegation?note('关联委派','<code>'+h(delegation)+'</code>'):''}
 ${report?.runs?.length?note('引用运行',report.runs.map(k=>'<code>'+h(k)+'</code>').join('<br>')):''}
 ${report?.memory?.length?note('引用记忆',report.memory.map(k=>'<code>'+h(k)+'</code>').join('<br>')):''}
 ${report?.hand_back?note('建议交回',h(report.hand_back)):''}
 ${e.skill?note('关联技能 · '+h(e.skill_name),`<code>${h(e.skill)} / ${h(e.skill_hash)}</code><p>${h(e.skill_summary)}</p>`):''}
 ${l?note('引用经验 · v'+l.version,`<strong>${h(l.title)}</strong><p>${h(l.cheapest_validation)}</p><code>${h(l.lesson_id)}</code>`)+note('适用范围',h(l.boundary)):''}
 ${e.artifact?note('依据',`<code>${h(e.artifact)}</code>`):''}
 ${note('调度方式','演练由规则驱动。MCP 的角色登记须结合宿主的子代理记录核对，登记数不表示启动的模型数。')}`)
}
function showRepair(key){
 const d=run.repairs[key]
 const after=d.after,before=d.before
 sheet(catalog.titles[key]+' · 复测',`<div class="overline">${h(d.decision)}　/　${h(d.spec)}</div><h2>${d.changed_frames} 帧局部修改</h2><p>${h(d.method)}</p>
 ${note('保护范围',`仅允许 F${d.window.join('–')}。实际变化 ${d.actual_window?.length?'F'+d.actual_window.join('–'):'无'}，窗口外变化 ${d.outside_changed} 帧。`)}
 ${note('事件判据',h(d.reason))}
 ${note('训练后再次复核',run.remote?'导入的交接结果未做本机复核。':Object.entries(run.predicted[key]||{}).filter(([k,v])=>v.status==='violated'||v.status==='unknown').map(([k,v])=>`<div><code>${h(k)}</code>　${v.status==='unknown'?'未知':mark(v.frame)+' 仍触发'}</div>`).join('')||'任务需另做动力学验收。')}
 ${note('未验证',h(d.limits.join(' ')))}`)
}
function archive(){window.open('/archive.html','_blank','noopener')}
async function experiments(){
 const items=await api('runs')
 sheet('本机实验记录',`<p>点击一次实验可重新打开它的过程、策略和回放。记录只保存在这台电脑。</p><div class="archive">${items.map(x=>['dynamics','gpu'].includes(x.scope)?dynRow(x):`<button class="archiveRow" data-act="resume" data-v="${x.id}"><div><code>${h(x.id)}　${h(x.config.host)} · ${x.origin==='mcp'?'MCP':x.origin==='demo'?'规则':'交接'}</code><h3>${h(catalog.titles[x.config.task])}</h3><span>${h(catalog.methods[x.metrics?.method||x.config.method])}　${x.metrics?.epochs??x.config.epochs} 轮　${h(x.actual_ref||catalog.references[x.config.ref])}</span></div><b>${({done:deg(x.metrics?.final?.holdout_deg),running:'执行中',error:'已中止',prepared:'待交接',stopped:'已停止'})[x.status]} ${ic('next')}</b></button>`).join('')||'<p>还没有实验。</p>'}</div>${btn('history','查看同事历史实验 '+ic('arrow'),'link')}`)
}
function goFrame(n){pause();setFrame(+n);if($('#scene').getBoundingClientRect().top<0)$('#scene').scrollIntoView({block:'start',behavior:'smooth'})}
function toggleFull(){
 const on=$('#scene').classList.toggle('theater')
 document.body.classList.toggle('locked',on)
 $('#full').innerHTML=ic(on?'cross':'expand')
 $('#full').ariaLabel=on?'收起画面':'展开画面'
}
function info(){
 if(!$('#cliSession').hidden){
  sheet('终端会话',note('工作台如何更新','仅查看该会话的配置、项目与作业记录。选择宿主不代表已连接。启动或停止操作在终端完成。')+note('画面来源','参考轨迹用于预览。本机可分别复验在手按压、松手与拉椅。GPU 作业覆盖取枪与按压。'))
  return
 }
 if(gpuRun()){
  sheet('取枪与按压 · T2a',note('执行范围',recipes.pickup.description)+note('训练与复验','训练返回权重标识，复验单独计分。表格只呈现当前项目已同步的作业。'))
  return
 }
 if(dynamics){dynInfo();return}
 sheet('运行与证据边界',`<div class="overline">F501　/　内部预览</div><h2>一个场景，两项连续任务</h2><p>点火与放回、双手拉椅是素材包的两项任务。完整路径是两者的组合。</p>
 ${note('角色与宿主','本机演练由固定规则驱动。Claude Code 与 Codex 入口提供本地会话命令，运行后由所选宿主调用 MCP。研究项目、回报、运行与产物分开记录。')}
 ${note('机器人与数据','本机载入 Apollo 与清单中的 CyberHand。示范页只显示重建双视角。原始相机视频和对话留在交付包，未通过服务开放。')}
 ${note('学习与验证','以 81 维机器人运动学种子为训练目标。模型按时间相位输出姿态，未接入动力学反馈。轨迹中的道具跟随原参考。成功点亮、受力、稳定性及真实机器人能力均待验证。')}
 ${note('服务器','当前支持导出无 MuJoCo 的独立 NumPy 训练包。包内含所选的机器人参考姿态和训练代码。仅在你有权限的设备内部使用。')}
 ${btn('history','查看历史团队记录 '+ic('arrow'),'link')}`)
}
document.addEventListener('click',async e=>{
 const button=e.target.closest('[data-act]')
 if(!button||button.disabled)return
 const v=button.dataset.v
 if(button.dataset.act!=='guidePlay')stopGuide()
 try{switch(button.dataset.act){
 case 'guidePlay':if(guidePlaying){stopGuide()}else{
   guidePlaying=true;$('#guidePlay').innerHTML=ic('pause',15)+' 暂停回看'
   if($('#scene').getBoundingClientRect().top<0)$('#scene').scrollIntoView({block:'start',behavior:'smooth'})
   await moment(highlightIndex>=run.events.length-1?0:highlightIndex,true)
 }break
 case 'guideNext':await moment(highlightIndex+1);break
 case 'guidePrev':await moment(highlightIndex-1);break
 case 'moment':await moment(+v);break
 case 'copy':try{await navigator.clipboard.writeText($('#launchCommand').textContent);button.textContent='已复制'}catch{const r=document.createRange();r.selectNodeContents($('#launchCommand'));const sel=getSelection();sel.removeAllRanges();sel.addRange(r);button.textContent='已选中，请按 ⌘C'}break
 case 'new':window.scrollTo(0,0);close();history.replaceState(null,'',dynamics?'#dynamics':'#reference');await route();break
 case 'refreshSession':await route();break
 case 'dynStart':await dynStart();break
 case 'recipe':if(!run&&dynamics&&Object.hasOwn(recipes,v))dynSettings(v);break
 case 'gpuTrack':await stagePreview(cfg,v,Number($('#ep-'+v)?.value||0));if(referenceTrack?.qpos){$('#renderer').scrollIntoView({block:'center'});play()}else alertUI(referenceTrack?.error||'未同步回放');break
 case 'dynExport':await dynExport();break
 case 'dynField':cfg.mode=v;$$('[data-act=dynField]').forEach(b=>b.setAttribute('aria-pressed',String(v===b.dataset.v)));break
 case 'dynIterations':cfg.iterations=+v;$$('[data-act=dynIterations]').forEach(b=>b.setAttribute('aria-pressed',String(v===b.dataset.v)));break
 case 'dynTrack':series=v;await setCompare(false);break
 case 'dynPair':series='policy';await setCompare(!split);break
 case 'dynReload':await loadPair(runKey);break
 case 'dynSeek':pause();series='policy';setFrame(+v);transport();break
 case 'dynSeed':await loadPair(runKey,Number(v));if(button.closest('table'))$('#scene').scrollIntoView({block:'start'});break
 case 'retry':{const keep={...cfg};history.replaceState(null,'','#reference');await route();cfg=keep;settings();break}
 case 'close':close();break
 case 'host':cfg.host=v;if(dynamics)preferredHost=v;settingsHint();$$('[data-act=host]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.v===v)));break
 case 'task':pick(v);break
 case 'gpu':sheet('短程强化学习 · T2a',`<div class="overline">Linux x86_64 · CUDA</div><h2>优先对照三个交付检查点</h2><p>仅覆盖取枪与按压。交接包包含脚本、依赖摘要和使用说明，需在已备有同事完整训练包的授权机器上使用。下载不会连接服务器或占用 GPU。</p>
 <a class="primary" href="/t2a.zip" download>下载交接包 ${ic('down')}</a>
 ${note('只读预检','<code>python -I -B run_t2a.py check --root /path/to/CyberStudio_F501_Training</code>')}
 ${note('后续操作','先统一参考和种子，比较 500、3000、5500 轮。训练、重评是独立操作，须另行授权。本机未执行 GPU 训练。')}`);break
 case 'match':await match();break
 case 'camera':camera=v;updateCamera();break
 case 'full':toggleFull();break
 case 'jump':goFrame(v);break
 case 'goto':close();goFrame(v);break
 case 'speed':speed=(trajectory?{1:.1,.1:.25,.25:.5,.5:1}:{1:1.5,1.5:2,2:.5,.5:1})[speed];base=fr;clock=performance.now();$('#speed').textContent=speed+'×';break
 case 'play':play();break
 case 'epoch':await chooseModel(v);break
 case 'split':if(series==='seed')await chooseModel(String(run.metrics.epochs));await setCompare(!split);break
 case 'human':media(false);break
 case 'legacy':media(true);break
 case 'event':showEvent(+v);break
 case 'history':archive();break
 case 'archive':await experiments();break
 case 'resume':close();location.hash='run/'+v;break
 case 'start':await start();break
 case 'about':info();break
 case 'repair':showRepair(v);break
 case 'trial':await chooseModel('trial'+v);goFrame(cfg.task===B?1245:295);camera='hand';updateCamera();break
 case 'inspect':await chooseModel('reference');if(!split)await setCompare(true);goFrame(v);camera='hand';updateCamera();break
 case 'runtrace':sheet('本轮调度记录',`<p>从目标到复验，按实际调用顺序记录。点击每项查看关联技能和经验。</p><div class="allFeed">${run.events.map(e=>lineEvent(e)).join('')}</div>`);break
 case 'export':sheet('下载实验产物',`<div class="overline">${run.id}</div><h2>${h(catalog.titles[cfg.task])}</h2><p>已保存到本机实验目录。模型按原始帧号预测全身姿态。</p>
 ${run.remote?'<p>服务器策略与姿态文件位于交接包运行目录 results/ 中。</p>':[['policy.npz','策略权重'],['poses.npz','多轮姿态与参考'],['metrics.json','逐轮误差'],['run.json','完整实验记录'],['memory.json','本次经验']].map(([file,txt])=>`<a download class="file" href="${folder+file}"><span>${txt}</span><code>${file}</code>${ic('down')}</a>`).join('')+note('策略 SHA-256',`<code>${h(run.sha256)}</code>`)}`);break
 case 'method':sheet('训练与评测口径',`<h2>${h(catalog.methods[cfg.method])}</h2><p>${h(run.metrics.model)} · ${run.metrics.parameter_count} 个拟合参数</p>${note('输入与输出','只输入原始帧对应的时间相位，输出根位姿与 74 个关节目标。初始模型保持起点姿态。')}
 ${note('训练方法',cfg.method==='event'?'在取枪、放回、拉椅和松手的关键时段，训练帧权重设为 3 倍。评估仍逐帧等权。':'训练帧等权拟合。')}
 ${note('留出规则',h(run.metrics.split)+' '+h(run.metrics.metric))}
 ${note('复验范围',run.remote?'离线返回仅在本浏览器中显示，尚未用本机检查器复验。':run.origin==='mcp'?'以本次工具回执为准。各轮可由宿主选择不同参数。回放为姿态预测，几何事件用于调试，未做独立盲测或动力学验收。':'首轮用平滑基函数。若局部改善在预测时丢失，最多再试一轮局部六邻点表示。两轮使用同一示范、留出划分和轮数，参数量不同。几何事件用于开发调试，未做独立盲测或动力学闭环验收。')}`);break
 }}catch(ex){alertUI(ex.message)}
})
$('#time').oninput=e=>{stopGuide();pause();setFrame(+e.target.value)}
$('#details').addEventListener('cancel',pause)
document.addEventListener('keydown',e=>{
 if($('#details').open||e.target.matches('textarea,select,input')||e.altKey||e.metaKey||e.ctrlKey)return
 if(e.key==='Escape'&&$('#scene').classList.contains('theater'))toggleFull()
 if(e.code==='Space'&&e.target.tagName!=='BUTTON'){e.preventDefault();play()}
 if(e.key==='ArrowRight'||e.key==='ArrowLeft'){stopGuide();pause();setFrame(fr+(e.key==='ArrowRight'?1:-1))}
})
window.addEventListener('hashchange',route)
$('#history').innerHTML=ic('history',18)+' 实验记录'
$('#full').innerHTML=ic('expand')
$('#human').innerHTML=ic('auto')+' 示范双视角'
async function boot(){
 catalog=await api('catalog')
 for(const t of Object.values(catalog.tasks))for(const w of t.reference_windows)windows.push({...w,num:windows.length+1})
 await route();await createScene()
}



let highlightIndex=0,guideTimer=0,guidePlaying=false
function stopGuide(){
 guidePlaying=false;clearTimeout(guideTimer)
 if($('#guidePlay'))$('#guidePlay').innerHTML=ic('play',15)+' 回看研究'
}
function guidePanel(){
 const guide=$('#guide')
 if(!guide)return
 guide.hidden=!trained()||!run.events?.length
 if(!trained()||!run.events?.length)return
 guide.innerHTML=`<div class="row"><button class="link" data-act="guidePlay" id="guidePlay">${ic('play',15)} 回看研究</button><div class="guideButtons">${btn('guidePrev','←','square')}<span id="guideNum"></span>${btn('guideNext','→','square')}</div></div><div id="guideDots"></div><button id="guideEvent" data-act="event"></button>`
 highlightIndex=0
 renderMoment(0)
}
function renderMoment(index){
 const e=run.events[index]
 $('#guideNum').textContent=pad(e.no)+' / '+pad(run.events.length)
 $('#guideEvent').dataset.v=e.no
 $('#guideEvent').innerHTML=`<b>${h(e.role_name)}</b> <strong>${h(e.title)} ${ic('up',13)}</strong><p>${h(e.text)}</p>`
 $('#guideDots').innerHTML=run.events.map((m,i)=>`<button class="${m.tag} ${index===i?'current':''}" data-act="moment" data-v="${i}" title="${pad(m.no)} · ${h(m.title)}" aria-label="第 ${m.no} 步，${h(m.title)}"></button>`).join('')
}
async function moment(index,auto=false){
 if(!auto)stopGuide()
 const token=runKey
 if(!trained())return
 pause()
 highlightIndex=(index+run.events.length)%run.events.length
 const e=run.events[highlightIndex]
 renderMoment(highlightIndex)
 const feed=$('.feed'),el=$('.feed .event[data-v="'+e.no+'"]')
 $$('.event.focus').forEach(a=>a.classList.remove('focus'))
 if(feed&&el){el.classList.add('focus');feed.scrollTop=el.offsetTop-feed.offsetTop-feed.clientHeight/3}
 const chair=cfg.task===B||(e.frame>=1100),hasTrials=run.rounds?.length>1
 const t=chair?1245:295,last=String(run.metrics.epochs)
 let key='seed',at=e.frame||(chair?1256:cfg.task==='pickup'?344:495)
 if(e.phase==='revise'&&e.role==='audit'){key='reference';at=chair?1245:294}
 if(e.phase==='train'){key=String(run.metrics.checkpoints[1]);at=t}
 if(e.phase==='audit'||e.phase==='memory')key=last
 if(e.role==='cyber-scribe'&&e.title.includes('候选')){key='reference';at=chair?1245:294}
 if(hasTrials&&['首轮复检未通过','回溯到训练 → CyberMimic'].includes(e.title)){key='trial0';at=t}
 if(hasTrials&&(e.title.includes('第二轮')||e.title.includes('局部拟合复试'))){key='trial1';at=t}
 if(e.phase==='memory')at=cfg.task==='pickup'?365:cfg.task===A?456:1330
 if(split)await setCompare(false)
 if(runKey!==token)return
 await chooseModel(key)
 if(runKey!==token)return
 camera=(at>=282&&at<=436)?'hand':(at>=1200?'wide':'auto');updateCamera();setFrame(at)
 if(auto&&guidePlaying){
  if(index>=run.events.length-1){stopGuide();return}
  guideTimer=setTimeout(()=>moment(index+1,true).catch(err=>{stopGuide();alertUI(err.message)}),Math.min(6500,Math.max(2900,e.text.length*85)))
 }
}


boot().catch(e=>{alertUI(e.message);document.querySelector('#goal').textContent='实验页面加载失败，请刷新重试'})

function openHost(){
 const text=$('#prompt').value.trim().replace(/[\x00-\x1f\x7f]/g,' ')
 const host=cfg.host==='Codex'?'codex':'claude'
 const quote=t=>"'"+t.replaceAll("'","'\\''")+"'"
 const launcher=catalog.launcher==='cyberstudio studio'?catalog.launcher:quote(catalog.launcher)
 const msg=`${text} 请在 CyberStudio 的 F501 项目执行运动学参考准备，调用 studio_open(scope='kinematic',task='${cfg.task}',method='${cfg.method}',ref='${cfg.ref}',epochs=${cfg.epochs},goal=上述目标)，${cfg.ref==='review'?'先核对经验和参考，有依据才局部修复':'原始机器人种子作对照'}，${cfg.method==='event'?'关键帧加权':'等权模仿'}，每次最多 ${cfg.epochs} 轮，仅本机 CPU。由你决定怎样分派、是否回溯。请给出真实产物和复验结果。`
 const cmd=launcher+' '+host+' '+quote(msg)
 sheet('连接 '+cfg.host,`<div class="overline">SESSION · MCP STDIO</div><h2>在终端启动本次研究</h2><p>下面的命令会启动 ${cfg.host}，只为本次会话配置 CyberStudio。需要使用该宿主账号，模型会收到指令和必要的工具摘要。</p><pre id="launchCommand">${h(cmd)}</pre>${btn('copy','复制启动命令','primary')}${note('授权后','请在宿主确认工作区和 MCP。建立项目后可用 studio_status 查进度。已打开此页时可以从“实验记录”查看新项目。')}${note('连接与执行分开','浏览器只生成命令，不会替你登录或启动模型。本机模式由固定规则驱动。')}`)
}
function evidenceCheck(){
 if(!run.acceptance)return ''
 const text=(v)=>v==null?'未知':`F${v}`
 let comparisons=Object.entries(run.acceptance).map(([k,p])=>{
   const w=p.T_world_object.observations,t=p.T_task_object.observations
   const labels=k===A?[
    ['单帧首次触滑块',text(w.slider_contact_first_frame),text(t.slider_contact_first_frame)],
    ['连续两帧起点',text(w.slider_contact_proxy_first_frame),text(t.slider_contact_proxy_first_frame)],
    ['组合净空起点',text(w.clearance_proxy_first_frame),text(t.clearance_proxy_first_frame)],
    ['工具接触圆桌',w.table_contact_frames+' 帧',t.table_contact_frames+' 帧']
   ]:[['两侧扶手同时接触',w.armrest_contact_frames.both+' 帧',t.armrest_contact_frames.both+' 帧'],['腿部接触椅子',w.leg_contact_frames+' 帧',t.leg_contact_frames+' 帧']]
   return `<div><h3>${catalog.titles[k]}</h3><table><thead><tr><th>复验项</th><th>重建估计</th><th>工作参考</th></tr></thead><tbody>${labels.map(([key,a,b])=>`<tr><td>${key}</td><td>${a}</td><td class="${a===b?'':'gold'}">${b}</td></tr>`).join('')}</tbody></table><p>${k===A?'触滑块和食指穿过护圈是两个事件。持续承重、入孔、行程和点亮仍需核验。':'两套物体轨迹分别计算。触椅只表示几何接触，实际出力与稳定性均未验证。'}</p></div>`
 }).join('')
 return `<div class="sectionTitle"><h2>同一份策略，两套物体轨迹</h2><p>固定机器人预测，分别套用重建位置和经支撑调整的工作参考。画面默认采用重建位置。</p></div><div class="box block duals">${comparisons}</div><div class="paper"><p>${h(run.conclusion||'')}</p><code>${h(run.project_id)} · ${h(run.selected?.training)} · ${h(run.selected?.inspection)}</code></div>`
}


function labMode(on){
 dynamics=on===true
 $$('.labModes a').forEach(link=>{
  if(on!=null&&link.hash===(on?'#dynamics':'#reference'))link.setAttribute('aria-current','page')
  else link.removeAttribute('aria-current')
 })
}
function resetSpeed(value){
 speed=value;$('#speed').textContent=value+'×'
}
function dynTransport(){
 const preview=!trajectory
 $('#scope').title=(!preview&&recipeKey()==='chair')?'姿态与力按 50 Hz 回放。审核指标由物理检查器单独计算。':''
 $('#sourceTitle').textContent=preview?'动作示范 · 原始参考':split?'配对复验 · 同步回放':series==='policy'?'训练后 · 仿真回放':'基线 · 仿真回放'
 $('#originlabels').innerHTML='<span>左 · 基线</span><span>右 · 训练后</span>'
 $('#streams').innerHTML=preview?`<span class="sub">${h(recipe().title)} · 示范轨迹</span>${btn('legacy','历史仿真 '+ic('up',14),'link')}`:
 `<div class="runs">${['baseline','policy'].map((k,i)=>`<button class="ck" data-act="dynTrack" data-v="${k}" aria-pressed="${!split&&k===series}">${i?'训练后':'基线'}</button>`).join('')}</div>${btn('dynPair',ic('compare')+(split?'单画面':'并排复验'),'link')}`
 $('#scope').innerHTML=ic('point',14)+`<span>${preview?'画面来自原始动作参考。收到完整复验轨迹后才显示仿真回放。':'本次 MuJoCo 配对复验 · '+h(recipe().title)+' · '+(trajectory.dt*trajectory.policy.length).toFixed(2)+' 秒'}</span>`
}
let preferredHost='本机演练'
function dynSettings(key='press'){
 const task=recipes[key],spec=catalog.recipes?.[key],gpu=key==='pickup'
 const host=gpu&&preferredHost==='本机演练'?'Codex':preferredHost
 const timing={pickup:'T2a · GPU',press:'0.60 秒 · 本机',release:'1.20 秒 · 本机',chair:'14.72 秒 · 本机'}
 if(!$('#recipeList')){
  const items=Object.keys(recipes).map((k,i)=>`<button data-act="recipe" data-v="${k}" aria-pressed="false"><span>${pad(i+1)}</span><b>${h(catalog.recipes?.[k]?.title||recipes[k].title)}</b><small>${timing[k]}</small></button>`).join('')
  $('.heading').insertAdjacentHTML('afterend',`<nav id="recipeList" aria-label="实验任务">${items}</nav>`)
 }
 $$('[data-act=recipe]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.v===key)))
 Object.assign(cfg,{task:task.task,recipe:key,host,iterations:spec?.iterations??({press:6,release:3,chair:2,pickup:null}[key]),mode:'both'})
 stagePreview(cfg)
 $('#new').hidden=true
 $('#sessionType').textContent=gpu?'T2a · GPU':'MuJoCo · CPU'
 $('#phase').textContent='F501　 /　 Apollo + CyberHand　 /　 动力学实验'
 $('#goal').textContent=spec?.title||task.title
 const hosts={...(!gpu?{'本机演练':'本机'}:{}),'Claude Code':'Claude Code',Codex:'Codex'}
 $('#controls').innerHTML=`<div class="pad config dynConfig">
  <div class="row host"><b>${ic('term',18)} 运行</b>${chips('host',hosts,cfg.host)}</div>
  <p id="modeText" class="hint"></p>
  <div class="explain"><b>${h(spec?.window||timing[key])}</b><p>${h(spec?.goal||(key==='press'?dynGoal:task.description))}</p></div>
  ${key==='press'?`<div id="localOptions">
   <div class="dynSet"><b>反馈控制</b>${chips('dynField',modes,cfg.mode)}</div>
   <div class="dynSet"><b>训练迭代</b>${chips('dynIterations',{3:'3 轮',6:'6 轮',10:'10 轮'},cfg.iterations)}</div>
  </div>`:''}
  <button class="primary start" data-act="dynStart"></button>
 </div>`
 $('#headAction').innerHTML=btn('dynStart','','primary start')
 $('#below').innerHTML=`<div class="box block taskBrief"><div class="row"><h3>如何判断结果？</h3>${btn('about','实验设计 '+ic('up',14),'link')}</div>
 <p>${h(spec?.criteria||task.description)}</p>${spec?.limits?`<p class="hint">${h(spec.limits)}</p>`:''}</div>`
 $('#review').innerHTML=''
 dynHint()
}
function dynHint(){
 const key=cfg.recipe,local=cfg.host==='本机演练'&&key!=='pickup'
 const ready=catalog.recipes?.[key]?.ready??(key==='press'&&catalog.dynamics)
 if($('#localOptions'))$('#localOptions').hidden=!local
 $('#modeText').textContent=local?(ready?'本机演练 · 按规则执行，不调用模型':'本机尚未登记此任务的物理快照。'):
  key==='pickup'?'在终端确认 GPU 和预算后启动。':'终端自动带入目标，确认后由宿主调度。'
 $$('.start').forEach(b=>{
   b.disabled=local&&!ready
   b.innerHTML=(b.disabled?'缺少动力学快照':local?'开始动力学训练':'获取启动命令')+ic('arrow')
 })
}
async function dynStart(){
 if(run||!Object.hasOwn(recipes,cfg.recipe))return
 const key=cfg.recipe,spec=catalog.recipes?.[key]
 if(cfg.host!=='本机演练'||key==='pickup'){
  const host=cfg.host==='Claude Code'?'claude':'codex'
  const command='cyberstudio studio research --host '+host+' --task '+key
  sheet('从终端启动',`<div class="overline">F501　/　${h(cfg.host)}</div><h2>${h(spec?.title||recipe().title)}</h2>
  <p>在终端运行以下命令。任务目标已预置，核对设备与预算后再确认开始。</p>
  <pre id="launchCommand">${command}</pre>${btn('copy','复制启动命令','primary')}
  ${spec?.budget?note('预算上限',h(spec.budget)):''}${key==='pickup'?note('运行环境','需要为该任务配置 GPU 训练机。网页不会连接服务器或提交作业。'):''}`)
  return
 }
 if(!(spec?.ready??(key==='press'&&catalog.dynamics)))return
 const token=runKey
 $$('.start,[data-act=recipe],[data-act=host]').forEach(b=>b.disabled=true)
 try{
  const result=await api('dynamics',{recipe:key,mode:cfg.mode,iterations:cfg.iterations})
  if(!runId.test(result.id))throw Error('实验编号无效')
  if(token===runKey)location.hash='run/'+result.id
  else alertUI('已启动本机实验，可在实验记录中查看。')
 }catch(ex){
  if(token===runKey){
   $$('[data-act=recipe],[data-act=host]').forEach(b=>b.disabled=false)
   dynHint()
  }
  throw ex
 }
}
function dynInfo(){
 const key=recipeKey()
 if(key==='pickup'){
  const task=catalog.recipes?.pickup
  sheet('取枪与按压 · T2a',note('训练目标',h(task?.goal||recipe().description))+note('复验范围',h(task?.limits||recipe().description)))
  return
 }
 if(key!=='press'){
  const test=run?.dynamics?.evaluate
  const protocol=key==='chair'?'从已记录的交接状态开始。训练只调整 10.20–11.60 秒的局部控制。完整复验另外核对双侧扶手支撑、其他身体部位触椅以及撤手后的漂移。':'检查工具先得到桌面支撑，随后手部松开。复验还检查末段的支撑、摆放误差、工具稳定性及与邻物的接触。'
  sheet('本机实验范围',note(recipe().title,recipe().description)+note('评测依据',protocol)+
   (typeof test?.gate==='string'?note('本次判据',h(test.gate)):'')+
   note('画面来源','收到并校验配对轨迹前，画面只显示参考动作。仿真结论只覆盖指定局部任务。'))
  return
 }
 sheet('动力学实验设计',`<div class="overline">F501　/　FLOW15　/　11.920 – 12.520 s</div>
 <h2>在扰动下练习一次按压</h2>
 ${note('起点','Apollo 已经握着点火器。使用同事训练快照的第一根蜡烛按压窗口，进行本地 MuJoCo 短程仿真。')}
 ${note('配对复验','每个回合给左手 21 个控制通道施加恒定偏置。留出样本按种子配对，比较基线和训练后的反馈策略。')}
 ${note('成功标准','全程承托，拇指与中、无名、小指中至少两指各自受力超过 0.01 N，桌面接触力低于 0.01 N，工具高度超过 1.2815 m。至少一次食指对滑块施力超过 0.01 N 且行程超过 4 mm，全程行程不超过 5.001 mm。')}
 ${note('范围','本页测量局部反馈。取枪与按压的 T2a 强化学习另有 GPU 交接。点亮、完整任务与真机尚未复验。')}
 ${note('运行方式','本机采用固定规则。Claude Code 或 Codex 由终端启动，通过 MCP 发起实验。只有真实宿主回执可用于核对委派。')}`)
}
function dynRow(x){
 const state={running:'执行中',done:'已完成',error:'已中止',stopped:'已停止'}
 const gpu=x.scope==='gpu',key=gpu?'pickup':recipeKey(x.config)
 const detail=gpu?'T2a · 服务器作业':'本机 MuJoCo · '+feedbackName(key,x.config.mode)
 return `<button class="archiveRow" data-act="resume" data-v="${h(x.id)}"><div><code>${h(x.id)} · ${x.origin==='mcp'?'MCP':'规则'}</code><h3>${h(recipes[key].title)}</h3><span>${h(detail)}</span></div><b>${h(state[x.status]||x.status)} ${ic('next')}</b></button>`
}

const fmtValue=(n,d=2)=>Number.isFinite(n)?n.toFixed(d):'—'
const fmtRatio=n=>Number.isFinite(n)?(100*n).toFixed(1)+'%':'—'
const numberText=n=>Number.isFinite(n)?n.toLocaleString('zh-CN'):'—'
const score=r=>Number.isInteger(r?.successes)&&Number.isInteger(r.n)&&r.n>0?`${r.successes} <small>/ ${r.n}</small>`:'—'
function conclusion(){
 return run.conclusion?`<div class="paper"><p>${h(run.conclusion)}</p>${run.memory_id?`<code>研究记忆 · ${h(run.memory_id)}</code>`:''}</div>`:''
}
function dynResult(){
 const {evaluate,train,baseline}=run.dynamics||{},task=recipe()
 $('#goal').textContent=task.title
 $('#phase').textContent=task.label+'　/　本机 MuJoCo · '+(task.dt*task.frames).toFixed(2)+' s　/　'+(started()?'执行中':run.id)
 if(!started())$('#headAction').innerHTML=btn('dynExport',ic('down')+' 实验产物','primary')
 const latest=run.jobs?.at(-1)
 const job={'baseline':'无扰动基线','train':'策略训练','evaluate':'配对复验'}[latest?.action]
 const state=run.error||latest?.error||(!started()?'已停止，未产生配对复验结果。':
  latest?.status==='submitted'&&job?job+'已提交，等待运行回执。':
  train?'已有训练候选，等待复验回执。':baseline?'已收到基线回执，等待下一步。':'等待首项实验回执。')
 const headline=`<div class="row"><h3>${evaluate?'配对复验 · 留出样本':'动力学实验进度'}</h3>${btn('about','判定标准 '+ic('up',14),'link')}</div>`
 const detail=evaluate?.baseline&&evaluate.trained?pairedStats(evaluate):`<p>${h(state)}</p>`
 const base=baseline?.baseline
 const baseInfo=base?`<details class="reports"><summary>无扰动基线 · 通过 ${score(base)}</summary>
 ${metricTable(base)}${Number.isFinite(baseline.archive_end_error_mm)?`<p>相对归档的末帧误差 ${fmtValue(baseline.archive_end_error_mm,3)} mm</p>`:''}</details>`:''
 const html=`<div class="box block dynResult">${headline}${detail}${baseInfo}${train?.history?.length?trainingPlot(train):''}</div>${conclusion()}`
 if(lastResultMarkup!==html){
  const opened=$$('#below details').map(item=>item.open)
  $('#below').innerHTML=html
  lastResultMarkup=html
  $$('#below details').forEach((item,i)=>{item.open=!!opened[i]})
 }
 $('#review').innerHTML=`<div class="row tail"><div><h3>本次实验范围</h3><p>${h(task.description)}</p></div>${btn('history','同事的历史实验 '+ic('up',14),'outline')}</div>`
 sensorPanel()
}

const metricsByTask={
 press:[['承托时间占比','support_rate',fmtRatio],['最大行程 · mm','max_stroke_mm']],
 release:[['承托交接通过率','transfer_rate',fmtRatio],['桌面支撑通过率','support_rate',fmtRatio],['松手通过率','release_rate',fmtRatio],['稳定通过率','stable_rate',fmtRatio],['位置误差 · mm','position_error_mm'],['末段漂移 · mm','tail_drift_mm'],['最大行程 · mm','max_stroke_mm']],
 chair:[['核心段双手支撑占比','support_rate',fmtRatio],['平均水平位移 · mm','shift_mm'],['平均外拉距离 · mm','outward_mm'],['目标误差 · mm','goal_error_mm'],['非手接触峰值 · N','nonhand_peak_n'],['末秒接触峰值 · N','last_second_peak_n'],['末秒最大漂移 · mm','last_second_drift_mm']]
}
function metricTable(a,b=null){
 const rows=[...metricsByTask[recipeKey()],['平均回报','mean_return']]
 return `<table><thead><tr><th>窗口指标</th><th>基线</th>${b?'<th>训练后</th>':''}</tr></thead><tbody>${rows
  .filter(([,k])=>Number.isFinite(a[k])||Number.isFinite(b?.[k]))
  .map(([label,k,show=n=>fmtValue(n,3)])=>`<tr><td>${label}</td><td>${show(a[k])}</td>${b?`<td>${show(b[k])}</td>`:''}</tr>`).join('')}</tbody></table>`
}

const failedChecks={armrest_support_gap:'扶手受力中断',nonhand_contact:'非手触椅',short_pull:'拉出不足',tilted:'倾斜',hands_not_released:'未完全撤手',transfer:'承托交接',release:'松手',table_support:'桌面支撑',stable:'稳定性',target_position:'位置',target_orientation:'姿态',
 no_other_body:'其他身体接触',no_neighbour:'邻物接触',no_retrigger:'重复触发',support:'双手支撑',nonhand:'非手接触',goal:'目标位置',drift:'漂移'}
function verdict(r){
 if(!r||typeof r.success!=='boolean')return '待核对'
 if(r.success)return '通过'
 if(recipeKey()==='press')return [r.overtravel_steps>0?'超程':'',r.support_rate<1?'失托':'',r.press_steps===0?'未达标':''].filter(Boolean).join(' · ')||'未通过'
 const issues=r.violations||r.failures||Object.keys(r.checks||{}).filter(k=>r.checks[k]===false)
 return issues.length?'未通过 · '+issues.map(k=>failedChecks[k]||k).join(' / '):'未通过'
}
function pairedStats(report){
 const a=report.baseline,b=report.trained
 const entries=report.episodes||[]
 let rescued=0,regressed=0
 const pairs=entries.filter(r=>r.variant==='baseline').map(x=>{
  const y=entries.find(r=>r.variant==='trained'&&r.seed===x.seed)
  if(!y)return ''
  const gain=x.success===false&&y.success===true,loss=x.success===true&&y.success===false
  if(gain)rescued++
  if(loss)regressed++
  const status=gain?'<span class="mint">救回</span>':loss?'<span class="gold">退化</span>':''
  return `<tr><td>${btn('dynSeed',h(x.seed),'link',x.seed)}</td><td>${h(verdict(x))}</td><td>${status} ${h(verdict(y))}</td></tr>`
 }).join('')
 return `<div class="dynScores"><div>基线通过<strong>${score(a)}</strong></div><div>训练后通过<strong>${score(b)}</strong></div><div>反馈模式<strong class="controlMode">${h(feedbackName(recipeKey(),report.mode||cfg.mode))}</strong></div></div>
 <p class="hint">${h(recipe().description)}</p>
 ${metricTable(a,b)}
 ${pairs?`<details class="reports"><summary>逐组对照 · 救回 ${rescued} 组，退化 ${regressed} 组</summary><table><thead><tr><th>种子</th><th>基线</th><th>训练后</th></tr></thead><tbody>${pairs}</tbody></table></details>`:''}`
}
function trainingPlot(t){
 const rows=t.history.filter(r=>Number.isFinite(r.mean_return))
 if(!rows.length)return ''
 const values=rows.map(r=>r.mean_return)
 const first=values[0],last=values.at(-1)
 const min=Math.min(...values),max=Math.max(...values)
 const pts=values.map((n,i)=>[4+492*i/Math.max(1,values.length-1),max>min?79-69*(n-min)/(max-min):45])
 const detail=[Number.isInteger(t.episodes_sampled)?numberText(t.episodes_sampled)+' 次训练采样':'',
               Number.isInteger(t.physics_steps)?numberText(t.physics_steps)+' 个物理步':'',
               Number.isInteger(t.active_parameters)?numberText(t.active_parameters)+' 个可调参数':''].filter(Boolean).join(' · ')
 const sampled=rows.some(r=>Number.isInteger(r.samples))
 return `<div class="trainPlot"><div class="row"><h3>训练集 · 候选平均回报</h3><code>${fmtValue(first)} → ${fmtValue(last)}</code></div>
 <svg viewBox="0 0 500 88" role="img" aria-label="逐轮回报"><path d="M4 10H496 M4 44H496 M4 79H496" stroke="var(--line)"/><polyline points="${pts.map(p=>p.join(',')).join(' ')}" stroke="var(--mint)" stroke-width="2" fill="none"/>${pts.map(([x,y],i)=>`<circle cx="${x}" cy="${y}" r="3" fill="var(--mint)"><title>第 ${h(rows[i].iteration)} 轮　${fmtValue(values[i],3)}</title></circle>`).join('')}</svg>
 <div class="row hint"><span>第 ${h(rows[0].iteration)} 轮</span>${Number.isInteger(t.best_iteration)?`<span>最佳候选来自第 ${t.best_iteration} 轮</span>`:''}<span>第 ${h(rows.at(-1).iteration)} 轮</span></div>
 <details class="reports"><summary>逐轮训练记录 · ${rows.length} 条</summary><p>${h(detail)}</p><table><thead><tr><th>轮次</th><th>回报</th><th>通过数</th>${sampled?'<th>累计采样</th>':''}</tr></thead><tbody>${rows.map(r=>`<tr><td>${h(r.iteration)}</td><td>${fmtValue(r.mean_return,3)}</td><td>${numberText(r.successes)}</td>${sampled?`<td>${numberText(r.samples)}</td>`:''}</tr>`).join('')}</tbody></table></details></div>`
}
async function loadPair(token,seed=null){
 const request=++pairToken
 const evaluation=run.dynamics.evaluate
 const seeds=evaluation.holdout_seeds??evaluation.episodes?.map(r=>r.seed)??[]
 if(seed!==null&&(!Number.isSafeInteger(seed)||!seeds.includes(seed)))throw Error('此种子未参与复验')
 try{
  const d=await api('run/'+run.id+'/trajectory'+(seed===null?'':'-'+seed)+'.json')
  if(token!==runKey||request!==pairToken)return
  if(seed!==null&&seed!==d.seed)throw Error('留出样本的种子不一致')
  const task=recipe(),width=recipeKey()==='chair'?5:7
  const valid=(m,n)=>Array.isArray(m)&&m.length===task.frames&&m.every(r=>Array.isArray(r)&&r.length===n&&r.every(Number.isFinite))
  if(d.dt!==task.dt||!Number.isInteger(d.seed)||!seeds.includes(d.seed)||!['baseline','policy'].every(k=>valid(d[k],task.width)))throw Error('配对轨迹与当前任务的种子、时钟或关节布局不符')
  if(!['baseline','policy'].every(k=>valid(d.forces?.[k],width)))delete d.forces
  const initial=!trajectory
  ++referenceToken;referenceTrack=null;$('#time').disabled=false;$('#renderer').style.visibility=''
  pause();replayError='';trajectory=d
  if(initial)series='policy'
  lo=0;hi=d.policy.length-1
  $('#time').min=lo;$('#time').max=hi;$('#time').ariaLabel='复验物理步'
  $('#ticks').innerHTML=''
  if(initial){camera='auto';updateCamera();resetSpeed(recipeKey()==='chair'?1:.25)}
  setFrame(0);transport();sensorPanel()
  if(view&&!matchMedia('(prefers-reduced-motion: reduce)').matches&&!$('#details').open)play()
 }catch(ex){
  if(token!==runKey||request!==pairToken)return
  if(trajectory){alertUI(ex.message);return}
  replayError=ex.message;sensorPanel()
 }
}
function sensorPanel(){
 const box=$('#guide')
 box.hidden=!trajectory&&!replayError
 if(replayError){
  box.innerHTML=`<p>未能载入本次轨迹 · ${h(replayError)}</p>${btn('dynReload','重试','link')}`
  return
 }
 if(!trajectory)return
 const pairs=run.dynamics.evaluate.episodes.filter(r=>r.variant==='trained')
 const active=pairs.find(r=>r.seed===trajectory.seed)
 const diagnostic=h(verdict(active))
 box.innerHTML=`<div class="row"><h3>配对样本</h3><span class="hint">训练后 · ${diagnostic}</span></div>
 <div class="holdouts">${pairs.map(r=>`<button class="ck" data-act="dynSeed" data-v="${h(r.seed)}" aria-pressed="${trajectory.seed===r.seed}" aria-label="复验种子 ${h(r.seed)}，训练后${h(verdict(r))}"><i class="${r.success?'pass':''}"></i>${h(r.seed)}</button>`).join('')}</div>`
 const sensors={press:['行程 mm','滑块力 N','桌面力 N'],chair:['左扶手 N','右扶手 N','非手 N'],release:['桌面上托 N','手与工具 N','手与桌面 N']}
 if(trajectory.forces){
  const labels=sensors[recipeKey()]
  box.insertAdjacentHTML('beforeend',`<div class="sensors"><span>当前帧</span>${labels.map(v=>`<span>${v}</span>`).join('')}
   ${['baseline','policy'].map((k,i)=>`<b>${i?'训练后':'基线'}</b><code id="${k}Stroke"></code><code id="${k}Index"></code><code id="${k}Table"></code>`).join('')}</div>`)
 }
 if(recipeKey()==='press'){
  if(trajectory.forces)box.insertAdjacentHTML('beforeend',strokePlot(active))
 }else box.insertAdjacentHTML('beforeend',motionPlot(active))
 updateSensor()
}
function updateSensor(){
 $('#physicalCursor')?.setAttribute('transform','translate('+(500*fr/hi)+' 0)')
 if(!trajectory?.forces||!$('#policyStroke'))return
 for(const k of ['baseline','policy']){
  const f=trajectory.forces[k][fr]
  const values=recipeKey()==='chair'?[f[3],f[4],f[2]]:recipeKey()==='release'?[f[0],f[1],f[2]]:[trajectory[k][fr][88]*1000,f[5],f[6]]
  for(const [i,id] of ['Stroke','Index','Table'].entries())$('#'+k+id).textContent=fmtValue(values[i],3)
 }
}
function motionPlot(active){
 const chair=recipeKey()==='chair',dt=trajectory.dt
 const controls=chair?[['支撑段',6],['训练分支',10.2],['撤手阶段',11.12],['末秒',13.72]]:
  [['桌面首次承重',(active?.first_support_step??-1)*dt+dt],['末次手部接触',(active?.last_hand_step??-1)*dt+dt],['末段',1]]
 const jump=controls.filter(([,t])=>t>0&&t<=dt*(hi+1)).map(([label,t])=>
  btn('dynSeek',label+' '+t.toFixed(3)+' s','link',Math.max(0,Math.round(t/dt)-1))).join('')
 const trace=k=>{
  const q0=trajectory[k][0]
  return trajectory[k].map(q=>chair?1000*Math.hypot(q[81]-q0[81],q[82]-q0[82]):q[83]*1000)
 }
 const a=trace('baseline'),b=trace('policy')
 const low=Math.min(...a,...b),range=Math.max(1,Math.max(...a,...b)-low)
 const line=points=>points.map((v,i)=>(i*500/hi).toFixed(2)+','+(52-47*(v-low)/range).toFixed(2)).join(' ')
 const title=chair?'相对首帧的椅子水平位移':'工具中心高度'
 return `<div class="strokeBox"><div class="row hint"><span>${title} · mm</span><span>基线　<b class="mint">训练后</b></span></div>
 <svg viewBox="0 0 500 57" role="img" aria-label="${title}，基线和训练后">
 <polyline points="${line(a)}" stroke="var(--body)" fill="none" stroke-width="1.5"/>
 <polyline points="${line(b)}" stroke="var(--mint)" fill="none" stroke-width="1.7"/>
 <path id="physicalCursor" d="M0 0 V57" stroke="white" opacity=".65" stroke-width="2"/></svg>
 <div class="motionLinks">${jump}</div></div>`
}

async function dynExport(){
 const record=run,path=folder,token=runKey
 const files=[['run.json','实验记录'],['memory.json','本次记忆']]
 if(!gpuRun())files.unshift(['policy.npz','策略参数'],['replay.npz','配对轨迹与受力'],['history.json','训练历史'])
 const available=await Promise.all(files.map(async ([file,txt])=>{
  try{
   const res=await fetch(path+file,{method:'HEAD',cache:'no-store'})
   if(res.ok)return `<a download class="file" href="${path+file}"><span>${txt}</span><code>${file}</code>${ic('down')}</a>`
  }catch{}
  return ''
 }))
 if(token!==runKey)return
 const description=gpuRun()?'以下为已同步的记录。按作业卡的终端命令取回原生策略。':'只列出本次实验已经保存的文件。'
 sheet('实验产物',`<div class="overline">${h(record.id)} / ${gpuRun()?'GPU':'MuJoCo'}</div><h2>${h(recipe().title)}</h2><p>${description}</p>
 ${available.join('')||'<p>暂时没有可下载文件。</p>'}
 ${record.sha256?note('策略 SHA-256',`<code>${h(record.sha256)}</code>`):''}
 ${record.selected?.training?note('训练 · 复验',`<code>${h(record.selected.training)}<br>${h(record.selected.inspection)}</code>`):''}`)
}

function strokePlot(active){
 // Locate measured frames for review only. Official outcomes come from the episode report.
 const rows=trajectory.policy
 const gap=rows.findIndex((q,i)=>{
  const f=trajectory.forces.policy[i]
  return !(f[0]>.01&&f.slice(2,5).filter(x=>x>.01).length>=2&&f[6]<.01&&q[83]>1.2815)
 })
 let at=rows.reduce((idx,q,i)=>q[88]>rows[idx][88]?i:idx,0),label='行程峰值'
 if(active?.overtravel_steps>0){
  at=rows.findIndex(q=>q[88]*1000>5.001);label='首次超程'
 }else if(active?.support_rate<1&&gap>=0){
  at=gap;label='首次失托'
 }else if(active?.success&&Number.isFinite(active.first_press_s)){
  at=Math.round((active.first_press_s-run.dynamics.evaluate.start_s)/trajectory.dt)-1;label='首次达标'
 }
 const caption=at>=0&&at<rows.length?btn('dynSeek',ic('point',13)+label+' '+Math.round((at+1)*trajectory.dt*1000)+' ms','link',at):''
 const all=[...trajectory.policy,...trajectory.baseline].map(q=>q[88]*1000)
 const low=Math.min(0,...all),span=Math.max(5.1,...all)-low
 const y=n=>(53-(n-low)/span*49).toFixed(2)
 const line=k=>trajectory[k].map((q,i)=>(i*500/hi).toFixed(2)+','+y(q[88]*1000)).join(' ')
 return `<div class="strokeBox"><div class="row hint"><span>滑块行程 · 虚线 4 mm</span>${caption}</div>
 <svg viewBox="0 0 500 57" role="img" aria-label="同扰动基线与训练后滑块行程，虚线为 4 毫米">
 <path d="M0 ${y(4)} H500" stroke="var(--amber)" stroke-dasharray="3 5" opacity=".75"/>
 <polyline points="${line('baseline')}" stroke="var(--body)" fill="none" stroke-width="1.5"/>
 <polyline points="${line('policy')}" stroke="var(--mint)" fill="none" stroke-width="1.7"/>
 <path id="physicalCursor" d="M0 0 V57" stroke="white" opacity=".65" stroke-width="2"/></svg></div>`
}

