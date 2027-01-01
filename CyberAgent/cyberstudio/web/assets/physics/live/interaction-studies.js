// Adapter for the interaction-study v2 archive. The object index owns
// navigation; studyPlayer owns the original model and action dynamics.
window.StudyObjects=(()=>{
  'use strict';
  const $=id=>document.getElementById(id),base='/assets/physics/live/';
  const make=(tag,text)=>Object.assign(document.createElement(tag),text==null?{}:{textContent:text});
  const zh=()=>StudioLocale.lang==='zh';
  const L=(cn,en)=>zh()?cn:en;
  const labels={
    'peanut-butter-stir':'花生酱罐 · 搅拌','peanut-butter-scoop':'花生酱罐 · 舀取','peanut-butter-pour':'花生酱罐 · 倾倒',
    'orange-squeeze':'橙子','banana-handling':'香蕉','shuttlecock-pinch':'羽毛球','glue-dispensing':'胶水瓶',
    'alcohol-sprayer':'酒精喷壶','folding-corkscrew':'折叠开瓶器','fork-and-cookie':'餐叉与饼干',
    'tape-roll':'胶带卷','combination-wrench':'两用扳手','pivot-scissors':'剪刀','spring-shears':'弹簧剪',
    screwdriver:'螺丝刀','computer-mouse':'鼠标','rubber-band':'橡皮筋','hand-file':'手锉','marked-cube':'标记立方体',
    'ladle-wine':'汤勺 · 倒酒','ladle-vinegar':'汤勺 · 倒醋','red-building-block':'红色积木',
    'syringe-plunger':'注射器','thread-spool':'线轴','board-eraser':'板擦','candle-cup':'杯装蜡烛'
  };
  const types={Rigid:'刚体',Composite:'组合物体',Articulated:'关节物体',Deformable:'可变形物体',Fluid:'刚体与流体'};
  const verbs={Lift:'抬起',Release:'松开','Retry lift':'重新抬起',Return:'复原',Unfold:'展开',Open:'张开',Squeeze:'挤压',
    Press:'按压',Turn:'转动',Drive:'旋拧',File:'锉削','Click & scroll':'点击与滚动',Balance:'翘起',Peel:'撕开',
    Flex:'弯曲',Pinch:'捏取',Stretch:'拉伸',Roll:'翻滚',Unwind:'放线',Light:'点燃',Pour:'倾倒',Stir:'搅拌',
    Scoop:'舀取',Spray:'喷洒',Dispense:'挤出',Returning:'回正中',Grasping:'抓握中','In hand':'抓持中',
    Released:'已松开','On table':'准备就绪','Worm angle':'螺旋杆角度',Opening:'开合角度','Swept volume':'排出体积',
    'Trial torque':'试验转矩','Tip torque':'末端转矩',Stroke:'行程','Button force':'按键力','Tip rise':'尖端升高',
    'Peeled length':'剥离长度',Compression:'压缩量','Midpoint flex':'中点挠度','Rim compression':'边缘压缩量',
    Tension:'张力',Rotation:'旋转角度','Roll angle':'滚动角度',Payout:'放线长度','Flame height':'火焰高度',Remaining:'剩余量'};
  const origins={Observed:'观测',Fitted:'拟合',Derived:'推算',Prior:'预设'};
  const fluidNames={'peanut-butter-stir':['花生酱','Peanut butter'],'peanut-butter-pour':['花生酱','Peanut butter'],
    'peanut-butter-scoop':['花生酱','Peanut butter'],'ladle-wine':['酒','Wine'],'ladle-vinegar':['醋','Vinegar'],
    'alcohol-sprayer':['酒精','Alcohol'],'glue-dispensing':['胶水','Glue']};
  let data,terms={},selected=null,photo=false,values=null,silhouette=null;
  const text=s=>zh()?(verbs[s]||origins[s]||types[s]||terms[s]||s):s;
  const help=()=>L('拖动物体移动，拖动背景旋转，滚轮缩放。','Drag the object to move it. Drag the background to orbit. Scroll to zoom.');
  const fixed=(n,d=2)=>Number.isFinite(n)?String(+n.toFixed(d)):'—';
  const field=(group,key)=>selected?.groups.find(g=>g.title===group)?.rows.find(r=>r.key===key);
  const measure=r=>[r.value,r.unit==='1'?'':r.unit].filter(x=>x!==''&&x!=null).join(' ');
  const ui=$('studyProperties'),fileLink=$('params'),fileStatus=make('div');
  const status=$('photoMessage'),pic=$('studyPhoto'),host=$('studyHost');
  fileStatus.setAttribute('role','status');fileStatus.hidden=true;
  $('assetLinks').append(fileStatus);
  ui.dataset.noI18n='';
  const tech=make('button');tech.id='studyInfo';tech.type='button';tech.className='materialLink';
  tech.hidden=true;tech.dataset.noI18n='';$('info').after(tech);
  tech.onclick=()=>{$('details').open=true;$('details').scrollIntoView({block:'nearest'});$('details').querySelector('summary').focus({preventScroll:true})};
  const capture=$('studyCapture');
  capture.onclick=()=>setCapture(true);
  async function load(){
    try{
      const read=async name=>{const r=await fetch(base+name);if(!r.ok)throw Error(name);return r.json()};
      [data,terms]=await Promise.all([read('interaction-studies-v2.json'),read('study-terms.json').catch(()=>({}))]);
      const translations={'Capture photo':'实拍图','Simulation kit':'仿真包','Object interaction':'物体交互',
        'Lift the object or drag it to move it. Use the action button or drag its slider. Reset to start again.':'点击抬起或直接拖动物体。点击动作按钮或拖动滑杆，按复位键恢复初始状态。'};
      const entries=data.items.map(item=>{
        const {id,title,category,thumb}=item;
        const zhName=labels[id]||title;
        translations[title]=zhName;
        const kind=({Fluid:'Rigid + fluid',Rigid:'Rigid body',Composite:'Assembly',Articulated:'Articulated model',Deformable:'Deformable'})[category]||category;
        translations[kind]=types[category]||category;
        const aliases=[category,types[category],item.description,...item.metrics.map(m=>m.label),...item.groups.flatMap(g=>[g.title,...g.rows.flatMap(r=>[r.label,r.key,terms[r.label]])])].filter(Boolean).join(' ');
        return {id,slug:id,key:'study-'+id,study:item,thumb,name:title,short:title,zh:zhName,kind,aliases,scenes:[],routes:[],mesh:item.glb};
      });
      StudioLocale.register({enToZh:translations});
      return entries;
    }catch(e){console.warn('Interaction models unavailable',e);return []}
  }

  function downloads(item){
    $('bundle').href=item.simulation;$('mesh').href=item.glb;fileLink.href=item.download;
    fileLink.removeAttribute('download');
    $('objectBlend').hidden=true;$('archiveSize').textContent='ZIP';
    $('wholeLibrary').hidden=!data.download;
    if(data.download)$('wholeLibrary').href=data.download;
    $('wholeLibrary').querySelector('small').textContent='ZIP';
    $('wholeLibrary').querySelector('span').dataset.noI18n='';
  }
  let pending;
  function resetDownload() {
    pending?.abort();
    pending = null;
    fileLink.removeAttribute('aria-busy');
    fileStatus.hidden = true;
    fileStatus.replaceChildren();
  }
  fileLink.onclick = async event => {
    if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey || !selected) return;
    event.preventDefault();
    if (pending) return;
    const item = selected, href = fileLink.href, request = new AbortController();
    pending = request;
    fileLink.setAttribute('aria-busy', 'true');
    fileStatus.textContent = L('正在校验参数…','Checking parameters…');
    fileStatus.hidden = false;
    const timer = setTimeout(() => request.abort(), 20000);
    try {
      const res = await fetch(href, {credentials:'omit', signal:request.signal});
      if (!res.ok) throw Error('HTTP ' + res.status);
      const blob = new Blob([await res.arrayBuffer()], {type:'application/json'});
      const record = JSON.parse(await blob.text());
      if (record.schema !== 'cyberorigin.interaction-study.v2' || record.id !== item.id || !record.groups?.length)
        throw Error('Unexpected study');
      if (pending !== request) return;
      const save = make('a');
      save.download = item.id + '.json';
      save.href = URL.createObjectURL(blob);
      save.hidden = true;
      document.body.append(save);
      try { save.click(); }
      finally {
        save.remove();
        setTimeout(() => URL.revokeObjectURL(save.href), 30000);
      }
      fileStatus.hidden = true;
      $('objectFiles').hidePopover?.();
    } catch {
      if (pending !== request) return;
      const source = make('a', L('打开原始 JSON ↗','Open original JSON ↗'));
      source.href = href;
      source.target = '_blank';
      source.rel = 'noopener';
      source.style.textDecoration = 'underline';
      fileStatus.replaceChildren(L('参数文件校验失败。','Could not verify this download. '), source);
    } finally {
      clearTimeout(timer);
      if (pending === request) {
        pending = null;
        fileLink.removeAttribute('aria-busy');
      }
    }
  };


  // Orthographic silhouette of the initial 3D model. The independent
  // envelope at its right uses the dataset axes, not the camera axes.
  function outline(root){
    const T=THREE,surface=make('canvas');
    surface.width=320;surface.height=240;
    const ctx=surface.getContext('2d',{willReadFrequently:true});
    root.updateMatrixWorld(true);
    const box=new T.Box3().setFromObject(root);
    const center=box.getCenter(new T.Vector3()),size=box.getSize(new T.Vector3());
    const top=size.z>size.y*1.1;
    const scale=Math.min(298/size.x,216/(top?size.z:size.y));
    const point=new T.Vector3();
    root.traverseVisible(mesh=>{
      const geo=mesh.geometry;
      if(!mesh.isMesh||!geo?.attributes.position||mesh.material?.visible===false)return;
      const xyz=geo.attributes.position,index=geo.index?.array;
      const points=new Float32Array(xyz.count*2);
      for(let i=0;i<xyz.count;i++){
        point.fromBufferAttribute(xyz,i).applyMatrix4(mesh.matrixWorld).sub(center);
        points[i*2]=160+point.x*scale;
        points[i*2+1]=120+(top?point.z:-point.y)*scale;
      }
      const n=index?.length??xyz.count;
      ctx.beginPath();
      for(let i=0;i+2<n;i+=3){
        const a=2*(index?index[i]:i),b=2*(index?index[i+1]:i+1),c=2*(index?index[i+2]:i+2);
        const ax=points[a],ay=points[a+1],bx=points[b],by=points[b+1],cx=points[c],cy=points[c+1];
        ctx.moveTo(ax,ay);
        if((bx-ax)*(cy-ay)<(by-ay)*(cx-ax)){ctx.lineTo(cx,cy);ctx.lineTo(bx,by)}
        else{ctx.lineTo(bx,by);ctx.lineTo(cx,cy)}
        ctx.closePath();
      }
      ctx.fill();
    });
    // A two-pixel contour also keeps interior cut-outs, such as scissor handles.
    const w=surface.width,h=surface.height,mask=ctx.getImageData(0,0,w,h).data;
    const image=ctx.createImageData(w,h);
    for(let y=3;y<h-3;y++)for(let x=3;x<w-3;x++){
      const i=4*(x+y*w);
      if(mask[i+3]<128)continue;
      const inside=[-8,8,-8*w,8*w].every(d=>mask[i+d+3]>=128);
      image.data.set([202,227,215,inside?12:238],i);
    }
    ctx.putImageData(image,0,0);
    return surface;
  }

  function dimensions(host,dims){
    // Reference envelope in the model's local axes, using the published extents.
    const [x,y,z]=dims;
    if(!dims.every(v=>v>0)){host.textContent='—';return}
    const s=Math.min(154/(x+.55*y),84/(z+.31*y));
    const w=x*s,h=z*s,dx=.55*y*s,dy=.31*y*s;
    const left=144-(w+dx)/2,top=49-(h+dy)/2;
    const line=(x1,y1,x2,y2)=>'<path d="M'+x1+' '+y1+'L'+x2+' '+y2+'"/>';
    const tag=(a,b,c)=>'<text x="'+a+'" y="'+b+'">'+c+'</text>';
    host.innerHTML='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 304 122" role="img" aria-label="'+dims.join(' × ')+' mm">'+
      '<g transform="translate('+left+' '+top+')" stroke="#c6ded3" stroke-width="1.15" fill="none">'+
      '<rect x="0" y="'+dy+'" width="'+w+'" height="'+h+'"/>'+line(0,dy,dx,0)+line(dx,0,w+dx,0)+line(w,dy,w+dx,0)+line(w+dx,0,w+dx,h)+line(w,h+dy,w+dx,h)+
      '<g stroke="#71887e" stroke-dasharray="3 3">'+line(dx,0,dx,h)+line(0,h+dy,dx,h)+line(dx,h,w+dx,h)+'</g>'+
      '<g stroke="#89b7a5" stroke-width=".8">'+line(0,h+dy+7,w,h+dy+7)+line(-7,dy,-7,dy+h)+line(w+5,dy+5,w+dx+5,5)+'</g>'+
      '<g stroke="none" fill="#c9ded5" font-family="monospace" font-size="16"><g text-anchor="middle">'+tag(w/2,h+dy+22,'X '+fixed(x,1))+'</g>'+
      '<g text-anchor="end">'+tag(-12,dy+h/2+3,'Z '+fixed(z,1))+'</g>'+tag(w+dx+10,dy/2+3,'Y '+fixed(y,1))+'</g></g><text x="279" y="116" fill="#a4b6ad" font-size="10">mm</text></svg>';
  }
  function showDetails(item){
    const oldOpen=new Set([...ui.querySelectorAll('details[open]')].map(n=>n.dataset.key));
    ui.hidden=false;ui.replaceChildren();
    const group=(key,title,count)=>{
      const box=make('details'),summary=make('summary');box.dataset.key=key;box.open=oldOpen.has(key);
      summary.append(make('span',title),make('small',count));box.append(summary);ui.append(box);return box;
    };
    const note=make('details');note.className='source-note';
    note.append(make('summary',L('采集说明（英文原文）','Capture notes')),make('p',item.description),make('p',item.notes));
    ui.append(note);
    const obs=group('observations',L('采集观测','Observations'),item.metrics.length);
    for(const m of item.metrics){
      const row=make('div');row.className='measure-line';row.append(make('span',text(m.label)),make('b',measure(m)));obs.append(row);
      if(m.basis)row.title=m.basis;
    }
    for(const g of item.groups){
      const name=g.title.replace(/^Part (\d+) · (.+)$/,(_,n,label)=>L('部件 '+n+' · '+text(label),'Part '+n+' · '+label));
      const block=group(g.title,text(name),g.rows.length);
      for(const r of g.rows){
        const row=make('details'),head=make('summary');
        row.className='study-row';row.dataset.key=g.title+'/'+r.key;
        head.append(make('span',text(r.label)),make('b',measure(r)));
        row.append(head,make('strong',text(r.basis)),make('p',r.detail));block.append(row);
      }
    }
  }
  const write=(n,s)=>{if(n&&n.textContent!==s)n.textContent=s};
  function reading(mass,info){
    if(!selected)return;
    values={mass,info};
    if(info.label!=='Remaining')return;
    write($('massValue'),mass.toFixed(2));
    write($('fluidVolume'),fixed(info.value)+' mL');
    const rho=field('Fluid','density_kg_m3')?.value;
    if(rho)write($('fluidMass'),fixed(info.value*rho/1000)+' g');
  }
  function properties(){
    const item=selected;
    const body=k=>field('Body',k)?.value;
    const dims=['x','y','z'].map(a=>body('size_'+a+'_mm'));
    const fluid=field('Fluid','initial_volume_ml');
    const friction=field('Table contact','sliding_friction');
    const rows=(id,list)=>{
      const root=$(id);root.replaceChildren();
      for(const [key,value,ref] of list){
        const v=make('dd',value);if(ref)v.id=ref;
        root.append(make('dt',key),v);
      }
    };
    $('massTitle').textContent=fluid?'Current total mass':'Model mass';
    $('massValue').textContent=fixed(body('mass_g'),3);
    $('muValue').textContent=fixed(friction?.value,3);
    $('muValue').parentElement.previousElementSibling.title=L('物体与桌面间的滑动摩擦系数','Sliding friction against the table');
    $('propertyNote').textContent=L('质量为模型推算值。μ 表示物体与桌面间的滑动摩擦系数。','Mass is derived from the model. μ is the sliding friction against the table.');
    dimensions($('drawing'),dims);
    if(silhouette)$('drawing').prepend(silhouette);
    $('substanceKind').textContent=text(item.category);
    $('solidName').textContent=L('尺寸包络','Model envelope');$('solidName').removeAttribute('title');
    const solid=[['Dimensions',dims.map(n=>fixed(n,2)).join(' × ')+' mm']];
    if(body('empty_mass_g')!=null)solid.push(['Empty container',fixed(body('empty_mass_g'))+' g']);
    if(body('mean_density_kg_m3')!=null)solid.push([L('平均密度','Mean density'),fixed(body('mean_density_kg_m3'))+' kg/m³']);
    rows('dimensions',solid);
    $('liquidProps').hidden=!fluid;
    if(fluid){
      $('origin').textContent='Live estimate';
      $('fluidLabel').textContent=L(...fluidNames[item.id]);
      rows('fluidRows',[['Liquid volume',fixed(fluid.value)+' mL','fluidVolume'],['Liquid mass',fixed(body('payload_mass_g'))+' g','fluidMass'],
        ['Density',fixed(field('Fluid','density_kg_m3').value)+' kg/m³']]);
      if(values)reading(values.mass,values.info);
    }
    showDetails(item);
    tech.textContent=L('物理参数 ↘','Parameters ↘');
    $('wholeLibrary').querySelector('span').textContent=L('交互模型合集（'+data.items.length+' 项）','Interactive models ('+data.items.length+')');
    const active=studyPlayer.current;
    if(active){
      active.holderUI.querySelector('canvas').setAttribute('aria-label',help());
      active.holderUI.querySelector('input').setAttribute('aria-label',text(active.asset.action));
    }
  }
  function setCapture(on){
    if(!selected)return;
    photo=on;
    $('inspect').setAttribute('aria-pressed',String(!on));
    capture.setAttribute('aria-pressed',String(on));
    host.hidden=on;pic.hidden=!on;status.hidden=true;
    document.body.classList.toggle('study-photo',on);
    if(on&&!pic.getAttribute('src')){
      pic.alt=zh()?labels[selected.id]:selected.title;
      pic.onerror=()=>{pic.removeAttribute('src');if(photo){status.hidden=false;status.textContent=L('实拍图加载失败，可返回三维预览。','Photo unavailable. Return to the 3D view.')}};
      pic.src=selected.preview;
    }
    const url=new URL(location.href);
    if(on)url.searchParams.set('view','capture');else url.searchParams.delete('view');
    if(url.href!==location.href)history.replaceState(history.state,'',url);
  }
  function show(entry){
    selected=entry.study;
    document.body.classList.add('study-object');
    $('info').hidden=$('recording').hidden=$('inertia').hidden=$('tools').hidden=true;
    $('home').hidden=$('studyHint').hidden=tech.hidden=capture.hidden=false;
    for(const id of ['solverData','solverNote','scope','recordRef'])$(id).replaceChildren();
    $('readout').hidden=true;host.hidden=false;host.replaceChildren();
    properties();
    try{
      const view=studyPlayer.open(host,selected,{text,reading,help});
      silhouette=outline(view.root);
      $('drawing').prepend(silhouette);
      setCapture(new URLSearchParams(location.search).get('view')==='capture');
      document.body.dataset.ready=entry.key;
    }catch(err){
      console.error(err);studyPlayer.stop();host.hidden=true;
      $('readout').textContent=L('无法显示三维模型，请查看实拍图。','3D unavailable. View the capture photo.');
      $('readout').hidden=false;document.body.dataset.ready='error';
    }
  }
  function clear(){
    resetDownload();studyPlayer.stop();
    photo=false;values=null;selected=null;silhouette=null;
    document.body.classList.remove('study-object','study-photo');
    ui.hidden=host.hidden=capture.hidden=pic.hidden=tech.hidden=status.hidden=$('studyHint').hidden=true;
    $('info').hidden=$('recording').hidden=false;
    $('wholeLibrary').querySelector('span').removeAttribute('data-no-i18n');
    fileLink.setAttribute('download','');ui.replaceChildren();pic.onerror=null;pic.removeAttribute('src');
  }
  addEventListener('studio-language',()=>{if(selected)properties()});
  addEventListener('keydown',e=>{
    if(!selected||photo||e.ctrlKey||e.altKey||e.metaKey||document.querySelector('dialog[open],#objectFiles:popover-open')||e.target.closest('input,button,select,a,textarea'))return;
    if(e.code==='Space'&&!e.repeat){e.preventDefault();host.querySelector('.sim-grip')?.click()}
  });
  return {load,downloads,show,clear,capture:setCapture,reset:()=>studyPlayer.current?.resetPose(),
    resetView:()=>studyPlayer.current?.resetView(),get active(){return !!selected}};
})();
