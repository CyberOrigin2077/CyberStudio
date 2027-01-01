// One selected Pinch trial, represented identically by both screens.
// Archived challenges retain their exact backend references. Other cells use only
// the local replay endpoint; no challenge ID is invented for the task service.
window.makeTrialUI = function({document,location,Flow}) {
  const by = id => document.getElementById(id);
  function mount(mode) {
    document.body.classList.add('pinch-mode', mode+'-mode');
    Flow.header('physics', {kind:'none',text:mode==='try'?'Single condition':'63 conditions · 40 mm'}, {view:mode});
    const bar=by('viewbar'),nav=by('views');
    bar.querySelector('.vb-stage').replaceChildren(Flow.el('a',{href:'/challenges',text:'Challenges'}),Flow.el('i',{text:'/'}),Flow.el('b',{text:'Pinch'}));
    const oldViews=[...nav.children].filter(a=>!['try','play'].includes(a.dataset.view));
    const all=Flow.el('details',{class:'more-physics'},[Flow.el('summary',{text:'Physics tools'}),Flow.el('div',{},oldViews)]);
    bar.append(all);
    nav.setAttribute('aria-label','Pinch challenge');
    const step=(view,num,label,href)=>Flow.el('a',{'data-view':view,href},[Flow.el('i',{text:num}),label]);
    nav.replaceChildren(step('try',1,'Try','/try'),step('codex',2,'Run Codex','/try?tool=codex'),step('play',3,'Play · Results','/play'),step('boards',4,'Local board','/play?panel=boards'));
    mark(mode==='play'&&Flow.query.get('panel')==='boards'?'boards':mode);
    document.addEventListener('click',e=>{if(!all.contains(e.target))all.open=false});
  }
  function mark(view) {
    for(const a of by('views').querySelectorAll('[data-view]')){
      a.classList.toggle('on',view===a.dataset.view);
      if(view===a.dataset.view)a.setAttribute('aria-current','step');else a.removeAttribute('aria-current');
    }
  }
  function links({c,rung,start,id,mm,v}) {
    const q = new URLSearchParams({run:id});
    if (c && !c.gridOnly) q.set('c',c.ref);
    else {q.set('rung',rung);q.set('start',start);q.set('v',v);}
    if(mm!=null && Number(mm)!==40)q.set('circle',mm);
    const target = path => path+'?'+q.toString();
    for(const a of document.querySelectorAll('#views [data-view="try"],#to-try,[data-trial-link]')) a.href=target('/try');
    for(const a of document.querySelectorAll('#views [data-view="play"],#to-play,[data-grid-link]')) a.href=target('/play');
    for(const a of document.querySelectorAll('#to-workspace')) a.href=target('/workspace');
    by('views').querySelector('[data-view=codex]').href=target('/try')+'&tool=codex';
    by('views').querySelector('[data-view=boards]').href=target('/play')+'&panel=boards';
    const back=by('flow-back');
    if(back&&['/try','/play'].includes(back.pathname)&&back.pathname!==location.pathname)back.href=target(back.pathname);
    return q;
  }
  // A selected failure frame survives switching between the trial and the grid.
  function preserveTime(read) {
    function stamp(e) {
      const a=e.target.closest('a[href]');
      if(!a||a.origin!==location.origin||!['/try','/play'].includes(a.pathname)||!a.search||a.pathname===location.pathname)return;
      const t=read();
      const u=new URL(a.href);
      if(t!=null && isFinite(t))u.searchParams.set('t',Number(t).toFixed(3)); else u.searchParams.delete('t');
      a.href=u.pathname+u.search+u.hash;
    }
    document.addEventListener('click',stamp,true);
    document.addEventListener('pointerdown',stamp,true);
  }
  function tabs(host, controls, initial, action) {
    const menu=Flow.el('nav',{class:'mode-tabs','aria-label':'Task tools'});
    host.prepend(menu);
    const open=key=>{
      for(const b of menu.children) b.setAttribute('aria-pressed',String(b.dataset.pane===key));
      for(const [id,,nodes] of controls)for(const n of nodes)n.hidden=id!==key;
      if(action)action(key);
    };
    for(const [id,name] of controls)menu.append(Flow.el('button',{type:'button',text:name,'data-pane':id,onclick:()=>open(id)}));
    open(controls.some(c=>c[0]===initial)?initial:controls[0][0]);return open;
  }
  function gridTrial(list,level,q) {
    const r=Number(q.get('rung')),s=Number(q.get('start')), version=q.get('v');
    if(!level.physics_available||!version||version!==level.level_sha256||!Number.isInteger(r)||!Number.isInteger(s)||
       !q.has('start')||!q.has('rung')||!level.score.starts_mm[s]||!level.score.pad_friction[r])
      return {error:'This cell requires a matching local level and a valid start.',reason:'cell'};
    const base=list.challenges.find(d=>d.id===list.default), id=level.id+'-'+r+'-'+s;
    const pair=[{id:'reference',label:'Reference'},{id:'random-search',label:'Adjusted grip'}].map(x=>({...x,computed:true,replay:'/api/play/replay?'+new URLSearchParams({run:x.id,rung:r,start:s})}));
    const query='?rung='+r+'&start='+s+'&v='+version;
    return {...base,gridOnly:true,id,ref:id+'@'+list.version,frames:null,condition:{...base.condition,rung:r,start:s,pad_friction:level.score.pad_friction[r],start_mm:level.score.starts_mm[s]},runs:pair,
       pair:{first:'reference',other:'random-search'},links:{try:'/try'+query,play:'/play'+query}};
  }
  // Reduced fallback drawn from the same pose samples as the 3D viewer.
  // Positions are measured body origins in a fixed oblique projection.
  let previous, pen;
  function projection(doc,t,radius=40) {
    if(!doc||!doc.pose||doc.bodies!==28)return;
    const host=by('s-dex');
    if(!pen){
      const cv=document.createElement('canvas');cv.width=1060;cv.height=660;
      cv.id='pose-preview';cv.setAttribute('aria-label','Projected joint and object positions');
      host.prepend(cv);pen=cv.getContext('2d');
    }
    const cv=pen.canvas;cv.hidden=false;
    const i=Math.min(doc.steps-1,Math.max(0,Math.round(t/doc.step_s)));
    const key=[StudioLocale.lang,i,doc.run,doc.rung,doc.start,radius].join('/');
    if(previous===key)return;previous=key;
    const g=pen, project=(x,y,z)=>[530+(x+.08)*2080-(y+.022)*570,500+(y+.022)*1010-z*1830];
    const pos=(list,index)=>project(...list.slice(index*7,index*7+3));
    g.fillStyle='#0b1714';g.fillRect(0,0,1060,660);
    function line(points,col,width){g.beginPath();for(const [x,y] of points)g.lineTo(x,y);g.strokeStyle=col;g.lineWidth=width;g.lineJoin=g.lineCap='round';g.stroke()}
    function dot([x,y],r,color){g.beginPath();g.arc(x,y,r,0,2*Math.PI);g.fillStyle=color;g.fill()}
    for(let n=-14;n<=14;n++){
      line([project(.025*n,-.4,0),project(.025*n,.4,0)],'#1b2a24',1);
      line([project(-.4,.025*n,0),project(.4,.025*n,0)],'#1b2a24',1);
    }
    const goal=doc.reference.slice(-7);
    const circle=Array.from({length:73},(_,k)=>project(goal[0]+radius*.001*Math.cos(k*Math.PI/36),goal[1]+radius*.001*Math.sin(k*Math.PI/36),0));
    line(circle,'#62d895',3);
    const trace=Array.from({length:i+1},(_,k)=>pos(doc.object,k));
    line(trace,'#ce6259',3);dot(trace[i],25,'#fb7e6c');dot(trace[i],14,'#fab097');
    const joints=Array.from({length:doc.bodies},(_,k)=>pos(doc.pose,doc.bodies*i+k));
    // Wuji 2.2 has a floating wrist, mount, palm and five five-body finger chains.
    line(joints.slice(0,3),'#778f90',30);
    for(let digit=0;digit<5;digit++){
      const start=3+5*digit;
      const path=[joints[2],...joints.slice(start,start+5)];line(path,'#adc5c9',13);
      for(const joint of path)dot(joint,8,'#728b90');
      dot(path.at(-1),10,'#e7fff7');
    }
    g.fillStyle='#abcab9';g.font='18px system-ui';g.fillText(StudioLocale.t('Projected joint positions · WebGL unavailable'),38,108);
  }
  return {mount,links,tabs,preserveTime,gridTrial,mark,projection};
};
window.PinchUI = window.makeTrialUI(window);
