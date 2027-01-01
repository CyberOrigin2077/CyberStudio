const {el}=Flow,{locale:L}=CottagePlayer;
const $=id=>document.getElementById(id);
const sideColor=['#ffb253','#65c4ff'],colors=['#94beff','#56e9a7',...sideColor];
const button=(text,onclick,cls='')=>el('button',{type:'button',text,onclick,class:cls});
const get=(arr,t)=>arr.find(r=>t>=r.start&&t<r.end);
const spans=[6,12,30];
export function mountTracks({api,words,phases,events,changes,extra,site,phase,sideName,fmt,range,verb,state,sample,step,clamp,select}){
 // Labels shorten the F501 subtask descriptions only. Timing comes from
 // the annotation stream, independently of the 22 navigation chapters.
 const taskNames=[
   ['接听电话','Handle the phone'],['拿起点火枪','Pick up the lighter'],
   ['点燃蜡烛 · 第一轮','Light candles · 1'],['点燃蜡烛 · 第二轮','Light candles · 2'],
   ['点燃蜡烛 · 第三轮','Light candles · 3'],['放下点火枪','Set down the lighter'],
   ['拉开椅子','Pull out the chair'],['拿起礼盒','Lift the gift box'],
   ['调整礼盒位置','Reposition the box'],['开启胶枪','Turn on the glue gun'],
   ['拉近礼盒并开盖','Pull the box closer and open it'],['取出零件并移开空盒','Unpack and move the box aside'],
   ['胶枪靠近树身','Bring the glue gun to the tree'],['安装树顶装饰','Attach the topper'],
   ['枪嘴对准底座','Aim at the base'],['连接树身和底座','Fit the tree to the base'],
   ['拉近空盒','Pull the box closer'],['小树装盒','Pack the tree'],
   ['合盖并搬运礼盒','Close and move the box'],['双手交接酒瓶','Pass the bottle'],
   ['点火枪移近蛋糕并放回','Move the lighter to the cake and back'],
   ['关闭胶枪','Turn off the glue gun'],['在桌旁转身','Turn beside the table']
 ];
 const taskLabel=r=>{const names=taskNames[words.steps.indexOf(r)];return names?L(...names):StudioLocale.t(r.label)};
 const panel=$('analysis');
 let span=12,details=false,pick=-1,raw,now=0,canvas,ctx,holder,tip,rows=[],labels=[],origin=0,scale=0,offset=98,width=0,drag=null;
 const axis=26,pad=4;
 const phasesText=(s,t)=>phases.slice(s*11,s*11+11).map((ps,k)=>{
   const p=get(ps,t);return p?site(k)+' · '+phase(p.state):'';
 }).filter(Boolean).join('  ');
 const targets=()=>pick<0?extra:events[pick].map(e=>e.start);
 function adjacent(d){
   const items=targets();
   return d===1?items.find(t=>t>now+.001):items.findLast(t=>t<now-.001);
 }
 function jump(d){
   const t=adjacent(d);
   if(t!=null)api.jump(t+.001);
 }
 function render(){
   const expanded=panel.classList.contains('big');
   const title=el('h3',{text:L('标注时间轴','Timeline')});
   const extent=button(expanded?'↙':'⛶',()=>{panel.classList.toggle('big');render()},'enlarge');
   extent.title=expanded?L('收起时间轴','Collapse timeline'):L('放大时间轴','Expand timeline');
   extent.setAttribute('aria-label',extent.title);
   const options=el('div',{class:'ranges','aria-label':L('时间范围','Time range')});
   for(const v of spans){
     const item=button(v+L(' 秒',' s'),()=>{span=v;render()});item.setAttribute('aria-pressed',String(v===span));options.append(item);
   }
   const more=button(L('详细轨道','Details'),()=>{details=!details;render()},'more');
   more.setAttribute('aria-pressed',String(details));
   const frame=el('span',{id:'scrub-time'});
   const header=el('div',{class:'tl-head'},[title,frame,options,more,extent]);
   options.title=L('时间轴显示范围','Timeline window');
   holder=el('div',{class:'rows-scroll'});
   canvas=el('canvas',{tabindex:0,role:'slider','aria-label':L('标注时间轴','Annotation timeline'),'aria-valuemin':0,'aria-valuemax':api.seg.duration_s});
   ctx=canvas.getContext('2d');holder.append(canvas);
   tip=el('div',{class:'track-tip',hidden:''});
   const prev=button(pick<0?L('‹ 上一变化','‹ Previous change'):L('‹ 上次接触','‹ Previous contact'),()=>jump(-1));
   const next=button(pick<0?L('下一变化 ›','Next change ›'):L('下次接触 ›','Next contact ›'),()=>jump(1));
   prev.id='before-change';next.id='after-change';
   const nav=el('div',{class:'change-nav'},[prev,next]);
   const guide=el('div',{class:'track-legend'});
   if(pick>=0){
     guide.append(button(sideName(Math.floor(pick/11))+' · '+site(pick)+' ×',()=>select(pick),'pad-reset'));
   }else{
     if(details){
       for(const k of ['touch','stable','release'])guide.append(el('span',{class:'phase-key '+k,text:phase(k)}));
     }else guide.append(el('span',{class:'delta-key',text:L('联合标注新增分界','Additional boundaries')}));
   }
   const footer=el('div',{class:'tl-footer'},[guide,nav]);
   panel.replaceChildren(header,holder,footer,tip);
   labels=[L('仅视觉','Vision'),L('视觉 + 触觉','Vision + touch'),L('左手接触','Left contact'),L('右手接触','Right contact')];
   canvas.onpointermove=event=>{
     if(drag){
       api.jump(clamp(drag.t-(event.clientX-drag.x)/scale));return;
     }
     hover(event);
   };
   canvas.onpointerdown=e=>{
     if(e.button!==0)return;
     const {x,row}=coords(e);
     if(x<offset){if(row?.pad!=null){const i=row.pad;setTimeout(()=>select(i),0)}return}
     tip.hidden=true;canvas.setPointerCapture(e.pointerId);
     drag={x:e.clientX,t:now,s:scale};
     api.pause();
   };
   canvas.onpointerup=e=>{
     if(!drag)return;
     const {x,row}=coords(e);
     if(Math.abs(e.clientX-drag.x)<4){
       const t=clamp(origin+(x-offset)/scale);
       const task=row?.task&&get(words.steps,t);
       api.jump(task?task.start+.001:t);
     }
     drag=null;
   };
   canvas.onpointercancel=()=>drag=null;
   canvas.onpointerleave=()=>tip.hidden=true;
   canvas.onkeydown=e=>{
     if(['ArrowLeft','ArrowRight'].includes(e.key)){
       e.preventDefault();api.jump(clamp(now+(e.key==='ArrowRight'?step:-step)));
     }
     if(e.key==='Escape'&&expanded)extent.click();
   };
   draw(now,true);
 }
 function coords(e){
   const rect=canvas.getBoundingClientRect(),x=e.clientX-rect.left,y=e.clientY-rect.top;
   return {x,y,row:rows.find(r=>r.y<=y&&r.y+r.h>y)};
 }
 function hover(e){
   const {x,row}=coords(e);
   if(!row||x<offset){tip.hidden=true;return}
   const t=clamp(origin+(x-offset)/scale);
   let text='',sub='';
   if(row.series){
     const r=get(row.series,t);
     if(r){text=row.task?taskLabel(r):StudioLocale.t(r.label);sub=range(r)+(row.task?L(' · 点击定位起点',' · Click to go to start'):'')}
     else text=L('此刻无动作标注','No action label at this time');
   }else if(row.pad!=null){
     text=sideName(Math.floor(row.pad/11))+' · '+site(row.pad)+' · '+phase(state(row.pad,t));
     if(raw)sub=raw[24*sample(t)+2+row.pad].toFixed(4);
   }else{
     text=phasesText(row.side,t)||L('无接触','No contact');
   }
   const nearest=extra.filter(v=>Math.abs(v-t)*scale<6).sort((a,b)=>Math.abs(a-t)-Math.abs(b-t))[0];
   if(row.series===words.actions&&nearest!=null){
     const changed=phases.flatMap((a,i)=>state(i,nearest-step)!==state(i,nearest+step)?
       [sideName(Math.floor(i/11))+' '+site(i)+' · '+phase(state(i,nearest+step))]:[]);
     if(changed.length)sub=changed.join('  ');
   }
   tip.replaceChildren(el('b',{text:fmt(t)+' · '+row.name}),el('div',{text}),el('small',{text:sub}));
   tip.hidden=false;
   tip.style.left=Math.max(4,Math.min(panel.clientWidth-tip.offsetWidth-5,x-tip.offsetWidth/2))+'px';
   const y=e.clientY-panel.getBoundingClientRect().top;
   tip.style.top=(y>tip.offsetHeight+8?y-tip.offsetHeight-8:Math.min(y+10,panel.clientHeight-tip.offsetHeight-4))+'px';
 }
 const resize=new ResizeObserver(()=>draw(now,true));
 resize.observe(panel);
 function draw(t,force){
   now=t;
   if(!canvas||!holder.clientWidth)return;
   const dpr=Math.min(devicePixelRatio||1,2),w=holder.clientWidth;
   offset=w<480?77:StudioLocale.lang==='en'?111:95;
   width=w-offset-7;
   origin=Math.max(0,Math.min(api.seg.duration_s-span,t-span/2));scale=width/span;
   const px=v=>offset+(v-origin)*scale;
   const intersects=r=>r.end>origin&&r.start<origin+span;
   const available=holder.clientHeight-axis-1;
   const traceHeight=pick<0?0:Math.min(38,Math.max(23,Math.floor(available*.145)));
   const h=Math.min(details?29:Infinity,Math.max(16,Math.floor((available-traceHeight)/7)));
   let y=axis;rows=[];
   function add(row,size=h){rows.push({...row,y,h:size});y+=size}
   add({task:true,series:words.steps,name:L('任务分段','Task segments'),color:'#d3b6ff'});
   add({series:words.vision,name:labels[0],color:colors[0]});
   add({series:words.actions,name:labels[1],color:colors[1]});
   for(let s=0;s<2;s++){
     add({series:s?words.right:words.left,name:L(s?'右手动作':'左手动作',s?'Right action':'Left action'),color:sideColor[s]});
     add({side:s,name:labels[s+2],color:sideColor[s]});
   }
   if(pick>=0)add({pad:pick,signal:true,color:sideColor[Math.floor(pick/11)],name:site(pick)},traceHeight);
   if(details){
     for(let s=0;s<2;s++){
       for(let i=0;i<11;i++)add({pad:i+s*11,name:site(i),color:sideColor[s]},24);
     }
   }
   if(canvas.width!==Math.round(w*dpr)||canvas.height!==Math.round(y*dpr)){
     canvas.style.height=y+'px';canvas.width=Math.round(w*dpr);canvas.height=Math.round(y*dpr);
   }
   ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,w,y);
   const font=w<480?10:h<21?11:12;
   function text(value,x,y,c,style=font+'px Inter, sans-serif'){
     ctx.fillStyle=c;ctx.font=style;ctx.textBaseline='middle';ctx.fillText(value,x,y);
   }
   const delta=span===30?5:span===12?2:1;
   for(let k=Math.ceil(origin/delta)*delta;k<=origin+span;k+=delta){
     const x=px(k);
     ctx.fillStyle='#ffffff13';ctx.fillRect(x,19,1,y-19);
     if(x<w-29&&x>=offset+10)text(fmt(k).split('.')[0],x-13,12,'#94a49c','10px monospace');
   }
   function rect(a,z,top,size,c,radius=3){
     const x=px(Math.max(a,origin)),end=px(Math.min(z,origin+span)),width=Math.max(1,end-x-1.4);
     ctx.fillStyle=c;ctx.beginPath();ctx.roundRect(x,top,width,size,Math.min(radius,width/2));ctx.fill();
     return {x,width};
   }
   for(const row of rows){
     const {name,y,h,color,series}=row,mid=y+h/2;
     ctx.fillStyle='#ffffff09';ctx.fillRect(offset,y+2,width,h-pad);
     text(name,2,mid,color);
     if(series){
       for(const r of series){
         if(!intersects(r))continue;
         const here=r.start<=t&&t<r.end;
         const {x,width}=rect(r.start,r.end,y+2,h-pad,color+(here?'55':'25'));
         if(here){ctx.strokeStyle=color;ctx.strokeRect(x+.5,y+2.5,Math.max(1,width-1),h-pad-1)}
         ctx.font=font+'px Inter, sans-serif';
         const caption=row.task?taskLabel(r):verb(r);
         if(width>ctx.measureText(caption).width+10||row.task&&width>45){
           ctx.save();ctx.beginPath();ctx.rect(x+3,y+2,width-6,h-pad);ctx.clip();
           let shown=caption;
           while(shown.length&&ctx.measureText(shown+(shown===caption?'':'…')).width>width-10)shown=shown.slice(0,-1);
           text(shown+(shown===caption?'':'…'),x+6,mid,here?'#fff':color);ctx.restore();
         }
       }
       if(series===words.actions)for(const a of extra){
         if(a<origin||a>=origin+span)continue;
         ctx.fillStyle='#71f1b0';ctx.beginPath();ctx.moveTo(px(a)-3,y+1);ctx.lineTo(px(a)+3,y+1);ctx.lineTo(px(a),y+6);ctx.fill();
       }
     }else if(row.signal){
       if(!raw)continue;
       const start=sample(origin),end=sample(origin+span),ch=2+row.pad;
       let peak=.0001;
       for(let i=start;i<=end;i++)peak=Math.max(peak,raw[i*24+ch]);
       ctx.beginPath();ctx.strokeStyle=color;ctx.lineWidth=1.6;
       for(let i=start;i<=end;i++){
         const x=Math.max(offset,px(i*step)),v=y+h-5-(h-12)*raw[i*24+ch]/peak;
         if(i===start)ctx.moveTo(x,v);else ctx.lineTo(x,v);
       }
       ctx.stroke();ctx.lineWidth=1;
     }else if(row.pad!=null){
       for(const r of phases[row.pad]){
         if(intersects(r))rect(r.start,r.end,y+4,h-8,r.state==='touch'?'#f3edcc':r.state==='release'?'#ff8596':color,1);
       }
     }else{
       for(const r of api.seg.episodes)if(r.hand===['left','right'][row.side]&&intersects(r))rect(r.start,r.end,y+2,h-pad,color+'24');
       const frameStart=sample(origin),frameEnd=sample(origin+span);
       if(raw){
         const stepX=Math.max(1,Math.floor((frameEnd-frameStart)/width));
         ctx.beginPath();ctx.strokeStyle=color;ctx.lineWidth=1.5;
         for(let i=frameStart;i<=frameEnd;i+=stepX){
           const x=Math.max(offset,px(i*step)),v=y+h-5-(h-10)*Math.min(1,raw[i*24+row.side]/1.5);
           if(i===frameStart)ctx.moveTo(x,v);else ctx.lineTo(x,v);
         }
         ctx.stroke();ctx.lineWidth=1;
       }
       for(const change of changes[['left','right'][row.side]]){
         const x=px(change.frame*step);if(x>=offset&&x<offset+width){ctx.fillStyle=color;ctx.fillRect(x,y+3,1.5,4)}
       }
     }
   }
   // Carry task boundaries through the aligned semantic and touch tracks.
   ctx.save();ctx.setLineDash([3,4]);ctx.strokeStyle='#d3b6ff70';
   for(const task of words.steps){
     if(task.start<=origin||task.start>=origin+span)continue;
     const edge=px(task.start);
     ctx.beginPath();ctx.moveTo(edge,axis);ctx.lineTo(edge,y);ctx.stroke();
   }
   ctx.restore();
   const x=px(t);
   ctx.fillStyle='#f6f9ee';ctx.fillRect(x-.7,20,1.4,y-20);
   ctx.beginPath();ctx.arc(x,21,3.5,0,2*Math.PI);ctx.fill();
   $('scrub-time').textContent=fmt(t);
   canvas.setAttribute('aria-valuenow',t.toFixed(3));
   $('before-change').disabled=adjacent(-1)==null;
   $('after-change').disabled=adjacent(1)==null;
 }
 return {render,draw,load(values){raw=values;draw(now,true)},pick(i){pick=i;render()}};
}
