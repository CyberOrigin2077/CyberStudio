// This page reads saved library trials only. Running a new trial is an explicit action on the test page.
const $ = id => document.getElementById(id)
const text = (id, value) => { $(id).textContent = value }
const t = (zh,en) => StudioLocale.lang === 'zh' ? zh : en
const make = (tag, content, cls) => {
  const e = document.createElement(tag)
  if (content != null) e.textContent = content
  if (cls) e.className = cls
  return e
}
const button = (label, tip) => {
  const b = make('button',label)
  b.type='button'
  if(tip){b.title=tip;b.setAttribute('aria-label',tip)}
  return b
}
const tooltip = (id,tip) => { $(id).title=tip; $(id).setAttribute('aria-label',tip) }
const attrName = key => t(...{
  pinch2:['两指捏取','Two fingers'],tripod:['三指抓取','Three fingers'],pinch5:['五指抓取','Five fingers'],
  top:['上方','Top'],side:['侧面','Side'],narrow:['窄轴','Narrow'],wide:['宽轴','Wide'],
  centre:['中心','Mid'],end:['端部','End']
}[key])
const name = o => t(o.name_zh,o.name)
const description = a => a.id.split('.').map(attrName).join(' · ')
const fmt = n => n.toLocaleString('en-US')
const pct = (n,d) => d ? (100*n/d).toFixed(1).replace(/\.0$/,'')+'%' : '–'
const reason = k => t(...({
  table:['这组抓法会让手指碰到桌面。','The hand would hit the table.'],
  inside:['手指在张开时就会与物体重叠。','The open hand would overlap the object.'],
  wide:['夹取处超过了手指可张开的宽度。','The grip is wider than the hand can open.'],
  flat:['夹取处太薄，手指无法从这个方向合拢。','The object is too thin to grip from this direction.'],
  other:['这个位置没有合适的夹取面。','There is no suitable grip at this point.']
}[k] || ['这组抓法不适用。','This grasp is unavailable.']))
const verdict = v => v.held
  ? (v.clean?t('持稳','Held'):t('持稳，转角超过 30°','Held, turn over 30°'))
  : t(...{
    'moves in the hand':['手中滑移','Slipped in hand'],
    'lost while lifting':['抬起时掉落','Lost on lift'],
    'no grip after closing':['合拢后未抓住','No grip'],
    'knocked on the way in':['靠近时碰偏','Knocked aside']
  }[v.stage])
const tone = v => v.clean?'pass':v.held?'turn':'fail'
const query=new URLSearchParams(location.search)
let data, rows, columns, focusRow, focusAttr, cell, sample=0, metric='held', mu=null, shape='all', sort='desc'
const metricName = () => metric==='held'?t('持稳','Held'):t('持稳且转角 ≤30°','Held with turn ≤30°')
const count = c => mu===null ? c.score[metric] : c.trials.filter(v=>v.pad_friction===mu && v[metric]).length
const perCell = () => data.starts_mm.length*(mu===null?data.pad_friction.length:1)
const activeCells = o => o.cells.filter(c=>shape==='all'||c.attribute.split('.')[0]===shape)
const best = o => activeCells(o).sort((a,b)=>count(b)-count(a)||b.score.clean-a.score.clean)[0]
const lookup = (o,key) => o.cells.find(c=>c.attribute===key)
const cellTitle = (o,a,c) => name(o)+' · '+description(a)+'\n'+(c
  ? metricName()+' '+count(c)+' / '+perCell()+' · '+pct(count(c),perCell())
  : reason(o.unavailable[a.id]))
const trialLabel = (v,i) => t('摩擦 ','Friction ')+v.pad_friction.toFixed(1)+' · '+t('起点 ','Start ')+(i%5+1)+' ('+v.start_mm.join(', ')+' mm)'
const parentLink = (path, params) => path+'?'+new URLSearchParams({...params,lang:StudioLocale.lang})
function remember(){
  const url=new URL(location.href)
  const values={object:focusRow.slug,attribute:focusAttr.id,trial:cell?sample+1:null,
    mu,metric:metric==='held'?null:metric,shape:shape==='all'?null:shape,order:sort==='desc'?null:sort}
  for(const [k,v] of Object.entries(values)) v==null?url.searchParams.delete(k):url.searchParams.set(k,v)
  history.replaceState(history.state,'',url)
}

