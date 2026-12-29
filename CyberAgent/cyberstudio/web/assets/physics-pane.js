// Each non-privileged visualizer has its own CSS, controls, and WebGL context.
// The parent alone owns tab selection, navigation, history and language.
(() => {
  if (parent === window) return;
  let desk;
  try {desk=parent.PhysicsDesk;} catch {return}
  if(!desk || !desk.identify(window))return;
  const {view,path,lang}=desk.identify(window);
  const html=document.documentElement;
  html.dataset.physPane=view;
  html.lang=lang==='zh'?'zh-CN':'en';
  const emit=() => desk.changed(window,location.pathname+location.search+location.hash);
  const replace=history.replaceState.bind(history);
  replace(null,'',path);
  history.replaceState=(state,title,href)=>{replace(state,title,href);emit()};
  history.pushState=(state,title,href)=>{replace(state,title,href);desk.changed(window,location.pathname+location.search+location.hash,true)};
  let office=true;
  const frames=new Map(),ask=window.requestAnimationFrame.bind(window),cancel=window.cancelAnimationFrame.bind(window);
  let ticket=0;
  function schedule(n,cb){
    const pending={cb,id:0};
    frames.set(n,pending);
    if(office) pending.id=ask(now=>{frames.delete(n);cb(now)});
  }
  window.requestAnimationFrame=callback=>{schedule(++ticket,callback);return ticket};
  window.cancelAnimationFrame=id=>{const p=frames.get(id);if(p)cancel(p.id);frames.delete(id)};
  const paused=new Set();
  window.setPhysicsActive=(active)=>{
    if(office===active)return;
    office=active;
    if(!active){
      for(const p of frames.values()){cancel(p.id);p.id=0}
      for(const m of document.querySelectorAll('audio,video'))if(!m.paused){paused.add(m);m.pause()}
    }else{
      for(const [n,p] of [...frames.entries()])schedule(n,p.cb);
      for(const m of paused)if(m.isConnected)m.play().catch(()=>{});
      paused.clear();
      window.dispatchEvent(new Event('resize'));
    }
  };
  window.setPhysicsActive(desk.isCurrent(window));
  document.addEventListener('play',e=>{if(!office && e.target?.pause){paused.add(e.target);e.target.pause()}},true);
  // Let the local controls handle hashes and choices in their current document.
  document.addEventListener('click',event=>{
    if(event.defaultPrevented||event.button||event.ctrlKey||event.metaKey||event.shiftKey||event.altKey)return;
    const a=event.target.closest?.('a[href]');
    if(!a||a.hasAttribute('download')||a.target==='_blank'||a.origin!==location.origin)return;
    if(a.pathname===location.pathname&&a.search===location.search&&a.hash)return;
    if(a.pathname===location.pathname&&view==='recordings')return;
    if(!desk.handles(a.pathname)&&(/\/api\/|\/assets\/|\/media\//.test(a.pathname)))return;
    event.preventDefault();
    desk.follow(window,a.href);
  });
  document.addEventListener('DOMContentLoaded',()=>{
    if(window.StudioLocale)StudioLocale.set(desk.lang(),false);
    const ready=()=>desk.ready(window,document.body.dataset.ready||'',document.title);
    new MutationObserver(ready).observe(document.body,{attributes:true,attributeFilter:['data-ready']});
    ready();
  },{once:true});
})();
