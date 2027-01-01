/* Optional read-only 3D records. Practice entries and exploratory poses stay separate. */
const GraspReview=(()=>{
 const $=id=>document.getElementById(id)
 const t=(zh,en)=>StudioLocale.lang==='zh'?zh:en
 const {el}=Flow
 const say=(tag,text)=>el(tag,{text})
 const title=item=>item.kind==='bowl'?t('斜夹勺头','Diagonal bowl grip'):t('夹住勺柄','Handle grip')
 const fingers=key=>({pinch2:t('两指','2 fingers'),tripod:t('三指','3 fingers'),pinch5:t('五指','5 fingers')})[key]
 function mount(task,onStudy){
  const host=$('cxCanvas'),player=$('cxPlayer'),side=$('cxReview'),bar=$('cxSeek'),play=$('cxPlay')
  let data,request,study=null,last=null,frame=0,token=0,viewer,loading,time=0,started=0,running=false,loadKey=''
  const query=new URLSearchParams(location.search)
  let desired=query.get('study'),wanted=Number(query.get('trial'))-1
  function address(index){
    const url=new URL(location.href)
    if(study)url.searchParams.set('study',study.kind)
    else url.searchParams.delete('study')
    if(!study && last)url.searchParams.set('round',last.track.round)
    else url.searchParams.delete('round')
    if(index!=null)url.searchParams.set('trial',index+1)
    else url.searchParams.delete('trial')
    history.replaceState(history.state,'',url)
  }
  function seek(value){
    time=Math.min(4,Math.max(0,value))
    bar.value=time
    $('cxTime').textContent=time.toFixed(1)+' / 4.0 s'
    viewer?.seek(time)
  }
  function tick(now){
    if(!running)return
    if(now-started-time*1000>=40)seek((now-started)*.001)
    if(time>=3.999||document.hidden||player.hidden||!player.offsetParent){
      if(time>=3.999)seek(4)
      toggle(false)
    }else frame=requestAnimationFrame(tick)
  }
  function toggle(on){
    cancelAnimationFrame(frame);running=on
    if(on){
      if(time>=3.999)seek(0)
      started=performance.now()-time*1000
      frame=requestAnimationFrame(tick)
    }
    play.setAttribute('aria-label',play.title=on?t('暂停','Pause'):t('播放','Play'))
    $('cxPlayIcon').setAttribute('d',on?'M5 4h5v16H5zM14 4h5v16h-5z':'M6 3v18l15-9z')
  }
  play.onclick=()=>toggle(!running)
  bar.oninput=()=>{toggle(false);seek(+bar.value)}
  $('cxExpand').onclick=async()=>{
    if(document.fullscreenElement)return document.exitFullscreen()
    if(!player.classList.contains('expanded'))try{await player.requestFullscreen();return}catch{}
    player.classList.toggle('expanded')
  }
  document.addEventListener('keydown',e=>{if(e.key==='Escape')player.classList.remove('expanded')})
  document.addEventListener('visibilitychange',()=>{if(document.hidden)toggle(false)})
  window.addEventListener('pagehide',e=>{toggle(false);if(!e.persisted){token++;viewer?.dispose();request?.abort()}})
  async function replay(track,index,software=false){
    const label=track.kind?title(track):t('第 '+track.round+' 轮','Round '+track.round)
    $('cxCaption').textContent=label+' · '+t('仿真回放','Simulation')
    $('cxExpand').title=t('切换全屏','Full screen')
    $('cxExpand').setAttribute('aria-label',$('cxExpand').title)
    bar.setAttribute('aria-label',t('回放进度','Replay position'))
    player.hidden=false
    const same=last?.index===index&&last?.track===track
    last={index,track}
    address(index)
    if(same&&!software&&viewer){toggle(running);return}
    const id=++token
    delete player.dataset.ready
    toggle(false)
    const msg=$('cxMessage')
    host.style.visibility='hidden'
    msg.hidden=false;msg.textContent=t('正在加载回放…','Loading replay…')
    play.disabled=bar.disabled=true
    try{
      if(!loading)loading=import('./grasp-replay.js').then(m=>m.createReplay(host,software))
      viewer=await loading
      if(id!==token)return
      if(!track.buffer)track.buffer=Uint8Array.from(atob(track.frames),c=>c.charCodeAt(0)).buffer
      await viewer.setTrial(data.object,track,index,track.buffer)
      if(id!==token)return
      host.style.visibility='visible'
      msg.hidden=true;play.disabled=bar.disabled=false
      const pause=matchMedia('(prefers-reduced-motion: reduce)').matches
      seek(pause?3:0);toggle(!pause)
      player.dataset.ready=label
    }catch{
      if(id!==token)return
      viewer?.dispose();viewer=loading=null;last=null
      if(!software)return replay(track,index,true)
      msg.replaceChildren(el('button',{type:'button',text:t('重试回放','Retry replay'),onclick:()=>replay(track,index)}))
    }
  }
  host.addEventListener('lost-view',()=>{
    const selected=last
    if(!selected||player.hidden)return
    viewer?.dispose();viewer=loading=null;last=null
    replay(selected.track,selected.index,true)
  })
  function trackFor(row){return study||data?.rounds.find(q=>q.run===row?.run)}
  function current(row){
    if(!study)return row
    return {study:true,held:study.score.held,clean:study.score.clean,trials:study.trials.length,
     outcomes:study.score.stages,grid:study.trials.map((v,i)=>({held:v.held,clean:v.clean,friction:v.pad_friction,start:i%5+1}))}
  }
  function preview(row,index){
    const track=trackFor(row)
    if(!track){player.hidden=true;toggle(false);return false}
    replay(track,index)
    return true
  }
  function defaultIndex(row){
    const tr=trackFor(row);if(!tr)return -1
    if(wanted>=0&&wanted<tr.trials.length){const i=wanted;wanted=-1;return i}
    if(last?.track===tr)return last.index
    const holds=tr.trials.findIndex(v=>v.clean)
    if(holds>=0)return holds
    const first=tr.trials.findIndex(v=>v.held)
    if(first>=0)return first
    return tr.peak_mm.indexOf(Math.max(...tr.peak_mm))
  }
  function clear(){study=null;desired=null;wanted=-1}
  function hide(){
    player.hidden=side.hidden=true;toggle(false);++token
    last=null
  }
  function showSide(){
    side.hidden=!data?.experiments.length
    if(side.hidden)return
    side.replaceChildren(say('h3',t('自选夹取位置 · 不计榜','Custom grip positions · Unranked')),
      say('p',t('额外调整夹取位置和手腕角度，用同一组 20 个条件复测。','Adjust grip position and wrist angle, then retest under the same 20 conditions.')))
    for(const item of data.experiments){
      const a=item.params
      const b=el('button',{type:'button',class:'oc-round experiment','aria-pressed':String(study===item),
        onclick:()=>{study=item;wanted=-1;onStudy()}},
        [el('span',{},[title(item),say('small',fingers(a.grip)+' · '+t('夹距 ','Span ')+a.width_mm+' mm · '+t('夹取方向 ','Yaw ')+a.yaw_deg+'°')]),
         say('b',item.score.held+' / 20')])
      side.append(b)
    }
    const obs=data.observations
    if(study){
      const info=study.kind==='bowl'
       ?t('先用几何搜索找出可夹的位置，再由 Codex 微调。勺柄抬起后下垂，'+study.score.held+' 次持稳中有 '+study.score.clean+' 次转角达标。',
          'Codex refined a grip from a geometry search. The handle tilted down. '+study.score.clean+' of '+study.score.held+' holds stayed within 30°.')
       :t('Codex 直接对准窄勺柄。手指合拢后，勺子仍会滑出。','Codex targeted the narrow handle. It slipped out as the hand lifted.')
      side.append(say('p',info))
      const steps=el('details',{class:'fold'},[say('summary',t('查看 Codex 探索的 ','See all ')+study.attempts.length+t(' 组姿势',' poses'))])
      steps.append(say('p',t('探索阶段使用单独的起点。★ 表示选去复测的姿势，分数为持稳次数 / 探索次数。','Search uses separate starts. ★ marks the grip chosen for evaluation. Scores show holds per search trial.')))
      for(const [i,step] of study.attempts.entries()){
        const c=step.candidate
        steps.append(say('p',(study.selected===i+1?'★ ':'')+(i+1)+' · '+fingers(c.grip)+' · '+t('夹距 ','Span ')+c.width_mm+' mm · '+t('高度 ','Height ')+c.height_mm+' mm · '+c.yaw_deg+'° · '+(step.total?step.held+'/'+step.total:t('碰撞，跳过','Collision, skipped'))))
      }
      side.append(steps)
    }
    if(obs){
      side.append(say('h3',t('原来的抓法为什么失败？','Why the original grips failed')),
        say('p',t('矩阵中 '+obs.matrix_trials+' 次试抓，'+obs.non_opposed+' 次没夹住，'+obs.dropped+' 次抬升失败。最高抬起约 '+obs.peak_mm+' mm，要求至少 96 mm。',
         'Of '+obs.matrix_trials+' trials, '+obs.non_opposed+' missed the grip and '+obs.dropped+' failed on lift. Peak lift was about '+obs.peak_mm+' mm against a 96 mm target.')),
        say('p',t('夹紧时接触点集中在勺头，离重心约 '+obs.contact_offset+' mm。长柄容易往下转，勺子随之滑脱。',
         'At closure, contacts clustered on the bowl, about '+obs.contact_offset+' mm from the centre of mass. The long handle can tip down and the grip can slip.')),
        say('p',t('脚本另测了全部 '+obs.option_count+' 组预设参数，'+obs.settings_trials+' 次均未持稳。','An independent script checked all '+obs.option_count+' presets. None of the '+obs.settings_trials+' trials held.')))
    }
  }
  function sync(job){
    const key=job.id+'-'+job.results.length
    if(key===loadKey)return
    request?.abort()
    request=new AbortController()
    loadKey=key;hide();data=null;study=null
    if(!job.has_review)return
    const q=new URLSearchParams({kind:'object',task,id:job.id,review:1})
    fetch('/api/bench-codex?'+q,{cache:'no-store',signal:request.signal}).then(r=>r.json()).then(d=>{
      if(key!==loadKey||d.id!==job.id||d.object?.slug!==task)return
      data=d
      study=d.experiments.find(x=>x.kind===desired)||null
      desired=null
      onStudy()
    }).catch(()=>{if(loadKey===key)loadKey=''})
  }
  return {sync,current,defaultIndex,preview,hide,showSide,clear,trackFor,title,
    get selected(){return study}}
 }
 return {mount}
})()
