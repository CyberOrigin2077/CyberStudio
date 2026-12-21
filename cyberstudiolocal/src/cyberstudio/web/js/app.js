/* 研发控制中心入口：路由（五个工作区 + 开发者工具 + 内容扩展的子页面）、旧链接重定向、实时事件轮询。 */
import {$, $$, api, bindTips, closeDrawer, errorBox, fmt, html, icon, setHTML} from './core.js';
import {extDocs, extRoute} from './ext.js';

const PAGES = {
  start: () => import('./pages/start.js'),
  overview: () => import('./pages/overview.js'),
  process: () => import('./pages/process.js'),
  library: () => import('./pages/library.js'),
  lab: () => import('./pages/lab.js'),
  pipeline: () => import('./pages/pipeline.js'),
  evolution: () => import('./pages/evolution.js'),
  research: () => import('./pages/research.js'),
  dev: () => import('./pages/dev.js'),
};
const TITLES = {start: '开始', overview: '总览', process: '科研过程', library: '资产库', lab: '仿真实验', pipeline: '研发管线', evolution: '性能演进', research: '科研中心', dev: '开发者工具'};
/** 内容扩展的页面：样式只加一次，等它到了再渲染 */
async function loadExt(ext) {
  if (ext.error) throw new Error(ext.error);
  if (!document.querySelector(`link[href="${ext.style}"]`)) {
    const link = Object.assign(document.createElement('link'), {rel: 'stylesheet', href: ext.style});
    await new Promise(done => { link.onload = link.onerror = done; document.head.append(link); });
  }
  return import(ext.page);
}
/** 现行文档白名单（与 server.py 的 DOCS 一致；扩展带来的另算） */
const DOC_NAMES = new Set(['status', 'pending', 'architecture', 'contracts', 'research-guide', 'hands-plan']);

/** 旧版面板的链接 → 新位置 */
function redirect(parts) {
  const [p, a, b, c] = parts;
  switch (p) {
    case 'task': return ['lab', ...(a ? [a] : [])];
    case 'runs': return ['dev', 'runs', ...(a ? [a] : [])];
    case 'compare': return a === 'exp' && b ? ['dev', 'experiments', b] : a === 'cmp' && b ? ['dev', 'comparisons', b] : ['dev', 'experiments'];
    case 'assets': return a === 'twin' ? ['dev', 'versions', ...(b ? [b] : []), ...(c ? [c] : [])] : ['evolution'];
    // 旧版 #docs/status 是“PDF 子系统实现状态”，现在对应子系统登记（不是 STATUS.md）；
    // 其余只有白名单里的文档名带过去，旧原型的章节（overview、build、bench、pdf…）已归档，落到文档首页
    case 'docs':
      if (a === 'status') return ['dev', 'modules'];
      return ['dev', 'docs', ...(a && (DOC_NAMES.has(a) || extDocs(ctx.ext).includes(a)) ? [a] : [])];
    default: return null;
  }
}

/* 首页：跑过单指那套管线的库看总览；新用户的库里那几页是空的，不摆出来，从“开始”页看起 */
const HOME = {page: 'overview', classic: ['overview', 'lab', 'pipeline', 'evolution', 'research']};
const S = {page: null, mod: null, parts: [], lastEvent: null, online: null, running: 0, seq: 0};
const root = $('#main');
export const ctx = {
  go(hash) { location.hash = hash; },
  get running() { return S.running; },
  ext: [],      // 内容扩展（/api/ext），启动时取一次
};

/* ---------------- 后退 / 前进时回到离开时的阅读位置
   内存里的访问栈 [{key, hash, y}]：离开一个地址时记下 scrollY；每个历史条目在 history.state.nav 里记着自己在栈里的 key。
   回到带 key 的条目（后退 / 前进，含一次跳多步）时，渲染完成后滚回记下的位置；新的访问（点链接、改地址）没有 key，
   换工作区时滚到顶部，同一工作区内的子路由由页面自己决定（例如研发管线选步骤时不跳回页顶）。 */
