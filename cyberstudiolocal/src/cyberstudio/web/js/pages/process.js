/* 科研过程：代理做了什么、跑了什么、比出了什么、下了什么结论。
   数据：GET /api/process 列出各段，/api/process/<段> 是一段的细节（src/cyberstudio/org/process.py）。进行中的一段每 3 秒取一次。
   只显示记录下来的：调用是哪个子代理发起的，宿主没有报就写“未知”。 */
import {$, $$, api, chip, emptyState, errorBox, fmt, fmtMetric, html, icon, MEMORY_KIND, MEMORY_STATUS, metricInfo, pageHead, protocol, raw, runStatus, section,
  setHTML} from '../core.js';

const LEDE = '代理做了什么、跑了什么、比出了什么、下了什么结论。全部取自平台的记录；没有记下来的写未知，不补。';
const HOST = {codex: 'Codex', 'claude-code': 'Claude Code', antigravity: 'Antigravity'};
const MEM_CHIP = {supported: 'ok', refuted: 'bad', inconclusive: 'warn', hypothesis: 'plan', observed: 'info', open: 'plan', superseded: 'off'};
const REFRESH_MS = 3000;
/* 工具 → 这一步在做什么 */
const READS = {capability_search: '查有什么能力', capability_describe: '看能力', skill_list: '查有哪些做法说明', skill_read: '读做法说明',
  artifact_search: '找产物', artifact_describe: '看产物', run_plan: '预演', run_status: '看进展', run_wait: '等运行结束', run_list: '看运行列表',
  memory_search: '查研究记忆', project_describe: '看研究项目'};
const ACTS = {run_submit: '提交运行', run_cancel: '取消运行', compare_runs: '做对照', memory_add: '记下', memory_update: '下结论', project_update: '改研究项目',
  asset_register: '登记资产'};

const S = {root: null, id: null, list: null, data: null, sig: '', timer: 0, seq: 0, video: ''};

/* ---------------------------------------------------------------- 纯函数（tests/web/process.test.mjs） */
/** 主张里说得最多的指标；没有主张就取对照里第一个有区间的 */
export function mainMetric(d) {
  const n = new Map();
  (d.memory || []).forEach(m => { if (m.claim) n.set(m.claim.metric, (n.get(m.claim.metric) || 0) + 1); });
  const top = [...n].sort((a, b) => b[1] - a[1])[0];
  if (top) return top[0];
  for (const c of d.comparisons || []) for (const m of c.metrics) if (m.ci95) return m.metric;
  return null;
}
const same = (k, m) => k === m || String(k).endsWith('/' + m) || String(m).endsWith('/' + k);

/** 一条假设与它的依据：每条依据是一次对照，带主张那个指标的数 */
export function evidenceOf(m, d) {
  const by = new Map((d.comparisons || []).map(c => [c.comparison_id, c]));
  const ids = [...new Set((m.history || []).map(h => h.comparison_id).filter(Boolean))];
  return ids.map(id => by.get(id)).filter(Boolean)
    .map(c => ({c, row: m.claim ? c.metrics.find(x => same(x.metric, m.claim.metric)) || null : null}));
}
/** 配对差值的区间与主张的方向：good 整个落在主张一侧，bad 整个在反侧，none 跨过 0 或没有区间 */
export function side(row, direction) {
  if (!row || !row.ci95) return 'none';
  const s = direction === 'increase' ? 1 : -1, [lo, hi] = row.ci95.map(v => v * s);
  return Math.min(lo, hi) > 0 ? 'good' : Math.max(lo, hi) < 0 ? 'bad' : 'none';
}
/** 一次运行与默认写法不同的地方：各节点写明的配置（eval 的 split 单独放最后） */
export function settings(run) {
  return (run.nodes || []).flatMap(n => Object.entries(n.config || {}).filter(([, v]) => v !== null && typeof v !== 'object').map(([k, v]) => `${k}=${v}`));
}
/** 连着的只读调用合成一步；紧挨着提交的那次预演不单列 */
export function steps(d) {
  const out = [], calls = d.calls || [];
  for (const [i, c] of calls.entries()) {
    if (c.tool === 'run_plan' && (calls[i + 1] || {}).tool === 'run_submit') continue;
    const last = out[out.length - 1];
    const read = c.tool in READS;
    if (read && last && last.read && last.agent === c.agent) { last.calls.push(c); last.ended_at = c.ended_at || last.ended_at; continue; }
    out.push({read, at: c.at, ended_at: c.ended_at, agent: c.agent, calls: [c]});
  }
  return out;
}
/** 这一段里的登记与下结论：条目可能是别的会话更早登记的，那一笔不算在这一段 */
export function here(d) {
  return (d.memory || []).flatMap(m => m.history.filter(h => (h.op === 'create' || h.op === 'status') && h.by === d.who && h.at >= d.first && h.at <= d.last).map(h => ({m, h})));
}
/** 把可能重叠的时间段分到几行里，互不遮挡；返回每段的行号 */
export function rows(spans, gap = 0) {
  const ends = [];
  return spans.map(([a, b]) => {
    let r = ends.findIndex(e => e + gap <= a);
    if (r < 0) r = ends.push(0) - 1;
    ends[r] = Math.max(b, a);
    return r;
  });
}

