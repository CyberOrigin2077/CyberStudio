// The manual: copy buttons, the list of this page, the contents on a narrow window, search, and pictures at full size.
(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const root = document.body.dataset.root || './';
  const locale=window.StudioLocale, copy=window.ManualLocale;
  const chinese=()=>!!copy && locale?.lang==='zh';
  const pageId=document.body.dataset.manualPath, guide=copy?.get(pageId);
  const raw=$('#manual-original'), toggle=$('#manual-toggle');
  const pathId=u=>u.split('#')[0].replace(/\/$/,'');
  function sectionTarget() {
    if (!location.hash) return null;
    try {const t=document.getElementById(decodeURIComponent(location.hash.slice(1)));return t && raw.contains(t) ? t : null;} catch {return null;}
  }
  if (guide && raw && toggle) {
    const part=$('#manual-guide'), h1=$('#manual-title'), old=h1.innerHTML, title=document.title;
    const node=(name,text)=>Object.assign(document.createElement(name),{textContent:text||''});
    const steps=node('ol'), shortcuts=node('nav');
    shortcuts.setAttribute('aria-label','相关入口');
    for (const s of guide.steps) steps.append(node('li',s));
    for (const k of guide.links) {
      const a=node('a', k.replace('用Codex','用 Codex ').replace('接入Agent','接入 Agent').replace(/^(MCP|HTTP|Python|Pinch)/,'$1 '));
      a.href=copy.links[k];shortcuts.append(a);
    }
    part.append(node('p',guide.lead),steps);
    if (pageId==='tutorials/connect-agent'||pageId==='reference/mcp') {
      const api=node('p');api.className='manual-address';
      api.append('本机 MCP 地址 ',node('code',location.origin+'/mcp'));
      part.append(api);
    }
    part.append(shortcuts);
    const labels=$$('[data-guide-key]').map(e=>[e,e.getAttribute('data-label'),copy.get(e.dataset.guideKey)]);
    let expanded=!!sectionTarget();
    function showOriginal() {
      raw.hidden=chinese() && !expanded;
      toggle.setAttribute('aria-expanded',String(!raw.hidden));
      toggle.textContent=expanded?'收起英文原文':'展开英文原文与命令';
      document.body.classList.toggle('brief-only',raw.hidden);
      $('.toc').hidden=raw.hidden;
    }
    function translateManual(){
      const zh=chinese();
      if (zh) h1.textContent=guide.title;else h1.innerHTML=old;
      document.title=zh ? guide.title+' · CyberStudio 手册' : title;
      for (const [e,label,entry] of labels) e.textContent=zh && entry ? (entry.id.startsWith('reference/python/')?label:entry.title) : label;
      part.hidden=toggle.hidden=!zh;
      showOriginal();
      const toApp=$('#to-app'),back=$('.back-app');
      if(back && toApp) back.href=toApp.href;
    }
    function revealAnchor(){
      const target=sectionTarget();if(!target)return;
      expanded=true;showOriginal();
      requestAnimationFrame(()=>target.scrollIntoView({block:'start',behavior:'instant'}));
    }
    toggle.onclick=()=>{expanded=!expanded;showOriginal();};
    window.addEventListener('hashchange',revealAnchor);
    window.addEventListener('studio-language',translateManual);
    translateManual();
    if(location.hash) requestAnimationFrame(revealAnchor);
  }


  $$('.copy').forEach(btn => btn.addEventListener('click', async () => {
    const text = $('pre', btn.parentElement).innerText;
    try { await navigator.clipboard.writeText(text); btn.textContent = 'Copied'; }
    catch { const r = document.createRange(); r.selectNodeContents($('pre', btn.parentElement)); getSelection().removeAllRanges(); getSelection().addRange(r); btn.textContent = 'Selected'; }
    btn.classList.add('done');
    setTimeout(() => { btn.textContent = 'Copy'; btn.classList.remove('done'); }, 1600);
  }));

  // Which heading the reader is at.
  const links = $$('.toc a');
  if (links.length) {
    const heads = links.map(a => document.getElementById(decodeURIComponent(a.hash.slice(1)))).filter(Boolean);
    const mark = () => {
      const y = scrollY + 110;
      let at = 0;
      heads.forEach((h, i) => { if (h.getBoundingClientRect().top + scrollY <= y) at = i; });
      links.forEach((a, i) => a.classList.toggle('on', i === at));
    };
    addEventListener('scroll', mark, { passive: true });
    mark();
  }
  const here = $('.side a[aria-current="page"]');
  if (here) here.scrollIntoView({ block: 'center' });

  const menu = $('#menu');
  const shut = () => { document.body.classList.remove('menu'); menu.setAttribute('aria-expanded', 'false'); };
  menu.addEventListener('click', () => menu.setAttribute('aria-expanded', String(document.body.classList.toggle('menu'))));
  addEventListener('click', e => { if (document.body.classList.contains('menu') && !e.target.closest('.side, #menu')) shut(); });

  // Pictures at full size.
  const zoom = $('#zoom');
  $$('article figure img, article p > img, article p[align] img').forEach(img => {
    if (img.closest('a') || new URL(img.src, location.href).hostname === 'img.shields.io') return;
    img.addEventListener('click', () => { zoom.replaceChildren(Object.assign(new Image(), { src: img.src, alt: img.alt })); zoom.hidden = false; });
  });
  zoom.addEventListener('click', () => { zoom.hidden = true; });

  // Search: every page cut at its headings, read once.
  const box = $('#search'), q = $('#q'), hits = $('#hits');
  let index = null, at = 0, last = null;
  const esc = s => s.replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const open = async () => {
    last = document.activeElement;
    box.hidden = false; q.value = ''; q.focus(); draw();
    if (!index) { try { index = await (await fetch(root + 'search.json')).json(); } catch { index = []; } draw(); }
  };
  const close = () => { box.hidden = true; if (last) last.focus(); };
  function draw() {
    const words = q.value.toLowerCase().split(/\s+/).filter(Boolean);
    if (!words.length) { hits.innerHTML = '<li class="none">Type a tool, a command, a function or a word.</li>'; return; }
    if (!index) { hits.innerHTML = '<li class="none">Reading the index.</li>'; return; }
    const found = [];
    for (const e of index) {
      const item=copy?.get(pathId(e.u)), main=item && !e.u.includes('#') && (chinese()||/[一-龥]/.test(q.value));
      const h=(main ? item.title+' '+e.h : e.h).toLowerCase();
      const p=e.p.toLowerCase(), x=(main ? [item.lead,...item.steps,item.tags,e.x].join(' ') : e.x).toLowerCase();
      let score = 0;
      for (const w of words) {
        const s = (h === w ? 40 : h.startsWith(w) ? 22 : h.includes(w) ? 14 : 0) + (p.includes(w) ? 6 : 0) + (x.includes(w) ? 2 : 0);
        if (!s) { score = 0; break; }
        score += s;
      }
      if (score) {
        const row=chinese() && item ? {...e,s:locale.t(e.s),p:item.title,h:main?item.title:e.h,x:main?item.lead:e.x} : e;
        const namedGuide=main && copy.pages[item.id] && words.some(w=>item.title.toLowerCase().includes(w));
        found.push([score+(namedGuide?22:!e.u.includes('#')?3:0),row]);
      }
    }
    found.sort((a, b) => b[0] - a[0]);
    const lit = s => { let out = esc(s); for (const w of words) out = out.replace(new RegExp('(' + w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + ')', 'ig'), '<mark>$1</mark>'); return out; };
    const cut = (x) => { const i = Math.max(0, x.toLowerCase().indexOf(words[0]) - 60); return (i ? '… ' : '') + x.slice(i, i + 190); };
    at = 0;
    hits.innerHTML = found.slice(0, 14).map(([, e], i) => `<li class="${i ? '' : 'on'}"><a href="${root + e.u}"><small>${esc(e.s)}${e.h === e.p ? '' : ' · ' + esc(e.p)}</small><b>${lit(e.h)}</b><span>${lit(cut(e.x))}</span></a></li>`).join('')
      || '<li class="none">Nothing in the manual has all of these words.</li>';
  }
  const move = d => { const rows = $$('#hits li a'); if (!rows.length) return; at = (at + d + rows.length) % rows.length; rows.forEach((a, i) => a.parentElement.classList.toggle('on', i === at)); rows[at].scrollIntoView({ block: 'nearest' }); };
  window.addEventListener('studio-language',()=>{if(!box.hidden)draw()});
  q.addEventListener('input', draw);
  function followHit(a) {
    close();
    if(a.pathname===location.pathname && a.hash && a.hash===location.hash) {
      window.dispatchEvent(new HashChangeEvent('hashchange'));return;
    }
    location.href=a.href;
  }
  hits.addEventListener('click',e=>{
    const a=e.target.closest('a');
    if(!a || e.ctrlKey || e.shiftKey || e.metaKey || e.altKey || e.button!==0)return;
    e.preventDefault();followHit(a);
  });
  q.addEventListener('keydown', e => {
    if (e.isComposing) return;
    if (e.key === 'ArrowDown') { e.preventDefault(); move(1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); move(-1); }
    else if (e.key === 'Enter') { const a = $$('#hits li a')[at]; if (a) followHit(a); }
  });
  $('#search-open').addEventListener('click', open);
  box.addEventListener('click', e => { if (e.target === box) close(); });
  addEventListener('keydown', e => {
    if (e.key === 'Escape') { if (!box.hidden) close(); zoom.hidden = true; shut(); }
    else if (box.hidden && ((e.key === '/' && !/^(INPUT|TEXTAREA)$/.test(document.activeElement.tagName)) || (e.key.toLowerCase() === 'k' && (e.metaKey || e.ctrlKey)))) { e.preventDefault(); open(); }
  });
  document.body.dataset.ready = '1';
})();

// A guide opened from a task has a route back to that exact selection.
(() => {
  try {
    const prior = JSON.parse(sessionStorage.getItem('studio:trail:v1') || 'null');
    if (!prior || !prior.url || !document.referrer || new URL(document.referrer).origin !== location.origin) return;
    const target = new URL(prior.url, location.origin);
    if (target.origin !== location.origin || target.pathname.startsWith('/manual')) return;
    const link = document.getElementById('to-app');
    if (!link) return;
    link.href = target.pathname + target.search + target.hash;
    const back=document.querySelector('.back-app');if(back)back.href=link.href;
    const names = {'/':'Pipeline','/measure':'Chain','/physics/recordings':'Objects','/mimic/bench':'CyberHand-Bench'};
    link.textContent = 'Back to ' + (names[target.pathname] || target.pathname.slice(1).replace(/^./, first=>first.toUpperCase()));
  } catch {}
})();
