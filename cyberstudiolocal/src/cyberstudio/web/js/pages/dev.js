/* 开发者工具（#dev/...）：原始记录与追溯信息——运行、实验报告与两两对照、模型版本、算法与协议登记、权限与预算、
   子系统登记、现行文档。这里可以显示 ID、哈希与原始键；所有数字取自 /api，没有记录就如实写“尚无 / 未评测”。
   运行记录分区由 dev-runs.js 渲染（renderRunsSection）；本文件导出 openArtifact(aid)，运行记录也用它打开产物抽屉。 */
import {$, $$, api, chip, emptyState, errorBox, evidence, fmt, html, icon, meter, METRICS, metricInfo, moduleChip,
  markChip, openDrawer, OWNER, ownerText, PRINCIPAL, protocol, raw, runStatus, runTitle, segBar, setHTML, staleMarks, tip, toast, thresholdText, blockedText,
  DOMAIN, EVIDENCE, IMPL, MODULE_STATUS, RUN_STATUS, SOURCES, SPLIT} from '../core.js';

/* ================================================================ 分区与路由 */
const SECTIONS = [
  {id: 'runs', title: '运行记录'},
  {id: 'experiments', title: '实验与对照'},
  {id: 'versions', title: '模型版本'},
  {id: 'registry', title: '算法与协议登记'},
  {id: 'access', title: '权限与预算'},
  {id: 'modules', title: '子系统登记'},
  {id: 'docs', title: '文档'},
];
/** 路由片段 → 分区。#dev 默认运行记录；#dev/comparisons 归在“实验与对照”下 */
function resolve(parts) {
  const [s = 'runs', ...rest] = parts;
  if (s === 'comparisons') return {sec: 'comparisons', nav: 'experiments', rest};
  if (SECTIONS.some(x => x.id === s)) return {sec: s, nav: s, rest};
  return {sec: 'unknown', nav: null, rest: [s, ...rest]};
}
/** 收到这些事件时，提示“有新记录”（不自动重绘，免得打断阅读） */
const FRESH_EVENTS = {
  experiments: /^run\.(submitted|finished)$/, comparisons: /^run\.(submitted|finished)$/,
  versions: /^artifact\.created$/, access: /^budget\./,
};
const APP_PAGES = new Set(['overview', 'lab', 'pipeline', 'evolution', 'research', 'dev', 'task', 'runs', 'compare', 'assets', 'docs']);

const S = {el: null, body: null, fresh: null, ctx: null, seq: 0, sec: null, parts: [], runs: null, reg: null, doc: null};

/* ---------------------------------------------------------------- 取数（短时缓存：同一分区内切换子项不重复请求） */
const cache = new Map();
function get(path, ttl = 30000) {
  const hit = cache.get(path);
  if (hit && Date.now() - hit.t < ttl) return hit.p;
  const p = api.get(path).catch(e => { cache.delete(path); throw e; });
  cache.set(path, {t: Date.now(), p});
  return p;
}

/* ================================================================ 格式（开发者区统一：rad 原值、4 位有效数字、时间到秒） */
const MINUS = '−';
const isNum = fmt.isNum;
const enc = encodeURIComponent;
function num(v, digits = 4) {
  if (!isNum(v)) return '—';
  const a = Math.abs(v);
  let s;
  if (Number.isInteger(v)) s = a >= 10000 ? a.toLocaleString('en-US') : String(a);
  else if (a >= 10000) s = Math.round(a).toLocaleString('en-US');
  else if (a >= 1e-6) s = String(Number(a.toPrecision(digits)));
  else s = a.toExponential(digits - 1).replace(/\.?0+e/, 'e');
  return v < 0 ? MINUS + s : s;
}
/* 带符号的差值用 fmt.signed(v, 格式函数)，数值部分按 num（四位有效数字）、fmt.sig（保留末尾 0）或 toFixed（定位小数）；
   不用它的默认格式（fmt.n 三位有效数字），也不用 fmt.signedPct（通过率之差这里写“个百分点”，不写“%”） */
