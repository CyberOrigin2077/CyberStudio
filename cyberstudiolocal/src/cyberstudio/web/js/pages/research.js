/* 科研中心：科研智能体在研究什么、做了哪些对照、得出什么结论。
   每条研究线：研究问题 → 研究对象 → 当前结论（适用范围、依据、实验前登记的主张、代码版本、对 B 线的影响）→ 对照一览 →
   结论演变（研究记录与状态变化，末尾是下一步）→ 对照实验（逐种子点图）。另列会话、科研额度、隔离检查、候选算法与研究步骤。
   数据：只读 GET /api/research（实验摘要自带研究对象、配对种子、合成血缘、主张登记、完成时间 ended_at 与所用的模型检验代码版本
   holdout_code_version；顶层 holdout_code.current 是当前登记的模型检验代码版本，b_latest_fit 是 B 线最新一轮校准的探测次数、
   模型模板与目标环境，没有时不显示相应说明）。
   规则：结论句、配对数、平均值与变化都由报告的逐种子数值现算；没有记录就如实写“未登记 / 尚无”，不补任何数值。
   智能体写的文字（研究问题、记录标题与说明）由 core 的 plainText 只替换术语与内部编号，不改句意；原文放进说明气泡。 */
import {$, $$, api, ARM_NAME, ARM_ROLE, asQuestion, chip, emptyState, evidence, evidenceMark, fmt, fmtMetric, html, icon, markChip, MEMORY_KIND, MEMORY_STATUS, meter, metricInfo,
  pageHead, PIPELINE_NAME, PIPELINE_SHORT, plainText, PRINCIPAL, protocol, RAD2DEG, reducedMotion, section, setHTML, staleMarks, subject,
  targetName, tip, trace} from '../core.js';
import {dotPlot} from '../charts.js';

const LEDE = '科研智能体在研究什么、做了哪些对照实验、得出了什么结论。';
const LEDE_TIP = '科研智能体是在隔离工作区（research/ 目录）中独立运行的 AI 研究会话（Claude Code）。它只能通过服务端接口提交实验、登记假设与结论；门槛与权限由服务端强制执行，本面板只读。';
const TARGET_NOTE = '参数保密的仿真，代替尚未到位的真机，不是真机';
/* 逐种子点图：对照组灰色空心圆、处理组蓝色实心点（形状 + 颜色双重编码；亮绿只留给“好 / 当前”） */
const COL = {control: '#8a9799', treatment: '#3987e5'};
const MEM_CHIP = {supported: 'ok', refuted: 'bad', inconclusive: 'warn', hypothesis: 'warn', observed: 'info', open: 'plan', superseded: 'off'};
/** 实验组的人话名（探测策略键 → 叫法，与性能演进页一致）；未收录的只写“对照组 / 处理组” */
const ARM = ARM_NAME, ROLE = ARM_ROLE;     // 对照实验组名（core 统一）
const DIR = {decrease: '低于', increase: '高于'};
const BUDGET = {hidden_probes: ['探测预算', '次'], hidden_episodes: ['评测回合预算', '个'], source_probes: ['开发仿真探测预算', '次']};
const QUOTA = {hidden_probes: ['探测', '次探测'], hidden_episodes: ['评测回合', '个评测回合']};
/** 候选算法所处的步骤（与研发管线页的步骤名一致） */
const STAGE = {fit: '校准模型参数', probe_design: '设计探测动作', probe: '执行探测', validate: '模型检验（留出探测）', diagnose: '对比响应',
  train: '整定控制器', reference: '生成参考动作', reference_check: '参考动作可行性检查', interaction: '接触阶段切分', evaluate: '多种子评测',
  execute: '仿真执行'};
const PHASE = {running: ['live', '运行中'], incomplete: ['warn', '报告未生成'], rejected: ['bad', '被拒绝']};
const STEPS = [
  ['实验前登记假设与主张', '写下要验证的假设，并在实验开始前声明主张：哪个指标应该降低或升高。主张登记后不能修改。'],
  ['提交对照实验', '对照组与处理组只差一个声明的变量，任务、评分、机器人、硬件与预算保持不变，用多个种子重复。'],
  ['有效对照支持后更新结论', '全部有效配对都与主张同向，才能标为“经对照支持”；全部相反标为“被对照否定”；其余只能标“无定论”。'],
];
/** 模型检验代码版本的说明（版本号由接口给出：实验的 holdout_code_version、顶层 holdout_code.current） */
const CODE_TIP = '模型检验代码是“模型检验（留出探测）”这一步所用的代码，用从未参与拟合的探测动作检验校准后的模型；版本按它的公开检验报告首次出现的先后编号，与性能演进页相同。不同版本代码得到的结果不是同一设置下的自然波动，不直接比较。';
/** 两组平均的相对差小于 1% 视为差别可忽略 */
const TINY = 0.01;
/* 文本里的记录编号与目标路径 → 人话引用（主视图不出现编号） */
const REF = /\b(?:mem|exp|run|cmp)-\d{8}-\d{6}-[0-9a-f]{6}\b|\ba-[0-9a-f]{16}\b|\b(?:source|hidden|audit|mock|real)\/[A-Za-z0-9._-]+/g;

const S = {seq: 0, root: null, parts: [], data: null, sig: '', plots: [], plotCfg: new Map(), timer: 0, bound: null,
  explained: false};

