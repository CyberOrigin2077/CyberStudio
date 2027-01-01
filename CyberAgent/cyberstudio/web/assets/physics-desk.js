/* Stable Physics navigation. Only active panels render. Try (including any
   Codex grant) stays in this top-level, frame-protected document. */
(() => {
  'use strict';
  // The Pages builder prefixes literal routes and adds a trailing slash.
  // Use the same keys for the local routes and the generated folder URLs.
  const site=document.documentElement.dataset.static;
  const base=site && site!=='/' ? site : '';
  const keyPath=path=>path.replace(/\/+$/,'')||'/';
  const paths=Object.fromEntries(Object.entries({'/pinch':'pinch','/cyberphysics':'pinch','/try':'try','/play':'play','/physics/recordings':'recordings','/hardware':'hardware','/attributes':'attributes','/physics':'diag','/fit':'fit','/slide':'slide','/objects/challenge':'object-trial'}).map(([path,key])=>[keyPath(path),key]));
  const owner={fit:'pinch',slide:'recordings','object-trial':'attributes'};
  const titles={hardware:'Hardware',pinch:'Pinch reference',fit:'Friction fit',try:'Try',play:'Play · Results',recordings:'Objects',attributes:'Grasp test',diag:'Diagnostics',slide:'Plate slide','object-trial':'Grasp test'};
  const views=Flow.STAGES.find(s=>s.id==='physics').views;
  const by=id=>document.getElementById(id),pathOf=u=>keyPath(u.pathname);
  const dest=u=>paths[pathOf(u)],handles=p=>Object.hasOwn(paths,keyPath(p));
  const relative=u=>u.pathname+u.search+u.hash;
  const outlet=by('physics-content'),status=by('pane-loading');
  const slots=new Map(),documents=new Map();
  const address=new URL(location.href);
  let active=null,previous=null,serial=0,loader=null;
  const ownerOf=key=>owner[key]||key;
  const keyOf=u=>dest(u);
  const urlOf=href=>new URL(href,location.href);
  const supported=u=>u.origin===location.origin&&!!dest(u);
  const same=(a,b)=>relative(a)===relative(b);

  Flow.header('physics',null,{view:'pinch'});
  const tabs=by('views');
  const tab=id=>tabs.querySelector('[data-view="'+id+'"]');
  const header=by('viewbar'),back=by('flow-back'),next=by('flow-next');
  header.classList.add('physics-tabs');
  header.querySelector('.vb-stage span')?.remove();
  const docs=by('flow-docs'),top=by('rail-physics');
  const startingBack=back?.getAttribute('href');
  const homeBack=(startingBack&&!supported(urlOf(startingBack)))?startingBack:base+'/';
  if(next){next.href='/challenges#objects';next.textContent='All challenges →'}
  // Keep the brand, the six tab positions, and the page actions constant.
  if(back){back.textContent='← Back';back.href=homeBack;back.title='Back';back.setAttribute('aria-label','Back')}
  tabs.setAttribute('aria-label','CyberPhysics views');
  const t=key=>StudioLocale.t(key);
  StudioLocale.register({enToZh:{'Hardware':'硬件库','Hands and humanoid bodies':'灵巧手和人形机器人','← Back':'← 返回','Loading view…':'正在加载…','Retry':'重试',
    'This view could not load.':'当前内容未能加载。','All challenges →':'全部挑战 →',
    'Retry loading the view':'重新加载当前内容','Pinch challenge':'Pinch 挑战',
    'Watch grasp':'看抓取动作','Use Codex':'用 Codex 调整','View 63 tests':'查看 63 项测试','Open experiment tools':'打开实验工具','Trial settings':'试做设置','Scoring and boards':'策略与排名'}});
  const cacheKey='studio.physics.tabs.v2';
  function storeLast(){
    try{const data={};for(const [k,p] of slots)if(p.ready)data[k]=relative(p.url);sessionStorage.setItem(cacheKey,JSON.stringify({...recall,...data}))}catch{}
  }
  let recall={};
  try{recall=JSON.parse(sessionStorage.getItem(cacheKey))||{}}catch{}
  const subKey=u=>{
    const p=u.searchParams;
    return [p.get('c')?.split('@')[0]||[p.get('rung'),p.get('start')].join('/'),p.get('experiment')||p.get('run')||'reference',Number(p.get('circle'))||40].join('|');
  };
  const sameGrip=(a,b)=>subKey(a)===subKey(b);
  function saved(key){
    if(slots.has(key))return new URL(slots.get(key).url);
    if(typeof recall[key]==='string'&&recall[key].startsWith('/')){
      const url=urlOf(recall[key]);
      if(supported(url)&&dest(url)===key)return url;
    }
    if(key==='try'||key==='play'){
      const peer=slots.get(key==='try'?'play':'try');
      if(peer&&peer.ready) return carryGrip(key,peer.url);
      return urlOf(views.find(v=>v.id===key).href+'?run=reference');
    }
    return urlOf(views.find(s=>s.id===key)?.href||'/pinch');
  }
  function target(key){
    if(key==='attributes'){
      if(active?.key==='object-trial'||active?.key==='attributes')return new URL(active.url)
      if(active?.key==='recordings'){
        const u=urlOf('/objects/challenge')
        const object=active.element.contentDocument?.body?.dataset.object||active.url.searchParams.get('object')
        if(object?.startsWith('xmas-')||active.element.contentDocument?.body?.classList.contains('study-object'))return urlOf('/attributes')
        if(object)u.searchParams.set('object',object)
        return u
      }
      if(slots.has('object-trial')||recall['object-trial'])return saved('object-trial')
    }
    if(key==='recordings'&&['object-trial','attributes'].includes(active?.key)){
      const object=active.url.searchParams.get('object')
      if(object){
        const u=urlOf('/physics/recordings')
        u.searchParams.set('object',object)
        return u
      }
    }
    const remembered=saved(key);
    if(!active||active.key===key||!['try','play'].includes(key)||!['try','play'].includes(active.key))return remembered;
    if(sameGrip(active.url,remembered))return remembered;
    // Selecting a different cell intentionally carries the policy and personal goal.
    // The Pinch reference video has its own clock and never supplies this value.
    return carryGrip(key,active.url);
  }
  function carryGrip(key,source){
    const other=urlOf(views.find(v=>v.id===key).href);
    for(const name of ['c','run','experiment','circle','v','rung','start'])if(source.searchParams.has(name))other.searchParams.set(name,source.searchParams.get(name));
    return other;
  }
  function paint(){
    if(!active)return;
    const id=ownerOf(active.key);
    document.body.dataset.physicsView=active.key;
    document.body.dataset.ready=active.ready||'loading';
    document.title='CyberStudio · '+t(titles[active.key]);
    for(const a of tabs.querySelectorAll('a')){
      const which=a.dataset.view,selected=which===id;
      a.href=relative(target(which));a.classList.toggle('on',selected);
      if(selected)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current');
    }
    if(top)top.href=relative(active.url);
    if(docs)docs.href='/manual/'+({try:'tutorials/first-screen/',play:'tutorials/first-policy/',attributes:'tutorials/attributes/'}[id]||'modules/cyberphysics/');
    if(back)back.href=previous||homeBack;
    const selected=tab(id);
    if(selected&&tabs.scrollWidth>tabs.clientWidth){
      const r=selected.getBoundingClientRect(),b=tabs.getBoundingClientRect();
      if(r.left<b.left||r.right>b.right)tabs.scrollLeft+=r.left-b.left-(b.width-r.width)/2;
    }
  }
  function commit(p,u,push=false){
    if(p.closed||!supported(u)||keyOf(u)!==p.key)return;
    p.url.href=u.href;
    if(active!==p)return;
    const current=urlOf(location.href);
    if(push&&!same(current,u))previous=relative(current);
    if(!same(current,u))history[push?'pushState':'replaceState']({physics:true,from:previous},'',relative(u));
    paint();
  }
  function ready(p,kind){
    if(!p||p.closed)return;
    p.ready=kind||'ready';
    if(active===p){
      status.hidden=true;outlet.setAttribute('aria-busy','false');
      document.body.dataset.ready=p.ready;storeLast();paint();
    }
  }
  function problem(p){
    if(p.closed)return;
    p.error=true;
    if(active!==p)return;
    status.hidden=false;outlet.setAttribute('aria-busy','false');
    status.replaceChildren(Flow.el('span',{text:'This view could not load.'}),Flow.el('button',{type:'button',text:'Retry',onclick:()=>activate(p.url,{force:true,replace:true})}));
  }
  function suspend(p){
    if(!p)return;
    p.element?.contentWindow?.setPhysicsActive?.(false);
    p.hide?.();
    p.element.hidden=true;
  }
  function reveal(p){
    p.element.hidden=false;
    const win=p.element.contentWindow;
    if(win){
      win.StudioLocale?.set(StudioLocale.lang,false);
      win.setPhysicsActive?.(true);
    }
    p.reveal?.();
  }
  function discard(p){
    if(!p)return;
    p.closed=true;documents.delete(p.element.contentWindow);
    p.dispose?.();p.element.remove();slots.delete(p.key);
  }
  function makePane(p){
    const el=document.createElement('iframe');
    el.title=t(titles[p.key]);el.className='physics-pane';el.name='physics-'+p.key;
    el.allowFullscreen=true;el.allow='fullscreen';el.dataset.pane=p.key;
    el.addEventListener('load',()=>{
      if(p.closed)return;
      const win=el.contentWindow;
      if(!win?.document?.documentElement?.dataset.physPane){problem(p);return}
      ready(p,win.document.body.dataset.ready||p.key);
      if(p===active)reveal(p);else win.setPhysicsActive?.(false);
    });
    el.onerror=()=>problem(p);
    const paneURL=new URL(p.url);
    paneURL.pathname=base+'/_physics'+paneURL.pathname.slice(base.length);
    el.src=relative(paneURL);
    p.element=el;outlet.append(el);documents.set(el.contentWindow,p);
  }
  function dependencies(){
    if(!loader)loader=(async()=>{
      for(const file of ['three.bundle','studio','vocab','twin','challenge','events','pinch-ui','codex-journey','physics-try']){
        await new Promise((ok,no)=>{
          const script=document.createElement('script');script.onload=ok;script.onerror=no;
          script.src='/assets/'+file+'.js';document.head.append(script);
        });
      }
    })().catch(e=>{loader=null;throw e});
    return loader;
  }
  function internalBar(container){
    const bar=Flow.el('div',{id:'trial-bar',class:'viewbar'},[
      Flow.el('div',{class:'vb-stage'}),Flow.el('nav',{class:'views',id:'trial-way'}),
      Flow.el('span',{class:'vb-sp'}),Flow.el('span',{id:'page-badge',class:'badge none'})]);
    container.prepend(bar);return bar;
  }
  function makeTrial(p){
    const root=document.createElement('section');
    root.className='trial-surface';root.dataset.pane='try';
    root.append(by('trial-template').content.cloneNode(true));
    p.element=root;outlet.append(root);
    const abort=new AbortController(),frames=new Map(),timers=new Set(),observers=[];
    const scopeIds=id=>id==='viewbar'?'trial-bar':id==='views'?'trial-way':id;
    const scopeSelector=q=>q.replace(/#views\b/g,'#trial-way');
    const listener=(host,type,fn,options={})=>host.addEventListener(type,event=>{
      if((active===p&&!p.closed)||type==='studio-language')fn(event);
    },{...(typeof options==='boolean'?{capture:options}:options),signal:abort.signal});
    const doc={body:root,documentElement:document.documentElement,
      get hidden(){return active!==p||document.hidden},
      createElement:document.createElement.bind(document),createElementNS:document.createElementNS.bind(document),
      getElementById:id=>root.querySelector('#'+CSS.escape(scopeIds(id))),
      querySelector:q=>root.querySelector(scopeSelector(q)),querySelectorAll:q=>root.querySelectorAll(scopeSelector(q)),
      addEventListener:(...args)=>listener(document,...args)
    };
    function schedule(cb){
      if(p.closed)return;
      frames.set(cb,active===p?window.requestAnimationFrame(ms=>{frames.delete(cb);if(active===p&&!p.closed)cb(ms);else if(!p.closed)frames.set(cb,0)}):0);
    }
    const visit={
      document:doc,location:p.url,
      Flow:{...Flow,query:new URLSearchParams(p.url.search),header:()=>internalBar(root)},
      history:{state:null,replaceState:(state,title,addr)=>{if(!p.closed)commit(p,new URL(addr,p.url))}},
      ready:kind=>ready(p,kind),
      get active(){return active===p&&!p.closed},
      addEventListener:(...args)=>listener(window,...args),
      requestAnimationFrame:schedule,
      scrollBy:opts=>{if(p===active)root.scrollBy(opts)},
      setTimeout:(cb,ms)=>{if(p.closed)return;const n=window.setTimeout(()=>{timers.delete(n);if(!p.closed)cb()},ms);timers.add(n);return n},
      ResizeObserver:class extends window.ResizeObserver {constructor(cb){super(cb);observers.push(this)}}
    };
    p.visit=visit;
    p.hide=()=>{root.querySelectorAll('details.more-physics').forEach(item=>item.open=false);for(const [cb,id] of frames){cancelAnimationFrame(id);frames.set(cb,0)}};
    p.reveal=()=>{for(const [cb,id] of [...frames])if(!id)schedule(cb);visit.onReveal?.()};
    p.dispose=()=>{
      abort.abort();p.hide();timers.forEach(clearTimeout);observers.forEach(o=>o.disconnect());visit.onDispose?.();
    };
    dependencies().then(()=>{if(!p.closed)window.startPhysicsTrial(visit)}).catch(e=>{console.error('Try could not open',e);problem(p)});
  }
  // Same trial, different task substep: use the existing control and keep the scene.
  function resumeAt(p,u){
    if(p.key==='try'){
      const key=u.searchParams.get('tool')||'practice';
      if(u.searchParams.has('t'))p.visit.seekTo?.(Number(u.searchParams.get('t')));
      if(p.ready&&p.visit.goTool&&['practice','codex','share','optimize'].includes(key))p.visit.goTool(key);
    } else if(p.key==='play'){
      const pane=u.searchParams.get('panel')||'trial';
      if(['trial','policy','boards'].includes(pane))p.element.contentDocument.querySelector('[data-pane="'+pane+'"]')?.click();
      if(u.searchParams.has('t'))p.element.contentWindow.restoreTrialTime?.(Number(u.searchParams.get('t')));
    }
  }
  function activate(incoming,opts={}){
    const u=new URL(incoming,location.href);
    if(!supported(u))return;
    const key=dest(u);
    if(active&&active.key===key&&opts.tab)return;
    if(active&&same(active.url,u)&&!opts.force){if(opts.pop)previous=history.state?.from||null;paint();return}
    let p=slots.get(key);
    const partial=p&&['try','play'].includes(key)&&sameGrip(p.url,u)&&p.url.searchParams.get('job')===u.searchParams.get('job')&&!u.searchParams.has('setup');
    const replace=p&&(opts.force||p.error||(!same(p.url,u)&&!partial));
    if(active){
      if(!opts.pop)previous=relative(active.url);
      storeLast();
      if(p!==active||replace)suspend(active);
    }
    if(opts.pop)previous=history.state?.from||null;
    if(replace){discard(p);p=null}
    if(!opts.pop)history[opts.replace?'replaceState':'pushState']({physics:true,from:previous},'',relative(u));
    if(!p){
      p={key,url:new URL(u),serial:++serial};slots.set(key,p);
      active=p;
      status.hidden=false;status.textContent='Loading view…';outlet.setAttribute('aria-busy','true');
      if(key==='try')makeTrial(p);else makePane(p);
    }else{
      active=p;
      status.hidden=!!p.ready;
      outlet.setAttribute('aria-busy',String(!p.ready));
      reveal(p);
      if(partial&&!same(p.url,u))resumeAt(p,u);
      commit(p,p.url);
    }
    paint();
  }
  function rememberFrame(win,href) {
    const p=documents.get(win);
    if(!p||p!==active)return;
    const u=urlOf(href);if(!supported(u)||p.key!==keyOf(u))return;
    if(u.searchParams.get('scene')===p.url.searchParams.get('scene'))return;
    setTimeout(()=>{if(active===p)activate(u,{force:true})},0);
  }
  function follow(win,href){
    const p=win===window?active:documents.get(win);if(!p||p!==active)return;
    const u=urlOf(href);
    if(!supported(u))return location.assign(u.href);
    // Plain in-product destinations open the remembered tab, not a new default selection.
    const tab=!u.search&&!u.hash&&views.some(view=>view.href===u.pathname);
    activate(tab?target(dest(u)):u,{tab});
  }
  window.PhysicsDesk={
    identify(win){const p=documents.get(win);return p&&{view:p.key,path:relative(p.url),lang:StudioLocale.lang}},
    isCurrent:win=>documents.get(win)===active,changeScene:rememberFrame,
    lang:()=>StudioLocale.lang,handles,follow,
    ready(win,kind){const p=documents.get(win);if(p&&kind&&kind!=='loading')ready(p,kind)},
    changed(win,path,push){const p=documents.get(win);if(p)commit(p,urlOf(path),push)}
  };
  document.addEventListener('click',e=>{
    if(e.defaultPrevented||e.button||e.ctrlKey||e.shiftKey||e.metaKey||e.altKey)return;
    const a=e.target.closest('a[href]');if(!a||a.hasAttribute('download')||a.target==='_blank')return;
    if(a===top){e.preventDefault();return}
    if(a===back&&history.state?.from&&history.state.from===previous){
      e.preventDefault();history.back();return
    }
    const u=urlOf(a.href);if(!supported(u))return;
    e.preventDefault();
    if(tabs.contains(a)){activate(target(a.dataset.view),{tab:true});return}
    follow(window,a.href);
  });
  window.addEventListener('popstate',()=>activate(urlOf(location.href),{pop:true}));
  window.addEventListener('pagehide',storeLast);
  addEventListener('studio-language',()=>{
    for(const p of slots.values()){
      if(p.element.contentWindow){
        p.element.title=t(titles[p.key]);p.element.contentWindow.StudioLocale?.set(StudioLocale.lang,false);
      }
    }
    paint();
  });
  activate(address,{replace:true});
})();