function dt(ts) {
  if (!ts) return '—';
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return String(ts);
  const p = n => String(n).padStart(2, '0');
  return `${d.getMonth() + 1}月${d.getDate()}日 ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}
const timeEl = ts => (ts ? html`<time datetime="${ts}" title="${ts}">${dt(ts)}</time>` : html`<span class="dim">—</span>`);
function jsonShort(v, n = 80) {
  let s;
  try { s = typeof v === 'string' ? v : JSON.stringify(v); } catch { s = String(v); }
  if (s === undefined) s = 'undefined';
  return s.length > n ? s.slice(0, n) + '…' : s;
}
function joinH(items, sep = ' · ') {
  const out = [];
  items.filter(x => x !== '' && x !== null && x !== undefined && x !== false).forEach((x, i) => { if (i) out.push(sep); out.push(x); });
  return out;
}
const sum = xs => xs.reduce((s, x) => s + x, 0);
const mean = xs => { const v = (xs || []).filter(isNum); return v.length ? sum(v) / v.length : null; };

/* ---------------------------------------------------------------- 小组件 */
function copyBtn(text, label = '复制') {
  return html`<button type="button" class="dev-copy" data-copy="${text}" aria-label="${label}：${text}" title="${label}">${icon('copy')}</button>`;
}
function cut(id, short) { return short && id.length > short + 2 ? id.slice(0, short) + '…' : id; }
/** ID / 哈希原文（等宽），可选复制 */
function idText(id, {copy = false, short = 0} = {}) {
  if (!id) return html`<span class="dim">—</span>`;
  return html`<span class="dev-idw"><code class="dev-id" title="${id}">${cut(id, short)}</code>${copy ? copyBtn(id) : ''}</span>`;
}
function runLink(id, {short = 0} = {}) {
  if (!id) return html`<span class="dim">—</span>`;
  return html`<a class="dev-id dev-link" href="#dev/runs/${enc(id)}" title="运行详情 ${id}">${cut(id, short)}</a>`;
}
/** 产物 ID：点开产物抽屉 */
function artBtn(aid, {short = 0, kind = ''} = {}) {
  if (!aid) return html`<span class="dim">—</span>`;
  return html`<button type="button" class="dev-id dev-link" data-art="${aid}" title="${kind ? kind + ' · ' : ''}查看产物 ${aid}">${cut(aid, short)}</button>`;
}
function secHead(title, note) {
  return html`<header class="dev-sec-head"><h2>${title}</h2>${note ? html`<p>${note}</p>` : ''}</header>`;
}
function block(title, body, {note = '', count = null, id = '', extra = ''} = {}) {
  return html`<section class="dev-block" ${id ? raw(`id="${id}"`) : ''}>
    <div class="dev-block-head"><h3>${title}</h3>${count !== null ? html`<span class="dev-count">${count}</span>` : ''}${extra}</div>
    ${note ? html`<p class="dev-note">${note}</p>` : ''}${body}</section>`;
}
function crumb(href, label) {
  return html`<a class="dev-crumb" href="${href}">${icon('back')}<span>${label}</span></a>`;
}
const line = (ic, body, cls = '') => html`<p class="dev-line ${cls}">${icon(ic)}<span>${body}</span></p>`;
const warnNote = body => html`<div class="dev-warn" role="note">${icon('alert')}<div>${body}</div></div>`;
function kvLines(obj) {
  const ent = Object.entries(obj || {});
  if (!ent.length) return html`<span class="dim">—</span>`;
  return ent.map(([k, v]) => html`<div class="dev-kvline"><code>${k}</code> = <code>${jsonShort(v, 120)}</code></div>`);
}
function plainList(xs) {
  const a = (xs || []).filter(Boolean);
  return a.length ? html`<ul class="dev-ul">${a.map(x => html`<li>${typeof x === 'string' ? x : jsonShort(x, 200)}</li>`)}</ul>` : html`<span class="dim">无</span>`;
}
/** 负责人：团队键（OWNER）与身份（PRINCIPAL）译成人话，其余登记写法按 core.ownerText（整串对照，如“数据团队”→“数据与触觉团队”；
    未收录的只换术语） */
function ownerName(k) {
  if (!k) return '';
  if (Object.hasOwn(OWNER, k)) return OWNER[k];
  const p = PRINCIPAL(k);
  return p !== k ? p : ownerText(k);
}
/** 负责团队（表格格子）：人话名，原始写法放在下方 */
function ownerCell(k) {
  if (!k) return html`<span class="dim">—</span>`;
  const name = ownerName(k);
  return name === k ? html`${k}` : html`<span class="dev-nowrap">${name}</span><span class="dev-sub"><code>${k}</code></span>`;
}

/* 登记原文里的旧称（只提示主视图用语，不改原文） */
const OLD_TERMS = [['隐藏目标', '目标环境'], ['成功率', '通过率'], ['达标', '通过'], ['失败窗', '误差偏大时段'],
  ['响应延迟', '响应滞后'], ['延迟超限', '滞后超限'], ['最大滞后', '响应滞后'], ['实测', '仿真关节角 / 目标环境返回的读数']];
/** texts 里出现旧称时，给一行“登记原文”的用语对照；没有旧称返回空 */
function termHint(texts, lead = '以上文字是登记原文') {
  const all = (texts || []).filter(x => typeof x === 'string').join('\n');
  const hit = OLD_TERMS.filter(([old]) => all.includes(old));
  if (!hit.length) return '';
  return html`<p class="dev-terms">${icon('info')}<span>${lead}，个别用语与主视图不同：${joinH(hit.map(([o, n]) => `“${o}”主视图称“${n}”`), '；')}。</span></p>`;
}

/* ---------------------------------------------------------------- 焦点与页内跳转 */
/** 把焦点移到 el（标题等非交互元素补 tabindex=-1），不再滚动 */
function focusOn(el) {
  if (!el || !el.isConnected) return;
  if (!el.matches('a[href], button, input, select, textarea, summary, [tabindex]')) el.setAttribute('tabindex', '-1');
  el.focus({preventScroll: true});
}
/** 页内跳转：滚到目标，焦点落在目标标题上，Tab 从那里继续 */
function jump(target, head = target) {
  if (!target) return;
  target.scrollIntoView({block: 'start'});
  focusOn(head);
}
/** 窄屏卡片表：按表头给每格补 data-label（表头里的 <small> 注释不计入） */
function labelCells(root) {
  $$('table.dev-cards', root).forEach(t => {
    const heads = $$('thead th', t).map(th => (th.dataset.label
      || [...th.childNodes].filter(n => n.nodeType === Node.TEXT_NODE || (n.nodeType === Node.ELEMENT_NODE && n.tagName !== 'SMALL')).map(n => n.textContent).join('').trim()));
    $$('tbody > tr', t).forEach(tr => [...tr.children].forEach((td, i) => {
      if (heads[i] && !td.hasAttribute('data-label')) td.setAttribute('data-label', heads[i]);
    }));
  });
}

function copyText(t) {
  const ok = () => toast('已复制');
  const fallback = () => {
    const ta = document.createElement('textarea');
    ta.value = t; ta.setAttribute('readonly', ''); ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select();
    try { document.execCommand('copy'); ok(); } catch { toast('复制失败，请手动选择'); }
    ta.remove();
  };
  if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(t).then(ok, fallback);
  else fallback();
}

/* ---------------------------------------------------------------- 指标：标签、单位、方向 */
function metricKind(key, unit) {
  const k = String(key || '').split('/').pop();
  if (/success_rate$|improvement$/.test(k)) return 'ratio';
  if (unit === 'rad' || /_rad$/.test(k)) return 'rad';
  if (unit === 'ms' || /_ms$/.test(k)) return 'ms';
  if (/^cost\./.test(k) || /n_valid$/.test(k)) return 'count';
  return 'num';
}
function senseOf(key) {
  const k = String(key || '').split('/').pop();
  if (METRICS[k]) return METRICS[k].sense;
  if (/success_rate|improvement|interface_ok|registered/.test(k)) return 1;
  if (/^cost\.|rmse|lag|_ms$|residual_scale|err|violation|drop|fail/.test(k)) return -1;
  return 0;
}
function mval(kind, v) {
  if (v === null || v === undefined) return '—';
  if (typeof v === 'boolean') return v ? '是' : '否';
  if (!isNum(v)) return String(v);
  return kind === 'ratio' ? fmt.pct(v, 1) : kind === 'count' ? num(v) : fmt.sig(v);
}
function mdelta(kind, v) {
  if (!isNum(v)) return '—';
  return kind === 'ratio' ? fmt.signed(v * 100, x => x.toFixed(2)) + ' 个百分点' : kind === 'count' ? fmt.signed(v, num) : fmt.signed(v, fmt.sig);
}
function deltaSpan(v, kind, sense) {
  if (!isNum(v)) return html`<span class="delta delta-none">—</span>`;
  const good = sense === 0 || v === 0 ? null : sense * v > 0;
  return html`<span class="delta ${good === null ? '' : good ? 'delta-good' : 'delta-bad'}">${mdelta(kind, v)}</span>`;
}
/** 平均差值：只有各种子方向一致时才按好坏着色（方向不一致时平均值的符号没有意义） */
function meanDeltaSpan(m, kind, sense) {
  const n = isNum(m.n) ? m.n : (m.delta || []).filter(isNum).length;
  const agree = n > 0 && ((m.positive || 0) === n || (m.negative || 0) === n);
  return deltaSpan(m.mean_delta, kind, agree ? sense : 0);
}
/** 指标名：人话标签 + 原始键 */
function mlabel(key) {
  const k = String(key || '');
  const base = k.split('/').pop();
  const node = k.includes('/') ? k.split('/')[0] : '';
  const info = metricInfo(base);
  if (info.label === base) return html`<code>${k}</code>`;
  return html`${info.label}<span class="dev-sub"><code>${k}</code>${node ? ` · 节点 ${node}` : ''}</span>`;
}
/** 逐种子方向汇总：按指标方向说“改善 / 变差”，并列出升降数 */
function dirText(m, sense) {
  const n = isNum(m.n) ? m.n : (m.delta || []).filter(isNum).length;
  const pos = m.positive || 0, neg = m.negative || 0, zero = Math.max(0, n - pos - neg);
  if (!n) return html`<span class="dim">没有可比较的配对</span>`;
  if (zero === n) return html`<span>${n}/${n} 持平</span>`;
  if (!sense) return html`<span>升高 ${pos} · 降低 ${neg}${zero ? ` · 持平 ${zero}` : ''}</span>`;
  const better = sense < 0 ? neg : pos, worse = sense < 0 ? pos : neg;
  const cls = better === n ? 'delta-good' : worse === n ? 'delta-bad' : '';
  const words = sense < 0 ? ['降低', '升高'] : ['升高', '降低'];
  return html`<span class="delta ${cls}">${better}/${n} 改善</span><span class="dev-sub">${words[0]} ${better} · ${words[1]} ${worse}${zero ? ` · 持平 ${zero}` : ''}</span>`;
}

/* ================================================================ 外壳 */
async function render(root, parts, ctx) {
  S.ctx = ctx;
  S.sec = null;
  S.doc = null;
  cache.clear();
  setHTML(root, html`<div class="dev">
    <h1 class="sr-only">开发者工具</h1>
    <p class="dev-banner">${icon('code')}<span><b>开发者工具：</b>原始记录与追溯信息（ID、哈希、事件、产物），说明文字是登记原文。研究结论请看顶栏的五个工作区。</span></p>
    <nav class="dev-nav" aria-label="开发者工具分区"><div class="seg-ctl">${SECTIONS.map(x => html`<a href="#dev/${x.id}" data-sec="${x.id}">${x.title}</a>`)}</div></nav>
    <div class="dev-fresh" role="status" hidden>${icon('info')}<span>实验库有新记录；本分区显示的是打开时的数据。</span><button type="button" class="btn ghost" data-refresh>刷新本分区</button></div>
    <div class="dev-body"></div>
  </div>`);
  S.el = $('.dev', root);
  S.body = $('.dev-body', S.el);
  S.fresh = $('.dev-fresh', S.el);
  S.el.addEventListener('click', onClick);
  await show(parts);
}

async function show(parts, {force = false} = {}) {
  if (!S.el) return;
  // 开着的抽屉已由 app.js 在路由开始时关掉（core.closeDrawer：焦点回到触发元素），下面的 hadFocus 据此成立，
  // 重绘后焦点落到新视图的标题上，不会掉到 body
  S.parts = parts;
  const {sec, nav, rest} = resolve(parts);
  const seq = ++S.seq;
  $$('.dev-nav a', S.el).forEach(a => { if (a.dataset.sec === nav) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
  if (S.runs) { try { if (S.runs.destroy) S.runs.destroy(); } catch (e) { console.error(e); } S.runs = null; }
  const prev = S.sec;
  const moved = prev !== null;   // 开发者区内的切换（首次进入时 app.js 已滚到顶部）
  const hadFocus = S.el.contains(document.activeElement);
  S.fresh.hidden = true;
  // 同一分区内切换子项（选版本、开实验）：先在后台渲染再替换，避免页面跳动；换分区则立即显示“读取中”
  const same = prev === sec && sec !== 'runs' && !force;
  S.sec = sec;
  const host = document.createElement('div');
  host.className = 'dev-sec';
  const tok = {alive: () => seq === S.seq && !!S.el};
  if (!same) {
    setHTML(host, html`<p class="dev-loading" aria-busy="true">读取中…</p>`);
    S.body.replaceChildren(host);
    if (prev !== null && prev !== sec) toTop();
  }
  if (same) S.body.setAttribute('aria-busy', 'true');
  let after = null;
  try {
    after = await RENDER[sec](host, rest, tok);
  } catch (e) {
    if (!tok.alive()) return;
    console.error(e);
    setHTML(host, html`<div class="panel">${errorBox(e, e && e.status === 0 ? '无法连接实验库服务' : '读取失败')}</div>`);
  }
  if (!tok.alive()) return;
  S.body.removeAttribute('aria-busy');
  if (same || !host.isConnected) S.body.replaceChildren(host);
  labelCells(host);
  if (typeof after === 'function') after({moved, prevSec: prev});
  // 焦点原在本页、随旧内容一起被移除（点了列表里的链接、返回、刷新）：落到新视图的标题上，不滚动
  const ae = document.activeElement;
  if (moved && hadFocus && (!ae || ae === document.body)) focusOn($('h2, h3', host));
}

/** 分区内容换成另一个视图时回到分区顶部（只在已经滚过时；顶部留出吸顶栏的高度） */
function toTop() {
  if (!S.el) return;
  const pad = parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0;
  const y = S.el.getBoundingClientRect().top + window.scrollY - pad;
  if (window.scrollY > y + 8) window.scrollTo(0, Math.max(0, y));
}

function onClick(e) {
  const t = e.target;
  if (!(t instanceof Element)) return;
  const art = t.closest('[data-art]');
  if (art) { e.preventDefault(); openArtifact(art.dataset.art); return; }
  const cp = t.closest('[data-copy]');
  if (cp) { copyText(cp.dataset.copy); return; }
  if (t.closest('[data-refresh]')) { cache.clear(); show(S.parts, {force: true}); return; }
  const al = t.closest('[data-algo]');
  if (al) { openAlgo(al.dataset.algo); return; }
  const tk = t.closest('[data-task]');
  if (tk) { openTask(tk.dataset.task); return; }
  const toc = t.closest('[data-toc]');
  if (toc) { jump(document.getElementById(toc.dataset.toc)); return; }
  const mdA = t.closest('.dev-md a[href^="#"]');
  if (mdA) {
    // 文档内的锚点（#标题）不是面板路由：就地滚到对应标题并把焦点移过去，不切换页面
    const h = mdA.getAttribute('href').slice(1);
    let first = h.split('/')[0];
    try { first = decodeURIComponent(first); } catch { /* 保持原样 */ }
    if (!APP_PAGES.has(first)) {
      e.preventDefault();
      let key = h;
      try { key = decodeURIComponent(h); } catch { /* 保持原样 */ }
      jump(document.getElementById('md-' + slugBase(key)) || document.getElementById(key));
    }
    return;
  }
  if (t.closest('a, button, summary, input, select, textarea, label')) return;
  const tr = t.closest('tr[data-href]');
  if (tr && !String(window.getSelection && window.getSelection()).trim()) location.hash = tr.dataset.href;
}

const RENDER = {
  runs: renderRuns,
  experiments: (h, r, t) => (r[0] ? secExperiment(h, r[0], t) : secExperiments(h, t, false)),
  comparisons: (h, r, t) => (r[0] ? secComparison(h, r[0], t) : secExperiments(h, t, true)),
  versions: secVersions,
  registry: secRegistry,
  access: secAccess,
  modules: secModules,
  docs: secDocs,
  unknown: async (h, r) => {
    setHTML(h, html`<div class="panel">${emptyState('没有这个分区', `“${r[0]}”不是开发者工具的分区，请从上方选择。`)}</div>`);
  },
};

/* ================================================================ 运行记录（dev-runs.js） */
async function renderRuns(host, rest, tok) {
  let mod;
  try {
    mod = await import('./dev-runs.js');
  } catch (e) {
    console.error(e);
    if (tok.alive()) setHTML(host, html`<div class="panel">${errorBox(e, '运行记录模块加载失败')}</div>`);
    return;
  }
  if (!tok.alive()) return;
  if (typeof mod.renderRunsSection !== 'function') {
    setHTML(host, html`<div class="panel">${errorBox(new Error('dev-runs.js 没有导出 renderRunsSection'), '运行记录模块加载失败')}</div>`);
    return;
  }
  let h = null;
  try {
    h = await mod.renderRunsSection(host, rest, S.ctx);
  } catch (e) {
    console.error(e);
    if (tok.alive()) setHTML(host, html`<div class="panel">${errorBox(e, e && e.status === 404 ? '运行不存在' : '运行记录读取失败')}</div>`);
    return;
  }
  if (!tok.alive()) { if (h && h.destroy) { try { h.destroy(); } catch (e) { console.error(e); } } return; }
  S.runs = h || null;
}

/* ================================================================ 实验与对照 */
const EXP_PHASE = {complete: ['done', '已完成'], running: ['live', '运行中'], incomplete: ['warn', '未完成'], rejected: ['bad', '被拒绝']};
const EXP_KIND = {retarget: '动作重定向', mimic: '跟踪控制', physics: '物理建模', robustness: '鲁棒性', sim2real: '仿真到真机',
  pipeline: '管线', custom: '自定义'};
const ARM_ROLE = {control: '对照组', treatment: '处理组'};
const FIXED_LABEL = {task: '任务', scorer: '评分规则', domain: '评测环境', eval_seeds: '评测种子', robot: '机器人模型',
  hardware: '硬件', budget: '预算'};
const CAT = {model: '模型预测', control: '控制表现', cost: '成本与预算'};

function expPhase(e) {
  const [k, t] = EXP_PHASE[e.phase] || ['neutral', e.phase || e.status || '—'];
  return chip(k, t, e.phase === 'incomplete' ? '没有运行在执行，但实验报告尚未生成' : '');
}
/** 报告的过期状态：列表里是标记，详情页另写出原因 */
const reportChips = x => staleMarks(x, true).map(markChip);
function reportNote(x) {
  const ms = staleMarks(x, true);
  return ms.length ? warnNote(joinH(ms.map(m => html`<b>${m.text}</b>：${m.help}`), '；')) : '';
}
function runCounts(runs) {
  const ent = Object.entries(runs || {});
  if (!ent.length) return '没有运行';
  return `${sum(ent.map(([, v]) => v))} 个：` + ent.map(([k, v]) => `${RUN_STATUS[k] || k} ${v}`).join('，');
}
function expResult(e) {
  const arm = ((e.summary || {}).arms || [])[0];
  if (!arm) return html`<span class="dim">${e.has_report ? '报告里没有对照结果' : '报告未生成'}</span>`;
  const ms = (arm.metrics || []).filter(m => m.category !== 'cost');
  const head = html`<code>${arm.arm}</code> 对比 <code>${arm.vs}</code> · 有效配对 ${arm.valid_pairs ?? '—'}`;
  const m = ms[0];
  if (!m) return html`<span>${head}</span><span class="dev-sub">没有声明模型或控制指标</span>`;
  const kind = metricKind(m.metric, m.unit), sense = senseOf(m.metric);
  return html`<span>${head}</span><span class="dev-sub">${metricInfo(m.metric).label}：平均差值 ${meanDeltaSpan(m, kind, sense)}${kind === 'rad' ? ' rad' : ''}，${dirLine(m, sense)}${ms.length > 1 ? `；另 ${ms.length - 1} 项指标` : ''}</span>`;
}
function dirLine(m, sense) {
  const n = isNum(m.n) ? m.n : 0, pos = m.positive || 0, neg = m.negative || 0;
  if (!n) return '没有可比较的配对';
  if (!sense) return `升高 ${pos} · 降低 ${neg}（共 ${n}）`;
  return `${sense < 0 ? neg : pos}/${n} 个种子改善`;
}

async function secExperiments(host, tok, focusCmp) {
  const [ex, cm] = await Promise.all([get('experiments'), get('comparisons').catch(e => ({error: e}))]);
  if (!tok.alive()) return;
  const exps = ex.experiments || [];
  const expRows = exps.map(e => {
    const href = `dev/experiments/${enc(e.experiment_id)}`;
    return html`<tr class="click" data-href="${href}">
      <td class="dev-c-main"><a class="dev-strong" href="#${href}">${e.title || e.experiment_id}</a>
        <span class="dev-sub">${idText(e.experiment_id)} · ${EXP_KIND[e.kind] || e.kind}${(e.pdf_refs || []).length ? ` · 总规划编号 ${e.pdf_refs.join(' ')}` : ''}</span></td>
      <td>${PRINCIPAL(e.created_by)}<span class="dev-sub">${timeEl(e.created_at)}</span></td>
      <td>${expPhase(e)}<span class="dev-chipline">${reportChips(e)}</span></td>
      <td>${joinH((e.arms || []).map(a => html`<code>${a}</code>`), ' vs ')}<span class="dev-sub">种子 ${(e.seeds || []).join(', ') || '—'}</span></td>
      <td>${runCounts(e.runs)}<span class="dev-sub">报告${e.has_report ? '已生成' : '未生成'}</span></td>
      <td class="dev-c-wide">${expResult(e)}</td></tr>`;
  });
  const expTable = exps.length ? html`<div class="panel tbl-scroll"><table class="tbl dev-tbl dev-cards">
      <thead><tr><th>实验</th><th>发起</th><th>状态</th><th>实验臂与种子</th><th>运行</th><th>对照结果（第一个处理组）</th></tr></thead>
      <tbody>${expRows}</tbody></table></div>`
    : html`<div class="panel">${emptyState('尚无实验记录', '实验规格（ExperimentSpec）由 cyber experiment run 或 SDK 提交后出现在这里。')}</div>`;

  let cmpBody, cmpCount = null;
  if (cm.error) cmpBody = html`<div class="panel">${errorBox(cm.error, '两两对照读取失败')}</div>`;
  else {
    const cmps = cm.comparisons || [];
    cmpCount = cmps.length;
    cmpBody = !cmps.length
      ? line('info', html`暂无两两对照记录（任意两次运行的单独比较，由 <code>cyber compare RUN_A RUN_B --interventions …</code> 生成）。`)
      : html`<div class="panel tbl-scroll"><table class="tbl dev-tbl dev-cards"><thead><tr><th>对照</th><th>判定</th><th>运行 A</th><th>运行 B</th><th>所属实验</th><th>发起</th></tr></thead>
        <tbody>${cmps.map(c => {
          const href = `dev/comparisons/${enc(c.comparison_id)}`;
          return html`<tr class="click" data-href="${href}">
            <td><a class="dev-id dev-link" href="#${href}">${c.comparison_id}</a></td>
            <td>${c.valid ? chip('done', '可配对') : chip('warn', '仅描述性并列')}<span class="dev-chipline">${reportChips(c)}</span><span class="dev-sub">${(c.summary || {}).verdict || ''}</span></td>
            <td>${runLink((c.runs || [])[0])}</td><td>${runLink((c.runs || [])[1])}</td>
            <td>${c.experiment_id ? html`<a class="dev-id dev-link" href="#dev/experiments/${enc(c.experiment_id)}">${c.experiment_id}</a>` : html`<span class="dim">—</span>`}</td>
            <td>${PRINCIPAL(c.created_by)}<span class="dev-sub">${timeEl(c.created_at)}</span></td></tr>`;
        })}</tbody></table></div>`;
  }
  setHTML(host, html`${secHead('实验与对照', '实验规格声明一个干预变量、其余条件固定，报告按种子配对比较处理组与对照组；两两对照是任意两次运行的单独比较。')}
    ${block('实验', expTable, {count: exps.length})}
    ${block('两两对照', cmpBody, {count: cmpCount, id: 'devCmp'})}`);
  return focusCmp ? () => jump($('#devCmp', S.body), $('#devCmp h3', S.body)) : null;
}

function armName(name, arms) {
  const a = arms.get(name);
  return html`<code>${name}</code>${a && ARM_ROLE[a.role] ? `（${ARM_ROLE[a.role]}）` : ''}`;
}
function pairedText(p) {
  if (!p) return html`<span class="dim">无回合级评测</span>`;
  const nodes = p.by_node ? Object.entries(p.by_node) : [['', p]];
  return nodes.map(([node, x]) => html`<div class="dev-kvline">${node ? html`<code>${node}</code>：` : ''}配对 ${x.n_pairs} 回合 · 都通过 ${x.both_success} · 仅 A ${x.a_only} · 仅 B ${x.b_only} · ${isNum(x.delta_pp) ? `通过率差 ${fmt.signed(x.delta_pp, v => v.toFixed(1))} 个百分点` : '差值停算（配对无效）'}</div>`);
}
function pairDetail(p) {
  return html`${(p.undeclared || []).length ? html`<div class="dev-sub">未声明差异：${p.undeclared.map(u => html`<div class="dev-kvline"><code>${u.path}</code>：A <code>${jsonShort(u.a)}</code> · B <code>${jsonShort(u.b)}</code></div>`)}</div>` : ''}
    ${(p.condition_mismatch || []).length ? html`<div class="dev-sub">条件不一致：${p.condition_mismatch.map(c => html`<div class="dev-kvline">${FIXED_LABEL[c.condition] || c.condition} <code>${c.condition}</code>：<code>${jsonShort(c.a)}</code> ≠ <code>${jsonShort(c.b)}</code></div>`)}</div>` : ''}`;
}

function metricRow(m, seeds) {
  const kind = metricKind(m.metric, m.unit), sense = senseOf(m.metric);
  const a = m.a || [], b = m.b || [], dl = m.delta || [];
  return html`<tr>
    <td>${mlabel(m.metric)}</td>
    <td>${evidence(m.evidence, m.fixture_lineage)}</td>
    ${seeds.map((s, i) => html`<td class="r dev-pair">${mval(kind, a[i])} / ${mval(kind, b[i])}<span class="dev-sub">${deltaSpan(dl[i], kind, sense)}</span></td>`)}
    <td class="r dev-pair">${mval(kind, mean(a))} / ${mval(kind, mean(b))}</td>
    <td class="r dev-pair">${meanDeltaSpan(m, kind, sense)}${isNum(m.std_delta) ? html`<span class="dev-sub">标准差 ${kind === 'ratio' ? (m.std_delta * 100).toFixed(2) + ' 个百分点' : kind === 'count' ? num(m.std_delta) : fmt.sig(m.std_delta)}</span>` : ''}</td>
    <td>${dirText(m, sense)}</td></tr>`;
}

function armResult(arm, spec, arms) {
  const pairs = arm.pairs || [];
  // 报告的逐种子数组只含两侧运行都存在的种子（缺运行的种子不占位），按配对顺序对齐
  const seeds = pairs.filter(p => p.status !== 'missing' && p.run_a && p.run_b).map(p => p.seed);
  const declared = spec.metrics || {};
  const byCat = {model: [], control: [], cost: []};
  (arm.metrics || []).forEach(m => (byCat[m.category] || (byCat[m.category] = [])).push(m));
  const vs = arm.vs, tr = arm.arm;
  const cats = Object.entries(byCat).map(([c, ms]) => {
    if (!ms.length) {
      return html`<div class="dev-cat"><h4>${CAT[c] || c}</h4><p class="dim">${(declared[c] || []).length ? '已声明，但报告里没有数值' : '未声明这一类指标'}</p></div>`;
    }
    return html`<div class="dev-cat"><h4>${CAT[c] || c}</h4><div class="tbl-scroll"><table class="tbl dev-tbl dev-cards">
      <thead><tr><th>指标</th><th>证据</th>${seeds.map(s => html`<th class="r">种子 ${s}<small>A ${vs} / B ${tr}</small></th>`)}<th class="r">平均<small>A ${vs} / B ${tr}</small></th><th class="r">平均差值<small>B − A</small></th><th>方向</th></tr></thead>
      <tbody>${ms.map(m => metricRow(m, seeds))}</tbody></table></div></div>`;
  });
  const valid = arm.valid_pairs ?? pairs.filter(p => p.valid).length;
  const pairRows = pairs.map(p => html`<tr>
    <td class="r">${p.seed}</td>
    <td>${runLink(p.run_a)}</td><td>${runLink(p.run_b)}</td>
    <td>${p.status === 'missing' ? chip('warn', '缺运行') : p.valid ? chip('done', '有效') : chip('bad', '无效')}</td>
    <td class="dev-c-wide">${p.verdict || (p.status === 'missing' ? '这个种子缺少一侧的运行，无法配对' : '—')}${pairDetail(p)}</td>
    <td>${pairedText(p.paired)}</td></tr>`);
  return html`<article class="panel dev-arm">
    <header class="dev-arm-head"><h3>${armName(tr, arms)} 对比 ${armName(vs, arms)}</h3>${chip(pairs.length && valid === pairs.length ? 'done' : 'warn', `有效配对 ${valid}/${pairs.length}`)}</header>
    <p class="dev-note">${joinH([(arms.get(tr) || {}).description ? html`<code>${tr}</code>：${arms.get(tr).description}` : '', (arms.get(vs) || {}).description ? html`<code>${vs}</code>：${arms.get(vs).description}` : ''], '；')}</p>
    ${cats}
    <div class="dev-cat"><h4>逐种子配对</h4><div class="tbl-scroll"><table class="tbl dev-tbl dev-cards">
      <thead><tr><th class="r">种子</th><th>对照组运行（A）</th><th>处理组运行（B）</th><th>配对</th><th>判定说明</th><th>逐回合配对</th></tr></thead>
      <tbody>${pairRows}</tbody></table></div></div></article>`;
}

function expStatus(e, d, eid) {
  const rep = d.report;
  if (e.phase === 'rejected') {
    const errs = (e.summary || {}).errors || [];
    return html`<div class="panel errbox">${icon('alert')}<div><b>实验在提交阶段被拒绝，没有创建运行${(e.summary || {}).arm ? `（实验臂 ${e.summary.arm}）` : ''}</b>
      ${errs.length ? html`<ul class="dev-ul">${errs.map(x => html`<li>${typeof x === 'string' ? x : html`${x.field ? html`<code>${x.field}</code>：` : ''}${x.message || jsonShort(x, 200)}`}</li>`)}</ul>` : html`<p>没有登记拒绝原因。</p>`}</div></div>`;
  }
  if (!rep && d.report_integrity) {
    return html`<div class="panel errbox">${icon('alert')}<div><b>实验报告文件缺失或损坏</b><p>${d.report_integrity.detail || ''}${e.report_artifact ? html`（产物 ${artBtn(e.report_artifact)}）` : ''}。可执行 <code>cyber experiment report ${eid}</code> 重新生成。</p></div></div>`;
  }
  if (!rep && e.phase === 'running') {
    return html`<div class="panel">${emptyState('报告尚未生成', `${e.active_runs} 个运行尚未结束。同步提交的实验在全部运行结束后由提交进程生成报告；以 --detach 提交的，在运行结束后执行 cyber experiment report ${eid}。`, 'wait')}</div>`;
  }
  if (!rep) {
    return html`<div class="panel">${emptyState('报告未生成', e.n_runs ? `没有运行在执行，但实验报告尚未生成（例如以 --detach 提交，或提交进程中断）。执行 cyber experiment report ${eid} 生成。` : '这个实验没有登记任何运行。', 'wait')}</div>`;
  }
  if (e.report_stale) return warnNote(html`报告生成时仍有运行未结束，内容不完整。运行全部结束后执行 <code>cyber experiment report ${eid}</code> 更新。`);
  return '';
}

async function secExperiment(host, eid, tok) {
  let d;
  try { d = await get('experiments/' + enc(eid)); } catch (e) {
    if (!tok.alive()) return null;
    setHTML(host, html`${crumb('#dev/experiments', '全部实验')}<div class="panel">${e.status === 404 ? emptyState('实验不存在', `实验库里没有 ${eid}。`, 'bad') : errorBox(e)}</div>`);
    return toTop;
  }
  if (!tok.alive()) return null;
  const e = d.experiment || {}, rep = d.report, spec = e.spec || {};
  const arms = new Map((spec.arms || []).map(a => [a.name, a]));
  const base = spec.base || {};
  const declared = spec.metrics || {};
  const armOrder = new Map((spec.arms || []).map((a, k) => [a.name, k]));
  const runs = (d.runs || []).slice().sort((a, b) => (armOrder.get(a.arm) ?? 99) - (armOrder.get(b.arm) ?? 99)
    || String(a.arm).localeCompare(String(b.arm)) || (a.seed ?? 0) - (b.seed ?? 0));
  const declaredKeys = [...(declared.model || []), ...(declared.control || [])];

  const head = html`<article class="panel pad dev-head2">
    <div class="dev-head2-top"><div><h2>${e.title || eid}</h2><p class="dev-sub">${idText(eid, {copy: true})}</p></div>
      <div class="dev-chips">${expPhase(e)}${e.report_stale ? chip('warn', '报告不完整') : ''}${reportChips(e)}</div></div>
    <dl class="kv dev-kv">
      <dt>假设</dt><dd>${spec.hypothesis || '—'}</dd>
      <dt>类型</dt><dd>${EXP_KIND[e.kind] || e.kind || '—'} <code>${e.kind || ''}</code></dd>
      <dt>发起</dt><dd>${PRINCIPAL(e.created_by)} <code>${e.created_by || ''}</code>${e.session && !String(e.created_by || '').includes(e.session) ? html` · 会话 <code>${e.session}</code>` : ''} · ${timeEl(e.created_at)}</dd>
      <dt>总规划编号</dt><dd>${(spec.pdf_refs || []).join(' · ') || '—'}</dd>
      <dt>规格摘要</dt><dd>${idText(e.spec_sha, {copy: true, short: 16})}</dd>
      <dt>报告产物</dt><dd>${e.report_artifact ? artBtn(e.report_artifact, {kind: 'ExperimentReport'}) : html`<span class="dim">未生成</span>`}${rep && rep.note ? html`<span class="dev-sub">报告备注：${rep.note}</span>` : ''}</dd>
      <dt>运行</dt><dd>${e.n_runs ?? runs.length} 个${e.active_runs ? `，其中 ${e.active_runs} 个未结束` : ''}</dd>
    </dl></article>`;

  const design = html`<div class="panel pad"><dl class="kv dev-kv">
    <dt>干预变量</dt><dd>${(spec.interventions || []).length ? joinH(spec.interventions.map(k => html`<code class="dev-key">${k}</code>`), ' ') : html`<span class="dim">未声明</span>`}</dd>
    <dt>固定条件</dt><dd>${(spec.fixed || []).length ? joinH(spec.fixed.map(k => html`<span class="dev-tag">${FIXED_LABEL[k] || k}<code>${k}</code></span>`), ' ') : html`<span class="dim">未声明</span>`}</dd>
    <dt>种子</dt><dd>${(spec.seeds || []).join(', ') || '—'}</dd>
    <dt>预算</dt><dd>${Object.keys(spec.budget || {}).length ? joinH(Object.entries(spec.budget).map(([k, v]) => html`${metricInfo('cost.' + k).label !== 'cost.' + k ? metricInfo('cost.' + k).label : k} ${num(v)} <code>${k}</code>`), '；') : html`<span class="dim">未声明</span>`}<span class="dev-sub">每个实验臂 × 种子各自的预算，两组必须一致</span></dd>
    <dt>声明指标</dt><dd>${Object.keys(CAT).map(c => html`<div class="dev-kvline">${CAT[c]}：${(declared[c] || []).length ? joinH(declared[c].map(k => html`<code>${k}</code>`), ' ') : html`<span class="dim">未声明</span>`}</div>`)}</dd>
    ${spec.notes ? html`<dt>备注</dt><dd>${spec.notes}</dd>` : ''}
    ${Object.keys(spec.stop || {}).length ? html`<dt>停止条件</dt><dd>${kvLines(spec.stop)}</dd>` : ''}
    ${(spec.pending || []).length ? html`<dt>待确认</dt><dd>${pendingList(spec.pending)}</dd>` : ''}
  </dl></div>
  <div class="panel tbl-scroll dev-mt"><table class="tbl dev-tbl dev-cards"><thead><tr><th>实验臂</th><th>角色</th><th>说明</th><th>覆盖的配置</th></tr></thead>
    <tbody>${(spec.arms || []).map(a => html`<tr><td><code>${a.name}</code></td><td>${ARM_ROLE[a.role] || a.role}</td><td>${a.description || '—'}</td><td>${Object.keys(a.overrides || {}).length ? kvLines(a.overrides) : html`<span class="dim">无（沿用基础规格）</span>`}</td></tr>`)}</tbody></table></div>
  <div class="panel tbl-scroll dev-mt"><table class="tbl dev-tbl dev-cards"><caption class="dev-cap">基础运行规格：${base.title || '—'} · 管线 ${base.pipeline || '—'} · <code>${base.schema_version || ''}</code>${Object.keys(base.tags || {}).length ? html` · 标签 ${joinH(Object.entries(base.tags).map(([k, v]) => html`<code>${k}=${jsonShort(v, 40)}</code>`), '，')}` : ''}${Object.keys(base.budget || {}).length ? html` · 预算 ${joinH(Object.entries(base.budget).map(([k, v]) => html`<code>${k}=${num(v)}</code>`), '，')}` : ''}</caption>
    <thead><tr><th>节点</th><th>算子</th><th>输入</th><th>配置</th></tr></thead>
    <tbody>${(base.nodes || []).map(n => html`<tr><td><code>${n.id}</code></td><td><code>${n.op}</code></td><td>${kvLines(n.inputs)}</td><td>${kvLines(n.config)}</td></tr>`)}</tbody></table></div>`;

  const results = rep ? (rep.arms || []).map(arm => armResult(arm, spec, arms)) : '';
  const runRows = runs.map(r => html`<tr>
    <td>${runLink(r.run_id)}</td><td>${armName(r.arm, arms)}</td><td class="r">${r.seed ?? '—'}</td><td>${runStatus(r.status)}</td>
    <td>${evidence(r.evidence_kind)}</td>
    <td>${declaredKeys.length ? declaredKeys.map(k => html`<div class="dev-kvline">${metricInfo(k).label}：${mval(metricKind(k), (r.metrics || {})[k])}</div>`) : html`<span class="dim">—</span>`}</td>
    <td class="r">${num((r.cost || {}).hidden_probes)}</td>
    <td class="r">${isNum((r.cost || {}).wall_s) ? r.cost.wall_s.toFixed(1) + ' 秒' : '—'}</td>
    <td>${timeEl(r.created_at)}</td></tr>`);

  setHTML(host, html`${crumb('#dev/experiments', '全部实验')}
    ${head}
    ${expStatus(e, d, eid)}${reportNote(e)}
    ${block('实验设计', design)}
    ${rep ? block('对照结果', results.length ? results : html`<div class="panel">${emptyState('报告里没有处理组', '实验规格只有对照组时不产生配对比较。')}</div>`, {note: `A 为对照组、B 为处理组；差值 = B − A。rad 为弧度原值。${rep.complete === false ? '报告不完整。' : ''}`}) : ''}
    ${block('实验运行', runs.length ? html`<div class="panel tbl-scroll"><table class="tbl dev-tbl dev-cards"><thead><tr><th>运行</th><th>实验臂</th><th class="r">种子</th><th>状态</th><th>证据</th><th>声明指标（模型 / 控制）</th><th class="r">目标环境探测</th><th class="r">计算耗时</th><th>创建</th></tr></thead><tbody>${runRows}</tbody></table></div>`
      : html`<div class="panel">${emptyState('没有运行', e.phase === 'rejected' ? '实验在提交阶段被拒绝，没有创建运行。' : '这个实验没有登记运行。')}</div>`, {count: runs.length})}`);
  return toTop;
}

async function secComparison(host, cid, tok) {
  let d;
  try { d = await get('comparisons/' + enc(cid)); } catch (e) {
    if (!tok.alive()) return null;
    setHTML(host, html`${crumb('#dev/comparisons', '实验与对照')}<div class="panel">${e.status === 404 ? emptyState('对照不存在', `实验库里没有 ${cid}。`, 'bad') : errorBox(e)}</div>`);
    return toTop;
  }
  if (!tok.alive()) return null;
  const c = d.comparison || {}, r = d.report;
  const runs = c.runs || [];
  const head = html`<article class="panel pad dev-head2">
    <div class="dev-head2-top"><div><h2>两两对照</h2><p class="dev-sub">${idText(cid, {copy: true})}</p></div>
      <div class="dev-chips">${c.valid ? chip('done', '可配对') : chip('warn', '仅描述性并列')}${reportChips(c)}</div></div>
    <dl class="kv dev-kv">
      <dt>运行 A</dt><dd>${runLink(runs[0] || (r || {}).run_a)}</dd>
      <dt>运行 B</dt><dd>${runLink(runs[1] || (r || {}).run_b)}</dd>
      <dt>所属实验</dt><dd>${c.experiment_id ? html`<a class="dev-id dev-link" href="#dev/experiments/${enc(c.experiment_id)}">${c.experiment_id}</a>` : html`<span class="dim">无（单独发起）</span>`}</dd>
      <dt>发起</dt><dd>${PRINCIPAL(c.created_by)} <code>${c.created_by || ''}</code> · ${timeEl(c.created_at)}</dd>
      <dt>报告产物</dt><dd>${c.report_artifact ? artBtn(c.report_artifact, {kind: 'ComparisonReport'}) : html`<span class="dim">—</span>`}</dd>
    </dl></article>`;
  if (!r) {
    setHTML(host, html`${crumb('#dev/comparisons', '实验与对照')}${head}<div class="panel">${d.report_integrity
      ? errorBox({message: d.report_integrity.detail || ''}, '对照报告文件缺失或损坏')
      : emptyState('对照报告缺失', '索引里有这条对照，但没有报告产物。', 'bad')}</div>`);
    return toTop;
  }
  const ev = x => (x ? evidence(x.kind, x.fixture_lineage) : html`<span class="dim">—</span>`);
  const secs = Object.entries(r.sections || {}).map(([cat, rows]) => html`<div class="dev-cat"><h4>${CAT[cat] || cat}</h4>${rows.length
    ? html`<div class="tbl-scroll"><table class="tbl dev-tbl dev-cards"><thead><tr><th>指标</th><th class="r">A</th><th class="r">B</th><th class="r">差值（B − A）</th><th>证据 A</th><th>证据 B</th></tr></thead>
      <tbody>${rows.map(x => { const k = metricKind(x.metric, x.unit); return html`<tr><td>${mlabel(x.metric)}</td><td class="r">${mval(k, x.a)}</td><td class="r">${mval(k, x.b)}</td>
        <td class="r">${deltaSpan(x.delta, k, senseOf(x.metric))}${x.delta === null || x.delta === undefined ? html`<span class="dev-sub">${r.valid ? '' : '配对无效，不计算差值'}</span>` : ''}</td>
        <td>${ev((x.evidence || {}).a)}</td><td>${ev((x.evidence || {}).b)}</td></tr>`; })}</tbody></table></div>`
    : html`<p class="dim">没有这一类指标</p>`}</div>`);
  const conds = r.conditions || {};
  const ckeys = [...new Set([...Object.keys(conds.a || {}), ...Object.keys(conds.b || {})])];
  const condTable = ckeys.length ? html`<div class="tbl-scroll"><table class="tbl dev-tbl dev-cards"><thead><tr><th>条件</th><th>A</th><th>B</th><th>一致</th></tr></thead>
    <tbody>${ckeys.map(k => { const a = (conds.a || {})[k], b = (conds.b || {})[k]; const same = JSON.stringify(a) === JSON.stringify(b);
      return html`<tr><td>${FIXED_LABEL[k] || k} <code>${k}</code></td><td><code>${jsonShort(a, 120)}</code></td><td><code>${jsonShort(b, 120)}</code></td><td>${same ? chip('done', '一致') : chip('bad', '不一致')}</td></tr>`; })}</tbody></table></div>` : html`<p class="dim">报告没有记录条件</p>`;
  const und = r.undeclared_diffs || [];
  const p = r.paired_episodes;
  const perSeed = p ? Object.entries(p.by_node || {'': p}).map(([node, x]) => Object.entries(x.per_seed || {}).map(([s, y]) => html`<tr><td>${node ? html`<code>${node}</code>` : '—'}</td><td class="r">${s}</td><td class="r">${y.n}</td><td class="r">${y.a}</td><td class="r">${y.b}</td></tr>`)) : [];
  setHTML(host, html`${crumb('#dev/comparisons', '实验与对照')}${head}
    <div class="dev-verdict ${r.valid ? 'ok' : 'warn'}" role="note">${icon(r.valid ? 'check' : 'alert')}<span>${r.verdict || '—'}</span></div>${reportNote(c)}
    ${block('声明', html`<div class="panel pad"><dl class="kv dev-kv">
      <dt>声明的干预</dt><dd>${(r.interventions || []).length ? joinH(r.interventions.map(k => html`<code class="dev-key">${k}</code>`), ' ') : html`<span class="dim">无</span>`}</dd>
      <dt>要求固定</dt><dd>${(r.fixed || []).length ? joinH(r.fixed.map(k => html`<span class="dev-tag">${FIXED_LABEL[k] || k}<code>${k}</code></span>`), ' ') : html`<span class="dim">无</span>`}</dd>
      <dt>证据</dt><dd>A ${ev(typeof (r.evidence || {}).a === 'string' ? {kind: r.evidence.a} : null)} · B ${ev(typeof (r.evidence || {}).b === 'string' ? {kind: r.evidence.b} : null)} · 指标最弱证据 ${evidence(r.metric_evidence_kind)}</dd>
      <dt>全部配置差异</dt><dd>${(r.diffs || []).length} 项，其中未声明 ${und.length} 项</dd>
      ${r.note ? html`<dt>备注</dt><dd>${r.note}</dd>` : ''}</dl></div>`)}
    ${block('固定条件核对', html`<div class="panel">${condTable}</div>`, {note: (r.condition_mismatch || []).length ? `不一致：${r.condition_mismatch.map(x => FIXED_LABEL[x.condition] || x.condition).join('、')}` : ''})}
    ${block('指标', html`<div class="panel pad">${secs.length ? secs : html`<p class="dim">报告没有指标分段</p>`}</div>`)}
    ${block('逐回合配对', p ? html`<div class="panel pad">${pairedText(p)}${perSeed.flat().length ? html`<div class="tbl-scroll dev-mt"><table class="tbl dev-tbl dev-cards"><thead><tr><th>评测节点</th><th class="r">种子</th><th class="r">配对回合</th><th class="r">A 通过</th><th class="r">B 通过</th></tr></thead><tbody>${perSeed}</tbody></table></div>` : ''}</div>`
      : html`<div class="panel">${emptyState('没有回合级配对', '两次运行没有共同的评测回合（例如只比较了模型指标）。')}</div>`)}
    ${block('未声明的配置差异', und.length ? html`<div class="panel tbl-scroll"><table class="tbl dev-tbl dev-cards"><thead><tr><th>配置路径</th><th>A</th><th>B</th></tr></thead>
      <tbody>${und.map(x => html`<tr><td><code>${x.path}</code></td><td><code>${jsonShort(x.a, 160)}</code></td><td><code>${jsonShort(x.b, 160)}</code></td></tr>`)}</tbody></table></div>`
      : line('check', '没有未声明的差异：两次运行只在声明的干预上不同。'), {count: und.length, note: und.length ? '这些差异超出了声明的干预，阻止单因素结论。' : ''})}`);
  return toTop;
}

/* ================================================================ 模型版本（数字孪生） */
const ORIGIN = {nominal: '名义', fit: '拟合'};
const STRATEGY = {fixed: '预定探测动作顺序', dopt: '主动选择（D-optimal）'};
const STRATEGY_SHORT = {fixed: '固定顺序', dopt: '主动选择'};
const FLAG = {weak_direction: '存在弱可辨识方向', coupled: '两参数强相关', weakly_identifiable: '参数对探测动作不敏感',
  at_prior_bound: '贴近先验边界', model_mismatch: '残差显著大于噪声'};
const RELATION = {tuned_on: '控制器在此版本上整定', simulated_on: '在此版本上仿真执行'};

function priorPos(p, v) {
  const [lo, hi] = p.range || [];
  if (!isNum(v) || !isNum(lo) || !isNum(hi) || hi <= lo) return null;
  let r;
  if (p.scale === 'log' && lo > 0) r = v <= 0 ? 0 : (Math.log(v) - Math.log(lo)) / (Math.log(hi) - Math.log(lo));
  else r = (v - lo) / (hi - lo);
  return Math.max(0, Math.min(1, r)) * 100;
}
/** 先验范围条：空心为名义值，实心为本版值，浅色带为拟合 ±2σ */
function priorBar(p, cur, sd, fitted) {
  const nom = priorPos(p, p.nominal), c = priorPos(p, cur);
  let band = '';
  if (fitted && isNum(cur) && isNum(sd) && sd > 0) {
    const a = priorPos(p, cur - 2 * sd), b = priorPos(p, cur + 2 * sd);
    if (a !== null && b !== null) band = html`<s style="left:${a.toFixed(2)}%;width:${Math.max(0.8, b - a).toFixed(2)}%"></s>`;
  }
  const [lo, hi] = p.range || [];
  const showCur = c !== null && (fitted || cur !== p.nominal);
  return html`<div class="dev-prior" role="img" aria-label="${p.name}：名义 ${num(p.nominal)}，本版 ${num(cur)}，先验范围 ${num(lo)}–${num(hi)}">${band}${nom !== null ? html`<u style="left:${nom.toFixed(2)}%"></u>` : ''}${showCur ? html`<i style="left:${c.toFixed(2)}%"></i>` : ''}</div>
    <span class="dev-sub">[${num(lo)}, ${num(hi)}] · ${p.scale === 'log' ? '对数刻度' : '线性刻度'}</span>`;
}
function flagSummary(flags) {
  if (!flags || !flags.length) return html`<span class="dim">无</span>`;
  const cnt = {};
  flags.forEach(f => { cnt[f] = (cnt[f] || 0) + 1; });
  return joinH(Object.entries(cnt).map(([k, n]) => html`<span title="${k}">${FLAG[k] || k}${n > 1 ? ` ×${n}` : ''}</span>`), '，');
}
function successText(rate, n) {
  if (!isNum(rate)) return '—';
  if (isNum(n) && n > 0) {
    const k = Math.round(rate * n);
    if (Math.abs(rate * n - k) < 1e-6) return `${k}/${n}（${fmt.pct(rate, 1)}）`;
    return `${fmt.pct(rate, 1)}（n=${n}）`;
  }
  return fmt.pct(rate, 1);
}

async function secVersions(host, rest, tok) {
  const [tw, ex] = await Promise.all([get('twins'), get('experiments').catch(() => null)]);
  if (!tok.alive()) return null;
  const twins = tw.twins || [];
  const headEl = secHead('模型版本', '数字孪生（仿真模型）的全部版本：主版本、校准候选、参数与先验范围、留出探测检验、下游评测；每个版本注明来自哪个运行、实验臂与种子。');
  if (!twins.length) { setHTML(host, html`${headEl}<div class="panel">${emptyState('尚无模型模板')}</div>`); return null; }
  const T = twins.find(t => t.template === rest[0]) || twins[0];
  const badTpl = rest[0] && rest[0] !== T.template;
  // 版本来源：/api/twins 的每个版本自带实验、实验臂、种子与运行标题；实验标题取 /api/experiments
  const expTitle = new Map(((ex && ex.experiments) || []).map(e => [e.experiment_id, e.title]));
  const versions = (T.versions || []).slice().sort((a, b) => String(b.created_at || '').localeCompare(String(a.created_at || '')));
  const headId = T.head && T.head.artifact_id;
  const V = versions.find(v => v.artifact_id === rest[1]) || versions.find(v => v.artifact_id === headId) || versions[0];
  const badVer = rest[1] && (!V || V.artifact_id !== rest[1]);
  const byRun = new Map(versions.filter(v => v.run_id).map(v => [v.run_id, v]));
  const vHref = v => `#dev/versions/${enc(T.template)}/${enc(v.artifact_id)}`;

  /** 版本来自哪里：实验（或运行标题）· 实验臂 · 种子 · 运行 ID */
  const provOf = v => {
    if (!v.run_id) return {none: v.origin === 'nominal' ? '初始化时登记，没有运行' : '没有关联运行'};
    const what = v.experiment_id
      ? html`实验 <a class="dev-link" href="#dev/experiments/${enc(v.experiment_id)}">${expTitle.get(v.experiment_id) || v.experiment_id}</a>`
      // 运行原始标题 → 与主视图一致的叫法（/api/twins 只有 run_title，没有管线字段；core.runTitle 按标题前缀判断）
      : v.run_title ? html`运行“<span title="运行原始标题：${v.run_title}">${runTitle({run_title: v.run_title})}</span>”` : '';
    const where = joinH([v.arm ? html`实验臂 <code>${v.arm}</code>` : '', isNum(v.seed) ? `种子 ${v.seed}` : '']);
    return {what, where, run: runLink(v.run_id)};
  };
  const provLine = v => {
    const p = provOf(v);
    if (p.none) return html`<span class="dim">${p.none}</span>`;
    return joinH([p.what, p.where.length ? p.where : '', html`运行 ${p.run}`]);
  };
  const tplNav = html`<nav class="seg-ctl dev-tpls" aria-label="模型模板">${twins.map(t => html`<a href="#dev/versions/${enc(t.template)}" ${t.template === T.template ? raw('aria-current="page"') : ''}>${t.template}<small>${t.backend} · ${EVIDENCE[t.evidence_kind] || t.evidence_kind} · ${(t.versions || []).length} 个版本</small></a>`)}</nav>`;
  const nCand = versions.filter(v => !v.is_head).length;
  const headV = versions.find(v => v.artifact_id === headId);
  const hist = (T.history || []).slice().reverse();
  const refBox = html`<div class="panel pad dev-ref">
    <p class="dev-ref-desc">${T.description || ''} ${evidence(T.evidence_kind)}</p>
    <dl class="kv dev-kv">
      <dt>版本指针</dt><dd><code>${T.ref}</code> → ${T.head ? html`v${T.head.version} <a class="dev-link" href="${vHref(headV || {artifact_id: headId})}">${headV ? headV.label : headId}</a> · ${artBtn(headId)}` : html`<span class="dim">未设置</span>`}
        <span class="dev-sub">${T.head ? html`更新于 ${timeEl(T.head.updated_at)} · ${PRINCIPAL(T.head.updated_by)}；` : ''}其余 ${nCand} 个版本未晋升为主版本</span></dd>
      <dt>晋升记录</dt><dd>${hist.length ? html`<ol class="dev-hist">${hist.map(h => html`<li><b>v${h.version}</b> ${h.reason || ''} <span class="dim">· ${PRINCIPAL(h.by)} · ${timeEl(h.at)}</span> ${artBtn(h.artifact_id, {short: 14})}</li>`)}</ol>` : html`<span class="dim">无</span>`}</dd>
      <dt>后端</dt><dd><code>${T.backend}</code> · 参数 ${(T.param_specs || []).length} 个</dd>
    </dl></div>`;

  const rows = versions.map(v => {
    const cand = (v.holdout || []).find(h => h.role === 'twin_candidate');
    const bases = (v.holdout || []).filter(h => h.role === 'twin_base').map(h => h.base_rmse).filter(isNum);
    const fs = v.fit_summary || {};
    const rel = {};
    (v.downstream || []).forEach(x => { rel[x.relation] = (rel[x.relation] || 0) + 1; });
    const sel = V && v.artifact_id === V.artifact_id;
    const p = provOf(v);
    const bmin = bases.length ? Math.min(...bases) : null, bmax = bases.length ? Math.max(...bases) : null;
    return html`<tr class="click ${sel ? 'sel' : ''}" data-href="${vHref(v).slice(1)}">
      <td class="dev-c-ver"><a class="dev-strong dev-mono" href="${vHref(v)}" ${sel ? raw('aria-current="true"') : ''}>${v.label || v.artifact_id}</a>
        <span class="dev-chipline">${v.is_head ? chip('done', '主版本') : chip('neutral', '候选')}${reportChips({staleness: v.stale})}${v.integrity ? chip('bad', '文件缺失或损坏') : ''}</span>
        <span class="dev-sub dev-nowrap">产物 ${artBtn(v.artifact_id)}</span></td>
      <td class="dev-c-prov">${p.none ? html`<span class="dim">${p.none}</span>` : html`${p.what || html`<span class="dim">运行没有标题</span>`}
        ${p.where.length ? html`<span class="dev-sub">${p.where}</span>` : ''}<span class="dev-sub dev-nowrap">${p.run}</span>`}</td>
      <td>${ORIGIN[v.origin] || v.origin || '—'}${fs.strategy ? html`<span class="dev-sub dev-nowrap" title="${STRATEGY[fs.strategy] || fs.strategy}（${fs.strategy}）">${STRATEGY_SHORT[fs.strategy] || fs.strategy}</span>` : ''}</td>
      <td>${evidence(v.evidence_kind, v.fixture_lineage)}</td>
      <td class="r dev-nowrap">${cand ? fmt.sig(cand.candidate_rmse) : bases.length ? html`${fmt.sig(bmin)}${bmax !== bmin ? html`–${fmt.sig(bmax)}` : ''}<span class="dev-sub">作为基线 ${bases.length} 次</span>` : html`<span class="dim">未评测</span>`}</td>
      <td class="r">${cand ? fmt.pct(cand.relative_improvement, 1) : '—'}</td>
      <td class="dev-c-flags">${v.origin === 'nominal' ? html`<span class="dim">—</span>` : flagSummary(fs.flags)}</td>
      <td>${Object.keys(rel).length ? joinH(Object.entries(rel).map(([k, n]) => html`<span class="dev-nowrap">${k === 'tuned_on' ? '整定后评测' : k === 'simulated_on' ? '仿真执行' : k} ${n}</span>`), html`<br>`) : html`<span class="dim">未评测</span>`}</td>
      <td class="dev-nowrap">${timeEl(v.created_at)}</td></tr>`;
  });
  const vtable = versions.length ? html`<div class="panel tbl-scroll"><table class="tbl dev-tbl dev-cards">
    <thead><tr><th>版本</th><th>来自（运行 / 实验臂 / 种子）</th><th>来源</th><th>证据</th><th class="r" title="主视图称“模型预测误差（留出探测）”">留出误差（rad）</th><th class="r" title="主视图称“模型预测误差降低”">相对名义降低</th><th>拟合诊断</th><th>下游评测</th><th>创建</th></tr></thead>
    <tbody>${rows}</tbody></table></div>` : html`<div class="panel">${emptyState('这个模板还没有版本')}</div>`;

  setHTML(host, html`${headEl}${tplNav}
    ${badTpl ? warnNote(html`没有模板 <code>${rest[0]}</code>，已显示 ${T.template}。`) : ''}
    ${refBox}
    ${block('全部版本', vtable, {count: versions.length, note: '留出误差即主视图的“模型预测误差（留出探测）”：用从未参与拟合的探测动作检验，rad 原值；名义版本列出它作为基线时的误差范围。“相对名义降低”即主视图的“模型预测误差降低”。点一行查看详情。'})}
    ${badVer ? warnNote(html`这个模板下没有版本 <code>${rest[1]}</code>，已显示主版本。`) : ''}
    ${V ? versionDetail(T, V, {byRun, vHref, provLine}) : ''}`);
  return rest[1] && V ? () => jump($('#devVer', S.body), $('#devVerTitle', S.body)) : null;
}

