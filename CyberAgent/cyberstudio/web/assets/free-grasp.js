// Only explicit actions create a session, evaluate a frozen policy or enter a score.
const $=id=>document.getElementById(id)
const t=(zh,en)=>StudioLocale.lang==='zh'?zh:en
const node=(tag,content,cls)=>{
  const e=document.createElement(tag)
  if(content!=null)e.textContent=content
  if(cls)e.className=cls
  return e
}
const text=(id,value)=>{$(id).textContent=value}
const button=(label,fn,cls)=>{
  const b=node('button',label,cls)
  b.type='button'
  b.onclick=fn
  return b
}
const label=(el,value)=>{el.title=value;el.setAttribute('aria-label',value)}
const dict={
  title:['水勺 · 自由抓取','Water ladle · Free grasp'],
  goal:['用 Wuji 左手拿起水勺，离开桌面持稳 1 秒。','Lift the ladle with the Wuji left hand and hold it clear of the table for 1 second.'],
  rules:['评分规则','Scoring'],import:['导入策略','Import policy'],new:['新挑战','New challenge'],
  runs:['实验记录','Sessions'],search:['探索轮次','Exploration'],stop:['停止','Stop'],
  download:['下载冻结策略','Download frozen policy'],choose:['选择条件回放','Select a trial'],
  source:['下载源码','Download code'],kit:['下载练习包 ↓','Practice kit ↓'],
  alternative:['也可用其他 Agent 生成动作，再导入策略。','Use another agent to generate a trajectory and import it here.'],
  method:['探索方式','Exploration method'],codeMode:['编写策略','Write code'],tuneMode:['调整参数','Tune settings'],
  heldCount:['持稳次数','Holds'],passKey:['✓ 持稳','✓ Held'],turnKey:['↻ 持稳 · 转角 >30°','↻ Held · turn >30°'],failKey:['× 失败','× Failed'],
  review:['本次结果','Trial result'],board:['自由抓取 · 本机榜','Free grasp · Local board'],
  refresh:['刷新成绩','Refresh scores'],baseline:['预设抓法基线','Preset baseline'],
  play:['播放','Play'],pause:['暂停','Pause'],seek:['回放进度','Playback position'],speed:['切换播放速度','Playback speed'],full:['切换全屏','Toggle full screen'],
  name:['榜单昵称','Leaderboard name'],budget:['探索轮数','Rounds'],file:['选择 JSON 策略','Select a JSON policy'],
  example:['下载策略样例','Download example policy'],schema:['文件格式','File format'],
  check:['检查连接','Check connection'],consent:['允许本机 Codex 将本次任务、模型几何和仿真结果摘要发送给已登录的模型服务。','Allow local Codex to send this task, model geometry and simulation summaries to the signed-in model service for this session.'],
  authorizeCode:['允许本机 Codex 在独立练习目录中编写并运行 Python，并将本次任务、代码和仿真数据发送给已登录的模型服务。','Allow local Codex to write and run Python in a separate practice folder and send this task, code and simulation data to the signed-in model service.'],
  retry:['重试','Retry'],close:['关闭','Close'],cancel:['取消','Cancel']
}
const tr=key=>t(...dict[key])
const phase={
  connecting:['连接 Codex','Connecting'],thinking:['设计抓法','Planning grips'],testing:['试抓中','Simulating'],
  frozen:['已冻结','Frozen'],evaluating:['评测中','Evaluating'],submitting:['上榜复测','Verifying'],evaluated:['已评测','Evaluated'],ranked:['已上榜','Ranked'],
  stopped:['已停止','Stopped'],error:['已中断','Interrupted']
}
const busy=j=>!!j&&['connecting','thinking','testing','evaluating','submitting'].includes(j.status)
const coding=j=>j?.mode==='code'
const methodName=j=>coding(j)?tr('codeMode'):j?.rounds?tr('tuneMode'):tr('import')
const stateText=stage=>phase[stage]?t(...phase[stage]):''
const atRound=n=>t('第 '+n+' 轮','Round '+n)
const optionName=n=>t('方案 ','Grip ')+String.fromCharCode(65+n)
const total=(c)=>c?.trials?.length||c?.score?.trials||0
const held=c=>c?.score?.held??0
const ratio=c=>c?.score?held(c)+' / '+total(c):'–'
const num=(v,d=1)=>v==null?'–':Number(Number(v).toFixed(d)).toString()
const when=iso=>{
  const date=new Date(iso)
  if(!Number.isFinite(date.getTime()))return ''
  const two=n=>String(n).padStart(2,'0')
  return two(date.getMonth()+1)+'/'+two(date.getDate())+' '+two(date.getHours())+':'+two(date.getMinutes())
}
const reason=(row,field='error')=>t(row?.[field],row?.[field+'_en'])||''
const rotate=q=>q?.held&&!q.clean
const tone=q=>!q?.held?'miss':rotate(q)?'turn':'yes'
const api='/api/free-grasp'
const url=(part,obj)=>api+part+'?'+new URLSearchParams(obj)
const frozen=j=>j&&['frozen','evaluating','evaluated','submitting','ranked'].includes(j.status)
const maxBytes=256*1024
const nativeFile=t=>t instanceof File&&t.size>0&&t.size<=maxBytes
let state={}, job, token, loaded=false, waiting=false, poll=0, revision=0
let selected={round:null,candidate:null,trial:null}, follow=true
let dialogAction, probe, checking=false, probeId=0, lastCodeId
const fromUrl=()=>{
  const p=new URLSearchParams(location.search)
  return {id:p.get('id'),round:p.get('round'),candidate:p.get('candidate'),trial:p.has('trial')?Number(p.get('trial'))-1:null}
}
const rounds=()=>job?.history||[]
const currentRound=()=>rounds().find(h=>String(h.round)===String(selected.round))
const final=()=>selected.round==='final'&&job?.final
const visible=()=>final()||currentRound()?.candidates.find(c=>c.id===selected.candidate)
const trial=()=>visible()?.trials?.[selected.trial]
const valid=c=>c?.status!=='invalid'&&!!c?.score&&!!c?.trials?.length
const candidateById=id=>rounds().flatMap(r=>r.candidates).find(c=>c.id===id)
const roundBest=r=>r?.candidates.find(c=>c.id===r.best)||r?.candidates.find(valid)||r?.candidates[0]
const bestRound=()=>rounds().find(h=>h.candidates.some(c=>c.id===job.best))
const bestPoint=c=>{
  const trials=c?.trials||[]
  const heldIndex=trials.findIndex(v=>v.clean)
  if(heldIndex>=0)return heldIndex
  const tilted=trials.findIndex(v=>v.held)
  if(tilted>=0)return tilted
  return trials.reduce((i,v,k,a)=>v.peak_mm>a[i].peak_mm?k:i,0)
}
function setSelection(round,id,idx){
  const current=rounds().find(r=>String(r.round)===String(round))
  const c=round==='final'&&job?.final?job.final:current?.candidates.find(v=>v.id===id)||roundBest(current)
  selected={round:c?current?.round||'final':null,candidate:c?.id||null,
    trial:valid(c)?(Number.isInteger(idx)&&idx>=0&&idx<c.trials.length?idx:bestPoint(c)):null}
}
function selectLatest(){
  const r=busy(job)?rounds().filter(h=>h.candidates.length).at(-1):bestRound()||rounds().at(-1)
  setSelection(job?.final?'final':r?.round, r?.best)
  if(!busy(job)&&!job?.final&&bestRound())setSelection(bestRound().round,job.best)
}
function store(){
  if(!loaded)return
  const u=new URL(location.href)
  const values={id:job?.id,round:selected.round,candidate:final()?null:selected.candidate,trial:trial()?selected.trial+1:null}
  for(const [k,v] of Object.entries(values)) v==null?u.searchParams.delete(k):u.searchParams.set(k,String(v))
  history.replaceState(history.state,'',u)
}
function problem(message=''){
  $('problem').hidden=!message
  $('problem').querySelector('span').textContent=message
}
const network=()=>t('连接中断，请重试。','Connection lost. Retry to refresh.')
async function request(params,payload){
  const opts={cache:'no-store',signal:AbortSignal.timeout(params?.check?45000:22000)}
  if(payload){
    if(!token)throw new Error(network())
    Object.assign(opts,{method:'POST',headers:{'Content-Type':'application/json',[token.header]:token.token},body:JSON.stringify(payload)})
  }
  let r,data
  try{
    r=await fetch(params?url('',params):api,opts)
    data=await r.json()
  }catch{throw new Error(network())}
  if(!r.ok||data.error)throw new Error(reason(data)||network())
  if(data.header&&data.token)token={header:data.header,token:data.token}
  return data
}
function accept(data,requested,forceLast){
  const changed=job?.id!==data.job?.id
  const finished=!changed&&!!data.job?.final&&!job?.final
  job=data.job
  state=data
  loaded=true
  if(changed||requested||forceLast){
    follow=true
    if(requested?.round){
      setSelection(requested.round,requested.candidate,requested.trial)
      follow=!visible()
    }else if(requested?.candidate){
      const h=rounds().find(r=>r.candidates.some(c=>c.id===requested.candidate))
      setSelection(h?.round,requested.candidate,requested.trial)
      follow=!visible()
    }
  }
  if(follow||!visible()||finished)selectLatest()
  problem()
  refresh()
  schedule()
}
function schedule(){
  clearTimeout(poll)
  if(busy(job)&&!document.hidden&&!waiting)poll=setTimeout(()=>read(job.id),1700)
}
async function read(id,requested){
  clearTimeout(poll)
  const seq=++revision
  try{
    const data=await request(id?{id}:null)
    if(seq!==revision)return
    if(id&&data.job?.id!==id)throw Error(t('找不到这次实验。','This session is unavailable.'))
    if(!requested&&loaded&&JSON.stringify(state.job)===JSON.stringify(data.job)&&JSON.stringify(state.board)===JSON.stringify(data.board)&&JSON.stringify(state.history)===JSON.stringify(data.history)){
      problem();schedule();return
    }
    accept(data,requested)
  }catch(e){
    if(seq!==revision)return
    problem(e.message)
    $('sessions').value=job?.id||''
    if(!loaded){
      text('loading',t('未加载实验记录。','Could not load sessions.'))
      $('loading').hidden=false
    }
  }
}
function lock(value){
  waiting=value
  for(const key of ['go','confirmAction','createButton','importButton','stop','sessions','refresh','codeMode','tuneMode']){
    $(key).disabled=value
  }
  for(const el of document.querySelectorAll('#action button,#board button'))el.disabled=value
}
async function send(payload){
  if(waiting)return
  const seq=++revision
  clearTimeout(poll)
  lock(true)
  try{
    const data=await request(null,payload)
    if(seq!==revision)return
    if($('launch').open)$('launch').close()
    if($('confirm').open)$('confirm').close()
    accept(data,null,['evaluate','start','start-code','import'].includes(payload.action))
  }catch(e){
    if($('launch').open)formError(e.message)
    else{
      if($('confirm').open)$('confirm').close()
      problem(e.message)
    }
  }finally{
    lock(false)
    if(loaded)renderHistory()
    ready()
    schedule()
  }
}
function choose(round,id){
  const sameRound=String(round)===String(selected.round), old=trial()
  setSelection(round,id)
  // Preserve a condition across proposals if its start and friction match.
  if(old&&visible()?.trials){
    const i=visible().trials.findIndex(v=>v.pad_friction===old.pad_friction&&v.start_mm.join()===old.start_mm.join())
    if(i>=0&&sameRound)selected.trial=i
  }
  follow=false
  refresh()
}
function openSession(id){
  if(!waiting&&id)read(id,{})
}
$('sessions').onchange=e=>openSession(e.target.value)
$('refresh').onclick=()=>read(job?.id)
$('reload').onclick=()=>read(job?.id,{})
addEventListener('pageshow',e=>{if(e.persisted)read(job?.id)})
document.addEventListener('visibilitychange',()=>{
  if(document.hidden){clearTimeout(poll);toggle(false)}
  else if(busy(job)&&!waiting)read(job.id)
})
function roundLabel(c){
  if(!c)return job?.model==='JSON'?t('导入的策略','Imported policy'):''
  const r=rounds().find(s=>s.candidates.includes(c))
  if(coding(job)&&r?.candidates.length===1)return atRound(r.round)
  return r?atRound(r.round)+' · '+optionName(r.candidates.indexOf(c)):t('导入的策略','Imported policy')
}
function shortPose(c){
  const p=c?.params
  if(!p)return reason(c,'note')||t('关节轨迹','Joint trajectory')
  const n=p.fingers?.length
  return [n?t(n+' 指',n+' fingers'):'', t('夹距 ','Span ')+num(p.span_mm)+' mm',num(p.yaw_deg)+'°'].filter(Boolean).join(' · ')
}
function entry(title,meta,c,on,isBest=false){
  const b=button('',on,'round')
  const top=node('div',null,'fg-line')
  top.append(node('b',title),node('span',isBest?t('入选','Chosen'):'','tag'),
    node('span',ratio(c),'ratio '+(held(c)?'yes':'neutral')))
  b.append(top,node('small',meta))
  if(c?.score){
    const scale=node('div',null,'path')
    const width=node('i')
    width.style.width=held(c)/Math.max(total(c),1)*100+'%'
    scale.append(width);b.append(scale)
  }
  return b
}
function renderHistory(){
  const history=state.history||[]
  const savedY=$('journey').scrollTop
  const picker=$('sessions')
  picker.hidden=!history.length
  const options=history.map(j=>new Option(j.name+' · '+methodName(j)+(j.id===job?.id?'':' · '+when(j.created)),j.id))
  if(job&&!history.some(h=>h.id===job.id))options.unshift(new Option(job.name+'  ·  '+when(job.created),job.id))
  picker.replaceChildren(...options)
  if(job)picker.value=job.id
  text('sessionStatus',stateText(job?.status))
  $('sessionStatus').className=busy(job)?'busy':frozen(job)?'done':''
  $('who').hidden=!job
  text('model',job?.model||t('导入的策略','Imported policy'))
  text('created',job?when(job.created):'')
  $('ongoing').hidden=!busy(job)
  if(busy(job)){
    const verify=job.status==='evaluating'||job.status==='submitting'
    const action=verify?stateText(job.status):coding(job)?
      job.status==='thinking'?t('正在编写策略','Writing code'):stateText(job.status):atRound(job.round||1)+' · '+stateText(job.status)
    const step=job.progress
    text('taskState',action+(step?' · '+step.done+' / '+step.total:''))
    $('progress').max=step?.total||job.rounds||1
    if(step)$('progress').value=step.done
    else if(verify||coding(job))$('progress').removeAttribute('value')
    else $('progress').value=rounds().length
  }
  const notice=$('notice')
  notice.hidden=!job?.error
  notice.textContent=reason(job)
  const list=$('rounds')
  list.replaceChildren()
  text('searchProgress',coding(job)?
    job.practice_count!=null?t('自测 '+job.practice_count+' 次',job.practice_count+' practice trials'):''
    :job?.rounds?t('各轮最佳','Best per round'):'')
  for(const r of rounds()){
    const chosen=coding(job)&&frozen(job)&&r.candidates.find(x=>x.id===job.best)
    const c=chosen||roundBest(r)
    const m=c?.score?shortPose(c):!r.candidates.length&&busy(job)?t('正在试抓…','Running trials…'):t('没有可执行的方案','No feasible grip')
    const row=entry(atRound(r.round),reason(c,'note')||m,c,()=>choose(r.round,c?.id),r.candidates.some(x=>x.id===job.best)&&frozen(job))
    row.setAttribute('aria-pressed',String(String(selected.round)===String(r.round)))
    row.dataset.round=r.round
    row.title=[...new Set([reason(c,'note'),m].filter(Boolean))].join(' · ')
    list.append(row)
  }
  if(!rounds().length)list.append(node('p',busy(job)?t('完成第一轮后可在这里查看回放。','Replays appear after the first round.'):job?t('此实验没有探索记录。','No search rounds for this session.'):t('新建挑战，让本机 Codex 探索不同位置和角度。','Start a challenge to explore grip positions and angles with local Codex.'),'empty-copy'))
  const fin=$('finalRow'),action=$('action')
  fin.replaceChildren();action.replaceChildren()
  if(job?.final){
    const row=entry(t('正式评测','Evaluation'),[coding(job)?tr('codeMode'):'',roundLabel(candidateById(job.best))].filter(Boolean).join(' · '),job.final,()=>choose('final'))
    row.dataset.round='final';row.setAttribute('aria-pressed',String(!!final()))
    fin.append(row)
  }
  const scoreAction=(value,fn)=>{
    const e=button(value,fn,'btn btn-primary');e.disabled=waiting;action.append(e)
  }
  if(job?.status==='frozen'){
    action.append(node('div',roundLabel(candidateById(job.best))+t(' 已冻结',' frozen'),'action-copy'))
    scoreAction(t('评测冻结策略 →','Evaluate frozen policy →'),()=>send({action:'evaluate',id:job.id}))
  }else if(job?.status==='evaluated'){
    const duplicate=state.board?.find(row=>job.policy_sha256&&row.policy===job.policy_sha256)
    if(duplicate){
      action.append(node('div',t('该策略已上榜，排名第 '+duplicate.rank+'。','This policy is already ranked #'+duplicate.rank+'.'),'action-copy'))
      action.append(button(t('查看上榜记录 →','View existing entry →'),()=>openSession(duplicate.id),'btn btn-line'))
    }else scoreAction(t('提交到本机榜 →','Enter local board →'),()=>confirm('submit'))
  }else if(job?.status==='ranked'){
    action.append(node('span',t('本机榜 · 第 '+job.rank+' 名','Local rank · #'+job.rank),'badge'))
  }else if(!job){
    scoreAction(t('用我的 Codex 挑战','Start with my Codex'),()=>launch('start'))
  }else if(busy(job)&&!follow){
    action.append(button(t('跟随最新一轮','Follow latest round'),()=>{follow=true;selectLatest();refresh()},'btn'))
  }
  const dl=$('download')
  dl.hidden=!frozen(job)
  if(frozen(job)){
    dl.href=url('/policy',{id:job.id})
    dl.download='ladle-'+job.name+'.json'
  }else dl.removeAttribute('href')
  const source=$('source')
  source.hidden=!coding(job)||!job.source_ready
  if(!source.hidden){
    source.href=url('/source',{id:job.id})
    source.download='ladle-'+job.name+'.zip'
  }else source.removeAttribute('href')
  const track=$('journey')
  track.scrollTop=savedY
  const active=list.querySelector('[aria-pressed=true]')
  if(active){
    const r=active.getBoundingClientRect(),outer=track.getBoundingClientRect()
    if(r.bottom>outer.bottom-4)track.scrollTop+=r.bottom-outer.bottom+5
    else if(r.top<outer.top)track.scrollTop-=outer.top-r.top+8
  }
}
function renderBoard(){
  const board=$('board')
  const n=state.board?.length||0
  text('entries',t(n+' 条',n+(n===1?' entry':' entries')))
  board.replaceChildren()
  if(!state.board?.length)board.append(node('p',t('暂无成绩。完成正式评测后可提交。','No scores yet. Evaluate a policy to enter.'),'empty-copy'))
  else{
    const heads=node('div',null,'entry labels')
    heads.append(node('span','#'),node('span',t('昵称','Player')),node('span',t('持稳','Holds')))
    board.append(heads)
    for(const row of state.board){
      const line=button('',()=>openSession(row.id),'entry')
      line.disabled=waiting
      line.setAttribute('aria-current',String(job?.id===row.id))
      line.append(node('b',row.rank),node('strong',row.name),node('span',row.points+' / 20','board-score'))
      const session=state.history.find(j=>j.id===row.id)
      line.title=[row.name,session?methodName(session):'',when(row.created),t('打开成绩','Open result')].filter(Boolean).join(' · ')
      board.append(line)
    }
  }
  $('baseline').href='/attributes/history?object=ladle&lang='+StudioLocale.lang
  text('baselineScore',state.baseline?state.baseline.held+' / '+state.baseline.trials+' →':'→')
}