/* ---------------------------------------------------------------- 小件 */
const ms = t => Date.parse(t || '');
const clock = t => fmt.time(t);
const short = id => (id ? String(id).slice(-6) : '');
const opName = op => String(op || '').split('.').pop();
const num = (metric, v, unit) => {
  const known = metricInfo(metric);
  if (known.unit) return fmtMetric(metric, v);
  return fmt.isNum(v) ? `${fmt.n(v)}${unit ? ' ' + unit : ''}` : '未评测';
};
const SWAP = {robot: '换机器人', video: '换录像', episode: '换人手数据'};
/** 这次对照改了什么；同一处改动声明了几遍（例如两个节点换同一只手）只说一遍 */
export function diffText(c) {
  if (!c.interventions.length) return '没有声明改了什么';
  return [...new Set(c.interventions.map(path => {
    const d = (c.diffs || []).find(x => x.path === path);
    const parts = path.split('.'), last = parts[parts.length - 1], name = parts.includes('op') ? '换算法' : (parts.includes('inputs') && SWAP[last]) || last;
    if (!d) return name;
    const v = (x, known) => known || (parts.includes('op') ? opName(String(x).split('@')[0]) : x === null || x === undefined ? '无' : String(x));
    return `${name}：${v(d.a, d.a_name)} → ${v(d.b, d.b_name)}`;
  }))].join('；');
}
/** 凭多少样本：协议写了样本是什么就照写 */
export const samples = row => (row.sample ? `${row.n} ${row.sample}` : `${row.n} 对`);
/** 配对差值的 95% 区间：一根横线、一个点、一条零线 */
function forest(row, direction) {
  if (!row || !row.ci95) return '';
  const [lo, hi] = row.ci95, span = Math.max(Math.abs(lo), Math.abs(hi), 1e-12) * 1.15, x = v => 60 + (v / span) * 56;
  return html`<svg class="pr-forest pr-${side(row, direction)}" viewBox="0 0 120 22" role="img" aria-label="差值 ${fmt.n(row.delta)}，95% 区间 ${fmt.n(lo)} 到 ${fmt.n(hi)}">
    <line class="zero" x1="60" x2="60" y1="2" y2="20"/><line class="ci" x1="${x(lo).toFixed(1)}" x2="${x(hi).toFixed(1)}" y1="11" y2="11"/><circle cx="${x(row.delta).toFixed(1)}" cy="11" r="4"/></svg>`;
}
function comparisonLine(c, row, direction) {
  const runs = html`<span class="pr-cmp-what">${diffText(c)}</span>`;
  if (!c.valid) return html`<div class="pr-cmp"><div>${runs}<span class="dim">对照无效：${c.undeclared.length ? `还有没声明的差异 ${c.undeclared.slice(0, 3).join('、')}` : c.verdict}</span></div></div>`;
  if (!row) return html`<div class="pr-cmp"><div>${runs}<span class="dim">这次对照里没有主张的指标</span></div></div>`;
  return html`<div class="pr-cmp"><div>${runs}<span class="pr-cmp-num"><b>${num(row.metric, row.a, row.unit)}</b> → <b>${num(row.metric, row.b, row.unit)}</b>
    ${row.ci95 ? html`<span class="dim">差 ${fmt.signed(row.delta)}，95% 区间 [${fmt.n(row.ci95[0])}, ${fmt.n(row.ci95[1])}]，${samples(row)}</span>` : html`<span class="dim">没有逐片段的数据</span>`}</span></div>${forest(row, direction)}</div>`;
}