const NAV = {stack: [], at: -1, n: 0, sess: Date.now().toString(36), stop: null, ready: false};
const NAV_MAX = 200;
try { if ('scrollRestoration' in history) history.scrollRestoration = 'manual'; } catch { /* 不支持时沿用浏览器默认 */ }
const navKey = () => { const st = history.state; return st && typeof st === 'object' && typeof st.nav === 'string' ? st.nav : ''; };
/** 只改当前历史条目的地址（hash 为 null 时地址不变）或标记，保留条目上已有的 state */
function replaceEntry(hash, key) {
  const st = history.state && typeof history.state === 'object' ? history.state : {};
  const next = key ? {...st, nav: key} : (history.state ?? null);
  try { if (hash === null) history.replaceState(next, ''); else history.replaceState(next, '', hash); } catch { /* 记不下也能继续 */ }
}
/** 路由开始：记下正在离开的页面的位置。上一次路由还没渲染完（读取中）或还在滚回原位时不记，保留原来记下的位置 */
function navLeave() {
  const restoring = !!NAV.stop;
  if (NAV.stop) NAV.stop();
  const cur = NAV.stack[NAV.at];
  if (cur && NAV.ready && !restoring) cur.y = window.scrollY;
  NAV.ready = false;
}
/** 判断这次是回到看过的条目（返回要恢复的 y）还是新的访问（入栈并返回 null） */
function navArrive(hash) {
  const key = navKey();
  const i = key ? NAV.stack.findIndex(e => e.key === key) : -1;
  if (i >= 0 && NAV.stack[i].hash === hash) { NAV.at = i; return NAV.stack[i].y; }
  // 新的访问：与浏览器一致，丢掉“前进”分支
  NAV.stack.splice(NAV.at + 1);
  const e = {key: `${NAV.sess}.${++NAV.n}`, hash, y: 0};
  NAV.stack.push(e);
  if (NAV.stack.length > NAV_MAX) NAV.stack.splice(0, NAV.stack.length - NAV_MAX);
  NAV.at = NAV.stack.length - 1;
  replaceEntry(null, e.key);
  return null;
}
/** 渲染完成后滚回 y（离开时在页顶也滚回页顶）。图表、回放等在渲染完成后才陆续载入：页面高度还在变的这段时间里
    一直保持在 y，并暂时关掉滚动锚定（否则浏览器会按半成品布局把位置挪走）；连续 1.5 秒没有变化、或最多 4 秒后结束。
    期间用户自己滚动、按键、点按或换了路由就不再干预 */
function navRestore(y, seq) {
  if (seq !== S.seq || !Number.isFinite(y)) return;
  window.scrollTo(0, y);
  if (y <= 0 || typeof ResizeObserver !== 'function') return;
  const doc = document.documentElement;
  const evs = ['wheel', 'touchstart', 'keydown', 'pointerdown'];
  let ro = null, quiet = 0, cap = 0;
  const stop = () => {
    if (ro) ro.disconnect();
    clearTimeout(quiet); clearTimeout(cap);
    evs.forEach(ev => window.removeEventListener(ev, stop, true));
    doc.style.overflowAnchor = '';
    if (NAV.stop === stop) NAV.stop = null;
  };
  const hold = () => { clearTimeout(quiet); quiet = setTimeout(stop, 1500); };
  ro = new ResizeObserver(() => {
    if (seq !== S.seq) { stop(); return; }
    if (Math.abs(window.scrollY - y) > 1) window.scrollTo(0, y);
    hold();
  });
  doc.style.overflowAnchor = 'none';
  ro.observe(root);
  hold();
  cap = setTimeout(stop, 4000);
  evs.forEach(ev => window.addEventListener(ev, stop, {capture: true, passive: true}));
  NAV.stop = stop;
}