// Report the measured reason for the selected trial. The model's intent is shown separately.
function outcome(v){
  if(v.held)return rotate(v)?t('持稳 · 转角 >30°','Held · turn >30°'):t('持稳','Held')
  const key=v.stage
  if(key==='lost while lifting'&&v.contact_end_s>=3)return t('接触中断','Contact interrupted')
  return t(...({
    'unstable':['仿真中断','Simulation stopped'],'no grip after closing':['未接触水勺','No contact'],
    'lost while lifting':['抬升时脱手','Lost on lift'],'moves in the hand':['手中滑移','Slipped in hand'],
    'table contact':['持稳期触桌','Touched table'],'low lift':['抬升不足','Lift too low'],
    'knocked on the way in':['接近时碰偏','Knocked aside']
  }[key]||['未持稳','Not held']))
}
function explain(v){
  const rules=state.rules
  if(v.held){
    if(rotate(v))return t('已计入持稳。末态相对起始朝向改变了 '+num(v.turn_deg)+'°，超过 '+rules.clean_max_deg+'°。','Counts as a hold. The final turn of '+num(v.turn_deg)+'° exceeded '+rules.clean_max_deg+'°.')
    return t('最后 1 秒保持接触并离桌，转角在 '+rules.clean_max_deg+'° 内。','The ladle stayed in hand and clear of the table for the last second. Turn was within '+rules.clean_max_deg+'°.')
  }
  switch(v.stage){
    case 'unstable': return t('第 '+num(v.stopped_s,2)+' 秒出现异常运动，本次判失败。回放停在最后有效帧，下方为中断前的测量值。','Abnormal motion at '+num(v.stopped_s,2)+' s failed this trial. Replay stops at the last valid frame. Measurements cover only the time before the stop.')
    case 'no grip after closing':return t('未检测到手与水勺的有效接触。','The fingers did not make measurable contact with the ladle.')
    case 'table contact':return t('最后 1 秒，水勺在 '+v.hold_samples+' 次检查中有 '+v.hold_table_samples+' 次触桌。勺身和勺柄都要全程离桌。','The ladle touched the table at '+v.hold_table_samples+' of '+v.hold_samples+' checks. Both bowl and handle must stay clear.')
    case 'low lift':return t('最后一秒最低只抬高 '+num(v.min_hold_mm)+' mm，要求全程至少 '+rules.rise_min_mm+' mm。','Lift fell to '+num(v.min_hold_mm)+' mm during the hold. At least '+rules.rise_min_mm+' mm is required throughout.')
    case 'moves in the hand':return v.drift_mm>=rules.drift_below_mm
      ?t('相对手部滑移了 '+num(v.drift_mm,2)+' mm，要求小于 '+rules.drift_below_mm+' mm。','Slip was '+num(v.drift_mm,2)+' mm. It must stay below '+rules.drift_below_mm+' mm.')
      :t('结束时相对速度为 '+num(v.speed_mm_s,2)+' mm/s，要求小于 '+rules.speed_below_mm_s+' mm/s。','Final relative speed was '+num(v.speed_mm_s,2)+' mm/s. It must be below '+rules.speed_below_mm_s+' mm/s.')
    case 'lost while lifting':
      if(v.contact_end_s!=null&&v.contact_end_s<3)return t('最后一次接触在 '+num(v.contact_end_s,2)+' 秒，未坚持到第 3 秒的持稳阶段。','Last contact was at '+num(v.contact_end_s,2)+' s. The hold starts at 3 s.')
      return t('持稳阶段 '+v.hold_samples+' 次检查中，仅 '+v.hold_contact_samples+' 次有有效接触。','Contact remained for '+v.hold_contact_samples+' of '+v.hold_samples+' checks in the hold.')
    default:return ''
  }
}
function facts(target,c){
  const p=c.params
  if(!p&&!coding(job))return
  const prev=rounds().find(r=>r.round===currentRound()?.round-1)
  const previous=roundBest(prev)
  const prior=previous?.params
  const next=rounds().find(r=>r.round===currentRound()?.round+1)
  const note=reason(c,'note')
  const section=(heading,copy)=>{
    const div=node('div',null,'section')
    div.append(node('h3',heading))
    if(copy)div.append(node('p',copy))
    target.append(div)
    return div
  }
  const addDelta=row=>{
    if(!valid(previous)||!valid(c)||total(c)!==total(previous))return
    const gain=held(c)-held(previous)
    if(coding(job)&&!gain&&held(c)===total(c)){
      const turn=x=>num(Math.max(...x.trials.map(v=>v.turn_deg)))+'°'
      row.append(node('p',t('最大末态转角 · 上轮 ','Worst final turn · previous ')+turn(previous)+' → '+turn(c),'dim'))
      return
    }
    const change=gain>0?t('多持稳 '+gain+' 次',gain+' more holds'):gain<0?t('少持稳 '+(-gain)+' 次',(-gain)+' fewer holds'):t('持稳次数相同','Same number of holds')
    const label=coding(job)?t('与上轮相比','vs. previous round'):t('与上轮最佳相比','vs. previous best')
    row.append(node('p',label+' · '+change,'dim'))
  }
  if(coding(job)){
    const origin=bestRound(), chosen=candidateById(job.best)
    const row=section(final()?t('入选策略','Chosen strategy'):t('本轮尝试','Strategy change'),note||shortPose(c))
    if(final()&&origin&&chosen){
      row.append(node('p',roundLabel(chosen)+' · '+t('练习持稳 ','Practice holds ')+ratio(chosen),'dim'),
        button(t('回看练习 →','Replay practice →'),()=>choose(origin.round,chosen.id),'fg-next'))
    }else if(!final()){
      addDelta(row)
      const following=roundBest(next)
      if(following){
        const more=section(t('下一轮调整','Next change'),shortPose(following))
        more.append(button(t('查看第 '+next.round+' 轮 →','See round '+next.round+' →'),()=>choose(next.round,following.id),'fg-next'))
      }
    }
    return
  }
  const hand=x=>x.fingers.map(i=>t(['拇指','食指','中指','无名指','小指'][i],['Thumb','Index','Middle','Ring','Little'][i])).join(t('、',', '))
  const fields=[
    ['fingers',t('手指','Fingers'),x=>hand(x)],['span_mm',t('夹距','Span')],['z_mm',t('夹取高度','Grip height')],
    ['yaw_deg',t('夹取方向','Grip yaw')],['tilt_deg',t('进手倾角','Approach tilt')],['x_mm',t('横向 X','Lateral X')],
    ['y_mm',t('沿勺柄 Y','Along handle Y')],['closure',t('闭合行程','Closure')],
    ['lift_mm',t('手腕上移','Wrist lift')],['dx_mm',t('抬升时横移 X','Lift shift X')],['dy_mm',t('抬升时横移 Y','Lift shift Y')],
    ['sign',t('对捏方向','Opposition'),x=>x.sign===1?t('正向','Forward'):t('反向','Reverse')]
  ].filter(([k])=>p[k]!=null)
  const val=([key,_,fn],x)=>fn?fn(x):num(x[key],2)+(key.endsWith('mm')?' mm':key.endsWith('deg')?'°':'×')
  function changes(ref,after){
    return fields.filter(([k])=>after[k]!=null&&ref[k]!=null&&String(after[k])!==String(ref[k]))
  }
  const row=section(final()?t('冻结抓法','Frozen grip'):t('Codex 的尝试','Codex proposal'),note||shortPose(c))
  if(note&&final())row.append(node('p',shortPose(c),'dim'))
  if(prior&&!final()){
    const delta=changes(prior,p)
    addDelta(row)
    for(const f of delta.slice(0,2))row.append(node('p',f[1]+'  '+val(f,prior)+' → '+val(f,p),'delta changed'))
  }
  if(final()&&bestRound()){
    const best=candidateById(job.best)
    const origin=bestRound()
    const info=section(t('入选依据','Why this grip'),t(
      roundLabel(best)+' 在 '+total(best)+' 次探索测试中持稳 '+held(best)+' 次，达到本次探索最高分。正式评测换用新起点。',
      roundLabel(best)+' held in '+held(best)+' of '+total(best)+' trials, a top exploration score. Evaluation used new starts.'))
    info.append(button(t('回看入选方案 →','Replay chosen grip →'),()=>choose(origin.round,best.id),'fg-next'))
  }
  const more=node('details')
  more.append(node('summary',t('抓取参数','Grip settings')))
  const dl=node('dl')
  for(const field of fields)dl.append(node('dt',field[1]),node('dd',val(field,p)))
  more.append(dl,node('p',t('原点在水勺重心正下方的桌面上。Y 轴正方向沿勺柄，夹取方向从横向 X 轴量起。','Origin at the table below the centre of mass. +Y points along the handle. Grip yaw is measured from the X axis.'),'dim'))
  row.append(more)
  if(!final()&&next){
    const nextCandidate=roundBest(next)
    const n=nextCandidate?.params
    if(n){
      const changed=changes(p,n)
      const summary=changed.slice(0,2).map(f=>f[1]+' '+val(f,n)).join(' · ')
      const nextStep=section(t('下一轮最佳方案','Best of the next round'),summary||shortPose(nextCandidate))
      nextStep.append(button(t('查看第 '+next.round+' 轮 →','See round '+next.round+' →'),()=>choose(next.round,nextCandidate.id),'fg-next'))
    }
  }
}
function inspect(){
  const c=visible(),v=trial()
  const why=$('why'), measures=$('measures'), params=$('params')
  for(const el of [why,measures,params])el.replaceChildren()
  text('detailAt','')
  if(!v){
    if(c?.status==='invalid'){
      why.append(node('b',t('姿势不可执行','Infeasible grip'),'turn'),node('p',reason(c,'reason')||t('这组动作无法在当前条件下执行。','This motion could not run under the current conditions.')))
      facts(params,c)
    }else why.append(node('p',busy(job)?t('本轮完成后，可逐个查看候选方案和每次试抓。','Select a grip and trial after the round completes.'):t('选择一组抓法，查看水勺是否离桌、抓取是否稳定。','Choose a grip to inspect lift and stability.')))
    return
  }
  text('detailAt',v?t('起点偏移 ','Offset ')+'('+v.start_mm.join(', ')+') mm':'')
  why.append(node('p',explain(v)))
  const m=(key,n,unit)=>{
    const block=node('div'),value=node('b',num(n,2))
    value.append(node('small',unit))
    block.append(node('span',key),value)
    measures.append(block)
  }
  m(t('峰值抬升','Peak lift'),v.peak_mm,'mm')
  if(v.stage==='unstable'){
    m(t('停止前抬升','Lift before stop'),v.rise_mm,'mm')
    m(t('最后接触','Last contact'),v.contact_end_s,'s')
    m(t('停止前转角','Turn before stop'),v.turn_deg,'°')
  }else{
    m(t('持稳期最低抬升','Min. lift in hold'),v.min_hold_mm,'mm')
    m(t('滑移','Slip'),v.drift_mm,'mm')
    m(t('末态转角','Final turn'),v.turn_deg,'°')
  }
  if(!c.params&&final()&&!coding(job))params.append(node('p',t('按导入的关节轨迹进行评测。','Evaluated the imported joint trajectory.'),'subtext'))
  facts(params,c)
}
// Compare the same official condition with the first ranked parameter search in this edition.
function addComparison(host){
  const scored=state.history.filter(j=>j.rank!=null&&j.points!=null)
  const baseline=scored.filter(j=>!coding(j)&&j.rounds>0).sort((a,b)=>a.created.localeCompare(b.created))[0]
  const runs=scored.filter(coding)
  const ref=coding(job)?baseline:job.id===baseline?.id?(runs.find(j=>j.id===lastCodeId)||runs[0]):null
  if(!ref)return
  const name=coding(ref)?t('编程','Code'):t('调参','Tuning')
  const b=button(t('对照 · ','Compare · ')+name+' '+ref.points+'/20 →',()=>{
    if(waiting)return
    if(coding(job))lastCodeId=job.id
    read(ref.id,{round:'final',trial:selected.trial})
  },'fg-compare')
  label(b,t('查看相同条件下的抓取 · ','Compare under the same conditions · ')+ref.name+' · '+ref.points+'/20')
  host.append(b)
}
function view(){
  const actual=!!final(),r=currentRound(),c=visible(),v=trial()
  const title=actual?t('正式评测','Evaluation'):r?roundLabel(c):coding(job)&&job.status==='thinking'?t('正在编写策略','Writing code'):stateText(job?.status)||t('水勺特写','Ladle preview')
  text('viewTitle',title)
  const clean=c?.score?.clean
  let description=actual?roundLabel(candidateById(job.best)):c?shortPose(c):t('拖动旋转 · 滚轮缩放','Drag to rotate · Scroll to zoom')
  if(coding(job)&&c){
    description=actual?[tr('codeMode'),description].filter(Boolean).join(' · ')
      :valid(c)?t('统一复测 · 4 档摩擦 × 2 个起点','Replay test · 4 frictions × 2 starts'):tr('codeMode')
  }
  if(c?.score)description+=' · '+t(clean+' 次持稳且转角 ≤30°',clean+' held within 30°')
  text('viewMeta',description)
  $('score').hidden=!c?.score
  if(c?.score){
    const n=$('score').querySelector('b')
    n.textContent=held(c)
    n.className=held(c)>0?'yes':''
    $('score').querySelector('span').textContent=' / '+total(c)
  }
  const choices=$('candidates')
  choices.replaceChildren()
  if(r&&(!coding(job)||r.candidates.length>1)){
    for(const [index,option] of r.candidates.entries()){
      const b=button('',()=>choose(r.round,option.id),'choice')
      b.append(node('b',optionName(index)),node('span',option.score?ratio(option):t('无效','Invalid')))
      b.setAttribute('aria-pressed',String(c===option))
      b.dataset.candidate=option.id
      b.title=option.score?shortPose(option):reason(option,'reason')
      choices.append(b)
    }
  }
  const failures=$('failures')
  failures.replaceChildren()
  for(const [key,n] of Object.entries(c?.score?.stages||{}).filter(([k,n])=>k!=='held'&&n>0).sort((a,b)=>b[1]-a[1])){
    const index=c.trials.findIndex(x=>x.stage===key)
    if(index<0)continue
    const name=key==='lost while lifting'?t('接触中断','lost contact'):key==='table contact'?t('触桌','table contact'):outcome(c.trials[index])
    const jump=button(t(n+' 次'+name,n+' × '+name),()=>{
      const match=c.trials.map((v,i)=>v.stage===key?i:-1).filter(i=>i>=0)
      const clicked=match[(match.indexOf(selected.trial)+1)%match.length]
      $('grid').querySelector('[data-trial="'+(clicked+1)+'"]')?.click()
    },'cause')
    label(jump,t('回看下一次','Show next trial · ')+name)
    failures.append(jump)
  }
  if(actual&&v)addComparison(failures)
  const grid=$('grid')
  grid.replaceChildren()
  $('trialPanel').hidden=!v
  if(v){
    const offsets=Array.from(new Set(c.trials.map(q=>q.start_mm.join(','))))
    const mus=Array.from(new Set(c.trials.map(q=>q.pad_friction)))
    grid.style.setProperty('--n',offsets.length)
    grid.append(node('span',t('摩擦','Friction')))
    for(const [i,xy] of offsets.entries()){
      const header=node('span',t('起点 ','Start ')+(i+1))
      header.title='XY ('+xy+') mm';grid.append(header)
    }
    for(const mu of mus){
      grid.append(node('span',mu.toFixed(1),'mu'))
      for(const xy of offsets){
        const index=c.trials.findIndex(q=>q.pad_friction===mu&&q.start_mm.join(',')===xy)
        const q=c.trials[index]
        if(!q){grid.append(node('span','–'));continue}
        const b=button(q.clean?'✓':q.held?'↻':'×',()=>{
          follow=false
          selected.trial=index
          store();renderHistory();inspect();view()
          $('grid').querySelector('[aria-pressed=true]')?.focus({preventScroll:true})
        },tone(q))
        b.dataset.trial=index+1
        b.setAttribute('aria-pressed',String(q===v))
        label(b,t('摩擦 ','Friction ')+mu.toFixed(1)+' · XY ('+xy+') mm · '+outcome(q))
        grid.append(b)
      }
    }
    text('at',t('摩擦 ','Friction ')+v.pad_friction.toFixed(1)+' · '+t('起点 ','Start ')+(offsets.indexOf(v.start_mm.join(','))+1))
    text('outcome',outcome(v));$('outcome').className=tone(v)
  }else{text('at','');text('outcome','')}
  showMotion()
}
function refresh(){
  store()
  renderHistory();renderBoard();view();inspect()
  document.body.dataset.ready='free-grasp'
  document.body.dataset.status=job?.status||'idle'
}