function labels(){
  document.title=t('抓取矩阵','Grasp matrix')+' · CyberPhysics'
  text('title',t('抓取矩阵','Grasp matrix'))
  const n=data.totals
  text('summary',t(n.objects+' 件物体 · '+n.cells+' 种组合 · '+fmt(n.trials)+' 次仿真',
    n.objects+' objects · '+n.cells+' grasps tested · '+fmt(n.trials)+' trials'))
  text('friction-label',t('指尖摩擦','Friction'))
  text('unsuited',t('不适用','Not applicable'))
  text('retryReplay',t('重新加载','Retry'))
  text('retryDetail',t('重新加载','Retry'))
  tooltip('detailClose',t('关闭','Close'))
  tooltip('zoomIn',t('放大','Zoom in'))
  tooltip('zoomOut',t('缩小','Zoom out'))
  tooltip('resetDetail',t('恢复视角','Reset view'))
  $('rules').querySelector('span').textContent=t('判定规则','Rules')
  text('guideTitle',t('怎样读抓取矩阵','Reading the matrix'))
  tooltip('dismiss',t('关闭','Close'))
  tooltip('download',t('下载全部 '+fmt(n.trials)+' 次测试结果','Download all '+fmt(n.trials)+' trials'))
  tooltip('metric',t('统计指标','Count'))
  tooltip('shape',t('按手指数量筛选','Filter by fingers'))
  tooltip('matrix',t('各物体在不同抓法下的持稳次数','Holds by object and grasp'))
  tooltip('full',t('切换全屏','Toggle full screen'))
  tooltip('seek',t('回放进度','Replay position'))
  tooltip('friction',t('指尖摩擦系数','Fingertip friction coefficient'))
  text('try-grasp',t('用这组参数试抓 →','Try these settings →'))
  text('best',t('查看可用抓法','Show an available grasp'))
  text('library',t('物体库 →','Objects →'))
  text('clipKind',t('仿真回放','Simulation replay'))
  $('metric').replaceChildren(new Option(t('持稳次数','Holds'),'held'),new Option(t('持稳且转角 ≤30°','Held with turn ≤30°'),'clean'))
  $('metric').value=metric
  $('shape').replaceChildren(new Option(t('全部抓法','All grips'),'all'),
    ...['pinch2','tripod','pinch5'].map(key=>new Option(attrName(key),key)))
  $('shape').value=shape
  $('friction').replaceChildren(...[null,...data.pad_friction].map(value=>{
    const b=button(value==null?t('全部','All'):value.toFixed(1))
    b.classList.toggle('on',mu===value)
    b.setAttribute('aria-pressed',String(mu===value))
    b.onclick=()=>{if(mu!==value){mu=value;filterChanged()}}
    return b
  }))
  const hit=data.totals.held, all=data.totals.trials
  const sections=[
    [t('每格代表一种抓法','One cell per grasp'),t(
      '每件物体分别测试手指数量、接近方向、夹取轴和抓取位置的组合。每格在 4 档摩擦下各试 5 个起点。灰色横线表示抓法不适用，0 表示试过但没有通过。',
      'Each grip combines a finger count, approach, axis and contact region. Each cell covers 5 starts at each of 4 friction settings. A dash means unavailable. Zero means no trial passed.')],
    [t('怎样算持稳','What counts as a hold'),t(
      '物体抬起至少 96 毫米且离开桌面，保持 1 秒。期间相对手的滑移小于 10 毫米，末段相对速度低于 20 毫米/秒。✓ 表示持稳且转角不超过 30°，↻ 表示持稳但转角超过 30°，× 表示未持稳。! 表示位移超出 1 米，需复核轨迹，仍计入统计。',
      'Lift at least 96 mm clear of the table and hold for 1 s. Drift relative to the hand must stay below 10 mm and final relative speed below 20 mm/s. ✓ Held within 30°. ↻ Held with more rotation. × Failed. ! Moved over 1 m. These trials are included in the counts and flagged for review.')],
    [t('转角和排名','Rotation and ranking'),t(
      '转角比较物体在试验开始和结束时的朝向。30° 是本任务区分姿态变化大小的附加标准。本机榜只按持稳次数排名，同分并列。',
      'Turn compares the final orientation with the starting orientation. The 30° cutoff is an additional check for this task. Local rankings use total holds only. Ties share a rank.')],
    [t('参数与起点','Settings and starts'),t(
      '使用 Wuji Hand 2.2 左手。夹紧量为 12 毫米，夹取深度按 25、15、35 毫米的顺序选首个可用值。起点为相对原位的水平偏移，单位为毫米。',
      'Wuji Hand 2.2 left hand, 12 mm squeeze. The first feasible depth is used in the order 25, 15, 35 mm. Starting offsets are in millimetres from the original position.')+' '+data.starts_mm.map((p,i)=>(i+1)+' ('+p.join(', ')+')').join(' · ')],
    [t('仿真结果','Simulation results'),t(
      '全部组合共持稳 '+fmt(hit)+' / '+fmt(all)+' 次。每行按可用抓法的实际试验次数计算。数据来自 MuJoCo '+data.engine.mujoco+'，在其他设备上复测可能有差异。',
      fmt(hit)+' holds in '+fmt(all)+' trials. Row rates count only tested grasps. MuJoCo '+data.engine.mujoco+' results can vary across devices.')]
  ]
  $('how').replaceChildren(...sections.flatMap(([head,copy])=>[make('h3',head),make('p',copy)]))
}

