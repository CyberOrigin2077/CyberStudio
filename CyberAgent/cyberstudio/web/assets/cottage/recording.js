import {names,objectTypes,playable,byStep,objectLink} from './case.js';
import {ICON} from './scene-icons.js';
import {mountSignals} from './signals.js';
const {el,query}=Flow, {locale:L,icon,stamp}=CottagePlayer;
const $=id=>document.getElementById(id), isRoom=document.body.dataset.page==='scene';
const isScribe=document.body.dataset.page==='scribe';
let annotations=null, excerpt=null;
const initialPad=/^(?:[0-9]|1[0-9]|2[01])$/.test(query.get('pad')||'')?Number(query.get('pad')):-1;
let chosenPad=initialPad;
function pad(i){chosenPad=i;if(ready)sync(true)}
const video=document.querySelector('video'), player=$('raw'), directory=$('directory');
const rates=[.25,.5,1,1.5,2,4], clamp=(x,a,b)=>Math.max(a,Math.min(b,x));
const button=(text,handler,cls='')=>el('button',{type:'button',class:cls,text,onclick:handler});
const label=(node,str)=>{if(node.textContent!==str)node.textContent=str};
const sceneNames={craft:'圣诞小屋',lab:'实验室',retail:'超市',home:'家庭收纳',hotel:'酒店',logistics:'工厂物流'};
const channels=new Set((query.get('layers')||'').split(',').filter(id=>['body','hands','touch'].includes(id)));
const title=c=>L(names[c.n-1],c.name);
const n2=n=>String(n).padStart(2,'0');
const clock=t=>Math.floor(t/60)+':'+n2(Math.floor(t%60));
const range=c=>stamp(c.start)+' – '+stamp(c.end);
const picture=c=>'/assets/f501/person-'+n2(c.n)+'.jpg';
if(isScribe)$('flow-next')?.remove();
let speed=rates.includes(+query.get('rate'))?+query.get('rate'):1;
let loop=query.get('repeat')==='1',swapped=false,follow=true,room,signals,controls;
let current=-1,segIndex=-1,time=0,ready=false,previousSave=-1;
let segments,steps,chapters,entries,total,scale,sceneDoc;
let list,loopButton,slider,track,preview,previewFrame,bands,buttons=[];
const active=t=>Math.max(0,chapters.findLastIndex(c=>t>=c.start-.000001));
const playing=()=>ready&&!video.paused&&!video.ended;
const read=()=>ready?clamp(video.currentTime*scale,0,total):time;
const currentSegment=t=>Math.max(0,segments.findLastIndex(s=>s.start<=t+.000001));
function seek(t,within=false){
 if(!within)excerpt=null;
 time=clamp(t,0,total);
 if(ready)video.currentTime=time/scale;
 paint(true);
}
function play(on){
 if(!on){video.pause();return}
 if(!ready)return;
 if(time>=total-.01)seek(loop?chapters[current].start:0);
 video.play().catch(()=>controls.show());
}
function choose(i){
 if(!ready||!chapters[i])return;
 excerpt=null;
 loop=true;updateLoop();seek(chapters[i].start);play(true);
}
function step(dir){
 if(chapters[current+dir])seek(chapters[current+dir].start);
}
function updateLoop(){
 loopButton.setAttribute('aria-pressed',String(loop));
 loopButton.innerHTML=icon(loop?'loop':'list')+'<span>'+ (loop?L('循环本段','Loop clip'):L('顺序播放','Play all'))+'</span>';
 loopButton.title=loop?L('切换为顺序播放','Play all chapters'):L('循环当前片段','Repeat this chapter');
}
function sync(force=false){
 if(!force&&Math.abs(time-previousSave)<.3)return;
 previousSave=time;
 const url=new URL(location.href);
 url.searchParams.set('t',time.toFixed(3));
 if(isRoom)url.searchParams.set('seg',segments[segIndex].id);
 if(annotations)annotations.writeURL(url);
 const state={pad:chosenPad>=0?String(chosenPad):'',rate:speed!==1?speed:'',repeat:loop?'1':'',play:playing()?'1':'',layers:[...channels].join(',')};
 function applyState(u){
   for(const [k,v] of Object.entries(state)){
     if(v)u.searchParams.set(k,v);else u.searchParams.delete(k);
   }
 }
 applyState(url);
 if(url.href!==location.href)history.replaceState(history.state,'',url);
 CottageClock.sync(time);
 for(const a of document.querySelectorAll('a[href]')){
   const u=new URL(a.href,location.href);
   if(u.origin!==location.origin||!['/scene','/data','/scribe'].includes(u.pathname))continue;
   applyState(u);u.searchParams.set('lang',StudioLocale.lang);

   if(u.pathname==='/scribe' && !isScribe){
     u.searchParams.set('t',time.toFixed(3));
     u.searchParams.delete('clip');
     u.hash='';
   }
   if(isScribe && u.pathname!=='/scribe'){
     u.searchParams.delete('clip');u.searchParams.delete('list');
   }
   a.setAttribute('href',u.pathname+u.search);
 }
}
function reveal(){
 const node=buttons[current];if(!node)return;
 const a=node.getBoundingClientRect(),b=list.getBoundingClientRect();
 if(getComputedStyle(list).flexDirection==='column'&&list.scrollHeight>list.clientHeight+2){
  if(a.top<b.top||a.bottom>b.bottom)list.scrollTop+=a.y-b.y-(b.height-a.height)/2;
 }else if(a.left<b.left||a.right>b.right)list.scrollLeft+=a.x-b.x-(b.width-a.width)/2;
}
function paint(force=false){
 if(!controls)return;
 time=read();
 const i=active(time),s=currentSegment(time);
 const newChapter=i!==current,newSegment=s!==segIndex;
 current=i;segIndex=s;
 const chapter=chapters[i];
 if(force||newChapter){
   label($('now-label'),title(chapter));
   label($('fullscreen-title'),title(chapter));
   buttons.forEach((b,j)=>b.setAttribute('aria-current',String(j===i)));
   bands.forEach((b,j)=>b.classList.toggle('selected',j===i));
   for(const [op,off] of [['prev',i===0],['next',i===chapters.length-1]])player.querySelector('[data-op='+op+']').disabled=off;
   if(newChapter&&!list.hidden)reveal();
   if(!isScribe&&(!isRoom||(!newSegment&&!force)))showChapter(chapter);
 }
 if(!isScribe&&(force||newSegment))showDetails();
 controls.update(time,total);
 if(newChapter||force)slider.setAttribute('aria-description',title(chapter)+' · '+range(chapter));
 signals?.update(time);
 annotations?.update(time,chapter,force);
 sync(force||newChapter);
}
function tick(){
 if(playing()&&excerpt&&read()>=excerpt.end)seek(excerpt.start,true);
 else if(playing()&&!excerpt&&loop&&current>=0&&read()>=chapters[current].end)seek(chapters[current].start);
 if(playing())paint();
 room?.draw(time,chapters[current].objects);
 requestAnimationFrame(tick);
}
function objLink(k,go){
 if(!playable[k])return false;
 if(go){sync(true);location.assign(objectLink(k))}
 return L(...objectTypes[k].slice(0,2));
}
function showChapter(c){
 const part=$('action-name');label(part,title(c));label($('action-time'),range(c));
 const links=$('involved');
 if(links.dataset.key!==c.n+'-'+StudioLocale.lang){
   links.dataset.key=c.n+'-'+StudioLocale.lang;
   links.replaceChildren(...c.objects.map(k=>{
     const name=L(...objectTypes[k].slice(0,2));
     if(!playable[k])return el('span',{text:name});
     return el('a',{text:name+' ↗',href:objectLink(k),title:L('在物体库中操作','Try in the object library')});
   }));
 }
 if(!isRoom)return;
 const n=c.n,group=entries.find(x=>n>=x.start&&n<=x.end);
 const links3=$('replays');
 const related=steps.filter(x=>x.n!==n&&x.window_s[0]<segments[segIndex].end-1&&x.window_s[1]>segments[segIndex].start+1);
 const link=x=>el('a',{href:'/mimic#step-'+x.n,class:'replay'+(x===c.step?' primary':'')},[
  el('i',{html:icon('play')}),el('span',{text:title(x)}),el('small',{class:x.policy?'':'planning',text:x.policy?L('策略回放','Policy'):L('规划动画','Plan')})
 ]);
 links3.replaceChildren(link(c.step),...related.map(link));
 if(group)links3.append(el('a',{class:'whole',href:'/mimic#body-'+group.id,text:L(group.zh,group.en)+' ↗'}));
}
function pairs(list){
 return el('dl',{class:'facts'},list.flatMap(([k,v])=>[el('dt',{text:k}),el('dd',{text:v})]));
}
function showDetails(){
 const sub=segments[segIndex];
 if(!sub)return;
 const details=$('technical');
 const lines=isRoom?[
  [L('标注区间','Annotation range'),stamp(sub.start)+' – '+stamp(sub.end)],
  [L('标注子任务','Annotation segment'),(segIndex+1)+' / '+segments.length],
  [L('动作标注','Action labels'),sub.actions],
  [L('左手接触','Left contact'),sub.contact_s.left.toFixed(1)+' s'],
  [L('右手接触','Right contact'),sub.contact_s.right.toFixed(1)+' s']
 ]:[
  [L('录像时长','Duration'),stamp(total)],[L('视角','View'),L('第一视角','First person')],
  [L('视频','Video'),'960 × 600 · 30 fps'],[L('采集帧数','Samples'),String(ScribeCapture.FRAMES)]
 ];
 details.replaceChildren(pairs(lines));
 if(isRoom){
   showChapter(chapters[current]);
   const related=$('replays');
   if(segIndex===segments.length-1)related.replaceChildren(el('p',{text:L('这段收尾画面没有对应的机器人回放。','No robot replay covers the end of the recording.')}));
 }
}
function inspector(){
 const root=$('insp'),opened=[...root.querySelectorAll('details[open]')].map(n=>n.id);
 const section=(name,id)=>el('h3',{text:name,id});
 const fold=(id,name,node)=>el('details',{id,open:opened.includes(id)?'':null},[el('summary',{text:name}),node]);
 const block=el('div',{class:'action-block'},[
   section(L('当前操作','Current action')),el('h2',{id:'action-name'}),el('div',{id:'action-time'}),
   el('div',{id:'involved'}),el('a',{href:'/scribe',id:'to-scribe',class:'btn btn-primary',text:L('查看动作标注 →','View annotations →')})
 ]);
 if(!isRoom)block.append(el('a',{href:'/scene',id:'to-scene',class:'btn btn-line',text:L('查看三维场景 →','View 3D scene →')}));
 root.replaceChildren();
 if(isRoom){
   root.append(block,el('section',{class:'block'},[section(L('机器人仿真','Robot simulation')),el('div',{id:'replays'})]));
 }else{
   const data=el('section',{class:'block'},[section(L('采集数据','Capture data'),'data-label'),el('div',{id:'layers'}),el('p',{id:'touch-note',hidden:''})]);
   root.append(data,block);
   if(!signals){
     signals=mountSignals($('layers'),channels,{onselect:pad});
     if(initialPad>=0)signals.select(initialPad);
   }
   else signals.render($('layers'));
 }
 root.append(fold('details',isRoom?L('动作数据','Motion data'):L('录像详情','Recording details'),el('div',{id:'technical'})));
 if(isRoom)root.append(fold('sources',L('场景与动作来源','Scene and motion sources'),el('p',{text:L('人物姿态来自同步采集的身体和双手追踪数据。房间和物体是根据录像重建的三维模型。','Body and hand tracking drive the figure. The room and objects are 3D reconstructions of the recording.')})));
}
function drawList(){
 directory.replaceChildren();$('chapters').replaceChildren();
 if(!isRoom&&!isScribe){
   directory.append(el('h3',{text:L('场景','Scenes')}),...sceneDoc.scenes.map(s=>{
     const open=!!s.recordings;
     const n=el(open?'div':'button',{type:open?null:'button',class:'place',disabled:open?null:'', 'aria-current':String(open)},[
       el('i',{html:'<svg viewBox="0 0 24 24">'+ICON[s.id]+'</svg>'}),el('span',{},[el('b',{text:L(sceneNames[s.id],s.name)}),open?null:el('small',{text:'Coming soon'})])
     ]);

     return n;
   }));
 }
 const host=isRoom||isScribe?directory:$('chapters');
 const top=el('div',{class:'chapter-head'},[el('h3',{text:L('操作片段','Chapters')}),el('small',{text:chapters.length})]);
 loopButton=button('',()=>{excerpt=null;loop=!loop;updateLoop();sync(true)},'loop');top.append(loopButton);updateLoop();
 list=el('div',{id:'segs'});
 buttons=chapters.map((c,i)=>{
   const node=button('',()=>choose(i),'chapter');
   node.title=title(c)+'  '+range(c);
   node.dataset.step=c.n;
   node.append(el('span',{class:'photo'},[el('img',{src:picture(c),alt:'',draggable:'false'}),el('small',{text:Math.max(1,Math.round(c.end-c.start))+'s'})]),
     el('span',{class:'caption'},[el('b',{text:title(c)}),el('time',{text:clock(c.start)})]));
   return node;
 });
 list.append(...buttons);host.append(top,list);
 if(!isRoom&&!isScribe){
   const scroll=d=>list.scrollBy({left:d*Math.max(140,list.clientWidth*.77),behavior:'smooth'});
   for(const d of [-1,1]){
    const b=button(d===1?'›':'‹',()=>scroll(d),'scroll-list');
    b.setAttribute('aria-label',d===1?L('向后浏览','Scroll forward'):L('向前浏览','Scroll back'));top.append(b);
   }
   list.onwheel=e=>{if(!e.ctrlKey&&Math.abs(e.deltaY)>Math.abs(e.deltaX)&&list.scrollWidth>list.clientWidth){
     const x=list.scrollLeft;list.scrollLeft+=e.deltaY;if(list.scrollLeft!==x)e.preventDefault()
   }};
 }
 requestAnimationFrame(reveal);
}


