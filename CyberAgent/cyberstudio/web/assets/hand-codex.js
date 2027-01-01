/* Single-task Codex practice. Viewing the board only reads saved jobs.
 * Checking the local account, trying a policy and entering it are separate clicks. */
const HandCodex=(()=>{
 'use strict'
 const {el}=Flow, by=id=>document.getElementById(id)
 const panel=by('hb-practice'), body=by('hb-rounds'), launch=by('hb-launch'), alert=by('hb-message')
 const t=(zh,en)=>StudioLocale.lang==='zh'?zh:en
 const endpoint='/api/bench-codex'
 const running=job=>!!job&&['connecting','thinking','testing','stopping','submitting'].includes(job.status)
 const pendingVideo=job=>job?.status==='done'&&job.results?.some(r=>r.rendering===true&&!r.replay)
 const txt=(tag,text,cls)=>el(tag,{class:cls,text})
 const bar=(...nodes)=>el('div',{class:'hb-line'},nodes)
 const button=(text,onclick,primary=false,id)=>el('button',{type:'button',id,text,onclick,class:primary?'btn go':null})
 const note=(zh,en)=>txt('p',t(zh,en))
 const round=n=>t('第 '+n+' 轮','Round '+n)
 const language=(obj,field)=>t(obj[field],obj[field+'_en'])||obj[field]
 const visible=node=>{if(node.getBoundingClientRect().bottom>innerHeight||node.getBoundingClientRect().top<0)node.scrollIntoView({block:'nearest'})}

 let task, languageAtLoad, job, setup, token, busy, checking, picked, request, timer, serial=0
 let ready, refreshBoard, lastPaint='', confirming=false
 function url(id,check=false){
  const q=new URLSearchParams({kind:'hand',task})
  if(id)q.set('id',id)
  if(check)q.set('check','1')
  return endpoint+'?'+q
 }
 function remember(id){
  const here=new URL(location.href)
  if(id)here.searchParams.set('codex',id)
  else here.searchParams.delete('codex')
  history.replaceState(history.state,'',here)
 }
 function warn(text){
  alert.hidden=!text;alert.textContent=text||''
 }
 function cancelRead(){
  clearTimeout(timer)
  request?.abort();request=null
 }
 function accept(jobData){
  if(jobData&&(jobData.kind!=='hand'||jobData.task!==task))throw Error(t('没有找到本题的试做记录。','No matching practice session.'))
  job=jobData||null
 }
 function schedule(delay){
  clearTimeout(timer)
  if(task&&(running(job)||pendingVideo(job))&&!setup&&!busy&&!checking&&!document.hidden)
   timer=setTimeout(()=>read(false),running(job)?delay:3000)
 }
 function failure(error){
  warn(error.message||t('连接中断，请重试。','Connection lost. Please retry.'))
  alert.append(button(t('刷新','Refresh'),()=>read(false)))
  if(!job){
   body.replaceChildren(el('h3',{id:'hb-session',text:t('无法读取试做进度','Cannot read practice status')}))
   panel.hidden=false
  }
 }
 async function read(check){
  if(!task||busy)return
  cancelRead()
  const id=job?.id||new URLSearchParams(location.search).get('codex')
  const current=request=new AbortController()
  const timeout=setTimeout(()=>current.abort(),check?40000:12000)
  checking=check
  if(check){
   warn('')
   replay(null)
   setup=null;panel.hidden=false
   body.replaceChildren(el('h3',{id:'hb-session',text:t('正在检查本机 Codex…','Checking local Codex…')}))
   visible(panel)
  }
  updateLaunch()
  try{
   const res=await fetch(url(id,check),{cache:'no-store',signal:current.signal})
   const data=await res.json()
   if(current!==request)return
   if(!res.ok||data.error)throw Error(language(data,'error')||t('无法连接本机服务。','Cannot reach the local service.'))
   if(data.header&&data.token)token={header:data.header,value:data.token}
   if(id&&data.job?.id!==id)throw Error(t('这条试做记录已不可用。','This practice session is unavailable.'))
   const wasRunning=running(job)
   accept(data.job)
   warn('')
   if(check&&!running(job)){
    setup=data
    form()
    if(panel.getBoundingClientRect().top>=0&&panel.getBoundingClientRect().top<innerHeight)visible(panel)
   }else{
    showJob()
    if(wasRunning&&!running(job))refreshBoard()
   }
  }catch(e){
   if(current!==request)return
   const message=t('无法连接本机 Codex 服务，请检查后重试。','Could not connect to local Codex. Please retry.')
   if(check){
    setup={ready:false,reason:message}
    form()
   }else if(id||job)failure(e.name==='AbortError'?Error(message):e)
  }finally{
   clearTimeout(timeout)
   if(current===request){
    request=null;checking=false
    updateLaunch()
    schedule(1500)
   }
  }
 }

 async function send(payload){
  if(!task||!token||busy||checking)return
  cancelRead()
  const epoch=serial
  busy=true;warn('');updateLaunch()
  body.querySelectorAll('button,input').forEach(e=>{e.disabled=true})
  const deadline=new AbortController(), timeout=setTimeout(()=>deadline.abort(),30000)
  try{
   const res=await fetch(endpoint,{method:'POST',cache:'no-store',signal:deadline.signal,
    headers:{'Content-Type':'application/json',[token.header]:token.value},body:JSON.stringify(payload)})
   const data=await res.json()
   if(epoch!==serial)return
   if(!res.ok||data.error)throw Error(language(data,'error')||t('请求未能完成。','Request failed.'))
   if(!data.job)throw Error(t('未收到试做记录。','No session returned.'))
   accept(data.job)
   if(payload.action==='start'){
    remember(job.id);picked=null
   }
   setup=null;confirming=false;lastPaint=''
   showJob();refreshBoard()
  }catch(e){
   if(epoch!==serial)return
   confirming=false;lastPaint=''
   setup=null;showJob()
   const message=t('未能确认结果，请先刷新进度。','Check progress before trying again.')
   failure(e.name==='AbortError'?Error(message):e)
  }finally{
   clearTimeout(timeout)
   if(epoch===serial){
    busy=false;updateLaunch();schedule(600)
   }
  }
 }
 function updateLaunch(){
  launch.disabled=busy||checking||(!running(job)&&ready===false)
  launch.textContent=running(job)?t('查看进度','View progress'):job?.results?.length?t('再试一次','Try again'):
    t('用我的 Codex 试做','Try with my Codex')
 }
 launch.onclick=()=>{
  if(running(job)||setup){visible(panel);return}
  if(!job&&new URLSearchParams(location.search).has('codex'))remember(null)
  read(true)
 }
 function closeForm(){
  setup=null;warn('');lastPaint=''
  showJob()
  schedule(1500)
  launch.focus({preventScroll:true})
 }
 function form(){
  const data=setup
  if(!data)return
  panel.hidden=false
  const cancel=button(t('取消','Cancel'),closeForm)
  const title=txt('h3',task+t(' · 单个布局练习',' · Single-layout practice'))
  title.id='hb-session'
  if(!data.ready||!token||!data.model){
   body.replaceChildren(title,txt('p',language(data,'reason')||t('请确认已安装 Codex 并登录。','Check that Codex is installed and signed in.')),
    bar(button(t('重新检查','Check again'),()=>read(true)),cancel))
   if(!by('hb-manual').hidden)by('hb-manual').open=true
   return
  }
  const name=el('input',{id:'hb-name',type:'text',maxlength:32,value:job?.name||'Codex',autocomplete:'off',spellcheck:'false',pattern:'[a-zA-Z0-9][a-zA-Z0-9_\\-]{0,31}'})
  const rounds=el('div',{class:'hb-tabs',role:'group','aria-label':t('练习轮数','Rounds')})
  const consent=el('input',{type:'checkbox',id:'hb-consent',autocomplete:'off'})
  const error=txt('p','','hb-warning')
  const budget=txt('p','','hb-budget')
  let planned=1
  const start=button('',()=>{if(consent.checked&&name.validity.valid&&name.value)send({
    action:'start',kind:'hand',task,model:data.model,name:name.value,rounds:planned,consent:'one-session'
  })},true,'hb-start')
  function sync(){
   for(const [i,opt] of [...rounds.children].entries())opt.setAttribute('aria-pressed',String(i+1===planned))
   budget.textContent=planned===1?
    t('Codex 编写策略，在本机仿真一次。练习不计排名。','Codex writes a policy and tests it in one local simulation. Practice is unranked.'):
    t('每轮在同一布局测试，Codex 根据结果调整下一轮策略。练习不计排名。','Codex uses each result to adjust the policy for the same layout. Practice is unranked.')
   start.textContent=t('开始 '+planned+' 轮练习','Run '+planned+(planned===1?' round':' rounds'))
   const valid=name.value&&name.validity.valid
   error.hidden=!!valid
   error.textContent=valid?'':t('策略名以英文字母或数字开头，可使用短横线和下划线。','Use letters, numbers, hyphens or underscores. Start with a letter or number.')
   start.disabled=!consent.checked||!valid
  }
  for(const n of [1,2,3])rounds.append(button(String(n),()=>{planned=n;sync()}))
  consent.onchange=name.oninput=sync
  body.replaceChildren(bar(title,txt('span',data.model,'hb-model')),budget,
   el('div',{class:'hb-form'},[
    el('label',{for:'hb-name'},[t('策略名','Policy name'),name]),
    bar(txt('span',t('练习轮数','Rounds')),rounds)
   ]),error,el('label',{class:'hb-consent',for:'hb-consent'},[
    consent,t('允许本次练习将任务、初始状态和评测摘要发送给我的 Codex 模型服务。','For this session, share the task, initial state and evaluation summaries with my Codex provider.')
   ]),bar(start,cancel))
  consent.checked=false;sync()
 }


 // Only show measured values. They explain the result; the evaluator owns the verdict.
 function measurements(m={}){
  const values={
   A1:[[t('放回偏差','Return error'),m.end_mm,'mm','< 14'],[t('放回角度误差','Rotation error'),m.end_deg,'°','< 12'],
       [t('扳机行程','Trigger travel'),m.contact?.trigger_max_mm,'mm','≥ 4']],
   A2:[[t('平移距离','Chair travel'),m.travel_mm,'mm','310–395'],[t('落点偏差','Target error'),m.target_mm,'mm','< 30'],
       [t('最大倾角','Max tilt'),m.tilt_max_deg,'°','< 6']],
   A3:[[t('底盒抬升范围','Box lift range'),m.lift_mm,'mm','> 200'],[t('盒盖间距','Lid separation'),m.gap_mm,'mm','> 90'],
       [t('餐盘位移','Plate movement'),m.plate_mm,'mm','< 3']],
   A4:[[t('B 杯','Glass B'),m.final_AB_ml?.[1],'mL','150.43 ±10%'],[t('A 杯','Glass A'),m.final_AB_ml?.[0],'mL','91.63 ±10%'],
       [t('洒出量','Spilled'),m.spill_ml,'mL','≤ 5']],
   A5:[[t('扳机行程','Trigger travel'),m.peak_slider_mm,'mm','≥ 4'],[t('末端净距','Final clearance'),m.final_gap_mm,'mm','≥ 50'],
       [t('独立燃烧','Self-sustained'),m.post_s,'s','≥ 2']]
  }[task].filter(v=>Number.isFinite(v[1]))
  return values.length?el('div',{class:'hb-metrics'},values.map(([label,value,unit,ref])=>
    el('div',{},[txt('span',label),txt('strong',fmt(value)+' '+unit),txt('small',t('目标 ','Target ')+ref+' '+unit)])
  )):null
 }
 const fmt=value=>value.toLocaleString(t('zh-CN','en-US'),{maximumFractionDigits:2})
 function forceChart(trace=[]){
  const points=(trace||[]).filter(p=>[p?.t,p?.left,p?.right].every(Number.isFinite))
  if(!points.length)return null
  const first=points[0].t,last=points[points.length-1].t
  const max=points.reduce((n,p)=>Math.max(n,p.left,p.right),0)
  const y=v=>92-v/Math.max(max,0.001)*84, x=v=>(v-first)/Math.max(last-first,.001)*600
  const title=t('双手接触力','Hand contact force')
  const NS='http://www.w3.org/2000/svg'
  const shape=(tag,attrs)=>{
   const n=document.createElementNS(NS,tag)
   for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v)
   return n
  }
  const chart=shape('svg',{viewBox:'0 0 600 100',preserveAspectRatio:'none',role:'img','aria-label':title})
  for(const i of [8,50,92])chart.append(shape('path',{d:'M0 '+i+' h600',stroke:'var(--hair-2)','stroke-dasharray':i===50?'3 3':'none'}))
  const legend=el('div',{class:'hb-trace-key'})
  const readouts=[]
  for(const side of ['left','right']){
   const color=side==='left'?'#91c8ff':'#e7bc68'
   chart.append(shape('polyline',{points:points.map(p=>x(p.t)+','+y(p[side])).join(' '),
    stroke:color,'stroke-width':2,'vector-effect':'non-scaling-stroke',fill:'none','stroke-linejoin':'round'}))
   const label=txt('span',side==='left'?t('左手','Left'):t('右手','Right'))
   const value=txt('b','')
   label.style.color=color;label.append(' ',value);legend.append(label)
   readouts.push(p=>{value.textContent=fmt(p[side])+' N'})
  }
  const marker=shape('path',{stroke:'#f8fffe','vector-effect':'non-scaling-stroke'})
  chart.append(marker)
  const clock=txt('span','')
  legend.append(clock)
  const scrub=el('input',{type:'range',min:0,max:points.length-1,value:points.length-1,step:1,
    'aria-label':t('查看各时刻的接触力','Inspect force at a time point')})
  const show=i=>{
   const p=points[i]
   for(const render of readouts)render(p)
   clock.textContent=fmt(p.t)+' s'
   marker.setAttribute('d','M'+Math.min(599.5,Math.max(.5,x(p.t)))+' 0 v100')
   scrub.setAttribute('aria-valuetext',[...legend.children].map(x=>x.textContent).join(', '))
  }
  scrub.oninput=()=>show(Number(scrub.value))
  show(points.length-1)
  const result=el('figure',{class:'hb-trace'},[
   el('figcaption',{},[txt('b',title),legend]),chart,
   bar(txt('span',fmt(first)+' s'),txt('span',max?t('采样峰值 ','Sample peak ')+fmt(max)+' N':
    t('采样点未检测到接触力','No contact in samples')),txt('span',fmt(last)+' s'))
  ])
  if(points.length>1&&!running(job))result.append(scrub)
  return result
 }

 function outcome(result){
  const title=result.success?t('本轮通过','Round passed'):t('本轮未通过','Round failed')
  const head=txt('strong',title,result.success?'hb-passed':'hb-warning')
  const tally=result.ticks<result.budget?txt('span',t('仿真提前结束','Simulation ended early'),'hb-meta'):
   Number.isFinite(result.total)&&result.total>0?
    txt('span',t('检查通过 ','Checks passed ')+result.passed+' / '+result.total,'hb-meta'):null
  const box=el('div',{class:'hb-outcome'},[bar(head,tally)])
  if(result.identical)box.append(note('与已发布示范的动作完全相同，上榜时不计分。','These actions exactly match a demonstration and earn no leaderboard credit.'))
  const failures=(result.failures||[]).map(f=>t(f.zh,f.en)).filter(Boolean)
  if(failures.length){
   const list=failures.slice(0,2).map(x=>txt('li',x))
   box.append(el('ul',{},list))
   if(failures.length>2){
    const n=failures.length-2
    box.append(el('details',{id:'hb-more-failures'},[
     txt('summary',t('其他 '+n+' 项未通过','Show '+n+' more failed checks')),
     el('ul',{},failures.slice(2).map(x=>txt('li',x)))
    ]))
   }
  }
  const measured=measurements(result.metrics)
  if(measured)box.append(measured)
  return box
 }
 function tabs(results){
  const options=el('div',{class:'hb-tabs hb-round-tabs',role:'group','aria-label':t('选择练习轮次','Choose a practice round')})
  for(const result of results){
   const btn=button(round(result.round)+' · '+(result.success?t('通过','Pass'):t('失败','Fail')),()=>{
    picked=result.round;confirming=false;showJob()
   })
   btn.setAttribute('aria-pressed',String(result.round===picked))
   options.append(btn)
  }
  return options
 }
 function submitBar(r){
  const download=el('a',{download:'',href:endpoint+'/policy?'+new URLSearchParams({kind:'hand',task,id:job.id,round:r.round}),
    text:t('下载策略 ↓','Download policy ↓')})
  if(job.submission){
   const {status,score,rank}=job.submission
   const ranked=Number.isFinite(score)&&rank?t('单项第 '+rank+' 名','Rank '+rank)+' · '+fmt(score)+'%':t('已计入单项榜','Ranked')
   const message=status==='complete'?ranked:status==='paused'||status==='error'?t('评测已中断','Evaluation interrupted'):t('正在评测 60 个布局','Evaluating 60 layouts')
   return bar(txt('strong',round(job.submission.round)+' · '+message),button(t('查看榜单 ↓','View board ↓'),()=>by('handboard').scrollIntoView({block:'start'})),download)
  }
  if(!['done','stopped'].includes(job.status)||!ready)return bar(download)
  if(!confirming)return bar(button(t('用第 '+r.round+' 轮策略打榜','Enter round '+r.round),()=>{
   confirming=true;showJob();visible(by('hb-confirmation'))
  },true,'hb-enter'),download)
  return el('div',{id:'hb-confirmation'},[
   txt('strong',t('确认用第 '+r.round+' 轮策略评测 '+task+' 的 60 个布局？','Run round '+r.round+' on all 60 '+task+' layouts?')),
   note('将在本机后台逐个仿真，耗时可能较长。全部完成后自动排名。','Local evaluation runs in the background and may take a while. Scores appear after all 60 tests.'),
   bar(button(t('确认评测 60 个布局','Confirm 60 layouts'),()=>send({action:'submit',id:job.id,round:r.round}),true,'hb-confirm'),
       button(t('取消','Cancel'),()=>{confirming=false;showJob();by('hb-enter')?.focus({preventScroll:true})}))
  ])
 }

 // A round may finish rendering after the verdict. Leave the player outside
 // the live metrics so background updates cannot interrupt playback.
 function replay(result){
  const slot=by('hb-replay')
  let src=''
  if(result?.replay){
   try{
    const link=new URL(result.replay,location.origin)
    const q=link.searchParams
    if(link.origin===location.origin&&link.pathname===endpoint+'/replay'&&[...q].length===4&&
       q.get('kind')==='hand'&&q.get('task')===task&&q.get('id')===job.id&&q.get('round')===String(result.round))
     src=link.pathname+link.search
   }catch{}
  }
  const preparing=!src&&result?.rendering===true&&job.status==='done'
  const key=src||(preparing?'pending':'')
  if(slot.dataset.key===key)return
  const previous=slot.querySelector('video')
  if(previous){
   previous.pause()
   previous.removeAttribute('src')
   previous.load()
  }
  slot.dataset.key=key
  slot.replaceChildren()
  slot.hidden=!key
  if(preparing)slot.append(note('正在生成本轮回放…','Preparing the replay for this round…'))
  if(!src)return
  const label=t('回看本轮动作','Watch this round')
  const fold=el('details',{},[
   txt('summary',label),
   note('根据本轮仿真姿态重建，约 10 帧/秒。火焰和液体状态以裁判记录为准。',
    'Reconstructed from this simulation at about 10 fps. The evaluator checks flames and liquid independently.')
  ])
  fold.addEventListener('toggle',()=>{
   if(slot.dataset.key!==src||!fold.isConnected)return
   const video=fold.querySelector('video')
   if(!fold.open){video?.pause();return}
   if(!video){
    const player=el('video',{controls:'',playsinline:'',preload:'metadata','aria-label':label})
    player.muted=true
    player.onerror=()=>{if(fold.isConnected&&slot.dataset.key===src)slot.hidden=true}
    fold.append(player)
    player.src=src
   }
  })
  slot.append(fold)
 }

 function showJob(){
  updateLaunch()
  if(!job){replay(null);panel.hidden=true;body.replaceChildren();return}
  panel.hidden=false
  const results=job.results||[], active=running(job), p=job.progress||{}
  const runningTrial=active&&job.status!=='submitting'
  const selected=results.find(r=>r.round===(picked??job.submission?.round))||results[results.length-1]
  if(selected&&!runningTrial)picked=selected.round
  replay(runningTrial?null:selected)
  const stateKey=JSON.stringify([job,picked,confirming,ready],(k,v)=>
   k==='updated'||k==='rendering'||k==='replay'?undefined:v)
  if(stateKey===lastPaint)return
  const focus=document.activeElement, focusId=body.contains(focus)&&focus.id
  lastPaint=stateKey
  const labels={
   connecting:t('连接 Codex','Connecting to Codex'),thinking:t('Codex 正在编写策略','Codex is writing a policy'),
   testing:t('本机仿真中','Simulating locally'),stopping:t('正在停止','Stopping'),
   done:t('练习完成','Practice complete'),stopped:t('练习已停止','Practice stopped'),
   submitting:t('正在提交评测','Submitting for evaluation'),error:t('练习中断','Practice interrupted')
  }
  const title=txt('h3',task+' · '+(labels[job.status]||t('练习','Practice')))
  title.id='hb-session'
  const header=bar(title,txt('span',job.name,'hb-model'))
  const nodes=[header]
  if(runningTrial){
   header.append(txt('span',t('第 '+job.round+' / '+job.rounds+' 轮','Round '+job.round+' of '+job.rounds),'hb-count'))
   const stop=button(t('停止','Stop'),()=>send({action:'stop',id:job.id}),false,'hb-stop')
   stop.disabled=job.status==='stopping'
   header.append(stop)
   const testing=job.status==='testing'
   const percent=testing&&p.budget>0&&Number.isFinite(p.tick)?Math.max(0,Math.min(100,100*p.tick/p.budget)):null
   const progress=el('progress',{max:100,value:percent,'aria-label':title.textContent})
   nodes.push(bar(progress,percent!==null?txt('span',Math.floor(percent)+'%','hb-meta'):null))
   if(testing&&p.trace?.length)nodes.push(forceChart(p.trace))
   if(results.length)nodes.push(bar(...results.map(r=>txt('span',round(r.round)+' · '+(r.success?t('通过','Pass'):t('未通过','Fail')),'hb-meta'))))
  }else if(selected){
   if(results.length>1)nodes.push(tabs(results))
   const plot=forceChart(selected.trace)
   nodes.push(el('div',{class:'hb-evidence'},[outcome(selected),plot]),submitBar(selected))
  }
  if(job.error)nodes.push(txt('p',language(job,'error'),'hb-warning'))
  body.replaceChildren(...nodes.filter(Boolean))
  if(focusId)by(focusId)?.focus({preventScroll:true})
 }

 function select(id,refresh){
  if(id===task&&languageAtLoad===StudioLocale.lang)return
  ++serial;cancelRead()
  task=id;languageAtLoad=StudioLocale.lang;refreshBoard=refresh
  job=setup=token=picked=null
  ready=null;busy=checking=confirming=false;lastPaint=''
  launch.hidden=!task;launch.disabled=true
  panel.hidden=true;body.replaceChildren();replay(null);warn('')
  if(!task)return
  updateLaunch()
  read(false)
 }
 function updateBoard(data){
  if(!task||data.task!==task)return
  const wasReady=ready
  ready=data.ready
  if(!ready&&setup)closeForm()
  updateLaunch()
  if(wasReady!==ready&&job&&!setup&&!busy&&!checking)showJob()
  const sub=job?.submission
  if(sub&&!busy&&!checking&&!setup&&!request){
   const report='/api/handbench/report?run='+sub.run
   const entry=[...data.rows,...data.recent].find(row=>row.report===report)
   if(entry&&((entry.status||'complete')!==sub.status||entry.rank&&entry.rank!==sub.rank))read(false)
  }
 }
 document.addEventListener('visibilitychange',()=>{
  if(document.hidden){clearTimeout(timer);by('hb-replay').querySelector('video')?.pause()}
  else if(task&&!checking&&!setup&&!busy&&(running(job)||pendingVideo(job)))read(false)
 })
 return {select,updateBoard}
})()