/* ---------------------------------------------------------------- 小工具 */
const isNum = fmt.isNum;
const ts = v => { const t = Date.parse(v || ''); return Number.isFinite(t) ? t : null; };
const byCreated = (a, b) => (ts(a.created_at) ?? 0) - (ts(b.created_at) ?? 0);
const avg = xs => (xs.length ? xs.reduce((s, x) => s + x, 0) / xs.length : null);
const cjk = ch => /[　-〿㐀-鿿＀-￯]/.test(ch || '');
const kindText = k => MEMORY_KIND[k] || '记录';
const memChip = s => chip(MEM_CHIP[s] || 'neutral', MEMORY_STATUS[s] || '状态未登记');
const subjClass = tpl => (String(tpl || '').startsWith('fixture') ? 'synthetic' : 'reference');
const metricMatch = (k, m) => !!k && !!m && (k === m || String(k).endsWith('/' + m));
const threadHref = (key, anchor) => '#research/' + encodeURIComponent(key) + (anchor ? '/' + encodeURIComponent(anchor) : '');
const devExp = id => `#dev/experiments/${encodeURIComponent(id)}`;
/** 相对差的绝对值：≥ 10% 取整，< 10% 一位小数，不到 0.05% 写“不到 0.1%” */
function pctAbs(x) {
  if (!isNum(x)) return '—';
  const a = Math.abs(x) * 100;
  if (a < 0.05) return '不到 0.1%';
  return a >= 9.95 ? `${Math.round(a)}%` : `${a.toFixed(1)}%`;
}
/** 表格里的带符号相对差 */
function pctSigned(x) {
  if (!isNum(x)) return '—';
  const a = Math.abs(x) * 100;
  if (a < 0.05) return '<0.1%';
  return `${x < 0 ? '−' : '+'}${a >= 9.95 ? Math.round(a) : a.toFixed(1)}%`;
}
function dateSec(v) {
  const t = ts(v);
  if (t === null) return '—';
  const d = new Date(t);
  return `${d.getMonth() + 1}月${d.getDate()}日 ${fmt.time(v)}`;
}
function timeSpan(a, b) {
  const ta = ts(a), tb = ts(b) ?? ta;
  if (ta === null) return '—';
  const da = new Date(ta), db = new Date(tb);
  const hm = d => `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  if (da.toDateString() === db.toDateString()) return `${da.getMonth() + 1}月${da.getDate()}日 ${hm(da)}–${hm(db)}`;
  return `${fmt.date(a)} – ${fmt.date(b)}`;
}
function budgetText(b) {
  const parts = Object.entries(b || {}).filter(([k, v]) => BUDGET[k] && isNum(v)).map(([k, v]) => `${BUDGET[k][0]} ${fmt.n(v)} ${BUDGET[k][1]}`);
  return parts.length ? parts.join('，') : '未设探测预算';
}
function budgetRank(b) {
  const v = Object.entries(b || {}).find(([k, x]) => BUDGET[k] && isNum(x));
  return v ? v[1] : Infinity;
}
function threadName(th) {
  if (th.key === '_unthreaded') return '未归入研究线的研究记录';
  if (/^exp-\d/.test(th.key)) return plainText(((th.experiments || [])[0] || {}).title) || '未编号的研究线';
  return `研究线 ${th.key}`;
}

/** 指标的显示尺度（点图横轴）：角度 → 度，比例 → %，滞后 → ms */
function scaleOf(metric) {
  const u = metricInfo(metric).unit;
  if (u === 'deg') return {f: v => v * RAD2DEG, tick: v => `${fmt.n(v)}°`};
  if (u === 'ratio') return {f: v => v * 100, tick: v => `${fmt.n(v)}%`};
  if (u === 'ms') return {f: v => v, tick: v => `${fmt.n(v)} ms`};
  return {f: v => v, tick: v => fmt.n(v)};
}

/* ---------------------------------------------------------------- 由报告逐种子数值计算对照结果 */
/** 报告数组下标 → 种子标签与有效性（实验摘要的 pairs 按种子顺序，缺运行的配对不进数值数组） */
function pairLabels(e, n) {
  const all = e.result && Array.isArray(e.result.pairs) ? e.result.pairs : null;
  const pairs = all ? all.filter(p => p && p.status !== 'missing') : null;
  if (pairs && pairs.length === n && pairs.every(p => isNum(p.seed))) {
    return pairs.map(p => ({label: `种子 ${p.seed}`, valid: typeof p.valid === 'boolean' ? p.valid : null}));
  }
  const seeds = e.seeds || [];
  if (seeds.length === n) return seeds.map(s => ({label: `种子 ${s}`, valid: null}));
  return Array.from({length: n}, (_, i) => ({label: `配对 ${i + 1}`, valid: null}));
}
function compareMetric(e, m) {
  if (!m) return {missing: true};
  const a = Array.isArray(m.a) ? m.a : [], b = Array.isArray(m.b) ? m.b : [];
  const len = Math.max(a.length, b.length);
  const labels = pairLabels(e, len);
  const idx = [];
  let dropped = 0;
  for (let i = 0; i < len; i++) {
    if (!isNum(a[i]) || !isNum(b[i])) continue;
    if (labels[i].valid === false) { dropped++; continue; }
    idx.push(i);
  }
  const lower = idx.filter(i => b[i] < a[i]).length, higher = idx.filter(i => b[i] > a[i]).length;
  const meanA = avg(idx.map(i => a[i])), meanB = avg(idx.map(i => b[i]));
  return {m, a, b, idx, labels, n: idx.length, lower, higher, same: idx.length - lower - higher, meanA, meanB, dropped,
    lineage: !!m.fixture_lineage, change: fmt.change(meanA, meanB), sense: isNum(m.sense) ? m.sense : metricInfo(m.metric).sense,
    unit: labels[0] && labels[0].label.startsWith('种子') ? '种子' : '配对'};
}
function compare(e, metric) {
  const r = e && e.result;
  if (!r || !metric) return null;
  return compareMetric(e, (r.metrics || []).find(x => metricMatch(x.metric, metric)));
}
const verdictKind = c => (!c || !c.n ? 'none' : c.lower === c.n ? 'lower' : c.higher === c.n ? 'higher' : c.same === c.n ? 'same' : 'mixed');
const tiny = c => !isNum(c.change) || Math.abs(c.change) < TINY;
/** 可进入结论与一览：仿真、真人数据、真机的证据，且上游不含合成数据 */
const usable = c => !!(c && c.n && c.m && c.m.evidence && !c.lineage
  && String(c.m.evidence).split('+').every(k => k === 'sim' || k === 'human' || k === 'real'));

/* ---------------------------------------------------------------- 实验组 */
function armSig(e) { return JSON.stringify(((e && e.arms) || []).map(a => [a.name, a.role, a.description])); }
function designSig(e) { return JSON.stringify([armSig(e), e.budget || {}, e.templates || [], e.targets || [], e.interventions || [], e.kind || '']); }
/** 两组的叫法：t / c 用于句子，tFull / cFull 带组别，用于图例与表头 */
function armNames(e) {
  const r = (e && e.result) || {}, arms = (e && e.arms) || [];
  const find = role => arms.find(a => a.role === role) || arms.find(a => !a.role && a.name === (role === 'control' ? r.vs : r.arm)) || null;
  const c = find('control'), t = find('treatment');
  const cn = c && ARM[c.name], tn = t && ARM[t.name];
  if (!cn || !tn || cn === tn) return {c: '对照组', t: '处理组', cFull: '对照组', tFull: '处理组'};
  return {c: cn, t: tn, cFull: `${cn}（对照组）`, tFull: `${tn}（处理组）`};
}
function armsOf(e) {
  const r = e.result || {};
  const roleOf = a => a.role || (a.name === r.vs ? 'control' : a.name === r.arm ? 'treatment' : '');
  const order = {control: 0, treatment: 1};
  return (e.arms || []).map(a => {
    const role = roleOf(a);
    return {role, name: ARM[a.name] || '', roleText: ROLE[role] || '其他组', desc: plainText(a.description) || '未写说明'};
  }).sort((x, y) => (order[x.role] ?? 2) - (order[y.role] ?? 2));
}
function armsBlock(arms, lead = '') {
  if (!arms.length) return '';
  return html`<div class="rs-arms ${lead ? 'rs-arms-shared' : ''}">${lead ? html`<p class="rs-arms-lead">${lead}</p>` : ''}
    <dl>${arms.map(a => html`<div><dt>${a.name ? `${a.name}（${a.roleText}）` : a.roleText}</dt><dd>${a.desc}</dd></div>`)}</dl></div>`;
}

/* ---------------------------------------------------------------- 结论句 */
function verdictText(c, names, label) {
  if (!c) return '没有可比较的指标';
  if (c.missing) return `报告里没有“${label}”的数值`;
  if (!c.n) return '报告里没有可配对的数值';
  const N = c.n, w = c.unit, k = verdictKind(c);
  if (k === 'lower') return `${names.t}的${label}在全部 ${N} 个${w}上都低于${names.c}`;
  if (k === 'higher') return `${names.t}的${label}在全部 ${N} 个${w}上都高于${names.c}`;
  if (k === 'same') return `${names.t}的${label}在全部 ${N} 个${w}上与${names.c}相同`;
  return `结果方向不一致：${names.t}的${label}在 ` + [c.lower && `${c.lower}/${N} 个${w}上更低`, c.higher && `${c.higher}/${N} 个${w}上更高`,
    c.same && `${c.same}/${N} 个${w}上相同`].filter(Boolean).join('、');
}
/** 两组平均：相差不到 1% 写“两组平均都约为 x，相差 y”；否则“A 平均 x、B y，低 z”（不用箭头，箭头只表示前 → 后） */
function meansText(c, names) {
  if (!c || !c.n || !isNum(c.meanA) || !isNum(c.meanB)) return '';
  const m = c.m.metric, ratio = metricInfo(m).unit === 'ratio';
  const fa = fmtMetric(m, c.meanA), fb = fmtMetric(m, c.meanB);
  if (tiny(c)) return ratio || !isNum(c.change) ? html`两组平均都约为 ${fb}` : html`两组平均都约为 ${fb}，相差 ${pctAbs(c.change)}`;
  if (ratio) return html`${names.t}平均 ${fb}、${names.c} ${fa}`;
  // 方向不一致时平均差不着“好 / 坏”色，避免把没有一致差别的结果读成改进
  const good = verdictKind(c) === 'mixed' || !c.sense ? null : c.sense * c.change > 0;
  return html`${names.t}平均 ${fb}、${names.c} ${fa}，<span class="delta ${good === null ? '' : good ? 'delta-good' : 'delta-bad'}">${c.change < 0 ? '低' : '高'} ${pctAbs(c.change)}</span>`;
}
function verdictLine(c, names, label) {
  const v = verdictText(c, names, label);
  if (!c || !c.n) return `${v}。`;
  const mt = meansText(c, names), k = verdictKind(c);
  const tail = tiny(c) ? (k === 'mixed' || k === 'same' ? '，差别可忽略' : '，但差别很小') : '';
  return html`${v}${mt ? html`（${mt}）` : ''}${tail}。`;
}
/** 次要指标按“更好 / 更差”表述（按指标方向），避免“降幅……更低”这类双重方向 */
function betterText(c, names) {
  const N = c.n, w = c.unit;
  if (!c.sense) {
    if (c.lower === N) return `${names.t}在全部 ${N} 个${w}上都更低`;
    if (c.higher === N) return `${names.t}在全部 ${N} 个${w}上都更高`;
    return `${names.t}在 ` + [c.lower && `${c.lower}/${N} 个${w}上更低`, c.higher && `${c.higher}/${N} 个${w}上更高`, c.same && `${c.same}/${N} 个${w}上相同`].filter(Boolean).join('、');
  }
  const better = c.sense > 0 ? c.higher : c.lower, worse = c.sense > 0 ? c.lower : c.higher;
  if (better === N) return `${names.t}在全部 ${N} 个${w}上都更好`;
  if (worse === N) return `${names.t}在全部 ${N} 个${w}上都更差`;
  if (c.same === N) return `两组在全部 ${N} 个${w}上相同`;
  return `${names.t}在 ` + [better && `${better}/${N} 个${w}上更好`, worse && `${worse}/${N} 个${w}上更差`, c.same && `${c.same}/${N} 个${w}上相同`].filter(Boolean).join('、');
}
function otherLine(e, m, names) {
  const c = compareMetric(e, m);
  const label = metricInfo(m.metric).label;
  if (!c.n) return html`<span>另一项指标“${label}”：没有可配对的数值。</span>`;
  const fa = fmtMetric(m.metric, c.meanA), fb = fmtMetric(m.metric, c.meanB);
  if (tiny(c)) return html`<span>另一项指标“${label}”：两组平均都约为 ${fb}，差别可忽略（${betterText(c, names)}）。</span>`;
  return html`<span>另一项指标“${label}”：${names.t}平均 ${fb}、${names.c} ${fa}；${betterText(c, names)}。</span>`;
}

/* ---------------------------------------------------------------- 研究线上下文 */
function cited(m) {
  const ids = new Set(m.experiments || []);
  (m.evidence || []).forEach(ev => { if (ev && ev.experiment_id) ids.add(ev.experiment_id); });
  return [...ids];
}
function lastEvidence(m) {
  const evs = (m.evidence || []).filter(ev => ev && (ev.experiment_id || ev.comparison_id));
  return evs[evs.length - 1] || null;
}
function threadMetric(exps, mem) {
  const claims = mem.map(m => m.claim).filter(c => c && c.metric);
  if (claims.length) return claims[claims.length - 1].metric;
  for (const e of exps) for (const m of (e.result && e.result.metrics) || []) if (m.sense) return m.metric;
  const any = exps.find(e => e.result && (e.result.metrics || []).length);
  return any ? any.result.metrics[0].metric : null;
}
function threadCtx(th, i) {
  const exps = (th.experiments || []).slice().sort(byCreated);
  const mem = (th.memory || []).slice().sort(byCreated);
  const ctx = {key: th.key, idx: i, th, exps, mem, expIndex: new Map(exps.map(e => [e.experiment_id, e])),
    memIndex: new Map(mem.map(m => [m.item_id, m])), metric: threadMetric(exps, mem), cmp: new Map()};
  exps.forEach(e => ctx.cmp.set(e.experiment_id, compare(e, ctx.metric)));
  ctx.sharedArms = exps.length > 0 && new Set(exps.map(armSig)).size === 1;
  ctx.names = armNames(ctx.sharedArms ? exps[0] : null);
  // 主指标在本线内的共同横轴（含 0，便于比较各实验的量级）
  const sc = scaleOf(ctx.metric);
  const vals = [];
  ctx.cmp.forEach(c => { if (c && c.n) c.idx.forEach(j => vals.push(sc.f(c.a[j]), sc.f(c.b[j]))); });
  ctx.domain = vals.length ? [Math.min(0, ...vals), Math.max(...vals)] : null;
  ctx.scopeVaries = new Set(exps.map(e => JSON.stringify([e.templates || [], e.targets || []]))).size > 1;
  return ctx;
}
/** 按探测预算分组（只含可进入结论的实验），按预算从小到大 */
function budgetGroups(ctx) {
  const groups = new Map();
  ctx.exps.filter(e => usable(ctx.cmp.get(e.experiment_id))).forEach(e => {
    const k = budgetText(e.budget);
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(e);
  });
  return [...groups.entries()].sort((x, y) => budgetRank(x[1][0].budget) - budgetRank(y[1][0].budget));
}

/* ---------------------------------------------------------------- 主张登记、复现与代码版本 */
function claimSentence(c, names) {
  return `${names.t}的${metricInfo(c.metric).label}应${DIR[c.direction] || '不同于'}${names.c}`;
}
/** 同样设计、没有实验前登记主张（探索性）、且在这次主张登记之前已经完成（接口 ended_at）的更早实验：
    结果与主张同向时本次相当于复现确认，否则只是同一设计的重复（判定与性能演进页一致） */
function replicationOf(e, claim, ctx) {
  const sig = designSig(e), reg = ts(claim.registered_at);
  const prior = ctx.exps.filter(x => x !== e && x.result && designSig(x) === sig && (ts(x.ended_at) ?? Infinity) < reg
    && !(x.claims || []).some(k => k && k.preregistered));
  const x = prior[prior.length - 1];
  if (!x) return null;
  const k = verdictKind(compare(x, claim.metric));
  return {exp: x, same: claim.direction === 'decrease' ? k === 'lower' : claim.direction === 'increase' ? k === 'higher' : false};
}
/** 研究记录的主张：服务端在实验摘要里给出“主张登记是否早于实验创建”（claims[].preregistered） */
function regInfo(m, ctx) {
  const c = m.claim;
  if (!c || ts(c.registered_at) === null) return null;
  const mine = e => (e.claims || []).find(k => k && k.item_id === m.item_id);
  const linked = ctx.exps.filter(mine);
  const ev = lastEvidence(m);
  const pick = list => (ev && list.find(e => e.experiment_id === ev.experiment_id)) || list[list.length - 1];
  const lead = e => ((ts(e.created_at) ?? 0) - ts(c.registered_at)) / 1000;
  const pre = linked.filter(e => mine(e).preregistered);
  if (pre.length) { const e = pick(pre); return {state: 'pre', claim: c, exp: e, lead: lead(e), rep: replicationOf(e, c, ctx)}; }
  if (linked.length) { const e = pick(linked); return {state: 'post', claim: c, exp: e, lead: lead(e)}; }
  return {state: 'pending', claim: c};
}
/** 对照实验本身：有实验前登记的主张，或是探索性实验 */
function expReg(e, ctx) {
  const ks = (e.claims || []).filter(k => k && k.preregistered && ts(k.registered_at) !== null);
  if (!ks.length) return {state: 'explore'};
  const k = ks[ks.length - 1];
  const m = ctx.memIndex.get(k.item_id);
  const claim = m && m.claim ? m.claim : k.claim ? {...k.claim, registered_at: k.registered_at} : null;
  return {state: 'pre', claim, exp: e, lead: ((ts(e.created_at) ?? 0) - ts(k.registered_at)) / 1000, rep: claim ? replicationOf(e, claim, ctx) : null};
}
function regTitle(r) {
  return `主张登记于 ${dateSec(r.claim.registered_at)}，对照实验创建于 ${dateSec(r.exp.created_at)}，早 ${fmt.span(r.lead)}；登记后不能修改。`;
}
const regChip = r => chip('neutral', '实验前登记主张', regTitle(r));
const exploreChip = () => chip('off', '探索性', '没有在实验前登记主张：结果可以提出假设，但不能单独作为验证性证据');
function repText(rep, ctx) {
  const link = html`<a class="rs-ref" href="${threadHref(ctx.key, rep.exp.experiment_id)}">${fmt.date(rep.exp.created_at)}</a>`;
  return rep.same ? html`登记前，同样设计的对照实验（${link}）已经得到同样方向的结果，本次相当于复现确认`
    : html`登记前已完成同样设计的对照实验（${link}），本次是同一设计的重复`;
}
/** 主张一行；short=true 用于研究记录条目（复现说明只在当前结论与对照实验里写） */
function claimRow(reg, m, ctx, short = false) {
  if (!reg) return m.kind === 'hypothesis' ? '没有在实验前登记主张（探索性结论）。' : '';
  const names = reg.exp ? armNames(reg.exp) : ctx.names;
  const s = claimSentence(reg.claim, names);
  if (reg.state === 'pre') {
    if (short) return html`主张：<b>${s}</b>（比对照实验创建早 ${fmt.span(reg.lead)}登记）。`;
    return html`实验前登记：<b>${s}</b>。比对照实验创建早 ${fmt.span(reg.lead)}登记${reg.rep ? html`；${repText(reg.rep, ctx)}` : ''}。`;
  }
  if (reg.state === 'post') return html`主张登记晚于对照实验创建${isNum(reg.lead) ? `（晚 ${fmt.span(-reg.lead)}）` : ''}，不算实验前登记：${s}。`;
  return html`已登记主张：${s}；还没有对应的对照实验。`;
}
/** 当前登记的模型检验代码是第几版（接口顶层 holdout_code.current）；当前代码还没有产出过检验报告时为 null */
function curCodeNo() {
  const h = S.data && S.data.holdout_code;
  return h && isNum(h.current) ? h.current : null;
}
/** 实验所用的模型检验代码版本（接口 holdout_code_version：唯一时为整数，不唯一时为升序列表）；没有留出检验时为 null */
function codesOf(e) {
  const v = e && e.holdout_code_version, cur = curCodeNo();
  const ns = (Array.isArray(v) ? v : [v]).filter(isNum);
  return ns.length ? ns.map(n => ({n, current: n === cur})) : null;
}
const codeLabel = list => (list ? `模型检验代码第 ${list.map(x => x.n).join('、')} 版${list.every(x => x.current) ? '（当前）' : ''}` : '');

/* ---------------------------------------------------------------- 文本中的编号 → 人话引用 */
function refInfo(tok, ctx) {
  if (tok.includes('/')) return {text: targetName(tok), href: null};
  const kind = tok.slice(0, tok.indexOf('-'));
  if (kind === 'mem') {
    const m = ctx.memIndex.get(tok);
    return m ? {text: `${fmt.date(m.created_at)} 登记的条目`, href: threadHref(ctx.key, tok)} : {text: '另一条研究记录', href: null};
  }
  if (kind === 'exp') {
    const e = ctx.expIndex.get(tok);
    return e ? {text: `${fmt.date(e.created_at)} 的对照实验`, href: threadHref(ctx.key, tok)} : {text: '另一项实验', href: devExp(tok)};
  }
  if (kind === 'run') return {text: '一次运行', href: `#dev/runs/${encodeURIComponent(tok)}`};
  if (kind === 'cmp') return {text: '一次两两对照', href: `#dev/comparisons/${encodeURIComponent(tok)}`};
  return {text: '一份实验文件', href: null};
}
/** 切出引用；引用两侧与汉字相邻的多余空格一并去掉（“……的条目 按新门槛” → “……的条目按新门槛”） */
function splitRefs(text, ctx) {
  const s = String(text ?? '');
  const out = [];
  let last = 0, trimNext = false;
  for (const m of s.matchAll(REF)) {
    const info = refInfo(m[0], ctx);
    let before = s.slice(last, m.index);
    if (trimNext && cjk(before.trimStart()[0])) before = before.trimStart();
    if (cjk(info.text[0]) && cjk(before.trimEnd().slice(-1))) before = before.trimEnd();
    out.push(before, info);
    trimNext = cjk(info.text.slice(-1));
    last = m.index + m[0].length;
  }
  let rest = s.slice(last);
  if (trimNext && cjk(rest.trimStart()[0])) rest = rest.trimStart();
  out.push(rest);
  return out;
}
const humanize = (text, ctx) => splitRefs(text, ctx).map(p => (typeof p === 'string' ? p
  : p.href ? html`<a class="rs-ref" href="${p.href}">${p.text}</a>` : p.text));
