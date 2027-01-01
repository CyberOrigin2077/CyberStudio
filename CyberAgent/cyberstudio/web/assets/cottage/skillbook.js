// Content transcribed from the team's ASSET_TRAINING_GUIDE.md, 2026-12-31.
// The links identify the same tool in the Christmas scene, not a replay of the skill policy.
import {createSkillMotion} from './skill-motion.js'
const {el}=Flow
const $=id=>document.getElementById(id)
const T=(cn,en)=>StudioLocale.lang==='zh'?cn:en
const text=pair=>T(...pair)
const stepIds=['pick','regrasp','use','put']
const tools={
 igniter:{
  name:['点火枪','Long lighter'],side:['左手','Left hand'],version:['主库 v7','Primary v7'],
  reuse:['点火枪挪动后，手先到新的位置拿枪。蜡烛移位时，火嘴对准新的目标点，食指依然扣住扳机。','Move the pickup with the lighter. If the candle moves, aim the tip at the new target. The index finger still presses the same trigger.'],
  limits:['拿起后直接换握，单次点火保持 1–30 秒。仿真以火嘴到点和扳机按压判定点火。','Regrasp immediately after lifting. Hold for 1–30 seconds. The simulation checks tip position and trigger travel.'],
  stages:[
   [['拿起','Pick up'],['拇指和食指捏住枪身','Pinch the body'],['左手张开，从桌面靠近点火枪。拇指和食指从两侧捏住枪身，抬离桌面。','Approach with the left hand open. Pinch the lighter between thumb and index finger and lift it from the table.'],['按枪身的新位置与朝向调整手腕，保持手指在枪身上的接触位置。','Adjust the wrist to the new position and orientation, keeping the same contacts on the lighter.']],
   [['换握','Regrasp'],['从捏取换成握持，食指进入护圈','Move the index finger into the guard'],['其余手指接住枪柄，让食指从支撑枪身转为扣住扳机。先稳住握姿，暂不按下。','Support the handle with the other fingers. Bring the index finger inside the guard and rest it on the trigger without pressing.'],['换握看的是手指相对枪柄和护圈的位置。点火枪在桌上的起点变了，这组关系仍然适用。','The grip depends on the handle and guard, so the same finger placement applies at a new start.']],
   [['点火','Ignite'],['火嘴对准目标，食指扣动扳机','Aim the tip, then press the trigger'],['握稳点火枪，移动时保持扳机松开。火嘴对准目标后，用食指把扳机按到底，按要求保持，再松开。','Keep the trigger released while moving. Align the tip with the target, fully depress the trigger with the index finger, hold, then release.'],['改变的是火嘴要到达的点。手腕随目标移动，食指与扳机的相对位置保持不变。','Move the wrist so the tip reaches the new target while the index finger stays aligned with the trigger.']],
   [['放下','Put down'],['食指退出护圈，落稳后松手','Withdraw the finger and set down'],['松开扳机，让食指退出护圈。保持枪身稳定，放到桌面后松手并移开。','Release the trigger and move the index finger out of the guard. Guide the lighter onto the table, release it and withdraw.'],['用新的放置点和朝向引导手腕，等桌面托住点火枪再松开。','Use the requested placement and heading. Release only once the table supports the lighter.']]
  ],
  rates:[98.7,99.2,99.3,99.4],seed:49,standard:'v1.3'
 },
 glue:{
  name:['胶枪','Glue gun'],side:['右手','Right hand'],version:['v1','v1'],
  reuse:['胶枪换了位置，手腕就从新的起点拿枪。打胶点移到另一块零件上时，沿用原来的换握方式，让枪嘴朝下到达新位置。','Pick up the gun at its new location. To apply glue to another part, reuse the grip change and move the downward-facing nozzle to that part.'],
  limits:['只适用于示范中的躺放姿态，枪嘴朝下打胶。侧握等待和单次按压各不超过 10 秒，搬运速度不超过 0.10 m/s，转速不超过 40°/s。','Use the demonstrated resting pose and point the nozzle down. Wait no more than 10 seconds in the side grip or per press. Move at up to 0.10 m/s and 40°/s.'],
  stages:[
   [['拿起','Pick up'],['从侧面捏起胶枪','Lift with a side grip'],['右手拇指和食指从侧面夹住胶枪，抬离桌面，给后续换握留出空间。','Use the right thumb and index finger to pinch the gun from the side and lift it clear of the table.'],['根据胶枪在桌面上的位置与朝向移动手腕，沿用同一组侧握接触点。','Match the wrist to the new position and heading while keeping the side-grip contacts.']],
   [['换握','Regrasp'],['侧握转为五指握柄','Wrap all five fingers around the grip'],['在手中调整胶枪，让其余手指接住枪柄，换成五指手枪握。稳住枪身，保持扳机松开。','Reposition the gun in the hand. Wrap the fingers around the handle in a pistol grip, keeping the trigger released.'],['手指仍然托住枪柄的相同部位，换握时让其他手指接稳，再松开原来的侧握。','Preserve support on the handle throughout the grip change, even when the pickup location changes.']],
   [['打胶','Apply glue'],['枪嘴朝下，对准打胶点再按压','Aim the nozzle down before pressing'],['移动时松开扳机。枪嘴朝下到达打胶点后扣动扳机，保持指定时间，然后松开。','Keep the trigger released during transport. Bring the nozzle down to the target, press the trigger, hold for the requested time, then release.'],['目标是枪嘴尖端的位置。零件移位时，按新的打胶点调整手腕，保持枪嘴朝下。','The nozzle tip is the target. Move the wrist to reach the new glue point with the nozzle still pointing down.']],
   [['放下','Put down'],['调整支撑手指，落桌后松开','Support the gun before releasing'],['用拇指、食指和中指支撑胶枪，将它放回桌面，落稳后松开。','Support the gun with the thumb, index and middle fingers. Set it down and let go when stable.'],['放置位置和朝向由新的落点决定，仍保持示范中的躺放姿态。','Use the new placement and heading while preserving the demonstrated resting pose.']]
  ],
  rates:[100,98.4,99.6,100],seed:43,standard:'v1.4'
 }
}
const checks=[
 ['物体离桌，抬升至少达到参考高度的一半。','The tool clears the table and reaches at least half the reference lift.'],
 ['换握后稳住 0.5 秒，工具相对手腕移动不超过 5 毫米，扳机保持松开。','Hold for 0.5 seconds with no more than 5 mm of motion relative to the wrist. Keep the trigger released.'],
 ['按压期间，工具尖端离目标不超过 1.5 厘米，扳机按到底，随后松开。','During the press, keep the tip within 1.5 cm of the target, fully depress the trigger, then release.'],
 ['落点误差不超过 1.5 厘米，朝向误差不超过 10°，手指不再施压。','The tool comes to rest within 1.5 cm and 10° of the requested pose, with no finger pressure.']
]
const fragment=(tag,cls,content)=>el(tag,{class:cls,text:content})
const block=(label,content)=>el('section',{class:'op-block'},[fragment('h4','',label),fragment('p','',content)])
const fold=(label,children)=>el('details',{class:'fold'},[fragment('summary','',label),...children])
let tool=Object.hasOwn(tools,Flow.query.get('tool'))?Flow.query.get('tool'):'igniter'
let selected=Math.max(0,stepIds.indexOf(Flow.query.get('skill')))
let motion
function renderModel(){
 try{
  motion??=createSkillMotion(index=>select(tool,index))
  motion.show(tool,selected)
 }catch(e){
  $('motion-message').textContent=T('请使用支持 WebGL 的浏览器查看动作。','Use a WebGL browser for 3D playback.');console.error(e)
 }
}
function select(id,i,move=false){
 const update=id!==tool
 tool=id;selected=i
 const url=new URL(location.href)
 url.searchParams.set('tool',id);url.searchParams.set('skill',stepIds[i])
 const notes=document.querySelector('#views [data-view="deposits"]')
 const to=new URL(notes.href)
 if(update){
  for(const k of ['record','case','fromStep','entry','item']){url.searchParams.delete(k);to.searchParams.delete(k)}
  notes.textContent='Research notes'
 }
 history.replaceState(history.state,'',url)
 to.searchParams.set('tool',tool);to.searchParams.set('skill',stepIds[selected]);notes.href=to.href
 renderModel()
 paint()
 document.querySelector('#views [data-view="operations"]').href=url.href
 const list=update?$('tool-list'):$('operation-list')
 list.querySelector('[aria-pressed=true]')?.focus({preventScroll:true})
 if(move&&matchMedia('(max-width:800px)').matches)$('op-player').scrollIntoView({block:'nearest'})
}
function paint(){
 const d=tools[tool],name=text(d.name),s=d.stages[selected]
 $('tool-heading').textContent=T('物体','Objects')
 $('tool-list').replaceChildren(...Object.entries(tools).map(([id,t])=>el('button',{type:'button',class:'row'+(id===tool?' on':''),'aria-pressed':String(id===tool),onclick:()=>select(id,0)},[
  el('span',{class:'grow'},[fragment('span','t1',text(t.name)),fragment('span','t2',text(t.side)+' · '+text(t.stages[2][0]))]),fragment('span','op-arrow','›')
 ])))
 $('op-name').textContent=name
 $('op-hand').textContent='CyberDex · '+text(d.side)
 $('op-caption').textContent=T('SOP · 操作流程','SOP · Procedure')
 $('op-hint').textContent=T('点击步骤回放动作','Select a step to replay it')
 motion?.translate()
 $('operation-list').replaceChildren(...d.stages.map(([title,summary],i)=>el('button',{type:'button','aria-pressed':String(i===selected),onclick:()=>select(tool,i,true)},[
   fragment('span','op-index','0'+(i+1)),el('span',{class:'op-text'},[fragment('b','',text(title)),fragment('small','',text(summary))]),fragment('span','op-arrow','›')
 ])))
 $('skill-label').textContent=T('Skill · 操作技能','Skill · Technique')
 const source=el('div',{class:'verification'},[
  fragment('p','',T('Wuji Hand 2 单手仿真，使用仿真器提供的物体位置与朝向。每件工具由一个策略控制四段动作。','Wuji Hand 2 single-hand simulation with object poses from the simulator. One policy per tool controls all four stages.')),
  fragment('p','',T('最终确认采用训练未用过的摆位，128 次 × 12 轮。以下是各技能在实际开始后通过的比例。','Final confirmation used unseen placements, 128 trials × 12 rounds. Each rate is conditional on that skill starting.')),
  ...d.stages.map(([label],i)=>el('div',{class:'op-rate'},[text(label),fragment('b','',d.rates[i]+'%')])),
  fragment('small','',T('据团队《资产技能库训练流程说明》第 4 节 · ','Team asset training guide, §4 · ')+text(d.version)+T(' · 验收标准 ',' · criteria ')+d.standard+' · '+T('默认种子 ','default seed ')+d.seed)
 ])
 const old=new Set([...$('skill-detail').querySelectorAll('details[open]')].map(x=>x.dataset.fold))
 const more=[fold(T('适用范围','Operating limits'),[fragment('p','',text(d.limits))]),fold(T('Wuji Hand 2 · 技能验证','Wuji Hand 2 · Validation'),[source])]
 more.forEach((x,i)=>{x.dataset.fold=i;x.open=old.has(String(i))})
 $('skill-detail').replaceChildren(
  fragment('div','op-kicker',name+'　/　0'+(selected+1)),
  fragment('h3','',text(s[0])),fragment('p','op-main',text(s[2])),
  block(T('换个位置时','When the position changes'),text(s[3])),
  block(T('验收要点','What to check'),text(checks[selected])),
  ...more)
 $('skill-detail').scrollTop=0
 $('reuse-title').textContent=T('换个位置，怎么做？','What changes with position?')
 $('reuse-text').textContent=text(d.reuse)
 $('op-foot').textContent=T('指定工具的起始位置和朝向、使用点与放置点，按顺序调用四个技能。','Specify the starting pose, target and placement, then call the four skills in order.')
}
addEventListener('studio-language',paint)
paint()
renderModel()