// One canvas for the current condition. Playing a saved run never advances physics.
let viewer=null,controller=null, opening=null, frame=0, playing=false, mark=0, seconds=0, speed=1, duration=4
let activeKey='',lastTrack=null,ticket=0,software=false,mode='loading'
const host=$('canvas')
function seek(value){
  seconds=Math.max(0,Math.min(duration,value))
  $('seek').value=seconds
  const digits=duration===4?1:2
  text('clock',seconds.toFixed(digits)+' / '+duration.toFixed(digits)+' s')
  viewer?.seek(seconds)
}
function tick(stamp){
  if(!playing)return
  if(document.hidden){toggle(false);return}
  const next=(stamp-mark)*speed/1000
  if(next-seconds>=.039||next>=duration)seek(next)
  if(seconds>=duration)toggle(false)
  else frame=requestAnimationFrame(tick)
}
function toggle(on){
  cancelAnimationFrame(frame)
  playing=on
  if(playing){
    if(seconds>=duration)seek(0)
    mark=performance.now()-seconds*1000/speed
    frame=requestAnimationFrame(tick)
  }
  $('playPath').setAttribute('d',on?'M5 4h5v16H5zM14 4h5v16h-5z':'M6 3v18l15-9z')
  label($('play'),tr(on?'pause':'play'))
}
function pending(msg,failed=false){
  $('fallback').hidden=false
  host.style.visibility='hidden'
  $('controls').hidden=true
  $('retry').hidden=!failed
  text('loading',msg)
  $('replay').dataset.ready=failed?'failed':'loading'
}
async function showMotion(force=false){
  const v=trial(),c=visible(),o=state.object
  const key=v?[job.id,c.id,selected.trial].join('/'):('object-'+(c?.id||job?.status||'initial'))
  if(!force&&activeKey===key){label($('play'),tr(playing?'pause':'play'));return}
  activeKey=key
  const n=++ticket
  toggle(false)
  $('still').src=o.thumb
  // The close-up owns its surface until its signal aborts.
  controller?.abort()
  controller=new AbortController()
  const {signal}=controller
  pending(v?t('加载回放…','Loading replay…'):t('加载水勺…','Loading ladle…'))
  try{
    const module=await import('./grasp-replay.js')
    if(n!==ticket)return
    if(!v){
      if(viewer){viewer.dispose();viewer=opening=null}
      await module.createCloseup(host,o,signal,software)
      if(n!==ticket)return
      mode='model'
    }else{
      const hash=job.id+'/'+c.id
      if(lastTrack?.id!==hash||force){
        const response=await fetch(url('/motion',{id:job.id,candidate:c.id}),{signal,cache:'no-store'})
        if(!response.ok)throw Error()
        const raw=await response.arrayBuffer()
        if(n!==ticket)return
        if(raw.byteLength!==20*101*33*4)throw Error()
        lastTrack={id:hash,raw}
      }
      if(!opening)opening=module.createReplay(host,software)
      viewer=await opening
      if(n!==ticket)return
      // A programmed action has no single closing axis. Look across the ladle so
      // the fingers and bowl stay visible along the length of its handle.
      const sideView={...c,axis:[Math.cos(-1.30),Math.sin(-1.30),0]}
      await viewer.setTrial(o,coding(job)||!c.axis?sideView:c,selected.trial,lastTrack.raw)
      if(n!==ticket)return
      mode='replay'
      // Aborted simulation paths are padded for transport. Never play the padded tail.
      duration=v.stage==='unstable'&&Number.isFinite(v.stopped_s)
        ?Math.max(0,Math.min(4,Math.floor((Math.round(v.stopped_s*100)-1)/4)*.04)):4
      $('seek').max=duration
      const pause=matchMedia('(prefers-reduced-motion: reduce)').matches
      seek(pause?(v.stage==='unstable'?duration:v.held?3.4:Math.min(v.contact_end_s??2.6,3.8)):0)
      if(!pause&&!document.hidden)toggle(true)
    }
    $('controls').hidden=!v
    $('fallback').hidden=true
    host.style.visibility='visible'
    $('replay').dataset.ready='true'
  }catch(e){
    if(n!==ticket||signal.aborted)return
    if(viewer)viewer.dispose()
    viewer=opening=null
    if(!software){
      software=true
      return showMotion(true)
    }
    mode='error'
    pending(v?t('暂时无法读取回放。','Could not load this replay.'):t('暂时无法载入模型。','Could not load the model.'),true)
  }
}
host.addEventListener('lost-view',()=>{
  viewer?.dispose();viewer=opening=null
  software=true;showMotion(true)
})
$('play').onclick=()=>toggle(!playing)
$('speed').onclick=()=>{
  speed=speed===1?2:speed===2?.5:1
  text('speed',speed+'×')
  if(playing)toggle(true)
}
$('seek').oninput=()=>{toggle(false);seek(+$('seek').value)}
$('expand').onclick=async()=>{
  const v=$('replay')
  if(document.fullscreenElement){await document.exitFullscreen();return}
  if(v.classList.contains('expanded')){v.classList.remove('expanded');return}
  try{await v.requestFullscreen()}catch{v.classList.add('expanded')}
}
document.addEventListener('keydown',e=>{
  if(e.key==='Escape')$('replay').classList.remove('expanded')
})
$('retry').onclick=()=>showMotion(true)
addEventListener('online',()=>{if(mode==='error')showMotion(true)})
window.addEventListener('pagehide',e=>{
  toggle(false);clearTimeout(poll)
  if(e.persisted)return
  ++ticket;controller?.abort();viewer?.dispose()
})
// Session controls. Reading history and changing language never trigger a model call.
function labels(){
  text('arenaLink',t('抓取挑战 →','Grasp challenge →'))
  $('arenaLink').href='/objects/arena?object=ladle&lang='+StudioLocale.lang
  document.title=tr('title')+' · CyberPhysics'
  for(const e of document.querySelectorAll('[data-i]'))e.textContent=tr(e.dataset.i)
  for(const e of document.querySelectorAll('[data-a]'))label(e,tr(e.dataset.a))
  if(!loaded)text('loading',t('读取实验记录…','Loading sessions…'))
  const budget=$('budget').value||'5'
  $('budget').replaceChildren(...Array.from({length:8},(_,i)=>new Option(t((i+1)+' 轮',(i+1)+(i?' rounds':' round')),i+1)))
  $('budget').value=budget
  const sections=[
    [t('自由探索','Exploration'),t('Codex 可以编写程序控制手腕和手指，也可以调整现有抓法的参数。每个展示的方案在 4 档摩擦、2 个起点下练习。','Codex can write its own wrist and finger controls or tune an existing motion. Each recorded strategy is tested at four friction levels and two practice starts.')],
    [t('冻结与评测','Freeze and evaluate'),t('探索结束后冻结入选策略。正式评测改用 5 个独立起点，每档摩擦 5 次，共 20 次。导入的关节轨迹使用相同条件。','The chosen policy is frozen when exploration ends. Evaluation uses five separate starts at each friction level for 20 trials. Imported trajectories use the same test.')],
    [t('怎样算持稳','What counts as a hold'),t('最后 1 秒每 20 毫秒检查一次。水勺须与手持续接触、全程离桌，抬升至少 96 mm。相对手部滑移小于 10 mm，末段相对速度小于 20 mm/s。','Checks run every 20 ms in the final second. The ladle must stay in contact with the hand, clear of the table and at least 96 mm above its initial height. Slip must stay below 10 mm and final relative speed below 20 mm/s.')],
    [t('怎样排名','How ranking works'),t('提交时复测全部 20 次。按持稳次数排名，同分并列。末态相对初始朝向的转角 ≤30° 单独统计，不影响排名。','Submission replays all 20 trials. The board ranks by holds and shares ranks for ties. Final turn within 30° of the initial orientation is tracked separately.')],
    [t('矩阵基线','Matrix baseline'),t('原矩阵展示预设抓法的结果。自由榜使用更严格的连续持稳判据，两者分开统计。','The matrix shows preset grips. This board checks continuous holds more strictly and scores them separately.')]
  ]
  $('ruleText').replaceChildren(...sections.flatMap(([head,copy])=>[node('h3',head),node('p',copy)]))
}
$('ruleButton').onclick=()=>$('rules').showModal()
for(const e of document.querySelectorAll('.fg-close'))e.onclick=()=>{if(!waiting)e.closest('dialog').close()}
for(const id of ['launch','confirm'])$(id).addEventListener('cancel',e=>{if(waiting)e.preventDefault()})
$('launch').onclose=()=>{probeId++;checking=false;probe=null;$('consent').checked=false;$('policy').value=''}
function formError(msg=''){
  text('formError',msg)
  $('formError').hidden=!msg
}
function validName(){
  return /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,31}$/.test($('name').value.trim())
}
const canLaunch=()=>probe?.ready&&(dialogAction!=='start-code'||probe.code_ready)
function ready(){
  const imp=dialogAction==='import', code=dialogAction==='start-code'
  const file=$('policy').files[0]
  const n=+$('budget').value
  text('estimate',code?t('最多探索 15 分钟，试抓次数由 Codex 决定。','Codex chooses how many trials to run in up to 15 minutes.'):t('最多 '+n*4+' 个抓法，'+n*32+' 次探索仿真。','Up to '+n*4+' grips and '+n*32+' practice trials.'))
  $('check').disabled=checking||waiting
  $('consent').disabled=checking||waiting||!canLaunch()
  $('go').disabled=waiting||!validName()||!token||(imp?!nativeFile(file):checking||!canLaunch()||!$('consent').checked)
  text('go',waiting?t('处理中…','Working…'):imp?t('导入并冻结','Import and freeze'):t('开始探索','Start exploration'))
}
function formLabels(){
  const imp=dialogAction==='import', code=dialogAction==='start-code'
  $('methods').hidden=imp
  $('codeMode').setAttribute('aria-pressed',String(code))
  $('tuneMode').setAttribute('aria-pressed',String(!code))
  $('budgetRow').hidden=code
  text('permission',tr(code?'authorizeCode':'consent'))
  text('launchTitle',imp?t('导入水勺策略','Import a ladle policy'):t('用本机 Codex 挑战','Start with local Codex'))
  text('launchHelp',imp?t('选择已有的 JSON 关节轨迹。导入后可单独评测。','Choose a saved JSON trajectory. You can evaluate it after import.'):
    code?t('Codex 自行设计手腕和手指的动作，边试边改。正式评测只提交选定的动作轨迹。','Codex designs wrist and finger motions and refines them in simulation. Only the chosen trajectory goes to evaluation.'):
      t('Codex 在固定动作中调整抓取位置、角度和力度。探索结束后冻结最佳策略。','Codex adjusts grip position, angle and closure within a fixed motion. The best strategy is frozen at the end.'))
  text('format',t('最多 256 KiB。保留样例中的 schema、object、hand 和 version。targets 为 200 帧，每帧 6 个手腕和 20 个手指关节目标，间隔 20 ms，按米和弧度填写。','Up to 256 KiB. Keep schema, object, hand and version from the example. In targets, supply 200 frames at 20 ms intervals, each with 6 wrist and 20 finger targets in metres and radians.'))
  $('codexOptions').hidden=imp
  $('uploadOptions').hidden=!imp
  text('connected',checking?t('检查本机连接…','Checking connection…'):canLaunch()?probe.model:
    code&&probe?.ready?t('当前无法运行代码，可改选调整参数。','Coding unavailable. Try tuning settings.'):reason(probe,'reason')||'Codex')
  $('connected').className=canLaunch()?'yes':''
  ready()
}
async function check(){
  if(checking||waiting)return
  const seq=++probeId
  checking=true;probe=null;$('consent').checked=false
  formError();formLabels()
  try{
    const data=await request({check:1})
    if(probeId!==seq)return
    probe={ready:data.ready,code_ready:data.code_ready,model:data.model,reason:data.reason,reason_en:data.reason_en}
  }catch(e){if(seq===probeId)formError(e.message)}
  finally{if(seq===probeId){checking=false;formLabels()}}
}
function launch(action){
  if(waiting||!loaded)return
  dialogAction=action==='start'?'start-code':action
  probe=null
  $('consent').checked=false
  const ref=frozen(job)?job:state.history?.find(frozen)
  $('example').hidden=!ref
  if(ref)$('example').href=url('/policy',{id:ref.id})
  formError();formLabels();$('launch').showModal()
  if(action==='start')check()
}
$('createButton').onclick=()=>launch('start')
$('importButton').onclick=()=>launch('import')
for(const [id,action] of [['codeMode','start-code'],['tuneMode','start']]){
  $(id).onclick=()=>{
    if(waiting||dialogAction===action)return
    dialogAction=action
    $('consent').checked=false
    formError();formLabels()
  }
}
$('check').onclick=check
$('budget').onchange=ready
$('consent').onchange=ready
$('name').oninput=()=>{
  formError(validName()?'':t('昵称以英文字母或数字开头，最多 32 个英文字母、数字、短横线或下划线。','Use up to 32 letters, digits, dashes or underscores. Start with a letter or digit.'))
  ready()
}
$('policy').onchange=()=>{
  const good=nativeFile($('policy').files[0])
  formError(good?'':t('请选择不超过 256 KiB 的 JSON 文件。','Select a JSON file up to 256 KiB.'))
  ready()
}
$('launchForm').onsubmit=async e=>{
  e.preventDefault()
  ready()
  if($('go').disabled||waiting)return
  const name=$('name').value.trim()
  if(dialogAction==='import'){
    const file=$('policy').files[0]
    if(!nativeFile(file))return
    let policy
    try{
      policy=JSON.parse(await file.text())
      if(!policy||Array.isArray(policy)||typeof policy!=='object')throw Error()
    }catch{return formError(t('请检查 JSON 文件内容。','Check the JSON file contents.'))}
    if(!$('launch').open||dialogAction!=='import'||$('policy').files[0]!==file)return
    await send({action:'import',name,policy})
  }else{
    if(!canLaunch()||!$('consent').checked)return
    await send(dialogAction==='start-code'
      ?{action:'start-code',name,model:probe.model,consent:'code-session'}
      :{action:'start',rounds:+$('budget').value,name,model:probe.model,consent:'one-session'})
  }
}
function confirm(action){
  if(waiting||!job)return
  const sub=action==='submit', id=job.id
  text('confirmTitle',sub?t('确认提交到本机榜？','Enter this score on the local board?'):t('停止这次运行？','Stop this run?'))
  text('confirmText',sub?t(job.name+' · 持稳 '+ratio(job.final)+'。将按相同条件复测，复测一致后上榜。',job.name+' · '+ratio(job.final)+' held. All trials are rerun before the result is listed.'):t('已完成的实验记录会保留。','Completed results will be saved.'))
  text('confirmAction',sub?t('确认提交','Confirm entry'):t('停止','Stop'))
  $('confirmAction').onclick=()=>{if(id===job?.id&&!waiting)send({action,id})}
  $('confirm').showModal()
}
$('stop').onclick=()=>confirm('stop')
window.addEventListener('studio-language',()=>{
  labels()
  if(loaded)refresh()
  if($('launch').open)formLabels()
})
labels()
const first=fromUrl()
if(document.documentElement.hasAttribute('data-static')){
  $('createButton').disabled=$('importButton').disabled=true
  text('loading',t('请在本机 CyberStudio 打开自由抓取。','Open free grasp in your local CyberStudio.'))
}else read(first.id,first)