const humanizeText = (text, ctx) => splitRefs(text, ctx).map(p => (typeof p === 'string' ? p : p.text)).join('');
/** 研究记录的依据现在怎么样（待复核、不可追溯、依据有新版本）：标记与一行说明；条目原来的状态与结论照常显示 */
const evidChip = m => markChip(evidenceMark(m.evidence_status));
function evidText(m, ctx) {
  const k = evidenceMark(m.evidence_status);
  return k ? html`<b>${k.text}</b>：${humanize(k.help, ctx)}。` : '';
}
/** 智能体原文放进说明气泡（编号换成时间，其余照录） */
function origTip(m, ctx) {
  const parts = [m.title ? `标题：${m.title}` : '', m.body ? `正文：${humanizeText(m.body, ctx)}` : ''].filter(Boolean);
  return parts.length ? tip(`智能体登记的原文。${parts.join('；')}`, '智能体原文') : '';
}

/* ---------------------------------------------------------------- 研究线：问题、对象 */
function questionBlock(text) {
  return html`<div class="rs-question"><p class="rs-label">研究问题</p>
    <p class="rs-q-text">${asQuestion(plainText(text))}${tip(`智能体登记的原文：${text}`, '研究问题的原文')}</p></div>`;
}
/** 目标环境：本页第一次出现时写明它是什么 */
function targetText(id) {
  const name = targetName(id);
  if (!S.explained && /^hidden\//.test(String(id)) && !/fixture/.test(String(id))) {
    S.explained = true;
    return html`${name}<span class="rs-target-note">（${TARGET_NOTE}）</span>`;
  }
  return name;
}
function scopeLine(ctx) {
  const tpls = [...new Set(ctx.exps.flatMap(e => e.templates || []))];
  const tgts = [...new Set(ctx.exps.flatMap(e => e.targets || []))];
  const evs = new Set();
  let lineage = false;
  ctx.cmp.forEach(c => { if (c && c.m && c.m.evidence) { evs.add(c.m.evidence); lineage = lineage || c.lineage; } });
  const ctl = ctx.exps.filter(e => ((e.result && e.result.metrics) || []).some(m => m.category === 'control'));
  const st = [...new Set(ctl.map(e => e.task_status || null))];
  const task = !ctl.length ? chip('off', '不涉及任务判定', '这些对照只比较模型的预测误差，没有用任务评测标准打分')
    : st.length === 1 && st[0] ? protocol(st[0])
      : chip('off', '评测标准状态未知', '实验用到了任务评测，但接口没能确定所用评测标准的状态（草案 / 冻结）');
  return html`<div class="rs-scope"><span class="rs-label">研究对象</span>
    ${tpls.length ? tpls.map(t => subject(subjClass(t), t)) : html`<span class="dim">模型模板未登记</span>`}
    ${tgts.map(t => html`<span class="rs-target">${targetText(t)}</span>`)}
    ${evs.size ? evidence([...evs].join('+'), lineage) : ''}${task}</div>`;
}

