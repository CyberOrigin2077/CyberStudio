/* Read-only scores. Practice and explicit submissions are handled by HandCodex. */
const HandBoard=(()=>{
 'use strict'
 const {el}=Flow, by=id=>document.getElementById(id)
 const root='https://huggingface.co/datasets/4agi/CyberHand-Bench'
 const revision='47c1979e608a9a4300ca574c08d28585fc659b06'
 const dataset=root+'/tree/'+revision
 const t=(zh,en)=>StudioLocale.lang==='zh'?zh:en
 StudioLocale.register({enToZh:{
  'Choose a task and test your policy on 60 known layouts in simulation.':'选一道题，测试你的策略在 60 个已知仿真布局中的表现。',
  'Compete & view scores ↓':'参赛与榜单 ↓','Key checks':'验收要点','Scoring and sources':'计分规则与数据来源','Full rules ↗':'完整规则 ↗',
  'Each layout must pass every check, including timing. Exact replays of demonstration controls earn no credit. Timeouts and invalid controls count as failures. The overall score averages all five tasks equally.':'每个布局须通过全部检查，含任务时间要求。原样回放示范动作不计分，超时或提交无效动作按失败计算。总榜取五项得分的平均值。',
  'Light three candles':'站姿点三烛','Pull out a chair':'拉椅放稳','Light the cake candle':'坐姿点蜡烛',
  'Pick up the lighter with the left hand and press with the index finger.':'左手拿起点火枪，用食指扣扳机。',
  'Light 3 → 2 → 1 once each. Each must burn on its own for 2 s.':'按 3 → 2 → 1 各点燃一次，每根独立燃烧至少 2 秒。',
  'Return the lighter within 14 mm and 12°, then let go.':'放回误差小于 14 mm 和 12°，放稳后松手。',
  'Support both armrests and lift 8–78 mm.':'双手持续托住扶手，最大抬升高度在 8–78 mm 之间。',
  'Move 310–395 mm and finish less than 30 mm from the target.':'拉出 310–395 mm，落点距目标小于 30 mm。',
  'Keep tilt below 6° and landing force below 200 N. Release the chair.':'倾角小于 6°，落地冲击低于 200 N，放稳后松手。',
  'Lift the stack over 200 mm. Remove the red box and sit down.':'整摞盒子抬高超过 200 mm，取下红盒后坐下。',
  'Move the glue gun over 50 mm and set the red box on the plate.':'把胶枪移开超过 50 mm，将红盒放到盘子上。',
  'Separate the lid and box centres by more than 90 mm. Keep other objects in place.':'开盖后，盒盖和盒身中心相距超过 90 mm。避免碰动周围物体。',
  'Pass right to left for B, then back to the right for A.':'右手取瓶，交给左手倒 B 杯，再交回右手倒 A 杯。',
  'Pour 150.43 mL into B and 91.63 mL into A, each within ±10%.':'B 杯约 150.43 mL，A 杯约 91.63 mL，各允许 ±10% 偏差。',
  'Pick up with the left hand. Press with the index finger.':'左手拿起点火枪，用食指扣扳机。',
  'Release the trigger and keep the tip at least 50 mm from the wick.':'松开扳机，将枪口移到距灯芯至少 50 mm 处。'
 },rules:[[/^(A[1-5]) · 60 layouts$/,'$1 · 60 个布局']]})

 const board=by('handboard'),content=by('board-content'),copy=by('board-copy')
 const hint=by('board-hint'),manual=by('board-manual'),worker=by('board-worker')
 let task,scope,timer,request,revisionNumber=0,lastView=''
 const instruction=(record,field)=>t(record[field],record[field+'_en'])||record[field]
 const percent=value=>Number(value).toLocaleString('en-US',{maximumFractionDigits:2})+'%'
 const normalHint=()=>t('粘贴给本机 Codex，运行后在这里查看进度。','Paste into local Codex. Progress will appear here.')

 async function copyPrompt(prompt){
  const serial=revisionNumber
  by('hb-manual').open=true
  manual.hidden=true
  try{
   await navigator.clipboard.writeText(prompt)
   if(serial===revisionNumber)hint.textContent=t('已复制。粘贴给本机 Codex 开始评测。','Copied. Paste into local Codex to start the evaluation.')
  }catch{
   if(serial!==revisionNumber)return
   hint.textContent=t('请手动复制下面的指令，粘贴给本机 Codex。','Copy the selected instructions and paste into local Codex.')
   manual.hidden=false;manual.value=prompt;manual.focus();manual.select()
  }
 }

 function detailsOf(row){
  const extra=el('div',{class:'hb-detail'})
  const counts=[t('任务成功 ','Task successes ')+row.successes]
  if(row.identical)counts.push(t('原样回放 ','Exact replays ')+row.identical)
  if(row.finished){
   const date=new Date(row.finished)
   if(Number.isFinite(date.getTime()))counts.push(date.toLocaleString(t('zh-CN','en-GB'),{dateStyle:'short',timeStyle:'short'}))
  }
  extra.append(el('p',{text:counts.join(' · ')}))
  if(row.failures?.length){
   extra.append(el('ul',{},row.failures.map(f=>el('li',{text:t(f.zh,f.en)+' × '+f.count}))))
  }
  if(row.report?.startsWith('/api/handbench/report?run=')){
   extra.append(el('a',{href:row.report,download:'',text:t('下载评测记录 JSON ↓','Download JSON report ↓')}))
  }
  return extra
 }

 function ranking(rows){
  if(!rows.length)return el('p',{class:'hb-empty',text:t('暂无上榜成绩。完成全部布局后自动排名。','No scores yet. Complete all layouts to enter the leaderboard.')})
  const headings=[t('排名','Rank'),t('策略','Policy'),t('计分次数','Credited'),t('得分','Score')]
  const list=el('div',{class:'hb-ranks'},el('div',{class:'hb-rank hb-labels'},headings.map(text=>el('span',{text}))))
  for(const row of rows){
   const summary=el('summary',{class:'hb-rank'},[
    el('span',{text:row.rank}),policyName(row),
    el('span',{text:row.eligible+' / '+row.expected}),el('b',{text:percent(row.score)})
   ])
   list.append(el('details',{'data-record':row.report},[summary,detailsOf(row)]))
  }
  return list
 }

 function policyName(row){
  const label=el('strong',{text:row.name}),date=new Date(row.started)
  if(row.started&&Number.isFinite(date.getTime()))label.append(el('small',{text:date.toLocaleString(t('zh-CN','en-GB'),{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false})}))
  return label
 }

 function recent(row){
  const states={
   running:t('评测中','Running'),paused:t('已暂停','Paused'),error:t('评测中断','Interrupted'),
   partial:t('未完成','Incomplete'),practice:t('练习 · 不计榜','Practice · unranked')
  }
  const title=el('summary',{},[el('span',{text:states[row.status]||states.partial}),policyName(row),el('span',{text:row.evaluated+' / '+row.expected})])
  const card=el('div',{class:'hb-run'},[
   el('details',{'data-record':row.report},[title,detailsOf(row)]),
   el('progress',{value:row.evaluated,max:row.expected,'aria-label':t('已测布局','Evaluated layouts')})
  ])
  const resume=instruction(row,'resume_prompt')
  if(resume)card.append(el('button',{type:'button',text:t('复制续跑指令','Copy resume prompt'),onclick:()=>copyPrompt(resume)}))
  return card
 }

 function paint(data){
  const prompt=instruction(data,'prompt')
  copy.disabled=!data.ready||!prompt
  copy.onclick=()=>copyPrompt(prompt)
  hint.hidden=!data.ready
  worker.hidden=data.ready
  worker.textContent=data.ready?'':t(data.message,data.message_en)||t('本机评测环境尚未就绪。','The local evaluator is not ready.')
  by('hb-manual').hidden=!data.ready
  HandCodex.updateBoard(data)
  const view=JSON.stringify([data.rows,data.recent])
  if(view===lastView)return
  const opened=new Set([...content.querySelectorAll('details[open][data-record]')].map(n=>n.dataset.record))
  lastView=view
  const practice=data.recent.filter(r=>r.status==='practice')
  const folded=el('details',{class:'hb-past','data-record':'practice'},[
   el('summary',{text:t('练习记录 · '+practice.length,'Practice runs · '+practice.length)}),...practice.map(recent)
  ])
  content.replaceChildren(...data.recent.filter(r=>r.status!=='practice').map(recent),ranking(data.rows))
  if(practice.length)content.append(folded)
  for(const detail of content.querySelectorAll('details[data-record]'))detail.open=opened.has(detail.dataset.record)
 }

 async function refresh(){
  clearTimeout(timer)
  if(!task||document.hidden||document.documentElement.dataset.static)return
  request?.abort()
  const current=request=new AbortController()
  const deadline=setTimeout(()=>current.abort(),15000)
  let interval=10000
  try{
   const res=await fetch('/api/handbench/board?task='+scope,{cache:'no-store',signal:current.signal})
   if(!res.ok)throw new Error()
   const data=await res.json()
   if(request!==current)return
   if(data.task!==scope||!Array.isArray(data.rows)||!Array.isArray(data.recent))throw new Error()
   paint(data)
   if(data.recent.some(row=>row.status==='running'))interval=3000
  }catch{
   if(request!==current)return
   lastView='';worker.hidden=true;copy.disabled=true;by('hb-manual').hidden=true
   content.replaceChildren(el('div',{class:'hb-bar hb-error'},[
    el('p',{text:t('无法读取本机榜单，请检查 CyberStudio 服务。','Cannot load the local leaderboard. Check the CyberStudio server.')}),
    el('button',{type:'button',text:t('重试','Retry'),onclick:refresh})
   ]))
  }finally{
   clearTimeout(deadline)
   if(request===current)timer=setTimeout(refresh,interval)
  }
 }

 function select(id){
  revisionNumber++;lastView='';clearTimeout(timer);request?.abort();request=null
  task=id;board.hidden=!task
  manual.value='';manual.hidden=true;worker.hidden=true
  copy.disabled=true;copy.onclick=null
  if(!id){HandCodex.select(null);return}
  const all=new URLSearchParams(location.search).get('board')==='all'
  scope=all?'all':task
  const local=!document.documentElement.dataset.static
  HandCodex.select(local&&!all?task:null,refresh)
  const fallback=by('hb-manual')
  fallback.hidden=true
  fallback.open=all
  fallback.querySelector('summary').textContent=all?t('总榜参赛方式','Enter all five tasks'):t('在 Codex 对话中手动参赛','Enter from a Codex chat')
  by('protocol').href=root+'/blob/'+revision+'/evaluation/'+t('PROTOCOL_zh.md','PROTOCOL.md')
  by('board-title').textContent=t('本机复现榜','Local leaderboard')
  by('board-tabs').setAttribute('aria-label',t('选择榜单','Select leaderboard'))
  by('board-one').textContent=task+t(' 单项榜',' task')
  by('board-all').textContent=t('五项总榜','All 5 tasks')
  by('board-one').setAttribute('aria-pressed',String(!all))
  by('board-all').setAttribute('aria-pressed',String(all))
  by('board-criteria').textContent=all?t('测满 300 个布局，按五项平均分排名。','Complete 300 layouts. Ranked by the mean of all five tasks.'):t('测满 60 个布局，按成功率排名。原样回放不计分。','Complete 60 layouts. Ranked by success rate, excluding exact replays.')
  copy.textContent=all?t('复制总榜参赛指令','Copy all-task prompt'):t('复制 '+task+' 参赛指令','Copy '+task+' prompt')
  manual.setAttribute('aria-label',t('参赛指令','Instructions for Codex'))
  hint.textContent=normalHint()
  content.replaceChildren(el('p',{class:'hb-empty',text:t('正在读取本机成绩…','Loading local scores…')}))
  hint.hidden=copy.hidden=!local
  if(!local){
    content.replaceChildren(el('p',{class:'hb-empty',text:t('本机版支持策略评测与排名，请在本机打开 CyberStudio。','Open the local CyberStudio app to evaluate policies and view rankings.')}))
    return
  }
  refresh()
 }
 function changeScope(all){
  if(!task||all===(scope==='all'))return
  const url=new URL(location.href)
  if(all)url.searchParams.set('board','all')
  else url.searchParams.delete('board')
  history.replaceState(history.state,'',url)
  select(task)
 }
 by('board-all').onclick=()=>changeScope(true)
 by('board-one').onclick=()=>changeScope(false)
 addEventListener('studio-language',()=>select(task))
 document.addEventListener('visibilitychange',refresh)
 return {select,dataset}
})()
