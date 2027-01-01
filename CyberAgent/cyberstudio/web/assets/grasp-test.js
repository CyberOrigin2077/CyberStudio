/* One trial screen per library object. Only user actions can request a run. */
const $=id=>document.getElementById(id), {el}=Flow, api='/api/object-trial';
const gp=GraspPicker,t=gp.t, STATIC=!!document.documentElement.dataset.static;
Flow.header('physics',{kind:'warn',text:STATIC?'Preview':'LOCAL SIMULATION'},{view:'attributes'});
const bar=Flow.status('Object challenges · Local practice',[]);
const query=new URLSearchParams(location.search), slug=query.get('object')||'';
const base=api+'?object='+encodeURIComponent(slug);
const queryFor=r=>r?.experiment_name?'&experiment='+encodeURIComponent(r.experiment_name):r?.run?'&run='+encodeURIComponent(r.run):'';
const url=(object,r)=>gp.url(object)+queryFor(r);
let D, current, list=[],result,board=[],mode='useDefault',busy='',timer=0,started=0,approval=null,selectedTrial=-1,offline=false;
const canTest=()=>D?.available!==false&&D?.attributes?.length>0;
function shortTime(r){
 const match=/^(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(?:\d{2})?_/.exec(r.experiment_name||'');
 if(match)return match[1]+'-'+match[2]+'-'+match[3]+' '+match[4]+':'+match[5];
 const d=new Date(r.created_utc);
 if(!Number.isFinite(d.getTime()))return '';
 const two=n=>String(n).padStart(2,'0');
 return d.getFullYear()+'-'+two(d.getMonth()+1)+'-'+two(d.getDate())+' '+two(d.getHours())+':'+two(d.getMinutes());
}
const same=(a,b)=>a&&b&&['attribute','depth_mm','squeeze_mm'].every(k=>a[k]===b[k]);
function payload(){return {action:'score',object:slug,attribute:$('grasp').value,depth_mm:+$('depth').value,squeeze_mm:+$('squeeze').value}}
function matches(){return !!same(payload(),result)}
const failure=stage=>({
 'lost while lifting':t('抬起时掉落','Dropped during lift'),
 'no grip after closing':t('手指闭合后未抓住','Missed after closing'),
 'moves in the hand':t('手中滑移','Slipped in the hand'),
 'knocked on the way in':t('接近时碰偏','Knocked during approach')
})[stage]||t('未拿稳','Did not hold')
function graspName(id){
 const [shape,from,axis,region]=id.split('.');
 const fingers={pinch2:t('两指','Two fingers'),tripod:t('三指','Tripod'),pinch5:t('五指','Five fingers')}[shape]
 return [fingers,from==='top'?t('上方','Top'):t('侧面','Side'),axis==='narrow'?t('窄边','Narrow'):t('宽边','Wide'),
         region==='centre'?t('中心','Centre'):t('端部','End')].join(' · ')
}
async function request(path,body){
 const response=await fetch(path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{cache:'no-store'});
 const data=await response.json();
 if(!response.ok||data.error)throw data;
 return data;
}
function reportError(e,box,action){
 const msg=e?.error||e?.message||String(e);
 const general=t('本机测试不可用，请检查评测服务。','Check the local simulation service.')
 box.textContent=e?.error_en?t(e.error,e.error_en):msg.startsWith('This setting cannot start.')?
  t('此抓法无法起步，请更换深度或抓法。','Choose a different depth or grasp to start.'):
  action==='enter'?t('提交失败，请检查名称后重试。','Check your name and retry.'):
  action==='refresh'?t('无法刷新本机榜。','Local board unavailable.'):
  action==='saved'?t('此结果与当前物体或评测版本不匹配，请重新测试。','This result is unavailable for the current object and version. Retest this grip.'):
  action==='score'?t('抓取未能完成，请检查设置后重试。','Check your grip settings and retry.'):general;
 $('technicalError').hidden=false;
 $('technicalError').textContent=msg;
}
function configurePicker(){
 gp.fill($('pickObject'),slug,list);
 const n=list.filter(o=>o.available!==false).length
 $('availableCount').textContent=t('选择物体 · 共 '+list.length+' 件','Choose an object · '+list.length+' models')
 $('pickObject').disabled=!!busy||!list.length
 $('objectIcon').replaceChildren(...[gp.image(current)].filter(Boolean));
 $('objects').classList.toggle('picker-empty',!current)
 $('modelPreview').replaceChildren(...[gp.image(current)].filter(Boolean));
 $('sample').textContent=slug?gp.label(current):t('选择物体，开始试抓','Choose an object to test')
 if(!slug){
  const menu=$('libraryMenu')
  menu.hidden=false
  menu.setAttribute('aria-label',t('从物体库选择','Choose from the library'))
  const entries=list.filter(o=>o.available!==false)
  menu.replaceChildren(...entries.map(o=>el('a',{href:gp.url(o.slug)},[gp.image(o),el('span',{text:gp.label(o)})])))
 }
 if($('boardTitle'))$('boardTitle').textContent=gp.label(current)
 if(!STATIC&&(!slug||canTest())){
  let arena=$('graspArena')
  if(!arena){
   arena=el('a',{id:'graspArena',class:'btn btn-line','data-no-i18n':''})
   $('graspHand').after(arena)
  }
  arena.textContent=t('比较控制程序 · 独立榜单 →','Compare programs · Separate board →')
  arena.href='/objects/arena?'+new URLSearchParams({object:slug||'ladle',lang:StudioLocale.lang})
 }
 if(slug==='ladle'&&!STATIC){
  let free=$('ladleFree')
  if(!free){
   free=el('a',{id:'ladleFree',class:'btn btn-line','data-no-i18n':''})
   ($('graspArena')||$('graspHand')).after(free)
  }
  free.textContent=t('水勺 · 自由抓取 →','Ladle · Free grasp →')
  free.href='/objects/free?lang='+StudioLocale.lang
 }
 $('attributes').href='/attributes/history?'+new URLSearchParams({lang:StudioLocale.lang,...(canTest()?{object:slug}:{})})
 $('challengeList').href='/physics/recordings'+(current?'?object='+encodeURIComponent(slug):'')
 $('recording').href='/challenges'+(current?'?object='+encodeURIComponent(slug):'')+'#objects'
 $('sampleCaption').textContent=Number.isFinite(current?.mass_g)?t('模型质量 ','Model mass ')+Number(current.mass_g.toFixed(2))+' g':''
 $('availability').textContent=offline?t('本机的抓取服务未就绪，请检查 Wuji Hand 2.2 评测环境。','Check that the local Wuji Hand 2.2 evaluator is running.'):
  !slug?t('从物体库选一个物体，或让本机自动选物试抓。','Choose a library object or let local search choose one for you.'):D?.available===false?(current?gp.reason(D):t('物体库中未找到该物体，请选择其他物体。','Object not found. Choose a different one.')):
  STATIC?t('在本机版载入评测环境后可试抓。','Open the local app to run the grasp test.'):t('选择抓法后，在 20 种条件下测试。','Choose a grip to test in 20 simulated conditions.')
 $('description').textContent=!slug?'':D?.available===false?'Use a different object':'Hold the object steady for 1 second.'
 $('autoAny').disabled=!!busy||!n||offline||D.reason_code==='physics'||D?.physics_available===false&&D?.available!==false
 $('localPick').hidden=STATIC||!n||offline
 if(!STATIC&&D.available===false){
  $('boardLabel').hidden=true
  $('boardTitle').textContent=slug?t('其他抓取对象','Other objects'):t('快速选择','Quick picks')
  $('alternatives').hidden=false
  const candidates=list.filter(o=>o.available!==false&&o.slug!==slug)
  const featured=['bottle-cap','pet-bottle','ladle','spatula'].map(s=>candidates.find(o=>o.slug===s)).filter(Boolean)
  $('alternatives').replaceChildren(...[...new Set([...featured,...candidates])].slice(0,4).map(o=>
   el('a',{href:gp.url(o.slug)},[gp.image(o),el('span',{text:gp.label(o)}),'→'])))
 }
}
$('pickObject').onchange=e=>{if(e.target.value&&e.target.value!==slug&&!busy)gp.follow(gp.url(e.target.value))}
function choose(which){
 if(busy||!canTest())return
 mode=which
 if(mode==='useDefault')setPlan(D.example)
 $('error').textContent='';entryConfirmation(false);sync()
 if(mode==='useCustom')$('grasp').focus({preventScroll:true})
}
function availablePairs(attribute){
 const a=D.attributes.find(s=>s.id===attribute)
 return a?.pairs??D.settings.map(s=>[s.depth_mm,s.squeeze_mm])
}
function setPlan(r){
 $('grasp').value=r.attribute
 const pairs=availablePairs(r.attribute)
 if(!pairs.length)throw Error('No reachable settings')
 const choice=pairs.find(([d,s])=>d===r.depth_mm&&s===r.squeeze_mm)||pairs.find(([d])=>d===r.depth_mm)||pairs[0]
 const depths=[...new Set(pairs.map(p=>p[0]))],squeezes=pairs.filter(([d])=>d===choice[0]).map(p=>p[1])
 $('depth').replaceChildren(...depths.map(n=>new Option(n+' mm',n)))
 $('squeeze').replaceChildren(...squeezes.map(n=>new Option(n+' mm',n)))
 $('depth').value=choice[0];$('squeeze').value=choice[1]
 $('editorHint').textContent=choice[0]!==r.depth_mm||choice[1]!==r.squeeze_mm?
  t('原参数不适合此抓法，已选择可用组合。','The previous settings do not fit. A valid combination is selected.'):
  t('仅列出当前抓法可用的参数。','Only valid settings for this grip are shown.')
}
for(const id of ['useDefault','useSearched','useCustom'])$(id).onclick=()=>choose(id)
$('resetPair').onclick=()=>{if(!busy){setPlan({...D.example,attribute:$('grasp').value});entryConfirmation(false);sync()}}
function plan(){
 const p=payload()
 for(const id of ['useDefault','useSearched','useCustom']){
   $(id).disabled=!!busy
   $(id).setAttribute('aria-pressed',String(mode===id))
 }
 $('customOptions').hidden=mode!=='useCustom'
 $('useCustom').setAttribute('aria-expanded',String(mode==='useCustom'))
 $('score').textContent=mode==='useSearched'?'Search and test this object':'Run 20 trials'
 $('score').disabled=!!busy||!D.physics_available||!availablePairs(p.attribute).some(([d,s])=>d===p.depth_mm&&s===p.squeeze_mm)
 $('nextAction').hidden=!!busy||!result||matches()||mode==='useSearched'
 $('alternate').hidden=true
 for(const id of ['grasp','depth','squeeze','resetPair','refresh','author','enter','confirmEntry','cancelEntry','manualMode','codexMode'])$(id).disabled=!!busy
 const args=mode==='useSearched'?{action:'auto',object:slug}:p
 const head='POST '+location.origin+api+'\nOrigin: '+location.origin+'\nContent-Type: application/json\n\n'
 $('api').textContent='GET '+location.origin+base+'\n\n'+head+JSON.stringify(args,null,2)
 $('apiEnter').textContent='GET '+location.origin+base+(matches()?queryFor(result):'&run=<run ID>')+'\n\n'+head+
   JSON.stringify({action:'enter',object:slug,run:matches()?result.run:'<run ID>',author:'My agent'},null,2)
}
function progress(){
 const testing=['score','auto','any'].includes(busy),done=matches(),at=testing?1:done?2:0
 const pane=$('progressPane')
 pane.dataset.state=testing?'testing':done?'complete':'ready'
 pane.setAttribute('aria-busy',String(testing))
 $('inFlight').hidden=!testing
 $('steps').children[1].textContent=testing?'Testing':done?'20 tests run':'Test grasp'
 $('steps').children[2].textContent=!testing&&done?'Results ready':'View result'
 for(const [i,li] of [...$('steps').children].entries()){
   li.classList.toggle('reached',i<=at)
   if(i===at)li.setAttribute('aria-current','step');else li.removeAttribute('aria-current')
 }
 if(testing&&!timer){
  document.querySelectorAll('video').forEach(v=>v.pause())
  $('inFlight').querySelector('h2').textContent=busy==='any'?'Searching for an object and grip…':busy==='auto'?'Searching for a grip…':'Testing the selected grasp'
  started=performance.now()
  const tick=()=>{
   const seconds=Math.floor((performance.now()-started)/1000)
   $('elapsed').textContent=t('本机仿真 · 已用时 '+seconds+' 秒','Local simulation · '+seconds+' s elapsed')
  }
  tick();timer=setInterval(tick,1000);pane.scrollTop=0
  if(innerWidth<=759)$('inFlight').scrollIntoView({block:'nearest'})
 }
 if(!testing&&timer){clearInterval(timer);timer=0}
}
function entryConfirmation(open){
 approval=open?result.run:null
 $('confirmation').hidden=!open
 $('author').readOnly=open
 $('enter').hidden=open
 if(open)$('confirmationText').textContent=gp.label(current)+' · '+result.score.held+' / '+result.score.trials
}
function sync(){
 progress()
 $('pickObject').disabled=!!busy||!list.length
 $('autoAny').disabled=!!busy||offline||D.reason_code==='physics'||D.physics_available===false&&D.available!==false
 if(!canTest())return
 plan()
 const valid=matches(),listed=result&&board.find(x=>same(x,result))
 $('entry').hidden=!valid||!!listed
 $('compare').textContent=!valid?'Settings changed. The numbers above belong to the previous run.':''
 if(busy)$('notice').textContent=''
 else if(listed&&valid)$('notice').textContent=(listed.run===result.run?'Entered on this machine · rank ':'Same settings already listed at rank ')+listed.rank+' by '+listed.author+'.'
 else $('notice').textContent=!result?(board.length?'Select a row to review its local run.':'Run a test before entering.'):valid?'Only this saved run will be entered.':'Run your new settings to enter.'
}
function drawBoard(){
 const scores=$('scores')
 if(!board.length){scores.textContent='No entries for this object yet.';return}
 scores.replaceChildren(el('div',{class:'row-title'},['#','Entry','Held','Clean'].map(text=>el('span',{text}))),
  ...board.map(b=>el('a',{href:url(slug,b),'aria-current':result?.run===b.run?'page':null},[
    b.rank,el('span',{},[el('span',{text:b.author,translate:['Default grip','Anonymous'].includes(b.author)?null:'no'}),el('small',{class:'board-entry',text:shortTime(b)})]),
    el('span',{class:'num',text:b.held}),el('span',{class:'num',text:b.clean})])))
}
function selectTrial(index){
 const trial=result.trials[index]
 if(!trial)return
 selectedTrial=index
 for(const cell of $('trials').querySelectorAll('button'))cell.setAttribute('aria-pressed',String(+cell.dataset.index===index))
 const status=trial.held?trial.clean?t('拿稳且转角达标','Held within 30°'):t('拿稳但转角超过 30°','Held with excess rotation'):failure(trial.stage)
 const fmt=v=>Number.isFinite(v)?+v.toFixed(2):'–'
 $('trial').replaceChildren(el('b',{text:status+' · μ '+trial.pad_friction+' · XY ('+trial.start_mm.join(', ')+') mm'}),
   t('抬升 ','Lift ')+fmt(trial.rise_mm)+' mm · '+t('滑移 ','Drift ')+fmt(trial.drift_mm)+' mm · '+
   t('末速度 ','Final speed ')+fmt(trial.speed_mm_s)+' mm/s · '+t('转角 ','Turn ')+fmt(trial.turn_deg)+'°')
 gp.replay(slug,result.run,index,$('trial'))
}
function show(r,revision=false){
 if(r.object!==slug||r.trials.length!==D.rules.trials||!D.attributes.some(a=>a.id===r.attribute))throw Error('Different trial')
 result=r;setPlan(r);mode=r.search?'useSearched':same(r,D.example)?'useDefault':'useCustom'
 entryConfirmation(false)
 $('preview').hidden=true;$('result').hidden=false
 $('label').textContent=gp.label(current)+' · '+shortTime(r)
 const misses=Object.entries(r.score.stages).filter(([k])=>k!=='held').sort((a,b)=>b[1]-a[1])
 const held=r.score.held,total=r.score.trials
 $('headline').replaceChildren(String(held),el('small',{text:'/ '+total}))
 $('conclusion').textContent=held===total?t('20 次都拿稳了。','Held across all 20 trials.'):misses.length?
   t(misses[0][1]+' 次'+failure(misses[0][0])+'。',failure(misses[0][0])+' × '+misses[0][1]+'.'):
   t(total-held+' 次未拿稳。',(total-held)+' failed holds.')
 $('diagnosis').textContent=''
 $('trialInspector').open=true
 $('technical').open=false
 const config=graspName(r.attribute)+' · '+t('深度 ','Depth ')+r.depth_mm+' mm · '+t('闭合 ','Squeeze ')+r.squeeze_mm+' mm'
 $('summary').replaceChildren(el('span',{text:'Held and within 30°'}),el('b',{text:r.score.clean+' / '+r.score.trials}))
 $('resultKind').textContent=r.search?t('本机比较了 '+r.search.candidates+' 组候选。','Local search compared '+r.search.candidates+' candidates. ')+config:config
 $('resultSource').textContent=r.search?t('本机自动搜索，未调用 Codex。','Local parameter search without Codex.'):t('物体库模型 · 本机仿真','Library model · local simulation')
 const grid=$('trials')
 grid.replaceChildren(el('span',{text:'Friction'}),...D.rules.starts_mm.map((_,i)=>el('span',{text:t('起点 ','Start ')+(i+1)})))
 for(const mu of D.rules.frictions){
  grid.append(el('span',{text:mu}))
  for(const start of D.rules.starts_mm){
   const index=r.trials.findIndex(x=>x.pad_friction===mu&&x.start_mm.every((v,i)=>v===start[i]))
   if(index<0){grid.append(el('span',{text:'–'}));continue}
   const x=r.trials[index]
   const title='μ '+mu+' · XY ('+x.start_mm.join(', ')+') mm · '+(x.held?x.clean?t('拿稳且转角达标','Held within 30°'):t('拿稳但转角过大','Held with excess rotation'):failure(x.stage))
   grid.append(el('button',{type:'button',class:x.clean?'held':x.held?'turned':'','data-index':index,title,'aria-label':title,
    text:x.clean?'✓':x.held?'H':'×',onclick:()=>selectTrial(index)}))
  }
 }
 selectTrial(revision&&selectedTrial>=0?selectedTrial:Math.max(0,r.trials.findIndex(t=>!t.held)))
 const details=PhysicsDetails('Experiment details',[
  ['Experiment name',r.experiment_name||'–'],['Run ID',r.run],['Object ID',r.object],['Grasp ID',r.attribute],
  ['Simulation engine','MuJoCo '+r.engine?.mujoco],['Evaluation version',r.version],
 ])
 details.querySelector('summary').after(el('p',{class:'hint',id:'config',text:config}))
 details.append(el('a',{id:'json',href:base+queryFor(r),download:'',text:'Run JSON ↓'}))
 details.querySelector('summary').remove()
 $('runDetails').replaceChildren(...details.childNodes)
 $('runDetails').append(el('p',{class:'hint',style:'margin-top:10px',text:'MuJoCo '+r.engine?.mujoco+' · '+r.seconds+' seconds · local simulation'}))
 bar.set('Object challenges · Local practice')
 if(!revision){
  const target=new URL(url(slug,r),location.href)
  if(new URL(location.href).searchParams.has('lang'))target.searchParams.set('lang',window.StudioLocale.lang)
  history.replaceState(history.state,'',target)
 }
}
async function act(action){
 if(STATIC||offline||!D||busy||(!canTest()&&action!=='any'))return
 const scoring=['score','any','auto'].includes(action)
 if(action==='enter'&&(!matches()||approval!==result.run||$('entry').hidden))return
 const args=action==='score'?payload():action==='enter'?{action,object:slug,run:approval,author:$('author').value}:
   scoring?{action:'auto',object:action==='any'?'auto':slug}:null
 busy=action;entryConfirmation(false);sync()
 $('error').textContent=$('enterError').textContent=''
 $('technicalError').hidden=true;$('technicalError').textContent='';$('savedAuto').hidden=true
 try{
  const data=await request(args?api:base,args)
  if(!document.body.isConnected)return
  if(scoring&&data.object!==slug){
   if(action!=='any'||!data.result||data.object!==data.result.object||!list.some(o=>o.slug===data.object))throw Error('Object mismatch')
   const dest=url(data.object,data.result)
   $('showAuto').textContent=t('查看自动试抓结果 →','Open the automatic test result →')
   $('showAuto').href=dest;$('savedAuto').hidden=false
   gp.follow(dest);return
  }
  if(data.object!==slug)throw Error('Object mismatch')
  board=data.board
  if(scoring){show(data.result);$('progressPane').scrollTop=0}
  drawBoard()
 }catch(e){reportError(e,$(action==='enter'?'enterError':'error'),action)}
 finally{
  busy='';sync()
  if(scoring&&innerWidth<=759&&$('savedAuto').hidden)($('error').textContent?$('error'):$('steps')).scrollIntoView({block:'start'})
 }
}
$('setup').onsubmit=e=>{e.preventDefault();if(!document.body.hasAttribute('data-object-codex')&&!$('score').disabled)act(mode==='useSearched'?'auto':'score')}
$('entry').onsubmit=e=>{e.preventDefault();if(!busy&&matches())entryConfirmation(true)}
$('cancelEntry').onclick=()=>entryConfirmation(false)
$('confirmEntry').onclick=()=>act('enter')
$('refresh').onclick=()=>act('refresh')
$('autoAny').onclick=()=>act('any')
$('setup').onchange=e=>{if(D&&e.target.closest('#manualSetup')){setPlan(payload());entryConfirmation(false);$('error').textContent='';sync()}}
function options(){
 const previous=$('grasp').value
 $('grasp').replaceChildren(...D.attributes.filter(a=>availablePairs(a.id).length).map(a=>new Option(graspName(a.id),a.id)))
 if(previous)$('grasp').value=previous
}
async function init(){
 let examples
 try{
  if(STATIC){
   examples=await request(api)
   D=Object.hasOwn(examples,slug)?examples[slug]:null
  }else if(slug)D=await request(base)
 }catch(e){
  if(e.error_en)reportError(e,$('error'),'load')
 }
 if(D&&(!STATIC&&(D.library!==true||D.hand!=='Wuji Hand 2.2')||D.object!==slug)){
  offline=true;D=null
 }
 list=D?.objects||[]
 if(!list.length&&!STATIC)list=await gp.fromLibrary().catch(()=>[])
 if(!list.length){offline=!STATIC;list=gp.fallback}
 list=list.map(o=>({...gp.fallback.find(f=>f.slug===o.slug),...o}))
 current=list.find(o=>o.slug===slug)
 if(!D){
  if(slug&&current?.available)offline=true
  D={...current,object:slug,available:false}
 }
 if(!current&&D.name)current={...D,slug}
 if(!STATIC&&!canTest())D.available=false
 if(D.thumb&&current)current.thumb=D.thumb
 configurePicker()
 document.body.dataset.object=slug
 if(STATIC||D.available===false){
  document.body.setAttribute('data-unavailable','')
  $('label').textContent=!slug?'Objects':STATIC?'Preview':'Test unavailable'
  $('scores').textContent=''
  if(STATIC)$('boardTitle').parentElement.replaceChildren(el('h2',{text:'Local board'}),el('p',{text:t('请在本机安装 CyberStudio 后进行测试。','Install CyberStudio locally to run tests.')}),el('a',{class:'btn btn-line',href:'/manual/start/install/',text:'Install CyberStudio'}))
  document.body.dataset.ready='object-trial';return
 }
 const r=D.rules
 $('manualSetup').hidden=false
 $('rules').replaceChildren(...[
  'Lift at least '+r.rise_min_mm+' mm of the requested '+r.lift_mm+' mm and finish clear of the table.',
  'During the '+r.hold_s+' s hold, drift under '+r.drift_below_mm+' mm relative to the hand. Finish below '+r.speed_below_mm_s+' mm/s relative speed.',
  'A clean hold also ends within '+r.clean_max_deg+'° of the initial orientation.'
 ].map(text=>el('li',{text})))
 $('conditions').textContent='Pad friction '+r.frictions.join(', ')+'. Starting XY offsets in mm '+r.starts_mm.map(s=>'('+s.join(', ')+')').join(' ')+'.'
 options()
 const initial={...D.example}
 if(D.attributes.some(a=>a.id===query.get('attribute')&&availablePairs(a.id).length))initial.attribute=query.get('attribute')
 for(const k of ['depth_mm','squeeze_mm'])if(query.has(k))initial[k]=Number(query.get(k))
 setPlan(initial)
 mode=same(payload(),D.example)?'useDefault':'useCustom'
 board=D.board
 const target={experiment_name:query.get('experiment'),run:query.get('run')}
 if(target.experiment_name||target.run){
  try{
   const saved=await request(base+queryFor(target))
   if(saved.object!==slug)throw Error('Object mismatch')
   show(saved.result);board=saved.board
  }catch(e){reportError(e,$('error'),'saved')}
 }
 if(!D.physics_available)reportError(Error(D.physics_missing),$('error'),'load')
 drawBoard();sync();document.body.dataset.ready='object-trial'
 ObjectCodex.mount({
   task:slug,rules:r,physics:D.physics_available,seed:payload,manualBusy:()=>!!busy,lookup:run=>request(base+queryFor({run})),
   refresh:async()=>{board=(await request(base)).board;drawBoard();sync()}
 })
}
addEventListener('studio-language',()=>{
 if(!D||!list.length)return
 configurePicker()
 if(canTest()){
  const p=payload(),previous=mode
  options()
  if(result){show(result,true);setPlan(p);mode=previous}
  entryConfirmation(false);sync()
 }
})
init().catch(e=>reportError(e,$('error'),'load'))
