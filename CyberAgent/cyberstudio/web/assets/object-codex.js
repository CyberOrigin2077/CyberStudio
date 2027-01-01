/* The user's Codex picks grasp settings. Scores and trial details come from
   the existing local judge. Opening a task never starts or submits a run. */
const ObjectCodex=(()=>{
 'use strict'
 const $=id=>document.getElementById(id), {el}=Flow
 const t=(zh,en)=>StudioLocale.lang==='zh'?zh:en
 const active=job=>['connecting','thinking','testing','stopping','submitting'].includes(job?.status)
 const msg=(item,key)=>item?.[key+(StudioLocale.lang==='zh'?'':'_en')]||item?.[key]
 const label=(tag,text)=>el(tag,{text})
 const order=(a,b)=>b.held-a.held||b.clean-a.clean
 function grip(r){
   const [shape,from,axis,region]=r.attribute.split('.')
   const fingers={pinch2:t('两指','Two fingers'),tripod:t('三指','Three fingers'),pinch5:t('五指','Five fingers')}[shape]
   const position=from==='top'?t('上方','Top'):t('侧面','Side')
   const face=axis==='narrow'?t('窄轴','Narrow'):t('宽轴','Wide')
   const place=region==='centre'?t('中心','Centre'):t('端部','End')
   return [fingers,position,face,place].join(' · ')
 }
 function params(r,previous){
   const distance=key=>(previous&&previous[key]!==r[key]?previous[key]+' → ':'')+r[key]+' mm'
   return t('深度 ','Depth ')+distance('depth_mm')+' · '+t('夹紧量 ','Squeeze ')+distance('squeeze_mm')
 }
 const failure=key=>({
   'lost while lifting':t('抬起时掉落','Dropped during lift'),
   'moves in the hand':t('手中滑移','Slipped in the hand'),
   'no grip after closing':t('手指闭合后未抓住','Missed after closing'),
   'knocked on the way in':t('接近时碰偏','Knocked during approach')
 })[key]||t('未拿稳','Did not hold')
 const stage=r=>({
   connecting:t('正在连接 Codex','Connecting to Codex'),
   thinking:t('Codex 正在调整抓法','Codex is choosing a grip'),
   testing:t('正在仿真测试','Testing the grip in simulation'),
   stopping:t('正在停止','Stopping'),
   stopped:t('已停止','Stopped'),
   error:t('本次试做中断','Session interrupted'),
   submitting:t('正在提交成绩','Submitting results'),
   done:t('试做完成','Practice complete')
 })[r.status]
 function mount({task,rules,physics,seed,manualBusy,lookup,refresh}){
   const endpoint='/api/bench-codex', query=new URLSearchParams(location.search)
   const scope={kind:'object',task}
   const cache=new Map()
   const review=GraspReview.mount(task,()=>{if(enabled&&viewing&&job)results()})
   let enabled=false, viewing=false, job=null, auth=null, selected=0, timer=0, userSelected=false
   let revision=0, sending=false, checking=false, problem=null, measureKey=''
   const byRound=()=>job?.results?.find(r=>r.round===selected)
   const manual=$('manualMode'), codex=$('codexMode'), consent=$('cxConsent'), name=$('cxName'), budget=$('cxBudget')
   const nameOK=()=>/^[a-z0-9][a-z0-9_-]{0,31}$/i.test(name.value.trim())
   const notice=()=>t('暂时无法连接本机服务，请重试。','Could not reach the local service. Try again.')
   function address(){
     const u=new URL(location.href)
     if(enabled)u.searchParams.set('tool','codex')
     else u.searchParams.delete('tool')
     if(enabled&&viewing&&job)u.searchParams.set('job',job.id)
     else for(const key of ['job','study','trial','round'])u.searchParams.delete(key)
     history.replaceState(history.state,'',u)
   }
   function ready(){
     $('cxRun').disabled=!physics||!auth?.ready||checking||sending||!consent.checked||!nameOK()
     $('cxSetupError').textContent=!nameOK()?t('昵称以字母或数字开头，只用英文字母、数字、下划线或短横线。','Use letters or digits first, then letters, digits, _ or -.'):msg(problem,'error')||''
     $('cxSize').textContent=t('每轮比较 20 种条件，共 '+budget.value*20+' 次仿真。',budget.value*20+' simulations in total. Each round tests 20 conditions.')
   }
   function setup(){
     const n=budget.value||'1'
     budget.replaceChildren(...[1,2,3].map(k=>new Option(t(k+' 轮',k+(k===1?' round':' rounds')),k)))
     budget.value=n
     $('cxNameLabel').textContent=t('榜单昵称','Board name')
     $('cxBudgetLabel').textContent=t('试做轮数','Rounds')
     $('cxRun').textContent=sending?t('正在启动…','Starting…'):t('开始试做','Start practice')
     const initial=seed()
     $('cxSeed').replaceChildren(label('b',t('起始抓法','Starting grip')),label('div',grip(initial)),label('small',params(initial)))
     const info=$('cxConnection')
     info.classList.toggle('fail',!checking&&(!auth?.ready||!physics))
     info.textContent=!physics?t('本机需要安装 MuJoCo 才能试做。','Install MuJoCo locally to run this test.'):
       checking?t('正在检查本机 Codex…','Checking local Codex…'):
       auth?.ready?('Codex · '+auth.model):msg(auth,'reason')||t('请检查本机 Codex 是否可用。','Check that local Codex is available.')
     $('cxConsentText').textContent=t('仅授权本次试做。题目、抓取参数和仿真结果摘要会发送给本机账号使用的模型服务。','Allow this session to send the task, grip settings and simulation summaries to my signed-in model provider.')
     consent.disabled=name.disabled=budget.disabled=checking||sending||!physics||!auth?.ready
     $('cxRetry').hidden=!physics||checking||sending||(!problem&&auth?.ready)
     $('cxRetry').textContent=t('重新检查','Check again')
     ready()
   }
   async function request(data={},post=false){
     const url=post?endpoint:endpoint+'?'+new URLSearchParams({...scope,...data})
     const opts=post?{
       method:'POST',headers:{'Content-Type':'application/json',[auth.header]:auth.token},body:JSON.stringify(data)
     }:{cache:'no-store'}
     const response=await fetch(url,{...opts,signal:AbortSignal.timeout(data.check?45000:18000)})
     const out=await response.json()
     if(!response.ok||out.error)throw out
     if(out.job&&(out.job.kind!==scope.kind||out.job.task!==task||
         (data.id&&out.job.id!==data.id)))throw Error()
     return out
   }
   function bindJob(next){
     const fresh=next.id!==job?.id
     job=next
     if(fresh){
       cache.clear();measureKey=''
       selected=query.get('job')===job.id?Number(query.get('round')):0
       userSelected=!!selected&&!!byRound()
     }
     if(!userSelected||!byRound())selected=next.submission?.round||[...next.results].sort(order)[0]?.round||0
   }
   function schedule(){
     clearTimeout(timer)
     if(enabled&&viewing&&active(job)&&!problem)timer=setTimeout(()=>read({id:job.id}),1300)
   }
   async function read(data={},show=false){
     clearTimeout(timer)
     const id=++revision
     problem=null
     if(data.check){checking=true;auth=null;consent.checked=false;paint()}
     try{
       const out=await request(data)
       if(id!==revision)return
       if(out.header&&out.token)auth=data.check?out:{...auth,header:out.header,token:out.token}
       if(data.id&&!out.job)throw Error()
       if(out.job){
         const changed=JSON.stringify(out.job)!==JSON.stringify(job)
         bindJob(out.job)
         if(show||active(job))viewing=true
         if(!changed&&!data.check&&!show)return schedule()
       }
     }catch(e){
       if(id!==revision)return
       problem=e.error?e:{error:notice(),error_en:notice()}
     }
     if(id!==revision)return
     checking=false;paint();address();schedule()
   }
   async function send(action){
     if(!enabled||sending||checking||!auth?.token)return
     const chosen=byRound()
     if(action==='start'&&$('cxRun').disabled)return
     if(action==='submit'&&(review.selected||!chosen||job.submission||!['done','stopped'].includes(job.status)))return
     if(action==='stop'&&!['connecting','thinking','testing'].includes(job?.status))return
     clearTimeout(timer);++revision
     sending=true;problem=null;paint()
     const {attribute,depth_mm,squeeze_mm}=seed()
     const details=action==='start'?{...scope,consent:'one-session',name:name.value.trim(),
       model:auth.model,rounds:+budget.value,seed:{attribute,depth_mm,squeeze_mm}}:
       action==='stop'?{id:job.id}:{id:job.id,round:chosen.round}
     try{
       const out=await request({action,...details},true)
       if(!out.job)throw Error()
       bindJob(out.job);viewing=true;address()
       document.querySelectorAll('video').forEach(video=>video.pause())
       if(out.job.submission)await refresh().catch(()=>{})
     }catch(e){problem=e.error?e:{error:notice(),error_en:notice()}}
     sending=false;consent.checked=false
     paint();schedule()
   }
   function switchMode(on){
     if(sending||manualBusy())return
     enabled=on;clearTimeout(timer);++revision;checking=false;problem=null;consent.checked=false
     if(!enabled){viewing=false;paint();address();return}
     const id=new URLSearchParams(location.search).get('job')
     viewing=active(job)
     paint()
     if(id)read({id},true)
     else if(viewing)read({id:job.id},true)
     else read({check:1})
   }

   function measurements(r,g,button){
     const track=review.trackFor(r)
     const index=r.grid.indexOf(g)
     if(track){
       const item=track.trials[index]
       const peak=track.peak_mm[index]
       const outcome=item.held?t('持稳','Held'):(!item.lifted&&item.rise_mm>rules.rise_min_mm?
         t('结束时仍接触桌面','Still touching the table'):!item.lifted&&item.stage==='lost while lifting'?
           t('抬升未达标','Lift below target'):failure(item.stage))
       for(const b of $('cxGrid').querySelectorAll('button'))b.setAttribute('aria-pressed',String(b===button))
       $('cxMeasure').replaceChildren(
         label('b',outcome+' · '+t('摩擦 ','Friction ')+g.friction+' · '+t('起点 ','Start ')+g.start),
         t('最高 ','Peak ')+peak+t(' mm · 最终 ',' mm · Final ')+item.rise_mm+' mm · '+
         t('滑移 ','Slip ')+item.drift_mm+' mm · '+t('转角 ','Turn ')+item.turn_deg+'°')
       review.preview(r,index)
       return
     }
     const key=measureKey=r.run+'-'+g.friction+'-'+g.start
     for(const item of $('cxGrid').querySelectorAll('button'))item.setAttribute('aria-pressed',String(item===button))
     if(!cache.has(r.run))cache.set(r.run,lookup(r.run).then(data=>{
       if(data.result?.run!==r.run||data.object!==task)throw Error()
       return data.result.trials
     }))
     $('cxMeasure').textContent=t('读取实测结果…','Loading measurements…')
     cache.get(r.run).then(trials=>{
       if(measureKey!==key||!button.isConnected)return
       const xy=rules.starts_mm[g.start-1]
       const trial=trials.find(x=>x.pad_friction===g.friction&&x.start_mm.every((n,i)=>xy[i]===n))
       if(!trial)throw Error()
       const index=trials.indexOf(trial)
       const status=g.held?(g.clean?t('拿稳且转角达标','Held within 30°'):t('拿稳，转角过大','Held with excess rotation')):failure(trial.stage)
       $('cxMeasure').replaceChildren(
         label('b',status+' · μ '+g.friction+' · XY ('+xy.join(', ')+') mm'),
         t('抬升 ','Lift ')+trial.rise_mm+' mm · '+t('滑移 ','Drift ')+trial.drift_mm+' mm · '+
           t('速度 ','Speed ')+trial.speed_mm_s+' mm/s · '+t('转角 ','Turn ')+trial.turn_deg+'°')
       GraspPicker.replay(task,r.run,index,$('cxMeasure'))
     }).catch(()=>{
       cache.delete(r.run)
       if(measureKey===key&&button.isConnected)$('cxMeasure').textContent=t('未找到该次测量，请点格子重试。','Measurement unavailable. Select the cell to retry.')
     })
   }
   function breakdown(r){
     const panel=$('cxBreakdown')
     panel.replaceChildren()
     if(!r)return
     const grid=el('div',{id:'cxGrid',role:'group','aria-label':t('各条件测量','Measurements by condition')})
     grid.append(label('span',t('摩擦','Friction')),...rules.starts_mm.map((_,i)=>label('span',t('起点 ','Start ')+(i+1))))
     for(const mu of rules.frictions){
       grid.append(label('span',mu))
       for(let i=1;i<=rules.starts_mm.length;i++){
         const g=r.grid.find(x=>x.friction===mu&&x.start===i)
         if(!g){grid.append(label('span','–'));continue}
         const state=g.clean?t('拿稳且转角达标','Held within 30°'):g.held?t('拿稳，转角过大','Held with excess rotation'):t('未拿稳','Failed')
         const caption=state+' · μ '+mu+' · XY ('+rules.starts_mm[i-1].join(', ')+') mm'
         const button=el('button',{type:'button',class:g.clean?'clean':g.held?'held':'miss',
           title:caption,'aria-label':caption,'aria-pressed':'false',text:g.clean?'✓':g.held?'~':'×',
           onclick:()=>measurements(r,g,button)})
         grid.append(button)
       }
     }
     const miss=Object.entries(r.outcomes||{}).filter(([key])=>key!=='held').sort((a,b)=>b[1]-a[1])[0]
     const summary=miss?t(miss[1]+' 次'+failure(miss[0])+'。',failure(miss[0])+' × '+miss[1]+'. '):''
     panel.append(
       el('div',{class:'oc-score'+(r.held?'':' no-holds')},[
         label('b',(r.study?review.title(review.selected):t('第 '+r.round+' 轮','Round '+r.round))+' · '+t('持稳 ','Held ')+r.held+' / '+r.trials),
         label('span',t('其中 '+r.clean+' 次转角 ≤ 30°',r.clean+' within 30°'))
       ]),grid,
       el('div',{id:'cxLegend'},[label('span',t('✓ 持稳且转角 ≤30°','✓ Held within 30°')),
         label('span',t('~ 持稳但转角 >30°','~ Held, turn >30°')),label('span',t('× 未拿稳','× Missed'))]),
       el('div',{id:'cxMeasure',text:summary+t('点任意一格，查看该次测量。','Select a cell to inspect its measurements.')})
     )
     const ix=review.defaultIndex(r)
     if(ix>=0)measurements(r,r.grid[ix],grid.querySelectorAll('button')[ix])
   }
   function results(){
     review.sync(job)
     review.showSide()
     const r=review.current(byRound()),done=job.results.length,first=job.results[0]
     $('cxStage').textContent=stage(job)
     const stop=$('cxStop')
     stop.textContent=t('停止','Stop');stop.hidden=!['connecting','thinking','testing'].includes(job.status)
     stop.disabled=sending||!auth?.token
     const best=[...job.results].sort(order)[0]
     const status=$('cxStatus')
     status.replaceChildren()
     const process=$('cxProcess')
     process.replaceChildren()
     if(active(job)){
       status.textContent=job.status==='submitting'?t('正在更新本机榜','Updating the local board'):
         t('第 '+job.round+' / '+job.rounds+' 轮 · 已完成 '+done*20+' 次仿真',
           'Round '+job.round+' / '+job.rounds+' · '+done*20+' simulations completed')
       status.append(el('progress',{max:job.rounds,value:done,'aria-label':t('已完成轮数','Completed rounds')}))
       const phase=['connecting','thinking','testing'].indexOf(job.status)
       if(phase>=0&&!done){
         const lines=[t('连接本机 Codex','Connect to local Codex'),t('选择手指、方向和闭合量','Choose fingers, approach and squeeze'),
           t('用 MuJoCo 测试 4 档摩擦和 5 个起点','Test 4 friction levels and 5 starting points in MuJoCo')]
         process.replaceChildren(...lines.map((text,i)=>el('span',{class:i<phase?'ok':i===phase?'now':'',text})))
       }
     }else if(best&&!best.held){
       status.textContent=t('标准抓法 · '+done+' 轮共 '+done*20+' 次，均未持稳。','Standard grips · No holds in '+done*20+' trials over '+done+' rounds.')
     }else if(best&&done>1){
       const gain=best.held-first.held
       status.textContent=t('最佳成绩 '+best.held+' / 20'+(gain?'，比第一轮多拿稳 '+gain+' 次。':'，第一轮已达到。'),
         'Best '+best.held+' / 20'+(gain?' · '+gain+' more holds than round 1.':' · first achieved in round 1.'))
     }
     $('cxRounds').replaceChildren(...job.results.map((x,i)=>el('button',{
       type:'button',class:'oc-round'+(x.held?'':' no-holds'),'aria-pressed':String(x===r),disabled:sending||null,
       onclick:()=>{review.clear();selected=x.round;userSelected=true;results();$('cxRounds').querySelector('[aria-pressed=true]')?.focus({preventScroll:true})}
     },[el('span',{},[t('第 '+x.round+' 轮','Round '+x.round)+' · '+grip(x),label('small',params(x,job.results[i-1]||job.seed))]),label('b',x.held+' / '+x.trials)])))
     breakdown(r)
     const action=$('cxAction')
     action.replaceChildren()
     if(r?.study){
       action.append(label('small',t('自选夹取位置 · 仅用于对比，不能提交标准榜。','Custom grip position · Outside the standard leaderboard.')))
     }else if(job.submission?.status==='complete'){
       const s=job.submission, original=job.results.find(x=>x.round===s.round)
       const duplicate=s.added===false||(original&&s.run!==original.run)
       if(s.entries===1&&!duplicate){
         action.append(label('b',t('本机榜共 1 条记录 · 已提交第 '+s.round+' 轮持稳 '+s.score+' / 20',
           'Only local entry · Round '+s.round+' held '+s.score+' / 20')))
       }else action.append(el('b',{class:'ok',text:duplicate?
         t('第 '+s.round+' 轮的抓法已在榜上，排名第 '+s.rank+'。','Round '+s.round+' already on the board at rank '+s.rank+'.'):
         t('第 '+s.round+' 轮已上榜，本机排名第 '+s.rank+'。','Round '+s.round+' entered at local rank '+s.rank+'.')}))
     }else if(r&&!job.submission&&['done','stopped'].includes(job.status)){
       action.append(el('button',{id:'cxSubmit',class:'btn btn-primary btn-lg',type:'button',
         text:sending?t('正在提交…','Submitting…'):t('提交第 '+r.round+' 轮到本机榜','Enter round '+r.round+' on the local board'),
         disabled:sending||!auth?.token,onclick:()=>{
           const confirm=el('button',{type:'button',id:'cxConfirm',class:'btn btn-primary',
             text:t('确认提交本机榜','Confirm local entry'),onclick:()=>send('submit')})
           action.replaceChildren(label('b',t('第 '+r.round+' 轮','Round '+r.round)+' · '+r.held+' / '+r.trials),
             el('div',{class:'pair'},[confirm,el('button',{type:'button',text:t('取消','Cancel'),onclick:results})]))
           confirm.focus({preventScroll:true})
         }}),
         label('small',t('本次只可提交一轮，按拿稳次数排名。','Choose one round per session. Ranked by holds.')))
     }
     $('cxJobError').textContent=msg(problem,'error')||msg(job,'error')||''
     if(problem)action.append(el('button',{type:'button',text:t('重新获取进度','Reload progress'),onclick:()=>read({id:job.id},true)}))
   }
   function paint(){
     const opened=!!(enabled&&viewing&&job)
     document.body.toggleAttribute('data-object-codex',enabled)
     document.body.toggleAttribute('data-object-job',opened)
     $('graspModes').setAttribute('aria-label',t('谁来选择抓法','Who chooses the grip'))
     manual.setAttribute('aria-pressed',String(!enabled))
     codex.setAttribute('aria-pressed',String(enabled))
     manual.textContent=t('本机试抓','Local test')
     codex.textContent=active(job)&&!enabled?t('查看 Codex 进度','View Codex progress'):t('用我的 Codex 试做','Try with my Codex')
     manual.disabled=sending
     $('codexSetup').hidden=!enabled
     $('cxPanel').hidden=!opened
     if(!opened)review.hide()
     if(!enabled)return
     $('cxOptions').hidden=opened
     $('cxRetry').hidden=opened
     $('cxSetupError').hidden=opened
     $('cxHistory').hidden=!job||active(job)
     $('cxHistory').disabled=sending||checking
     $('cxHistory').textContent=opened?t('再试一次','Try again'):t('查看上次试做','View previous session')
     $('cxSession').hidden=!opened
     if(opened){
       document.querySelectorAll('video').forEach(video=>video.pause())
       const initial=job.seed||seed()
       $('cxSession').replaceChildren(label('b',job.name),label('span',' · '+job.model),
         label('small',t('起始抓法','Starting grip')+' · '+grip(initial)),label('small',params(initial)))
       results()
     }
     else setup()
   }
   $('graspModes').hidden=false
   manual.onclick=()=>switchMode(false)
   codex.onclick=()=>{if(!enabled)switchMode(true)}
   $('cxRetry').onclick=()=>read({check:1})
   $('cxHistory').onclick=()=>{
     if(viewing){review.clear();viewing=false;address();read({check:1})}
     else if(job)read({id:job.id},true)
   }
   $('cxRun').onclick=()=>send('start')
   $('cxStop').onclick=()=>send('stop')
   consent.onchange=budget.onchange=name.oninput=ready
   addEventListener('studio-language',paint)
   addEventListener('pagehide',()=>clearTimeout(timer))
   addEventListener('pageshow',()=>{if(enabled&&viewing&&active(job))schedule()})
   paint()
   if(query.get('tool')==='codex')switchMode(true)
 }
 return {mount}
})()
