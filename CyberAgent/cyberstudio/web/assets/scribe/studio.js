import {mountSignals} from '../cottage/signals.js';
import {objectTypes,objectLink,playable} from '../cottage/case.js';
import {mountTracks} from './tracks.js';

const {el,query}=Flow,{locale:L,icon}=CottagePlayer;
const $=id=>document.getElementById(id),tr=s=>StudioLocale.t(s);
const put=(id,t)=>{if($(id).textContent!==t)$(id).textContent=t};
const b=(text,onclick,cls='',title=text)=>el('button',{type:'button',class:cls,text,title,onclick});
const fmt=t=>{const n=Math.round(t*100);return Math.floor(n/6000)+':'+String(Math.floor(n/100)%60).padStart(2,'0')+'.'+String(n%100).padStart(2,'0')};
const range=r=>fmt(r.start)+' – '+fmt(r.end);
const overlaps=(a,b)=>a.start<b.end&&b.start<a.end;
const current=(rows,t)=>rows.find(r=>r.start<=t&&r.end>t);
const sideName=i=>i===0?L('左手','Left'):L('右手','Right');
const sites=['拇指','食指','中指','无名指','小指','掌内侧','掌心','掌外侧','掌缘','掌根','拇指根部'];
const site=i=>L(sites[i%11],Flow.siteName(i%11));
const phase=k=>({touch:L('接触','Touch'),stable:L('稳定','Stable'),release:L('松开','Release'),free:L('未接触','Free')})[k];
const verbs={release:'松开',step_back:'退后',tilt:'倾斜',align:'对齐',turn:'转动',adjust:'调整',press:'按压',raise:'举起',aim:'对准',lift:'提起',light:'点燃',approach:'靠近',steady:'稳住',move:'移动',position:'定位',squeeze:'捏紧',transfer:'交接',pull:'拉动',fit:'安装',lean:'俯身',apply:'涂抹',loosen:'放松',pause:'停顿',pick_up:'拿起',grasp:'抓握',carry:'搬运',withdraw:'收回',return:'放回',replace:'放回',touch:'触碰',ease:'减力',hold:'握持',reach:'伸手',cover:'盖上',reposition:'调整位置',lower:'放低',place:'放置',handle:'操作',receive:'接过',support:'托住'};
const verb=r=>r?L(verbs[r.verb]||tr(r.verb),r.verb.replaceAll('_',' ')):'';
const tag=(name,cls)=>el('span',{class:cls,text:name});
const en=t=>String(t).replace(/^./,c=>c.toUpperCase());
const sides=['left','right'];