function table(){
  const size=perCell()
  columns=data.attributes.filter(a=>shape==='all'||a.shape===shape)
  const rates=new Map(data.objects.map(o=>{
    const cells=activeCells(o), n=cells.reduce((s,c)=>s+count(c),0)
    return [o,{n,d:cells.length*size,value:cells.length?n/(cells.length*size):-1}]
  }))
  rows=data.objects.slice()
  if(sort!=='original')rows.sort((a,b)=>{
    const A=rates.get(a),B=rates.get(b)
    return (Number(!A.d)-Number(!B.d))||((sort==='desc'?1:-1)*(B.value-A.value))
  })
  const total=[...rates.values()].reduce(([n,d],r)=>[n+r.n,d+r.d],[0,0])
  text('rate',t('合计 ','Total ')+fmt(total[0])+' / '+fmt(total[1])+' · '+pct(...total))
  text('max',size)
  text('unit',t('每格 '+size+' 次','Per '+size+' trials'))
  const grid=$('matrix'),head=make('thead'),body=make('tbody')
  grid.style.setProperty('--columns',columns.length)
  const rr=[0,1,2,3].map(()=>make('tr'))
  const first=make('th',null,'rowLabel'), last=make('th',null,'rateCol')
  first.rowSpan=last.rowSpan=4
  const reset=button(t('物体','Object')+(sort==='original'?' ↓':''),t('按物体库顺序排列','Restore library order'))
  const order=button(t('通过率','Rate')+(sort==='original'?' ↕':sort==='desc'?' ↓':' ↑'),t('按当前通过率排序','Sort by the current pass rate'))
  const reorder=mode=>{sort=mode;table();highlight();remember();$('scroll').scrollTop=0}
  reset.onclick=()=>reorder('original')
  order.onclick=()=>reorder(sort==='desc'?'asc':'desc')
  last.setAttribute('aria-sort',sort==='desc'?'descending':sort==='asc'?'ascending':'none')
  first.append(reset);last.append(order);rr[0].append(first)
  for(const [k,group] of ['shape','approach','axis','region'].entries()){
    const span=[8,4,2,1][k]
    columns.forEach((a,i)=>{
      if(i%span)return
      const th=make('th',attrName(a[group]),i%8===0?'family':i%4===0?'divide':'')
      th.colSpan=span; th.dataset.start=i; th.dataset.end=i+span
      th.scope=span===1?'col':'colgroup'
      rr[k].append(th)
    })
  }
  rr[0].append(last);head.append(...rr)
  for(const o of rows){
    const tr=make('tr'),th=make('th',null,'rowLabel')
    tr.dataset.object=o.slug;th.scope='row'
    const label=button(null,t('查看物体特写 · ','Inspect object · ')+name(o)),img=make('img')
    label.setAttribute('aria-haspopup','dialog')
    img.src=o.thumb;img.alt='';img.decoding='async'
    label.append(img,make('span',name(o)))
    label.onclick=()=>openDetail(o)
    th.append(label);tr.append(th)
    columns.forEach((a,i)=>{
      const c=lookup(o,a.id),n=c?count(c):null
      const td=make('td',null,i%8===0?'family':i%4===0?'divide':'')
      const b=button(c?String(n):'–',cellTitle(o,a,c))
      b.tabIndex=-1;b.className='score'+(!c?' none':n===0?' zero':'')
      b.dataset.grasp=a.id
      if(n){
        const f=n/size
        b.style.setProperty('--tone','hsl(148 72% '+(14+f*34)+'%)')
        b.style.setProperty('--fg',f>.56?'#04150b':'#eefff5')
      }
      b.onclick=()=>select(o,a)
      td.append(b);tr.append(td)
    })
    const r=rates.get(o), rate=make('td',pct(r.n,r.d),'rateCol')
    rate.title=fmt(r.n)+' / '+fmt(r.d)
    tr.append(rate);body.append(tr)
  }
  grid.replaceChildren(head,body)
}
function highlight(){
  const i=columns.indexOf(focusAttr), active=$('matrix').tBodies[0].rows[rows.indexOf(focusRow)]
  for(const h of $('matrix').querySelectorAll('thead th[data-start]'))h.classList.toggle('highlight',i>=+h.dataset.start&&i<+h.dataset.end)
  $('matrix').querySelector('tr.selected')?.classList.remove('selected')
  active.classList.add('selected')
  const was=$('matrix').querySelector('button.score[aria-pressed=true]')
  if(was){was.removeAttribute('aria-pressed');was.tabIndex=-1}
  const b=active.cells[i+1].firstChild
  b.tabIndex=0;b.setAttribute('aria-pressed','true')
  return b
}
function reveal(b){
  const host=$('scroll'),outer=host.getBoundingClientRect(),pos=b.getBoundingClientRect()
  const top=outer.top+$('matrix').tHead.offsetHeight, bottom=outer.top+host.clientHeight
  const left=outer.left+$('matrix').querySelector('.rowLabel').offsetWidth, right=outer.left+host.clientWidth-$('matrix').querySelector('.rateCol').offsetWidth
  if(pos.top<top)host.scrollTop+=pos.top-top-3
  if(pos.bottom>bottom)host.scrollTop+=pos.bottom-bottom+3
  if(pos.left<left)host.scrollLeft+=pos.left-left-4
  if(pos.right>right)host.scrollLeft+=pos.right-right+4
}
function chooseBest(o){
  const c=best(o)
  const a=columns.find(x=>x.id===c?.attribute)||columns[0]
  select(o,a)
  reveal(highlight())
}
function filterChanged(){
  labels();table()
  if(columns.includes(focusAttr))select(focusRow,focusAttr,sample)
  else chooseBest(focusRow)
  reveal(highlight())
}
$('metric').onchange=e=>{metric=e.target.value; filterChanged()}
$('shape').onchange=e=>{shape=e.target.value; filterChanged()}
$('matrix').addEventListener('keydown',e=>{
  if(!e.target.matches('.score'))return
  const jump={ArrowDown:[1,0],ArrowUp:[-1,0],ArrowLeft:[0,-1],ArrowRight:[0,1]}[e.key]
  if(!jump)return
  e.preventDefault()
  const r=rows.indexOf(focusRow)+jump[0],j=columns.indexOf(focusAttr)+jump[1]
  if(!rows[r]||!columns[j])return
  select(rows[r],columns[j])
  const b=highlight();b.focus({preventScroll:true});reveal(b)
})