function versionDetail(T, V, {byRun, vHref, provLine}) {
  const fs = V.fit_summary || {};
  const fitted = fs.fitted || V.fitted || {};
  const std = fs.std || {};
  const params = V.params || {};
  const specs = T.param_specs || [];
  const stale = (V.stale || []).map(s => (s.type === 'ref_advanced'
    ? html`<code>${s.ref}</code> 已从 v${s.used_version} 前移到 v${s.head_version}`
    : html`祖先 ${artBtn(s.artifact_id, {short: 14})} 已作废：${s.reason || '—'}`));
  const kv = html`
    <dt>产物</dt><dd>${artBtn(V.artifact_id)} ${copyBtn(V.artifact_id)}</dd>
    <dt>来源</dt><dd>${ORIGIN[V.origin] || V.origin || '—'} · ${provLine(V)}</dd>
    <dt>父版本</dt><dd>${V.parent ? html`<a class="dev-id dev-link" href="${vHref({artifact_id: V.parent})}">${V.parent}</a>` : html`<span class="dim">无</span>`}</dd>
    <dt>创建</dt><dd>${timeEl(V.created_at)}</dd>
    <dt>说明</dt><dd>${V.notes || '—'}${termHint([V.notes], '登记原文')}</dd>
    <dt>过期</dt><dd>${stale.length ? joinH(stale, '；') : html`<span class="dim">无</span>`}</dd>
    ${V.integrity ? html`<dt>完整性</dt><dd>${chip('bad', '文件缺失或损坏')} ${V.integrity.detail || ''}</dd>` : ''}
  `;
  const fitBox = Object.keys(fs).length ? html`
    <dt>拟合误差（rad）</dt><dd>${fmt.sig(fs.fit_rmse_before)} → ${fmt.sig(fs.fit_rmse_after)}</dd>
    <dt>剩余误差 / 噪声</dt><dd>${isNum(fs.residual_scale) ? num(fs.residual_scale, 3) + ' 倍' : '—'}<span class="dev-sub">约等于 1 表示残差已降到传感噪声水平</span></dd>
    <dt>拟合参数</dt><dd>${Object.keys(fitted).length} 个：${joinH(Object.keys(fitted).map(k => html`<code>${k}</code>`), ' ')}</dd>
    ${fs.strategy ? html`<dt>探测动作选择</dt><dd>${STRATEGY[fs.strategy] || fs.strategy} <code>${fs.strategy}</code></dd>` : ''}
    ${(fs.selected || []).length ? html`<dt>选用的探测动作</dt><dd>${joinH(fs.selected.map(k => html`<code>${k}</code>`), ' ')}</dd>` : ''}
    <dt>诊断标记</dt><dd>${(fs.flags || []).length ? joinH(fs.flags.map(f => html`<span class="dev-tag">${FLAG[f] || f}<code>${f}</code></span>`), ' ') : html`<span class="dim">无</span>`}</dd>
  ` : '';
  const prow = specs.map(p => {
    const cur = params[p.name];
    const isFit = Object.prototype.hasOwnProperty.call(fitted, p.name);
    const sd = std[p.name];
    const ch = isNum(cur) && isNum(p.nominal) ? (p.nominal !== 0 ? fmt.signedPct((cur - p.nominal) / Math.abs(p.nominal), 1) : fmt.signed(cur - p.nominal, num)) : '—';
    const mark = isFit ? chip('done', '拟合') : !p.fit_default ? chip('off', '默认不拟合') : chip('neutral', '名义值');
    return html`<tr>
      <td><code class="dev-strong">${p.name}</code><span class="dev-sub">${p.description || ''}${p.group ? ` · ${p.group}` : ''}</span></td>
      <td class="r">${num(cur)}</td><td class="r">${num(p.nominal)}</td>
      <td class="r">${cur === p.nominal ? html`<span class="dim">不变</span>` : ch}</td>
      <td class="r">${isFit && isNum(sd) ? '± ' + num(sd, 3) : '—'}</td>
      <td class="dev-c-prior">${priorBar(p, cur, sd, isFit)}</td>
      <td>${p.unit || ''}</td><td>${mark}</td></tr>`;
  });
  const ho = (V.holdout || []).map(h => {
    const isCand = h.role === 'twin_candidate';
    const other = !isCand ? byRun.get(h.run_id) : null;
    const verdict = isCand ? (h.accept ? chip('ok', '优于基线，支持晋升') : chip('warn', '不支持晋升'))
      : (h.accept ? chip('neutral', '候选更优（本版为对照）') : chip('ok', '本版不劣于候选'));
    return html`<tr><td>${isCand ? '作为候选' : '作为基线'}</td>
      <td class="r">${fmt.sig(h.base_rmse)}</td><td class="r">${fmt.sig(h.candidate_rmse)}</td><td class="r">${fmt.pct(h.relative_improvement, 1)}</td>
      <td>${verdict}</td><td>${evidence(h.evidence_kind, h.fixture_lineage)}</td>
      <td>${other ? html`<a class="dev-link dev-mono" href="${vHref(other)}">${other.label}</a>` : isCand ? html`<span class="dim">本版</span>` : html`<span class="dim">—</span>`}</td>
      <td>${runLink(h.run_id)}</td><td>${artBtn(h.artifact_id, {short: 12, kind: 'HoldoutReport'})}</td></tr>`;
  });
  const dn = (V.downstream || []).map(x => html`<tr>
    <td>${RELATION[x.relation] || x.relation}<span class="dev-sub"><code>${x.relation}</code> · <code>${x.kind}</code></span></td>
    <td><span class="dev-nowrap">${DOMAIN[x.domain] || x.domain || '—'} · ${SPLIT[x.split] || x.split || '—'}</span><span class="dev-sub"><code>${x.domain || ''}</code> · <code>${x.split || ''}</code></span></td>
    <td><code>${x.node}</code></td>
    <td class="r">${successText(x.success_rate, x.n_valid)}</td>
    <td class="r">${fmt.sig(x.mean_rmse_rad)}</td>
    <td>${protocol(x.task_status, {short: true})}</td>
    <td>${evidence(x.evidence_kind, x.fixture_lineage)}</td>
    <td class="dev-c-break">${runLink(x.run_id)}<span class="dev-sub">${artBtn(x.artifact_id, {short: 12, kind: x.kind})}</span></td>
    <td>${timeEl(x.created_at)}</td></tr>`);
  return html`<article class="panel dev-ver" id="devVer" aria-labelledby="devVerTitle">
    <header class="dev-ver-head"><h3 id="devVerTitle"><span class="dev-mono">${V.label || V.artifact_id}</span></h3>
      <div class="dev-chips">${V.is_head ? chip('done', '主版本') : chip('neutral', '候选')}${evidence(V.evidence_kind, V.fixture_lineage)}</div></header>
    <div class="pad"><dl class="kv dev-kv">${kv}${fitBox}</dl></div>
    <div class="dev-ver-sec"><h4>参数</h4><p class="dev-note">空心为名义值，实心为本版值，浅色带为拟合 ±2σ；横条是机械先验允许的范围。</p>
      <div class="tbl-scroll"><table class="tbl dev-tbl dev-cards"><thead><tr><th>参数</th><th class="r">本版值</th><th class="r">名义值</th><th class="r">相对名义</th><th class="r">拟合标准差</th><th>先验范围</th><th>单位</th><th>标记</th></tr></thead>
      <tbody>${prow}</tbody></table></div></div>
    <div class="dev-ver-sec"><h4>留出验证</h4><p class="dev-note">即主视图的“模型预测误差（留出探测）”：探测动作从未参与拟合；“作为基线”是本版被拿来和别的候选比较。误差为 rad 原值。</p>
      ${ho.length ? html`<div class="tbl-scroll ${ho.length > 10 ? 'dev-scroll-y' : ''}"><table class="tbl dev-tbl dev-cards"><thead><tr><th>角色</th><th class="r">基线误差</th><th class="r">候选误差</th><th class="r">相对降低</th><th>判定</th><th>证据</th><th>对比的候选</th><th>运行</th><th>报告</th></tr></thead><tbody>${ho}</tbody></table></div>`
        : emptyState('未评测', '这个版本没有留出验证记录。')}</div>
    <div class="dev-ver-sec"><h4>下游评测</h4><p class="dev-note">只计入“控制器在此版本上整定”或“在此版本上仿真执行”的评测；两者含义不同，不要混读。</p>
      ${dn.length ? html`<div class="tbl-scroll"><table class="tbl dev-tbl dev-cards"><thead><tr><th>关系</th><th>环境 · 划分</th><th>节点</th><th class="r">通过</th><th class="r">跟踪误差（rad）</th><th>评测标准</th><th>证据</th><th>运行 / 报告</th><th>时间</th></tr></thead><tbody>${dn}</tbody></table></div>`
        : emptyState('未评测', '还没有用这个版本整定控制器或执行评测。')}</div>
  </article>`;
}