/* ---------------------------------------------------------------- 各块 */
function who(d) {
  const agents = d.agents.length ? d.agents : [{host: null, agent: null, calls: 0}];
  const items = agents.map(a => {
    const main = a.parent_status === 'absent';
    const name = a.host ? HOST[a.host] || a.host : '宿主未知';
    const role = a.type || (main ? '主代理' : a.parent ? '子代理' : a.agent ? '代理' : '哪个代理未知');
    return html`<li class="pr-agent${a.parent ? ' sub' : ''}">${icon('spark')}<b>${name}</b><span>${role}${a.agent ? html` <code title="${a.agent}">${short(a.agent)}</code>` : ''}</span>
      <span class="dim">${a.calls} 次调用${a.model ? ` · ${a.model}` : ''}</span></li>`;
  });
  return html`<div class="pr-who"><ul>${items}</ul><p class="dim">${d.who.split('@')[1] || d.who} · ${fmt.date(d.first)}，历时 ${fmt.span((ms(d.last) - ms(d.first)) / 1000)} ·
    ${d.runs.length} 次运行，${d.comparisons.length} 次对照</p>${d.runs.some(r => r.protocol === 'draft') ? protocol('draft') : ''}</div>`;
}

function questions(d) {
  const old = m => m.status === 'superseded', claims = d.memory.filter(m => m.kind === 'hypothesis').sort((a, b) => old(a) - old(b));   // 被取代的放最后
  const cited = new Set();
  const cards = claims.map(m => {
    const ev = evidenceOf(m, d);
    ev.forEach(e => cited.add(e.c.comparison_id));
    const last = ev.length && ev[ev.length - 1].row, weak = last && last.strength === 'descriptive' && (m.status === 'supported' || m.status === 'refuted') ? last : null;
    const end = [...m.history].reverse().find(h => h.op === 'status'), by = (m.history[0] || {}).by;
    const dir = m.claim && (m.claim.direction === 'decrease' ? '降低' : '升高');
    return html`<article class="pr-card">
      <header>${chip(MEM_CHIP[m.status] || 'neutral', MEMORY_STATUS[m.status] || m.status)}${weak ? chip('neutral', '描述性', `${samples(weak)}，没到评测协议要的数目：只说明观测到的这几次`) : ''}<h3>${m.title}</h3></header>
      <p class="pr-claim">${m.claim ? html`主张：${metricInfo(m.claim.metric).label} 应当${dir}` : html`<span class="dim">登记时没有声明主张</span>`}${
        by && by !== d.who ? html`<span class="dim"> · ${by.split('@')[1] || by} 在 ${fmt.dateShort(m.created_at)} 登记，这里接着做</span>` : ''}</p>
      ${ev.length ? ev.map(e => comparisonLine(e.c, e.row, (m.claim || {}).direction)) : html`<p class="dim">${m.status === 'hypothesis' ? '还没有做对照' : '下结论时没有引用对照'}</p>`}
      ${end && end.note ? html`<p class="pr-note">${end.note}</p>` : ''}</article>`;
  });
  const scope = [...new Set(d.comparisons.flatMap(c => c.metrics.map(x => x.scope)).filter(Boolean))];
  const rest = d.comparisons.filter(c => !cited.has(c.comparison_id));
  const key = mainMetric(d);
  const found = d.memory.filter(m => m.kind === 'finding'), others = d.memory.filter(m => m.kind !== 'hypothesis' && m.kind !== 'finding');
  const none = !d.runs.length && d.live ? emptyState('还没有登记假设', '代理正在了解有什么可用。', 'wait')
    : emptyState('这一段没有登记假设', '下面是它做的对照与记下的东西。');
  return html`${found.map(m => html`<article class="pr-card found"><header>${chip('done', '它的结论')}<h3>${m.title}</h3></header>${m.body ? html`<p class="pr-note">${m.body}</p>` : ''}</article>`)}
    ${cards.length ? html`<div class="pr-cards">${cards}</div>` : found.length ? '' : none}
    ${scope.length ? html`<p class="pr-scope dim">适用范围：${scope.join('；')}</p>` : ''}
    ${rest.length ? html`<h4 class="pr-sub">没有用来支撑结论的对照</h4>${rest.map(c => comparisonLine(c, key && c.metrics.find(x => same(x.metric, key)), null))}` : ''}
    ${others.length ? html`<h4 class="pr-sub">记下的其他内容</h4><ul class="pr-mem">${others.map(m => html`<li><span class="dim">${MEMORY_KIND[m.kind] || m.kind}</span> ${m.title}${m.body ? html`<p class="dim">${m.body.slice(0, 260)}</p>` : ''}</li>`)}</ul>` : ''}`;
}

