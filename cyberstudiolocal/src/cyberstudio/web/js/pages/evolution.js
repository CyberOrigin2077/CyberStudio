/* 性能演进（#evolution）：每次改动之后关键指标怎么变——
   控制表现（目标环境上逐轮对比校准前 / 校准后，标出每轮所用的评测代码版本）、模型预测误差（留出探测）、
   模型版本与参数、对照实验（按研究问题分组）、尚未评测的方面。
   数据：/api/evolution（主；各条结果的代码版本号用接口 code_version / holdout_code_version，当前登记的评测代码与模型检验代码
   是第几版用顶层 eval_code / holdout_code，实验完成时间用 ended_at）、
   /api/tasks（T0 阈值与划分）、/api/summary（研究对象、待确认事项、各轮运行的开始时间）、/api/targets（目标环境登记）。
   规则：页面上的数字与文案里的数字全部由接口数据计算；用到合成数据（直接或在上游）的结果不进入本页，只计数并指向开发者工具。 */
import {api, ARM_NAME, ARM_ROLE, asQuestion, chip, emptyState, evidence, evidenceMark, fmt, html, icon, markChip, MEMORY_STATUS, metricInfo, ownerText, pageHead, PIPELINE_SHORT,
  plainText, PRINCIPAL, protocol, RAD2DEG, section, setHTML, SPLIT, staleMarks, subject, targetName, TERMINAL, thresholdValue, tip, trace} from '../core.js';
import {dotPlot, lineChart} from '../charts.js';

/* ---------------------------------------------------------------- 常量 */
// 校准前 / 后用“灰 + 亮绿”强调式配色；来源用已校验的分类色（蓝、橙、青）
const COLOR = {before: '#8a9799', after: '#cefa79', active: '#3987e5', fixed: '#d95926', pipeline: '#199e70', other: '#b3bebc'};
const ARM = ARM_NAME;     // 对照实验组名（core 统一，含 dopt）
const ROLE = {before: '校准前', after: '校准后'};
const SPLIT_STATE = {available: '已就绪', reserved: '已预留、尚未启用'};
// “封存”易读成“已验收”，主视图一律写“就绪”
const TARGET_STATE = {available: '可用', sealed: '已就绪', unavailable: '不可用'};
const SECTIONS = ['control', 'model', 'versions', 'experiments', 'pending'];
const MAX_ROUNDS = 8;              // 控制表现按轮次画（类别轴），最多最近 8 轮
const MODEL_BATCHES = 12;          // 模型预测误差图最多画最近 12 批（全部记录在数据表里）
const B_RUN = `${PIPELINE_SHORT.B}运行`;
const BETTER = '比名义模型更准（留出探测）';
const FOCUSABLE = 'a[href], button, [tabindex]';

let charts = [], timer = 0, alive = false, token = 0, lastSig = '';

/* ---------------------------------------------------------------- 小工具 */
const isNum = fmt.isNum;
const toMs = ts => { const t = Date.parse(ts || ''); return Number.isFinite(t) ? t : null; };
const kinds = r => String((r && r.evidence_kind) || '').split('+').filter(Boolean);
const isSynthetic = r => kinds(r).includes('fixture') || !!(r && r.fixture_lineage);
/** 研究用结果：仿真证据且血缘中没有合成输入 */
const isResearch = r => kinds(r).length === 1 && kinds(r)[0] === 'sim' && !r.fixture_lineage;
const avg = a => (a.length ? a.reduce((s, x) => s + x, 0) / a.length : null);
const median = a => { if (!a.length) return null; const s = a.slice().sort((x, y) => x - y), k = s.length >> 1; return s.length % 2 ? s[k] : (s[k - 1] + s[k]) / 2; };
const trimFixed = (v, d) => v.toFixed(d).replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '').replace('-', '−');
const degTick = v => trimFixed(v, 2) + '°';                       // 输入已是度
const msTick = v => (Number.isInteger(v) ? String(v) : v.toFixed(1)) + ' ms';
const pctTick = v => Math.round(v) + '%';
/** 百分比：取整，不到 10% 时保留一位小数（全站同一精度） */
const pctText = x => (isNum(x) ? fmt.pct(Math.abs(x), Math.abs(x) < 0.1 ? 1 : 0) : '—');
/** 数值区间文字：两端格式化后相同就只写一个 */
const span = (vals, f) => { const lo = Math.min(...vals), hi = Math.max(...vals); return f(lo) === f(hi) ? f(lo) : `${f(lo)}–${f(hi)}`; };
const roundsWord = n => (n === 1 ? '这一轮' : n === 2 ? '两轮' : n === 3 ? '三轮' : `${n} 轮`);
const unitFmt = info => (info.unit === 'deg' ? (v => fmt.deg(v)) : info.unit === 'ratio' ? (v => pctText(v)) : (v => fmt.n(v)));
const unitDisp = info => (info.unit === 'deg' ? (v => v * RAD2DEG) : info.unit === 'ratio' ? (v => v * 100) : (v => v));
const unitTick = info => (info.unit === 'deg' ? degTick : info.unit === 'ratio' ? pctTick : (v => fmt.n(v)));
const draftWord = T0 => (!T0 || T0.status !== 'frozen' ? '（草案）' : '');
/** 逐回合统计（接口 episode_stats：n、mean、std、min、max） */
const stat = (rec, k) => (rec && rec.episode_stats && rec.episode_stats[k]) || null;
const sdOf = (rec, k) => { const s = stat(rec, k); return s && isNum(s.std) ? s.std : null; };
const degSd = (rec, k = 'rmse_rad', mean = rec.mean_rmse_rad) => { const s = sdOf(rec, k); return `${fmt.deg(mean)}${isNum(s) ? ` ± ${fmt.deg(s)}` : ''}`; };
const msSd = rec => { const s = sdOf(rec, 'lag_ms'); return isNum(rec.mean_lag_ms) ? `${rec.mean_lag_ms.toFixed(1)}${isNum(s) ? ` ± ${s.toFixed(1)}` : ''} ms` : '—'; };
/** 样本量：有该指标的测试次数 / 有效测试次数 */
function nText(rec, k) {
  const s = stat(rec, k), n = s && isNum(s.n) ? s.n : null, N = rec && isNum(rec.n_valid) ? rec.n_valid : null;
  if (isNum(n) && isNum(N) && n !== N) return `（${n}/${N} 次测试）`;
  return isNum(N) ? `（${N} 次测试）` : isNum(n) ? `（${n} 次测试）` : '';
}
/** 时间段：同一天只写一次日期 */
function dateRange(a, b) {
  const A = new Date(a), B = new Date(b);
  if (A.toDateString() !== B.toDateString()) return `${fmt.date(a)} – ${fmt.date(b)}`;
  return `${fmt.date(a)} – ${String(B.getHours()).padStart(2, '0')}:${String(B.getMinutes()).padStart(2, '0')}`;
}
function budgetText(b, short = false) {
  const e = Object.entries(b || {}).filter(([, v]) => isNum(v));
  if (!e.length) return short ? '预算未登记' : '探测预算未登记';
  return e.map(([k, v]) => (k === 'hidden_probes' ? (short ? `${v} 次探测` : `每次拟合 ${v} 次目标环境探测`)
    : `${metricInfo('cost.' + k).label} ${v}`)).join('，');
}
const budgetKey = b => JSON.stringify(Object.entries(b || {}).sort());
const budgetOrder = b => Object.values(b || {}).filter(isNum).reduce((s, v) => s + v, 0);

/** 当前登记的代码是第几版：接口顶层 eval_code / holdout_code 的 current（服务端按公开报告首次出现的先后编号，
    与科研中心同一取法）；当前代码还没有产出过公开报告（尚未用于评测 / 检验）时为 null */
const curVer = h => (h && isNum(h.current) ? h.current : null);
const verList = vs => [...new Set(vs.filter(isNum))].sort((a, b) => a - b).join('、');
/** 实验所用的模型检验代码版本（接口 holdout_code_version：唯一时为整数，不唯一时为升序列表，没有留出检验时为 null） */
const expVers = e => { const v = e && e.holdout_code_version; return (Array.isArray(v) ? v : [v]).filter(isNum); };

/** 实验组名 → 探测策略键：组名直接写成策略名 dopt（按信息增益逐条选择）时与 active 同为“主动探测”（与科研中心的叫法一致） */
const armKey = name => (name === 'dopt' ? 'active' : name);
/** 候选的来源：实验组（按 arm）或单独的 B 线运行 */
function sourceOf(x, exps) {
  if (x.experiment_id) {
    const k = armKey(x.arm);
    if (k === 'active') return {key: 'active', label: ARM.active, color: COLOR.active};
    if (k === 'fixed') return {key: 'fixed', label: ARM.fixed, color: COLOR.fixed};
    const e = exps.get(x.experiment_id), a = ((e && e.arms) || []).find(y => y.name === x.arm);
    return {key: 'other', label: plainText(a && a.description) || '其他实验组', color: COLOR.other};
  }
  return {key: 'pipeline', label: B_RUN, color: COLOR.pipeline};
}
const SRC_ORDER = ['active', 'fixed', 'pipeline', 'other'];
const armLabel = (e, name) => ARM[armKey(name)] || plainText((((e && e.arms) || []).find(a => a.name === name) || {}).description) || '实验组';
const armColor = name => COLOR[armKey(name)] || COLOR.other;
const armRole = (e, name) => ARM_ROLE[(((e && e.arms) || []).find(a => a.name === name) || {}).role] || '';

/** 参数在先验范围内的相对位置（log 刻度按参数声明），0 = 下限，1 = 上限 */
function rangePos(v, p) {
  const [lo, hi] = p.range || [];
  if (!isNum(v) || !isNum(lo) || !isNum(hi) || hi <= lo) return null;
  const log = p.scale === 'log' && lo > 0 && v > 0;
  const f = log ? Math.log : (x => x);
  return Math.max(0, Math.min(1, (f(v) - f(lo)) / (f(hi) - f(lo))));
}
const paramUnit = p => (p.unit === 's' ? {k: 1000, u: 'ms'} : {k: 1, u: p.unit && p.unit !== '-' ? p.unit : ''});
const paramLabel = p => String(p.description || p.name).replace(/（.*?）/g, '').split('，')[0];

function legend(items) {
  return html`<ul class="legend">${items.map(it => html`<li>${it.kind === 'line' ? html`<i class="key ${it.dash ? 'dash' : ''}" style="--c:${it.color}"></i>`
    : it.kind === 'linept' ? html`<i class="ev-lk" style="--c:${it.color}"></i>`
      : it.kind === 'vline' ? html`<i class="ev-vkey" style="--c:${it.color}"></i>`
        : it.kind === 'ring' ? html`<i class="mk mk-ring" style="--c:var(--ink)"></i>` : html`<i class="mk" style="--c:${it.color}"></i>`}${it.label}</li>`)}</ul>`;
}
const toggleBtn = key => html`<button type="button" class="chart-toggle" data-ev-toggle="${key}" aria-pressed="false">${icon('table')}<span>数据表</span></button>`;
/** 表格：num 为右对齐（数值）列的下标 */
function table(head, rows, num = []) {
  const r = new Set(num);
  return html`<div class="tbl-scroll"><table class="tbl"><thead><tr>${head.map((h, i) => html`<th class="${r.has(i) ? 'r' : ''}">${h}</th>`)}</tr></thead>
    <tbody>${rows.map(row => html`<tr>${row.map((c, i) => html`<td class="${r.has(i) ? 'r' : ''}">${c}</td>`)}</tr>`)}</tbody></table></div>`;
}