export async function mount(api){
 const [words,contacts,changes]=await Promise.all(['words','contacts','signal-changes'].map(id=>Flow.json('/assets/scribe/scribe-'+id+'.json')));
 const {chapters,seg}=api;
 const hands=sides.map(key=>words[key]);
 const events=sides.flatMap(h=>Flow.SITES.map(k=>contacts.hands[h][k]));
 const phases=events.map(rows=>rows.flatMap(r=>r.phases));
 const state=(i,t)=>current(phases[i],t)?.state||'free';
 const pins=seg.episodes.find(e=>e.id===seg.chained);
 const step=seg.step_s;
 const clamp=t=>Math.min(Math.max(0,t),seg.duration_s-.00001);
 const sample=ScribeCapture.frameOf;
 // Compare the same portion of the two original annotations. Show only
 // timestamped transitions from the glove annotation, grouped by hand.
 function changesWithin(r,v){
   const start=Math.max(r.start,v.start,activeChapter.start),end=Math.min(r.end,v.end,activeChapter.end);
   const byTime=new Map();
   phases.forEach((rows,i)=>rows.forEach(p=>{
     if(p.start<start-.0005||p.start>=end-.0005)return;
     const side=Math.floor(i/11),key=[p.start,side,p.state].join('/');
     if(!byTime.has(key))byTime.set(key,{t:p.start,side,kind:p.state,pads:[]});
     byTime.get(key).pads.push(i);
   }));
   return [...byTime.values()].sort((a,b)=>a.t-b.t).map(e=>({
     t:e.t,label:sideName(e.side)+' · '+e.pads.map(site).join(L('、',', '))+' · '+phase(e.kind)
   }));
 }
 // A verbal boundary and a pad transition are independent annotations.
 const extra=words.actions.slice(1).filter(a=>!words.vision.some(v=>Math.abs(v.start-a.start)<.0005)).map(r=>r.start);
 const clipById=id=>seg.episodes.find(e=>e.id===id);
 const initialClip=clipById(query.get('clip')),reference=location.hash==='#reference';
 let selected=-1,signals,activeChapter,now=0,wordKey='',handKey='',lastFrame=-1,tab='steps',filter=-1,global=false,selectedClip=initialClip,caption=true,marks=true,expanded=null;
 if(initialClip||query.get('list')==='touch'||location.hash==='#clips')tab='clips';
 const active=new Set(['touch']);
 if(!query.has('layers')||api.channels.has('hands'))active.add('hands');
 marks=active.has('hands');
 const tracks=mountTracks({api,words,phases,events,changes,extra,site,phase,sideName,fmt,range,verb,state,sample,step,clamp,select});
 function select(i){signals.select(i)}
 function updatePad(i){
   selected=i;
   if(i>=0){active.add('hands');marks=true;if(signals)api.channels.add('touch')}
   api.pad(i);
   handKey='';tracks.pick(i);drawContacts();updateTools();
   if(signals)signals.refresh();
 }
 function drawMarkers(ctx,landmarks,frame,pick){
   if(!active.has('hands'))return;
   const colors=['#ffb24e','#69caff'];
   for(const side of [0,1]){
     const at=j=>{
       const k=2*(frame*42+side*21+j);
       return landmarks[k]===-32768?null:[landmarks[k]/16,landmarks[k+1]/16];
     };
     for(let k=0;k<5;k++){
       const i=side*11+k,s=state(i,now),p=at(4*(k+1));
       if(!p||!(i===pick||marks&&s!=='free'))continue;
       ctx.save();
       ctx.beginPath();ctx.arc(...p,i===pick?14:9,0,2*Math.PI);
       ctx.fillStyle=s==='free'?'#ffffff18':colors[side]+'75';ctx.fill();
       ctx.strokeStyle=i===pick?'#fff':s==='release'?'#ff8796':colors[side];
       ctx.lineWidth=i===pick?4:2.5;ctx.stroke();ctx.restore();
     }
     // The capture has finger tips and a wrist, but no per-pad palm pixel coordinates.
     if(Math.floor(pick/11)===side&&pick%11>=5){
       const outline=[0,5,9,13,17].map(at);
       if(outline.every(Boolean)){
         ctx.save();ctx.beginPath();outline.forEach(p=>ctx.lineTo(...p));ctx.closePath();
         ctx.strokeStyle='#fff';ctx.lineWidth=3;ctx.setLineDash([6,4]);ctx.stroke();ctx.restore();
       }
     }
   }
 }
 function tools(){
   const host=$('view-actions');
   const options=[
    ['hands',L('关键点','Hands'),()=>{if(active.has('hands')){active.delete('hands');marks=false}else active.add('hands');signals.refresh()}],
    ['marks',L('接触标记','Contacts'),()=>{marks=!marks;if(marks)active.add('hands');signals.refresh()}],
    ['caption',L('字幕','Captions'),()=>{caption=!caption}]
   ];
   host.replaceChildren(...options.map(([key,text,run])=>{
     const node=b(text,()=>{run();updateTools();if(key!=='caption'){
       if(active.has('hands'))api.channels.add('hands');else api.channels.delete('hands');api.sync()
     }},'toggle');node.dataset.option=key;return node;
   }));
   updateTools();
 }
 function updateTools(){
   for(const node of $('view-actions').children){
     const id=node.dataset.option;
     node.setAttribute('aria-pressed',String(id==='marks'?marks:id==='caption'?caption:active.has(id)));
   }
   $('captions').hidden=!caption;
 }
 function drawComparison(){
   const visual=current(words.vision,now),joint=current(words.actions,now);
   const key=activeChapter.n+'/'+words.vision.indexOf(visual)+'/'+words.actions.indexOf(joint);
   if(key===wordKey)return;
   wordKey=key;
   if(!visual||!joint){$('compare').replaceChildren();return}
   const parts=words.actions.filter(a=>overlaps(a,visual));

   const same=visual.label===joint.label&&visual.verb===joint.verb;
   const card=(r,name,kind,text)=>{
     const box=el('div',{class:'semantic '+kind},[
       el('div',{class:'sem-top'},[tag(name,'modality'),tag(en(verb(r)),'verb'),tag((r.end-r.start).toFixed(2)+' s','length')]),
       el('p',{text}),b(range(r),()=>api.jump(r.start+.001),'time-link',L('定位到标注起点','Seek to label start'))
     ]);
     if(kind==='joint'){
       const cues=changesWithin(r,visual);
       if(same){
         const n=parts.indexOf(joint)+1;
         const note=parts.length>1?L('同一动作描述 · 第 '+n+' / '+parts.length+' 段','Same description · '+n+' of '+parts.length):L('两种标注的动作描述相同','Both labels describe the same action');
         const line=box.querySelector('p');
         line.className='matched';line.textContent=note;line.title=text;
       }
       for(const cue of cues.slice(0,same?2:1)){
         const event=b('',()=>api.jump(cue.t+.001),'example-event',L('定位到这次接触变化','Seek to this contact change'));
         event.append(tag('↳ '+fmt(cue.t),'when'),tag(cue.label,''));
         box.querySelector('.time-link').before(event);
       }
     }
     box.dataset.start=r.start;box.dataset.end=r.end;return box;
   };
   const band=el('div',{class:'breakdown'});
   for(const r of parts){
     const n=b('',()=>api.jump(Math.max(r.start,visual.start)+.001),'chunk',en(verb(r))+' · '+range(r)+'\n'+tr(r.label));
     n.style.flexGrow=Math.min(visual.end,r.end)-Math.max(visual.start,r.start);
     n.setAttribute('aria-label',n.title);n.setAttribute('aria-current',String(r===joint));band.append(n);
   }
   const counts=L('这段视觉标注对应 '+parts.length+' 段联合标注','This visual label overlaps '+parts.length+' combined label'+(parts.length===1?'':'s'));
   $('compare').replaceChildren(
     el('div',{class:'sem-header'},[el('h3',{text:L('动作语义对比','Action comparison')}),tag('1 → '+parts.length,'ratio')]),
     card(visual,L('仅视觉','Vision'),'vision',tr(visual.label)),
     card(joint,L('视觉 + 触觉','Vision + touch'),'joint',tr(joint.label)),
     el('div',{class:'division'},[tag(counts,'explain'),band])
   );
 }
 function drawContacts(){
   const rows=hands.map(r=>current(r,now)),states=events.map((_,i)=>state(i,now));
   const k=rows.map((r,j)=>hands[j].indexOf(r)).join()+'|'+states.join()+'|'+selected;
   if(k===handKey)return;
   handKey=k;
   $('contacts').replaceChildren();$('captions').replaceChildren();
   rows.forEach((r,s)=>{
     const chips=el('div',{class:'contact-chips'});
     for(let i=s*11;i<(s+1)*11;i++){
       const pad=$('palms').querySelectorAll('.site')[i];
       if(pad){pad.dataset.phase=states[i];pad.title=sideName(s)+' · '+site(i)+' · '+phase(states[i]);}
       if(states[i]==='free')continue;
       const node=b(site(i)+' · '+phase(states[i]),()=>select(i),'event '+states[i]);
       node.setAttribute('aria-pressed',String(selected===i));chips.append(node);
     }
     if(!chips.children.length)chips.append(tag(L('无接触','No contact'),'quiet'));
     const name=sideName(s),desc=r?tr(r.label):L('此刻无手部动作标注','No hand label at this time');
     $('contacts').append(el('section',{class:'reading-hand '+sides[s]},[
       el('div',{class:'hand-line'},[tag(name,'side-name'),r?tag(en(verb(r)),'verb'):null]),el('p',{text:desc}),chips
     ]));
     if(r)$('captions').append(el('div',{class:sides[s]},[tag(name,'side-name'),tag(desc,'line')]));
   });

 }
 function sidebar(c){
   $('context').replaceChildren();
   const involved=el('div',{id:'involved'},c.objects.map(k=>{
     const name=L(...objectTypes[k].slice(0,2));
     return playable[k]?el('a',{href:objectLink(k),text:name+' ↗',title:L('在物体库中操作','Try in the object library')}):el('span',{text:name});
   }));
   const simulation=el('a',{class:'replay',href:'/mimic#step-'+c.n},[el('i',{html:icon('play')}),tag(api.title(c),'replay-label'),tag(c.policy?L('策略回放','Policy'):L('规划动画','Plan'),c.policy?'':'planning')]);
   $('context').append(el('h3',{text:L('操作物体','Objects')}),involved,el('h3',{text:L('机器人仿真','Simulation')}),simulation);
   if(pins&&overlaps(c,pins))$('context').append(b(L('三指捏取 · 仿真对照 ↗','Three-finger pinch · Compare ↗'),openExample,'example-link'));
 }
 function render(){
   const heading=document.querySelector('#viewbar .vb-stage span');
   heading.dataset.noI18n='';
   heading.textContent=L('动作标注','Annotations');
   if(!signals){
     signals=mountSignals($('layers'),active,{standalonePose:true,onselect:updatePad,loaded:tracks.load,draw:drawMarkers});
     if(api.initialPad>=0)signals.select(api.initialPad);
   }else signals.render();
   put('contact-title',L('双手接触','Hand contact'));
   put('pose-title',L('三维姿态','3D pose'));
   put('channel-count',L('22 路采集信号','22 channels'));
   $('body-view').querySelector('canvas').setAttribute('aria-label',L('三维姿态，拖动旋转','3D pose, drag to rotate'));
   $('raw-fold').querySelector('summary').textContent=L('标注详情','Annotation details');
   $('facts').replaceChildren(...[[L('录制子任务','Subtasks'),seg.subtasks.length],[L('接触片段','Contacts'),seg.episodes.length],[L('仅视觉','Vision'),words.vision.length],[L('视觉 + 触觉','Vision + touch'),words.actions.length]].map(([a,v])=>el('div',{},[tag(a,''),tag(v,'')])));
   tools();renderDirectory();tracks.render();
   wordKey=handKey='';activeChapter=null;
   if(reference&&!$('example').open&&!$('example').dataset.seen)openExample();
 }


 // The six marks summarize contact anywhere in the visible interval.
 // The palm mark groups sites 5–10. All eleven sites remain available by name.
 function padLegend(){
   const keys=L(['拇','食','中','环','小','掌'],['T','I','M','R','L','P']);
   const labels=[...sites.slice(0,5).map((_,i)=>site(i)),L('手掌','Palm')];
   return el('div',{id:'pad-legend',title:L('亮起表示片段内曾接触','Lit when contact occurs during the clip')},[
     tag(L('片段内接触','Contact sites'),''),
     el('span',{class:'pad-strip'},keys.map((key,i)=>el('span',{text:key,title:labels[i]})))
   ]);
 }
 function padSummary(ids){
   const fingers=ids.filter(i=>i<5),palm=ids.filter(i=>i>=5);
   const names=indices=>indices.map(site).join(L('、',', '));
   const fingerText=fingers.length===5?L('五指','All fingers'):
     fingers.length>2?L(fingers.length+' 指',fingers.length+' fingers'):names(fingers);
   const palmText=palm.length>1?L('掌部 '+palm.length+' 处',palm.length+' palm sites'):names(palm);
   const summary=[fingerText,palmText].filter(Boolean).join(' · ');
   const groups=[0,1,2,3,4].map(i=>ids.includes(i)).concat(palm.length>0);
   const strip=el('span',{class:'pad-strip','aria-hidden':'true'},groups.map((lit,i)=>
     el('i',{class:lit?'lit-pad':'',title:i<5?site(i):names(palm)||L('手掌','Palm')})));
   const full=names(ids);
   let info=tag(summary,'pads');
   if(fingers.length>2||palm.length>1){
     const rows=[];
     for(const [key,indices] of [[L('手指','Fingers'),fingers],[L('掌部','Palm'),palm]]){
       if(indices.length)rows.push(el('div',{},[tag(key,'pad-group'),el('span',{class:'pad-points'},indices.map(i=>tag(site(i),'')))]));
     }
     info=el('details',{class:'pad-info'},[
       el('summary',{title:full},[tag(summary,'pads')]),...rows
     ]);
   }
   return {strip,info,full};
 }
 function renderDirectory(){
   const directory=$('directory');
   const header=el('div',{class:'tabs'},[['steps',L('操作目录','Actions')],['clips',L('接触片段','Contacts')]].map(([id,text])=>{
     const n=b(text,()=>{tab=id;displayTab();api.sync()},'bin');n.dataset.tab=id;return n;
   }));
   directory.prepend(header);
   directory.append(el('div',{id:'clip-filter'}),padLegend(),el('div',{id:'clips'}));
   for(const n of $('segs').querySelectorAll('.chapter')){
     const c=chapters[+n.dataset.step-1];
     const toggle=b('⌄',()=>expand(c),'sub-toggle',L('展开动作标注','Show action labels'));
     toggle.dataset.expand=c.n;toggle.setAttribute('aria-expanded','false');
     n.after(toggle);
     const wrapper=el('div',{class:'chapter-row'});n.before(wrapper);wrapper.append(n,toggle);
   }
   const saved=expanded;expanded=null;
   if(saved)expand(saved);
   displayTab();
 }
 function expand(c){
   $('fine-actions')?.remove();
   for(const n of document.querySelectorAll('.sub-toggle'))n.setAttribute('aria-expanded','false');
   expanded=expanded===c?null:c;
   if(!expanded)return;
   const n=document.querySelector('[data-expand="'+c.n+'"]');
   n.setAttribute('aria-expanded','true');
   const box=el('div',{id:'fine-actions'});
   for(const action of words.actions.filter(r=>Math.min(c.end,r.end)-Math.max(c.start,r.start)>.0005)){
     const t=Math.max(c.start,action.start);
     const node=b('',()=>api.jump(t+.0005),'fine-action',tr(action.label));
     node.append(tag(fmt(t),'when'),tag(en(verb(action)),'fine-verb'),tag(tr(action.label),'fine-desc'));
     node.dataset.start=action.start;node.dataset.end=action.end;
     box.append(node);
   }
   n.parentElement.after(box);markList();
 }
 function displayTab(){
   for(const n of document.querySelectorAll('.bin'))n.setAttribute('aria-pressed',String(n.dataset.tab===tab));
   $('segs').hidden=tab!=='steps';$('clips').hidden=$('pad-legend').hidden=$('clip-filter').hidden=tab!=='clips';
   const header=$('directory').querySelector('.chapter-head');
   header.querySelector('h3').textContent=tab==='clips'?L('接触片段','Contacts'):L('操作片段','Chapters');
   header.querySelector('small').textContent=tab==='clips'?'':String(chapters.length);
   if(tab==='clips')drawClips();
   else requestAnimationFrame(()=>{
     const list=$('segs'),item=list.querySelector('.chapter[aria-current=true]');
     if(!item)return;
     const a=item.getBoundingClientRect(),r=list.getBoundingClientRect();
     if(a.y<r.y||a.bottom>r.bottom)list.scrollTop+=a.y-r.y-(r.height-a.height)/2;
   });
 }
 function playClip(r,c){
   const start=Math.max(r.start,c?.start??0),end=Math.min(r.end,c?.end??seg.duration_s);
   const short=end-start<1.0;
   selectedClip=r;
   api.setRate(short ? Math.min(api.rate(),.5) : api.rate());
   api.focus(Math.max(c?.start??0,start-(short?1:0)),Math.min(c?.end??seg.duration_s,end+(short?1:0)));
 }
 function drawClips(){
   if(!activeChapter)return;
   const c=global?null:activeChapter;
   const filters=$('clip-filter'),box=$('clips');
   filters.replaceChildren();
   const scope=el('select',{'aria-label':L('片段范围','Clip range')},[new Option(L('当前操作','Current action'),'current'),new Option(L('整段录像','Entire recording'),'all')]);
   scope.value=global?'all':'current';scope.onchange=()=>{global=scope.value==='all';drawClips()};
   filters.append(scope);
   for(const side of [-1,0,1]){
     const n=b(side===-1?L('全部','Both'):sideName(side),()=>{filter=side;drawClips()});
     n.setAttribute('aria-pressed',String(filter===side));filters.append(n);
   }
   box.replaceChildren();
   for(const r of seg.episodes){
     const side=sides.indexOf(r.hand);
     if((c&&!overlaps(r,c))||(filter>=0&&side!==filter))continue;
     const start=c?Math.max(c.start,r.start):r.start,end=c?Math.min(c.end,r.end):r.end;
     const names=chapters.filter(ch=>overlaps(ch,{start,end})).map(api.title);
     const ids=events.slice(side*11,side*11+11).flatMap((rows,i)=>rows.some(x=>overlaps(x,{start,end}))?[i]:[]);
     const {strip,info,full}=padSummary(ids);
     const action=names.length>1?names[0]+' → '+names.at(-1):names[0];
     const clip=b('',()=>playClip(r,c),'contact-row '+r.hand,L('完整接触区间 ','Full contact ')+range(r));
     clip.dataset.id=r.id;
     clip.setAttribute('aria-label',[sideName(side),action,range({start,end}),full].join(' · '));
     clip.append(el('span',{class:'clip-top'},[tag(sideName(side),'side-name'),tag((end-start).toFixed(2)+' s','when'),strip]),
       el('span',{class:'clip-action'},[el('b',{text:action}),tag(range({start,end}),'when')]));
     if(end-start<1)clip.append(tag(L('含前后画面','With context')+' · '+Math.min(.5,api.rate())+'×','short'));
     if(!info.matches('details'))clip.append(info);
     box.append(el('div',{class:'clip-card'},[clip,info.matches('details')?info:null]));
   }
   $('directory').querySelector('.chapter-head small').textContent=String(box.children.length);
   if(!box.children.length)box.append(el('p',{text:L('此范围没有对应的接触片段','No contacts in this range')}));
   markList();
 }
 function markList(){
   for(const n of document.querySelectorAll('#fine-actions button'))n.setAttribute('aria-current',String(now>=+n.dataset.start&&now<+n.dataset.end));
   if(tab==='clips')for(const n of $('clips').querySelectorAll('.contact-row')){
     const r=clipById(n.dataset.id);
     n.setAttribute('aria-current',String(!!r&&now>=r.start-.000001&&now<r.end));
     n.classList.toggle('chosen',!!r&&r===selectedClip&&!!api.clip);
   }
 }
 async function openExample(){
   const d=$('example');
   d.dataset.seen='yes';
   api.pause();
   d.replaceChildren();
   const close=b('×',()=>d.close(),'close',L('关闭','Close'));
   d.append(close,el('h2',{text:L('三指捏取 · 仿真对照','Three-finger pinch comparison')}));
   d.showModal();
   try{
     const [ref,sim]=await Promise.all(['reference','sim'].map(k=>Flow.json('/assets/scribe/scribe-'+k+'.json')));
     const report=ref.report;
     const cr=report.registration.contact_registration;
     const outcome=ref.replay.outcome;
     const [start,end]=sim.window_s;
     d.append(el('p',{text:L('左手手套记录与 CyberDex 仿真 · 取出底座','Left glove and CyberDex simulation · Remove the base')}),
       el('div',{class:'phases'},ref.phases.map(p=>b(tr(p.name),()=>{d.close();api.jump(p.s[0])},'',p.s.join(' – ')+' s'))));
     for(const [i,r] of sim.rows.entries()){
       const row=el('div',{class:'match'},[tag(i<5?site(i):L('手掌','Palm'),'')]);
       const bar=el('div');
       for(const k of ['glove','sim'])for(const [a,z] of r[k]){
         const node=b('',()=>{d.close();api.jump(a)},k,(k==='glove'?L('手套','Glove'):L('仿真','Sim'))+' · '+range({start:a,end:z}));
         node.style.left=(a-start)/(end-start)*100+'%';node.style.width=(z-a)/(end-start)*100+'%';bar.append(node);
       }
       row.append(bar);d.append(row);
     }
     d.append(el('p',{text:L('橙色为手套接触，蓝色为仿真接触。','Orange shows glove contact. Blue shows simulated contact.')}),
       !outcome.lifted?el('p',{text:L('本次 CyberDex 仿真中，手指接触到底座，底座未被提起。','In this CyberDex simulation the fingers touched the base without lifting it.')}):'',
       el('details',{},[el('summary',{text:L('接触和对齐误差','Contact and alignment')}),el('p',{text:L('接触一致度（仅位置 → 加入触觉）','Contact agreement (position → with touch)')+' '+report.contact_plan_match.plain.toFixed(2)+' → '+report.contact_plan_match.tactile.toFixed(2)}),
       el('p',{text:L('捏取角度误差中位数','Median angular error')+' '+report.pinch_off_axis_deg.plain_median+'° → '+report.pinch_off_axis_deg.tactile_median+'°'}),
       el('p',{text:L('物体对齐倾角','Object tilt')+' '+cr.tilt_from_flat_deg.published+'° → '+cr.tilt_from_flat_deg.from_touch+'°'}),
       el('p',{text:L('轨迹对齐残差中位数','Median registration residual')+' '+report.registration.residual_median_mm+' mm'}),
       el('p',{text:L('指尖最大偏移','Max fingertip drift')+' '+Math.max(...report.fingertip_error_mm.tactile_max).toFixed(1)+' mm'})]),
       el('a',{href:'/mimic#pinch',text:L('查看三指捏取回放 →','Pinch replay →')}),el('a',{href:'/pinch',text:L('在 Physics 查看 Wuji Hand 2.2 →','Wuji Hand 2.2 in Physics →')}));
   }catch{d.append(el('p',{text:L('对照数据未能载入。','Could not load the comparison.')}))}
   d.onclose=()=>{if(location.hash==='#reference')history.replaceState(history.state,'',location.pathname+location.search)};
 }
 function update(t,c,force){
   now=clamp(t);
   if(activeChapter!==c){
     activeChapter=c;sidebar(c);
     if(expanded&&expanded!==c&&api.playing())expand(c);
     if(tab==='clips'&&!global)drawClips();
     else if(tab==='clips'&&!$('clips').children.length)drawClips();
   }
   const frame=sample(now);
   if(frame!==lastFrame||force||!wordKey){
     lastFrame=frame;signals.update(now);drawComparison();drawContacts();tracks.draw(now,force);markList();
   }
 }
 function initial(t){
   if(query.has('t'))return t;
   if(initialClip)return initialClip.start+.001;
   if(reference&&pins)return pins.start+.05;
   return t;
 }
 function writeURL(url){
   if(tab==='clips')url.searchParams.set('list','touch');else url.searchParams.delete('list');
   if(selectedClip&&tab==='clips'&&(api.clip||(now>=selectedClip.start-.000001&&now<selectedClip.end)))url.searchParams.set('clip',selectedClip.id);
   else url.searchParams.delete('clip');
 }
 return {render,update,initial,writeURL};
}