/* ================================================================ 算法与协议登记 */
const TIER = {main: '主线', advanced: '进阶', challenge: '挑战'};
const SPLIT_STATUS = {available: '可用', reserved: '预留', unavailable: '不可用'};
function implChip(ns) {
  const kind = {builtin: 'neutral', mock: 'warn', fixture: 'warn', ext: 'plan', research: 'plan'}[ns] || 'neutral';
  return chip(kind, IMPL[ns] || ns);
}
function algoStatus(s) {
  return s === 'active' ? chip('done', '启用') : s === 'disabled' ? chip('off', '已禁用') : chip('neutral', s || '—');
}
/** 更新说明提到实验编号（如 E15）时注明：这是登记原文，以实验记录为准（附同编号实验的数量与入口）；不改原文 */
function changelogNote(text, exps) {
  const codes = [...new Set(String(text || '').match(/\bE\d+\b/g) || [])];
  if (!codes.length) return '';
  const n = exps ? exps.filter(e => (e.pdf_refs || []).some(r => codes.includes(r))).length : null;
  const where = n === null ? '' : n
    ? html`：${codes.join('、')} 共有 ${n} 次实验，各组角色见<a class="dev-link" href="#dev/experiments">实验与对照</a>`
    : `：实验库里还没有 ${codes.join('、')} 的实验`;
  return html`<span class="dev-sub dev-raw">登记原文，以实验记录为准${where}。</span>`;
}
function pendingList(ps) {
  const a = ps || [];
  if (!a.length) return html`<span class="dim">无</span>`;
  // 负责人按 core 的叫法写人话，登记原文不同时附在后面（问题本身是登记原文，不改）
  return html`<ul class="dev-ul">${a.map(p => {
    const who = ownerName(p.owner);
    return html`<li><b>${who || '—'}</b>${who && who !== p.owner ? html`（<code title="登记原文">${p.owner}</code>）` : ''}：${p.question || jsonShort(p, 160)}${p.field ? html` <code>${p.field}</code>` : ''}${p.status && p.status !== 'open' ? ` · ${p.status}` : ''}</li>`;
  })}</ul>`;
}