function timeline(){
 slider=player.querySelector('input[type=range]');
 track=el('div',{class:'track'});
 slider.replaceWith(track);
 bands=chapters.map(c=>el('span',{class:'slice',style:'left:'+100*c.start/total+'%;width:'+100*(c.end-c.start)/total+'%'}));
 previewFrame=el('div',{class:'preview-frame'});
 preview=el('div',{class:'preview',hidden:''},[previewFrame,el('b'),el('time')]);
 track.append(...bands,slider,preview);
 const point=e=>{
   const r=slider.getBoundingClientRect();
   const x=clamp((e.clientX-r.left-6)/(r.width-12),0,1),t=x*total,i=active(t);
   const frame=Math.min(Math.floor((ScribeCapture.FRAMES-1)/12),Math.round(t/(12*ScribeCapture.STEP)));
   previewFrame.style.backgroundPosition=(frame%25)/24*100+'% '+Math.floor(frame/25)/24*100+'%';
   preview.querySelector('b').textContent=title(chapters[i]);preview.querySelector('time').textContent=stamp(t);
   preview.hidden=false;
   const width=preview.offsetWidth,left=r.left-player.getBoundingClientRect().left;
   preview.style.left=clamp(x*r.width-width/2,8-left,player.clientWidth-8-width-left)+'px';
 };
 slider.addEventListener('pointerdown',point);slider.addEventListener('pointermove',point);
 for(const event of ['pointerleave','pointercancel','pointerup','blur'])slider.addEventListener(event,()=>preview.hidden=true);
}
function view(){
 const tools=$('view-actions');tools.replaceChildren();
 const mainRoom=isRoom&&!swapped;
 label($('label'),mainRoom?L('人体动作重建','Tracked human motion'):L('第一视角 · 原始录像','First-person video'));
 if(!isRoom)return;
 player.classList.toggle('swapped',swapped);
 $('stage').classList.toggle('mini',swapped);$('footage').classList.toggle('mini',!swapped);
 $('swap').hidden=!room;
 CottagePlayer.control($('swap'),'swap',swapped?'切换到三维重建':'切换到原片',swapped?'Show 3D reconstruction':'Show original video');
 $('swap').onclick=()=>{swapped=!swapped;view()};
 const text=el('span',{text:swapped?L('三维重建','3D view'):L('头戴相机','Head camera')});
 $('swap').append(text);
 room?.enable(mainRoom);
 if(mainRoom){
   const followButton=button(L('跟随人物','Follow'),()=>{follow=!follow;room?.follow(follow);followButton.setAttribute('aria-pressed',String(follow))},'toggle');
   followButton.setAttribute('aria-pressed',String(follow));
   const reset=button('',()=>room?.reset(),'toggle');reset.innerHTML=icon('resize')+L('复位视角','Reset view');
   reset.title=L('拖动旋转，滚轮缩放','Drag to orbit, scroll to zoom');
   tools.append(followButton,reset);
   $('stage').title=reset.title;
 }
}
function render(){
 label($('house'),L('圣诞小屋','Christmas Cottage'));
 if(!isScribe)inspector();
 drawList();view();
 annotations?.render();
 paint(true);
}
function notice(zh,en){$('notice').hidden=false;$('notice').textContent=L(zh,en)}
async function init(){
 const [seg,doc,collection]=await Promise.all(['/assets/scribe/scribe-segments.json','/assets/f501/steps.json','/assets/cyberdata.json'].map(url=>Flow.json(url)));
 sceneDoc=collection;segments=seg.subtasks;steps=doc.steps;scale=seg.step_s*30;total=seg.duration_s;
 // Keep the original subtask and policy windows intact. Cut the continuous
 // recording at the earlier of an adjacent annotation and the matched step.
 const anchors=[1,2,7,8,10,11,0,12,0,0,0,13,14,15,16,17,18,19,0,20,21,22];
 chapters=steps.map((step,i)=>{
   const anchor=segments[anchors[i]-1];
   return {...step,step,start:Math.min(anchor?.start??Infinity,step.window_s[0]),objects:step.n===7?['lid','box']:byStep[i].split(' ')};
 });
 chapters.forEach((c,i)=>{c.end=chapters[i+1]?.start??total});
 entries=[
  {start:2,end:2,id:'ignite',zh:'全身规划 · 点蜡烛',en:'Whole-body plan · Candles'},
  {start:3,end:3,id:'chair',zh:'全身规划 · 拉椅子',en:'Whole-body plan · Chair'},
  {start:4,end:7,id:'boxes',zh:'全身规划 · 搬运和开盒',en:'Whole-body plan · Boxes'},
  {start:20,end:20,id:'wine',zh:'全身规划 · 倒酒',en:'Whole-body plan · Pour wine'}
 ];
 time=clamp(Number(query.get('t'))||(!query.has('t')&&segments.find(s=>s.id===query.get('seg'))?.start)||0,0,total);
 controls=CottagePlayer.create(player,{playing,play,seek:f=>seek(f*total),step,rates,initialRate:speed,rate:r=>{speed=r;video.playbackRate=r;sync(true)}});
 if(isScribe){
   const {mount}=await import('../scribe/studio.js');
   annotations=await mount({
     chapters,seg,title,channels,read,playing,initialPad,pad,rate:()=>speed,pause:()=>play(false),
     jump(t){play(false);seek(t)},
     focus(start,end){
       excerpt={start,end};loop=true;updateLoop();
       seek(start,true);play(true);
     },
     sync:()=>sync(true),
     get clip(){return excerpt},
     setRate(r){speed=r;video.playbackRate=r;player.querySelector('select').value=String(r);sync(true)}
   });
   time=annotations.initial(time);
 }
 timeline();render();
 CottageClock.bind(read,()=>{time=read();sync(true)});
 window.addEventListener('studio-language',render);
 window.addEventListener('resize',reveal);
 $('layers')?.addEventListener('click',()=>sync(true));
 document.addEventListener('keydown',e=>{
   if(document.querySelector('dialog[open]')||e.defaultPrevented||e.metaKey||e.altKey||e.ctrlKey||e.target.closest('input,select,textarea,button,a,summary'))return;
   if(e.code==='Space'){e.preventDefault();controls.toggle()}
   if(['ArrowRight','ArrowLeft'].includes(e.code)){e.preventDefault();step(e.code==='ArrowRight'?1:-1)}
 });
 video.onclick=controls.toggle;
 video.onloadedmetadata=()=>{
   ready=true;video.playbackRate=speed;seek(time);
   if(query.get('play')==='1')play(true);
   if(!isScribe)document.body.dataset.ready=document.body.dataset.page;
 };
 video.onended=()=>{if(excerpt){seek(excerpt.start,true);play(true)}else if(loop){seek(chapters[current].start);play(true)}else paint(true)};
 video.onseeked=video.onloadeddata=()=>{
   if(!video.seeking&&video.readyState>=2){
     player.classList.remove('loading-capture');
     document.body.dataset.ready=document.body.dataset.page;
   }
   paint();
 };
 video.onpause=video.onplay=()=>{if(!video.ended){paint();sync(true)}};
 video.onerror=()=>notice('录像加载失败，请刷新重试。','Video unavailable. Reload to retry.');
 if(isScribe)player.classList.add('loading-capture');
 video.src='/media/ego_full.mp4';
 if(isRoom){
   $('stage').dataset.wait=L('正在载入场景…','Loading scene…');
   import('./room.js').then(m=>m.mountRoom($('stage'),objLink)).then(v=>{
     room=v;delete $('stage').dataset.wait;room.follow(follow);view();room.draw(time,chapters[current].objects);
   }).catch(error=>{
     console.error(error);swapped=true;view();$('stage').hidden=true;
     notice('无法加载三维场景，已显示原片。','3D scene unavailable. Showing original video.');
   });
 }
 requestAnimationFrame(tick);
}
init().catch(error=>{console.error(error);notice('无法加载录像目录，请刷新重试。','Unable to load the recording. Reload to retry.')});