/* ---------------------------------------------------------------- 研究线：当前结论 */
function evidenceRow(cur, ctx) {
  const ev = lastEvidence(cur);
  if (!ev) return cur.status === 'hypothesis' ? '还没有对照证据。' : '';
  if (ev.comparison_id) return html`一次两两对照。${trace(`#dev/comparisons/${encodeURIComponent(ev.comparison_id)}`)}`;
  const e = ctx.expIndex.get(ev.experiment_id);
  if (!e) return html`另一条研究线中的实验。${trace(devExp(ev.experiment_id))}`;
  const c = ctx.cmp.get(e.experiment_id), r = e.result || {};
  const warn = c && c.n && !usable(c) ? html` ${evidence(c.m.evidence, c.lineage)}<span class="warn">这次实验用到了合成数据，不能作为研究结论。</span>` : '';
  return html`<a class="rs-ref" href="${threadHref(ctx.key, e.experiment_id)}">${fmt.date(e.created_at)} 的对照实验</a>（${budgetText(e.budget)}，有效配对 ${fmt.frac(r.valid_pairs, r.n_pairs)}）：${verdictLine(c, armNames(e), metricInfo(ctx.metric).label)}${warn}`;
}
/** 结论的适用范围：依据实验所在的预算组之外，其他预算下的对照怎样 */
function rangeInfo(cur, e, ctx) {
  if (!e || cur.status !== 'supported' || !usable(ctx.cmp.get(e.experiment_id))) return null;
  const k0 = budgetText(e.budget);
  const others = budgetGroups(ctx).filter(([k]) => k !== k0);
  if (!others.length) return {text: `目前只在${k0}下做过对照。`, tag: ''};
  const d = cur.claim && cur.claim.direction;
  const want = d === 'decrease' ? 'lower' : d === 'increase' ? 'higher' : verdictKind(ctx.cmp.get(e.experiment_id));
  let partial = false;
  const parts = others.map(([k, es]) => {
    const kinds = es.map(x => verdictKind(ctx.cmp.get(x.experiment_id)));
    const what = es.length > 1 ? `的 ${es.length} 个实验` : '的实验';
    if (kinds.every(x => x === want)) return `${k}${what}结果同向`;
    partial = true;
    if (kinds.every(x => x === 'mixed' || x === 'same')) return `${k}${what}没有一致差别`;
    if (kinds.every(x => (x === 'lower' || x === 'higher') && x !== want)) return `${k}${what}结果相反`;
    return `${k}${what}结果不一`;
  });
  return partial
    ? {text: `只在${k0}时得到对照支持；${parts.join('；')}。就研究问题本身（不限预算）而言，只得到部分支持。`, tag: `仅限${k0}`}
    : {text: `${k0}时得到对照支持；${parts.join('；')}。`, tag: ''};
}
function codeRow(e, ctx) {
  const list = codesOf(e);
  if (!list) return '';
  const cur = curCodeNo(), nos = list.map(x => x.n).join('、');
  if (list.every(x => x.current)) return html`依据的实验用当前的模型检验代码（第 ${nos} 版）。${tip(CODE_TIP, '代码版本')}`;
  const stale = ctx.exps.every(x => { const l = codesOf(x); return l && !l.some(y => y.current); });
  return html`依据的实验用模型检验代码第 ${nos} 版${isNum(cur) ? `；当前为第 ${cur} 版` : '；当前登记的代码尚未用于检验'}，${stale ? `本研究线的 ${ctx.exps.length} 个对照实验都还没有用当前代码重跑` : '尚未用当前代码重跑'}。${tip(CODE_TIP, '代码版本')}`;
}
/** B 线最新一轮校准（接口顶层 b_latest_fit：{run_id, probes, template, target}，与首页主结果同一次运行）；
    没有或探测次数未登记时为 null */