async function secRegistry(host, rest, tok) {
  const [al, tk, ex] = await Promise.all([get('algorithms'), get('tasks'), get('experiments').catch(() => null)]);
  if (!tok.alive()) return null;
  const algos = al.algorithms || [], tasks = tk.tasks || [];
  const exps = ex ? ex.experiments || [] : null;
  S.reg = {algorithms: algos, tasks, exps};
  const byNs = {};
  algos.forEach(a => { byNs[a.namespace] = (byNs[a.namespace] || 0) + 1; });
  const nPending = sum(algos.map(a => (a.pending || []).filter(p => p.status !== 'closed').length));
  const digests = [...new Set(algos.map(a => a.code_digest).filter(Boolean))];
  const regTimes = algos.map(a => a.registered_at).filter(Boolean).sort();
  const summary = algos.length ? html`<p class="dev-note">${algos.length} 个算法：${Object.entries(byNs).map(([k, n]) => `${IMPL[k] || k} ${n}`).join('，')}；待确认问题 ${nPending} 条；${digests.length === 1 ? html`代码摘要全部相同（<code>${digests[0].slice(0, 12)}</code>）` : `代码摘要 ${digests.length} 种`}；登记时间 ${dt(regTimes[0])}${regTimes.length > 1 && dt(regTimes[regTimes.length - 1]) !== dt(regTimes[0]) ? ` 至 ${dt(regTimes[regTimes.length - 1])}` : ''}。点算法名看配置项与输入输出。</p>` : '';
  const arows = algos.map(a => html`<tr>
    <td class="dev-c-main"><button type="button" class="dev-id dev-link dev-strong" data-algo="${a.algo_ref}">${a.algo_ref}</button>
      ${a.changelog ? html`<span class="dev-sub">${a.changelog}</span>${changelogNote(a.changelog, exps)}` : ''}
      ${(a.known_limits || []).length ? html`<span class="dev-sub dev-limit">已知局限：${a.known_limits.join('；')}</span>` : ''}</td>
    <td>${implChip(a.namespace)}</td>
    <td><code>${a.stage || '—'}</code></td>
    <td>${ownerCell(a.owner)}</td>
    <td>${algoStatus(a.status)}</td>
    <td class="dev-nowrap">${a.evidence_kind ? evidence(a.evidence_kind) : html`<span class="dim">随执行环境</span>${tip('算子本身不固定证据类型，跟随执行目标（仿真、合成数据、硬件替身或真机）', `${a.algo_ref} 证据类型的说明`)}`}</td>
    <td class="dev-c-wide">${(a.pending || []).length ? pendingList(a.pending) : html`<span class="dim">无</span>`}</td>
    <td>${timeEl(a.registered_at)}<span class="dev-sub">${PRINCIPAL(a.registered_by)}</span></td>
    <td>${idText(a.code_digest, {short: 8})}</td></tr>`);
  const trows = tasks.map(t => {
    const splits = t.splits || [];
    return html`<tr>
      <td class="dev-c-main"><button type="button" class="dev-link dev-strong" data-task="${t.task_id}">${t.task_id} ${t.title || ''}</button><span class="dev-sub">${t.purpose || ''}</span></td>
      <td class="dev-nowrap">${TIER[t.tier] || t.tier || '—'}</td>
      <td class="r">v${t.version}</td>
      <td>${protocol(t.status)}</td>
      <td class="dev-nowrap">${t.runnable ? chip('done', '可执行') : chip('warn', blockedText(t) || '不可执行')}${!t.runnable && (t.blocked_by || []).length ? tip(t.blocked_by.join('；'), `${t.task_id} 的阻塞原因`) : ''}</td>
      <td class="dev-nowrap">${t.frozen_at ? html`${timeEl(t.frozen_at)}<span class="dev-sub">${PRINCIPAL(t.frozen_by)}</span>` : html`<span class="dim">未冻结</span>`}</td>
      <td class="dev-c-wide">${splits.length ? html`<span class="dev-splits">${splits.map(s => html`<span class="dev-split ${s.status === 'available' ? '' : 'off'}" title="${s.description || ''}"><code>${s.name}</code>${SPLIT_STATUS[s.status] || s.status}</span>`)}</span>` : html`<span class="dim">未定义</span>`}</td>
      <td>${idText(t.digest, {short: 8})}</td></tr>`;
  });
  setHTML(host, html`${secHead('算法与协议登记', '算法登记（版本、负责人、实现性质、代码摘要）与任务评测协议（版本、冻结、划分）的原始记录。')}
    ${block('算法登记', algos.length ? html`${summary}<div class="panel tbl-scroll"><table class="tbl dev-tbl dev-cards">
      <thead><tr><th>算法@版本</th><th>实现性质</th><th>阶段</th><th>负责人</th><th>状态</th><th>证据类型</th><th>待确认问题</th><th>登记</th><th>代码摘要</th></tr></thead>
      <tbody>${arows}</tbody></table></div>` : html`<div class="panel">${emptyState('尚无算法登记')}</div>`, {count: algos.length})}
    ${block('任务协议（主视图称评测标准）', tasks.length ? html`${termHint(tasks.map(t => t.purpose), '任务目的是登记原文')}<div class="panel tbl-scroll"><table class="tbl dev-tbl dev-cards">
      <thead><tr><th>任务</th><th>层级</th><th class="r">协议版本</th><th>状态</th><th>可执行</th><th>冻结</th><th>评测划分</th><th>协议摘要</th></tr></thead>
      <tbody>${trows}</tbody></table></div>` : html`<div class="panel">${emptyState('尚无任务协议')}</div>`,
      {count: tasks.length, note: '阈值在正式评测前冻结；冻结后修改需开新版本，不同版本的结果分组展示。“可用”只表示划分已定义，不代表已经评测过。点任务看完整协议。'})}`);
  return null;
}

function openAlgo(ref) {
  const a = ((S.reg && S.reg.algorithms) || []).find(x => x.algo_ref === ref);
  if (!a) return;
  const cfg = Object.entries(a.config || {});
  const types = o => { const e = Object.entries(o || {}); return e.length ? e.map(([k, v]) => html`<div class="dev-kvline"><code>${k}</code>：<code>${v}</code></div>`) : html`<span class="dim">无</span>`; };
  const body = html`<dl class="kv dev-kv">
    <dt>实现性质</dt><dd>${implChip(a.namespace)} <code>${a.namespace}</code></dd>
    <dt>阶段</dt><dd><code>${a.stage || '—'}</code></dd>
    <dt>状态</dt><dd>${algoStatus(a.status)}</dd>
    <dt>负责人</dt><dd>${ownerCell(a.owner)}</dd>
    <dt>证据类型</dt><dd>${a.evidence_kind ? evidence(a.evidence_kind) : '随执行环境'}</dd>
    <dt>登记</dt><dd>${timeEl(a.registered_at)} · ${PRINCIPAL(a.registered_by)}</dd>
    <dt>代码摘要</dt><dd>${idText(a.code_digest, {copy: true})}</dd>
    <dt>清单摘要</dt><dd>${idText(a.manifest_sha, {copy: true})}</dd>
    <dt>更新说明</dt><dd>${a.changelog || '—'}${changelogNote(a.changelog, S.reg.exps)}</dd>
    <dt>已知局限</dt><dd>${plainList(a.known_limits)}</dd>
    <dt>待确认</dt><dd>${pendingList(a.pending)}</dd>
    <dt>输入</dt><dd>${types(a.inputs)}</dd>
    <dt>输出</dt><dd>${types(a.outputs)}</dd>
  </dl>
  <h3 class="dev-h3">配置项 <span class="dev-count">${cfg.length}</span></h3>
  ${cfg.length ? html`<div class="tbl-scroll"><table class="tbl dev-tbl dev-cards"><thead><tr><th>配置项</th><th>类型</th><th>默认值</th><th>范围 / 选项</th><th>单位</th><th>可调整的身份</th></tr></thead>
    <tbody>${cfg.map(([k, c]) => html`<tr><td><code>${k}</code>${c.description ? html`<span class="dev-sub">${c.description}</span>` : ''}</td><td><code>${c.type || ''}</code></td>
      <td><code>${c.default === null || c.default === undefined ? '—' : jsonShort(c.default, 60)}</code></td>
      <td>${(c.choices || []).length ? joinH(c.choices.map(x => html`<code>${x}</code>`), ' ') : Array.isArray(c.range) ? `${num(c.range[0])} – ${num(c.range[1])}` : '—'}</td>
      <td>${c.unit || ''}</td><td>${(c.tunable_by || []).join('、') || '—'}</td></tr>`)}</tbody></table></div>` : html`<p class="dim">没有可配置项</p>`}`;
  labelCells(showDrawer(html`算法 <code>${a.algo_ref}</code>`, body).body);
}

