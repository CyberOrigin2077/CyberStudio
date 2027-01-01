// One capture frame per frame of ego_full.mp4. The 2D tracks and glove block
// use the layout read by ScribePanel and tools/pipeline/f501.py.
const {el,siteName}=Flow, {locale:L}=CottagePlayer;
const {FRAMES,frameOf,PADS,bin}=ScribeCapture;
const $=id=>document.getElementById(id);
const areas=['拇指','食指','中指','无名指','小指','掌内侧','掌心','掌外侧','掌缘','掌根','拇指根部'];
const label=i=>L(i<11?'左手':'右手',i<11?'Left':'Right')+' · '+L(areas[i%11],siteName(i%11));
const channels={
 body:['身体姿态','Body pose','22 个关节','22 joints','M12 8v8m-8-7 8 2 8-2M8 21l4-6 4 6M14.5 4.5a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0'],
 hands:['双手关键点','Hand landmarks','每手 21 个','21 per hand','M7 13V5a1.6 1.6 0 1 1 3 0v5-7a1.5 1.5 0 1 1 3 0v7-5a1.5 1.5 0 1 1 3 0v6-3a1.5 1.5 0 0 1 3 0v7a7 7 0 0 1-12.4 4L3 13q-.7-2.5 1.5-2Z'],
 touch:['触觉','Touch','每手 11 个测点','11 pads per hand','M2 12h5l3-8 4 16 3-8h5']
};
export function mountSignals(host,active,hooks={}){
 const canvas=$('overlay'),ctx=canvas.getContext('2d'),pose=$('body-view'),model=pose.querySelector('canvas'),gloves=$('touch-view');
 let body,hands,touch,worker,ready=false,busy=false,frame=-1,selected=-1,yaw=.76,lastPose='',unavailable=false;
 const pads=[],totals=[],blocked=new Set(),dataButtons={};
 const write=(n,v)=>{if(n.textContent!==v)n.textContent=v};
 function prepare(){
   const offset=FRAMES*22*4;
   bin('/assets/scribe/f501-body-signals.bin',offset+FRAMES*24*4).then(buffer=>{
     body=new Int16Array(buffer,0,FRAMES*44);touch=new Float32Array(buffer,offset);hooks.loaded?.(touch);refresh();
   }).catch(()=>{blocked.add('body');blocked.add('touch');render()});
   bin('/assets/scribe/ego_hands.bin',FRAMES*42*4).then(buffer=>{
     hands=new Int16Array(buffer);refresh();
   }).catch(()=>{blocked.add('hands');render()});
 }
 function requestPose(){
   if(!ready||busy||pose.hidden||frame<0||lastPose===frame+'/'+yaw)return;
   lastPose=frame+'/'+yaw;busy=true;
   worker.postMessage({frame,yaw,width:model.width,height:model.height});
 }
 function initPose(){
   if(worker||unavailable)return;
   function fail(){unavailable=true;pose.hidden=true;worker?.terminate()}
   try{worker=new Worker('/assets/scribe/smplx-worker.js')}catch{fail();return}
   worker.onerror=fail;
   worker.onmessage=({data})=>{
     if(data===false){fail();return}
     ready=true;busy=false;
     if(data)model.getContext('2d').putImageData(data.image,0,0);
     requestPose();
   };
   if(hooks.standalonePose){
     new ResizeObserver(([{contentRect:r}])=>{
       if(!r.width||!r.height)return;
       const k=Math.min(devicePixelRatio||1,2,600/Math.max(r.width,r.height));
       model.width=Math.round(r.width*k);model.height=Math.round(r.height*k);
       lastPose='';requestPose();
     }).observe(model);
   }
   worker.postMessage(FRAMES);
 }
 let px;
 model.onpointerdown=e=>{model.setPointerCapture(e.pointerId);px=e.clientX};
 model.onpointermove=e=>{if(!model.hasPointerCapture(e.pointerId))return;yaw+=(e.clientX-px)*.015;px=e.clientX;requestPose()};
 for(const side of [0,1]){
   const palm=el('div',{class:'palm'},[el('img',{src:'/assets/scribe/scribe-palm.svg',alt:'',draggable:'false'})]);
   PADS.forEach(([x,y,r,a],i)=>{
     const id=i+side*11;
     const b=el('button',{class:'site'+(i<5?' fingertip':''),type:'button',
       style:'left:'+(side?218-x:x)/218*100+'%;top:'+y/324*100+'%;--angle:'+(side?-a:a)+'deg;--d:'+2*r/218*100,
       onclick:()=>{select(id)}});
     palm.append(b);pads.push(b);
   });
   totals.push(el('strong'));
   $('palms').append(el('div',{class:'hand'},[palm,el('div',{class:'pad-total'},[el('span'),totals[side]])]));
 }
 function select(id){
   selected=id===selected?-1:id;
   hooks.onselect?.(selected);
   draw();
 }
 function drawHands(){
   if(frame<0||!touch||gloves.hidden)return;
   const offset=frame*24;
   totals.forEach((n,s)=>write(n,touch[offset+s].toFixed(4)));
   pads.forEach((b,i)=>{
     const value=touch[offset+2+i];
     b.style.setProperty('--heat',value<.00005?0:Math.min(1,Math.log1p(30*value)/Math.log(31)));
     b.toggleAttribute('data-selected',i===selected);
     b.setAttribute('aria-pressed',String(i===selected));
   });
   write($('reading'),selected<0?L('选择测点查看读数','Select a pad'):label(selected)+'  '+touch[offset+2+selected].toFixed(4));
 }
 function draw(){
   if(frame<0)return;
   ctx.clearRect(0,0,960,600);
   if(!canvas.hidden)drawScribeOverlay(ctx,active.has('body')?body:null,active.has('hands')?hands:null,frame);
   if(!canvas.hidden&&hands&&active.has('hands'))hooks.draw?.(ctx,hands,frame,selected);
   requestPose();drawHands();
 }
 function refresh(){
   canvas.hidden=!(active.has('body')&&body||active.has('hands')&&hands);
   pose.hidden=(!hooks.standalonePose&&!active.has('body'))||!body||unavailable;
   gloves.hidden=!active.has('touch')||!touch;
   if(!pose.hidden)initPose();
   for(const [id,b] of Object.entries(dataButtons)){
     const ok=!!(id==='hands'?hands:id==='body'?body:touch);
     b.disabled=!ok;
     b.setAttribute('aria-checked',String(active.has(id)&&ok));
     const v=channels[id];
     b.querySelector('small').textContent=blocked.has(id)?L('暂不可用','Unavailable'):ok?L(v[2],v[3]):L('载入中','Loading');
   }
   $('touch-note').hidden=gloves.hidden;
   draw();
 }
 function render(target=host){
   host=target;
   $('data-label').textContent=L('采集数据','Capture data');
   host.replaceChildren();
   for(const [id,[zh,en,,,d]] of Object.entries(channels)){
     const b=el('button',{type:'button',role:'switch','aria-label':L(zh,en),'data-layer':id,class:'layer',
       onclick:()=>{if(active.has(id))active.delete(id);else active.add(id);refresh()}},[
       el('i',{html:'<svg viewBox="0 0 24 24"><path d="'+d+'"/></svg>'}),el('span',{},[el('b',{text:L(zh,en)}),el('small')]),el('i',{class:'switch'})]);
     dataButtons[id]=b;host.append(b);
   }
   $('touch-note').textContent=L('手套信号为相对读数，未标定为力。','Glove signals are relative readings, not calibrated force.');
   totals.forEach((n,i)=>n.previousSibling.textContent=i?L('右手','Right'):L('左手','Left'));
   pads.forEach((b,i)=>{b.title=label(i);b.setAttribute('aria-label',label(i))});
   pose.querySelector('span').textContent=L('拖动旋转','Drag to rotate');
   refresh();
 }
 prepare();render();
 return {render,select,refresh,draw,get selected(){return selected},update(t){const next=frameOf(t);if(frame!==next){frame=next;draw()}}};
}