function latestFit() {
  const f = S.data && S.data.b_latest_fit;
  return f && isNum(f.probes) ? f : null;
}
/** 对 B 线的影响：B 线最新一轮校准用的探测次数与本结论的预算比较（同一模型、同一目标环境时才写） */
function impactRow(cur, e) {
  const fit = latestFit();
  const b = e && e.budget && e.budget.hidden_probes;
  if (!fit || !isNum(b) || cur.status !== 'supported') return '';
  if ((fit.target && !(e.targets || []).includes(fit.target)) || (fit.template && !(e.templates || []).includes(fit.template))) return '';
  const name = `${PIPELINE_SHORT.B}（${PIPELINE_NAME.B.split('：')[1] || ''}）`;
  if (fit.probes === b) return `${name}最新一轮校准也用了 ${fmt.n(b)} 次探测，与本结论的预算相同。`;
  return `${name}最新一轮校准用了 ${fmt.n(fit.probes)} 次探测，${fit.probes > b ? '多于' : '少于'}本结论适用的 ${fmt.n(b)} 次，这条结论暂不改变 B 线的结果。`;
}
function conclusionBlock(ctx) {
  const items = ctx.mem.filter(m => m.kind !== 'question');
  if (!items.length) {
    return html`<div class="rs-concl"><div class="rs-concl-head"><span class="rs-label">当前结论</span>${chip('off', '尚无结论')}</div>
      <p class="rs-concl-text">科研智能体还没有为这条研究线登记假设或结论；下面只列出已经完成的对照实验。</p></div>`;
  }
  const cur = items[items.length - 1];
  const reg = regInfo(cur, ctx);
  const ev = lastEvidence(cur);
  const e = ev && ev.experiment_id ? ctx.expIndex.get(ev.experiment_id) : null;
  const range = rangeInfo(cur, e, ctx);
  const rows = [
    ['适用范围', range ? range.text : ''],
    ['依据', evidenceRow(cur, ctx)],
    ['依据的现状', evidText(cur, ctx)],
    ['主张', claimRow(reg, cur, ctx)],
    ['代码版本', e ? codeRow(e, ctx) : ''],
    ['对 B 线的影响', e ? impactRow(cur, e) : ''],
  ].filter(r => r[1] && String(r[1]));
  return html`<div class="rs-concl">
    <div class="rs-concl-head"><span class="rs-label">当前结论</span>${memChip(cur.status)}${evidChip(cur)}${range && range.tag ? html`<span class="rs-scope-tag">${range.tag}</span>` : ''}${reg && reg.state === 'pre' ? regChip(reg) : ''}
      <span class="dim rs-concl-when">${kindText(cur.kind)} · ${fmt.date(cur.created_at)} 登记 · <span class="rs-nowrap">${PRINCIPAL(cur.principal)}</span></span></div>
    <p class="rs-concl-title"><a href="${threadHref(ctx.key, cur.item_id)}">${plainText(cur.title) || '未命名条目'}</a>${origTip(cur, ctx)}</p>
    ${rows.length ? html`<dl class="rs-kv">${rows.map(([k, v]) => html`<div><dt>${k}</dt><dd>${v}</dd></div>`)}</dl>` : ''}
  </div>`;
}

/* ---------------------------------------------------------------- 研究线：对照一览（按探测预算分组） */
/** 同设计、同种子编号的多次实验：说明“重复”的含义与各次的代码版本 */
function repNote(es) {
  if (es.length < 2 || new Set(es.map(designSig)).size > 1) return '';
  const seeds = es.map(e => JSON.stringify(e.seeds || []));
  if (new Set(seeds).size > 1 || !(es[0].seeds || []).length) return '';
  const n = es.length, k = es[0].seeds.length;
  const codes = es.map(codesOf);
  let code = '';
  if (codes.every(Boolean)) {
    const ns = codes.map(l => l.map(x => x.n).join('、'));
    code = new Set(ns).size === 1 ? `；都用模型检验代码第 ${ns[0]} 版` : `；${n === 2 ? '两次' : '各次'}用的模型检验代码版本不同（依次为第 ${ns.join('、')} 版），结果不完全是同一设置下的重复`;
  }
  return `${n} 次重复 × ${k} 个种子：种子编号相同，每次重复的探测噪声独立采样${code}。`;
}
function glanceRow(k, es, ctx) {
  const cs = es.map(e => ctx.cmp.get(e.experiment_id));
  const kinds = cs.map(verdictKind);
  const n = es.length, N = cs[0].n, {t} = ctx.names;
  const rep = n > 1 && new Set(es.map(designSig)).size === 1;
  const subj = n === 1 ? '' : rep ? `${n} 次重复` : `${n} 个实验`;
  let s;
  if (new Set(kinds).size === 1 && (kinds[0] === 'lower' || kinds[0] === 'higher')) {
    const low = kinds[0] === 'lower';
    const where = cs.every(c => c.n === N) ? `全部 ${N} 个${cs[0].unit}` : '全部种子';
    const chs = cs.map(c => c.change).filter(isNum);
    s = `${subj ? `${subj}都是` : ''}${t}在${where}上${low ? '更低' : '更高'}${chs.length ? `：平均${low ? '低' : '高'} ${chs.map(pctAbs).join('、')}` : ''}`;
  } else if (kinds.every(x => x === 'mixed' || x === 'same')) {
    const lows = cs.map(c => `${c.lower}/${c.n}`);
    const cnt = new Set(lows).size === 1 ? `${n > 1 ? '各有' : '有'} ${lows[0]} 个${cs[0].unit}更低` : `分别有 ${lows.join('、')} 个${cs[0].unit}更低`;
    s = `${subj ? `${subj}的` : ''}结果方向${n > 1 ? '都' : ''}不一致（${cnt}）`;
    if (cs.every(tiny)) {
      const vals = [...new Set(cs.map(c => fmtMetric(c.m.metric, c.meanB)))];
      s += `，两组平均都约为 ${vals.join('、')}（${n > 1 ? '分别' : ''}相差 ${cs.map(c => pctAbs(c.change)).join('、')}），差别可忽略`;
    }
  } else {
    s = es.map((e, i) => `${fmt.date(e.created_at)}：${verdictText(cs[i], armNames(e), '误差')}`).join('；');
  }
  const note = repNote(es);
  return html`<li><b>${k}</b><div><span>${s}</span>${note ? html`<span class="rs-glance-sub">${note}</span>` : ''}</div></li>`;
}
function glanceBlock(ctx) {
  const groups = budgetGroups(ctx);
  const used = groups.reduce((s, [, es]) => s + es.length, 0);
  const excluded = ctx.exps.filter(e => { const c = ctx.cmp.get(e.experiment_id); return c && c.n && !usable(c); }).length;
  const ex = excluded ? html`<p class="note">另有 ${excluded} 个实验用到了合成数据（直接或在上游），不计入对照一览与结论，原始记录见开发者工具。</p>` : '';
  if (used < 2) return ex ? html`<div class="rs-glance">${ex}</div>` : '';
  const {t, c} = ctx.names;
  return html`<div class="rs-glance"><p class="rs-label">对照一览<span class="dim">按探测预算分组 · ${metricInfo(ctx.metric).label} · ${t}相对${c}</span></p>
    <ul>${groups.map(([k, es]) => glanceRow(k, es, ctx))}</ul>${ex}</div>`;
}