function openTask(id) {
  const t = ((S.reg && S.reg.tasks) || []).find(x => x.task_id === id);
  if (!t) return;
  const seeds = t.eval_seeds || [];
  const rawTexts = [t.purpose, t.pass_rule, t.init_conditions, t.diagnostics, t.failure_evidence,
    ...(t.thresholds || []).map(h => h.note), ...(t.splits || []).map(x => x.description)];
  const body = html`${termHint(rawTexts, '以下文字是登记原文')}<dl class="kv dev-kv">
    <dt>任务</dt><dd>${t.task_id} ${t.title || ''} · ${TIER[t.tier] || t.tier || ''} · v${t.version}</dd>
    <dt>状态</dt><dd>${protocol(t.status)} ${t.frozen_at ? html`冻结于 ${timeEl(t.frozen_at)} · ${PRINCIPAL(t.frozen_by)}` : '未冻结'}</dd>
    <dt>可执行</dt><dd>${t.runnable ? chip('done', '可执行') : chip('warn', blockedText(t) || '不可执行')}${(t.blocked_by || []).length ? plainList(t.blocked_by) : ''}</dd>
    <dt>目的</dt><dd>${t.purpose || '—'}</dd>
    <dt>判定规则</dt><dd>${t.pass_rule || '—'}</dd>
    <dt>阈值</dt><dd>${(t.thresholds || []).length ? t.thresholds.map(h => html`<div class="dev-kvline">${thresholdText(h)} <span class="dim">（<code>${h.metric} ${h.op} ${h.value} ${h.unit || ''}</code>${h.note ? `；${h.note}` : ''}）</span></div>`) : html`<span class="dim">未定义</span>`}</dd>
    <dt>评测规模</dt><dd>${seeds.length ? `种子 ${seeds.join(', ')} × 每个种子 ${t.episodes_per_seed ?? '—'} 回合${isNum(t.episodes_per_seed) ? ` = ${seeds.length * t.episodes_per_seed} 回合` : ''}` : '—'}</dd>
    <dt>计分窗</dt><dd>${(t.scoring_window_s || []).length === 2 ? `${num(t.scoring_window_s[0])}–${num(t.scoring_window_s[1])} 秒` : '—'}</dd>
    <dt>初始条件</dt><dd>${t.init_conditions || '—'}</dd>
    <dt>评分用观测</dt><dd>${joinH((t.scorer_observations || []).map(x => html`<code>${x}</code>`), ' ') || '—'}</dd>
    <dt>控制器观测集</dt><dd><code>${t.controller_observation_set || '—'}</code></dd>
    <dt>仅仿真可见</dt><dd>${joinH((t.privileged_in_sim_only || []).map(x => html`<code>${x}</code>`), ' ') || '—'}</dd>
    <dt>诊断</dt><dd>${t.diagnostics || '—'}</dd>
    <dt>失败证据</dt><dd>${t.failure_evidence || '—'}</dd>
    <dt>负责人</dt><dd>${t.owner ? ownerName(t.owner) : '—'}${t.owner && ownerName(t.owner) !== t.owner ? html`<span class="dev-sub">登记原文：${t.owner}</span>` : ''}</dd>
    <dt>协议摘要</dt><dd>${idText(t.digest, {copy: true})}</dd>
  </dl>
  <h3 class="dev-h3">评测划分 <span class="dev-count">${(t.splits || []).length}</span></h3>
  ${(t.splits || []).length ? html`<div class="tbl-scroll"><table class="tbl dev-tbl dev-cards"><thead><tr><th>划分</th><th>维度</th><th>状态</th><th>说明</th><th>配置</th></tr></thead>
    <tbody>${t.splits.map(s => html`<tr><td>${SPLIT[s.name] ? html`${SPLIT[s.name]}<span class="dev-sub"><code>${s.name}</code></span>` : html`<code>${s.name}</code>`}</td><td><code>${s.dimension || ''}</code></td><td>${SPLIT_STATUS[s.status] || s.status}</td><td>${s.description || ''}</td><td>${kvLines(s.config)}</td></tr>`)}</tbody></table></div>` : html`<p class="dim">没有定义划分</p>`}`;
  labelCells(showDrawer(html`任务协议 ${t.task_id} ${t.title || ''}`, body).body);
}

/* ================================================================ 权限与预算 */
const RES = {hidden_probes: ['目标环境探测', '次'], hidden_episodes: ['目标环境测试回合', '个']};
const ENTRY_KIND = {debit: '扣减', rejected: '被拒', grant: '追加额度'};
function parseLedger(l) {
  const id = l.ledger_id || '';
  let m;
  if ((m = id.match(/^target:(.+)\/([^/:]+):([^:]+)$/))) return {type: 'target', target: m[1], account: m[2], resource: m[3]};
  if ((m = id.match(/^run:(.+):([^:]+)$/))) return {type: 'run', run: m[1], resource: m[2]};
  return {type: 'other', resource: l.resource};
}
const resLabel = r => (RES[r] ? RES[r][0] : r || '—');
const resUnit = r => (RES[r] ? RES[r][1] : '');

async function secAccess(host, rest, tok) {
  const [act, bud, tg] = await Promise.all([get('activity'), get('budget'), get('targets').catch(() => null)]);
  if (!tok.alive()) return null;
  const targets = new Map(((tg && tg.targets) || []).map(t => [t.target_id, t]));
  const tl = [], rl = [], ol = [];
  (bud.ledgers || []).forEach(l => { const p = parseLedger(l); (p.type === 'target' ? tl : p.type === 'run' ? rl : ol).push({l, p}); });
  const spendBy = new Map();
  (act.spend || []).forEach(s => {
    const x = spendBy.get(s.ledger_id) || {debit: 0, debits: 0, rejected: 0, rejected_amount: 0};
    x.debit += s.debit || 0; x.debits += s.debits || 0; x.rejected += s.rejected || 0; x.rejected_amount += s.rejected_amount || 0;
    spendBy.set(s.ledger_id, x);
  });
  const tgtLabel = id => {
    const t = targets.get(id);
    const ek = t && t.capabilities && t.capabilities.evidence_kind;
    return html`<code>${id}</code>${t ? html`<span class="dev-sub">${DOMAIN[t.role] || t.role || ''}${t.template ? ` · 模板 ${t.template}` : ''}${ek ? html` · ${evidence(ek)}` : ''}</span>` : ''}`;
  };

  // 权限拒绝
  const den = act.denials || [];
  const denBody = den.length ? html`<div class="panel tbl-scroll"><table class="tbl dev-tbl dev-cards"><thead><tr><th>时间</th><th>身份</th><th>角色</th><th>动作</th><th>资源</th><th>原因</th></tr></thead>
    <tbody>${den.map(x => html`<tr><td>${timeEl(x.ts)}</td><td>${PRINCIPAL(x.principal)}<span class="dev-sub"><code>${x.principal || ''}</code>${x.session ? html` · 会话 <code>${x.session}</code>` : ''}</span></td><td><code>${x.role || ''}</code></td><td><code>${x.action || ''}</code></td><td><code class="dev-id">${x.resource || ''}</code></td><td>${x.reason || ''}</td></tr>`)}</tbody></table></div>`
    : line('info', '没有越权请求被拒绝的记录（统计科研及其他身份；面板只读身份另行计数）。');
  const viewer = line('info', `面板只读身份（viewer）被拒读取 ${isNum(act.viewer_denials) ? act.viewer_denials : '—'} 次${act.viewer_denials ? '（例如点开了封存产物）；已留痕，不计入科研隔离证据' : ''}。`);
  const denCap = den.length >= 50 ? line('info', '接口只返回最近 50 条拒绝记录，更早的未列出。') : '';

  // 目标账本
  tl.sort((a, b) => a.l.ledger_id.localeCompare(b.l.ledger_id));
  const trows = tl.map(({l, p}) => {
    const s = spendBy.get(l.ledger_id);
    const match = s ? Math.abs(s.debit - (l.used || 0)) < 1e-9 : (l.used || 0) === 0;
    return html`<tr>
      <td>${tgtLabel(p.target)}</td>
      <td>${l.note || p.account}<span class="dev-sub"><code>${p.account}</code></span></td>
      <td>${resLabel(p.resource)}</td>
      <td class="r dev-c-meter">${num(l.used)} / ${num(l.granted)}${meter(l.used, l.granted)}</td>
      <td class="r">${num(l.remaining)}</td>
      <td class="r">${s ? html`${num(s.debit)}<span class="dev-sub">${s.debits} 次扣减</span>` : html`<span class="dim">0</span>`}${match ? '' : html`<span class="dev-sub">${chip('warn', '与已用不一致')}</span>`}</td>
      <td class="r">${s && s.rejected ? html`${s.rejected} 次<span class="dev-sub">请求 ${num(s.rejected_amount)} ${resUnit(p.resource)}</span>` : html`<span class="dim">0</span>`}</td>
      <td class="dev-span">${idText(l.ledger_id)}</td></tr>`;
  });
  // 运行账本
  rl.sort((a, b) => String(b.l.created_at || '').localeCompare(String(a.l.created_at || '')));
  const rres = {};
  rl.forEach(({p}) => { rres[p.resource] = (rres[p.resource] || 0) + 1; });
  const rrows = rl.map(({l, p}) => html`<tr><td>${runLink(p.run)}</td><td>${resLabel(p.resource)}</td><td class="r">${num(l.used)} / ${num(l.granted)}</td><td class="r">${num(l.remaining)}</td><td>${PRINCIPAL(l.created_by)}</td><td>${timeEl(l.created_at)}</td></tr>`);
  // 最近流水（服务端只返回目标账本一侧）
  const recent = bud.recent || [];
  const paired = recent.filter(r => /\|1$/.test(r.idem || '')).length;
  const erows = recent.map(r => {
    const p = parseLedger({ledger_id: r.ledger_id});
    return html`<tr><td>${timeEl(r.ts)}<span class="dev-sub">#${r.entry_id}</span></td>
      <td>${p.type === 'target' ? html`<code>${p.target}</code><span class="dev-sub">${p.account} · ${resLabel(p.resource)}</span>` : html`<code class="dev-id">${r.ledger_id}</code>`}</td>
      <td>${runLink(r.run_id)}</td><td><code>${r.node || '—'}</code></td><td>${PRINCIPAL(r.principal)}</td>
      <td class="r">${num(r.amount)}</td>
      <td>${r.kind === 'rejected' ? chip('bad', ENTRY_KIND.rejected) : ENTRY_KIND[r.kind] || r.kind}</td>
      <td>${r.reason || '—'}</td><td class="dev-c-break">${r.idem ? html`<code class="dev-id">${r.idem}</code>` : html`<span class="dim">—</span>`}</td></tr>`;
  });
  // 按身份汇总
  const srows = (act.spend || []).map(s => html`<tr><td>${PRINCIPAL(s.principal)}<span class="dev-sub"><code>${s.principal}</code></span></td>
    <td>${tgtLabel(s.target)}</td><td><code>${s.account || '—'}</code></td><td>${resLabel(s.resource)}</td>
    <td class="r">${num(s.debit)} ${resUnit(s.resource)}<span class="dev-sub">${s.debits} 次扣减</span></td>
    <td class="r">${s.rejected ? html`${s.rejected} 次<span class="dev-sub">请求 ${num(s.rejected_amount)} ${resUnit(s.resource)}</span>` : html`<span class="dim">0</span>`}</td></tr>`);

  setHTML(host, html`${secHead('权限与预算', '越权请求的拒绝记录、目标环境的预算账本与扣减流水。预算按次数计，不是金额；探测次数与测试回合单位不同，分开记账，从不相加。')}
    ${block('权限拒绝', html`${denBody}${denCap}${viewer}`, {count: den.length})}
    ${block('目标账本', tl.length ? html`<div class="panel tbl-scroll"><table class="tbl dev-tbl dev-cards"><thead><tr><th>目标环境</th><th>账户</th><th>资源</th><th class="r">已用 / 额度</th><th class="r">余量</th><th class="r">流水合计</th><th class="r">被拒</th><th>账本</th></tr></thead><tbody>${trows}</tbody></table></div>`
      : html`<div class="panel">${emptyState('尚无目标账本')}</div>`, {count: tl.length, note: '每个目标环境按账户（科研会话共享额度 / 平台组额度）与资源各建一本账；“流水合计”由扣减流水汇总，应与已用一致。'})}
    ${block('运行账本', rl.length ? html`<details class="panel dev-details"><summary>${rl.length} 个运行声明了预算：${Object.entries(rres).map(([k, n]) => `${resLabel(k)} ${n} 本`).join('，')}（展开查看）</summary>
      <div class="tbl-scroll"><table class="tbl dev-tbl dev-cards"><thead><tr><th>运行</th><th>资源</th><th class="r">已用 / 声明</th><th class="r">余量</th><th>建账身份</th><th>建账时间</th></tr></thead><tbody>${rrows}</tbody></table></div></details>`
      : line('info', '没有运行声明预算。'), {count: rl.length})}
    ${ol.length ? block('其他账本', html`<div class="panel tbl-scroll"><table class="tbl dev-tbl dev-cards"><thead><tr><th>账本</th><th>资源</th><th class="r">已用 / 额度</th><th>说明</th></tr></thead><tbody>${ol.map(({l}) => html`<tr><td class="dev-span">${idText(l.ledger_id)}</td><td>${resLabel(l.resource)}</td><td class="r">${num(l.used)} / ${num(l.granted)}</td><td>${l.note || ''}</td></tr>`)}</tbody></table></div>`, {count: ol.length}) : ''}
    ${block('最近扣减流水', recent.length ? html`<div class="panel tbl-scroll dev-scroll-y"><table class="tbl dev-tbl dev-cards"><thead><tr><th>时间</th><th>目标账本</th><th>运行</th><th>节点</th><th>身份</th><th class="r">数量</th><th>结果</th><th>原因</th><th>幂等键</th></tr></thead><tbody>${erows}</tbody></table></div>`
      : line('info', '没有扣减流水。'), {count: recent.length, note: html`每次扣减同时写入运行账本与目标账本两行（运行声明了预算时，在同一事务里）：运行账本 <code>run:&lt;运行&gt;:&lt;资源&gt;</code>、目标账本 <code>target:&lt;目标&gt;/&lt;账户&gt;:&lt;资源&gt;</code>。这里只列目标账本一侧最近 ${recent.length} 条；幂等键末尾 <code>|1</code> 表示同一请求在运行账本另有一行（<code>|0</code>），本页 ${paired} 条都是这种情况。`})}
    ${block('按身份汇总', srows.length ? html`<div class="panel tbl-scroll"><table class="tbl dev-tbl dev-cards"><thead><tr><th>身份</th><th>目标环境</th><th>账户</th><th>资源</th><th class="r">已扣</th><th class="r">被拒</th></tr></thead><tbody>${srows}</tbody></table></div>`
      : line('info', '尚无目标环境预算消耗。'), {count: srows.length})}`);
  return null;
}

/* ================================================================ 子系统登记 */
const ENGINES = {A: ['CyberAgent', '自主研究底座'], R: ['CyberRetarget', '动作重定向'], M: ['CyberMimic', '跟踪控制'], S: ['Shared', '共享基础设施']};
const MOD_ORDER = ['implemented', 'partial', 'mock', 'interface', 'external', 'not_started'];
function modParts(list) {
  const c = {};
  list.forEach(m => { c[m.status] = (c[m.status] || 0) + 1; });
  const keys = [...MOD_ORDER, ...Object.keys(c).filter(k => !MOD_ORDER.includes(k))];
  return keys.filter(k => c[k]).map(k => ({key: k, label: MODULE_STATUS[k] || k, value: c[k]}));
}
const partsText = ps => ps.map(p => `${p.label} ${p.value}`).join('，');

