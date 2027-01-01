import {createStage} from './turn/play-stage.js'
const $=id=>document.getElementById(id),zh=(a,b)=>StudioLocale.lang==='zh'?a:b
Flow.header('physics',{kind:'sim',text:'SIMULATION'},{view:'spin'})
const back=$('flow-back')
if(back)back.remove()
const template=await fetch('/assets/turn/demo.json').then(r=>r.json())
const desc={base:[0,0,.18,Math.SQRT1_2,-Math.SQRT1_2,0,0],objects:[{category:'kitchen',asset_id:'chopstick16'}]}
let exp=template, mode='clean', draft={...exp.config}, time=0, speed=1, running=false, last=0, anim, version=0, batch=[], busy=false, stages=[], imported=null
const names=()=>({clean:zh('无扰动','Original'),frozen:zh('加侧推','Nudge'),live:zh('开反馈','Feedback'),pair:zh('对比','Compare')})
const list=()=>mode==='pair'?['frozen','live']:[mode]
const duration=()=>Math.max(...list().map(k=>exp[k].elapsed_s))
const score=r=>'<span class="'+(r.held?'ok':'lost')+'">'+(r.held?zh('通过','Passed'):({short:zh('不足一圈','Short'),dropped:zh('掉落','Dropped'),released:zh('脱手','Released'),unstable:zh('仿真中止','Stopped')})[r.stage]||zh('未通过','Failed'))+' · '+r.turns.toFixed(3)+zh(' 圈',' turns')+'</span>'
function play(on){
 cancelAnimationFrame(anim);running=on
 $('play').textContent=running?'❚❚':'▶';$('play').title=running?zh('暂停','Pause'):zh('播放','Play')
 if(on){if(time>=duration())seek(0);last=performance.now();anim=requestAnimationFrame(tick)}
}
function tick(now){seek(time+Math.min(.12,(now-last)*.001)*speed);last=now;if(time>=duration())play(false);else anim=requestAnimationFrame(tick)}
function seek(x){
 time=Math.min(duration(),x);$('seek').value=time;$('clock').textContent=time.toFixed(2)+' / '+duration().toFixed(2)+' s'
 list().forEach((k,i)=>{
  const r=exp[k],t=Math.min(time,r.elapsed_s)
  stages[i]?.seek(t)
  const at=exp.config.at
  $('read'+i).textContent=t>=r.elapsed_s?(r.held?zh('通过','Passed'):zh('未通过','Failed')):r.hit&&exp.config.impulse!==0&&t>=at&&t<at+.38?zh('侧推','Nudge'):r.reaction_ms!=null&&t>=at+r.reaction_ms/1000&&t<at+r.reaction_ms/1000+.45?zh('修正动作','Correcting'):r.arc?(Math.abs(r.arc[Math.min(r.arc.length-1,Math.round(t*50))])/360).toFixed(2)+zh(' 圈',' turns'):''
 })
}
async function show(at=0){
 const v=++version;play(false);$('seek').max=duration()
 const keys=list();$('player').classList.toggle('split',keys.length===2)
 while(stages.length>keys.length){stages.pop().dispose();$('screens').lastElementChild.remove()}
 $('load').textContent=zh('正在载入回放…','Loading replay…')
 try{
 for(const [i,k] of keys.entries()){
  if(!$('draw'+i))$('screens').insertAdjacentHTML('beforeend','<div class="half"><div class="draw" id="draw'+i+'"></div><b id="lbl'+i+'"></b><span id="read'+i+'"></span></div>')
  $('lbl'+i).textContent=(exp.user?zh('个人回放','Imported'):zh('仿真回放','Simulation'))+' · '+(k==='clean'?names().clean:exp.user?names().frozen:k==='frozen'?zh('侧推 · 固定动作','Nudge · fixed'):zh('侧推 · 反馈控制','Nudge · feedback'))
  const st=stages[i]||await createStage($('draw'+i));if(v!==version){if(stages[i]!==st)st.dispose();return}
  stages[i]=st
  await st.load('spin',desc,Uint8Array.from(atob(exp[k].frames),c=>c.charCodeAt(0)).buffer)
  if(v!==version)return
 }
 $('load').textContent='';seek(at);play(true)
 }catch(e){$('load').textContent=zh('无法载入三维回放，请刷新页面。','Reload to retry the 3D replay.')}
}
const field=(key,label,min,max,step,unit)=>'<label><div class="row">'+label+'<output id="v'+key+'">'+draft[key]+' '+unit+'</output></div><input type="range" aria-label="'+label+'" data-unit="'+unit+'" data-p="'+key+'" min="'+min+'" max="'+max+'" step="'+step+'" value="'+draft[key]+'"></label>'
const button=(id,name,main=false)=>'<button class="btn '+(main?'btn-primary btn-lg':'btn-line')+'" id="'+id+'">'+name+'</button>'
function panel(){
 $('spinpanel').scrollTop=0
 const t=zh,r=exp[mode==='pair'?'live':mode],c=exp.config,a=c.at
 const tabs=names(),keys=exp.user?['clean','live']:Object.keys(tabs)
 const text={clean:t('先看无扰动的动作，再给筷子一个侧推。','Watch the original motion, then nudge the chopstick.'),frozen:t('侧推后仍执行原动作。开启反馈，让手指根据筷子的位置和方向调整。','The hand repeats the original commands. Try feedback to adapt to the new motion.'),live:t('控制器每 20 毫秒读取筷子状态。与固定动作对比，看看调整发生在何时。','The controller observes the chopstick every 20 ms. Compare with fixed commands.'),pair:t('同一起点、同一侧推。两段回放共用一条时间轴。','Same start and nudge, played on one clock.')}
 const next={clean:t('施加侧推','Apply nudge'),frozen:t('开启反馈再试','Try feedback'),live:t('同屏对比','Compare replays'),pair:t('重新仿真','Run again')}
 $('spinpanel').innerHTML='<div class="kicker">Wuji Hand 2.2 · MuJoCo</div><h1>'+t('指间转筷','Spin a chopstick')+'</h1><p>'+t('4 秒内转满一圈，最后把筷子留在手中。','Complete one turn in four seconds and keep the chopstick in hand.')+'</p>'+
 '<div id="tabs">'+keys.map(k=>'<button data-mode="'+k+'" class="'+(mode===k?'active':'')+'">'+(exp.user&&k==='live'?tabs.frozen:tabs[k])+'</button>').join('')+'</div>'+
 '<div class="prompt"><div id="score">'+(mode==='pair'?t('固定动作　','Fixed　')+score(exp.frozen)+'<br>'+t('开启反馈　','Feedback　'):'')+score(r)+'</div><p>'+(exp.user?t('导入结果，仅回放文件内的数据。','Imported replay from your file.'):text[mode])+'</p>'+
 (r.hit&&c.impulse!==0?'<button class="jump" data-time="'+a+'">▶ '+a.toFixed(2)+' s　'+t('侧推','Nudge')+'</button>　':'')+
 (r.reaction_ms!=null?'<button class="jump" data-time="'+(a+r.reaction_ms/1000)+'">▶ '+(a+r.reaction_ms/1000).toFixed(2)+' s　'+t('首次修正','First correction')+'</button>':'')+'</div>'+
 (exp.user?'<p>'+t('导入的开局','Imported trials')+'</p><div id="trials">'+imported.trials.map((x,i)=>'<button data-own="'+i+'">'+(i+1)+'</button>').join('')+'</div>':
 '<label class="row">'+t('起点编号（1–100）','Start (1–100)')+'<input data-p="start" type="number" min="1" max="100" value="'+draft.start+'"></label>'+
 field('impulse',t('侧推速度变化','Change in velocity'),-.45,.45,.01,'m/s')+field('at',t('侧推时刻','Nudge time'),.1,3.8,.02,'s')+
 '<details><summary>'+t('筷子的质量与摩擦','Mass and friction')+'</summary>'+field('mass',t('质量','Mass'),3,12,.1,'g')+field('mu',t('摩擦系数','Friction'),.1,1.2,.001,'')+'</details>'+
 button('run',next[mode]+' →',true)+'<div id="status"></div>'+button('ten',t('连续测试 10 个起点','Test 10 starts'))+
 (batch.length?'<p>'+t('侧推后通过　固定 ','Passes after nudge · Fixed ')+batch.filter(x=>x.frozen.held).length+'/10　'+t('反馈 ','Feedback ')+batch.filter(x=>x.live.held).length+'/10</p><div id="trials">'+batch.map((x,i)=>'<button data-batch="'+i+'" class="'+(x.live.held?'ok':'lost')+'">'+x.config.start+(x.live.held?' ✓':' ×')+'</button>').join('')+'</div>':'')+
 '<details><summary>'+t('用我的 AI 改进','Improve with my AI')+'</summary><p>'+t('把任务包解压后交给 Codex 或 Claude Code。先读 START.md，修改 policy.py，再用 python current.py 生成 result.json。','Give the extracted kit to Codex or Claude Code. Read START.md, edit policy.py and run python current.py to generate result.json.')+'</p>'+button('kit',t('下载当前实验包','Download current setup'))+'<p>'+t('导入个人回放','Import replay')+'</p><input id="file" type="file" accept=".json"></details>')+
 '<details><summary>'+t('怎样判定通过？','Scoring')+'</summary><p>'+t('按筷子长轴在水平面的净旋转量计分，反向抵消。至少 360°，全程未掉出范围，最后 16 步里至少 8 步、最后 3 步里至少 1 步接触手。','Net horizontal rotation must reach 360°. Stay in bounds and touch the hand for at least 8 of the last 16 steps and 1 of the last 3.')+'</p></details>'+
 '<div class="bar-extra"><button class="jump" id="original">'+t('恢复示例','Reset example')+'</button><a href="/physics/recordings?object=ivory-chopstick">'+t('查看筷子模型 →','View object →')+'</a></div>'
 $('reset').textContent=t('复位视角','Reset view');$('seek').ariaLabel=t('回放时间','Replay time')
 $('flow-next').textContent=t('全部挑战 →','All challenges →');$('flow-next').href='/challenges'
 if(!exp.user){
 $('status').textContent=t('当前回放 · 起点 ','Showing start ')+c.start+' · '+c.mass+' g · μ '+c.mu
 $('file').onchange=loadFile
 }
}
async function request(c,kit=false){
 const response=await fetch('/api/spin/'+(kit?'kit':'run'),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(c)})
 if(!response.ok)throw Error()
 return kit?response.blob():response.json()
}
function select(x,k){exp=x;draft={...x.config};mode=k;panel();show();if(innerWidth<=930)scrollTo(0,0)}
function dirty(){return Object.keys(draft).some(k=>exp.config[k]!==draft[k])}
async function run(n,explicit=false){
 const next=explicit?explicit:n>1?'pair':dirty()?(mode==='clean'&&(exp.config.at!==draft.at||exp.config.impulse!==draft.impulse)?'frozen':mode):{clean:'frozen',frozen:'live',live:'pair',pair:'pair'}[mode]
 if(!explicit&&n===1&&!dirty()&&mode==='live'){select(exp,'pair');return}
 if(!Number.isInteger(draft.start)||draft.start<1||draft.start>100){$('status').textContent=zh('请输入 1 到 100 的整数。','Enter an integer from 1 to 100.');return}
 busy=true;play(false);$('spinpanel').querySelectorAll('button,input').forEach(b=>b.disabled=true)
 try{
 const results=[]
 for(let i=0;i<n;i++){
 $('status').textContent=zh('本机仿真中 ','Simulating ')+(i+1)+' / '+n
 results.push(await request({...draft,start:1+(draft.start-1+i)%100}))
 }
 batch=n>1?results:[];select(results[0],next)
 }catch{panel();$('status').textContent=zh('仿真未完成，请重试。','Simulation failed. Please retry.')}
 finally{busy=false}
}
async function loadFile(e){
 try{
 const f=e.target.files[0];if(!f)return;if(f.size>16000000)throw Error()
 const d=JSON.parse(await f.text())
 if(d.schema!=='cyberstudio.spin.v1'||!Array.isArray(d.trials)||!d.trials.length||d.trials.length>100)throw Error()
 for(const x of d.trials){
 if(!Number.isInteger(x.frame)||x.frame<1||x.frame>200)throw Error()
 for(const r of [x.clean,x.push]){
 const v=new Float32Array(Uint8Array.from(atob(r.frames),c=>c.charCodeAt(0)).buffer)
 if(v.length!==3333||!v.every(Number.isFinite)||!Number.isFinite(r.turns)||!Number.isFinite(r.elapsed_s)||r.elapsed_s<=0||r.elapsed_s>4||typeof r.held!=='boolean'||!['held','unstable','released','dropped','short'].includes(r.stage))throw Error()
 delete r.arc;delete r.reaction_ms;r.hit=x.push===r&&!!r.applied
 }}
 imported=d;own(0)
 }catch{$('status').textContent=zh('请选择任务包生成的 result.json。','Choose result.json from the kit.')}
}
function own(i){const x=imported.trials[i];select({user:true,config:{at:(x.frame-1)*.02},clean:x.clean,live:x.push},'live')}
$('spinpanel').oninput=e=>{
 const k=e.target.dataset.p;if(!k)return
 draft[k]=+e.target.value
 if($('v'+k))$('v'+k).textContent=draft[k]+' '+e.target.dataset.unit
 $('run').textContent=zh('应用并重新仿真 →','Apply and run →')
 $('status').textContent=zh('画面仍显示上一组结果。','Showing the previous result.')
}
$('spinpanel').onclick=async e=>{
 const b=e.target.closest('button');if(!b||busy)return
 if(b.dataset.mode){
    if(!exp.user&&dirty()){await run(1,b.dataset.mode);return}
    mode=b.dataset.mode
    panel();show();return
 }
 if(b.dataset.time){seek(Math.max(0,+b.dataset.time-.4));play(true)}
 if(b.id==='run')run(1)
 if(b.id==='ten')run(10)
 if(b.id==='original'){batch=[];select(template,'clean')}
 if(b.dataset.batch)select(batch[+b.dataset.batch],'pair')
 if(b.dataset.own)own(+b.dataset.own)
 if(b.id==='kit'&&dirty()){$('status').textContent=zh('请先应用新参数再下载。','Apply changes before downloading.');return}
 if(b.id==='kit')try{
 const a=document.createElement('a');a.href=URL.createObjectURL(await request(exp.config,true));a.download='CyberStudio-Spin.zip';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),4000)
 }catch{$('status').textContent=zh('下载失败，请重试。','Download failed. Retry.')}
}
$('play').onclick=()=>play(!running)
$('speed').onclick=()=>{speed=speed===1?.5:speed===.5?.25:speed===.25?2:1;$('speed').textContent=speed+'×'}
$('reset').onclick=()=>stages.forEach(s=>s.reset())
$('seek').oninput=e=>{play(false);seek(+e.target.value)}
addEventListener('studio-language',()=>{if(!busy){panel();show(time)}})
panel();show()
