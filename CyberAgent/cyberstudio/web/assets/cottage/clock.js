/* F501 uses a shared capture clock, not the media container clock. */
window.CottageClock = (() => {
  const targets = ['/data','/scribe','/scene'];
  const valid = t => Number.isFinite(t) && t >= 0;
  const fmt = t => t.toFixed(3);
  function sync(t) {
    if (!valid(t)) return;
    for (const a of document.querySelectorAll('a[href]')) {
      const u = new URL(a.href,location.href);
      if (u.origin !== location.origin || !targets.includes(u.pathname)) continue;
      if (u.hash === '#reference' || u.searchParams.has('clip')) continue;
      if (u.pathname === '/data' && u.hash && u.hash!=='#craft') u.hash='#craft';
      u.searchParams.set('t',fmt(t));
      if (u.pathname==='/scene') u.searchParams.delete('seg');
      const next=u.pathname+u.search+u.hash;
      if (a.getAttribute('href')!==next) a.setAttribute('href',next);
    }
  }
  function bind(read, save) {
    const flush=()=>{
      const t=read();
      if(valid(t)){sync(t);save(t)}
    };
    document.addEventListener('click',e=>{ if(e.target.closest('a[href]'))flush() },true);
    window.addEventListener('pagehide',flush);
    window.addEventListener('pageshow',e=>{
      if(!e.persisted)return;
      const wanted=Number(new URLSearchParams(location.search).get('t'));
      if(valid(wanted)&&Math.abs(read()-wanted)>.02)location.reload();
    });
  }
  return {sync,bind};
})();