async function secModules(host, rest, tok) {
  const d = await get('modules');
  if (!tok.alive()) return null;
  const mods = d.modules || [];
  const engines = [...new Set([...Object.keys(ENGINES).filter(k => mods.some(m => m.engine === k)), ...mods.map(m => m.engine)])];
  const all = modParts(mods);
  const legend = html`<ul class="legend dev-legend">${MOD_ORDER.map(k => html`<li><i class="sw seg-${k}" aria-hidden="true"></i>${MODULE_STATUS[k]}</li>`)}</ul>`;
  const groups = engines.map(k => {
    const list = mods.filter(m => m.engine === k);
    const ps = modParts(list);
    const [en, zh] = ENGINES[k] || [k, ''];
    return html`<section class="panel dev-eng" aria-labelledby="devEng${k}">
      <header class="dev-eng-head"><div><h3 id="devEng${k}">${zh || en}</h3><span class="dev-sub">${en} · 编号 ${k}</span></div>
        <div class="dev-eng-bar">${segBar(ps, {label: `${zh || en} 子系统状态`})}<span class="dev-sub">${list.length} 个子系统：${partsText(ps)}</span></div></header>
      <div class="tbl-scroll"><table class="tbl dev-tbl dev-cards dev-modtbl"><colgroup><col class="dev-mc-id"><col class="dev-mc-name"><col class="dev-mc-st"><col><col class="dev-mc-code"></colgroup>
        <thead><tr><th>编号</th><th>子系统</th><th>状态</th><th>实现说明</th><th>代码文件</th></tr></thead>
        <tbody>${list.map(m => html`<tr><td><code>${m.id}</code></td><td class="dev-nowrap">${m.name}</td><td>${moduleChip(m.status)}</td><td class="dev-c-wide">${m.detail || '—'}</td>
          <td>${(m.code || []).length ? html`<span class="dev-files">${m.code.map(f => html`<code>${f}</code>`)}</span>` : html`<span class="dim">无</span>`}</td></tr>`)}</tbody></table></div></section>`;
  });
  setHTML(host, html`${secHead('子系统登记', `总规划各子系统在代码里的实现登记（共 ${mods.length} 个，src/cyberstudio/modules.py）。`)}
    ${warnNote(html`<b>代码登记，不代表算法质量。</b>状态由开发者手工登记，只说明代码做到哪一步；性能结论只看实验库里的受控对照与独立评测。`)}
    ${termHint(mods.map(m => m.detail), '“实现说明”是登记原文')}
    <div class="panel pad dev-modsum">${legend}${segBar(all, {label: '全部子系统状态'})}<p class="dev-sub">${mods.length} 个子系统：${partsText(all)}</p></div>
    ${groups}`);
  return null;
}

/* ================================================================ 文档（只读 Markdown） */
async function secDocs(host, rest, tok) {
  const idx = await get('docs', 60000);
  if (!tok.alive()) return null;
  const docs = idx.docs || [];
  const name = rest[0] || (docs[0] && docs[0].name);
  const known = docs.find(x => x.name === name);
  let doc = null, err = null;
  if (known) { try { doc = await get('docs/' + enc(name), 60000); } catch (e) { err = e; } }
  if (!tok.alive()) return null;
  const links = {};
  docs.forEach(x => { const f = String(x.file || '').split('/').pop(); if (f) links[f] = x.name; });
  const ctx = {links, toc: [], slug: makeSlugger()};
  const prevDoc = S.doc;
  S.doc = name || null;
  let article;
  if (doc) article = html`<article class="panel dev-doc" aria-label="${doc.title}"><div class="md dev-md">${renderMarkdown(doc.markdown || '', ctx)}</div></article>`;
  else if (err) article = html`<div class="panel">${errorBox(err, '文档读取失败')}</div>`;
  else if (name) article = html`<div class="panel">${emptyState('没有这份文档', `“${name}”不在现行文档白名单里。旧版“工程蓝图”的章节已归档到 v0.1 原型（左侧链接）。`)}</div>`;
  else article = html`<div class="panel">${emptyState('没有可读的文档', 'docs/ 目录下的白名单文档都不存在。')}</div>`;
  const toc = ctx.toc.filter(h => h.level === 2);
  setHTML(host, html`${secHead('文档', '现行文档的只读副本（docs/ 目录白名单）：项目状态、待确认事项、架构、接入契约、科研接口、多指手计划，以及内容扩展带来的说明。')}
    <div class="dev-docs">
      <aside class="dev-doc-nav">
        <nav aria-label="文档列表"><ul class="dev-doc-list">${docs.map(x => html`<li><a href="#dev/docs/${enc(x.name)}" ${x.name === name ? raw('aria-current="page"') : ''}>
          <b>${x.title}</b><small><code>${x.file}</code></small><small>${isNum(x.updated) ? `更新于 ${dt(x.updated * 1000)}` : ''}${isNum(x.bytes) ? ` · ${fmt.bytes(x.bytes)}` : ''}</small></a></li>`)}</ul></nav>
        ${toc.length > 2 ? html`<nav class="dev-toc" aria-label="本文目录"><h3>本文目录</h3><ol>${toc.map(h => html`<li><button type="button" data-toc="${h.id}">${h.text}</button></li>`)}</ol></nav>` : ''}
        <p class="dev-archive">${icon('doc')}<a class="textlink" href="/blueprint" target="_blank" rel="noopener" title="在新标签页打开归档的原型文件">v0.1 原型（已归档，不描述当前面板）</a></p>
      </aside>
      ${article}
    </div>`);
  // 在文档页里换一篇文档：回到新文档开头（被滚过、或在手机上排在文档列表下方时），焦点移到文档标题
  return ({prevSec} = {}) => {
    if (prevSec !== 'docs' || prevDoc === S.doc) return;
    const box = $('.dev-docs > .panel', S.body);
    if (!box) return;
    const pad = parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0;
    const top = box.getBoundingClientRect().top;
    if (top < pad || top > window.innerHeight * 0.6) box.scrollIntoView({block: 'start'});
    focusOn($('.dev-md h1, .dev-md h2', box) || box);
  };
}

/* ---------------------------------------------------------------- 安全的小型 Markdown 渲染器
   支持：标题、段落、有序/无序列表（含嵌套与续行）、表格、围栏代码、引用、分隔线、行内代码、粗体、斜体、删除线、链接。
   一切文本经 html`` 转义；链接只允许 http(s)、# 锚点与相对路径（其余协议只显示文字）；不解析任何 HTML。 */