/* ---------------------------------------------------------------- 取数与派生（不补任何数值） */
async function load() {
  const soft = p => api.get(p).catch(e => ({_error: e}));
  const [ev, tk, sm, tg] = await Promise.all([api.get('evolution'), soft('tasks'), soft('summary'), soft('targets')]);
  const head = sm.headline || null;
  return {ev, tasks: tk.tasks || [], subjects: sm.subjects || [], pending: sm.pending || [], targets: tg.targets || [],
    rounds: (head && head.rounds) || [], headTarget: (head && head.target && head.target.target_id) || null,
    errors: [tk._error && '任务', sm._error && '研究对象、待确认事项与各轮开始时间', tg._error && '目标环境登记'].filter(Boolean)};
}
/** 数据签名：只看本页用到的数据（总览动态等无关字段不算），没变就不重绘 */
const sigOf = d => JSON.stringify([d.ev, d.tasks, d.subjects, d.pending, d.targets, d.rounds.map(r => [r.run_id, r.created_at]), d.headTarget, d.errors]);

function derive(d) {
  const ev = d.ev;
  const T0 = d.tasks.find(t => t.task_id === 'T0') || null;
  const ref = d.subjects.find(s => s.class === 'reference');
  const refTpl = (ref && ref.name) || ((ev.twins || []).find(t => t.evidence_kind === 'sim') || {}).template || '';
  const exps = new Map((ev.experiments || []).map(e => [e.experiment_id, e]));
  // 当前登记的评测代码与模型检验代码是第几版（接口顶层 eval_code / holdout_code；尚未用于评测 / 检验时为 null）；
  // 各条结果的版本号一律取接口字段（control[] / model[] 的 code_version、实验的 holdout_code_version），实验完成时间取接口 ended_at
  const evalNo = curVer(ev.eval_code), holdNo = curVer(ev.holdout_code);
  const expSynth = (ev.experiments || []).filter(expSynthetic);
  // 一批拟合的时间：对照实验用实验开始时间，单独的 B 线运行用运行开始时间（与控制表现的轮次一致）；取不到时才用检验时间
  const runT = new Map(d.rounds.map(r => [r.run_id, toMs(r.created_at)]));
  const batchTime = (x, fallback) => {
    const e = x.experiment_id ? exps.get(x.experiment_id) : null, t = e ? toMs(e.created_at) : runT.get(x.run_id);
    return isNum(t) ? t : toMs(fallback);
  };
  const m = {d, T0, refTpl, exps, evalNo, holdNo, batchTime,
    synth: {control: (ev.control || []).filter(isSynthetic).length, model: (ev.model || []).filter(isSynthetic).length, exp: expSynth.length}};
  m.control = deriveControl(d, T0, evalNo);
  m.model = deriveModel(ev, refTpl, exps, batchTime);
  m.versions = deriveVersions(ev, refTpl, exps, batchTime);
  m.groups = deriveGroups((ev.experiments || []).filter(e => !expSynthetic(e)));
  m.pending = derivePending(d, m);
  const times = [...m.control.recs.map(c => toMs(c.created_at)), ...m.model.recs.map(r => toMs(r.ts)),
    ...m.groups.flatMap(g => g.exps.map(e => toMs(e.created_at)))].filter(x => x !== null);
  m.asOf = times.length ? Math.max(...times) : null;
  return m;
}
/** 对照实验的结果是否用到了合成数据（报告指标的证据或血缘） */
const expSynthetic = e => ((e.result && e.result.metrics) || []).some(x => x && (x.fixture_lineage || String(x.evidence || '').split('+').includes('fixture')));

/** cur：当前登记的评测代码是第几版（尚未用于评测时为 null） */
function deriveControl(d, T0, cur) {
  const task = T0 ? T0.task_id : 'T0';
  // 扰动等其他划分的目标（例如动力学扰动目标）不并入主目标的趋势
  const alt = new Set(((T0 && T0.splits) || []).map(s => s.config && s.config.target).filter(Boolean));
  const tgtOf = c => c.target || (String(c.domain || '').includes('/') ? c.domain : null);
  const cand = (d.ev.control || []).filter(c => isResearch(c) && (c.role === 'before' || c.role === 'after') && c.task_id === task
    && c.split === 'dev' && String(tgtOf(c) || '').startsWith('hidden/') && !alt.has(tgtOf(c)));
  // 主目标：首页主结果所用的目标优先，否则取评测最多的目标
  const freq = new Map();
  cand.forEach(c => freq.set(tgtOf(c), (freq.get(tgtOf(c)) || 0) + 1));
  const target = freq.has(d.headTarget) ? d.headTarget : ([...freq.entries()].sort((a, b) => b[1] - a[1])[0] || [null])[0];
  const all = cand.filter(c => tgtOf(c) === target);
  const recs = all.filter(c => !c.integrity && toMs(c.created_at) !== null);
  // 一个轮次 = 一次 B 线运行：同一运行的校准前 / 后两条评测对齐到同一轮；时间用运行开始时间
  const runT = new Map(d.rounds.map(r => [r.run_id, toMs(r.created_at)]));
  const byRun = new Map();
  recs.forEach(c => {
    const r = byRun.get(c.run_id) || {run_id: c.run_id, evalT: Infinity, before: null, after: null};
    r.evalT = Math.min(r.evalT, toMs(c.created_at));
    if (!r[c.role] || toMs(c.created_at) > toMs(r[c.role].created_at)) r[c.role] = c;
    byRun.set(c.run_id, r);
  });
  const rounds = [...byRun.values()].map(r => {
    const rt = runT.get(r.run_id), rec = r.after || r.before;
    return {...r, t: isNum(rt) ? rt : r.evalT, fromRun: isNum(rt), code: rec.code || '', ver: isNum(rec.code_version) ? rec.code_version : null};
  }).sort((a, b) => a.t - b.t);
  rounds.forEach((r, i) => { r.i = i; });
  const shown = rounds.slice(-MAX_ROUNDS);
  const th = metric => ((T0 && T0.thresholds) || []).find(h => h.metric === metric) || null;
  const ns = [...new Set(shown.flatMap(r => [r.before, r.after]).filter(Boolean).map(x => x.n_valid).filter(isNum))];
  const c = {target, rounds, shown, recs, broken: all.length - recs.length, cur, ns, rmseTh: th('rmse_rad'), lagTh: th('lag_ms')};
  c.switches = switchesOf(shown);
  c.groups = lagGroups(c);
  return c;
}

/** 两轮是否用同一版评测代码（代码摘要与版本号都相同）：只有这时才连线，否则在两轮之间标出版本切换 */
const sameCode = (a, b) => a.code === b.code && a.ver === b.ver;
/** 图中是否有可以连线的相邻两轮（图例按此画“点 + 线”或只画点） */
const connectRounds = c => c.shown.some((r, k) => k > 0 && sameCode(c.shown[k - 1], r));
/** 相邻两轮之间的评测代码切换：找切换两侧都评测过的同一个控制器，看读数怎么变 */
function switchesOf(shown) {
  const out = [];
  for (let k = 1; k < shown.length; k++) {
    const a = shown[k - 1], b = shown[k];
    if (sameCode(a, b)) continue;
    let same = null;
    for (const role of ['before', 'after']) {
      const x = a[role], y = b[role];
      if (x && y && x.controller && x.controller === y.controller) { same = {role, x, y}; break; }
    }
    // lag：跟踪误差不变、滞后读数变了（评测代码改了滞后估计）；same：读数相近；other：两项都变；unknown：没有可对照的控制器
    let kind = 'unknown';
    if (same) {
      const dl = fmt.change(same.x.mean_lag_ms, same.y.mean_lag_ms), dr = fmt.change(same.x.mean_rmse_rad, same.y.mean_rmse_rad);
      if (dl !== null && dr !== null) kind = Math.abs(dr) >= 0.01 ? 'other' : Math.abs(dl) > 0.1 ? 'lag' : 'same';
    }
    out.push({k, a, b, same, kind});
  }
  return out;
}
/** 滞后读数可直接比较的轮次分组：在“滞后估计变了 / 无法对照”的切换处分开 */
function lagGroups(c) {
  const cut = new Set(c.switches.filter(s => s.kind !== 'same').map(s => s.k));
  const groups = [];
  let cur = [];
  c.shown.forEach((r, k) => { if (k && cut.has(k)) { groups.push(cur); cur = []; } cur.push(r); });
  if (cur.length) groups.push(cur);
  return groups;
}
const roundNos = rs => rs.map(r => r.i + 1).join('、');

function deriveModel(ev, tpl, exps, batchTime) {
  const recs = (ev.model || []).filter(r => r.template === tpl && isResearch(r) && String(r.target || '').startsWith('hidden/')
    && isNum(r.candidate_rad) && toMs(r.ts) !== null).sort((a, b) => toMs(a.ts) - toMs(b.ts));
  const batches = new Map();
  recs.forEach(r => {
    const k = r.experiment_id || r.run_id;
    if (!batches.has(k)) {
      const e = r.experiment_id ? exps.get(r.experiment_id) : null;
      batches.set(k, {key: k, t: batchTime(r, r.ts), exp: e, recs: []});
    }
    batches.get(k).recs.push(r);
  });
  return {recs, batches: [...batches.values()].sort((a, b) => a.t - b.t)};
}

function deriveVersions(ev, tpl, exps, batchTime) {
  const twin = (ev.twins || []).find(t => t.template === tpl) || null;
  if (!twin) return {twin: null};
  const vers = twin.versions || [];
  const head = vers.find(v => v.is_head) || null;
  const cands = vers.filter(v => v.origin === 'fit' && isResearch(v)).sort((a, b) => (toMs(a.created_at) || 0) - (toMs(b.created_at) || 0));
  const passed = cands.filter(v => v.holdout && v.holdout.accept === true);
  const specs = (twin.param_specs || []).filter(p => Array.isArray(p.range) && p.range.length === 2);
  const fitted = new Set(cands.flatMap(v => Object.keys(v.fitted || {})));
  const params = specs.filter(p => fitted.has(p.name)).map(p => {
    const pts = cands.map(v => ({v: (v.fitted || {})[p.name], ver: v, t: batchTime(v, v.created_at), src: sourceOf(v, exps)})).filter(x => isNum(x.v));
    const vals = pts.map(x => x.v), med = median(vals), nomPos = rangePos(p.nominal, p), medPos = med === null ? null : rangePos(med, p);
    return {p, pts, vals, nomPos, shift: nomPos === null || medPos === null ? 0 : Math.abs(medPos - nomPos)};
  }).filter(r => r.pts.length).sort((a, b) => b.shift - a.shift);
  return {twin, head, cands, passed, params, promoted: !!(head && head.origin !== 'nominal')};
}