/* ---------------------------------------------------------------- 研究线：对照实验 */
function noReportText(e) {
  if (e.phase === 'running') return `${isNum(e.active_runs) ? e.active_runs : ''} 个运行进行中，全部结束后生成报告。`;
  if (e.phase === 'rejected') return '实验被拒绝，没有执行。';
  if (e.report_integrity) return '实验文件缺失或损坏，无法读取报告。';
  if (e.phase === 'incomplete') return '运行已结束，但还没有生成完整报告（面板不代为生成）。';
  return '报告未生成。';
}
function plotRegister(e, c, ctx, names) {
  const id = `rs-p${S.plotCfg.size}`;
  const sc = scaleOf(c.m.metric);
  const label = metricInfo(c.m.metric).label, mt = c.m.metric;
  const rows = c.idx.map(i => {
    const A = sc.f(c.a[i]), B = sc.f(c.b[i]), lab = c.labels[i].label;
    return {label: lab, range: [Math.min(A, B), Math.max(A, B)], points: [
      {v: A, color: COL.control, shape: 'ring', tip: `${lab} · ${names.cFull} ${fmtMetric(mt, c.a[i])}`},
      {v: B, color: COL.treatment, shape: 'dot', tip: `${lab} · ${names.tFull} ${fmtMetric(mt, c.b[i])}`}]};
  });
  const sense = c.sense < 0 ? '，越低越好' : c.sense > 0 ? '，越高越好' : '';
  S.plotCfg.set(id, {table: false, rows, domain: ctx.domain || undefined, xFormat: sc.tick, rowHeight: 30, xTitle: `${label}，逐${c.unit}${sense}`,
    caption: `${fmt.date(e.created_at)} 的对照实验：${label}逐${c.unit}对比，${names.cFull}与${names.tFull}`});
  return id;
}
function plotTable(c, names) {
  const mt = c.m.metric;
  return html`<div class="tbl-scroll"><table class="tbl num"><thead><tr><th>${c.unit}</th><th>${names.cFull}</th><th>${names.tFull}</th><th>${names.t}相对${names.c}</th></tr></thead>
    <tbody>${c.idx.map(i => html`<tr><td>${c.labels[i].label}</td><td>${fmtMetric(mt, c.a[i])}</td><td>${fmtMetric(mt, c.b[i])}</td><td>${pctSigned(fmt.change(c.a[i], c.b[i]))}</td></tr>`)}</tbody></table></div>
    <p class="note rs-plot-note">相对差 =（${names.t} − ${names.c}）÷ ${names.c}；数值保留两位小数，细微差别看相对差。</p>`;
}
function plotShell(id, c, names, e) {
  return html`<div class="rs-plot" data-exp="${e.experiment_id}">
    <div class="chart-top"><ul class="legend"><li><i class="mk mk-ring" style="--c:${COL.control}"></i>${names.cFull}</li><li><i class="mk" style="--c:${COL.treatment}"></i>${names.tFull}</li></ul>
      <button type="button" class="chart-toggle" data-rs-toggle aria-pressed="false">${icon('table')}<span>数据表</span></button></div>
    <div class="rs-plot-chart" data-plot="${id}"></div>
    <div class="rs-plot-table" hidden>${plotTable(c, names)}</div></div>`;
}
function expItem(e, ctx, showArms) {
  const c = ctx.cmp.get(e.experiment_id);
  const r = e.result;
  const ph = PHASE[e.phase];
  const names = armNames(e);
  const plotId = c && c.n ? plotRegister(e, c, ctx, names) : null;
  const others = r ? (r.metrics || []).filter(m => !metricMatch(m.metric, ctx.metric) && m.category !== 'cost') : [];
  const nArms = (e.arms || []).length;
  const reg = r ? expReg(e, ctx) : null;
  const code = codeLabel(codesOf(e));
  return html`<li class="rs-tl-item rs-exp ${plotId ? 'has-plot' : ''}" data-anchor="${e.experiment_id}" tabindex="-1">
    <div class="rs-exp-main">
      <p class="rs-tl-meta"><time datetime="${e.created_at || ''}">${fmt.date(e.created_at)}</time><span>${PRINCIPAL(e.created_by)}</span><span>${budgetText(e.budget)}</span>${ph ? chip(ph[0], ph[1]) : ''}${reg ? (reg.state === 'pre' ? regChip(reg) : exploreChip()) : ''}</p>
      ${ctx.sharedArms ? '' : html`<p class="rs-tl-title">${names.t === '处理组' ? (plainText(e.title) || '未命名实验') : `${names.c}对比${names.t}`}</p>`}
      ${ctx.scopeVaries ? html`<p class="rs-scope rs-scope-sm">${(e.templates || []).map(t => subject(subjClass(t), t))}${(e.targets || []).map(t => html`<span class="rs-target">${targetName(t)}</span>`)}</p>` : ''}
      ${showArms ? armsBlock(armsOf(e)) : ''}
      ${r ? html`<p class="rs-verdict">${verdictLine(c, names, metricInfo(ctx.metric).label)}</p>` : html`<p class="rs-verdict dim">${noReportText(e)}</p>`}
      ${reg && reg.state === 'pre' ? html`<p class="rs-reg-note">主张比实验创建早 ${fmt.span(reg.lead)}登记${reg.rep ? html`；${repText(reg.rep, ctx)}` : ''}。</p>` : ''}
      <p class="rs-facts">${r ? html`<span class="${r.valid_pairs < r.n_pairs ? 'warn' : ''}">${r.valid_pairs < r.n_pairs ? icon('alert') : ''}有效配对 ${fmt.frac(r.valid_pairs, r.n_pairs)}</span>` : ''}
        ${c && c.m ? evidence(c.m.evidence, c.lineage) : ''}${staleMarks(e).map(markChip)}${code ? html`<span>${code}${tip(CODE_TIP, '代码版本')}</span>` : ''}
        ${r && r.complete === false ? chip('warn', '报告生成时仍有运行未结束') : ''}
        ${c && c.dropped ? html`<span class="dim">已排除 ${c.dropped} 个无效配对</span>` : ''}${nArms > 2 ? html`<span class="dim">另有 ${nArms - 2} 个处理组见实验详情</span>` : ''}
        ${trace(devExp(e.experiment_id))}</p>
      ${others.length ? html`<p class="note rs-others">${others.map(m => otherLine(e, m, names))}</p>` : ''}
    </div>
    ${plotId ? html`<div class="rs-exp-plot">${plotShell(plotId, c, names, e)}</div>` : ''}
  </li>`;
}
function experimentsCol(ctx) {
  if (!ctx.exps.length) return html`<p class="dim">还没有对照实验。</p>`;
  const shared = ctx.exps.length > 1 && ctx.sharedArms;
  const items = ctx.exps.map(e => expItem(e, ctx, !shared));
  // 实验多时只展开最近 6 个，更早的折叠（深链会自动展开）
  const older = items.length > 6 ? items.slice(0, items.length - 6) : [];
  return html`${shared ? armsBlock(armsOf(ctx.exps[0]), `${ctx.exps.length} 个实验的两组设置相同`) : ''}
    ${older.length ? html`<details class="rs-fold rs-older" data-fold="older:${ctx.key}"><summary>${icon('chevron')}<span>更早的 ${older.length} 个对照实验</span></summary><ol class="rs-tl">${older}</ol></details>` : ''}
    <ol class="rs-tl">${items.slice(older.length)}</ol>`;
}

/* ---------------------------------------------------------------- 研究线：结论演变与下一步 */
function evRef(ev, m, ctx) {
  if (!ev) return '';
  if (ev.experiment_id) {
    const e = ctx.expIndex.get(ev.experiment_id);
    const d = Array.isArray(ev.deltas) ? ev.deltas.filter(isNum) : [];
    const sign = m.claim && m.claim.direction === 'increase' ? 1 : m.claim && m.claim.direction === 'decrease' ? -1 : 0;
    const unit = e && pairLabels(e, d.length).every(x => x.label.startsWith('种子')) ? '种子' : '配对';
    const tail = d.length && sign ? `，${d.filter(x => x * sign > 0).length}/${d.length} 个${unit}与主张同向` : '';
    return e ? html`（依据 <a class="rs-ref" href="${threadHref(ctx.key, e.experiment_id)}">${fmt.date(e.created_at)} 的对照实验</a>${tail}）`
      : html`（依据<a class="rs-ref" href="${devExp(ev.experiment_id)}">另一项实验</a>${tail}）`;
  }
  if (ev.comparison_id) return html`（依据<a class="rs-ref" href="#dev/comparisons/${encodeURIComponent(ev.comparison_id)}">一次两两对照</a>）`;
  return '';
}
function histItem(h, m, ctx) {
  const c = h.change || {};
  let what;
  if (c.op === 'create') {
    const withClaim = m.claim && Math.abs((ts(m.claim.registered_at) ?? 0) - (ts(h.at) ?? 0)) < 2000;
    what = html`登记${kindText(m.kind)}${withClaim ? '，同时声明主张' : ''}`;
  } else if (c.op === 'status') {
    const note = plainText(c.note);
    what = html`${MEMORY_STATUS[c.from] || '未登记'} → <b>${MEMORY_STATUS[c.to] || '未登记'}</b>${evRef(c.evidence, m, ctx)}${note ? html`：${humanize(note, ctx)}` : ''}`;
  } else if (c.op === 'link') {
    const n = Object.values(c.links || {}).reduce((s, v) => s + (Array.isArray(v) ? v.length : 1), 0);
    what = n ? `补充关联 ${n} 条记录` : '补充关联记录';
  } else {
    what = '更新条目内容';
  }
  const by = h.by && h.by !== m.principal ? html`<span class="dim">（${PRINCIPAL(h.by)}）</span>` : '';
  return html`<li><time datetime="${h.at || ''}">${fmt.date(h.at)}</time><span>${what}${by}</span></li>`;
}
function memItem(m, ctx) {
  const reg = regInfo(m, ctx);
  const hist = m.history || [];
  const linked = cited(m).map(id => ctx.expIndex.get(id)).filter(Boolean).sort(byCreated);
  const claim = reg ? claimRow(reg, m, ctx, true) : '', dep = evidText(m, ctx);
  return html`<li class="rs-tl-item rs-mem ${hist.length ? 'has-hist' : ''}" data-anchor="${m.item_id}" tabindex="-1">
    <div class="rs-mem-main">
      <p class="rs-tl-meta"><time datetime="${m.created_at || ''}">${fmt.date(m.created_at)}</time><span>${kindText(m.kind)}</span><span>${PRINCIPAL(m.principal)}</span></p>
      <p class="rs-mem-state">${memChip(m.status)}${evidChip(m)}${reg && reg.state === 'pre' ? regChip(reg) : ''}${!m.claim && m.kind === 'hypothesis' ? html`<span class="dim">未在实验前登记主张</span>` : ''}</p>
      <p class="rs-mem-title">${plainText(m.title) || '未命名条目'}${origTip(m, ctx)}</p>
      ${dep ? html`<p class="rs-mem-line">${dep}</p>` : ''}
      ${claim ? html`<p class="rs-mem-line">${claim}</p>` : ''}
      ${linked.length ? html`<p class="rs-mem-line dim">关联的对照实验：${linked.map((e, i) => html`${i ? '、' : ''}<a class="rs-ref" href="${threadHref(ctx.key, e.experiment_id)}">${fmt.date(e.created_at)}</a>（${budgetText(e.budget)}）`)}</p>` : ''}
    </div>
    ${hist.length ? html`<ol class="rs-hist" aria-label="状态变化">${hist.map(h => histItem(h, m, ctx))}</ol>` : ''}
  </li>`;
}
function memoryList(ctx, withNext = true) {
  const items = withNext ? ctx.mem.filter(m => !(m.kind === 'question' && m.status === 'open')) : ctx.mem;
  return items.length ? html`<ol class="rs-tl">${items.map(m => memItem(m, ctx))}</ol>` : html`<p class="dim">还没有登记研究记录。</p>`;
}
function nextBlock(ctx) {
  const qs = ctx.mem.filter(m => m.kind === 'question' && m.status === 'open');
  return html`<div class="rs-next"><h4 class="rs-h4">下一步</h4>
    ${qs.length ? html`<ul>${qs.map(q => html`<li data-anchor="${q.item_id}" tabindex="-1"><span>${plainText(q.title) || '未命名问题'}</span><span class="dim"> · ${PRINCIPAL(q.principal)} · ${fmt.date(q.created_at)}</span></li>`)}</ul>`
      : html`<p>尚未登记下一步</p>`}</div>`;
}