const MD = {
  fence: /^ {0,3}(`{3,}|~{3,})[ \t]*([^`\s]*)[^`]*$/,
  head: /^ {0,3}(#{1,6})(?:[ \t]+|$)(.*?)(?:[ \t]+#+)?[ \t]*$/,
  hr: /^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$/,
  quote: /^ {0,3}> ?/,
  list: /^( {0,12})([-*+]|\d{1,9}[.)])(?:[ \t]+(.*)|$)/,
  tsep: /^ {0,3}\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*$/,
  setext: /^ {0,3}(=+|-+)[ \t]*$/,
};
const CJK_PUNCT = /[　-〿＀-￯—…“”‘’·]/;
const CJK_CHAR = /[⺀-⿿぀-鿿豈-﫿]/;
/** Markdown 片段 → 纯文字（目录与锚点用） */
const mdText = t => String(t).replace(/!?\[([^\]]*)\]\([^)]*\)/g, '$1').replace(/[`*~]|__/g, '').trim();
function slugBase(t) {
  return mdText(t).toLowerCase().replace(/\s+/g, '-').replace(/[^\p{L}\p{N}\-_]/gu, '') || 'section';
}
function makeSlugger() {
  const seen = new Map();
  return t => { const s = slugBase(t); const n = seen.get(s) || 0; seen.set(s, n + 1); return 'md-' + (n ? `${s}-${n}` : s); };
}
/** 段落内换行：中文之间直接相接，中英文之间留一个空格；行尾两个空格或反斜杠为硬换行 */
function joinLines(lines) {
  let out = '';
  lines.forEach(l0 => {
    const hard = / {2,}$/.test(l0) || /\\$/.test(l0.trimEnd());
    let l = l0.trim();
    if (hard && l.endsWith('\\')) l = l.slice(0, -1);
    if (!l) return;
    if (out && !out.endsWith('\n')) {
      const a = out[out.length - 1], b = l[0];
      if (!(CJK_PUNCT.test(a) || CJK_PUNCT.test(b) || (CJK_CHAR.test(a) && CJK_CHAR.test(b)))) out += ' ';
    }
    out += l + (hard ? '\n' : '');
  });
  return out.replace(/\n+$/, '');
}
function safeHref(u, links) {
  u = String(u || '').trim();
  if (!u || /[\s<>"'`\\\u0000-\u001f\u007f]/.test(u)) return null;
  if (/^https?:\/\/[^/]/i.test(u)) return {href: u, ext: true};
  if (u[0] === '#') return {href: u, ext: false};
  if (u.startsWith('//') || /^[a-z][a-z0-9+.-]*:/i.test(u)) return null;
  const m = u.match(/(?:^|\/)([^/#?]+\.md)(?:#.*)?$/i);   // 指向现行文档的相对链接 → 面板内路由
  if (m && links && links[m[1]]) return {href: '#dev/docs/' + enc(links[m[1]]), ext: false};
  return {href: u, ext: false};
}
function findTicks(text, from, k) {
  let j = from;
  while ((j = text.indexOf('`', j)) !== -1) {
    let r = 1;
    while (text[j + r] === '`') r++;
    if (r === k) return j;
    j += r;
  }
  return -1;
}
function parseLink(text, i) {
  let depth = 0, j = i;
  for (; j < text.length; j++) {
    const ch = text[j];
    if (ch === '\\') { j++; continue; }
    if (ch === '`') { let k = 1; while (text[j + k] === '`') k++; const e = findTicks(text, j + k, k); j = (e !== -1 ? e : j) + k - 1; continue; }
    if (ch === '[') depth++;
    else if (ch === ']') { depth--; if (depth === 0) break; }
  }
  if (j >= text.length || text[j + 1] !== '(') return null;
  let k = j + 2, pd = 1;
  for (; k < text.length; k++) {
    const ch = text[k];
    if (ch === '\\') { k++; continue; }
    if (ch === '(') pd++;
    else if (ch === ')') { pd--; if (pd === 0) break; }
  }
  if (k >= text.length) return null;
  let dest = text.slice(j + 2, k).trim();
  if (dest.startsWith('<')) { const e = dest.indexOf('>'); dest = e > 0 ? dest.slice(1, e) : dest; } else dest = dest.split(/\s+/)[0] || '';
  return {label: text.slice(i + 1, j), url: dest, end: k + 1};
}
const WORD = /[\p{L}\p{N}]/u;
function inline(text, ctx) {
  const out = [];
  let buf = '';
  const flush = () => { if (buf) { out.push(buf); buf = ''; } };
  let i = 0;
  const n = text.length;
  while (i < n) {
    const c = text[i];
    if (c === '\\' && i + 1 < n && /[\\`*_{}[\]()#+\-.!|<>~"']/.test(text[i + 1])) { buf += text[i + 1]; i += 2; continue; }
    if (c === '\n') { flush(); out.push(raw('<br>')); i++; continue; }
    if (c === '`') {
      let k = 1;
      while (text[i + k] === '`') k++;
      const end = findTicks(text, i + k, k);
      if (end !== -1) {
        flush();
        let code = text.slice(i + k, end).replace(/\n/g, ' ');
        if (code.length > 2 && code[0] === ' ' && code[code.length - 1] === ' ' && code.trim()) code = code.slice(1, -1);
        out.push(html`<code>${code}</code>`);
        i = end + k;
        continue;
      }
      buf += '`'.repeat(k); i += k; continue;
    }
    if (c === '[' || (c === '!' && text[i + 1] === '[')) {
      const img = c === '!';
      const L = parseLink(text, img ? i + 1 : i);
      if (L) {
        flush();
        const h = safeHref(L.url, ctx.links);
        const label = img ? `图片：${mdText(L.label) || L.url}` : inline(L.label, ctx);
        if (!h) out.push(html`<span class="dev-md-nolink" title="链接不安全，只显示文字">${label}</span>`);
        else if (h.ext) out.push(html`<a href="${h.href}" target="_blank" rel="noopener noreferrer">${label}</a>`);
        else out.push(html`<a href="${h.href}">${label}</a>`);
        i = L.end;
        continue;
      }
    }
    if ((c === '*' || c === '_') && text[i + 1] === c && text[i + 2] && !/\s/.test(text[i + 2]) && (c === '*' || !WORD.test(text[i - 1] || ''))) {
      const d = c + c;
      let j = i + 2, close = -1;
      while ((j = text.indexOf(d, j)) !== -1) {
        if (!/\s/.test(text[j - 1]) && (c === '*' || !WORD.test(text[j + 2] || ''))) { close = j; break; }
        j += 1;
      }
      if (close > i + 2) { flush(); out.push(html`<strong>${inline(text.slice(i + 2, close), ctx)}</strong>`); i = close + 2; continue; }
    }
    if ((c === '*' || c === '_') && text[i + 1] && !/\s/.test(text[i + 1]) && text[i + 1] !== c && (c === '*' || !WORD.test(text[i - 1] || ''))) {
      let j = i + 1, close = -1;
      while ((j = text.indexOf(c, j)) !== -1) {
        if (text[j + 1] === c) { j += 2; continue; }
        if (!/\s/.test(text[j - 1]) && (c === '*' || !WORD.test(text[j + 1] || ''))) { close = j; break; }
        j += 1;
      }
      if (close > i + 1) { flush(); out.push(html`<em>${inline(text.slice(i + 1, close), ctx)}</em>`); i = close + 1; continue; }
    }
    if (c === '~' && text[i + 1] === '~') {
      const close = text.indexOf('~~', i + 2);
      if (close > i + 2) { flush(); out.push(html`<del>${inline(text.slice(i + 2, close), ctx)}</del>`); i = close + 2; continue; }
    }
    buf += c;
    i++;
  }
  flush();
  return out;
}
/** 表格行：按竖线分格（反引号代码里的竖线、转义的 \| 不分格） */
function splitRow(row) {
  let s = row.trim();
  if (s.startsWith('|')) s = s.slice(1);
  if (s.endsWith('|') && !s.endsWith('\\|')) s = s.slice(0, -1);
  const cells = [];
  let cur = '', inCode = 0;
  for (let i = 0; i < s.length; i++) {
    const c = s[i];
    if (c === '\\' && s[i + 1] === '|') { cur += '\\|'; i++; continue; }
    if (c === '`') {
      let k = 1;
      while (s[i + k] === '`') k++;
      if (!inCode) { if (findTicks(s, i + k, k) !== -1) inCode = k; } else if (k === inCode) inCode = 0;
      cur += '`'.repeat(k); i += k - 1; continue;
    }
    if (c === '|' && !inCode) { cells.push(cur.trim()); cur = ''; continue; }
    cur += c;
  }
  cells.push(cur.trim());
  return cells;
}
function startsBlock(ln, next) {
  if (MD.fence.test(ln) || MD.head.test(ln) || MD.hr.test(ln) || MD.quote.test(ln)) return true;
  const m = MD.list.exec(ln);
  if (m && m[3] && m[3].trim() && (!/\d/.test(m[2]) || /^1[.)]$/.test(m[2]))) return true;
  return ln.includes('|') && next !== undefined && MD.tsep.test(next);
}
function parseList(lines, i, ctx) {
  const m0 = MD.list.exec(lines[i]);
  const ind0 = m0[1].length, ordered = /\d/.test(m0[2]);
  const start = ordered ? parseInt(m0[2], 10) : 1;
  const items = [];
  let cur = null, loose = false, blank = false;
  while (i < lines.length) {
    const ln = lines[i];
    if (!ln.trim()) { blank = true; i++; continue; }
    const m = MD.list.exec(ln);
    const ind = ln.length - ln.trimStart().length;
    if (m && m[1].length === ind0 && /\d/.test(m[2]) === ordered) {
      if (blank && cur) loose = true;
      cur = {lines: [m[3] || ''], cont: ind0 + m[2].length + 1};
      items.push(cur);
      blank = false; i++; continue;
    }
    if (m && m[1].length <= ind0) break;                       // 另一种列表或上级列表
    if (ind > ind0) {                                           // 续行或子块
      if (blank) { cur.lines.push(''); if (!MD.list.test(ln)) loose = true; }
      cur.lines.push(ln.slice(Math.min(ind, cur.cont)));
      blank = false; i++; continue;
    }
    if (!blank && !startsBlock(ln, lines[i + 1])) { cur.lines.push(ln.trim()); i++; continue; }   // 懒续行
    break;
  }
  const lis = items.map(it => html`<li>${blocks(it.lines, ctx, !loose)}</li>`);
  return {out: ordered ? html`<ol ${start !== 1 ? raw(`start="${start}"`) : ''}>${lis}</ol>` : html`<ul>${lis}</ul>`, next: i};
}
function blocks(lines, ctx, tight = false) {
  const out = [];
  let i = 0;
  while (i < lines.length) {
    const ln = lines[i];
    if (!ln.trim()) { i++; continue; }
    let m;
    if ((m = MD.fence.exec(ln))) {
      const ch = m[1][0], len = m[1].length, lang = m[2] || '';
      const indent = ln.length - ln.trimStart().length;
      const close = new RegExp(`^ {0,3}${ch === '`' ? '`' : '~'}{${len},}[ \\t]*$`);
      const code = [];
      i++;
      while (i < lines.length && !close.test(lines[i])) { code.push(indent ? lines[i].replace(new RegExp(`^ {0,${indent}}`), '') : lines[i]); i++; }
      i++;
      out.push(html`<pre data-lang="${lang}"><code>${code.join('\n')}</code></pre>`);
      continue;
    }
    if ((m = MD.head.exec(ln))) {
      const level = m[1].length, text = (m[2] || '').trim();
      const id = ctx.slug(text);
      ctx.toc.push({level, text: mdText(text), id});
      const tag = raw('h' + level);
      out.push(html`<${tag} id="${id}">${inline(text, ctx)}</${tag}>`);
      i++; continue;
    }
    if (MD.hr.test(ln)) { out.push(raw('<hr>')); i++; continue; }
    if (MD.quote.test(ln)) {
      const q = [];
      while (i < lines.length && lines[i].trim() && MD.quote.test(lines[i])) { q.push(lines[i].replace(MD.quote, '')); i++; }
      out.push(html`<blockquote>${blocks(q, ctx)}</blockquote>`);
      continue;
    }
    if (ln.includes('|') && i + 1 < lines.length && MD.tsep.test(lines[i + 1])) {
      const head = splitRow(ln), seps = splitRow(lines[i + 1]);
      if (head.length === seps.length) {
        const align = seps.map(s => (/^:-+:$/.test(s) ? 'center' : /-+:$/.test(s) ? 'right' : ''));
        i += 2;
        const rows = [];
        while (i < lines.length && lines[i].trim() && lines[i].includes('|')) { rows.push(splitRow(lines[i])); i++; }
        const st = k => (align[k] ? raw(`style="text-align:${align[k]}"`) : '');
        out.push(html`<div class="tbl-scroll"><table class="tbl"><thead><tr>${head.map((c, k) => html`<th ${st(k)}>${inline(c, ctx)}</th>`)}</tr></thead>
          <tbody>${rows.map(r => html`<tr>${head.map((_, k) => html`<td ${st(k)}>${inline(r[k] || '', ctx)}</td>`)}</tr>`)}</tbody></table></div>`);
        continue;
      }
    }
    if (MD.list.test(ln)) { const r = parseList(lines, i, ctx); out.push(r.out); i = r.next; continue; }
    // 段落（可被下一行的 === / --- 变成标题）
    const para = [ln];
    i++;
    while (i < lines.length && lines[i].trim() && !MD.setext.test(lines[i]) && !startsBlock(lines[i], lines[i + 1])) { para.push(lines[i]); i++; }
    if (i < lines.length && MD.setext.test(lines[i])) {
      const level = lines[i].trim()[0] === '=' ? 1 : 2;
      const text = joinLines(para);
      const id = ctx.slug(text);
      ctx.toc.push({level, text: mdText(text), id});
      const tag = raw('h' + level);
      out.push(html`<${tag} id="${id}">${inline(text, ctx)}</${tag}>`);
      i++; continue;
    }
    const text = joinLines(para);
    out.push(tight ? html`<span class="dev-li-p">${inline(text, ctx)}</span>` : html`<p>${inline(text, ctx)}</p>`);
  }
  return out;
}
function renderMarkdown(md, ctx) {
  return blocks(String(md).replace(/\r\n?/g, '\n').replace(/\t/g, '    ').split('\n'), ctx);
}

/* ================================================================ 抽屉：产物详情（运行记录复用） */
let drawer = null;            // 本模块打开的抽屉 {body, close}
const artStack = [];          // 在抽屉里逐级打开的产物，用于“返回上一个”
function closeMyDrawer() {
  const d = drawer;
  drawer = null;
  if (d && d.body.isConnected) d.close();
}
/** 打开本模块的抽屉：先关掉上一个（焦点回到最初的触发元素），再打开新的 */
function showDrawer(title, body, {wide = true} = {}) {
  closeMyDrawer();
  drawer = openDrawer(title, body, {wide});
  drawer.body.classList.add('dev-drawer');
  drawer.body.addEventListener('click', onDrawerClick);
  return drawer;
}
function onDrawerClick(e) {
  const t = e.target;
  if (!(t instanceof Element)) return;
  const back = t.closest('[data-art-back]');
  if (back) { const p = artStack.pop(); if (p) showArtifact(p); return; }
  const art = t.closest('[data-art]');
  if (art) { const cur = this.dataset.art; if (cur) artStack.push(cur); showArtifact(art.dataset.art); return; }
  const cp = t.closest('[data-copy]');
  if (cp) { copyText(cp.dataset.copy); return; }
  const a = t.closest('a[href^="#"]');
  if (a) closeMyDrawer();       // 跳到运行详情等：先关抽屉，链接照常导航
}

const JSON_CAP = 8 * 1024 * 1024;   // 与服务端 /artifacts/<id>/json 的上限一致
const SHOW_CHARS = 200000;
const VISIBILITY = {public: '公开', sealed: '封存（仅独立评测角色可读）'};

/** 产物详情抽屉：类型、证据、运行/节点、算法、代码摘要、sha256、大小、完整性、过期、父子产物、创建时间与 JSON 内容 */
export function openArtifact(aid, {keepStack = false} = {}) {
  if (!aid) return;
  if (!keepStack) artStack.length = 0;
  showArtifact(aid);
}

/** 父 / 子产物列表。total：去重后的子产物数（children_distinct）；kinds：全部子产物按类型的计数（children_kinds，
    不受只列前 50 个的限制）；edges：血缘边数（children_total，同一子产物以多个角色引用时计多次） */
function refList(infos, ids, {total = null, kinds = null, edges = null} = {}) {
  const list = infos || (ids || []).map(id => ({artifact_id: id}));
  if (!list.length) return html`<span class="dim">无</span>`;
  const items = list.map(x => (x.sealed
    ? html`<span class="dev-ref-sealed" title="封存产物：仅独立评测角色可读，面板不读取">${icon('lock')}${x.kind || '产物'} · 封存</span>`
    : x.missing ? html`<span class="dev-ref-missing" title="索引里不存在">${x.artifact_id} · 缺失</span>`
      : html`<button type="button" class="dev-id dev-link" data-art="${x.artifact_id}" title="打开 ${x.artifact_id}">${x.artifact_id}</button>${x.kind ? html`<span class="dim"> ${x.kind}</span>` : ''}`));
  const all = isNum(total) ? total : list.length;
  const notes = [all > list.length ? `只列出前 ${list.length} 个，共 ${all} 个` : '',
    isNum(edges) && edges > all ? `血缘边 ${edges} 条：同一子产物以多个角色引用时计多次` : ''].filter(Boolean);
  const more = notes.length ? html`<span class="dev-sub">${notes.join('；')}</span>` : '';
  const ul = html`<ul class="dev-refs">${items.map(x => html`<li>${x}</li>`)}</ul>`;
  if (all <= 8) return html`${ul}${more}`;
  // 很多时先给按类型的计数，明细折叠：有全部子产物的计数就用它，否则只能按已列出的统计
  const full = !!kinds && Object.keys(kinds).length > 0;
  const byKind = full ? kinds : {};
  if (!full) list.forEach(x => { const k = x.sealed ? '封存' : x.missing ? '缺失' : x.kind || '未知类型'; byKind[k] = (byKind[k] || 0) + 1; });
  const kindText = Object.entries(byKind).sort((a, b) => b[1] - a[1]).map(([k, n]) => `${k} ${n}`).join(' · ');
  const head = full || all === list.length ? `共 ${all} 个，按类型：${kindText}` : `共 ${all} 个；已列出的前 ${list.length} 个按类型：${kindText}`;
  return html`<details class="dev-details-s"><summary>${head}</summary>${ul}${more}</details>`;
}

async function showArtifact(aid) {
  const d = showDrawer(html`产物 <code>${aid}</code>`, html`<p class="dev-loading" aria-busy="true">读取中…</p>`);
  const body = d.body;
  body.dataset.art = aid;
  const back = artStack.length ? html`<button type="button" class="btn ghost dev-back" data-art-back>${icon('back')}返回上一个产物 <code>${artStack[artStack.length - 1]}</code></button>` : '';
  let a, reg = null;
  try {
    [a, reg] = await Promise.all([api.get('artifacts/' + enc(aid)), get('algorithms', 60000).catch(() => null)]);
  } catch (e) {
    if (!body.isConnected) return;
    const msg = e.status === 403
      ? html`<div class="errbox dev-sealed">${icon('lock')}<div><b>仅独立评测角色可读</b><p>这是封存产物（独立验收用）。面板以只读身份运行，不读取它的内容${e.message ? `（服务返回：${e.message}）` : ''}。</p></div></div>`
      : e.status === 404 ? emptyState('产物不存在', `实验库里没有 ${aid}。`, 'bad') : errorBox(e, '产物读取失败');
    setHTML(body, html`${back}${msg}`);
    return;
  }
  if (!body.isConnected) return;
  const pv = a.provenance || {};
  const algo = reg && pv.algorithm ? (reg.algorithms || []).find(x => x.algo_ref === pv.algorithm) : null;
  let codeCmp = '';
  if (pv.code_digest && reg) {
    codeCmp = !algo ? html`<span class="dev-sub">${pv.algorithm || '该算法'} 不在当前算法登记里</span>`
      : algo.code_digest === pv.code_digest ? html`<span class="dev-sub">${chip('done', '与当前登记一致')}</span>`
        : html`<span class="dev-sub">${chip('warn', '与当前登记不同')} 当前登记 <code>${String(algo.code_digest || '').slice(0, 12)}</code>：这份产物由另一版代码产生</span>`;
  }
  const integ = a.integrity || {};
  const stale = (a.stale || []).map(s => (s.type === 'ref_advanced'
    ? html`<code>${s.ref}</code> 已从 v${s.used_version} 前移到 v${s.head_version}`
    : html`${s.self ? '本产物已作废' : html`祖先 ${artBtn(s.artifact_id)} 已作废`}：${s.reason || '—'}`));
  const lineage = !!pv.fixture_lineage;
  const kind = a.media_type === 'application/json' ? 'json' : a.media_type === 'application/x-npz' ? 'npz' : 'other';
  const tooBig = isNum(a.byte_length) && a.byte_length > JSON_CAP;
  const summary = a.summary && Object.keys(a.summary).length ? html`<details class="dev-details-s"><summary>索引摘要（summary 字段）</summary><pre>${JSON.stringify(a.summary, null, 2)}</pre></details>` : '';
  setHTML(body, html`${back}
    <dl class="kv dev-kv">
      <dt>类型</dt><dd><code>${a.kind || '—'}</code>${a.content_schema ? html` · <code>${a.content_schema}</code>` : ''}</dd>
      <dt>证据</dt><dd>${evidence(a.evidence_kind, lineage)}${(a.sources || []).length ? html`<span class="dev-sub">用到的来源：${a.sources.map(x => SOURCES[x] || x).join('、')}</span>` : ''}</dd>
      <dt>可见性</dt><dd>${VISIBILITY[a.visibility] || a.visibility || '—'}</dd>
      <dt>运行 / 节点</dt><dd>${a.run_id ? runLink(a.run_id) : html`<span class="dim">无运行</span>`} · <code>${a.node || '—'}</code> · 输出 <code>${a.output_name || '—'}</code>${isNum(a.attempt) && a.attempt ? ` · 第 ${a.attempt} 次尝试` : ''}</dd>
      <dt>算法</dt><dd>${pv.algorithm ? html`<code>${pv.algorithm}</code>` : html`<span class="dim">—</span>`}${pv.adapter ? html` · 适配器 <code>${pv.adapter}</code>` : ''}</dd>
      <dt>代码摘要</dt><dd>${idText(pv.code_digest, {copy: true, short: 16})}${codeCmp}</dd>
      ${pv.config_digest ? html`<dt>配置摘要</dt><dd>${idText(pv.config_digest, {copy: true, short: 16})}</dd>` : ''}
      ${pv.env_lock ? html`<dt>环境锁</dt><dd>${idText(pv.env_lock, {copy: true, short: 16})}</dd>` : ''}
      ${pv.principal ? html`<dt>产生身份</dt><dd>${PRINCIPAL(pv.principal)} <code>${pv.principal}</code>${isNum(pv.seed) ? ` · 随机种子 ${pv.seed}` : ''}</dd>` : ''}
      <dt>sha256</dt><dd>${idText(a.sha256, {copy: true})}</dd>
      <dt>大小</dt><dd>${fmt.bytes(a.byte_length)} · <code>${a.media_type || '—'}</code>${a.uri ? html`<span class="dev-sub"><code>${a.uri}</code></span>` : ''}</dd>
      <dt>完整性</dt><dd>${integ.ok ? chip('done', '校验通过') : chip('bad', '实验文件缺失或损坏')}${!integ.ok && integ.detail ? html` <span>${integ.detail}</span>` : ''}</dd>
      <dt>过期</dt><dd>${stale.length ? joinH(stale, '；') : html`<span class="dim">无</span>`}</dd>
      <dt>父产物</dt><dd>${refList(a.parents_info, a.parent_ids)}</dd>
      <dt>子产物</dt><dd>${refList(a.children_info, a.children, {total: a.children_distinct, kinds: a.children_kinds, edges: a.children_total})}</dd>
      <dt>创建</dt><dd>${timeEl(a.created_at)}</dd>
    </dl>
    ${summary}
    <section class="dev-art-content" aria-label="产物内容"><p class="dev-loading">${kind === 'json' && !tooBig ? '读取内容…' : ''}</p></section>`);
  const box = $('.dev-art-content', body);
  if (kind === 'npz') { setHTML(box, line('info', html`数组产物（NPZ），面板不在这里展开。时间序列在运行详情的回放区查看；导出：<code>cyber artifact ${aid} --export file.npz</code>。`)); return; }
  if (kind !== 'json') { setHTML(box, line('info', html`媒体类型 <code>${a.media_type || '未知'}</code>，面板不展示内容。`)); return; }
  if (tooBig) { setHTML(box, line('info', html`产物 ${fmt.bytes(a.byte_length)}，超过 8 MB 上限，面板不读取内容；导出：<code>cyber artifact ${aid} --export</code>。`)); return; }
  let j;
  try { j = await api.get(`artifacts/${enc(aid)}/json`); } catch (e) {
    if (!box.isConnected) return;
    setHTML(box, e.status === 413 ? line('info', `产物过大，面板不读取内容（${e.message}）。`)
      : e.status === 400 ? line('info', `这份产物不是 JSON（${e.message}）。`)
        : e.status === 403 ? html`<div class="errbox dev-sealed">${icon('lock')}<div><b>仅独立评测角色可读</b><p>${e.message || ''}</p></div></div>`
          : errorBox(e, '内容读取失败'));
    return;
  }
  if (!box.isConnected) return;
  const txt = JSON.stringify(j, null, 2) ?? String(j);
  const shown = txt.length > SHOW_CHARS ? txt.slice(0, SHOW_CHARS) : txt;
  setHTML(box, html`<div class="dev-json-head"><h3>内容（JSON）</h3><span class="dev-sub">${txt.length.toLocaleString('en-US')} 个字符${txt.length > SHOW_CHARS ? `，只显示前 ${SHOW_CHARS.toLocaleString('en-US')} 个` : ''}</span>
    <button type="button" class="btn ghost dev-copyjson">${icon('copy')}复制全部</button></div><pre class="dev-json">${shown}</pre>`);
  $('.dev-copyjson', box).addEventListener('click', () => copyText(txt));
}

/* ================================================================ 页面模块 */
export default {
  render,
  async update(parts) { await show(parts); },
  onEvents(evs, ctx) {
    // 新事件让相关接口的短时缓存失效（不重绘当前视图；下次进入分区时取新数据）
    const types = evs.map(e => e.type || '');
    const drop = prefixes => [...cache.keys()].forEach(k => { if (prefixes.some(p => k === p || k.startsWith(p + '/'))) cache.delete(k); });
    if (types.some(t => /^run\./.test(t))) drop(['experiments', 'comparisons', 'activity']);
    if (types.some(t => t === 'artifact.created')) drop(['twins']);
    if (types.some(t => /^budget\./.test(t))) drop(['budget', 'activity']);
    if (S.sec === 'runs') {
      if (S.runs && S.runs.onEvents) { try { S.runs.onEvents(evs, ctx); } catch (e) { console.error(e); } }
      return;
    }
    const re = FRESH_EVENTS[S.sec];
    if (re && S.fresh && evs.some(e => re.test(e.type || ''))) S.fresh.hidden = false;
  },
  destroy() {
    if (S.runs) { try { if (S.runs.destroy) S.runs.destroy(); } catch (e) { console.error(e); } S.runs = null; }
    S.seq++;
    closeMyDrawer();
    cache.clear();
    S.el = null; S.body = null; S.fresh = null; S.sec = null; S.reg = null; S.doc = null;
  },
};
