// The manual: copy buttons, the list of this page, the contents on a narrow window, search, and pictures at full size.
(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const root = document.body.dataset.root || './';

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
      const h = e.h.toLowerCase(), p = e.p.toLowerCase(), x = e.x.toLowerCase();
      let score = 0;
      for (const w of words) {
        const s = (h === w ? 40 : h.startsWith(w) ? 22 : h.includes(w) ? 14 : 0) + (p.includes(w) ? 6 : 0) + (x.includes(w) ? 2 : 0);
        if (!s) { score = 0; break; }
        score += s;
      }
      if (score) found.push([score - (e.u.includes('#') ? 0 : -3), e]);
    }
    found.sort((a, b) => b[0] - a[0]);
    const lit = s => { let out = esc(s); for (const w of words) out = out.replace(new RegExp('(' + w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + ')', 'ig'), '<mark>$1</mark>'); return out; };
    const cut = (x) => { const i = Math.max(0, x.toLowerCase().indexOf(words[0]) - 60); return (i ? '… ' : '') + x.slice(i, i + 190); };
    at = 0;
    hits.innerHTML = found.slice(0, 14).map(([, e], i) => `<li class="${i ? '' : 'on'}"><a href="${root + e.u}"><small>${esc(e.s)}${e.h === e.p ? '' : ' · ' + esc(e.p)}</small><b>${lit(e.h)}</b><span>${lit(cut(e.x))}</span></a></li>`).join('')
      || '<li class="none">Nothing in the manual has all of these words.</li>';
  }
  const move = d => { const rows = $$('#hits li a'); if (!rows.length) return; at = (at + d + rows.length) % rows.length; rows.forEach((a, i) => a.parentElement.classList.toggle('on', i === at)); rows[at].scrollIntoView({ block: 'nearest' }); };
  q.addEventListener('input', draw);
  q.addEventListener('keydown', e => {
    if (e.key === 'ArrowDown') { e.preventDefault(); move(1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); move(-1); }
    else if (e.key === 'Enter') { const a = $$('#hits li a')[at]; if (a) location.href = a.href; }
  });
  $('#search-open').addEventListener('click', open);
  box.addEventListener('click', e => { if (e.target === box) close(); });
  addEventListener('keydown', e => {
    if (e.key === 'Escape') { if (!box.hidden) close(); zoom.hidden = true; shut(); }
    else if (box.hidden && ((e.key === '/' && !/^(INPUT|TEXTAREA)$/.test(document.activeElement.tagName)) || (e.key.toLowerCase() === 'k' && (e.metaKey || e.ctrlKey)))) { e.preventDefault(); open(); }
  });
  document.body.dataset.ready = '1';
})();