// Read only a saved session. Never request a Codex check or start a run here.
let lookupJob=null
function showCodexLink(row,id){
  const link=$('codex-run')
  link.hidden=!id
  if(!id){link.removeAttribute('href');return}
  link.textContent=t('查看 Codex 试做 →','View Codex run →')
  link.href=parentLink('/objects/challenge',{object:row.slug,tool:'codex',job:id})
}
async function recentCodex(row){
  if(document.documentElement.hasAttribute('data-static'))return
  if(lookupJob?.row===row){
    showCodexLink(row,lookupJob.id)
    return
  }
  lookupJob?.controller.abort()
  showCodexLink(row,null)
  const query = new URLSearchParams({kind:'object',task:row.slug})
  const item=lookupJob={row,controller:new AbortController(),id:null}
  try{
    const response=await fetch('/api/bench-codex?'+query,{
      cache:'no-store',credentials:'omit',signal:item.controller.signal
    })
    if(!response.ok || lookupJob!==item)return
    const {job}=await response.json()
    if(lookupJob!==item || focusRow!==row || job?.kind!=='object' || job.task!==row.slug ||
       !/^bc-[0-9a-f]{16}$/.test(job.id) || !Array.isArray(job.results) ||
       !job.results.some(r=>r?.trials>0 && typeof r.run==='string' && r.run))return
    item.id=job.id
    showCodexLink(row,item.id)
  }catch{
    if(lookupJob===item)lookupJob=null
  }
}
window.addEventListener('pageshow',e=>{
  if(e.persisted&&focusRow){lookupJob?.controller.abort();lookupJob=null;recentCodex(focusRow)}
})