/** 单个实验的结论：从报告的逐种子数值计算（a = 对照组，b = 处理组） */
function verdict(e) {
  const r = e.result;
  if (!r || !(r.metrics || []).length) return {state: e.phase === 'running' || e.status === 'running' || e.active_runs ? 'running' : 'none'};
  const mt = r.metrics.find(x => x.metric === 'model.holdout_rmse_rad') || r.metrics[0];
  if (mt.fixture_lineage || String(mt.evidence || '').split('+').includes('fixture')) return {state: 'synthetic'};
  const info = metricInfo(mt.metric);
  const sense = mt.sense || info.sense || -1;
  const pairs = [];
  (mt.a || []).forEach((a, i) => { const b = (mt.b || [])[i]; if (isNum(a) && isNum(b)) pairs.push({seed: (e.seeds || [])[i] ?? i, a, b}); });
  if (!pairs.length) return {state: 'none'};
  const meanA = avg(pairs.map(p => p.a)), meanB = avg(pairs.map(p => p.b));
  const rel = fmt.change(meanA, meanB);
  return {state: 'ok', info, sense, pairs, meanA, meanB, rel, n: pairs.length, armA: r.vs, armB: r.arm,
    better: pairs.filter(p => (sense < 0 ? p.b < p.a : p.b > p.a)).length,
    worse: pairs.filter(p => (sense < 0 ? p.b > p.a : p.b < p.a)).length,
    negligible: rel !== null && Math.abs(rel) < 0.01, improved: rel !== null && Math.abs(rel) >= 0.01 && (sense < 0 ? rel < 0 : rel > 0),
    validPairs: r.valid_pairs, nPairs: r.n_pairs, evidence: mt.evidence || 'sim'};
}