/* 时间线：四条泳道，横轴是真实的时间；细线把运行、对照、结论连起来 */
const LANE = {calls: 34, gap: 16, bar: 13, mark: 16, wide: 12};       // wide：一个标记占多宽（横轴共 1000）
function timeline(d) {
  const all = [...d.calls.flatMap(c => [c.at, c.ended_at]), ...d.runs.flatMap(r => [r.created_at, r.ended_at]), ...d.comparisons.map(c => c.created_at),
    ...here(d).map(p => p.h.at)].map(ms).filter(Number.isFinite);
  if (!all.length) return '';
  const t0 = Math.min(...all), t1 = Math.max(...all, t0 + 1000, d.live ? Date.now() : 0), x = t => ((ms(t) - t0) / (t1 - t0)) * 1000;
  const w = (a, b) => Math.max(x(b) - x(a), 3);
  const ends = d.runs.map(r => r.ended_at || new Date(t1).toISOString());
  const line = rows(d.runs.map((r, i) => [x(r.created_at), x(r.created_at) + Math.max(w(r.created_at, ends[i]), 8)]), 2);
  const pile = xs => rows(xs.map(v => [v, v + LANE.wide])), tall = rs => (Math.max(0, ...rs) + 1) * LANE.mark;       // 同一时刻的摞起来
  const notes = here(d).map(p => ({...p, x: x(p.h.at)})).sort((a, b) => a.x - b.x);
  const cmpRow = pile(d.comparisons.map(c => x(c.created_at))), memRow = pile(notes.map(p => p.x));
  const yRun = LANE.calls + LANE.gap, hRun = (Math.max(0, ...line) + 1) * LANE.bar, yCmp = yRun + hRun + LANE.gap, yMem = yCmp + tall(cmpRow) + LANE.gap, H = yMem + tall(memRow);
  const runAt = new Map(d.runs.map((r, i) => [r.run_id, {x: x(ends[i]), y: yRun + line[i] * LANE.bar + 5}]));
  const cmpAt = new Map(d.comparisons.map((c, i) => [c.comparison_id, {x: x(c.created_at), y: yCmp + cmpRow[i] * LANE.mark + 6}]));
  const memAt = notes.map((p, i) => ({...p, y: yMem + memRow[i] * LANE.mark + 6}));
  const link = (a, b) => (a && b ? raw(`<path d="M${a.x.toFixed(1)} ${a.y} C ${a.x.toFixed(1)} ${(a.y + b.y) / 2}, ${b.x.toFixed(1)} ${(a.y + b.y) / 2}, ${b.x.toFixed(1)} ${b.y}"/>`) : '');
  const links = [...d.comparisons.flatMap(c => [link(runAt.get(c.run_a), cmpAt.get(c.comparison_id)), link(runAt.get(c.run_b), cmpAt.get(c.comparison_id))]),
    ...memAt.map(p => (p.h.comparison_id ? link(cmpAt.get(p.h.comparison_id), p) : ''))];
  const left = v => `left:${(v / 10).toFixed(3)}%`;
  const marks = {
    calls: d.calls.map(c => html`<i class="pr-call ${c.tool in READS ? 'read' : 'act'}${c.outcome === 'error' ? ' bad' : ''}${c.open ? ' open' : ''}" style="${left(x(c.at))};top:${c.tool in READS ? 18 : 4}px"
      title="${clock(c.at)} ${READS[c.tool] || ACTS[c.tool] || c.tool || '没有这个工具'}${c.ref ? ' ' + c.ref : ''}${c.outcome === 'error' ? '（没有成功）' : c.open ? '（进行中）' : ''}"></i>`),
    runs: d.runs.map((r, i) => html`<a class="pr-run ${r.status}" href="#dev/runs/${r.run_id}" style="${left(x(r.created_at))};width:${(w(r.created_at, ends[i]) / 10).toFixed(3)}%;top:${yRun + line[i] * LANE.bar}px"
      title="${clock(r.created_at)} ${r.title}（${fmt.dur(r.created_at, r.ended_at)}）"></a>`),
    cmp: d.comparisons.map(c => html`<a class="pr-diamond ${c.valid ? '' : 'off'}" href="#dev/comparisons/${c.comparison_id}" style="${left(x(c.created_at))};top:${cmpAt.get(c.comparison_id).y - 5}px" title="${clock(c.created_at)} 对照：${diffText(c)}${c.valid ? '' : '（无效）'}"></a>`),
    mem: memAt.map(p => html`<i class="pr-flag ${p.h.op === 'create' ? 'new' : p.h.to}" style="${left(p.x)};top:${p.y - 5}px" title="${clock(p.h.at)} ${p.h.op === 'create' ? MEMORY_KIND[p.m.kind] || '记录' : MEMORY_STATUS[p.h.to] || p.h.to}：${p.m.title}"></i>`)};
  const ticks = [0, .25, .5, .75, 1].map(f => html`<span style="left:${f * 100}%">${clock(new Date(t0 + (t1 - t0) * f).toISOString())}</span>`);
  return html`<div class="pr-time"><div class="pr-lanes" style="height:${H}px"><b style="top:6px">代理的调用</b><b style="top:${yRun - 4}px">运行</b><b style="top:${yCmp - 4}px">对照</b><b style="top:${yMem - 4}px">研究记忆</b></div>
    <div class="pr-track"><div class="pr-plot" style="height:${H}px"><svg viewBox="0 0 1000 ${H}" preserveAspectRatio="none" aria-hidden="true">${links}</svg>${marks.calls}${marks.runs}${marks.cmp}${marks.mem}</div><div class="pr-ticks">${ticks}</div></div></div>
    <p class="pr-legend dim"><i class="pr-call act"></i>动手 <i class="pr-call read"></i>查看 <i class="pr-run succeeded"></i>运行 <i class="pr-diamond"></i>对照 <i class="pr-flag new"></i>记下 <i class="pr-flag supported"></i>经对照支持 <i class="pr-flag refuted"></i>被否定 <i class="pr-flag inconclusive"></i>无定论</p>`;
}

