import {create} from './view.js'

const $ = id => document.getElementById(id)
const text = (id, value) => $(id).textContent = value
const show = (id, flag) => $(id).hidden = !flag
const video = $('demo')
const handName = h => h === 'cyberdex' ? 'CyberDex' : 'Wuji2'
const seconds = t => t.toFixed(2) + ' s'
const chair = 'cyberdex-02_chair'
let scenes, room, hand, view, clip, index = 0, count = 0, fps = 25, offset = 0
let revision = 0, playing = false, timer, tick, start = 0, end = 0
const notes = {
  'cyberdex-flow':'三根蜡烛依次点亮，机器人转身走到圆桌，放下点火枪。',
  'cyberdex-chain':'点火、放枪、绕桌、拉椅。两段动力学记录在 57.972 秒处切换场景。',
  'wuji2-chain':'从取枪到拉椅的连续仿真记录。期间没有重置场景。',
  'cyberdex-01_ignite':'单根点火的历史策略示例。此处播放已保存的执行结果。',
  'cyberdex-02_chair':'双手抓住扶手，拉出椅子后松手。可切换到固定机位的 3DGS 合成画面。'
}
function toast(msg) {
  text('toast', msg)
  show('toast', true)
  clearTimeout(timer)
  timer = setTimeout(()=>show('toast',false),3000)
}
function stop() {
  playing = false
  cancelAnimationFrame(tick)
  video.pause()
  text('play','▶')
  text('go','播放')
}
function button(parent, title, fn) {
  const b = document.createElement('button')
  b.textContent = title
  b.onclick = fn
  $(parent).append(b)
}
function mark(tab) {
  document.querySelectorAll('[data-tab]').forEach(b=>b.classList.toggle('sel',b.dataset.tab===tab))
}
function code(s) {
  const a = room.tasks[s.start-1].id
  return s.end===s.start ? a : a+' – '+room.tasks[s.end-1].id
}
function menu(tab) {
  revision++
  stop()
  if(tab==='skills'&&!hand)tab='robot'
  document.body.classList.add('choosing')
  show('drawer',true)
  show('hide',false)
  text('list','')
  $('drawer').scrollTop=0
  mark(tab==='reference'?'skills':tab)
  text('roomName',tab==='scene'?'待选择场景':room.id+' · '+room.title)
  text('hand',hand && tab!=='scene'?handName(hand):'待选择')
  document.querySelector('header b').textContent=tab==='scene'?'选择场景':room.id+'　'+room.title+(hand?'　/　Apollo + '+handName(hand):'')
  const add=(name,fn)=>button('list',name,fn)
  if(tab==='scene'){
    text('title','01　选择场景')
    for(const r of scenes)add(r.id+'　'+r.title+'\n'+r.tasks.length+' 段示范　·　'+r.skills.length+' 项技能',()=>nav(r.id,'','robot'))
  }else if(tab==='robot'){
    text('title','02　选择机器人')
    for(const h of room.robots)add('Apollo　/　'+handName(h),()=>nav(room.id,h,'skills'))
  }else if(tab==='skills'){
    text('title','03　选择技能')
    for(const s of room.skills)add(code(s)+'　'+s.title,()=>nav(room.id,hand,s.implementations[hand]))
    add('查看场景示范　·　'+room.tasks.length+' 段',()=>nav(room.id,hand,'reference'))
  }else{
    text('title','场景示范')
    add('‹　返回技能库',()=>nav(room.id,hand,'skills'))
    for(const t of room.tasks)add(t.id+'　'+t.title,()=>nav(room.id,hand,t.id))
  }
}
function nav(scene,h,page) {
  const hash='#'+[scene,h,page].join('/')
  if(location.hash===hash)route()
  else location.hash=hash
}
function route() {
  const [scene,h,page]=location.hash.slice(1).split('/')
  room=scenes.find(x=>x.id===scene)||scenes[0]
  hand=room.robots.includes(h)?h:''
  if(!hand)return menu(page==='robot'?'robot':'scene')
  if(['scene','robot','skills','reference'].includes(page))return menu(page)
  const task=room.tasks.find(x=>x.id===page)
  const skill=room.skills.find(x=>x.implementations[hand]===page)||room.experiments.find(x=>x.hand===hand&&x.route===page)
  if(!task&&!skill)return menu('skills')
  clip={human:!!task,id:task?'human':page,first:task||room.tasks[skill.start-1],last:task||room.tasks[skill.end-1]}
  const title=task?task.id+'　'+task.title:code(skill)+'　'+skill.title
  document.body.classList.remove('choosing')
  mark('skills')
  show('drawer',false)
  document.querySelector('header b').textContent=title
  text('hand',handName(hand))
  text('roomName',room.id+' · '+room.title)
  text('kind',task?'场景示范　/　'+room.title:'技能库　/　Apollo + '+handName(hand))
  text('item',title)
  text('desc',task?'人体、双手和物体的同步重建轨迹。':notes[page]||'查看机器人在场景中的已保存仿真动作，或切换至原始第一人称视频。')
  text('fields','')
  text('verdict','原始示范范围\n第 '+clip.first.start+' – '+(clip.last.end-1)+' 帧')
  text('back',task?'示范目录':'返回技能库')
  $('back').onclick=()=>nav(room.id,hand,task?'reference':'skills')
  if(page==='cyberdex-flow')button('fields','查看单根点火示例',()=>nav(room.id,hand,'cyberdex-01_ignite'))
  if(page==='cyberdex-01_ignite')button('fields','返回完整点火技能',()=>nav(room.id,hand,'cyberdex-flow'))
  $('views').length=3
  if(page===chair)$('views').add(new Option('3DGS 合成视频','hybrid'))
  $('views').value='space'
  load(0,false)
}
function progress(t,duration) {
  index=Math.min(count-1,Math.max(0,Math.round(t*fps)))
  $('scrub').value=index
  text('clock',seconds(Math.max(t,0))+' / '+seconds(duration))
  $('progress').value=Math.max(0,Math.min(1,t/duration))
}
function pose(i) {
  i=Math.max(0,Math.min(count-1,i))
  if(clip.id===chair)view.update(i)
  else view.pose(offset+i)
  progress(i/fps,(count-1)/fps)
}
function ready(n) {
  count=n
  $('scrub').max=count-1
  $('play').disabled=$('go').disabled=$('scrub').disabled=false
  show('loader',false)
}
async function load(fraction,resume) {
  const rev=++revision
  const choice=$('views').value
  const space=choice==='space'
  stop()
  video.onloadedmetadata=video.onerror=video.ontimeupdate=null
  video.removeAttribute('src')
  video.load()
  $('play').disabled=$('go').disabled=$('scrub').disabled=true
  show('demo',!space)
  show('three',space)
  show('tip',space)
  show('cam',space)
  show('env',clip.id===chair)
  show('loader',true)
  text('loader',space?'加载模型与轨迹…':'加载视频…')
  text('state','')
  if(space){
    try{
      if(!view)throw Error('WebGL 不可用')
      $('three').style.visibility='hidden'
      let n
      fps=25
      offset=0
      if(clip.id===chair){
        view.useBase()
        n=view.baseCount
      }else{
        const meta=await view.loadClip(clip.id)
        if(rev!==revision||!meta)return
        fps=meta.fps
        offset=clip.human?Math.max(0,clip.first.start-room.gsOffset):0
        n=clip.human?Math.min(meta.count,clip.last.end-room.gsOffset)-offset:meta.count
      }
      ready(n)
      pose(Math.round(fraction*(n-1)))
      view.cameraView()
      $('three').style.visibility='visible'
      text('source',clip.human?'人体与双手 · 重建轨迹':'MuJoCo · 仿真状态回放')
      text('state',clip.human&&clip.first.start<room.gsOffset?'重建从第 129 帧开始，第一人称视频包含完整片段。':'拖动时间轴查看动作细节')
      if(resume)play()
    }catch(e){text('loader','3D 加载失败，请切换视频视图');console.error(e)}
    return
  }
  const ego=choice==='ego'
  const media=ego?room.media:choice==='hybrid'?'hybrid':clip.human?room.gsMedia:clip.id
  const shift=ego?0:room.gsOffset
  fps=ego?room.fps:clip.human?room.gsFps:25
  start=ego||clip.human?Math.max(0,clip.first.start-shift)/fps:0
  text('source',ego?'第一人称 · 左前目':choice==='hybrid'||clip.human?'MuJoCo + 3DGS':'机器人示范视频')
  text('state',clip.human?'按原片帧号选取示范':'切换人体与机器人视角时按相对进度定位')
  video.onloadedmetadata=()=>{
    if(rev!==revision)return
    end=ego||clip.human?Math.min(video.duration,(clip.last.end-shift)/fps):video.duration
    ready(Math.ceil((end-start)*fps))
    video.currentTime=start+Math.min((end-start)*fraction,end-start-.025)
    progress(video.currentTime-start,end-start)
    if(resume)play()
  }
  video.onerror=()=>text('loader','此视频未能加载，请检查本地素材或浏览器支持。')
  video.src='./video/'+media+'.mp4'
}
function play(){
  if(playing)return stop()
  const space=$('views').value==='space'
  if(index>=count-1){
    if(space)pose(0)
    else video.currentTime=start
  }
  const initial=index,clock=performance.now()
  playing=true
  text('play','Ⅱ')
  text('go','暂停')
  const speed=parseFloat($('speed').value)
  if(!space){
    video.playbackRate=speed
    video.play().catch(()=>{if(playing)stop()})
  }
  function step(now){
    if(!playing)return
    if(space){
      const i=initial+Math.floor((now-clock)*speed*fps/1000)
      if(i!==index)pose(i)
      if(i>=count-1)return stop()
    }else{
      progress(video.currentTime-start,end-start)
      if(video.ended||video.currentTime>=end-.015){
        video.currentTime=end-.03
        return stop()
      }
    }
    tick=requestAnimationFrame(step)
  }
  tick=requestAnimationFrame(step)
}
$('play').onclick=$('go').onclick=play
$('speed').onchange=()=>{if(playing){stop();play()}}
$('scrub').oninput=()=>{
  stop()
  const i=+$('scrub').value
  if($('views').value==='space')pose(i)
  else {video.currentTime=start+i/fps;progress(i/fps,end-start)}
}
$('views').onchange=()=>{
  let f=index/Math.max(1,count-1)
  if(clip.human&&clip.first.start<room.gsOffset){
    const span=clip.last.end-room.gsOffset
    if($('views').value==='ego')f=(room.gsOffset+span*f)/clip.last.end
    else if(video.src.endsWith('/front.mp4'))f=Math.max(0,(f*clip.last.end-room.gsOffset)/span)
  }
  load(f,playing)
}
$('wide').onclick=()=>view?.cameraView()
$('close').onclick=()=>view?.cameraView(true)
$('share').onclick=async()=>{
  try{await navigator.clipboard.writeText(location.href);toast('已复制当前页面链接')}
  catch{toast(location.href)}
}
async function init(){
  scenes=await (await fetch('./tasks.json')).json()
  for(const b of document.querySelectorAll('[data-tab]'))b.onclick=()=>nav(room.id,hand,b.dataset.tab)
  try{view=await create($('three'))}catch(e){console.error(e)}
  window.addEventListener('hashchange',route)
  route()
}
init().catch(e=>toast(e.message))
