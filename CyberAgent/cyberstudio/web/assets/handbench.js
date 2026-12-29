'use strict'
StudioLocale.register({zhToEn:{
 '本机尚未载入示范':'Local demonstrations unavailable',
 '本页仅展示任务说明':'Demonstrations require the local app',
 '可先查看五项任务的目标与验收条件。视频、曲线和下载需要本地数据集。':'Explore the five goals and success criteria now. Videos, signals and downloads require a local dataset.',
 '查看任务规则 →':'View task rules →',
 '重新检查':'Check again',
 '如何载入数据':'Load the dataset',
 '从上方数据源获取示范文件。安装 NumPy、PyArrow 和 FFmpeg，在仓库根目录运行以下命令。':'Get the demonstration files from the dataset above. Install NumPy, PyArrow and FFmpeg, then run these commands from the repository root.',
 '在同一终端启动 CyberStudio，再打开此页。生成工具只读取本地文件。':'Start CyberStudio in the same terminal and reopen this page. The preparation tool works offline.'
}})
const $=k=>document.getElementById(k),bg='/assets/hand-bench/',clip=$('clip'),fmt=(x,n=2)=>Number(x).toFixed(n),col=['#69edac','#f5bf7e','#c2a8fa']
const tasks={
 A1:['站姿点三烛','每根蜡烛只点一次，按 3 → 2 → 1 的顺序。引火熄灭后各自燃烧至少 2 秒。放回误差小于 14 mm 和 12°。',['枪身接触力（左手，N）','扳机接触力（左手，N）','扳机行程（mm）'],v=>[['点燃次序',v.ignited_order.join(' → ')],['独立燃烧',fmt(v.self_sustained_s)+' s'],['放回位置偏差',fmt(v.end_mm)+' mm'],['放回角度偏差',fmt(v.end_deg)+'°']],v=>[[9.6,'抓稳'],[13.4,'换握'],[18.1,'扣压'],[v.release_s,'松手']]],
 A2:['拉椅放稳','双手托住扶手，拉出 310–395 mm。落点距目标小于 30 mm，倾角小于 6°，落地冲击低于 200 N。',['左手扶椅力（N）','右手扶椅力（N）','椅子平移（mm）'],v=>[['椅子移动距离',fmt(v.travel_mm)+' mm'],['距目标位置',fmt(v.target_mm)+' mm'],['椅子最大倾角',fmt(v.tilt_max_deg)+'°']]],
 A3:['搬盒开盖','整摞盒子抬高超过 200 mm，取下红盒后坐下。移开胶枪并开盖，盒盖和盒身中心相距超过 90 mm，餐盘位移小于 3 mm。',['红盒接触力（左手，N）','红盒接触力（右手，N）','盒盖与盒体原点距离（mm）'],v=>[['连续离地时长',fmt(v.continuous_airborne_s)+' s'],['间隙记录',fmt(v.gap_mm)+' mm'],['餐盘位移',fmt(v.plate_mm)+' mm']]],
 A4:['换手倒酒','B 杯目标约 150.43 mL，A 杯约 91.63 mL。每杯允许偏差 ±10%，合计洒出不超过 5 mL。',['瓶中剩余（mL）','A 杯液量（mL）','B 杯液量（mL）'],v=>[['B 杯',fmt(v.final_AB_ml[1])+' mL'],['A 杯',fmt(v.final_AB_ml[0])+' mL'],['洒出',fmt(v.spill_ml)+' mL']]],
 A5:['坐姿点蜡烛','左手继续握枪，扳机回到 0.5 mm 以下。引火熄灭、枪口距离灯芯至少 50 mm 后，蜡烛须再燃烧至少 2 秒。',['枪身接触力（左手，N）','扳机接触力（左手，N）','扳机行程（mm）'],v=>[['点燃时刻',fmt(v.ignition_s)+' s'],['松开后的扳机行程',fmt(v.end_trigger_mm,3)+' mm'],['最终枪口与灯芯间距',fmt(v.final_gap_mm)+' mm'],['独立燃烧',fmt(v.post_s)+' s']],v=>[[v.first_contact_s,'接触'],[v.lift_s,'抬升'],[v.ignition_s,'点燃'],[v.release_clear_s,'撤离']]]
}
function centerActiveMenu(){
for(const menu of document.querySelectorAll('header.top .stages,.viewbar .views')){
 const active=menu.querySelector('a.on,a[aria-current]')
 if(active)menu.scrollLeft+=active.getBoundingClientRect().left-menu.getBoundingClientRect().left-(menu.clientWidth-active.offsetWidth)/2
}
}
centerActiveMenu()
addEventListener('resize',centerActiveMenu)
let catalog,curve,selected,videoRow,token=0,current=-1,key,playingSample=false
StudioLocale.register({enRules:[[/^参加 (A[1-5]) 挑战与查看榜单 →$/, 'Enter $1 and view leaderboard →']],zhToEn:{
 '数据集与评测包 ↗':'Dataset & evaluator ↗',
 '每根蜡烛只点一次，按 3 → 2 → 1 的顺序。引火熄灭后各自燃烧至少 2 秒。放回误差小于 14 mm 和 12°。':'Light each candle once in order 3 → 2 → 1. Each must burn independently for at least 2 s. Return errors must be below 14 mm and 12°.',
 '双手托住扶手，拉出 310–395 mm。落点距目标小于 30 mm，倾角小于 6°，落地冲击低于 200 N。':'Lift by both armrests and move 310–395 mm. Land less than 30 mm from the target, with tilt below 6° and landing force below 200 N.',
 '整摞盒子抬高超过 200 mm，取下红盒后坐下。移开胶枪并开盖，盒盖和盒身中心相距超过 90 mm，餐盘位移小于 3 mm。':'Lift the stack over 200 mm, take the red box, sit down and move the glue gun. Separate the lid and box centres by over 90 mm and keep plate drift under 3 mm.',

 '复制当前时刻链接':'Copy link to this moment','当前时刻链接':'Link to this moment',
 '链接已复制':'Link copied','请手动复制':'Copy the selected link'
}})
const preview=k=>catalog.rows.find(x=>x.id===catalog.previews.find(p=>p.task_id===k)?.episode_id)
const originalRows=k=>catalog.rows.filter(row=>row.t===k)
function layoutsFor(k){
 const rows=originalRows(k),video=preview(k)
 return video?[video,...rows.filter(row=>row.id!==video.id)]:rows
}
const url=(r,t=null)=>{
 const index=layoutsFor(r.t).findIndex(e=>e.id===r.id)
 const q=new URLSearchParams({task:r.t,layout:String(index+1).padStart(2,'0'),order:'video'})
 if(t!==null)q.set('t',fmt(t,3))
 return '/mimic/bench?'+q
}
// Links saved before video-first ordering used unpadded catalogue numbers.
function linkedRow(params,k){
 if(!Object.hasOwn(tasks,k))return null
 if(!params.has('layout'))return preview(k)
 const n=params.get('layout')
 const ordered=params.get('order')==='video'||/^0[1-9]$/.test(n)
 return (ordered?layoutsFor(k):originalRows(k))[Number(n)-1]
}
function saveTime(){
 if(!curve||!selected)return
 const t=playingSample && clip.readyState ? clip.currentTime : curve[0][current]
 if(Number.isFinite(t))history.replaceState(history.state,'',url(selected,t))
}
function link(r,t=null){
 saveTime()
 history.pushState(null,'',url(r,t))
 show().catch(loadError)
}
function at(i){
 if(!curve)return
 i=Math.max(0,Math.min(curve[0].length-1,Math.floor(i)));if(current===i)return;current=i
 $('time').textContent=fmt(curve[0][i],1)+' s　/　'+fmt(selected.duration,1)+' s';$('track').value=i
 curve.slice(1).forEach((s,j)=>{
  $('n'+j).textContent=s[i]==null?'—':fmt(Math.abs(s[i])<.005?0:s[i])
  const cv=$('c'+j),g=cv.getContext('2d'),w=cv.width,h=cv.height,max=Math.max(.01,...s),min=Math.min(0,...s),x=i=>2+(w-4)*i/(s.length-1)
  g.clearRect(0,0,w,h);g.strokeStyle='#ffffff22';g.beginPath();g.moveTo(0,h-5);g.lineTo(w,h-5);g.stroke()
  g.strokeStyle=col[j];g.lineWidth=3;g.beginPath();s.forEach((y,j)=>{if(y!=null)g.lineTo(x(j),h-5-(h-10)*(y-min)/(max-min))});g.stroke()
  g.strokeStyle='#ffffff';g.lineWidth=2;g.beginPath();g.moveTo(x(i),0);g.lineTo(x(i),h);g.stroke()
 })
}
function jump(t){
 if(!curve)return
 if(playingSample){clip.pause();clip.currentTime=t}
 at(Math.floor(t*10+1e-6));history.replaceState(history.state,'',url(selected,t))
}
function sync(){if(playingSample&&curve&&clip.readyState)at(Math.floor(clip.currentTime*10+1e-6));requestAnimationFrame(sync)}
async function show(){
 delete document.body.dataset.ready
 const serial=++token;clip.pause();clip.onloadedmetadata=null;current=-1;curve=null;playingSample=false
 const p=new URLSearchParams(location.search),task=(p.get('task')||'A1').toUpperCase()
 const target=linkedRow(p,task)
 $('copy').disabled=true
 $('copy-status').textContent=''
 $('copy-address').hidden=true
 $('copy-address').value=''
 const id=p.get('episode')||target?.id
 $('track').disabled=true
 $('technical').open=false
 $('time').textContent=''
 document.querySelector('.sample').hidden=false
 const r=catalog.rows.find(x=>x.id===id)
 $('status').textContent=''
 if(!r){selected=null;document.querySelector('.sample').hidden=true;$('tasks').replaceChildren();$('status').innerHTML='没有找到这条示范。<a href="/mimic/bench">返回任务列表</a>';clip.hidden=true;$('signals').hidden=true;document.querySelector('aside').hidden=true;$('marks').replaceChildren();$('offline').hidden=true;return}
 selected=r;key=r.t;videoRow=preview(key)
 const [name,test,labels,out,marks]=tasks[key],has=videoRow.id===id
 const def=catalog.previews.find(o=>o.task_id===key)
 const t=p.has('t')&&Number.isFinite(+p.get('t'))?Math.max(0,Math.min(+p.get('t'),r.duration)):has?(key==='A1'?13.4:def.cover_time_s):0
 $('signals').hidden=false
 $('signals').open=!has
 document.querySelector('aside').hidden=false
 $('challenge').href='/challenges?task='+key+'#mimic'
 $('challenge').textContent='参加 '+key+' 挑战与查看榜单 →'
 document.title=key+' '+name+' · CyberHand-Bench'
 document.body.dataset.task=key
 document.body.dataset.episode=r.id
 $('tasks').innerHTML=Object.entries(tasks).map(([k,v])=>'<a '+(key===k?'aria-current="page"':'')+' href="'+url(preview(k))+'" data-k="'+k+'"><img alt="" src="'+bg+k+'.jpg"><div><small class="num">'+k+'</small><b>'+v[0]+'</b></div></a>').join('')
 const focusTab=$('tasks').querySelector('[aria-current]')
 if(focusTab)$('tasks').scrollLeft=focusTab.offsetLeft-$('tasks').offsetLeft-($('tasks').clientWidth-focusTab.offsetWidth)/2
 $('tasks').querySelectorAll('a').forEach(a=>a.onclick=e=>{if(e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;e.preventDefault();link(preview(a.dataset.k))})
 $('id').textContent=key+' · '+(has?'视频示范':'轨迹示范')
 $('shape').textContent=fmt(r.duration,1)+' 秒'
 $('title').textContent=name;$('instruction').textContent=r.instruction;$('check').textContent=test
 const layouts=layoutsFor(key)
 if(p.has('layout')&&!p.has('order')&&!p.has('episode')){
   history.replaceState(history.state,'',url(r,p.has('t')?t:null))
 }
 $('select').replaceChildren(...layouts.map((e,i)=>{
  const label='布局 '+String(i+1).padStart(2,'0')+' / '+layouts.length+(e.id===videoRow.id?' · 有视频':'')
  return new Option(label,e.id,false,e.id===id)
 }))
 $('select').title='切换起始布局，查看同一任务的其他示范'
 $('results').replaceChildren(...out(r.result).map(([k,v])=>{const d=document.createElement('div');d.className='stat';d.textContent=k;const n=document.createElement('b');n.textContent=v;d.append(n);return d}))
 $('download').href='/bench-files/'+r.file;$('schema').href='/bench-files/schema/'+key+'.json'
 $('params').textContent=JSON.stringify({condition:r.layout,outcome:r.result,method:r.method,command_sha256:r.sha},null,2)
 $('source-id').textContent=r.id
 $('source-version').textContent='MuJoCo '+r.mujoco
 $('source-rate').textContent=r.rate.toLocaleString('en-US')+' Hz'
 $('source-count').textContent=r.cmds.toLocaleString('en-US')
 $('source-data').open=false
 document.body.classList.toggle('dataOnly',!has);clip.hidden=!has;$('offline').hidden=has
 if(has){clip.poster=bg+key+'.jpg';clip.onloadedmetadata=()=>{if(serial===token){clip.currentTime=t;at(t*10+1e-6)}};clip.src='/bench-files/'+def.filename}
 else{clip.removeAttribute('src');clip.load()}
 $('definition').textContent=key==='A4'?'每 0.1 秒显示一次体积估计，来自仿真模型。':'每 0.1 秒记录一次状态。接触力取该状态之前最近一次的仿真法向力之和，首帧无读数。'
 $('values').innerHTML=labels.map((s,j)=>'<div><small>'+s+'</small><b id="n'+j+'" style="color:'+col[j]+'">—</b><canvas width="600" height="160" id="c'+j+'"></canvas></div>').join('')
 $('marks').replaceChildren()
 const res=await fetch(bg+r.id+'.json');if(serial!==token)return
 if(!res.ok){$('status').textContent='该轨迹的曲线尚未载入。';return}
 const values=await res.json();if(serial!==token)return;curve=values;playingSample=has&&!clip.error
 $('copy').disabled=false
 $('track').max=curve[0].length-1; $('track').disabled=false
 $('values').querySelectorAll('canvas').forEach(c=>c.onclick=e=>jump(Math.round(e.offsetX/c.clientWidth*(curve[0].length-1))/10))
 if(has&&marks)for(const [t0,l] of marks(r.result)){const b=document.createElement('button');b.textContent=fmt(t0,2)+' s　'+l;b.onclick=()=>jump(t0);$('marks').append(b)}
 at(t*10+1e-6)
 document.body.dataset.ready='handbench'
}
$('select').onchange=e=>link(catalog.rows.find(x=>x.id===e.target.value))
$('toVideo').onclick=()=>link(videoRow)
$('track').oninput=e=>jump(e.target.value/10)
$('copy').onclick=async()=>{
 if(!selected||!curve)return
 const serial=token
 const t=playingSample&&clip.readyState?clip.currentTime:curve[0][current]
 const address=location.origin+url(selected,Number.isFinite(t)?t:null)
 $('copy-address').hidden=true
 try{
  await navigator.clipboard.writeText(address)
  if(serial===token)$('copy-status').textContent='链接已复制'
 }catch{
  if(serial!==token)return
  $('copy-status').textContent='请手动复制'
  const field=$('copy-address')
  field.value=address;field.hidden=false;field.select()
 }
}
function loadError(){
 $('status').textContent='暂时无法读取示范，请刷新重试。'
}
document.addEventListener('click',e=>{if(e.target.closest('a[href]')&&!e.target.closest('#tasks'))saveTime()},true)
clip.addEventListener('pause',()=>{if(playingSample&&!clip.seeking)saveTime()})
clip.addEventListener('seeked',()=>{if(playingSample&&clip.paused)saveTime()})
clip.addEventListener('error',()=>{
 if(clip.getAttribute('src')){
  $('status').textContent='视频暂时无法载入，可拖动曲线查看轨迹。'
  $('signals').open=true
  playingSample=false
 }
})
window.onpopstate=()=>{if(catalog)show().catch(loadError)}
const staticSite=!!document.documentElement.dataset.static
function unavailable(){
 catalog=null
 $('download-index').hidden=true
 document.querySelector('.layout').hidden=true
 $('setup').hidden=false
 $('retry').hidden=staticSite
 if(staticSite)$('setup-title').textContent='本页仅展示任务说明'
 const query=new URLSearchParams(location.search)
 const task=query.get('task')||query.get('episode')?.split('_')[0]||'A1'
 const rules=k=>'/challenges?task='+k+'#mimic'
 $('setup-rules').href=rules(Object.hasOwn(tasks,task)?task:'A1')
 $('tasks').replaceChildren(...Object.entries(tasks).map(([id,[name]])=>
  Flow.el('a',{href:rules(id)},[Flow.el('small',{class:'num',text:id}),Flow.el('b',{text:name})])))
 document.body.dataset.ready='handbench'
 document.body.dataset.bench='missing'
}
async function loadCatalog(){
 if(staticSite)return unavailable()
 $('retry').disabled=true
 try{
  const status=await fetch('/bench-files/status.json',{cache:'no-store'})
  if(!status.ok||!(await status.json()).ready)return unavailable()
  const res=await fetch(bg+'tasks.json')
  if(!res.ok)return unavailable()
  const data=await res.json()
  if(!data.rows?.length||!data.previews?.length)return unavailable()
  catalog=data
  $('setup').hidden=true
  document.querySelector('.layout').hidden=false
  $('download-index').href='/bench-files/metadata/index.parquet'
  $('download-index').hidden=false
  document.body.dataset.bench='ready'
  await show()
  sync()
 }catch{unavailable()}
 finally{$('retry').disabled=false}
}
$('retry').onclick=loadCatalog
loadCatalog()