function stepRow(st, d, key) {
  const c = st.calls[0], runs = new Map(d.runs.map(r => [r.run_id, r])), mem = new Map(d.memory.map(m => [m.item_id, m])),
    cmp = new Map(d.comparisons.map(x => [x.comparison_id, x]));
  if (st.read) {
    const n = new Map();
    st.calls.forEach(x => { const k = `${READS[x.tool]}${x.ref ? ' ' + x.ref : ''}`; n.set(k, (n.get(k) || 0) + 1); });
    return html`<li class="pr-step read"><time>${clock(st.at)}</time><div class="dim">${[...n].map(([k, v]) => (v > 1 ? `${k} ×${v}` : k)).join('、')}${st.calls.some(x => x.open) ? '（进行中）' : ''}</div></li>`;
  }
  const bad = c.outcome === 'error', made = (c.runs || []).map(id => runs.get(id)).filter(Boolean), x = cmp.get(c.comparison_id), m = mem.get(c.memory_id);
  let body = html`<b>${ACTS[c.tool] || c.tool || '调用了不存在的工具'}</b>`;
  if (c.tool === 'asset_register' && c.ref) body = html`${body} <code>${c.ref}</code>`;
  if (bad) body = html`${body} <span class="bad">没有成功</span>${c.error_type ? html` <span class="dim">${c.error_type}</span>` : ''}`;
  else if (c.tool === 'run_submit' && made.length) {
    body = made.map((r, i) => {
      const v = key ? Object.entries(r.metrics).find(([k]) => same(k, key)) : null;
      return html`<div>${i ? '' : html`${body} `}<a class="textlink" href="#dev/runs/${r.run_id}">${r.title || r.run_id}</a> ${runStatus(r.status)}
        <span class="pr-chain">${r.nodes.map(n => html`<span class="${n.status || 'pending'}" title="${n.op}${n.cached ? '（复用已有结果）' : ''}">${n.name || n.id}</span>`)}</span>
        ${v ? html`<span class="pr-got">${metricInfo(key).label} <b>${num(key, v[1], r.units[v[0]])}</b></span>` : ''}${r.failure ? html`<p class="bad">${r.failure}</p>` : ''}</div>`;
    });
  } else if (c.tool === 'compare_runs' && x) body = html`${body} ${comparisonLine(x, key && x.metrics.find(q => same(q.metric, key)), null)}`;
  else if ((c.tool === 'memory_add' || c.tool === 'memory_update') && m) {
    body = html`<b>${c.tool === 'memory_add' ? `记下${MEMORY_KIND[m.kind] || ''}` : '下结论'}</b> ${m.title} ${c.tool === 'memory_update' ? chip(MEM_CHIP[m.status] || 'neutral', MEMORY_STATUS[m.status] || m.status) : ''}`;
  }
  const by = d.agents.length > 1 && st.agent ? html`<code class="pr-by" title="${st.agent}">${short(st.agent)}</code>` : '';
  return html`<li class="pr-step${bad ? ' bad' : ''}"><time>${clock(st.at)}</time><div>${by}${body}${c.open ? html` <span class="dim">（进行中）</span>` : ''}</div></li>`;
}