/* ---------------------------------------------------------------- 研究线区块 */
function threadBlock(th, i, focusKey) {
  const ctx = threadCtx(th, i);
  const hid = `rsTh${i}`;
  const focus = th.key === focusKey ? 'is-focus' : '';
  if (th.key === '_unthreaded') {
    return html`<article class="panel rs-thread ${focus}" data-thread="${th.key}" aria-labelledby="${hid}">
      <header class="rs-th-head"><h3 id="${hid}" tabindex="-1">${threadName(th)}</h3><p class="rs-th-meta">${ctx.mem.length} 条研究记录 · 最近更新 ${fmt.date(th.last)}</p></header>
      <p class="note">这些条目没有关联到任何一条研究线的实验或标签。</p>
      ${memoryList(ctx, false)}</article>`;
  }
  return html`<article class="panel rs-thread ${focus}" data-thread="${th.key}" aria-labelledby="${hid}">
    <header class="rs-th-head"><h3 id="${hid}" tabindex="-1">${threadName(th)}</h3>
      <p class="rs-th-meta">${ctx.exps.length} 个对照实验 · ${ctx.mem.length} 条研究记录 · 最近更新 ${fmt.date(th.last)}</p></header>
    ${th.hypothesis ? questionBlock(th.hypothesis) : ''}
    ${ctx.exps.length ? scopeLine(ctx) : ''}
    ${conclusionBlock(ctx)}
    ${glanceBlock(ctx)}
    <section class="rs-sub" aria-labelledby="${hid}-m"><h4 class="rs-h4" id="${hid}-m">结论演变<span class="dim">研究记录与状态变化</span></h4>
      ${memoryList(ctx)}${nextBlock(ctx)}</section>
    <section class="rs-sub" aria-labelledby="${hid}-e"><h4 class="rs-h4" id="${hid}-e">对照实验<span class="dim">${ctx.exps.length} 个，按时间先后</span></h4>
      ${experimentsCol(ctx)}</section>
  </article>`;
}
function latestItem(th) {
  const items = (th.memory || []).filter(m => m.kind !== 'question').sort(byCreated);
  return items[items.length - 1] || null;
}
function indexBlock(threads) {
  return html`<nav class="panel rs-index" aria-label="研究线目录"><ul>${threads.map(th => {
    const cur = latestItem(th);
    return html`<li><a href="${threadHref(th.key)}">${threadName(th)}</a>${cur ? html`${memChip(cur.status)}${evidChip(cur)}` : chip('off', '尚无结论')}
      <span class="dim">${(th.experiments || []).length} 个对照实验 · 最近更新 ${fmt.date(th.last)}</span></li>`;
  })}</ul></nav>`;
}

/* ---------------------------------------------------------------- 会话、额度、隔离检查、候选算法、步骤 */
function sessionsBlock(sessions, threads) {
  if (!sessions.length) return html`<div class="panel">${emptyState('还没有科研智能体会话', '科研智能体提交实验后，会话会出现在这里。')}</div>`;
  const keys = new Map();
  const add = (s, k) => { if (!s || k === '_unthreaded') return; if (!keys.has(s)) keys.set(s, new Set()); keys.get(s).add(k); };
  threads.forEach(th => { (th.experiments || []).forEach(e => add(e.session, th.key)); (th.memory || []).forEach(m => add(m.session, th.key)); });
  return html`<ul class="panel rs-sess">${sessions.map(s => {
    const ks = [...(keys.get(s.session) || [])];
    const th = k => threads.find(t => t.key === k);
    return html`<li><b class="rs-sess-name">科研会话「${s.session}」</b>
      <span class="rs-sess-facts"><span>${isNum(s.runs) ? s.runs : '—'} 次运行</span><span>${isNum(s.experiments) ? s.experiments : '—'} 个实验</span><span>活跃于 ${timeSpan(s.first, s.last)}</span></span>
      ${ks.length ? html`<span class="rs-sess-th">${ks.map(k => html`<a class="textlink" href="${threadHref(k)}">${threadName(th(k))}</a>`)}</span>` : ''}</li>`;
  })}</ul>`;
}
function byTarget(ls) {
  const m = new Map();
  ls.forEach(l => { const t = l.target || String(l.scope || '').replace(/^target:/, ''); if (!m.has(t)) m.set(t, []); m.get(t).push(l); });
  return [...m.entries()];
}
function quotaRow(l) {
  const [lab, unit] = QUOTA[l.resource] || ['其他额度', ''];
  return html`<div class="rs-q-row"><span class="rs-q-label">${lab}</span>${meter(l.used, l.granted)}
    <span class="rs-q-val">已用 <b>${fmt.n(l.used)}</b> / ${fmt.n(l.granted)} ${unit}</span></div>`;
}
function quotaTarget(t, ls) {
  const tpl = ls[0].target_template;
  const notes = [...new Set(ls.map(l => plainText(l.note)).filter(Boolean))];
  const rank = l => (l.resource in QUOTA ? Object.keys(QUOTA).indexOf(l.resource) : 9);
  return html`<div class="rs-q-target"><p class="rs-q-head"><b>${targetText(t)}</b>${tpl ? subject(subjClass(tpl), tpl) : ''}
    ${notes.length ? html`<span class="dim">${notes.join('；')}</span>` : ''}</p>${ls.slice().sort((a, b) => rank(a) - rank(b)).map(quotaRow)}</div>`;
}
function quotaBlock(ledgers) {
  if (!ledgers.length) return html`<div class="panel">${emptyState('没有登记科研额度', '平台组为目标环境分配科研额度后，这里显示用量。')}</div>`;
  const fx = l => String(l.target_template || '').startsWith('fixture');
  const main = ledgers.filter(l => !fx(l)), synth = ledgers.filter(fx);
  const used = {};
  synth.forEach(l => { used[l.resource] = (used[l.resource] || 0) + (isNum(l.used) ? l.used : 0); });
  const rank = k => (k in QUOTA ? Object.keys(QUOTA).indexOf(k) : 9);
  const usedText = Object.entries(used).sort((x, y) => rank(x[0]) - rank(y[0])).map(([k, v]) => `${fmt.n(v)} ${(QUOTA[k] || ['', '项'])[1]}`).join(' · ');
  return html`<div class="panel pad rs-quota">
    ${main.length ? byTarget(main).map(([t, ls]) => quotaTarget(t, ls)) : html`<p class="dim">没有参考模型目标环境的科研额度。</p>`}
    ${synth.length ? html`<details class="rs-fold" data-fold="quota-synth"><summary>${icon('chevron')}<span>合成测试目标的额度（软件自检用）</span>${usedText ? html`<span class="dim">已用 ${usedText}</span>` : ''}</summary>
      <div class="rs-fold-body">${byTarget(synth).map(([t, ls]) => quotaTarget(t, ls))}</div></details>` : ''}
  </div>`;
}
function checksBlock(d) {
  const n = d.denials;
  const vd = isNum(d.viewer_denials) ? d.viewer_denials : '—';
  const algos = d.research_algorithms || [];
  const how = !isNum(n) ? '（未登记）' : n === 0 ? '（一旦发生，服务端会拒绝并记录）' : '（服务端已拒绝并记录）';
  return html`<div class="panel rs-checks">
    <div class="rs-check"><span class="rs-check-k">${icon('shield')}隔离检查</span>
      <p>越权请求被拒：<b>${isNum(n) ? n : '—'}</b> 次${how}${tip(`科研智能体等身份越过权限的读写请求会被服务端拒绝并写入访问记录。这里统计全部此类记录，不含面板只读浏览（面板被拒 ${vd} 次）。`, '统计口径')}</p>
      <a class="textlink" href="#dev/access">查看访问记录</a></div>
    <div class="rs-check"><span class="rs-check-k">${icon('cube')}候选算法</span>
      ${algos.length ? html`<ul class="rs-algos">${algos.map(a => html`<li><span>${plainText(a.changelog) || '未写说明'}</span>
          <span class="dim">${STAGE[a.stage] ? `${STAGE[a.stage]} · ` : ''}${PRINCIPAL(a.registered_by)} 登记于 ${fmt.date(a.registered_at)}</span></li>`)}</ul>
        <a class="textlink" href="#dev/registry">查看登记</a>`
        : html`<p>科研智能体暂未提交新算法候选</p>`}</div>
  </div>`;
}
function stepsBlock() {
  return html`<div class="panel pad rs-steps"><ol>${STEPS.map(([t, d], i) => html`<li><span class="rs-step-n" aria-hidden="true">${i + 1}</span><div><b>${t}</b><p>${d}</p></div></li>`)}</ol>
    <p class="rs-steps-foot">以上门槛由服务端强制执行，本面板只读。完整步骤见<a class="textlink" href="#dev/docs/research-guide">科研接口指南</a>。</p></div>`;
}