function select(o,a,wanted){
  focusRow=o;focusAttr=a;cell=lookup(o,a.id)
  highlight()
  text('obj',name(o));text('grasp',description(a))
  $('library').href=parentLink('/physics/recordings',{object:o.slug})
  if(!document.documentElement.dataset.static){
    let challenge=$('arenaLink')
    if(!challenge){
      challenge=make('a')
      challenge.id='arenaLink'
      $('library').after(challenge)
    }
    challenge.textContent=t('抓取挑战 →','Grasp challenge →')
    challenge.href=parentLink('/objects/arena',{object:o.slug})
  }
  recentCodex(o)
  $('picture').src=o.thumb
  $('details').hidden=$('try-grasp').hidden=$('params').hidden=!cell
  $('reason').hidden=!!cell
  $('best').hidden=!!cell
  if(!cell){
    text('reason',reason(o.unavailable[a.id]))
    text('best',best(o)?t('查看可用抓法','Show an available grasp'):t('查看其他手型','See other grips'))
    $('best').onclick=()=>{
      if(!best(o)){shape='all'; labels();table()}
      chooseBest(o)
    }
    stopPreview(t('这个组合不适用','Grasp unavailable'))
    remember()
    return
  }
  $('try-grasp').href=parentLink('/objects/challenge',{object:o.slug,attribute:a.id,depth_mm:cell.depth_mm,squeeze_mm:cell.squeeze_mm})
  text('params',t('夹取深度 ','Depth ')+cell.depth_mm+' mm · '+t('夹紧量 ','Squeeze ')+cell.squeeze_mm+' mm')
  const trials=cell.trials
  const filtered=trials.filter(v=>mu==null||mu===v.pad_friction)
  const rate=key=>filtered.filter(v=>v[key]).length+' / '+filtered.length
  text('held',rate(metric))
  text('heldLabel',metric==='held'?t('持稳','Held'):t('持稳且转角 ≤30°','Held with turn ≤30°'))
  text('clean',rate(metric==='held'?'clean':'held'))
  text('cleanLabel',metric==='held'?t('持稳且转角 ≤30°','Held with turn ≤30°'):t('持稳','Held'))
  $('held').style.color=count(cell)?'var(--ac-hi)':'var(--red)'
  const good=filtered.find(v=>v[metric])||filtered[0]
  sample=Number.isInteger(wanted)&&filtered.includes(trials[wanted])?wanted:trials.indexOf(good)
  const small=$('trials')
  small.replaceChildren(make('span',t('摩擦','Friction')),...data.starts_mm.map(([x,y],j)=>{
    const label=make('span',t('起点 ','Start ')+(j+1))
    label.title='X '+x+' mm · Y '+y+' mm'
    return label
  }))
  trials.forEach((v,i)=>{
    const dim=mu!==null&&mu!==v.pad_friction
    if(i%5===0)small.append(make('span',v.pad_friction.toFixed(1),'mu'+(dim?' muted-row':'')))
    const flagged=cell.over_1m.includes(i)
    const result=verdict(v)+(flagged?t(' · 轨迹需复核',' · Review trajectory'):'')
    const b=button(flagged?'!':v.clean?'✓':v.held?'↻':'×',trialLabel(v,i)+' · '+result)
    b.className=tone(v)+(dim?' muted-row':'')
    b.dataset.trial=i
    b.onclick=()=>{
      if(dim){
        mu=v.pad_friction;labels();table();select(o,a,i);reveal(highlight())
      }else{sample=i;inspect()}
    }
    small.append(b)
  })
  inspect()
}
function inspect(){
  const v=cell.trials[sample]
  for(const b of $('trials').querySelectorAll('button'))b.setAttribute('aria-pressed',String(+b.dataset.trial===sample))
  text('outcome',verdict(v));$('outcome').className=tone(v)
  text('condition',t('摩擦 ','Friction ')+v.pad_friction.toFixed(1)+' · '+t('起点 ','Start ')+(sample%data.starts_mm.length+1))
  text('measurement',t('抬升 ','Lift ')+v.rise_mm+' mm · '+t('滑移 ','Slip ')+v.drift_mm+' mm · '+t('转角 ','Turn ')+v.turn_deg+'°')
  remember()
  if(cell.over_1m.includes(sample))flagExcursion()
  if(displayed?.cell===cell && displayed.index===sample){
    play(running)
  }else loadPreview(focusRow,cell,sample)
}