function media(d) {
  const all = d.runs.flatMap(r => r.media.map(m => ({...m, run: r})));
  const v = [...all].reverse().find(m => m.media_type.startsWith('video/'));
  return v ? {key: v.artifact_id, body: html`<figure class="pr-video"><video src="/api/artifacts/${v.artifact_id}/file" controls loop muted playsinline preload="metadata"></video>
    <figcaption class="dim">${v.run.title || '回放'} · <a class="textlink" href="#dev/artifacts/${v.artifact_id}">产物</a></figcaption></figure>`} : {key: '', body: ''};
}

/* ---------------------------------------------------------------- 取数与渲染 */
function picker() {
  if (!S.list || S.list.length < 2) return '';
  return html`<label class="pr-pick"><span class="sr-only">看哪一段</span><select id="prPick">${S.list.map(s => html`<option value="${s.id}" ${s.id === S.id ? raw('selected') : ''}>${s.who.split('@')[1] || s.who} · ${fmt.dateShort(s.first)}${s.live ? ' · 进行中' : ''} · ${s.runs} 次运行</option>`)}</select></label>`;
}
function draw() {
  const d = S.data;
  if (!d) {
    setHTML(S.root, html`${pageHead('科研过程', LEDE)}${emptyState('还没有代理来过', html`接上 Claude Code 或 Codex，让它做一件事，过程就会显示在这里。在终端里执行 <code>cyber mcp config</code>，按给出的命令接入。`)}`);
    return;
  }
  const sig = JSON.stringify(d), key = mainMetric(d), v = media(d);
  if (sig === S.sig && $('.pr-page', S.root)) return;
  S.sig = sig;
  const body = html`<div class="pr-top"><div>${section('从问题到结论', questions(d))}</div><div id="prVideo"></div></div>
    ${section('时间线', timeline(d), {note: '横轴是真实时间；细线连着运行、对照与结论'})}
    ${section('逐步记录', html`<ol class="pr-steps">${steps(d).map(s => stepRow(s, d, key))}</ol>`)}`;
  const keep = $('#prVideo video', S.root);
  setHTML(S.root, html`<div class="pr-page${v.key ? ' has-video' : ''}">${pageHead('科研过程', LEDE, picker())}${who(d)}${body}</div>`);
  const slot = $('#prVideo', S.root);
  if (keep && S.video === v.key) slot.append(keep.closest('figure'));      // 正在放的录像接着放，不因为刷新从头开始
  else setHTML(slot, v.body);
  S.video = v.key;
  const pick = $('#prPick', S.root);
  if (pick) pick.addEventListener('change', () => { location.hash = `#process/${encodeURIComponent(pick.value)}`; });
}
async function load(first) {
  const seq = ++S.seq;
  clearTimeout(S.timer);
  try {
    S.list = (await api.get('process')).segments;
    const id = S.id && S.list.some(s => s.id === S.id) ? S.id : (S.list[0] || {}).id || null;
    const data = id ? await api.get(`process/${encodeURIComponent(id)}`) : null;
    if (seq !== S.seq || !S.root) return;
    S.data = data;
    draw();
  } catch (e) {
    if (seq !== S.seq || !S.root) return;
    if (first) setHTML(S.root, html`${pageHead('科研过程', LEDE)}${errorBox(e)}`);
  }
  S.timer = setTimeout(() => load(false), REFRESH_MS);
}

export default {
  async render(root, parts) { S.root = root; S.id = parts[0] || null; S.sig = ''; S.video = ''; await load(true); },
  async update(parts) { S.id = parts[0] || null; S.sig = ''; S.video = ''; await load(true); },
  destroy() { clearTimeout(S.timer); S.seq++; S.root = null; S.data = null; },
};