let lastHash = location.hash;
async function route() {
  let parts = location.hash.replace(/^#\/?/, '').split('/').filter(Boolean).map(decodeURIComponent);
  // “跳到正文”不是路由：留在当前页面，只把焦点移到正文（兜底：哈希变成 #main 时恢复原地址，并标成当前条目）
  if (parts[0] === 'main' && parts.length === 1) {
    const cur = NAV.stack[NAV.at];
    replaceEntry(lastHash || '#' + HOME.page, cur ? cur.key : '');
    root.focus();
    return;
  }
  // 先关掉打开着的抽屉（焦点回到触发元素、背景恢复可交互），再让页面重绘：页面按自己的规则安放焦点时，焦点已不在抽屉里
  closeDrawer();
  navLeave();
  const red = redirect(parts);
  if (red) { replaceEntry('#' + red.map(encodeURIComponent).join('/')); parts = red; }
  lastHash = location.hash;
  const back = navArrive(location.hash);
  let page = PAGES[parts[0]] ? parts[0] : HOME.page;
  const navPage = page;
  // 内容扩展的子页面：地址仍在工作区下（导航高亮不变），由扩展自己的页面模块渲染
  const sub = extRoute(ctx.ext, parts);
  if (sub) { page = `ext/${sub.ext.name}`; parts = [page, ...sub.rest]; }
  const seq = ++S.seq;
  $$('[data-page]').forEach(a => { if (a.dataset.page === navPage) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
  document.title = `${sub ? sub.ext.title : TITLES[page]} · CyberStudio 研发控制中心`;
  // 同一工作区内的子路由：交给页面自己处理（保留回放等状态）；后退 / 前进时再滚回离开时的位置
  if (S.page === page && S.mod && S.mod.update) {
    S.parts = parts;
    try { await S.mod.update(parts.slice(1), ctx); } catch (e) { console.error(e); setHTML(root, errorBox(e, '页面渲染失败')); }
    if (seq !== S.seq) return;
    NAV.ready = true;
    if (back !== null) navRestore(back, seq);
    return;
  }
  if (S.mod && S.mod.destroy) { try { S.mod.destroy(); } catch (e) { console.error(e); } }
  S.page = page; S.parts = parts; S.mod = null;
  root.innerHTML = '<div class="page-loading" aria-busy="true"></div>';
  window.scrollTo(0, 0);
  try {
    const m = (await (sub ? loadExt(sub.ext) : PAGES[page]())).default;
    if (seq !== S.seq) return;
    S.mod = m;
    await m.render(root, parts.slice(1), ctx);
  } catch (e) {
    if (seq !== S.seq) return;
    console.error(e);
    setHTML(root, errorBox(e, e && e.status === 0 ? '无法连接实验库服务' : '页面渲染失败'));
    NAV.ready = true;
    return;
  }
  if (seq !== S.seq) return;
  NAV.ready = true;
  if (back !== null) navRestore(back, seq);
}

/* ---------------- 实时：事件增量轮询（2 秒） */
async function refreshCounts() {
  try { const r = await api.get('runs?limit=1'); S.running = (r.counts && (r.counts.running || 0) + (r.counts.submitted || 0)) || 0; } catch { /* 保持上一次 */ }
}
function setLive(ok) {
  const el = $('#live');
  S.online = ok;
  el.classList.toggle('off', !ok);
  el.classList.toggle('busy', ok && S.running > 0);
  el.querySelector('span').textContent = !ok ? '实验库离线' : S.running ? `${S.running} 个运行进行中` : '实时 · 只读';
}
async function poll() {
  try {
    if (S.lastEvent === null) {
      const r = await api.get('events?after=-1');
      S.lastEvent = r.last;
      await refreshCounts();
    } else {
      const r = await api.get(`events?after=${S.lastEvent}&limit=500`);
      if (r.events && r.events.length) {
        S.lastEvent = r.last;
        if (r.events.some(e => /^run\./.test(e.type))) await refreshCounts();
        if (S.mod && S.mod.onEvents) { try { S.mod.onEvents(r.events, ctx); } catch (e) { console.error(e); } }
      }
    }
    setLive(true);
  } catch { setLive(false); }
  setTimeout(poll, 2000);
}

/* ---------------- 启动 */
$$('[data-icon]').forEach(s => { s.outerHTML = String(icon(s.dataset.icon)); });
bindTips();
window.addEventListener('hashchange', route);
const skip = $('.skip');
if (skip) skip.addEventListener('click', e => { e.preventDefault(); root.focus(); });
const health = api.get('health').then(h => {
  S.health = h;
  if (!h.dashboard) {
    HOME.page = 'start';
    $$('[data-page]').forEach(a => { if (HOME.classic.includes(a.dataset.page)) a.hidden = true; });
  }
  ctx.allowCancel = !!h.allow_cancel;
  $('#footInfo').textContent = h.initialized_at ? `实验库初始化于 ${fmt.date(h.initialized_at)}` : '实验库尚未初始化';
}).catch(() => {});
// 先取扩展的列表与这个库的情况，再开始路由（#lab/<扩展名> 与首页要靠它们认）；取不到就当没有，别的页面照常
Promise.all([health, api.get('ext').then(r => { ctx.ext = r.ext || []; }).catch(e => console.error(e))]).then(route);
poll();
export {html};