// Keep just one replay download in flight and one decoded row in memory.
let activeTrack, viewer, displayed, requestId=0, time=0, running=false, frame=0, startClock=0, duration=4
async function trackFor(row){
  if(activeTrack?.row===row)return activeTrack.data
  activeTrack?.controller.abort()
  const controller=new AbortController()
  const data=(async()=>{
    if (!/^matrix-[a-zA-Z0-9_-]+\.bin$/.test(row.motion)) throw Error('Invalid track name')
    const url=new URL('./attributes/'+row.motion,import.meta.url)
    const response=await fetch(url,{signal:controller.signal})
    if(!response.ok)throw Error('No track')
    if(response.headers.get('content-type')?.includes('text/html'))throw Error('Missing data')
    const raw=await response.arrayBuffer()
    const bytes=new Uint8Array(raw)
    if(bytes[0]===31&&bytes[1]===139&&typeof DecompressionStream!=='function')throw Error('gzip unsupported')
    const out=bytes[0]===31&&bytes[1]===139
      ?await new Response(new Blob([raw]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer()
      :raw
    if(out.byteLength!==row.uncompressed_bytes)throw Error('Incomplete track')
    return out
  })()
  activeTrack={row,data,controller}
  return data
}
function showTime(value){
  time=Math.min(duration,Math.max(0,value))
  $('seek').value=time
  text('clock',time.toFixed(1)+' / '+duration.toFixed(1)+' s')
  if(!viewer)return
  viewer.seek(time)
}
function flagExcursion(){
  text('measurement',t('物体离起点超过 1 米，轨迹需复核。','Object moved over 1 m from the start. Review this trajectory.'))
}
function tick(now){
  if(!running)return
  if(now-startClock-time*1000>=($('stage').dataset.render==='canvas'?75:38))showTime((now-startClock)/1000)
  if(time>=duration-.001||document.hidden){showTime(document.hidden?time:duration);play(false)}
  else frame=requestAnimationFrame(tick)
}
function play(on){
  cancelAnimationFrame(frame)
  running=on
  if(on){
    if(time>=duration-.001)showTime(0)
    startClock=performance.now()-time*1000
    frame=requestAnimationFrame(tick)
  }
  $('toggleIcon').setAttribute('d',on?'M5 4h5v16H5zM14 4h5v16h-5z':'M6 3v18l15-9z')
  tooltip('toggle',on?t('暂停','Pause'):t('播放','Play'))
}
function stopPreview(message){
  play(false)
  ++requestId
  displayed=null
  delete $('preview').dataset.ready
  $('retryReplay').hidden=true
  $('still').hidden=false
  $('stage').style.visibility='hidden'
  $('player').hidden=$('clipKind').hidden=true
  text('message',message)
}
// Share the module across both views; a failed dynamic import needs a fresh URL on retry.
let opening, moduleReady, retryModule=false, forceCanvas=false
function graphics(){
  if(!moduleReady){
    const path=new URL('./grasp-replay.js',import.meta.url)
    if(retryModule)path.searchParams.set('reload',Date.now())
    moduleReady=import(path.href).catch(e=>{retryModule=true;moduleReady=null;throw e})
  }
  return moduleReady
}
const retryDelay=()=>new Promise(resolve=>setTimeout(resolve,380))
function failureMessage(error,subject){
  if(error.message==='gzip unsupported')return t('请用支持回放的新版浏览器打开。','Open this replay in a newer browser.')
  if(!navigator.onLine)return t('连接中断，恢复后可重试。','Connection lost. Retry when connected.')
  if(error.name==='TypeError' && /fetch|import|load failed|network/i.test(error.message))
    return t('连接中断，请检查本机服务后重试。','Connection interrupted. Check the local service and retry.')
  return t(subject+'加载失败，请重试。','Could not load the '+subject+'. Retry to continue.')
}
async function loadPreview(row,record,index){
  stopPreview(t('加载回放…','Loading replay…'))
  const id=requestId
  for(let attempt=0;attempt<2;attempt++){
    try{
      if(!opening)opening=graphics().then(m=>m.createReplay($('stage'),forceCanvas))
      const [player,buffer]=await Promise.all([opening,trackFor(row)])
      if(id!==requestId)return
      viewer=player
      const n=record.trials.length*data.nq*data.frames*4
      const chunk=buffer.slice(record.offset,record.offset+n)
      await viewer.setTrial(row,record,index,chunk)
      if(id!==requestId)return
      $('still').hidden=true
      $('player').hidden=$('clipKind').hidden=false
      $('stage').style.visibility='visible'
      const reduced=matchMedia('(prefers-reduced-motion: reduce)').matches
      showTime(reduced?3:0)
      play(!reduced&&!document.hidden&&!$('closeup').open)
      displayed={cell:record,index}
      $('preview').dataset.ready='true'
      return
    }catch(err){
      if(id!==requestId)return
      activeTrack?.controller.abort()
      activeTrack=null
      if(!viewer && opening){
        // If only the track failed, keep the renderer that may still be loading.
        const pending=opening
        pending.catch(()=>{if(opening===pending)opening=null})
      }
      if(!attempt && err.message!=='gzip unsupported'){
        await retryDelay()
        if(id!==requestId)return
        continue
      }
      stopPreview(failureMessage(err,t('回放','replay')))
      $('retryReplay').hidden=false
      $('preview').dataset.ready='error'
      console.warn('Grasp replay',row.slug,err.message)
      return
    }
  }
}
$('retryReplay').onclick=()=>{if(cell)loadPreview(focusRow,cell,sample)}
$('stage').addEventListener('lost-view',()=>{
  forceCanvas=true
  viewer?.dispose()
  opening=viewer=null
  if(cell)loadPreview(focusRow,cell,sample)
})
let inspected,detailLoad, detailView, resume=false
function openDetail(row){
  inspected=row
  resume=running
  if(running)play(false)
  text('detailName',name(row))
  const top=best(row)
  text('detailBest',top&&count(top)>0?t('查看最佳抓法 →','Show best grip →'):t('查看抓取结果 →','Show grasp results →'))
  $('detailImage').src=row.thumb
  $('closeup').showModal()
  renderDetail()
}
async function renderDetail(){
  const row=inspected
  detailLoad?.abort()
  detailView=null
  const controller=detailLoad=new AbortController()
  const signal=controller.signal
  delete $('closeup').dataset.ready
  $('zoomTools').hidden=$('retryDetail').hidden=true
  $('detailStill').hidden=false
  text('detailMessage',t('正在加载模型…','Loading model…'))
  text('detailHint','')
  for(let attempt=0;attempt<2;attempt++){
    try{
      const module=await graphics()
      if(signal.aborted)return
      const obj=await module.createCloseup($('detailCanvas'),row,signal,forceCanvas)
      if(signal.aborted)return
      detailView=obj
      $('detailStill').hidden=true
      $('zoomTools').hidden=false
      text('detailHint',t('拖动旋转 · 滚轮或双指缩放','Drag to rotate · Scroll or pinch to zoom'))
      $('closeup').dataset.ready='true'
      return
    }catch(error){
      if(signal.aborted)return
      if(!attempt){
        await retryDelay()
        if(signal.aborted)return
        continue
      }
      $('retryDetail').hidden=false
      text('detailMessage',failureMessage(error,t('模型','model')))
      $('closeup').dataset.ready='error'
      console.warn('Object view',row.slug,error.message)
    }
  }
}
$('detailCanvas').addEventListener('lost-view',()=>{
  forceCanvas=true
  if($('closeup').open)renderDetail()
})
$('closeup').addEventListener('close',()=>{
  detailLoad?.abort()
  detailView=null
  if(resume && displayed && !document.hidden)play(true)
  resume=false
})
$('closeup').addEventListener('click',e=>{
  if(e.target===$('closeup'))$('closeup').close()
})
$('closeup').addEventListener('keydown',e=>{
  const d={ArrowLeft:[-.15,0],ArrowRight:[.15,0],ArrowUp:[0,.15],ArrowDown:[0,-.15]}[e.key]
  if(d){e.preventDefault();detailView?.turn(...d)}
})
$('detailBest').onclick=()=>{
  resume=false
  $('closeup').close()
  if(!best(inspected)){shape='all';labels();table()}
  chooseBest(inspected)
}
$('zoomIn').onclick=()=>detailView?.magnify(1.25)
$('zoomOut').onclick=()=>detailView?.magnify(.8)
$('resetDetail').onclick=()=>detailView?.reset()
$('retryDetail').onclick=renderDetail
window.addEventListener('online',()=>{
  if(!$('retryReplay').hidden&&cell)loadPreview(focusRow,cell,sample)
  if($('closeup').open&&!$('retryDetail').hidden)renderDetail()
})
$('toggle').onclick=()=>play(!running)
$('seek').oninput=()=>{play(false);showTime(+$('seek').value)}
$('full').onclick=async()=>{
  if(document.fullscreenElement){await document.exitFullscreen();return}
  if($('preview').classList.contains('enlarged')){$('preview').classList.remove('enlarged');return}
  try{await $('preview').requestFullscreen()}catch{$('preview').classList.add('enlarged')}
}
$('rules').onclick=()=>$('guide').showModal()
document.addEventListener('visibilitychange',()=>{if(document.hidden)play(false)})
document.addEventListener('keydown',e=>{if(e.key==='Escape')$('preview').classList.remove('enlarged')})
window.addEventListener('pagehide',e=>{
  play(false)
  if(!e.persisted){++requestId;detailLoad?.abort();activeTrack?.controller.abort();viewer?.dispose()}
})
function download(){
  const keys=['object','grasp','depth_mm','squeeze_mm','pad_friction','x_mm','y_mm','held','clean','stage','rise_mm','drift_mm','speed_mm_s','turn_deg','grip_n','over_1m']
  const lines=[keys.join(',')]
  for(const o of data.objects)for(const c of o.cells)for(const [i,v] of c.trials.entries()){
    lines.push([o.slug,c.attribute,c.depth_mm,c.squeeze_mm,v.pad_friction,...v.start_mm,+v.held,+v.clean,v.stage,v.rise_mm,v.drift_mm,v.speed_mm_s,v.turn_deg,v.grip_n,+c.over_1m.includes(i)].join(','))
  }
  $('download').href=URL.createObjectURL(new Blob([lines.join('\r\n')+'\r\n'],{type:'text/csv;charset=utf-8'}))
  $('download').hidden=false
}
window.addEventListener('studio-language',()=>{
  if(!data)return
  labels();table();select(focusRow,focusAttr,sample)
  reveal(highlight())
})
async function init(){
  text('load',t('正在加载抓取矩阵…','Loading grasp matrix…'))
  data=await Flow.json('/assets/attributes/library-grasps.json')
  if(data.schema!=='cyberstudio.library-grasps/v1'||!data.objects?.length)throw Error('Missing matrix')
  duration=(data.frames-1)*data.dt
  $('seek').max=duration
  const pick=query.get('shape')
  if(data.attributes.some(a=>a.shape===pick))shape=pick
  if(query.get('metric')==='clean')metric='clean'
  if(query.has('mu')&&data.pad_friction.includes(+query.get('mu')))mu=+query.get('mu')
  if(['asc','original'].includes(query.get('order')))sort=query.get('order')
  labels();table()
  $('load').hidden=true
  $('filters').hidden=$('cell').hidden=false
  const o=rows.find(o=>o.slug===query.get('object'))||rows.find(o=>o.slug==='bottle-cap')||rows[0]
  const a=columns.find(a=>a.id===query.get('attribute'))||columns.find(a=>a.id===best(o)?.attribute)||columns[0]
  select(o,a,Number(query.get('trial'))-1)
  download()
  document.body.dataset.cells=data.totals.cells
  document.body.dataset.ready='matrix'
  let resized=0
  new ResizeObserver(()=>{
    cancelAnimationFrame(resized)
    resized=requestAnimationFrame(()=>reveal(highlight()))
  }).observe($('scroll'))
}
init().catch(()=>{text('load',t('无法加载抓取矩阵，请刷新页面。','Could not load the matrix. Refresh the page to try again.'));$('load').hidden=false})