function deriveGroups(list) {
  const norm = s => String(s || '').replace(/\s+/g, ' ').trim();
  // 标题去掉批次信息（第 N 次 / 重复 / 复现 / 批次 N）后相同的视为同一研究问题；有假设时按假设归组
  const stripBatch = t => norm(t).replace(/[（(]\s*(第\s*\d+\s*[次批轮]|重复\s*\d*|复现|批次\s*\d+)\s*[)）]/g, '')
    .replace(/\s*[·#]\s*(第\s*\d+\s*[次批轮]|重复\s*\d*|复现|批次\s*\d+)\s*$/, '').trim();
  const groups = new Map();
  list.forEach(e => {
    const k = norm(e.hypothesis) || stripBatch(e.title) || e.experiment_id;
    if (!groups.has(k)) groups.set(k, {key: k, hypothesis: norm(e.hypothesis), title: stripBatch(e.title), exps: []});
    groups.get(k).exps.push(e);
  });
  return [...groups.values()].map(g => {
    g.exps.sort((a, b) => (toMs(a.created_at) || 0) - (toMs(b.created_at) || 0));
    const conds = new Map();
    g.exps.forEach(e => {
      const ck = budgetKey(e.budget);
      if (!conds.has(ck)) conds.set(ck, {key: ck, budget: e.budget || {}, exps: []});
      conds.get(ck).exps.push(e);
    });
    g.conds = [...conds.values()].sort((a, b) => budgetOrder(a.budget) - budgetOrder(b.budget));
    g.conds.forEach(c => c.exps.forEach((e, i) => { e.$rep = i + 1; e.$v = verdict(e); }));
    const sig = e => JSON.stringify((e.arms || []).map(a => [a.name, a.role, a.description]));
    g.sharedArms = g.exps.every(e => sig(e) === sig(g.exps[0])) ? g.exps[0].arms || [] : null;
    g.last = Math.max(...g.exps.map(e => toMs(e.created_at) || 0));
    return g;
  }).sort((a, b) => b.last - a.last);
}

function derivePending(d, m) {
  const T0 = m.T0, ctl = (d.ev.control || []).filter(isResearch);
  const sp = name => ((T0 && T0.splits) || []).find(s => s.name === name) || null;
  const tgt = id => d.targets.find(t => t.target_id === id) || null;
  const subj = cls => d.subjects.find(s => s.class === cls) || null;
  const pend = id => d.pending.find(p => p.id === id) || null;
  const splitWord = s => SPLIT_STATE[s.status] || s.status;
  // 待确认事项：“等待 <负责人>：<事项原文>”；只替换术语与内部引用，不截断，不显示事项编号
  const wait = p => (p ? `等待 ${ownerText(p.owner)}：${plainText(p.item)}。` : '');
  const used = [...new Set(ctl.map(c => c.split).filter(Boolean))].map(s => SPLIT[s] || s);
  const usedText = used.length ? `现有研究用评测只覆盖${used.join('、')}` : '目前没有研究用评测';
  const draft = !T0 || T0.status !== 'frozen';
  const noSplit = name => (T0 ? `T0 没有登记${name}划分。` : '还没有登记任务。');
  const items = [];

  // 鲁棒性：动力学扰动划分与扰动目标
  const dp = sp('dynamics_perturbed'), dpId = dp && dp.config && dp.config.target, dpT = dpId ? tgt(dpId) : null;
  const nDp = ctl.filter(c => c.split === 'dynamics_perturbed' || (dpId && (c.target === dpId || c.domain === dpId))).length;
  const dpWhat = dp && /（(.+?)）/.exec(dp.description || '');
  items.push({title: '鲁棒性', sub: `${SPLIT.dynamics_perturbed}目标`, chip: nDp ? chip('done', `已有 ${nDp} 条评测`) : chip('off', '未评测'),
    why: dp ? `T0 的${SPLIT.dynamics_perturbed}划分${splitWord(dp)}${dpT ? `，${targetName(dpId)}${TARGET_STATE[dpT.status] || dpT.status}` : ''}${dpWhat ? `（扰动${dpWhat[1]}）` : ''}；`
      + (nDp ? `已有 ${nDp} 条评测。` : `还没有任何评测记录，${usedText}。`) : noSplit(SPLIT.dynamics_perturbed)});

  // 未见参考轨迹：控制器层面的 heldout_unseen 划分（与模型检验的留出探测无关）
  const hu = sp('heldout_unseen');
  const nHu = ctl.filter(c => c.split === 'heldout_unseen').length;
  items.push({title: SPLIT.heldout_unseen, sub: '控制器层面：整定时从未用过的参考轨迹', chip: nHu ? chip('done', `已有 ${nHu} 条评测`) : chip('off', '未评测'),
    why: (hu ? `T0 的${SPLIT.heldout_unseen}划分${splitWord(hu)}${hu.description ? `（${plainText(hu.description)}）` : ''}；` + (nHu ? `已有 ${nHu} 条评测。` : '还没有任何评测记录。')
      : noSplit(SPLIT.heldout_unseen)) + '它检验控制器能否跟踪没见过的轨迹，与上文模型检验用的留出探测无关。'});

  // 独立验收：验收报告计数（接口 audit）+ 验收目标 + T0 是否冻结
  const au = d.targets.find(t => t.role === 'audit' && t.template === m.refTpl) || null;
  const nAu = d.ev.audit && isNum(d.ev.audit.count) ? d.ev.audit.count : null;
  items.push({title: '独立验收', sub: '只受理冻结候选的保留环境',
    chip: nAu ? chip('done', `已有 ${nAu} 份验收报告`) : au && au.status === 'sealed' ? chip('plan', '验收环境就绪 · 尚未验收') : chip('off', '未评测'),
    why: `${au ? `验收环境${TARGET_STATE[au.status] || au.status}${au.notes ? `（${plainText(au.notes)}）` : ''}` : '没有登记验收环境'}；`
      + (nAu === null ? '没有读取到验收报告的记录。' : nAu ? `已有 ${nAu} 份验收报告。`
        : !T0 ? '还没有登记任务。' : draft ? 'T0 评测标准仍是草案、没有冻结，还不能提交独立验收。' : 'T0 评测标准已冻结，还没有提交候选。') + wait(pend('P-4'))});

  // 多指手模型：公开多指绳驱手模型 + 等待多指手模型的任务
  const pub = subj('public');
  const blocked = d.tasks.filter(t => (t.blocked_by || []).some(b => /多指/.test(b)));
  const pubName = (pub && pub.name) || '公开多指绳驱手模型';
  items.push({title: '多指手模型', sub: pubName, chip: pub && pub.status === 'in_use' ? chip('done', '使用中') : chip('plan', '未接入'),
    why: `${pubName}${pub && pub.status === 'in_use' ? '已接入' : '尚未接入'}${blocked.length ? `；${blocked.length} 个任务（${blocked.map(t => t.title).join('、')}）都在等待多指手模型` : ''}。`
      + wait(pub && pub.pending)});

  // CyberHand 仿真
  const chs = subj('cyberhand_sim');
  const stand = d.targets.filter(t => (t.role === 'mock' || t.role === 'real') && t.template === m.refTpl);
  const urdf = chs && chs.pending ? /预计\s*(\d{1,2})\/(\d{1,2})/.exec(chs.pending.item || '') : null;
  items.push({title: 'CyberHand 仿真', sub: (chs && chs.name) || 'CyberHand 仿真模型',
    chip: chs && chs.status === 'in_use' ? chip('done', '使用中') : chip('warn', `等待模型${urdf ? `（URDF 预计 ${+urdf[1]}月${+urdf[2]}日）` : ''}`),
    why: `${chs && chs.pending ? wait(chs.pending) : '尚未接入。'}在那之前，本页所有结果都来自参考单指模型 ${m.refTpl}，不代表 CyberHand 的性能。`,
    more: stand.length ? `硬件替身与真机目标目前登记的模板也是 ${m.refTpl}，它们的结果同样不能标成 CyberHand。` : ''});

  // 真机
  const real = subj('cyberhand_real'), rt = d.targets.find(t => t.role === 'real') || null;
  const notes = rt ? ((rt.capabilities && rt.capabilities.notes) || rt.notes || '') : '';
  const plan = /(\d{4})-(\d{1,2})(?![\d-])/.exec(notes);
  const zr = sp('zero_shot_real');
  items.push({title: '真机', sub: (real && real.name) || '真实 CyberHand',
    chip: real && real.status === 'available' ? chip('done', '已接入') : chip('off', `未到机${plan ? `（预计 ${plan[1]} 年 ${+plan[2]} 月）` : ''}`),
    why: `${notes ? `目标登记：${plainText(notes)}` : '真机尚未接入'}${zr ? `；T0 的${SPLIT.zero_shot_real}划分${splitWord(zr)}` : ''}。` + wait(real && real.pending)});
  return items;
}

/* ---------------------------------------------------------------- 各区块 */
function scopeBar(m) {
  const s = m.synth, n = s.control + s.model + s.exp;
  const parts = [s.control ? `${s.control} 条控制评测` : '', s.model ? `${s.model} 条模型检验` : '', s.exp ? `${s.exp} 个对照实验` : ''].filter(Boolean);
  return html`<ul class="ev-scope" aria-label="本页结果的范围">
    <li>${subject('reference', m.refTpl)}</li>
    <li>${evidence('sim')}</li>
    <li>${m.T0 ? protocol(m.T0.status) : chip('neutral', '评测标准状态未读取到')}</li>
    ${n ? html`<li class="ev-scope-x">${icon('minus')}<span>另有 ${n} 条结果用到了合成数据（直接或在上游：${parts.join('、')}），不计入本页，<a class="textlink" href="#dev/runs">见开发者工具</a></span></li>` : ''}
  </ul>`;
}

const roundTime = r => `${fmt.date(r.t)}${r.fromRun ? ' 开始' : '（评测时间）'}`;
/** 这一轮是否用当前登记的评测代码评测（版本号与接口 eval_code.current 相同） */
const isCurVer = (c, r) => isNum(c.cur) && r.ver === c.cur;
const verText = (c, r) => (isNum(r.ver) ? `评测代码第 ${r.ver} 版${isCurVer(c, r) ? '（当前）' : ''}` : '评测代码版本未登记');

/** 图下说明：评测代码在哪两轮之间更新、同一个控制器的读数怎么变、哪些轮次不直接比较（全部由数据得出） */
function controlNote(c) {
  const out = [];
  const vers = [...new Set(c.shown.map(r => r.ver))];
  if (c.switches.length) out.push(`各轮分别用评测代码第 ${verList(c.shown.map(r => r.ver))} 版评测，竖线是版本切换处；较早的结果保留原样，没有用新版本重跑`);
  else if (vers.length === 1 && isNum(vers[0])) out.push(`${roundsWord(c.shown.length)}都用评测代码第 ${vers[0]} 版评测`);
  c.switches.forEach((s, j) => {
    const at = `第 ${s.a.i + 1}→${s.b.i + 1} 轮之间评测代码${j ? '又' : ''}更新${isNum(s.a.ver) && isNum(s.b.ver) ? `（第 ${s.a.ver} 版 → 第 ${s.b.ver} 版）` : ''}`;
    const q = s.same, ctl = q ? `同一个${ROLE[q.role]}控制器` : '';
    if (s.kind === 'lag') {
      out.push(`${at}，${ctl}的滞后读数从 ${fmt.ms(q.x.mean_lag_ms)} 变为 ${fmt.ms(q.y.mean_lag_ms)}，跟踪误差几乎不变（${fmt.deg(q.x.mean_rmse_rad)} 与 ${fmt.deg(q.y.mean_rmse_rad)}）——`
        + '控制器没有变，这部分差异来自评测代码，不能算作控制器的进步或退步');
    } else if (s.kind === 'same') {
      out.push(`${at}，${ctl}的读数相近（滞后 ${fmt.ms(q.x.mean_lag_ms)} 与 ${fmt.ms(q.y.mean_lag_ms)}，跟踪误差 ${fmt.deg(q.x.mean_rmse_rad)} 与 ${fmt.deg(q.y.mean_rmse_rad)}）`);
    } else if (s.kind === 'other') {
      out.push(`${at}，${ctl}的跟踪误差（${fmt.deg(q.x.mean_rmse_rad)} 与 ${fmt.deg(q.y.mean_rmse_rad)}）和滞后（${fmt.ms(q.x.mean_lag_ms)} 与 ${fmt.ms(q.y.mean_lag_ms)}）读数都有变化，两轮结果不直接比较`);
    } else {
      out.push(`${at}，两侧没有同一个控制器的读数可以对照，跨版本的差异不能直接算作控制器的变化`);
    }
  });
  if (c.groups.length > 1) {
    out.push(`所以${c.groups.map(g => `第 ${roundNos(g)} 轮（评测代码第 ${verList(g.map(r => r.ver))} 版）`).join('与')}的滞后读数和通过数不直接比较，`
      + '它们之间的差异不是同一设置下的自然波动');
    // 跟踪误差不受影响：同一个控制器在各版本下读数几乎相同
    const lagOnly = c.switches.filter(s => s.kind !== 'same');
    if (lagOnly.length && lagOnly.every(s => s.kind === 'lag')) out.push('跟踪误差不受这些更新影响，可以跨轮比较');
  }
  if (c.shown.length && !c.shown.some(r => isCurVer(c, r))) {
    out.push(isNum(c.cur) ? `当前登记的评测代码（第 ${c.cur} 版）还没有用来重跑图中的任何一轮`
      : '当前登记的评测代码尚未用于评测，图中各轮都没有用它重跑');
  }
  return out.length ? out.join('。') + '。' : '';
}

/** 相对阈值的位置：阈值按单个回合判定；均值超过阈值不到 5% 时写“略高于” */
function vsThreshold(rs, role, get, th, f) {
  if (!isNum(th)) return '';
  const vals = rs.map(r => get(r[role]));
  const over = rs.filter((r, k) => vals[k] >= th);
  if (!over.length) return Math.max(...vals) <= th / 2 ? '，都不到阈值的一半' : `，都低于 ${f(th)} 的单回合阈值`;
  const slight = over.every(r => (get(r[role]) - th) / th < 0.05) ? '略' : '';
  return over.length === rs.length ? `，都${slight}高于 ${f(th)} 的单回合阈值` : `，其中第 ${roundNos(over)} 轮${slight}高于 ${f(th)} 的单回合阈值`;
}

function rmseNote(c) {
  const rs = c.shown.filter(r => r.before && r.after && isNum(r.before.mean_rmse_rad) && isNum(r.after.mean_rmse_rad));
  const out = [];
  if (rs.length) {
    const w = roundsWord(rs.length), ch = rs.map(r => fmt.change(r.before.mean_rmse_rad, r.after.mean_rmse_rad));
    if (ch.every(x => x < 0)) out.push(`${w}校准后都比校准前低 ${span(ch.map(Math.abs), pctText)}`);
    else if (ch.every(x => x > 0)) out.push(`${w}校准后都比校准前高 ${span(ch, pctText)}`);
    else out.push(`各轮校准后相对校准前的变化为 ${ch.map(x => fmt.signedPct(x)).join('、')}`);
    // 前后之差与回合间的波动（标准差）相比
    const sb = rs.map(r => sdOf(r.before, 'rmse_rad')), sa = rs.map(r => sdOf(r.after, 'rmse_rad'));
    if (sb.every(isNum) && sa.every(isNum)) {
      const sep = rs.every((r, k) => Math.abs(r.before.mean_rmse_rad - r.after.mean_rmse_rad) > 3 * Math.max(sb[k], sa[k]));
      out.push(`回合间标准差校准前 ${span(sb, v => fmt.deg(v))}、校准后 ${span(sa, v => fmt.deg(v))}${sep ? '，前后之差远大于回合间的波动' : ''}`);
    }
  }
  const th = c.rmseTh && c.rmseTh.value;
  const pts = c.shown.flatMap(r => [r.before, r.after]).filter(x => x && isNum(x.mean_rmse_rad));
  if (isNum(th) && pts.length) {
    const hi = Math.max(...pts.map(x => x.mean_rmse_rad));
    out.push(hi <= th / 2 ? `所有点都不到 ${fmt.deg(th, 1)} 单回合阈值的一半` : hi < th ? `所有点都低于 ${fmt.deg(th, 1)} 的单回合阈值` : `有的点高于 ${fmt.deg(th, 1)} 的单回合阈值`);
  }
  return out.length ? out.join('；') + '。' : '';
}

function lagNote(c) {
  const th = c.lagTh && c.lagTh.value;
  const thF = v => `${fmt.n(v)} ms`;
  const part = role => {
    const rs = c.shown.filter(r => r[role] && isNum(r[role].mean_lag_ms));
    if (!rs.length) return '';
    const vals = rs.map(r => r[role].mean_lag_ms);
    const list = vals.length <= 4 ? `${vals.map(v => v.toFixed(1)).join('、')} ms` : span(vals, v => fmt.ms(v));
    return `${ROLE[role]}${roundsWord(rs.length)}${rs.length > 1 ? '（从早到晚）' : ''}的平均响应滞后为 ${list}${vsThreshold(rs, role, x => x.mean_lag_ms, th, thF)}`;
  };
  const out = [part('before'), part('after')].filter(Boolean);
  if (c.groups.length > 1) out.push(`${c.groups.map(g => `第 ${roundNos(g)} 轮`).join('与')}的滞后由不同版本的评测代码估计，不直接比较（见图下说明）`);
  return out.length ? out.join('；') + '。' : '';
}

/** 未通过回合的原因（接口 terminal_counts，原始枚举经词典转成人话） */
const failsOf = rec => Object.entries((rec && rec.terminal_counts) || {}).filter(([k, n]) => k !== 'goal_reached' && n > 0);
const failText = rec => failsOf(rec).map(([k, n]) => `${TERMINAL[k] || '其他原因'} ${n} 次`).join('、');

function passNote(c) {
  const fr = role => c.shown.filter(r => r[role] && isNum(r[role].n_valid)).map(r => r[role]);
  const b = fr('before'), a = fr('after');
  if (!b.length && !a.length) return '';
  const f = x => fmt.frac(x.n_success, x.n_valid);
  const listOf = xs => (xs.length > 1 && xs.every(x => f(x) === f(xs[0])) ? `都是 ${f(xs[0])}` : `${xs.length > 4 ? span(xs.map(x => x.success_rate), pctText) : xs.map(f).join('、')}`);
  const out = [];
  out.push([b.length ? `校准前${roundsWord(b.length)}${b.length > 1 ? '（从早到晚）' : ''}通过 ${listOf(b)}` : '',
    a.length ? `校准后${roundsWord(a.length)}${a.length > 1 && a.every(x => f(x) === f(a[0])) ? '' : '通过 '}${listOf(a)}` : ''].filter(Boolean).join('，') + '。');
  // 校准前未通过回合的原因：只有一种时直接写出（逐轮次数）
  const fb = b.filter(x => failsOf(x).length);
  const reasons = [...new Set(fb.flatMap(x => failsOf(x).map(([k]) => k)))];
  if (reasons.length === 1) out.push(`校准前未通过的回合全部是${TERMINAL[reasons[0]] || '同一原因'}（${fb.map(x => failsOf(x)[0][1]).join('、')} 次）。`);
  // 校准前平均滞后贴着阈值（相差不到 10%）时，通过数对滞后很敏感
  const th = c.lagTh && c.lagTh.value;
  if (isNum(th) && b.some(x => isNum(x.mean_lag_ms) && Math.abs(x.mean_lag_ms - th) / th < 0.1)) {
    const ch = c.shown.filter(r => r.before && r.after).map(r => fmt.change(r.before.mean_rmse_rad, r.after.mean_rmse_rad)).filter(isNum);
    const stable = ch.length >= 2 && Math.max(...ch) - Math.min(...ch) <= 0.05;
    out.push('阈值按单个回合判定：平均响应滞后略高于阈值时，有的回合通过、有的超限，通过数随之波动；只看通过率会放大或缩小改进'
      + (stable ? '，跟踪误差的降幅各轮一致，更能代表改进。' : '。'));
  }
  return out.join('');
}

/** 本区结论（手机上放在最前）：跟踪误差的稳定降幅 + 通过数 */
function controlLead(c) {
  const rs = c.shown.filter(r => r.before && r.after);
  if (!rs.length) return '';
  const w = roundsWord(rs.length), out = [];
  const ch = rs.map(r => fmt.change(r.before.mean_rmse_rad, r.after.mean_rmse_rad));
  if (ch.every(x => isNum(x) && x < 0)) out.push(`${w}校准后的跟踪误差都比校准前低 ${span(ch.map(Math.abs), pctText)}`);
  const f = x => fmt.frac(x.n_success, x.n_valid);
  const full = rs.every(r => isNum(r.after.n_valid) && r.after.n_success === r.after.n_valid);
  const sameN = rs.every(r => f(r.after) === f(rs[0].after));
  const why = [c.groups.length > 1 ? '评测代码版本' : '',
    isNum(c.lagTh && c.lagTh.value) && rs.some(r => isNum(r.before.mean_lag_ms) && Math.abs(r.before.mean_lag_ms - c.lagTh.value) / c.lagTh.value < 0.1) ? '单回合阈值' : ''].filter(Boolean);
  out.push(`${full ? `校准后${w}都通过${sameN ? ` ${f(rs[0].after)}` : ''}` : `校准后通过 ${rs.map(r => f(r.after)).join('、')}`}，校准前为 ${rs.map(r => f(r.before)).join('、')}`
    + (why.length ? `，受${why.join('与')}影响，不宜单独比较` : ''));
  return out.join('；') + '。';
}

function readout(c, f) {
  const last = c.shown[c.shown.length - 1];
  if (!last) return '';
  return html`<p class="ev-read"><span class="ev-read-k">最近一轮</span>
    <span><i class="mk" style="--c:${COLOR.before}"></i>校准前 ${last.before ? f(last.before, false) : '—'}</span>
    <span><i class="mk" style="--c:${COLOR.after}"></i>校准后 ${last.after ? f(last.after, true) : '—'}</span></p>`;
}
const readDeg = (rec, good) => { const s = sdOf(rec, 'rmse_rad'); return html`<b class="${good ? 'ev-good' : ''}">${fmt.deg(rec.mean_rmse_rad)}</b>${isNum(s) ? html`<small>± ${fmt.deg(s)}</small>` : ''}`; };
const readMs = (rec, good) => { const s = sdOf(rec, 'lag_ms'); return html`<b class="${good ? 'ev-good' : ''}">${fmt.ms(rec.mean_lag_ms)}</b>${isNum(s) ? html`<small>± ${s.toFixed(1)} ms</small>` : ''}`; };
const readPass = (rec, good) => html`<b class="${good ? 'ev-good' : ''}">${fmt.frac(rec.n_success, rec.n_valid)}</b>`;

function smallCard(key, title, unit, help, side, read, note) {
  return html`<article class="panel ev-sm" aria-labelledby="evSm-${key}">
    <div class="ev-sm-head"><div class="ev-sm-title"><h3 id="evSm-${key}">${title}<span class="ev-unit">${unit}</span>${help ? tip(help, `${title}的说明`) : ''}</h3>${side ? html`<span class="ev-th">${side}</span>` : ''}</div>${read}</div>
    <div class="ev-sm-chart" data-chart="${key}"></div>
    ${note ? html`<p class="ev-sm-note">${note}</p>` : ''}
  </article>`;
}

function roundKey(c) {
  return html`<ol class="ev-rounds" aria-label="各轮的开始时间与评测代码版本">${c.shown.map(r => html`<li>
    <b>第 ${r.i + 1} 轮</b><span>${roundTime(r)}</span><span class="ev-rounds-ver">${verText(c, r)}</span>${trace(`#dev/runs/${encodeURIComponent(r.run_id)}`)}</li>`)}</ol>`;
}

function controlSection(m) {
  const c = m.control, T0 = m.T0, draft = draftWord(T0);
  if (!c.shown.length) {
    return section('控制表现（目标环境）', html`<div class="panel">${emptyState('未评测', `目标环境上还没有仿真证据、无合成输入的校准前 / 校准后评测。提交${B_RUN}（测量 → 校准模型 → 验证控制改善）后会出现在这里。`, 'wait')}</div>`, {id: 'ev-control'});
  }
  const nText = c.ns.length === 1 ? `各 ${c.ns[0]} 次测试` : c.ns.length ? `${span(c.ns, String)} 次测试` : '测试次数未登记';
  const connect = connectRounds(c);
  const legendItems = [
    {kind: connect ? 'linept' : 'dot', color: COLOR.before, label: '校准前：用名义模型（未经校准）整定的控制器'},
    {kind: connect ? 'linept' : 'dot', color: COLOR.after, label: '校准后：用校准后的模型整定的控制器'},
    ...(c.switches.length ? [{kind: 'vline', color: 'var(--peri)', label: '评测代码更新（竖线右侧起用新版本）'}] : []),
    ...(c.rmseTh || c.lagTh ? [{kind: 'line', dash: true, color: 'var(--amber)', label: `单回合通过阈值${draft}`}] : []),
  ];
  const code = controlNote(c), lead = controlLead(c);
  const rTh = c.rmseTh ? `单回合阈值 ${thresholdValue(c.rmseTh)}${draft}` : '';
  const lTh = c.lagTh ? `单回合阈值 ${thresholdValue(c.lagTh)}${draft}` : '';
  const nEach = c.ns.length === 1 ? `每轮 ${c.ns[0]} 次测试` : '';
  const last = c.shown[c.shown.length - 1];
  const more = c.rounds.length > c.shown.length ? `，图中为最近 ${c.shown.length} 轮` : '';
  return section('控制表现（目标环境）', html`
    ${lead ? html`<p class="ev-ctl-lead">${lead}</p>` : ''}
    <div class="ev-legend-row">${legend(legendItems)}<span class="ev-latest">最近一轮：${roundTime(last)}的运行，共 ${c.rounds.length} 轮${more}</span></div>
    ${roundKey(c)}
    <div class="ev-sm-grid">
      ${smallCard('rmse', '跟踪误差', '°', `${metricInfo('control.mean_rmse_rad').help}。点旁的 ± 是回合间的标准差。`, rTh, readout(c, readDeg), rmseNote(c))}
      ${smallCard('lag', '平均响应滞后', 'ms', `${metricInfo('control.mean_lag_ms').help}。图中是每轮所有测试的平均，± 是回合间的标准差。`, lTh, readout(c, readMs), lagNote(c))}
      ${smallCard('pass', '任务通过率', '%', '计分时段内跟踪误差、滞后、最大误差都低于阈值且关节不越界，才算通过；读数里给出通过次数 / 有效测试次数。', nEach, readout(c, readPass), passNote(c))}
    </div>
    ${code ? html`<p class="ev-foot">${icon('info')}<span>${code}</span></p>` : ''}
    ${c.broken ? html`<p class="ev-foot ev-warn">${icon('alert')}<span>另有 ${c.broken} 条评测的实验文件缺失或损坏，没有画进图里。</span></p>` : ''}`,
  {id: 'ev-control', note: `控制器评测：${T0 ? `${T0.task_id} ${T0.title}` : 'T0'} · ${SPLIT.dev} · ${targetName(c.target)}；每轮校准前、校准后控制器${nText}。`});
}

function modelSection(m) {
  const md = m.model, info = metricInfo('model.holdout_rmse_rad');
  const probes = [...new Set(md.recs.map(r => r.probes).filter(isNum))];
  const note = `${info.help}。${probes.length ? `样本量：每个候选（一次校准）在 ${span(probes, String)} 段留出探测动作上检验。` : ''}`;
  if (!md.recs.length) {
    return section(info.label, html`<div class="panel">${emptyState('未评测', `参考模型 ${m.refTpl} 在目标环境上还没有仿真证据、无合成输入的模型检验。`, 'wait')}</div>`, {id: 'ev-model', note});
  }
  const cand = md.recs.map(r => r.candidate_rad), bases = md.recs.map(r => r.base_rad).filter(isNum);
  const below = md.recs.filter(r => isNum(r.base_rad) && r.candidate_rad < r.base_rad).length;
  const worst = md.recs.reduce((a, b) => (b.candidate_rad > a.candidate_rad ? b : a));
  const ws = sourceOf(worst, m.exps), we = worst.experiment_id ? m.exps.get(worst.experiment_id) : null;
  const usedV = md.recs.map(r => r.code_version);
  const lead = `${md.recs.length} 个校准候选的${info.label}为 ${span(cand, v => fmt.deg(v))}（中位数 ${fmt.deg(median(cand))}）`
    + (bases.length ? `，${below === md.recs.length ? '全部' : `其中 ${below} 个`}低于校准前模型（名义参数）的 ${span(bases, v => fmt.deg(v))}` : '')
    + (md.recs.length > 1 ? `；误差最大的一个（${fmt.deg(worst.candidate_rad)}）来自${ws.label}${we ? `、${budgetText(we.budget, true)}的对照实验` : ''}` : '') + '。';
  const verNote = usedV.some(isNum) ? `这些候选由模型检验代码第 ${verList(usedV)} 版检验${isNum(m.holdNo) ? `（当前登记第 ${m.holdNo} 版）` : '（当前登记的代码尚未用于检验）'}，不同版本的结果没有重跑。` : '';
  const srcCount = new Map();
  md.recs.forEach(r => { const s = sourceOf(r, m.exps); const x = srcCount.get(s.key) || {...s, n: 0}; x.n++; srcCount.set(s.key, x); });
  const items = [...srcCount.values()].sort((a, b) => SRC_ORDER.indexOf(a.key) - SRC_ORDER.indexOf(b.key))
    .map(s => ({kind: 'dot', color: s.color, label: `${s.label}（${s.n}）`}));
  items.push({kind: 'vline', color: 'var(--ink-2)', label: '同批校准前模型（名义参数）的误差'});
  const shown = md.batches.slice(-MODEL_BATCHES);
  const rows = md.recs.slice().reverse().map(r => {
    const s = sourceOf(r, m.exps), v = r.code_version;
    return [fmt.date(m.batchTime(r, r.ts)), s.label, isNum(r.seed) ? String(r.seed) : '—', fmt.deg(r.candidate_rad), fmt.deg(r.base_rad),
      isNum(r.base_rad) && r.base_rad ? pctText((r.base_rad - r.candidate_rad) / r.base_rad) : '—',
      r.accept === true ? '是' : r.accept === false ? '否' : '—', isNum(r.probes) ? String(r.probes) : '—',
      isNum(v) ? `第 ${v} 版` : '—', trace(`#dev/runs/${encodeURIComponent(r.run_id)}`)];
  });
  return section(info.label, html`
    <div class="panel ev-panel">
      <p class="ev-lead">${lead}</p>
      <div class="ev-chart">
        <div class="chart-top">${legend(items)}${toggleBtn('model')}</div>
        <div class="ev-plot" data-plot="model"></div>
        <div class="ev-table" hidden>${table(['时间', '来源', '种子', info.label, '校准前模型（名义参数）', '降低', BETTER, '留出探测段数', '模型检验代码', ''], rows, [3, 4, 5, 7])}</div>
      </div>
      <p class="note">按时间从上到下，每行是一批拟合（一次对照实验的一组，或一次单独的 ${B_RUN}）；每个点是一个校准候选，竖线是同批校准前模型的误差；横轴按对数刻度。${md.batches.length > shown.length ? `只显示最近 ${shown.length} 批，共 ${md.batches.length} 批见数据表。` : ''}${verNote}</p>
    </div>`, {id: 'ev-model', note});
}

function paramRow(r) {
  const {p} = r, {k, u} = paramUnit(p);
  const f = v => (isNum(v) ? fmt.n(v * k, 3) : '—');
  const label = paramLabel(p), unit = u ? ' ' + u : '';
  const lo = f(p.range[0]), hi = f(p.range[1]), cand = span(r.vals, f);
  return html`<li class="ev-pr">
    <div class="ev-pr-name"><b title="${p.description || ''}">${label}</b><small>先验 ${lo}–${hi}${unit} · ${p.scale === 'log' ? '对数刻度' : '线性刻度'}</small></div>
    <div class="ev-pr-track" role="img" aria-label="${label}：名义 ${f(p.nominal)}${unit}，${r.pts.length} 个校准候选 ${cand}${unit}，先验范围 ${lo}–${hi}${unit}">
      <span class="ev-pr-rail"></span>
      ${r.pts.map(x => { const pos = rangePos(x.v, p); return pos === null ? '' : html`<span class="ev-pr-dot" style="left:${(pos * 100).toFixed(2)}%;--c:${x.src.color}" title="${x.src.label}${isNum(x.ver.seed) ? ` · 种子 ${x.ver.seed}` : ''} · ${fmt.date(x.t)}：${f(x.v)}${unit}"></span>`; })}
      ${r.nomPos !== null ? html`<span class="ev-pr-nom" style="left:${(r.nomPos * 100).toFixed(2)}%" title="名义值 ${f(p.nominal)}${unit}"></span>` : ''}
    </div>
    <div class="ev-pr-val"><span class="dim">名义</span><span>${f(p.nominal)}</span><span class="dim">候选</span><b>${cand}</b><small>${u}</small></div>
  </li>`;
}

/** 拟合诊断（接口 twins 版本的 flags 与 residual_scale）：模型预测误差（留出探测）最大的几个候选若都被标了“弱可辨识方向”，
    返回它们的个数 k、共同来源与说明气泡的文字（正文只写一句，细节放进气泡）；只陈述数据，不作因果推断。不满足时返回 null。
    pool：参与排序的候选（接在“比名义模型更准”的提醒之后时只排这些候选，与“其中”所指一致） */
function fitDiag(v, m, pool = v.cands) {
  const weakDir = c => (c.flags || []).some(f => f === 'weak_direction' || (f && f.type === 'weak_direction'));
  const ranked = pool.filter(c => c.holdout && isNum(c.holdout.candidate_rad)).sort((a, b) => b.holdout.candidate_rad - a.holdout.candidate_rad);
  let k = 0;
  while (k < ranked.length && weakDir(ranked[k])) k++;
  if (k < 2 || k === ranked.length) return null;
  const where = [...new Set(ranked.slice(0, k).map(c => {
    const s = sourceOf(c, m.exps), e = c.experiment_id ? m.exps.get(c.experiment_id) : null;
    return e ? `${s.label}、${budgetText(e.budget, true)}的对照实验` : s.label;
  }))];
  const rs = v.cands.map(c => c.residual_scale).filter(isNum), nWeak = v.cands.filter(weakDir).length;
  const atNoise = rs.length === v.cands.length && Math.min(...rs) >= 0.8 && Math.max(...rs) <= 1.25;
  const help = [atNoise ? `所有 ${v.cands.length} 个校准候选的拟合误差都已降到传感噪声水平（${metricInfo('model.residual_scale').label} ${span(rs, x => fmt.fixed(x, 2))}），单看拟合分不出好坏。` : '',
    `共有 ${nWeak} 个候选被拟合诊断标了“弱可辨识方向”：有参数组合一起变化时，拟合所用探测动作的响应几乎不变，拟合可以很准，但这些参数的绝对值不能单独确定。`].join('');
  return {k, where: where.length === 1 ? where[0] : '', help};
}

function versionSection(m) {
  const v = m.versions;
  if (!v.twin) return section('模型版本', html`<div class="panel">${emptyState('尚无模型版本', `没有找到参考模型 ${m.refTpl} 的版本记录。`)}</div>`, {id: 'ev-versions'});
  const hv = v.twin.head && v.twin.head.version;
  const n = v.cands.length, nb = v.passed.length;
  const which = nb === n ? `全部${BETTER}` : `其中 ${nb} 个${BETTER}`;
  let lead;
  if (!n) lead = `主版本是 v${hv ?? '—'}（${v.promoted ? '拟合参数' : '名义参数'}）；还没有校准候选。`;
  else if (!v.promoted) lead = `主版本仍是 v${hv ?? '—'}（名义参数）。已产生 ${n} 个校准候选，${which}，但都尚未晋升；晋升需负责人批准。`;
  else lead = `主版本为 v${hv ?? '—'}（${fmt.date(v.twin.head.updated_at)} 由${PRINCIPAL(v.twin.head.updated_by)}晋升的拟合版本）；共产生 ${n} 个校准候选，${which}。晋升需负责人批准。`;
  const errs = v.passed.map(x => x.holdout.candidate_rad).filter(isNum);
  const med = median(errs), mx = errs.length ? Math.max(...errs) : null;
  const caveat = errs.length >= 3 && med && mx / med >= 1.5
    ? `“比名义模型更准”不等于都足够好：这些候选的${metricInfo('model.holdout_rmse_rad').label}最大 ${fmt.deg(mx)}，是中位数（${fmt.deg(med)}）的 ${trimFixed(mx / med, 1)} 倍。` : '';
  const diag = fitDiag(v, m, caveat ? v.passed : v.cands);
  const srcs = new Map();
  v.params.forEach(r => r.pts.forEach(x => srcs.set(x.src.key, x.src)));
  const items = [{kind: 'ring', label: '名义值'},
    ...[...srcs.values()].sort((a, b) => SRC_ORDER.indexOf(a.key) - SRC_ORDER.indexOf(b.key)).map(s => ({kind: 'dot', color: s.color, label: `校准候选 · ${s.label}`}))];
  const nLog = v.params.filter(r => r.p.scale === 'log').length;
  const cols = v.params.map(r => { const {u} = paramUnit(r.p); return `${paramLabel(r.p)}${u ? `（${u}）` : ''}`; });
  const cell = (r, val) => { const {k} = paramUnit(r.p); return isNum(val) ? fmt.n(val * k, 3) : '—'; };
  const rows = [['名义值', '—', '—', '—', ...v.params.map(r => cell(r, r.p.nominal))],
    ...v.cands.slice().reverse().map(c => [fmt.date(m.batchTime(c, c.created_at)), sourceOf(c, m.exps).label, isNum(c.seed) ? String(c.seed) : '—',
      c.holdout ? `${c.holdout.accept ? '是' : '否'}（${fmt.deg(c.holdout.candidate_rad)}）` : '未检验',
      ...v.params.map(r => cell(r, (c.fitted || {})[r.p.name]))])];
  return section('模型版本', html`
    <div class="panel ev-panel">
      <div class="ev-ver-head"><p class="ev-lead">${lead}</p>${trace(`#dev/versions/${encodeURIComponent(v.twin.template)}`)}</div>
      ${caveat || diag ? html`<p class="note">${caveat}${diag ? html`${caveat ? '其中误差' : metricInfo('model.holdout_rmse_rad').label}最大的 ${diag.k} 个候选，拟合诊断都提示有参数组合无法单独辨识${diag.where ? `，都来自${diag.where}` : ''}。${tip(diag.help, '拟合诊断的说明')}` : ''}</p>` : ''}
      ${v.params.length ? html`<div class="ev-chart">
        <div class="chart-top">${legend(items)}${toggleBtn('versions')}</div>
        <ul class="ev-pr-list" data-plot="params" aria-label="被拟合过的参数在先验范围内的位置">${v.params.map(paramRow)}</ul>
        <div class="ev-table" hidden>${table(['时间', '来源', '种子', BETTER, ...cols], rows, cols.map((_, i) => i + 4))}</div>
      </div>
      <p class="note">每个被拟合过的参数一行，按候选中位数离名义值的远近排序；横条是机械先验允许的范围${nLog ? `（${nLog} 个参数按对数刻度）` : ''}，右侧是名义值与校准候选的数值（目标环境真值保密，未与之比对）。</p>`
    : emptyState('没有拟合参数', '校准候选里没有记录参数值。')}
    </div>`, {id: 'ev-versions', note: `参考模型 ${m.refTpl} 的参数版本：候选来自每次校准，只有负责人晋升后才会成为主版本。`});
}

/** 实验所用的模型检验代码（接口 holdout_code_version）；都是当前登记的版本时标“（当前）”（与科研中心同一写法） */
function expVerText(e, curNo) {
  const vs = expVers(e);
  return vs.length ? `模型检验代码第 ${vs.join('、')} 版${isNum(curNo) && vs.every(v => v === curNo) ? '（当前）' : ''}` : '';
}
/** 同样设计：各组做法、探测预算、研究对象、干预与实验类型都相同（与科研中心同一判定） */
const designSig = e => JSON.stringify([(e.arms || []).map(a => [a.name, a.role, a.description]), e.budget || {}, e.templates || [],
  e.targets || [], e.interventions || [], e.kind || '']);
/** 报告里某指标的逐种子方向：处理组在全部种子上更低为 'decrease'，全部更高为 'increase'，其余为 null */
function sideOf(e, metric) {
  const mt = ((e.result && e.result.metrics) || []).find(x => x && metric && (x.metric === metric || String(x.metric).endsWith('/' + metric)));
  const ps = mt ? (mt.a || []).map((a, i) => [a, (mt.b || [])[i]]).filter(([a, b]) => isNum(a) && isNum(b)) : [];
  if (!ps.length) return null;
  return ps.every(([a, b]) => b < a) ? 'decrease' : ps.every(([a, b]) => b > a) ? 'increase' : null;
}

/** 主张登记：实验前登记的写清时间差。同样设计、实验前没有登记主张（探索性）、且在本次主张登记之前已经完成
    （接口 ended_at）的更早实验：结果与主张同向时本次相当于复现确认，否则只是同一设计的重复（判定与科研中心一致） */
function claimText(e, cond) {
  const pre = (e.claims || []).find(x => x && x.preregistered && toMs(x.registered_at) !== null);
  if (!pre) return '探索性：实验前没有登记主张。';
  const reg = toMs(pre.registered_at), t0 = toMs(e.created_at), lead = t0 === null ? null : (t0 - reg) / 1000;   // 秒
  const prior = cond.exps.filter(x => x !== e && x.$v.state === 'ok' && designSig(x) === designSig(e)
    && !(x.claims || []).some(k => k && k.preregistered) && (toMs(x.ended_at) ?? Infinity) < reg);
  const x = prior[prior.length - 1];                    // cond.exps 按创建时间升序：取最近的一次
  const mark = evidenceMark(pre.evidence_status);      // 依据后来作废了、有了新版本、追不到了：结论不改，跟在后面标出来
  const st = MEMORY_STATUS[pre.status] ? `，主张现为“${MEMORY_STATUS[pre.status]}”${mark ? `（${mark.text}）` : ''}` : '';
  const dir = pre.claim && pre.claim.direction;
  const rep = !x ? '' : dir && sideOf(x, pre.claim.metric) === dir
    ? `；同设计的 ${fmt.date(x.created_at)} 实验在登记前已完成且结果与主张同向，本次相当于复现确认`
    : `；同设计的 ${fmt.date(x.created_at)} 实验在登记前已完成，本次是同一设计的重复`;
  return `实验前登记主张${isNum(lead) ? `（比实验早 ${fmt.span(lead)}登记）` : ''}${st}${rep}。`;
}

function verdictText(e, v) {
  if (v.state === 'running') return '实验运行中，报告尚未生成。';
  if (v.state === 'synthetic') return '报告用到了合成数据，不计入结论。';
  if (v.state !== 'ok') return '报告未生成，没有可比较的数值。';
  const F = unitFmt(v.info), A = armLabel(e, v.armA), B = armLabel(e, v.armB), down = v.sense < 0;
  const fa = F(v.meanA), fb = F(v.meanB);
  if (v.negligible) return `差别可忽略：${fa === fb ? `两组平均都约为 ${fa}` : `${B}平均 ${fb}，${A} ${fa}`}（相差 ${pctText(v.rel)}）。`;
  if (v.improved) return `${B}在 ${v.better}/${v.n} 个种子上${down ? '更低' : '更高'}：${B}平均 ${fb}，${A} ${fa}（${down ? '低' : '高'} ${pctText(v.rel)}）。`;
  return `${B}的${v.info.label}平均反而${down ? '更高' : '更低'}：${B} ${fb}，${A} ${fa}（${v.worse}/${v.n} 个种子${down ? '更高' : '更低'}）。`;
}

/** 同一探测预算下的小结：几次重复 × 几个种子；各次所用代码版本不同时不合并数值 */
function condSummary(c) {
  const vs = c.exps.filter(e => e.$v.state === 'ok');
  if (!vs.length) return '还没有可比较的结果。';
  const n = vs.length, k = vs[0].$v.n, down = vs[0].$v.sense < 0;
  const seedSig = e => JSON.stringify(e.$v.pairs.map(p => p.seed));
  const sameSeeds = vs.every(e => seedSig(e) === seedSig(vs[0])) && vs.every(e => e.$v.n === k);
  const head = n > 1 ? (sameSeeds ? `${n} 次重复 × ${k} 个种子（种子编号相同，每次重复的探测噪声独立采样）` : `${n} 次重复`) : `${k} 个种子`;
  const B = armLabel(vs[0], vs[0].$v.armB);
  let body;
  if (vs.every(e => e.$v.negligible)) body = n > 1 ? '每次两组的差别都可忽略（相差不到 1%）' : '两组的差别可忽略（相差不到 1%）';
  else if (vs.every(e => e.$v.improved && e.$v.better === e.$v.n)) body = `${n > 1 ? '每次都是' : ''}${B}在全部 ${k} 个种子上${down ? '更低' : '更高'}`;
  else if (vs.every(e => e.$v.improved)) body = `${n > 1 ? '每次都是' : ''}${B}平均${down ? '更低' : '更高'}（逐种子 ${vs.map(e => `${e.$v.better}/${e.$v.n}`).join('、')}）`;
  else body = n > 1 ? '各次结论不一致，见下方逐次结果' : '见下方结果';
  const vers = vs.map(e => expVers(e).join('、'));
  const verNote = n > 1 && vers.every(Boolean) && new Set(vers).size > 1 ? `；各次所用的模型检验代码不同（第 ${vers.join(' 版、第 ')} 版），数值不合并` : '';
  return `${head}：${body}${verNote}。`;
}

function groupBlock(g, gi, m) {
  const first = Math.min(...g.exps.map(e => toMs(e.created_at) || Infinity)), last = g.last;
  const seedsN = [...new Set(g.exps.map(e => (e.seeds || []).length))];
  const meta = [`${g.exps.length} 次实验`, g.conds.length > 1 ? `${g.conds.length} 种探测预算` : budgetText(g.conds[0].budget),
    seedsN.length === 1 ? `每次 ${seedsN[0]} 个种子` : '', Number.isFinite(first) ? dateRange(first, last) : ''].filter(Boolean);
  const arms = g.sharedArms || [];
  const v0 = g.exps.map(e => e.$v).find(v => v.state === 'ok');
  const tRows = [];
  g.conds.forEach(c => c.exps.forEach(e => {
    const v = e.$v;
    if (v.state !== 'ok') return;
    const F = unitFmt(v.info), when = [fmt.date(e.created_at), expVerText(e, m.holdNo)].filter(Boolean).join(' · ');
    v.pairs.forEach(p => tRows.push([budgetText(c.budget, true), `第 ${e.$rep} 次（${when}）`, String(p.seed), F(p.a), F(p.b), F(p.b - p.a)]));
  }));
  // 两组做法相同时，上方的分组说明已带颜色标记，图例只补“平均”竖线
  const legendItems = v0 ? [...(g.sharedArms ? [] : [{kind: 'dot', color: armColor(v0.armA), label: armLabel(g.exps[0], v0.armA)},
    {kind: 'dot', color: armColor(v0.armB), label: armLabel(g.exps[0], v0.armB)}]), {kind: 'vline', color: 'var(--ink-2)', label: '每组的平均值'}] : [];
  return html`<article class="panel ev-q" aria-labelledby="evQ${gi}">
    <header class="ev-q-head">
      <h3 id="evQ${gi}">${g.hypothesis ? html`<span class="dim">研究问题：</span>${asQuestion(plainText(g.hypothesis))}` : plainText(g.title)}</h3>
      <p class="ev-q-meta">${meta.join(' · ')}</p>
      ${arms.length ? html`<dl class="ev-arms">${arms.map(a => html`<div><dt><i class="mk" style="--c:${armColor(a.name)}"></i>${armLabel(g.exps[0], a.name)}${ARM_ROLE[a.role] ? `（${ARM_ROLE[a.role]}）` : ''}</dt><dd>${plainText(a.description) || '—'}</dd></div>`)}</dl>` : ''}
    </header>
    ${v0 ? html`<div class="ev-chart">
      <div class="chart-top">${legend(legendItems)}<span class="ev-axis-note">${v0.info.label}，逐种子</span>${toggleBtn('exp:' + g.key)}</div>
      <div class="ev-conds" data-plot="exp">${g.conds.map(c => html`<section class="ev-cond">
        <h4>${budgetText(c.budget)}</h4>
        <p class="ev-cond-sum">${condSummary(c)}</p>
        ${c.exps.map(e => { const v = e.$v, ver = expVerText(e, m.holdNo); return html`<div class="ev-exp">
          <div class="ev-exp-head"><b>第 ${e.$rep} 次</b><span class="dim">${fmt.date(e.created_at)} · ${PRINCIPAL(e.created_by)}${ver ? ` · ${ver}` : ''}</span>${trace(`#dev/experiments/${encodeURIComponent(e.experiment_id)}`)}</div>
          <p class="ev-claim">${claimText(e, c)}</p>
          ${g.sharedArms ? '' : html`<p class="note">${(e.arms || []).map(a => `${armLabel(e, a.name)}：${plainText(a.description) || '—'}`).join('；')}</p>`}
          ${v.state === 'ok' ? html`<div class="ev-exp-plot" data-exp="${e.experiment_id}"></div>` : ''}
          <p class="ev-exp-verdict">${verdictText(e, v)}</p>
          ${v.state === 'ok' ? html`<div class="ev-exp-meta">${evidence(v.evidence)}${staleMarks(e).map(markChip)}<span>有效配对 ${fmt.frac(v.validPairs, v.nPairs)}</span></div>`
            : html`<div class="ev-exp-meta">${chip(v.state === 'running' ? 'live' : 'off', v.state === 'running' ? '运行中' : '无报告')}</div>`}
        </div>`; })}
      </section>`)}</div>
      <div class="ev-table" hidden>${table(['探测预算', '实验', '种子', armLabel(g.exps[0], v0.armA), armLabel(g.exps[0], v0.armB), '差值'], tRows, [3, 4, 5])}</div>
    </div>` : emptyState('还没有可比较的结果', '这一研究问题下的实验还没有生成报告。', 'wait')}
  </article>`;
}

function experimentSection(m) {
  const groups = m.groups;
  const note = '每组对照只改变一个因素，其余条件不变；同一研究问题的实验放在一起，按探测预算分列。';
  const synth = m.synth.exp ? html`<p class="note ev-more">另有 ${m.synth.exp} 个对照实验用到了合成数据，不计入本页，<a class="textlink" href="#dev/experiments">见开发者工具</a>。</p>` : '';
  if (!groups.length) return section('对照实验', html`<div class="panel">${emptyState('尚无对照实验', '平台或科研智能体提交对照实验并生成报告后，这里按研究问题分组显示。')}</div>${synth}`, {id: 'ev-experiments', note});
  return section('对照实验', html`${groups.map((g, gi) => groupBlock(g, gi, m))}${synth}<p class="note ev-more">研究结论与下一步见<a class="textlink" href="#research">科研中心</a>。</p>`,
    {id: 'ev-experiments', note});
}

function pendingSection(m) {
  return section('尚未评测', html`<ul class="panel ev-todo-list">${m.pending.map(it => html`<li class="ev-todo">
      <div class="ev-todo-name"><b>${it.title}</b><small>${it.sub}</small></div>
      <div class="ev-todo-state">${it.chip}</div>
      <p class="ev-todo-why">${it.why}${it.more ? tip(it.more, `${it.title}的补充说明`) : ''}</p>
    </li>`)}</ul>
    ${m.d.errors.length ? html`<p class="note ev-more">${icon('alert')} 读取${m.d.errors.join('、')}失败，相关原因可能不完整。</p>` : ''}`,
  {id: 'ev-pending', note: '以下原因根据任务划分、测试环境登记、评测记录和待确认事项自动生成。'});
}

/* ---------------------------------------------------------------- 图表挂载 */
function mountControl(root, m) {
  const c = m.control;
  if (!c.shown.length) return;
  const host = k => root.querySelector(`[data-chart="${k}"]`);
  const draft = draftWord(m.T0);
  // 只有相邻两轮用同一版评测代码时才连线：版本切换处用 series[].breaks 抬笔；全都不同时只画点。
  // 某轮缺这一角色的评测时，与上一个点之间只要经过任何一次版本切换（含缺评测的那一轮两侧）也抬笔
  const connect = connectRounds(c);
  const mk = (role, val, lab) => {
    const x = [], values = [], labels = [], breaks = [];
    let cut = false;
    c.shown.forEach((r, k) => {
      if (k && !sameCode(c.shown[k - 1], r)) cut = true;
      const rec = r[role];
      if (!rec) return;
      const v = val(rec);
      if (cut && x.length) breaks.push(x.length);
      cut = false;
      x.push(r.i); values.push(isNum(v) ? v : null); labels.push(isNum(v) ? lab(rec) : null);
    });
    return {key: role, label: ROLE[role], color: COLOR[role], muted: role === 'before', points: true, ...(connect ? {breaks} : {connect: false}), x, values, labels};
  };
  const series = (val, lab) => [mk('before', val, lab), mk('after', val, lab)];
  // 版本切换标在两轮之间（不压在点上）
  const markers = c.switches.map(s => ({x: s.b.i - 0.5, label: isNum(s.b.ver) ? `第 ${s.b.ver} 版起` : '代码更新'}));
  const byI = new Map(c.shown.map(r => [r.i, r]));
  const tipX = i => { const r = byI.get(i); return r ? `第 ${r.i + 1} 轮 · ${roundTime(r)} · ${verText(c, r)}` : `第 ${i + 1} 轮`; };
  const extra = withFails => xv => {
    const r = byI.get(xv);
    if (!r || !withFails) return '';
    const lines = ['before', 'after'].map(role => { const t = failText(r[role]); return t ? `${ROLE[role]}未通过：${t}` : ''; }).filter(Boolean);
    return String(html`${lines.map(l => html`<div class="ev-tip-line">${l}</div>`)}`);
  };
  const base = {xKind: 'seq', xFormat: i => `第 ${i + 1} 轮`, tipX, legend: false, endLabels: false, height: 200, markers, xTitle: '轮次'};
  const labDeg = rec => `${degSd(rec)}${nText(rec, 'rmse_rad')}`;
  const labMs = rec => `${msSd(rec)}${nText(rec, 'lag_ms')}`;
  const labPass = rec => `${pctText(rec.success_rate)}（通过 ${fmt.frac(rec.n_success, rec.n_valid)}）`;
  charts.push(lineChart(host('rmse'), {...base, caption: `各轮跟踪误差（校准前、校准后），单回合阈值 ${c.rmseTh ? fmt.deg(c.rmseTh.value, 1) + draft : '未登记'}`,
    yZero: true, yFormat: degTick, series: series(r => (isNum(r.mean_rmse_rad) ? r.mean_rmse_rad * RAD2DEG : null), labDeg), tipExtra: extra(false),
    thresholds: c.rmseTh ? [{y: c.rmseTh.value * RAD2DEG, label: '阈值', above: true}] : []}));
  charts.push(lineChart(host('lag'), {...base, caption: `各轮平均响应滞后（校准前、校准后），单回合阈值 ${c.lagTh ? fmt.n(c.lagTh.value) + ' ms' + draft : '未登记'}`,
    yZero: true, yFormat: msTick, series: series(r => (isNum(r.mean_lag_ms) ? r.mean_lag_ms : null), labMs), tipExtra: extra(false),
    thresholds: c.lagTh ? [{y: c.lagTh.value, label: '阈值', above: true}] : []}));
  charts.push(lineChart(host('pass'), {...base, caption: '各轮任务通过率（校准前、校准后）', yZero: true, yDomain: [0, 100], yFormat: pctTick,
    series: series(r => (isNum(r.success_rate) ? r.success_rate * 100 : null), labPass), tipExtra: extra(true)}));
}

function mountModel(root, m) {
  const md = m.model, host = root.querySelector('[data-plot="model"]');
  if (!md.recs.length || !host) return;
  // 每批（一次对照实验或一次单独运行）按来源各占一行：对照组在前，两组的点不会互相遮住
  const roleOrder = (b, key) => { const a = ((b.exp && b.exp.arms) || []).find(x => x.name === key); return a ? (a.role === 'control' ? 0 : a.role === 'treatment' ? 1 : 2) : 3; };
  const rows = [];
  md.batches.slice(-MODEL_BATCHES).forEach(b => {
    const groups = new Map();
    b.recs.forEach(r => { const s = sourceOf(r, m.exps); if (!groups.has(s.key)) groups.set(s.key, {s, arm: r.arm, recs: []}); groups.get(s.key).recs.push(r); });
    [...groups.values()].sort((x, y) => roleOrder(b, x.arm) - roleOrder(b, y.arm)).forEach(g => {
      const bases = [...new Set(g.recs.map(r => r.base_rad).filter(isNum).map(v => fmt.deg(v, 3)))]
        .map(s => g.recs.find(r => isNum(r.base_rad) && fmt.deg(r.base_rad, 3) === s).base_rad);
      rows.push({label: g.s.label, sub: `${fmt.date(b.t)}${b.exp ? ` · ${budgetText(b.exp.budget, true)}` : ''}`,
        points: g.recs.map(r => ({v: r.candidate_rad * RAD2DEG, color: g.s.color,
          tip: `${g.s.label}${isNum(r.seed) ? ` · 种子 ${r.seed}` : ''} · ${fmt.date(b.t)}：${fmt.deg(r.candidate_rad)}（校准前模型 ${fmt.deg(r.base_rad)}`
            + `${isNum(r.probes) ? `；${r.probes} 段留出探测` : ''}${isNum(r.code_version) ? `；模型检验代码第 ${r.code_version} 版` : ''}）`})),
        refs: bases.map(v => ({v: v * RAD2DEG, label: `校准前模型 ${fmt.deg(v)}`}))});
    });
  });
  // 候选集中在 0.2° 附近、名义值约大一个数量级：对数横轴让候选之间的差异看得见
  const vals = md.recs.flatMap(r => [r.candidate_rad, isNum(r.base_rad) ? r.base_rad : null]).filter(x => isNum(x) && x > 0).map(x => x * RAD2DEG);
  const lo = Math.min(...vals), hi = Math.max(...vals);
  charts.push(dotPlot(host, {rows, scale: 'log', domain: [lo / 1.25, hi * 1.1], xFormat: degTick, xTitle: `${metricInfo('model.holdout_rmse_rad').label}（°，对数刻度）`,
    rowHeight: 34, caption: '各批校准候选的模型预测误差（留出探测）与校准前模型对比', table: false}));
}

function mountExperiments(root, m) {
  m.groups.forEach(g => {
    const ok = g.exps.filter(e => e.$v.state === 'ok');
    if (!ok.length) return;
    const disp = unitDisp(ok[0].$v.info), tick = unitTick(ok[0].$v.info);
    const hi = Math.max(...ok.flatMap(e => e.$v.pairs.flatMap(p => [disp(p.a), disp(p.b)])));
    ok.forEach(e => {
      const host = [...root.querySelectorAll('[data-exp]')].find(x => x.dataset.exp === e.experiment_id);
      if (!host) return;
      const v = e.$v, F = unitFmt(v.info);
      const row = (arm, key) => ({label: armLabel(e, arm), sub: armRole(e, arm),
        points: v.pairs.map(p => ({v: disp(p[key]), color: armColor(arm), tip: `${armLabel(e, arm)} · 种子 ${p.seed}：${F(p[key])}`})),
        refs: [{v: disp(key === 'a' ? v.meanA : v.meanB), label: `平均 ${F(key === 'a' ? v.meanA : v.meanB)}`}]});
      charts.push(dotPlot(host, {rows: [row(v.armA, 'a'), row(v.armB, 'b')], domain: [0, hi * 1.08], xFormat: tick, rowHeight: 34,
        caption: `${v.info.label}逐种子对比`, table: false}));
    });
  });
}

function setToggle(b, on) {
  const box = b.closest('.ev-chart');
  b.setAttribute('aria-pressed', String(on));
  box.querySelector('[data-plot]').hidden = on;
  box.querySelector('.ev-table').hidden = !on;
  setHTML(b, html`${icon(on ? 'chart' : 'table')}<span>${on ? '图表' : '数据表'}</span>`);
}
function bindToggles(page) {
  page.addEventListener('click', e => {
    const b = e.target.closest('[data-ev-toggle]');
    if (b) setToggle(b, b.getAttribute('aria-pressed') !== 'true');
  });
}

/** 子路由（#evolution/model 等）：滚到对应区块，并把焦点移到区块标题 */
function scrollToPart(parts) {
  const p = (parts || [])[0];
  if (!SECTIONS.includes(p)) return;
  const el = document.getElementById('ev-' + p);
  if (!el) return;
  el.scrollIntoView({block: 'start'});
  const h = el.querySelector('.sec-head h2');
  if (h) h.focus({preventScroll: true});
}

function destroyCharts() { charts.forEach(c => { try { c.destroy(); } catch { /* 已销毁 */ } }); charts = []; }

/* ---------------------------------------------------------------- 实时刷新时保留阅读状态 */
/** 记下数据表 / 图表切换、滚动位置与键盘焦点，重绘后按 data-* 找回 */
function snapshot(page) {
  const a = document.activeElement;
  let focus = null;
  if (a && a !== document.body && page.contains(a)) {
    const host = a.closest('[data-chart]');
    if (a.dataset.evToggle) focus = {sel: `[data-ev-toggle="${CSS.escape(a.dataset.evToggle)}"]`};
    else if (host) focus = {sel: `[data-chart="${CSS.escape(host.dataset.chart)}"] ${a.classList.contains('chart-toggle') ? '.chart-toggle' : '.hit'}`};
    else if (a.matches('a[href]')) focus = {sel: `a[href="${CSS.escape(a.getAttribute('href'))}"]`};
    else if (a.matches('.sec-head h2') && a.closest('section[id]')) focus = {sel: `#${CSS.escape(a.closest('section[id]').id)} .sec-head h2`};
    else focus = {idx: [...page.querySelectorAll(FOCUSABLE)].indexOf(a)};
  }
  return {y: window.scrollY, focus,
    toggles: [...page.querySelectorAll('[data-ev-toggle][aria-pressed="true"]')].map(b => b.dataset.evToggle),
    chartTables: [...page.querySelectorAll('[data-chart]')].filter(h => { const b = h.querySelector('.chart-toggle'); return !!b && b.getAttribute('aria-pressed') === 'true'; })
      .map(h => h.dataset.chart)};
}
function restore(page, k) {
  k.toggles.forEach(key => { const b = page.querySelector(`[data-ev-toggle="${CSS.escape(key)}"]`); if (b) setToggle(b, true); });
  k.chartTables.forEach(key => { const b = page.querySelector(`[data-chart="${CSS.escape(key)}"] .chart-toggle`); if (b && b.getAttribute('aria-pressed') !== 'true') b.click(); });
  window.scrollTo(0, k.y);
  if (!k.focus) return;
  const el = k.focus.sel ? page.querySelector(k.focus.sel) : k.focus.idx >= 0 ? [...page.querySelectorAll(FOCUSABLE)][k.focus.idx] : null;
  if (el && el.focus) el.focus({preventScroll: true});
}

/* ---------------------------------------------------------------- 页面 */
function paint(root, d, keep) {
  lastSig = sigOf(d);            // 先算签名：derive 会在实验记录上挂派生字段（$v 等）
  const m = derive(d);
  destroyCharts();
  setHTML(root, html`<div class="ev-page">
    ${pageHead('性能演进', '每次改动之后关键指标怎么变：控制器在目标环境（参数保密的仿真，代替尚未到位的真机，不是真机）上的表现、模型预测误差（留出探测）、模型版本与对照实验，以及还没有评测的方面。',
      m.asOf ? html`<span class="ev-asof">数据截至 ${fmt.date(m.asOf)}</span>` : '')}
    ${scopeBar(m)}
    ${controlSection(m)}
    ${modelSection(m)}
    ${versionSection(m)}
    ${experimentSection(m)}
    ${pendingSection(m)}
  </div>`);
  const page = root.querySelector('.ev-page');
  // 区块标题可接收焦点（页内跳转后把焦点移到标题）
  page.querySelectorAll('.sec > .sec-head > h2').forEach(h => h.setAttribute('tabindex', '-1'));
  mountControl(page, m);
  mountModel(page, m);
  mountExperiments(page, m);
  bindToggles(page);
  if (keep) restore(page, keep);
}

async function render(root, parts) {
  const my = ++token;
  alive = true;
  const d = await load();
  if (my !== token || !alive) return;
  paint(root, d, null);
  scrollToPart(parts);
}

/** 收到运行结束事件后重新取数：数据签名没变就不重绘；变了才重绘，并保留数据表切换、滚动位置与焦点 */
async function refresh() {
  if (!alive) return;
  const my = token;
  let d;
  try { d = await load(); } catch { return; }              // 取数失败：保留当前画面，等下一次事件
  if (my !== token || !alive || sigOf(d) === lastSig) return;
  const root = document.getElementById('main'), page = root && root.querySelector('.ev-page');
  if (!page) return;
  paint(root, d, snapshot(page));
}

export default {
  render,
  update(parts) { scrollToPart(parts); },
  onEvents(evs) {
    if (!evs.some(e => e.type === 'run.finished')) return;
    clearTimeout(timer);
    timer = setTimeout(() => { refresh().catch(e => console.error(e)); }, 1500);
  },
  destroy() { alive = false; token++; clearTimeout(timer); destroyCharts(); lastSig = ''; },
};
