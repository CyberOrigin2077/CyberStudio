// Published programs and edited copies stay separate. Only an explicit action runs new code.
const $=id=>document.getElementById(id)
const write=(id,value)=>{$(id).textContent=value}
const node=(tag,value,cls)=>{
  const el=document.createElement(tag)
  if(value!=null)el.textContent=value
  if(cls)el.className=cls
  return el
}
const t=(zh,en)=>StudioLocale.lang==='zh'?zh:en
const icons={
 down:'M6 9l6 6 6-6',info:'M12 2a10 10 0 1 0 .001 0M12 11v5M12 7v.5',
 code:'m7 7-5 5 5 5M17 7l5 5-5 5M14 4l-4 16',spark:'M10 3Q10 11 2 12Q10 13 10 21Q11 13 19 12Q11 11 10 3ZM19 2v6M16 5h6',
 close:'M6 6l12 12M18 6 6 18',play:'M6 4v16l13-8z',pause:'M5 4h5v16H5zM14 4h5v16h-5z',
 full:'M5 9V5h4M15 5h4v4M19 15v4h-4M9 19H5v-4',small:'M9 5v4H5m10-4v4h4M5 15h4v4m6 0v-4h4',
 refresh:'M4 10a8 8 0 1 1 1 7M4 4v6h6',reset:'M4 4v6h6M4 10c3-7 13-8 16 0 3 9-9 15-14 8',
 shuffle:'M3 6h3c5 0 6 12 11 12h4M3 18h3c2 0 3-2 4-3m4-7c1-1 2-2 3-2h4M18 3l3 3-3 3m0 6 3 3-3 3',
 trophy:'M6 3h12v5a6 6 0 0 1-12 0zm0 2H2q0 6 5 6m11-6h4q0 6-5 6M12 14v6m-5 1h10',
 download:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',upload:'M12 15V3m-5 5 5-5 5 5M4 15v5h16v-5',
 share:'M12 15V2M7 7l5-5 5 5M7 10H4v11h16V10h-3',
 busy:'M12 3a9 9 0 1 1-8 5'
}
function icon(el,key){
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg')
  svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true')
  const path=document.createElementNS(svg.namespaceURI,'path')
  path.setAttribute('d',icons[key]);svg.append(path);el.replaceChildren(svg)
}
document.querySelectorAll('[data-icon]').forEach(el=>icon(el,el.dataset.icon))
const words={
 title:['抓取挑战','Grasp challenge'],goal:['从桌上拿起物体，持稳 1 秒。','Lift the object and hold it clear of the table for 1 second.'],
 rules:['评分规则','Scoring'],code:['查看代码','View code'],challenge:['用我的 Codex 挑战','Try with my Codex'],
 switchObject:['切换物体','Choose an object'],work:['当前作品','Program'],retry:['重试','Retry'],bytes:['代码大小','Code size'],
 normal:['常规持稳','Standard'],robust:['变质量持稳','Mass shift'],multi:['多物体','Coverage'],
 standardTip:['回看常规评测','Replay standard trials'],robustTip:['回看不同质量下的评测','Replay mass trials'],coverageTip:['查看每件物体的表现','See each object’s results'],
 play:['播放','Play'],pause:['暂停','Pause'],seek:['回放进度','Playback position'],speed:['切换倍速','Change speed'],expand:['全屏','Full screen'],collapse:['退出全屏','Exit full screen'],
 held:['持稳','Held'],missed:['失败','Failed'],trials:['选择一次抓取回放','Select a trial to replay'],
 playground:['换个条件试试','Try different conditions'],reset:['恢复默认条件','Reset conditions'],shuffle:['随机设置条件','Randomize conditions'],random:['随机','Shuffle'],
 mass:['物体质量','Mass'],friction:['指尖摩擦系数','Finger friction'],x:['位置 X','Offset X'],y:['位置 Y','Offset Y'],run:['试抓','Try grasp'],
 publish:['提交本机榜','Publish locally'],history:['实验记录','Experiments'],board:['本机榜','Local board'],refresh:['刷新榜单','Refresh board'],rankings:['排名方式','Rank by'],
 rate:['成功率','Success'],small:['最短代码','Smallest'],robustScore:['鲁棒性','Robustness'],archive:['水勺自由抓取记录 →','Ladle archive →'],matrix:['抓取矩阵 →','Grasp matrix →'],
 back:['返回试玩','Back to playground'],stop:['停止','Stop'],finish:['查看成绩','View result'],close:['关闭','Close'],cancel:['取消','Cancel'],
 coverageHeading:['多物体表现','Object coverage'],measureAll:['评测全部物体','Test all objects'],
 allObjects:['全部物体','All objects'],previousObject:['上一个物体','Previous object'],nextObject:['下一个物体','Next object'],
 edit:['查看与修改代码','View and edit code'],python:['Python 策略','Python policy'],revert:['还原','Restore'],import:['导入 .py','Import .py'],export:['下载 .py','Save .py'],
 share:['下载可分享的 3D 回放（含程序）','Download shareable 3D replay with code'],scoreRemix:['评测编辑版','Evaluate edits'],
 contract:['编写规则与输入示例','Program rules and input'],sample:['当前物体的输入','Current observation'],kit:['下载练习包','Practice kit'],
 tryCode:['试跑代码','Test code'],evaluate:['评测作品','Evaluate program'],name:['作品名','Program name'],
 fork:['从当前作品改进','Remix this program'],scratch:['从零开始','Start from scratch'],check:['重新检查','Check again'],
 consent:['允许本机 Codex 在独立目录中编写和运行代码，并将任务、物体数据、所选代码和仿真结果发送给当前登录的模型服务。','Allow local Codex to write and run code in a dedicated folder and send the task, object data, selected code and simulation results to the signed-in model service.']
}
const tr=k=>t(...words[k])
const tip=(el,msg)=>{el.title=msg;el.setAttribute('aria-label',msg)}
const btn=(value,fn,cls)=>{
  const b=node('button',value,cls)
  b.type='button';b.onclick=fn;return b
}
const ratio=s=>s?s.held+' / '+s.trials:'–'
const pct=s=>s?.trials?Math.round(100*s.held/s.trials)+'%':'–'
const num=(n,d=2)=>Number.isFinite(n)?String(Number(n.toFixed(d))):'–'
const size=s=>new TextEncoder().encode(s).length
const pressed=(el,value)=>el.setAttribute('aria-pressed',String(!!value))
const objName=o=>o?t(o.name_zh,o.name):''
const label=w=>w.kind==='baseline'?t('官方基线','Starter'):w.kind==='reference'?t('Codex · 四指托握','Codex · Four-finger grip'):w.name
const API='/api/grasp-arena'
const endpoint=(path,args)=>API+path+(args?'?'+new URLSearchParams(args):'')
const query=new URLSearchParams(location.search)
let data,grant,loading=false,busy=false,rank='score',trial=0,stress=false,preview=null,job=null
let localEdit=null,watch=false,poll,progressView=false
const drafts=new Map()
const key=()=>data.work.object+'/'+data.work.id
const draft=()=>drafts.get(key())
const running=()=>['thinking','testing'].includes(job?.status)
const locked=()=>loading||busy
const msg=e=>t(e.error,e.error_en)||e.message||t('请求未完成，请重试。','Request failed. Try again.')
function error(message='',id='alert'){
  const host=$(id)
  host.hidden=!message
  const content=id==='alert'?host.querySelector('span'):host
  content.textContent=message
}
async function api(params,post){
  const opts={cache:'no-store',signal:AbortSignal.timeout(45000)}
  if(post){
    if(!grant)throw Error(t('请刷新页面后重试。','Refresh the page and retry.'))
    Object.assign(opts,{method:'POST',headers:{'Content-Type':'application/json',[grant.header]:grant.token},body:JSON.stringify(post)})
  }
  let r,p
  try{r=await fetch(endpoint('',params),opts);p=await r.json()}
  catch{throw Error(t('无法连接本机挑战，请重试。','Local challenge unavailable. Retry.'))}
  if(!r.ok||p.error)throw Error(msg(p))
  if(p.token&&p.header)grant={token:p.token,header:p.header}
  return p
}
function address(){
  if(!data)return
  const u=new URL(location.href)
  const set={object:data.work.object,id:data.work.id,lang:StudioLocale.lang,trial:trial+1,robust:stress?1:null,job:watch&&job?.id||null}
  for(const [k,v] of Object.entries(set))v==null?u.searchParams.delete(k):u.searchParams.set(k,String(v))
  history.replaceState(history.state,'',u)
}
let toastTimer
function toast(message){
  write('toast',message);$('toast').hidden=false
  clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,3900)
}
function actionState(){
  const blocked=!data||locked()
  for(const k of ['objects','works','codeOpen','size','refresh','restore','shuffle','coverage','standard','robust'])$(k).disabled=blocked
  for(const k of ['publish','scoreRemix','run','tryCode','coverAll','score'])$(k).disabled=blocked||running()
  $('challenge').disabled=blocked
  $('stop').disabled=busy
  if(data){
    $('robust').disabled=blocked||!data.work.robust_trials?.length
    $('standard').disabled=blocked||!data.work.trials?.length
    for(const q of knobs)$(q).disabled=blocked
  }
  $('run').classList.toggle('waiting',busy)
  $('run').querySelector('span').textContent=busy?t('正在运行…','Running…'):tr('run')
  icon($('run').querySelector('i'),busy?'busy':'play')
  $('challenge').querySelector('span').textContent=running()?t('查看进度','View progress'):tr('challenge')
}
const records=()=>stress?data.work.robust_trials:data.work.trials
const selected=()=>records()?.[trial]
const featured=rows=>{
  const i=rows?.findIndex(r=>r.held)
  return i>=0?i:Math.max(0,rows?.findIndex(x=>x.peak_mm===Math.max(...rows.map(y=>y.peak_mm)))??0)
}
let revision=0
async function load(object,id,options={}){
  if(busy)return
  const tick=++revision
  loading=true;actionState();error()
  try{
    const incoming=await api({object,...id&&{id}})
    if(tick!==revision)return
    data=incoming
    preview=null
    stress=!!options.stress&&!!data.work.robust_trials?.length
    const opts=records()
    trial=Number.isInteger(options.index)&&opts?.[options.index]?options.index:featured(opts)
    if(!options.preserveKnobs)setKnobs(selected())
    if(incoming.job&&!running()){
      job=incoming.job
      progressView=true;watch=true;updateJob()
    }
    render()
    if(options.job&&!running())queueMicrotask(()=>{if(tick===revision)restoreJob(options.job)})
  }catch(e){
    if(tick===revision){
      error(msg(e))
      if(data)$('works').value=data.work.id
      else write('loading',t('暂时无法读取挑战。','Challenge unavailable.'))
    }
  }finally{if(tick===revision){loading=false;actionState()}}
}
function render(){
  const {work,object,objects}=data
  document.title=objName(object)+' · '+tr('title')+' · CyberPhysics'
  write('objectName',objName(object))
  $('hero').src=$('still').src=object.thumb
  const menu=$('catalog')
  menu.replaceChildren()
  for(const o of objects){
    const pick=btn(null,()=>{
      if(locked())return
      $('choose').close()
      if(o.slug!==object.slug)load(o.slug)
    })
    const image=node('img')
    image.src=o.thumb;image.alt=''
    pick.append(image,node('span',objName(o)))
    pressed(pick,o.slug===object.slug)
    menu.append(pick)
  }
  const list=data.works.slice().sort((a,b)=>(a.kind==='baseline'?-1:0)-(b.kind==='baseline'?-1:0))
  if(!list.some(w=>w.id===work.id))list.unshift(work)
  $('works').replaceChildren(...list.map(w=>new Option(label(w)+(w.kind==='draft'?t(' · 草稿',' · Draft'):w.kind==='step'?t(' · 练习',' · Practice'):'')+(w.score?'   '+w.score.held+'/'+w.score.trials:''),w.id)))
  $('works').value=work.id
  $('origin').hidden=!work.parent
  write('origin',work.parent?t('改自 ','Based on ')+label(list.find(w=>w.id===work.parent)||{name:work.parent_name}):'')
  $('archive').hidden=object.slug!=='ladle'
  $('archive').href='/objects/free?lang='+StudioLocale.lang
  $('matrix').href='/attributes/history?'+new URLSearchParams({lang:StudioLocale.lang,object:object.slug})
  $('kit').href=endpoint('/kit',{object:object.slug})
  $('sample').textContent=JSON.stringify(data.obs,null,2)
  write('allLabel',t('加测全部 '+objects.length+' 件物体，约 1 分钟','Also test all '+objects.length+' objects, about one minute'))
  drawTrial();showBoard();showProgress();actionState()
}
$('objects').onclick=()=>$('choose').showModal()
$('works').onchange=()=>load(data.object.slug,$('works').value)
$('reload').onclick=()=>data?load(data.object.slug,data.work.id,{index:trial,stress}):load('ladle')
$('refresh').onclick=async()=>{
  if(locked())return
  try{
    const current=data
    const result=await api({object:current.object.slug,id:current.work.id})
    if(current!==data)return
    data.board=result.board;data.global_board=result.global_board;showBoard()
    toast(t('已刷新本机榜','Local board updated'))
  }catch(e){error(msg(e))}
}
function measure(id,value,sub){
  const b=$(id).querySelector('b')
  b.textContent=value
  if(sub)b.append(node('small',' '+sub))
}
const knobs=['mass','mu','x','y']
const values=()=>Object.fromEntries(knobs.map(k=>[k,Number($(k).value)]))
function setKnobs(v){
  $('mass').value=v?.mass??1;$('mu').value=v?.pad_friction??.7
  $('x').value=v?.start_mm[0]??0;$('y').value=v?.start_mm[1]??0
  knobText()
}
function knobText(){
  if(!data)return
  const v=values(), mass=data.obs.mass_g*v.mass
  write('massValue',num(mass,1)+' g · '+num(v.mass)+'×')
  write('muValue',v.mu.toFixed(2))
  for(const k of ['x','y'])write(k+'Value',(v[k]>0?'+':'')+v[k]+' mm')
  const s=preview?.trial||selected()
  const changed=!s||v.mass!==(s.mass??1)||v.mu!==s.pad_friction||v.x!==s.start_mm[0]||v.y!==s.start_mm[1]
  const message=changed?t('条件已更改。点击试抓查看新结果。','Conditions changed. Try a grasp to see the result.'):
    preview?.edited?t('正在试玩编辑版。评测作品后可查看成绩。','Testing edits. Evaluate to see their scores.'):
    preview?t('本次试玩不影响榜单。','Practice does not change the board.'):''
  $('previewNotice').hidden=!message;write('previewNotice',message)
}
knobs.forEach(k=>$(k).oninput=knobText)
$('restore').onclick=()=>setKnobs()
$('shuffle').onclick=()=>{
  for(const k of knobs){
    const el=$(k)
    el.value=+el.min+Math.round(Math.random()*(el.max-el.min)/el.step)*el.step
  }
  knobText()
}
async function run(custom=null){
  if(locked()||running())return
  busy=true;actionState();error();error('','editorError')
  const editor=custom!==null
  try{
    const source=custom??data.work.source
    const p=await api(null,{action:'play',object:data.object.slug,source,...values()})
    const raw=Uint8Array.from(atob(p.motion),ch=>ch.charCodeAt(0)).buffer
    preview={...p,raw,source,edited:source!==data.work.source}
    if(editor)$('editor').close()
    drawTrial(true)
    revealViewer()
  }catch(e){error(msg(e),$('editor').open?'editorError':'alert')}
  finally{busy=false;actionState()}
}
$('run').onclick=()=>run(preview?.edited?preview.source:null)
function revealViewer(){
  const viewer=$('viewer'),r=viewer.getBoundingClientRect()
  const visible=Math.min(innerHeight,r.bottom)-Math.max(0,r.top)
  if(visible<Math.min(r.height,innerHeight)*.65){
    viewer.scrollIntoView({block:'center',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'})
  }
}
function explain(v){
  if(!v)return ''
  if(v.held)return t('持稳 1 秒','Steady for 1 second')
  switch(v.stage){
    case 'lost while lifting':return t('抬升时脱手','Lost contact while lifting')
    case 'table contact':return t('持稳时仍触桌','Touched the table during hold')
    case 'no grip after closing':return t('未抓住物体','Missed the object')
    case 'low lift':return t('抬升不足 96 mm','Lift below 96 mm')
    case 'moves in the hand':return t('物体在手中滑动','Slipped in hand')
    case 'unstable':return t('动作异常，试抓中止','Unstable motion stopped the trial')
    default:return tr('missed')
  }
}
function details(v){
  if(!v)return ''
  if(v.held)return t('已离桌，握持稳定。','Clear of the table and held steady.')
  if(v.stage==='lost while lifting')return v.contact_end_s!=null?t('最后一次接触在 ','Last contact at ')+num(v.contact_end_s)+' s':t('指尖未保持接触。','The hand lost contact.')
  if(v.stage==='table contact')return t('持稳期间触桌 ','Table contact at ')+v.hold_table_samples+' / '+v.hold_samples+t(' 次',' checks')
  if(v.stage==='moves in the hand'&&v.speed_mm_s>=20)return t('末段相对速度 ','Final speed ')+num(v.speed_mm_s)+' mm/s'
  if(v.stage==='unstable')return t('回放停在 ','Replay stopped at ')+num(v.stopped_s)+' s'
  return explain(v)
}
function drawTrial(force=false){
  const w=data.work,v=preview?.trial||selected()
  const edited=!!preview?.edited
  $('share').hidden=!!preview||!v
  if($('share').hidden)$('share').removeAttribute('href')
  else $('share').href=endpoint('/share',{object:w.object,id:w.id,trial:trial+1,robust:stress?1:0,lang:StudioLocale.lang})
  $('publish').hidden=edited||w.kind!=='draft'||data.works.some(x=>x.kind==='baseline'&&x.digest===w.digest)
  $('scoreRemix').hidden=!edited
  $('historyOpen').hidden=edited||!w.job_id
  $('draft').hidden=!edited&&$('publish').hidden&&$('historyOpen').hidden
  $('size').querySelector('span').textContent=edited?t('原作大小','Original size'):tr('bytes')
  measure('size',w.bytes,'B')
  for(const [k,s] of [['standard',w.score],['robust',w.robust]])measure(k,!edited&&s?s.held:'–',!edited&&s?'/ '+s.trials:'')
  measure('coverage',!edited&&w.coverage?w.coverage.cleared:'–',!edited&&w.coverage?'/ '+w.coverage.objects:'')
  pressed($('standard'),!preview&&!stress);pressed($('robust'),!preview&&stress)
  $('overlay').hidden=!v
  const title=preview?(edited?t('编辑版 ','Edited ')+size(preview.source)+' B':t('试玩','Practice')):stress?tr('robust'):w.kind==='step'?t('练习','Practice'):tr('normal')
  write('trialTitle',v?[title,t('摩擦 ','Friction ')+v.pad_friction.toFixed(2),num(data.obs.mass_g*(v.mass??1),1)+' g'].join(' · '):title)
  write('result',explain(v));$('result').className=v?.held?'win':'lost'
  write('why',details(v))
  const stats=$('stats')
  stats.replaceChildren()
  if(v)for(const [name,value] of [[t('抬升','Lift'),num(v.peak_mm,1)+' mm'],[t('滑移','Slip'),num(v.drift_mm)+' mm'],[t('转角','Turn'),num(v.turn_deg,1)+'°']]){
    const span=node('span',name)
    span.append(node('b',value));stats.append(span)
  }
  const rows=records()||[]
  $('replays').hidden=!rows.length
  write('scope',preview?t('回看作品评测','Replay saved trials'):stress?t('回看变质量测试','Replay mass tests'):w.kind==='step'?t('回看练习','Replay practice'):t('回看常规测试','Replay standard tests'))
  const grid=$('trials')
  grid.replaceChildren()
  for(const mu of new Set(rows.map(x=>x.pad_friction))){
    const group=node('div',null,'group-trials')
    group.append(node('small',t('摩擦 ','Friction ')+mu.toFixed(1)))
    rows.forEach((r,i)=>{
      if(r.pad_friction!==mu)return
      const button=btn(r.held?'✓':'×',()=>chooseTrial(stress,i),r.held?'win':'lost')
      button.dataset.trial=i+1
      tip(button,[t('摩擦 ','Friction ')+mu,'XY ('+r.start_mm.join(', ')+') mm',num(data.obs.mass_g*(r.mass??1),1)+' g',explain(r)].join(' · '))
      pressed(button,!preview&&i===trial)
      group.append(button)
    })
    grid.append(group)
  }
  knobText();address()
  displayMotion(v,force)
}
function chooseTrial(robust,index){
  if(locked())return
  stress=robust;preview=null
  trial=Number.isInteger(index)&&records()?.[index]?index:featured(records())
  setKnobs(selected());drawTrial(true)
}
$('standard').onclick=()=>chooseTrial(false,trial)
$('robust').onclick=()=>chooseTrial(true,trial)


// The renderer is reused. Slider changes cannot alter a saved trial or its score.
let viewer=null,opening=null,frame=0,playing=false,start=0,current=0,duration=4,speed=1
let ticket=0,loader,cache,software=false,active=''
function seek(time){
  current=Math.min(duration,Math.max(0,time))
  $('seek').value=current
  const d=duration===4?1:2
  write('clock',current.toFixed(d)+' / '+duration.toFixed(d)+' s')
  viewer?.seek(current)
}
function tick(time){
  if(!playing)return
  const at=(time-start)*speed/1000
  if(at-current>=.039||at>=duration)seek(at)
  if(current>=duration||document.hidden)toggle(false)
  else frame=requestAnimationFrame(tick)
}
function toggle(on){
  cancelAnimationFrame(frame)
  playing=on
  if(on){
    if(current>=duration)seek(0)
    start=performance.now()-1000*current/speed
    frame=requestAnimationFrame(tick)
  }
  const name=playing?'pause':'play'
  tip($('play'),tr(name));icon($('play').querySelector('i'),name)
}
function pending(message,failed){
  $('controls').hidden=true;$('pending').hidden=false
  $('canvas').style.visibility='hidden';$('retry').hidden=!failed
  $('viewer').dataset.ready=failed?'failed':'loading'
  write('loading',message)
}
async function displayMotion(v,force=false){
  if(!v)return
  const id=key()+'/'+stress
  const identity=preview?'preview':id+'/'+trial
  if(active===identity&&!force)return
  active=identity
  const turn=++ticket
  loader?.abort();loader=new AbortController()
  toggle(false);pending(t('加载回放…','Loading replay…'))
  const {signal}=loader
  try{
    let raw=preview?.raw
    if(!raw){
      if(cache?.id===id)raw=cache.raw
      else{
        const args={object:data.object.slug,id:data.work.id}
        if(stress)args.robust=1
        const r=await fetch(endpoint('/motion',args),{signal,cache:'no-store'})
        if(!r.ok)throw Error()
        raw=await r.arrayBuffer()
        if(turn!==ticket)return
        if(raw.byteLength!==20*101*33*4)throw Error()
        cache={id,raw}
      }
    }
    const module=await import('./grasp-replay.js')
    if(turn!==ticket)return
    if(!opening)opening=module.createReplay($('canvas'),software)
    const r=await opening
    if(turn!==ticket)return
    viewer=r
    await viewer.setTrial(data.object,preview||data.work,preview?0:trial,raw)
    if(turn!==ticket)return
    duration=v.stage==='unstable'&&Number.isFinite(v.stopped_s)?Math.max(0,Math.min(4,Math.floor((Math.round(v.stopped_s*100)-1)/4)*.04)):4
    $('seek').max=duration
    const pause=matchMedia('(prefers-reduced-motion: reduce)').matches||document.hidden
    seek(pause?(v.held?3.5:v.contact_end_s??2.5):0)
    $('controls').hidden=false;$('pending').hidden=true
    $('canvas').style.visibility='visible'
    $('viewer').dataset.ready='true'
    if(!pause)toggle(true)
  }catch(e){
    if(turn!==ticket||signal.aborted)return
    if(!software){
      software=true;viewer?.dispose();viewer=opening=null
      return displayMotion(v,true)
    }
    pending(t('回放加载失败，请重试。','Replay could not load.'),true)
  }
}
$('canvas').addEventListener('lost-view',()=>{
  software=true;viewer?.dispose();viewer=opening=null
  displayMotion(preview?.trial||selected(),true)
})
$('play').onclick=()=>toggle(!playing)
$('seek').oninput=e=>{toggle(false);seek(+e.target.value)}
$('speed').onclick=()=>{
  speed=speed===1?2:speed===2?.5:1
  write('speed',speed+'×')
  if(playing)toggle(true)
}
$('retry').onclick=()=>{cache=null;displayMotion(preview?.trial||selected(),true)}
function expanded(){
  const large=document.fullscreenElement||$('viewer').classList.contains('expanded')
  tip($('expand'),tr(large?'collapse':'expand'));icon($('expand').querySelector('i'),large?'small':'full')
}
$('expand').onclick=async()=>{
  try{
    if(document.fullscreenElement)await document.exitFullscreen()
    else if($('viewer').classList.contains('expanded'))$('viewer').classList.remove('expanded')
    else await $('viewer').requestFullscreen()
  }catch{$('viewer').classList.toggle('expanded')}
  expanded()
}
document.addEventListener('fullscreenchange',expanded)
document.addEventListener('keydown',e=>{if(e.key==='Escape'){$('viewer').classList.remove('expanded');expanded()}})
window.addEventListener('pagehide',e=>{
  toggle(false);clearTimeout(poll)
  if(!e.persisted){ticket++;loader?.abort();viewer?.dispose()}
})
function showBoard(){
  const rankings={
    score:{metric:w=>[w.score.held],text:w=>pct(w.score),help:t('按常规持稳率排名','Ranked by standard hold rate')},
    bytes:{metric:w=>[-w.bytes],text:w=>w.bytes+' B',help:t('常规至少 18/20，代码越短越好','At least 18/20 holds, smallest program first')},
    robust:{metric:w=>[w.robust.held],text:w=>pct(w.robust),help:t('按改变质量后的持稳率排名','Ranked by hold rate with varying mass')},
    coverage:{metric:w=>[w.coverage.cleared,w.coverage.held/w.coverage.trials],text:w=>w.coverage.cleared+'/'+w.coverage.objects,help:t('每件至少持稳 3/4 次，按通过件数排名','Objects with at least 3/4 holds count')}
  }
  document.querySelectorAll('[data-rank]').forEach(b=>pressed(b,b.dataset.rank===rank))
  const {metric,text,help}=rankings[rank]
  write('rankHint',help)
  const rows=(rank==='coverage'?data.global_board:data.board).filter(w=>w.score&&(rank!=='bytes'||w.score.held>=18)&&(rank!=='robust'||w.robust)&&(rank!=='coverage'||w.coverage))
  const compare=(a,b)=>metric(b)[0]-metric(a)[0]||(metric(b)[1]||0)-(metric(a)[1]||0)
  rows.sort(compare)
  const board=$('board'),scroll=board.scrollTop
  board.replaceChildren()
  let place=0
  rows.forEach((w,i)=>{
    if(!i||compare(w,rows[i-1]))place=i+1
    const row=btn(null,async()=>{
      if(locked())return
      const showObjects=rank==='coverage'
      if(showObjects&&w.object===data.object.slug&&w.id===data.work.id)return openCoverage()
      await load(w.object,w.id,{stress:rank==='robust'})
      if(showObjects&&w.object===data.object.slug&&w.id===data.work.id)openCoverage()
    },'ranking')
    const bytes=w.bytes+' B'
    row.append(node('em',place),node('strong',label(w)),node('small',rank==='bytes'?pct(w.score):label(w).endsWith(bytes)?'':bytes),node('b',text(w)))
    pressed(row,w.object===data.object.slug&&w.id===data.work.id)
    row.title=[label(w),objName(data.objects.find(o=>o.slug===w.object)),tr('bytes')+' '+w.bytes+' B',tr('normal')+' '+ratio(w.score),tr('robust')+' '+ratio(w.robust),w.coverage?tr('multi')+' '+w.coverage.cleared+'/'+w.coverage.objects:''].filter(Boolean).join(' · ')
    board.append(row)
  })
  if(!rows.length)board.append(node('p',t('还没有上榜作品。试试用 Codex 改进基线。','No entries yet. Try improving the starter with Codex.'),'minor'))
  board.scrollTop=scroll
}
document.querySelectorAll('[data-rank]').forEach(b=>b.onclick=()=>{if(data){rank=b.dataset.rank;showBoard()}})
// Preserve the parent experiment while playing another object's recorded attempts.
const coverageView={
  entries:[], object:null, record:null, raw:null, index:0, tick:0, abort:null,
  player:null, opening:null, fallback:false, frame:0, playing:false, speed:1,
  position:0, duration:4, start:0, scroll:0, ready:false
}
const cv=coverageView
function spread(){
  const c=data.work.coverage
  const rows=$('coverageRows')
  rows.replaceChildren()
  cv.entries=(c?.rows||[]).slice().sort((a,b)=>b.held-a.held)
  const prompt=t('每件抓 4 次，持稳至少 3 次算通过。点物体看回放。','Hold at least 3 of 4 times to pass. Select an object to replay.')
  write('coverageHint',c?prompt:t('用同一份程序试抓全部物体，每件测试 4 次。','Test this program four times on each object.'))
  write('coverProgram',label(data.work)+(c?t(' · 通过 ',' · Passed ')+c.cleared+' / '+c.objects:''))
  for(const passed of [true,false]){
    const group=cv.entries.filter(x=>(x.held>=3)===passed)
    if(!group.length)continue
    rows.append(node('h3',(passed?t('已通过','Passed'):t('未通过','Not passed'))+' · '+group.length,passed?'win':'minor'))
    for(const x of group){
      const o=data.objects.find(obj=>obj.slug===x.object)
      if(!o)continue
      const entry=btn(null,()=>openTarget(o.slug),passed?'cleared':'')
      const image=node('img')
      image.src=o.thumb;image.alt=''
      entry.dataset.object=o.slug
      entry.append(image,node('span',objName(o)),node('b',x.invalid?t('无有效动作','Invalid'):ratio(x),passed?'win':'minor'))
      tip(entry,objName(o)+' · '+ratio(x)+t(' · 查看抓取回放',' · Replay grasps'))
      rows.append(entry)
    }
  }
  $('coverAction').hidden=$('coverAll').hidden=!!c
  if(cv.object){
    coverHeader()
    if(cv.record)coverLabels()
  }else write('coverageHeading',tr('coverageHeading'))
}
function coverHeader(){
  const row=cv.entries.find(x=>x.object===cv.object.slug)
  write('coverageHeading',objName(cv.object))
  write('coverScore',t('持稳 ','Held ')+ratio(row))
  $('coverScore').className=row.held>=3?'win':''
}
function coverAddress(){
  const url=new URL(location.href)
  if($('spread').open&&!cv.object)url.searchParams.set('coverage','1')
  else url.searchParams.delete('coverage')
  if(cv.object){
    url.searchParams.set('target',cv.object.slug)
    url.searchParams.set('attempt',cv.index+1)
  }else{
    url.searchParams.delete('target')
    url.searchParams.delete('attempt')
  }
  history.replaceState(history.state,'',url)
}
function openCoverage(target,index){
  if(!data||$('spread').open)return
  toggle(false)
  spread()
  $('spread').showModal()
  $('spread').scrollTop=cv.scroll=0
  if(target&&cv.entries.some(x=>x.object===target))openTarget(target,index)
  else coverAddress()
}
$('coverage').onclick=()=>openCoverage()
$('coverAll').onclick=()=>{$('spread').close();launch('score',data.work.source,true)}
function coverStop(){
  ++cv.tick
  cv.abort?.abort()
  cv.abort=null
  coverPlaying(false)
  cv.record=cv.raw=cv.object=null
  cv.ready=false
  cv.player?.dispose()
  cv.player=cv.opening=null
  $('spreadList').hidden=false
  $('spreadPlayer').hidden=true
  write('coverageHeading',tr('coverageHeading'))
  coverAddress()
}
$('spread').addEventListener('close',coverStop)
$('coverBack').onclick=()=>{
  const which=cv.object?.slug
  coverStop()
  $('spread').scrollTop=cv.scroll
  $('coverageRows').querySelector('[data-object="'+which+'"]')?.focus({preventScroll:true})
}
function adjacent(delta){
  const i=cv.entries.findIndex(x=>x.object===cv.object?.slug)
  if(i!==-1)openTarget(cv.entries[(i+cv.entries.length+delta)%cv.entries.length].object)
}
$('coverPrev').onclick=()=>adjacent(-1)
$('coverNext').onclick=()=>adjacent(1)
function coverPlaying(on){
  cancelAnimationFrame(cv.frame)
  cv.playing=on&&cv.ready
  const key=cv.playing?'pause':'play'
  icon($('coverPlay').querySelector('i'),key)
  tip($('coverPlay'),tr(key))
  if(!cv.playing)return
  if(cv.position>=cv.duration)coverSeek(0)
  cv.start=performance.now()-cv.position*1000/cv.speed
  cv.frame=requestAnimationFrame(coverTick)
}
function coverSeek(sec){
  cv.position=Math.max(0,Math.min(sec,cv.duration))
  $('coverSeek').value=cv.position
  write('coverClock',cv.position.toFixed(2)+' / '+cv.duration.toFixed(2)+' s')
  cv.player?.seek(cv.position)
}
function coverTick(ms){
  if(!cv.playing||document.hidden)return coverPlaying(false)
  const sec=(ms-cv.start)*cv.speed/1000
  if(sec-cv.position>=.039||sec>=cv.duration)coverSeek(sec)
  if(sec>=cv.duration)coverPlaying(false)
  else cv.frame=requestAnimationFrame(coverTick)
}
$('coverPlay').onclick=()=>coverPlaying(!cv.playing)
$('coverSeek').oninput=e=>{coverPlaying(false);coverSeek(+e.target.value)}
$('coverSpeed').onclick=()=>{
  cv.speed=cv.speed===1?2:cv.speed===2?.5:1
  write('coverSpeed',cv.speed+'×')
  if(cv.playing)coverPlaying(true)
}
document.addEventListener('visibilitychange',()=>{if(document.hidden)coverPlaying(false)})
window.addEventListener('pagehide',()=>{if(cv.object)coverStop()})
function coverLoading(message,canRetry=false){
  coverPlaying(false)
  cv.ready=false
  $('coverPending').hidden=false
  $('coverRetry').hidden=!canRetry
  $('coverCanvas').style.visibility='hidden'
  $('coverOverlay').hidden=$('coverControls').hidden=true
  $('coverScene').dataset.ready=canRetry?'failed':'loading'
  write('coverLoading',message)
}
function coverLabels(){
  const v=cv.record.trials[cv.index]
  write('coverAt',t('摩擦 ','Friction ')+v.pad_friction.toFixed(1)+' · XY ('+v.start_mm.join(', ')+') mm')
  write('coverOutcome',explain(v))
  $('coverOutcome').className=v.held?'win':'lost'
  $('coverTrials').replaceChildren(...cv.record.trials.map((r,i)=>{
    const choice=btn(null,()=>coverSelect(i),r.held?'win':'lost')
    choice.dataset.attempt=i+1
    choice.append(node('span',(r.held?'✓ ':'× ')+t('第 '+(i+1)+' 次','Trial '+(i+1))),
                  node('small',t('摩擦 ','Friction ')+r.pad_friction.toFixed(1)))
    tip(choice,t('第 '+(i+1)+' 次','Trial '+(i+1))+' · '+explain(r)+' · XY ('+r.start_mm.join(', ')+') mm')
    pressed(choice,cv.index===i)
    return choice
  }))
  write('coverDetail',details(v)+' · '+t('最高抬升 ','Peak lift ')+num(v.peak_mm,1)+' mm · '+t('转角 ','Turn ')+num(v.turn_deg,1)+'°')
  $('coverShare').href=endpoint('/share',{object:data.work.object,id:data.work.id,target:cv.object.slug,trial:cv.index+1,lang:StudioLocale.lang})
  tip($('coverPlay'),tr(cv.playing?'pause':'play'))
}
async function coverSelect(i){
  if(!cv.record?.trials[i])return
  const stamp=++cv.tick
  cv.index=i
  const v=cv.record.trials[i]
  coverAddress()
  coverLoading(t('加载回放…','Loading replay…'))
  coverLabels()
  try{
    if(!cv.opening){
      const mod=await import('./grasp-replay.js')
      if(cv.tick!==stamp)return
      const creating=mod.createReplay($('coverCanvas'),cv.fallback)
      cv.opening=creating
      creating.then(viewer=>{if(creating!==cv.opening)viewer.dispose()},()=>{})
    }
    const viewer=await cv.opening
    if(cv.tick!==stamp)return
    cv.player=viewer
    await viewer.setTrial(cv.object,cv.record,i,cv.raw)
    if(cv.tick!==stamp)return
    cv.duration=v.stopped_s!=null?Math.max(0,Math.floor((Math.round(v.stopped_s*100)-1)/4)*.04):4
    $('coverSeek').max=cv.duration
    cv.ready=true
    $('coverPending').hidden=true
    $('coverOverlay').hidden=$('coverControls').hidden=false
    $('coverCanvas').style.visibility='visible'
    $('coverScene').dataset.ready='true'
    const pause=document.hidden||matchMedia('(prefers-reduced-motion: reduce)').matches
    coverSeek(pause?(v.held?3.5:v.contact_end_s??2.5):0)
    coverPlaying(!pause)
  }catch{
    if(cv.tick!==stamp)return
    cv.player?.dispose()
    cv.player=cv.opening=null
    if(!cv.fallback){cv.fallback=true;return coverSelect(i)}
    coverLoading(t('回放加载失败。','Replay unavailable.'),true)
  }
}
async function openTarget(slug,index){
  const obj=data.objects.find(o=>o.slug===slug)
  const item=cv.entries.find(x=>x.object===slug)
  if(!obj||!item)return
  const stamp=++cv.tick
  cv.abort?.abort()
  const {signal}=cv.abort=new AbortController()
  if(!cv.object)cv.scroll=$('spread').scrollTop
  cv.object=obj
  cv.index=0
  cv.record=cv.raw=null
  $('spreadList').hidden=true
  $('spreadPlayer').hidden=false
  $('spread').scrollTop=0
  $('coverTrials').replaceChildren()
  write('coverDetail','')
  coverHeader()
  coverAddress()
  coverLoading(t('加载回放…','Loading replay…'))
  if(item.invalid){
    coverLoading(t('程序未生成有效动作，未开始抓取。','No valid motion was produced for this object.'))
    return
  }
  const args={object:data.work.object,id:data.work.id,target:slug}
  const fetchOptions={signal,cache:'no-store'}
  try{
    const [res,clip]=await Promise.all([fetch(endpoint('/coverage',args),fetchOptions),fetch(endpoint('/motion',args),fetchOptions)])
    if(!res.ok||!clip.ok)throw Error()
    const [record,raw]=await Promise.all([res.json(),clip.arrayBuffer()])
    if(stamp!==cv.tick)return
    if(record.object!==slug||record.digest!==data.work.digest||record.trials.length!==4||raw.byteLength!==4*101*33*4)throw Error()
    cv.record=record
    // The shared player uses a twenty-trial buffer; only the four measured slots are selectable.
    const packed=new Uint8Array(20*101*33*4)
    packed.set(new Uint8Array(raw))
    cv.raw=packed.buffer
    await coverSelect(Number.isInteger(index)&&record.trials[index]?index:featured(record.trials))
  }catch{
    if(stamp===cv.tick&&!signal.aborted)coverLoading(t('回放加载失败，请重试。','Could not load this replay.'),true)
  }
}
$('coverRetry').onclick=()=>openTarget(cv.object.slug,cv.index)
$('coverCanvas').addEventListener('lost-view',()=>{
  if(!cv.record)return
  cv.player?.dispose()
  cv.player=cv.opening=null
  cv.fallback=true
  coverSelect(cv.index)
})


function editorLabels(){
  write('editorSubtitle',label(data.work)+' · '+objName(data.object))
  write('contract',t('提交单个 Python 文件，最多 32 KiB。plan(obs) 接收物体几何、标称质量和关节范围，返回 200 帧 × 26 个关节目标，单位为米、弧度。可用基础运算、NumPy 和 math。也可以把练习包交给自己的 Agent，再导入 .py 文件。','Use a single Python file up to 32 KiB. plan(obs) takes geometry, nominal mass and joint limits and returns 200 frames of 26 targets in metres and radians. Basic arithmetic, NumPy and math are available. Give the practice kit to your own agent and import its .py file.'))
  const n=size($('source').value),invalid=n>32768||!$('source').value.trim()
  write('byteCount',n+' B')
  $('byteCount').className=invalid?'lost':''
  write('saved',draft()?t('已修改 · 当前页保留','Edited · kept on this page'):t('原始程序','Original program'))
  $('tryCode').disabled=$('score').disabled=invalid||locked()||running()
  $('revert').disabled=!draft()
  $('export').disabled=invalid
}
function editChanged(imported=false){
  const source=$('source').value
  if(source===data.work.source)drafts.delete(key())
  else drafts.set(key(),{source,imported:imported||draft()?.imported})
  editorLabels()
  error(size(source)>32768?t('请把程序缩小至 32 KiB 以内。','Reduce the program to 32 KiB or less.'):'','editorError')
}
function edit(){
  if(!data||locked())return
  $('source').value=draft()?.source??data.work.source
  error('','editorError');editorLabels()
  $('editor').showModal()
  $('source').scrollTop=0
}
$('size').onclick=$('codeOpen').onclick=edit
$('source').oninput=()=>editChanged()
$('source').onkeydown=e=>{
  if(e.key==='Tab'&&!e.shiftKey){
    e.preventDefault()
    const a=e.target
    a.setRangeText('    ',a.selectionStart,a.selectionEnd,'end')
    editChanged()
  }
}
$('revert').onclick=()=>{
  $('source').value=data.work.source;editChanged()
  if(preview?.edited)chooseTrial(stress,trial)
}
$('import').onclick=()=>$('sourceFile').click()
$('sourceFile').onchange=async e=>{
  const file=e.target.files[0]
  e.target.value=''
  if(!file)return
  if(!file.size||file.size>32768||!file.name.toLowerCase().endsWith('.py')){
    error(t('请导入不超过 32 KiB 的 .py 文件。','Choose a .py file up to 32 KiB.'),'editorError');return
  }
  const at=key()
  try{
    const code=new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer())
    if(!$('editor').open||at!==key())return
    $('source').value=code
    editChanged(true)
  }catch{error(t('请使用 UTF-8 编码的程序。','Use a UTF-8 program.'),'editorError')}
}
$('export').onclick=()=>{
  const href=URL.createObjectURL(new Blob([$('source').value],{type:'text/plain;charset=utf-8'}))
  const link=node('a')
  link.download=data.work.object+'-'+(draft()?'remix':data.work.name.replace(/[^\w\u4e00-\u9fff-]+/g,'_'))+'.py'
  link.href=href;link.click();setTimeout(()=>URL.revokeObjectURL(href),1000)
}
$('tryCode').onclick=()=>run($('source').value)
$('score').onclick=()=>launch('score',$('source').value,false)
$('scoreRemix').onclick=()=>{if(preview?.edited)launch('score',preview.source,false)}


// Stop, publish, and permission to run local Codex are always separate decisions.
let requestKind='score',version=0,probe=null,checking=false,fromWork=true
const dialog=(name,open)=>open?$(name).showModal():$(name).close()
for(const b of document.querySelectorAll('button[data-close]'))b.onclick=()=>{if(!busy)b.closest('dialog').close()}
for(const d of document.querySelectorAll('dialog'))d.addEventListener('cancel',e=>{if(busy)e.preventDefault()})
$('launch').onclose=()=>{version++;probe=null;checking=false;$('consent').checked=false}
$('historyOpen').onclick=()=>restoreJob(data.work.job_id)
$('challenge').onclick=()=>{
  if(running()){watch=progressView=true;showProgress();address();return}
  launch('codex')
}
function formLabels(){
  const ai=requestKind==='codex'
  write('launchTitle',ai?tr('challenge'):tr('evaluate'))
  write('launchHelp',ai?t('Codex 最多探索 10 分钟，自动保存关键改动和试抓回放。评测后由你决定是否上榜。','Codex will explore for up to 10 minutes and save key changes and replays. You decide whether to publish.'):
    t('按常规和变质量各测 20 次，约 5–10 秒。成绩先存为本机草稿。','Run 20 standard and 20 mass tests in about 5–10 seconds. Your result is saved as a local draft.'))
  $('codexChoices').hidden=$('auth').hidden=!ai
  pressed($('remix'),fromWork);pressed($('scratch'),!fromWork)
  write('parentHint',fromWork?t('从已保存的作品「'+label(data.work)+'」开始。','Start from the saved program “'+label(data.work)+'”.'):
    t('只提供物体、灵巧手和练习环境。','Use only the object, hand and practice environment.'))
  write('connection',checking?t('正在检查连接…','Checking connection…'):probe?.ready?probe.model:t('请检查本机 Codex 登录状态。','Check your local Codex login.'))
  $('connection').className=probe?.ready?'win':''
  $('consent').disabled=checking||!probe?.ready||busy
  $('check').disabled=checking||busy
  $('go').disabled=busy||!$('name').value.trim()||ai&&(checking||!probe?.ready||!$('consent').checked)
  write('go',busy?t('处理中…','Working…'):ai?t('开始探索','Start exploration'):t('开始评测','Start evaluation'))
}
async function check(){
  const n=++version
  checking=true;probe=null;$('consent').checked=false
  error('','formError');formLabels()
  try{
    const result=await api({check:1})
    if(version===n)probe=result
  }catch(e){if(version===n)error(msg(e),'formError')}
  finally{if(version===n){checking=false;formLabels()}}
}
function launch(kind,source=null,all=false){
  if(locked()||running())return
  requestKind=kind;localEdit=source;probe=null;fromWork=true
  $('all').checked=all;$('consent').checked=false
  $('name').value=(kind==='codex'?'Codex':t('我的作品','My program'))+' · '+objName(data.object)
  $('name').value=$('name').value.slice(0,32)
  error('','formError');formLabels();$('launch').showModal()
  if(kind==='codex')check()
}
$('check').onclick=check
$('name').oninput=$('consent').onchange=formLabels
for(const k of ['remix','scratch'])$(k).onclick=()=>{fromWork=k==='remix';$('consent').checked=false;formLabels()}
$('submitForm').onsubmit=async e=>{
  e.preventDefault()
  formLabels()
  if($('go').disabled||locked())return
  const ai=requestKind==='codex'
  const payload={action:requestKind,object:data.work.object,name:$('name').value.trim(),all:$('all').checked,
    parent:(ai?!fromWork:draft()?.imported&&localEdit!==data.work.source)?null:data.work.id}
  if(ai)payload.consent='code-session'
  else payload.source=localEdit
  await begin(payload)
}
function confirmAction(title,message,caption,task){
  write('confirmTitle',title);write('confirmMessage',message);write('confirmAction',caption)
  $('confirmAction').onclick=()=>{if(!busy){$('confirm').close();task()}}
  $('confirm').showModal()
}
$('publish').onclick=()=>{
  const w=data.work
  if(w.kind!=='draft'||locked())return
  const already=data.board.some(row=>row.digest===w.digest)
  const message=already?t('相同程序已上榜。复测一致时保留原作者，可补充多物体成绩。','This program is already ranked. A matching rerun keeps its author and may add coverage.'):
    t('复测一致后将在本机榜展示「'+label(w)+'」的成绩、源码和回放。','A matching run will list “'+label(w)+'” with its code, scores and replays on this machine.')
  confirmAction(tr('publish'),message,t('确认提交','Confirm entry'),()=>begin({action:'publish',id:w.id}))
}
$('stop').onclick=()=>{
  const id=job.id
  confirmAction(t('停止这次挑战？','Stop this challenge?'),t('已完成的步骤仍可回看。','Completed steps remain available.'),tr('stop'),async()=>{
    if(!running()||id!==job.id)return
    try{await api(null,{action:'stop',id});updateJob()}
    catch(e){error(msg(e))}
  })
}
async function begin(payload){
  if(locked()||running())return
  busy=true;actionState();error();error('','formError')
  if($('launch').open)formLabels()
  try{
    const result=await api(null,payload)
    for(const k of ['launch','editor'])if($(k).open)$(k).close()
    job=result.job;watch=progressView=true
    showProgress();address();updateJob()
  }catch(e){error(msg(e),$('launch').open?'formError':'alert')}
  finally{busy=false;actionState();if($('launch').open)formLabels()}
}
async function restoreJob(id){
  if(!id||locked()||running()&&id!==job.id)return
  try{
    const result=await api({job:id})
    if(!running()||job.id===id){
      job=result.job
      progressView=true;watch=running()
      showProgress();address();actionState()
      if(watch)updateJob()
    }
  }catch(e){error(msg(e))}
}
function showProgress(){
  const visible=!!job&&progressView
  document.querySelector('.arena-settings').hidden=visible
  document.querySelector('.arena-board').hidden=visible
  $('progress').hidden=!visible
  if(!visible)return
  const stage=job.stage
  const state={
    code:job.status==='thinking'?t('Codex 正在编写策略','Codex is writing code'):t('正在复测练习方案','Checking practice trials'),
    score:t('正在评测常规抓取','Testing standard holds'),robust:t('正在改变物体质量','Testing different masses'),
    coverage:t('正在测试其他物体','Testing other objects'),verify:t('正在上榜复测','Verifying for publication')
  }
  const done=job.status==='done'
  write('progressTitle',job.action==='codex'?t('Codex 探索','Codex exploration'):job.action==='publish'?tr('publish'):tr('evaluate'))
  write('runName',job.name)
  write('status',done?t('已完成','Completed'):job.status==='stopped'?t('已停止','Stopped'):job.status==='error'?t('中断','Interrupted'):state[stage])
  write('count',stage==='code'||!running()?job.practice_count?t('自测 '+job.practice_count+' 次',job.practice_count+' trials'):'':job.done+' / '+job.total)
  $('bar').hidden=!running()
  if(job.total){$('bar').max=job.total;$('bar').value=job.done}
  else $('bar').removeAttribute('value')
  error(job.error?msg(job):'','jobError')
  $('stop').hidden=!running()
  $('finish').hidden=!job.work_id
  $('finish').onclick=()=>openFinished()
  const feed=$('journey'),scroll=feed.scrollTop
  feed.replaceChildren()
  const steps=job.history||[]
  for(const [index,item] of steps.entries()){
    const row=btn(null,()=>{
      if(locked())return
      watch=false;load(job.object,item.id)
    },'step-row')
    const title=node('div',null,'between')
    title.append(node('b',t('第 '+(index+1)+' 轮','Step '+(index+1))+' · '+item.bytes+' B'),node('span',ratio(item),'minor'))
    row.append(title,node('p',t(item.note,item.note_en)||t('查看本轮回放','Replay this step')))
    pressed(row,item.id===data.work.id)
    feed.append(row)
  }
  if(!steps.length&&running()&&stage==='code')feed.append(node('p',t('保存第一版程序后，这里将显示试抓结果。','Practice results will appear with the first saved program.'),'minor'))
  feed.scrollTop=watch?feed.scrollHeight:scroll
}
async function openFinished(){
  if(!job?.work_id||locked())return
  watch=progressView=false
  await load(job.object,job.work_id)
  showProgress()
}
function updateJob(){
  clearTimeout(poll)
  if(running()&&!document.hidden)poll=setTimeout(refreshJob,1650)
}
async function refreshJob(){
  const id=job?.id
  if(!id)return
  try{
    const result=await api({job:id})
    if(job?.id!==id)return
    job=result.job
    showProgress();actionState()
    const latest=job.history?.at(-1)
    if(job.status==='done'){
      if(watch&&!locked()&&!document.querySelector('dialog[open]'))await openFinished()
      else if(!progressView)await refreshPrograms()
      const baseline=data.work.kind==='draft'&&data.works.some(w=>w.kind==='baseline'&&data.work.digest===w.digest)
      toast(job.action==='publish'?t('已复测，成绩已在本机榜。','Verified and listed locally.'):
        baseline?t('这份程序与官方基线相同。修改代码后可上榜。','This matches the starter. Edit the code to compete.'):
        t('评测完成，已保存到作品列表。','Evaluation complete. Saved to programs.'))
    }else if(running()&&watch&&latest&&latest.id!==data.work.id&&!locked()&&!$('spread').open)await load(job.object,latest.id)
    if(job.status==='error'&&!progressView)error(msg(job))
  }catch(e){error(msg(e))}
  finally{updateJob()}
}
async function refreshPrograms(){
  if(locked())return
  const current=data
  try{
    const incoming=await api({object:current.object.slug,id:current.work.id})
    if(current!==data)return
    data=incoming
    render()
  }catch(e){error(msg(e))}
}
$('return').onclick=()=>{watch=progressView=false;showProgress();address()}
document.addEventListener('visibilitychange',()=>{
  if(document.hidden){toggle(false);clearTimeout(poll)}
  else if(running())refreshJob()
})
function labels(){
  document.querySelectorAll('[data-ui]').forEach(el=>el.textContent=tr(el.dataset.ui))
  document.querySelectorAll('[data-tip]').forEach(el=>tip(el,tr(el.dataset.tip)))
  const lines=[
    [t('拿起并持稳','Lift and hold'),t('物体离桌、抬高至少 96 毫米，并在最后 1 秒持续与手接触。手中滑移小于 10 毫米，末段相对速度小于 20 毫米/秒。','Keep the object in contact with the hand, off the table and at least 96 mm above its start for the final second. Slip must stay under 10 mm and final relative speed under 20 mm/s.')],
    [t('怎样比成绩','Comparing programs'),t('每件物体使用一条 4 秒动作。常规评测分 4 档摩擦，每档 5 个起点。变质量时，5 个起点的质量分别为原来的 0.6、0.8、1.2、1.4、1.6 倍。成功率相同则并列。','One 4-second motion per object. Standard trials use four friction levels and five starts. Mass tests use 0.6×, 0.8×, 1.2×, 1.4× and 1.6× the nominal mass across these starts. Equal hold rates tie.')],
    [t('最短代码','Smallest program'),t('常规至少持稳 18 次才参加最短代码排名。按提交的整个 Python 文件计算 UTF-8 字节，包括参数和数据。','At least 18 of 20 standard holds qualify. Size counts every UTF-8 byte in the submitted Python file, including parameters and data.')],
    [tr('multi'),t('同一份程序在每件物体上测 4 次，持稳至少 3 次算通过。先比较通过的物体数，再比较总成功率。','Each object counts if the same program holds it in at least 3 of 4 trials. Rank by objects cleared, then overall hold rate.')],
    [tr('board'),t('作品复测一致后才上本机榜。官方基线只作对照，试玩不改成绩。','Publishing requires a matching rerun. The starter is for comparison. Practice does not change your scores.')]
  ]
  $('rulesText').replaceChildren(...lines.flatMap(([h,p])=>[node('h3',h),node('p',p)]))
  if(data){
    render();expanded()
    tip($('play'),tr(playing?'pause':'play'))
    if($('editor').open)editorLabels()
    if($('launch').open)formLabels()
    if($('spread').open)spread()
  }else write('loading',t('正在读取挑战…','Loading challenge…'))
}
$('rulesOpen').onclick=()=>dialog('rules',true)
window.addEventListener('studio-language',labels)
labels()
load(query.get('object')||'ladle',query.get('id'),{index:Number(query.get('trial'))-1,stress:query.get('robust')==='1',job:query.get('job')}).then(()=>{
  if(data&&(query.has('target')||query.get('coverage')==='1'))openCoverage(query.get('target'),Number(query.get('attempt'))-1)
})