/* ---------------------------------------------------------------- 取数、渲染、定位、实时刷新 */
function unmountPlots() { S.plots.forEach(p => { try { p.destroy(); } catch { /* 已卸载 */ } }); S.plots = []; }
function mountPlots(root) {
  $$('.rs-plot-chart[data-plot]', root).forEach(host => {
    const cfg = S.plotCfg.get(host.dataset.plot);
    if (cfg) S.plots.push(dotPlot(host, cfg));
  });
}
function setTable(box, on) {
  const tbl = box && $('.rs-plot-table', box), ch = box && $('.rs-plot-chart', box), b = box && $('[data-rs-toggle]', box);
  if (!tbl || !ch || !b) return;
  tbl.hidden = !on; ch.hidden = on;
  b.setAttribute('aria-pressed', String(on));
  setHTML(b, html`${icon(on ? 'chart' : 'table')}<span>${on ? '图表' : '数据表'}</span>`);
}
function onClick(e) {
  if (!S.root || !e.target.closest) return;
  const b = e.target.closest('[data-rs-toggle]');
  if (b && S.root.contains(b)) { const box = b.closest('.rs-plot'); setTable(box, $('.rs-plot-table', box).hidden); return; }
  // 再次点击指向当前位置的页内链接：哈希不变、不会触发路由，这里直接重新定位
  const a = e.target.closest('a[href^="#research/"]');
  if (a && S.root.contains(a) && a.getAttribute('href') === location.hash) { e.preventDefault(); focusTo(S.parts, true, true, true); }
}
/** 定位到研究线或其中的条目；move=true 时把键盘焦点移到目标（研究线标题或条目），Tab 从那里继续 */
function focusTo(parts, smooth, scroll = true, move = false) {
  const root = S.root;
  if (!root || !S.data) return;
  const [key, anchor] = parts || [];
  $$('.rs-thread.is-focus', root).forEach(el => el.classList.remove('is-focus'));
  const notice = $('#rsNotice', root);
  const th = key ? $$('[data-thread]', root).find(el => el.dataset.thread === key) : null;
  if (notice) setHTML(notice, key && !th ? html`<p class="rs-notice">${icon('alert')}<span>没有找到研究线“${key}”，下面列出全部研究线。</span></p>` : '');
  if (!th) return;
  th.classList.add('is-focus');
  if (!scroll) return;
  let target = th, dest = $('.rs-th-head h3', th);
  if (anchor) {
    const a = $$('[data-anchor]', th).find(el => el.dataset.anchor === anchor);
    if (a) {
      const fold = a.closest('details');
      if (fold) fold.open = true;
      target = a; dest = a;
      a.classList.remove('rs-flash'); void a.offsetWidth; a.classList.add('rs-flash');
    }
  }
  target.scrollIntoView({block: 'start', behavior: smooth && !reducedMotion() ? 'smooth' : 'auto'});
  if (move && dest) dest.focus({preventScroll: true});
}
/* 实时刷新时保留：展开的折叠、数据表开关、滚动位置与键盘焦点 */
const focusables = el => $$('a[href], button, [tabindex]', el);
function captureUI(root) {
  const a = document.activeElement;
  let focus = null;
  if (a && a !== document.body && root.contains(a)) {
    const host = a.closest('[data-anchor], [data-thread], [id]');
    if (host && root.contains(host)) {
      const attr = host.hasAttribute('data-anchor') ? 'data-anchor' : host.hasAttribute('data-thread') ? 'data-thread' : 'id';
      focus = {attr, val: host.getAttribute(attr), self: host === a, i: focusables(host).indexOf(a)};
    }
  }
  return {
    folds: $$('details[data-fold]', root).filter(d => d.open).map(d => d.dataset.fold),
    tables: $$('.rs-plot[data-exp]', root).filter(p => { const t = $('.rs-plot-table', p); return t && !t.hidden; }).map(p => p.dataset.exp),
    focus, y: window.scrollY,
  };
}
function restoreUI(root, ui) {
  $$('details[data-fold]', root).forEach(d => { if (ui.folds.includes(d.dataset.fold)) d.open = true; });
  $$('.rs-plot[data-exp]', root).forEach(p => { if (ui.tables.includes(p.dataset.exp)) setTable(p, true); });
  window.scrollTo(0, ui.y);
  const f = ui.focus;
  if (!f) return;
  const host = $$(`[${f.attr}]`, root).find(x => x.getAttribute(f.attr) === f.val);
  const el = host && (f.self ? host : focusables(host)[f.i]);
  if (el && el.focus) el.focus({preventScroll: true});
}
function paint(root, d, parts) {
  unmountPlots();
  S.plotCfg = new Map();
  S.explained = false;
  const threads = d.threads || [];
  const key = (parts || [])[0];
  setHTML(root, html`
    ${pageHead('科研中心', html`${LEDE}${tip(LEDE_TIP, '什么是科研智能体')}`)}
    <div id="rsNotice"></div>
    ${threads.length > 1 ? indexBlock(threads) : ''}
    ${section('研究线', threads.length ? html`<div class="rs-threads">${threads.map((th, i) => threadBlock(th, i, key))}</div>`
      : html`<div class="panel">${emptyState('还没有研究线', '科研智能体登记假设、提交对照实验后，这里按研究问题汇总它的对照实验与结论。', 'wait')}</div>`,
      {id: 'rs-threads', note: '按研究问题汇总对照实验（科研智能体与平台组发起）与结论。结论句与平均值都由实验报告的逐种子数值计算。'})}
    <div class="rs-lower">
      ${section('会话', sessionsBlock(d.sessions || [], threads), {id: 'rs-sessions', note: '科研智能体发起的研究会话'})}
      ${section('科研额度', quotaBlock(d.ledgers || []), {id: 'rs-quota', note: '科研智能体向目标环境探测、评测时扣减的共享额度'})}
    </div>
    ${section('隔离检查与候选算法', checksBlock(d), {id: 'rs-checks'})}
    ${section('怎样开展一次研究', stepsBlock(), {id: 'rs-howto'})}`);
  mountPlots(root);
}
/** 取数并绘制；live=true 用于实时刷新：数据签名没变就不重画，重画时保留阅读状态 */
async function load(root, {live = false} = {}) {
  const my = ++S.seq;
  S.root = root;
  if (S.bound !== root) { if (S.bound) S.bound.removeEventListener('click', onClick); root.addEventListener('click', onClick); S.bound = root; }
  const d = await api.get('research');
  if (my !== S.seq) return;
  const sig = JSON.stringify(d);
  if (live && sig === S.sig) return;
  const ui = live ? captureUI(root) : null;
  S.data = d; S.sig = sig;
  paint(root, d, S.parts);
  if (ui) { focusTo(S.parts, false, false); restoreUI(root, ui); }
  else if (S.parts && S.parts.length) focusTo(S.parts, false, true, true);
}

export default {
  render(root, parts = []) {
    S.parts = parts;
    S.sig = '';
    return load(root);
  },
  update(parts) {
    S.parts = parts;
    focusTo(parts, true, true, true);
  },
  onEvents(evs) {
    if (!evs.some(e => e.type === 'run.finished')) return;
    clearTimeout(S.timer);
    S.timer = setTimeout(() => {
      const root = S.root;
      if (!root) return;
      // 刷新失败时保留当前内容，下一次事件再试
      load(root, {live: true}).catch(() => {});
    }, 1000);
  },
  destroy() {
    S.seq++;
    clearTimeout(S.timer);
    unmountPlots();
    if (S.bound) S.bound.removeEventListener('click', onClick);
    S.bound = null;
    S.root = null;
    S.data = null;
    S.sig = '';
  },
};
