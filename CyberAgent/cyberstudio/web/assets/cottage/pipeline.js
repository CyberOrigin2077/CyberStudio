import {viewer} from './objects.js'
const $=id=>document.getElementById(id)
const {locale:L,control,icon,stamp}=CottagePlayer
const {el}=Flow
const pair=(zh,en)=>[zh,en]
import {names,objectTypes,byStep,objectLink} from './case.js'
// A cottage replay may involve the same tool without demonstrating the same skill.
// Switching power on/off opens the tool overview, not trigger actuation.
const trainingTool=()=>modelKeys().includes('glue')?'glue':modelKeys().includes('lighter')?'igniter':null
const titles={
 data:pair('采集真人动作','Record motion'),scribe:pair('识别动作与接触','Label contacts'),
 physics:pair('构建物理场景','Model the scene'),mimic:pair('学习操作技能','Learn skills'),
 memory:pair('复用操作技能','Reuse skills'),deploy:pair('真机部署','Deploy to hardware')
}
const desc={
 data:pair('第一视角、身体动作与手部触觉','First-person video, motion and touch'),
 scribe:pair('定位手碰到物体的时刻','Identify what each hand touches and when'),
 physics:pair('重建物体与接触关系','Reconstruct objects and contacts'),
 mimic:pair('让机器人复现示范动作','Learn to repeat the demonstration'),
 memory:pair('把操作拆成技能，换个位置也能沿用。','Reuse the same sequence of skills at a new position.'),
 deploy:pair('计划中','Coming soon')
}
let doc,room,reel,player,active=null,loop=false,mine=0,swapped=false,pending=false,following=true,lesson=null
let activeModel,inspect,preview,poseSignals,stepLinks=new Map()
const modal=$('asset-modal')
const label=s=>L(names[s.n-1],s.name)
const number=n=>String(n).padStart(2,'0')
const modelKeys=()=>byStep[active.n-1].split(' ')
const assets=()=>modelKeys().map(k=>L(...objectTypes[k].slice(0,2))).join(' · ')
const duration=s=>s.window_s[1]-s.window_s[0]
const current=()=>active?active.window_s[0]+Math.min(duration(active)-.001,(reel?.at||0)*duration(active)):0
const media=async name=>{
 const r=await fetch('/assets/scribe/'+name+'.bin')
 if(!r.ok)throw Error()
 return new Int16Array(await r.arrayBuffer())
}
function node(s,index){
 const id=s.id,tag=id==='deploy'?'div':id==='physics'?'button':'a'
 const links={data:'/data',scribe:'/scribe',mimic:'/mimic',memory:'/memory'}
 const thumb=el('span',{class:'evidence',id:'pic-'+id,'aria-hidden':'true'})
 const text=el('span',{class:'node-text'},[
  el('span',{class:'hd'},[el('span',{class:'ico',html:'<svg viewBox="0 0 24 24" aria-hidden="true">'+ICON[id]+'</svg>'}),el('span',{class:'module',text:s.name})]),
  el('b',{class:'name',id:'title-'+id}),el('span',{class:'caption',id:'desc-'+id}),
  tag==='div'?null:el('span',{class:'go-case'},[el('span',{id:'action-'+id}),el('i',{text:' →'})])
 ])
 const card=el(tag,{class:'node'+(tag==='div'?' soon':''),id:'node-'+id,style:'--i:'+index+(s.rgb?';--c:'+s.rgb:''),href:links[id],type:tag==='button'?'button':null},[thumb,text])
 if(id==='physics')card.onclick=openObject
 return card
}
function build(){
 const stage=id=>Flow.STAGES.find(s=>s.id===id)
 $('graph').dataset.noI18n=''
 $('graph').replaceChildren(node(stage('data'),0),node(stage('scribe'),1),
  el('div',{id:'loop',class:'loop'},[node(stage('physics'),2),el('div',{class:'xch'},[
   el('span',{id:'x-down',style:'--c:'+stage('physics').rgb}),
   el('a',{id:'x-up',href:'/measure',style:'--c:'+stage('mimic').rgb})]),node(stage('mimic'),3)]),
  node(stage('memory'),4),node(Flow.DEPLOY,5))
 $('pic-data').append(el('canvas',{width:480,height:300}))
 $('pic-scribe').append(el('canvas',{width:960,height:600}))
 $('pic-mimic').append(el('img',{alt:''}))
 // The saved observation follows the selected action. The deployment illustration
 // is a single rendered pose of the same CyberDex model, not an execution.
 $('pic-memory').innerHTML=`
   <span class="notes-art">
     <span class="sheet back"></span>
     <span class="sheet middle"></span>
     <span class="sheet front">
       <img alt=""><i class="ribbon"></i>
       <svg class="lines" viewBox="0 0 100 13" fill="none" stroke="currentColor" stroke-linecap="round">
        <path d="M5 3h50m-50 7h31" stroke-width="2.2" opacity=".87"/>
        <path d="M68 8h5l4-6 5 10 4-7 3 3h6" stroke-width="1.6"/>
       </svg>
     </span>
   </span>`
 $('pic-deploy').innerHTML=`
   <span class="hand-art">
    <svg viewBox="0 0 210 120" fill="none" stroke="currentColor" stroke-width="1">
     <path opacity=".22" stroke-dasharray="2 4" d="M105 0v120M0 60h210"/>
     <path opacity=".75" d="M16 27V14h13m152 0h13v13M16 93v13h13m152 0h13V93"/>
     <circle cx="105" cy="60" r="51" stroke-dasharray="1 4" opacity=".52"/>
    </svg>
    <img src="/assets/cottage/cyberdex-study.png" alt="">
   </span>`

 $('current-step').onclick=()=>{ $('watch').scrollIntoView({block:'start',behavior:'smooth'});$('run-bar').querySelector('[aria-current=true]')?.focus({preventScroll:true}) }
 $('watch-title').textContent=L('圣诞小屋 · 动作回放','Cottage replay')
 $('run-bar').replaceChildren(...doc.steps.map(s=>{
  const button=el('button',{type:'button','data-clip':s.n,class:'clip-row',onclick:()=>{loop=true;following=true;go(s.n,0,true)}},[
    el('img',{src:F501.still('robot',s.n),alt:''}),el('span',{class:'order',text:number(s.n)}),
    el('span',{class:'clip-title'}),el('small',{class:'duration',text:Math.round(duration(s))+'s'}),el('i',{html:icon('play')})])
  return button
 }))
 $('run-bar').addEventListener('pointerenter',()=>following=false)
 $('run-bar').addEventListener('wheel',()=>following=false,{passive:true})
 $('run-bar').addEventListener('touchmove',()=>following=false,{passive:true})
 $('run-bar').addEventListener('mouseleave',()=>following=true)
 $('jump-graph').onclick=()=>{if(reel){reel.play(false);player.translate()};$('canvas').scrollIntoView({block:'start',behavior:'smooth'});$('current-step').focus({preventScroll:true})}
 $('clip-ego').onclick=()=>swapped?player.toggle():swap()
 $('robot-view').addEventListener('click',()=>{if(swapped)swap()})
 $('switch-screen').onclick=swap
 $('repeat').onclick=()=>{loop=!loop;translate()}
 const render=()=>requestAnimationFrame(wire)
 new ResizeObserver(render).observe($('loop'))
 document.fonts.ready.then(render)
 render()
}
function matchMemory(mem){
 const cases=[]
 for(const c of mem?.chains||[]){
  if(c.kind!=='sop')continue
  for(const r of c.steps){
   const scope=(r.case?.where||'').split('·')[0]
   if(!/^Steps? /.test(scope))continue
   const exact=Number(r.link?.match(/(?:#step-|[?&]step=)(\d+)/)?.[1])
   for(const n of (scope.match(/\d+/g)||[]).map(Number))
    cases.push({n,exact:exact===n,title:r.what,href:'/memory?entry='+encodeURIComponent(c.id)+'&item='+r.n+'#experience'})
  }
 }
 for(const c of cases)if(!stepLinks.has(c.n)||(!stepLinks.get(c.n).exact&&c.exact))stepLinks.set(c.n,c)
 const chair=mem?.chains?.find(c=>c.id==='f501-sop-3-body')?.steps.find(s=>s.link==='/mimic#body-chair')
 if(chair)stepLinks.set(3,{title:chair.what,body:true,href:'/memory?entry=f501-sop-3-body&item='+chair.n+'#experience'})
}
function swap(){
 if(!room||!active)return
 swapped=!swapped
 $('clip-ego').classList.toggle('inset',!swapped)
 $('robot-view').classList.toggle('inset',swapped)
 player.show();translate()
}
function translate(){
 const title=loop?L('循环当前动作','Loop this clip'):L('顺序播放','Play in order')
 $('repeat').innerHTML=icon(loop?'loop':'list')+'<span>'+title+'</span>'
 $('repeat').title=loop?L('切换到顺序播放','Switch to playlist'):L('循环当前动作','Loop this clip')
 $('repeat').setAttribute('aria-pressed',String(loop))
 $('watch-title').textContent=L('圣诞小屋 · 动作回放','Cottage replay')
 $('review-step').textContent=L('查看真人与机器人对照 →','Compare human and robot →')
 $('jump-graph').textContent=L('查看当前动作的研发流程 ↑','See this action in the pipeline ↑')
 $('all-clips').textContent=L('全部动作','All actions')+' · '+doc.steps.length
 $('list-tip').textContent=L('选中后循环播放','Select a clip to loop it')
 $('clip').ariaLabel=L('同步回放','Synchronized replay')
 $('real-label').textContent=L('真人示范','Human')
 $('clip-ego').title=swapped?'':L('切换到真人示范','Switch to human')
 $('robot-view').title=swapped?L('切换到仿真','Switch to simulation'):L('拖动旋转，双击复位','Drag to orbit, double-click to reset')
 control($('switch-screen'),'swap','交换大小画面','Swap views')
 control($('close-object'),'close','关闭','Close')
 $('x-down').textContent=L('↓ 物理模型','↓ Models')
 $('x-up').textContent=L('↑ 动作对照','↑ Compare')
 for(const s of doc.steps){
  const row=$('run-bar').children[s.n-1]
  row.querySelector('.clip-title').textContent=label(s)
  row.querySelector('.duration').textContent=s.policy?Math.round(duration(s))+'s':L('规划动作','Planned')
  row.title=label(s)+' · '+stamp(duration(s))
 }
 for(const id of Object.keys(titles)){
  $('title-'+id).textContent=L(...titles[id]);$('desc-'+id).textContent=L(...desc[id])
 }
 if(active){
  $('current-step').textContent=L('当前动作 · ','Action · ')+number(active.n)+'　'+label(active)+(matchMedia('(max-width:1080px)').matches?L(' · 切换 ↓',' · Switch ↓'):'　↗')
  $('current-step').title=L('定位到当前回放','Go to the active replay')
  $('run-name').textContent=label(active)
  $('sim-label').textContent=active.policy?L('机器人仿真','Simulation'):L('仿真 · 规划动作','Simulation · Planned')
  $('action-data').textContent=L('看原片','View video')
  $('action-scribe').textContent=L('看标注','See labels')
  $('action-physics').textContent=L('查看物体','Inspect objects')
  $('desc-physics').textContent=assets()
  $('action-mimic').textContent=active.policy?L('看训练结果','View training'):L('查看规划动作','View plan')
  const tool=trainingTool()
  $('action-memory').textContent=tool?L('查看操作流程','View procedure'):L('浏览技能库','Browse skills')
  if(tool==='igniter')$('desc-memory').textContent=L('拿起点火枪，换握后用食指扣动扳机。','Pick up the lighter, regrasp and press with the index finger.')
  if(tool==='glue')$('desc-memory').textContent=L('侧握拿起胶枪，换握后对准目标打胶。','Lift the glue gun from the side, regrasp, aim and press.')
  if(active.n===21)$('desc-memory').textContent=L('食指退出护圈，放稳点火枪再松手。','Withdraw the index finger and set down the lighter before letting go.')
  for(const id of ['data','scribe','mimic','physics','memory']){
   const card=$('node-'+id)
   card.title=(tool||id!=='memory'?label(active)+' · ':'')+$('action-'+id).textContent
  }
 }
 requestAnimationFrame(wire)
}
function links(){
 if(!active)return
 const q='?t='+current().toFixed(3)
 for(const id of ['data','scribe']){
  const href='/'+id+q
  $('node-'+id).href=href
  $('rail-'+id).href=href
 }
 $('flow-next').href='/data'+q
}
function remember(){
 if(!active)return
 const u=new URL(location.href)
 u.searchParams.set('step',active.n);u.searchParams.set('at',reel.at.toFixed(6))
 u.searchParams.set('loop',loop?'1':'0')
 if(swapped)u.searchParams.set('human','1');else u.searchParams.delete('human')
 if(u.href!==location.href)history.replaceState(history.state,'',u)
}
function updatePreview(){
 if(!active)return
 const video=[...$('clip-ego').querySelectorAll('video')].find(v=>v.style.opacity==='1')
 if(!video||video.readyState<2||video.seeking)return
 $('pic-data').firstChild.getContext('2d').drawImage(video,0,0,480,300)
 const ctx=$('pic-scribe').firstChild.getContext('2d')
 ctx.drawImage(video,0,0,960,600)
 if(poseSignals)window.drawScribeOverlay(ctx,...poseSignals,Math.min(7356,Math.floor(current()/.033216)))
 return true
}
async function go(n,f=0,play=true){
 const id=++mine
 pending=true
 reel.play(false)
 const s=doc.steps[n-1]
 if(!await reel.show(n)||id!==mine)return
 active=s;pending=false
 if(f)reel.seek(f)
 if(!room||!$('robot-view').querySelector('canvas')){
  $('clip').classList.add('solo');$('clip-ego').classList.remove('inset')
 }
 for(const id of ['pic-data','pic-scribe']){const c=$(id).firstChild;c.getContext('2d').clearRect(0,0,c.width,c.height)}
 $('pic-mimic').firstChild.src=F501.still('robot',n)
 $('pic-memory').querySelector('img').src=F501.still('person',n)
 $('part-no').textContent=number(n)+' / '+doc.steps.length
 $('review-step').href=$('x-up').href='/measure?step='+n
 $('node-mimic').href=$('rail-mimic').href='/mimic#step-'+n
 lesson=stepLinks.get(n)
 const memory=new URL('/memory',location.href)
 const tool=trainingTool()
 if(tool){
  memory.searchParams.set('tool',tool)
  const skill=({2:'use',12:'use',14:'use',21:'put'})[n]
  if(skill)memory.searchParams.set('skill',skill)
 }
 if(lesson){
  const note=new URL(lesson.href,location.href)
  memory.searchParams.set('record',note.searchParams.get('entry'))
  memory.searchParams.set('case',note.searchParams.get('item'))
  memory.searchParams.set('fromStep',n)
 }
 $('node-memory').href=$('rail-memory').href=memory.pathname+memory.search
 const row=$('run-bar').children[n-1]
 for(const b of $('run-bar').children)b.setAttribute('aria-current',String(b===row))
 if(following){
  const parent=$('run-bar'),rect=row.getBoundingClientRect(),box=parent.getBoundingClientRect()
  if(rect.top<box.top||rect.bottom>box.bottom)parent.scrollTop+=rect.top-box.top-6
 }
 translate();links();remember()
 if(play)reel.play(true)
 player.show();player.translate()
 reel.prepare(n%doc.steps.length+1)
 preview?.show(n,objectTypes[modelKeys()[0]][2]).catch(()=>{})
 updatePreview()
}
async function openObject(){
 if(!active||pending)return
 const resume=reel.playing
 reel.play(false);player.translate();remember()
 $('asset-name').textContent=number(active.n)+' · '+label(active)
 $('to-library').textContent=L('浏览物体库 →','Browse the object library →')
 $('to-sim').textContent=L('查看仿真动作 →','View simulated motion →');$('to-sim').href='/mimic#step-'+active.n
 $('to-pinch').hidden=active.n!==8;$('to-pinch').textContent=L('查看捏取实验 →','View pinch →')
 $('object-tabs').replaceChildren(...modelKeys().map(k=>el('button',{type:'button',text:L(...objectTypes[k].slice(0,2)),onclick:()=>loadObject(k)})))
 const reset=el('button',{type:'button',id:'reset-object',onclick:()=>inspect?.reset()})
 reset.innerHTML=icon('resize')+L('复位视角','Reset view')
 $('object-tabs').append(reset)
 modal.onclose=()=>{if(resume)reel.play(true);player.translate()}
 modal.showModal()
 loadObject(modelKeys()[0])
}
async function loadObject(k){
 activeModel=k
 $('to-library').href=objectLink(k)
 for(const [i,b] of [...$('object-tabs').querySelectorAll('button:not(#reset-object)')].entries())b.setAttribute('aria-pressed',String(modelKeys()[i]===k))
 try{
  inspect??=viewer($('object-stage'))
  await inspect.show(active.n,objectTypes[k][2],reel.at)
  if(k!==activeModel)return
  $('object-note').textContent=L('圣诞小屋 · 当前仿真中的物体模型　拖动旋转，滚轮缩放','Christmas Cottage · Model from this simulation. Drag to rotate, scroll to zoom.')
 }catch{$('object-note').textContent=L('无法显示模型，请打开对应的仿真回放。','Model unavailable. Open the simulation replay.')}
}
$('close-object').onclick=()=>modal.close()
modal.onclick=e=>{
 const b=modal.getBoundingClientRect()
 if(e.target===modal&&(e.clientX<b.left||e.clientX>b.right||e.clientY<b.top||e.clientY>b.bottom))modal.close()
}
async function init(){
 const [steps,mem]=await Promise.all([F501.load(),Flow.json('/api/memory').catch(()=>null)])
 if(!steps)throw Error('Missing recording')
 doc=steps;matchMemory(mem);build();translate()
 Promise.all([media('f501-body-signals'),media('ego_hands')]).then(data=>{poseSignals=data;updatePreview()}).catch(()=>{})
 try{preview=viewer($('pic-physics'))}catch{}
 room=await F501.Room($('robot-view'),'steps')
 if(room&&!await room.loaded)room=null
 const step=offset=>{following=true;return go((active.n-1+offset+doc.steps.length)%doc.steps.length+1,0,true)}
 reel=F501.Reel([{host:$('clip-ego'),src:n=>F501.clip('person',n)}],{room,step:n=>n,seconds:n=>duration(doc.steps[n-1]),onend:()=>{
   if(loop)reel.seek(0)
   else step(1)
 }})
 player=CottagePlayer.create($('clip'),{playing:()=>reel.playing,play:on=>{if(active&&!pending){reel.play(on);remember()}},seek:f=>{if(!active||pending)return;reel.seek(Math.min(.9999,f));links();remember()},rate:r=>reel.rate(r),step:d=>active&&step(d)})
 const initial=Number(Flow.query.get('step')),start=doc.steps[initial-1]?initial:1
 loop=Flow.query.get('loop')==='1'||(Flow.query.has('step')&&!Flow.query.has('loop'))
 if(Flow.query.get('human')==='1'){swapped=true;$('clip-ego').classList.remove('inset');$('robot-view').classList.add('inset')}
 await go(start,Math.max(0,Math.min(.999,+Flow.query.get('at')||0)),!Flow.query.has('at')&&!matchMedia('(prefers-reduced-motion:reduce)').matches)
 let mark=0,lastAt=-1
 function frame(now){
   if(!pending&&active&&!document.hidden){
     reel.tick()
     player.update(reel.at*duration(active),duration(active))
     if(now-mark>100){links();if(lastAt!==reel.at){if(updatePreview())lastAt=reel.at};mark=now}
   }
   requestAnimationFrame(frame)
 }
 requestAnimationFrame(frame)
 addEventListener('studio-language',translate)
 matchMedia('(max-width:1080px)').addEventListener('change',translate)
 document.addEventListener('click',e=>{if(e.target.closest('a[href]')){links();remember()}},true)
 document.addEventListener('visibilitychange',()=>{if(document.hidden)remember()})
 window.addEventListener('pagehide',remember)
 if(location.pathname==='/'&&Flow.query.has('at')&&active)player.show()
 document.body.dataset.ready='home'
}
init().catch(e=>{console.error(e);$('run-name').textContent=L('回放加载失败，请刷新重试。','Reload to retry the replay.')})
