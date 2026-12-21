/* 开发者工具 · 运行记录（dev.js 的分区模块；样式见 css/dev-runs.css，前缀 .runs-）
   列表：状态 / 管线 / 文字筛选（只列出数据里实际出现的取值）；运行中的行显示进度与当前步骤；事件到达后按数据签名软刷新，保留筛选、焦点与滚动。
   详情：返回 → 标题、评测结果与元信息 → 失败 → 关键指标 → 步骤（按依赖分层）→ 回放 → 评测 → 事件时间线 → 预算流水 → 产物 → 回归反馈。
   开发者区保留运行 ID、op 引用、原始键与 JSON，并在旁边给出人话；所有数字来自 /api，没有记录就写“未记录 / 尚无”，不补数。
   颜色：过程状态（运行已完成、步骤已完成）用中性 done；亮绿只表达回合通过、当前选中与校准后。
   回合未通过时按评测自带的阈值（evaluations[].thresholds）写明超出多少；误差偏大时段画成回放曲线上的浅色竖带（提示，不等于判定失败）。 */
import {api, chip, DOMAIN, emptyState, errorBox, evidence, EVIDENCE, fmt, html, icon, IMPL, metricInfo, METRICS,
  markChip, NODE_STATE, OWNER, ownerText, PIPELINE_NAME, PIPELINE_SHORT, PRINCIPAL, protocol, raw, reducedMotion, RUN_STATUS, runStatus, setHTML, SPLIT,
  staleMarks, stepName, stepState, targetName, TERMINAL, thresholdText, tip, toast} from '../core.js';
import {lineChart, toDeg} from '../charts.js';
import {C, overParts, pairEpisodes, Replay} from '../replay.js';

const LIST_LIMIT = 300;

/* ---------------------------------------------------------------- 文案（开发者区：人话 + 原始键） */
const MODE = {full: '完整运行', replay: '复跑（沿用上次输入）'};
const STATUS_ORDER = ['running', 'submitted', 'failed', 'cancelled', 'succeeded'];
/** 步骤汇总里各状态的先后（状态标记的文字与颜色取 core.stepState） */
const STATE_ORDER = ['running', 'lost', 'unknown', 'cancelling', 'failed', 'succeeded', 'resumed', 'cache_hit', 'pinned', 'pending', 'skipped', 'cancelled'];
/** 步骤人话名的最后一级兜底：core.stepName（按步骤键、再按算法）没有收录时按阶段称呼；详情里的“阶段”一行也用它 */
const STAGE = {probe_design: '设计探测动作', probe: '执行探测', diagnose: '对比响应', fit: '校准模型参数', validate: '模型检验（留出探测）',
  train: '整定控制器', evaluate: '评测', freeze: '冻结候选', mock: '硬件通信演练', data: '人类示范数据',
  interaction: '接触阶段切分', reference: '动作重定向', reference_check: '参考动作可行性检查', execute: '仿真执行', report: '技能登记',
  audit: '独立验收'};
const ACTION = {execute: '执行', pinned: '固定输入（沿用基线输出）', skip: '跳过'};
const CACHE = {miss: '未命中，需要执行', hit: '命中，可复用', disabled: '不使用缓存', 'pending-upstream': '取决于上游是否变化',
  forced: '强制重跑', auto: '自动'};
const FAIL = {invalid_input: '输入不合规', incompatible: '接口或版本不兼容', budget_exhausted: '预算用尽',
  denied: '权限不足，被拒绝', op_error: '算法运行出错', interrupted: '执行中断', cancelled: '已取消',
  integrity: '完整性校验未通过', task_failure: '任务判定未通过', unavailable: '目标或任务不可用'};
const QUOTA = {platform: '平台组额度', research: '科研额度'};
const RES = {hidden_probes: '目标环境探测', hidden_episodes: '目标环境评测回合', source_probes: '开发仿真探测'};
/** 评测登记的固定说明 → 人话（原文放在悬停提示里）；“协议为草案”一句由 task_status 生成，不再逐条重复 */
const NOTE_TEXT = {'单条参考执行；正式成功率见 bench.evaluate（多种子）': '单条参考执行；多种子的通过率见“多种子评测”步骤'};
const DRAFT_NOTE = /^协议为草案/;
/** “评测代码第 N 版”（evaluations[].code_version）的悬停说明 */
const CODE_HELP = '同一评测算法的代码按首次出现的先后编号（只计公开报告）；不同版本评测代码下的结果不是同一设置下的自然波动，不直接比较';
const PROBE_KIND = {step: '阶跃', chirp: '扫频', multisine: '多正弦', prbs: '伪随机序列', sine: '正弦', ramp: '斜坡'};
const EVENT = {
  'run.submitted': '提交运行', 'run.submit': '提交运行', 'attempt.started': '开始执行', 'attempt.interrupted': '执行中断',
  'attempt.lost': '失联', 'attempt.late_result': '迟到的结果，没有采用', 'run.recover:confirm': '人工确认作业停了',
  'job.preparing': '准备启动作业', 'job.launched': '作业启动了', 'job.attached': '接回作业', 'job.gpu': '选定显卡',
  'job.killed': '作业停了', 'job.stop_unconfirmed': '没能确认作业停没停',
  'node.started': '步骤开始', 'node.progress': '步骤进度', 'node.succeeded': '步骤完成', 'node.failed': '步骤失败',
  'node.cache_hit': '复用已有结果', 'node.skipped': '跳过', 'node.resumed': '中断后恢复',
  'artifact.created': '生成产物', 'artifact.read': '读取产物', 'budget.debit': '扣减预算', 'budget.rejected': '预算不足被拒',
  'budget.grant': '发放预算', 'probe.executed': '执行探测', 'train.started': '训练开始', 'train.finished': '训练结束',
  'run.finished': '运行结束', 'run.cancel_requested': '请求取消', 'run.resume': '恢复运行', 'run.recover': '恢复检查',
  'run.code_changed': '代码已变化', 'run.builtin_modified': '正式算法被改动', 'run.duplicate': '重复提交',
  'run.core_unregistered': '平台的代码没有登记', 'registry.core_build': '登记新的核心构建',
};
const EP_METRIC = {lag_ms: '响应滞后', rmse_rad: '跟踪误差', rmse_mcp: 'MCP 跟踪误差', rmse_pip: 'PIP 跟踪误差',
  max_err_rad: '最大误差', limit_violations: '关节越界'};
/** 未通过的判定原因 → 对应的回合指标（用来写“超过多少阈值”） */
const TERM_METRIC = {lag_exceeded: 'lag_ms', tracking_rmse_exceeded: 'rmse_rad', max_error_exceeded: 'max_err_rad',
  joint_limit_violation: 'limit_violations'};
const CAT = [['model', '物理模型预测'], ['control', '控制表现'], ['cost', '成本'], ['other', '其他']];
const MKEYS = Object.keys(METRICS);
const KEY_PRIORITY = ['control.success_rate', 'model.holdout_improvement', 'model.holdout_rmse_rad', 'control.mean_rmse_rad',
  'control.rmse_rad', 'model.fit_rmse_after_rad', 'model.residual_scale', 'model.response_rmse_rad', 'control.mean_lag_ms',
  'control.lag_ms', 'mimic.train_rmse_rad', 'reference.replay_rmse_rad', 'mock.interface_ok', 'skill.registered',
  'cost.hidden_probes', 'cost.hidden_episodes', 'cost.source_probes'];
const SERIES_COLOR = {a: '#3987e5', b: '#d95926'};

/* ---------------------------------------------------------------- 小工具 */
const isNum = fmt.isNum;
const countBy = (arr, f) => arr.reduce((m, x) => { const k = f(x); m[k] = (m[k] || 0) + 1; return m; }, {});
const groupBy = (arr, f) => { const m = new Map(); arr.forEach(x => { const k = f(x); if (!m.has(k)) m.set(k, []); m.get(k).push(x); }); return [...m]; };
const joinH = (arr, sep = '、') => arr.map((x, i) => (i ? html`${sep}${x}` : x));
const json = v => JSON.stringify(v ?? null, null, 2);
/** 百分比：全站统一取整，小于 10% 时一位小数（原值见悬停提示） */
const pct = v => (isNum(v) ? fmt.pct(v, v > 0 && v < 0.1 ? 1 : 0) : '—');
const runHref = id => '#dev/runs/' + encodeURIComponent(id);
const shortRun = id => { const m = /^run-\d{8}-\d{6}-([0-9a-z]+)$/i.exec(id || ''); return m ? m[1] : fmt.shortId(id || '', 14); };
const domainText = d => { if (!d) return '—'; const k = String(d).split('/')[0]; return DOMAIN[k] || String(d); };
const targetText = t => (!t ? '—' : t === 'source' ? DOMAIN.source : domainText(t));
/** 负责团队：团队键按 core 的 OWNER，身份按 PRINCIPAL，其余登记写法按 ownerText（只换术语）；research 是科研会话提交的运行 */
const team = x => {
  if (!x) return '—';
  if (Object.hasOwn(OWNER, x)) return OWNER[x];
  if (x === 'research') return '科研会话（提交方）';
  const p = PRINCIPAL(x);
  return p !== x ? p : ownerText(x);
};
const isLive = r => !!r && (r.status === 'running' || r.status === 'submitted');
/** 运行的证据：运行中还没登记时如实写“待登记”，不写成“未登记” */
function runEv(r) {
  const pending = !!r && !r.evidence_kind && isLive(r);
  return evidence(r && r.evidence_kind, false, pending ? {empty: `${r.status === 'submitted' ? '排队中' : '运行中'}，证据待登记`} : {});
}
const opBase = op => String(op || '').split('@')[0];
/** op 引用（等宽）：在 @ 前留换行机会，窄列里版本号整体换行，不从中间断开 */
function opCode(op) {
  if (!op) return html`<code>—</code>`;
  const s = String(op), i = s.indexOf('@');
  return i > 0 ? html`<code>${s.slice(0, i)}<wbr>${s.slice(i)}</code>` : html`<code>${s}</code>`;
}
/** 步骤人话名：core.stepName（与研发管线页同一套：先按步骤键，再按算法），没有收录时按阶段 */
const stepTitle = n => (n ? stepName(n) || STAGE[n.stage] || n.stage || '' : '');
/** 状态标记的文字已经写明实现性质（“已跑通（占位实现 / 合成数据）”）时，算法旁不再重复挂“占位实现 / 合成数据” */
const saysImpl = (n, s) => { const t = IMPL[opBase(n.op).split('.')[0]]; return !!t && s.text.includes(t); };
/** 步骤状态标记（core.stepState）：正常步骤“已完成”（中性），占位算法 / 合成数据的步骤“已跑通（…）” */
function stepChip(s) { return chip(s.kind, s.text, s.help); }
/** 占位步骤复用或恢复得到的输出：core 的状态文字仍写“已跑通（…）”（它仍是占位产物），这里另挂“复用已有结果 / 中断后恢复” */
function reuseChip(n, s) {
  if (!s.reused || !saysImpl(n, s)) return '';
  const r = stepState({state: n.state});
  return chip(r.kind, NODE_STATE[n.state] || r.text, r.help);
}
/** 时间段文字：起止相同只写一个时刻 */
const tspan = (t0, t1) => (sameVal(t0, t1) ? `${fmt.fixed(t0, 2)} s` : `${fmt.fixed(t0, 2)}–${fmt.fixed(t1, 2)} s`);
const winOf = w => (Array.isArray(w) ? {t0: w[0], t1: w[1], label: w[2], value: w[3]} : {t0: w.t0, t1: w.t1, label: w.label, value: w.value});
/** 误差偏大时段 → 回放曲线上的区段（单位秒）；who 标明是哪个控制器，tone 让叠加对比里两个控制器的区段颜色不同（charts.js band-<tone>）。
    峰值是各关节误差中较大的那个（评分时逐时刻取各关节 |误差| 的最大值），写明“单关节”，免得和“跟踪误差随时间”的均方根读数混读 */
function windowBands(ws, who = '', tone = '') {
  return (ws || []).map(winOf).filter(w => isNum(w.t0) && isNum(w.t1)).map(w => ({x0: w.t0, x1: w.t1, ...(tone ? {tone} : {}),
    label: `${who}误差偏大时段 ${tspan(w.t0, w.t1)}${isNum(w.value) ? `，单关节误差峰值 ${fmt.deg(w.value)}` : ''}（提示，不等于判定失败）`}));
}
/** 回放里关节读数的叫法：目标环境返回的读数，或仿真关节角（不说“实测”） */
const readingLabel = dom => (/^hidden/.test(String(dom || '')) ? '目标环境返回的读数' : '仿真关节角');
/** 误差偏大时段的判据：误差超过最大误差阈值一半（阈值取评测自带的 thresholds） */
function halfMaxErr(thr) {
  const t = (thr || []).find(h => h.metric === 'max_err_rad' && isNum(h.value) && h.unit === 'rad');
  return t ? fmt.deg(t.value / 2, 1) : '';
}
/** 单个回合未通过的原因：按评测自带的阈值写出超出多少，例如“响应滞后 22.1 ms，超过 20 ms 阈值”（replay.overParts 的全称写法，
    读数与阈值关系用“，”连成一句）；没有对应阈值时只写读数，判定原因不对应回合指标或读数缺失时为空 */
const overText = (x, thr) => (overParts(x, thr, {long: true, bare: true}) || []).join('，');
const sameVal = (a, b) => a === b || (isNum(a) && isNum(b) && Math.abs(a - b) <= 1e-12 * Math.max(1, Math.abs(a)));
const clock = ts => {
  const d = new Date(ts);
  if (!ts || isNaN(d)) return '—';
  const p = (n, w = 2) => String(n).padStart(w, '0');
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}.${p(d.getMilliseconds(), 3)}`;
};
const degRad = v => (isNum(v) ? html`${fmt.deg(v)}<small class="runs-rad">${fmt.n(v, 4)} rad</small>` : html`<span class="dim">未记录</span>`);
const epParse = k => { const m = /^s(\d+)-e(\d+)$/.exec(k || ''); return m ? {seed: Number(m[1]), episode: Number(m[2])} : {}; };
const bySeedEp = (a, b) => ((a.seed ?? 1e9) - (b.seed ?? 1e9)) || ((a.episode ?? 0) - (b.episode ?? 0));
const smooth = () => (reducedMotion() ? 'auto' : 'smooth');

function unitOf(key, hint) {
  const u = metricInfo(key).unit;
  if (u) return u;
  if (hint === 'rad') return 'deg';
  if (hint === 'ms') return 'ms';
  return '';
}
/** 详情里的指标值：角度同时给度与弧度，比例一位小数，滞后两位小数 */
function mval(key, v, hint) {
  if (v === null || v === undefined) return html`<span class="dim">未记录</span>`;
  if (typeof v === 'boolean') return v ? '是' : '否';
  if (!isNum(v)) return String(v);
  switch (unitOf(key, hint)) {
    case 'deg': return degRad(v);
    case 'ratio': return pct(v);
    case 'ms': return fmt.ms(v, 2);
    case 'count': return String(Math.round(v));
    case 'x': return fmt.n(v, 3) + '×';
    case 'bool': return v ? '是' : '否';
    default: return fmt.n(v, 4);
  }
}
/** 一行里的简短数值（步骤行、事件摘要） */
function mshort(key, v) {
  if (typeof v === 'boolean') return v ? '是' : '否';
  if (!isNum(v)) return v === null || v === undefined ? '未记录' : String(v);
  switch (metricInfo(key).unit) {
    case 'deg': return fmt.deg(v);
    case 'ratio': return pct(v);
    case 'ms': return fmt.ms(v, 1);
    case 'count': return String(Math.round(v));
    case 'x': return fmt.n(v, 3) + '×';
    default: return fmt.n(v);
  }
}
function implChip(op) {
  const ns = String(op || '').split('.')[0];
  if (!ns || ns === 'builtin') return '';
  return chip(ns === 'research' ? 'plan' : 'warn', IMPL[ns] || ns, ns === 'mock' ? '占位实现：只打通链路，不代表算法能力' : ns === 'fixture' ? '合成数据：只用于验证软件流程' : '');
}
function progressBar(p, node, label = '') {
  const v = isNum(p) ? Math.max(0, Math.min(100, Math.round(p * 100))) : null;
  return html`<div class="runs-prog" role="progressbar" aria-label="${label || '运行进度'}" aria-valuemin="0" aria-valuemax="100" ${v === null ? '' : raw(`aria-valuenow="${v}"`)}><b style="width:${v ?? 0}%"></b></div>
    <span class="runs-sub">${v === null ? '进度未上报' : `${v}%`}${node ? html` · 当前步骤 <code>${node}</code>` : ''}</span>`;
}
function probeName(spec, id) {
  if (!spec) return id;
  const ch = (spec.channels || []).map(c => String(c).toUpperCase()).join('+');
  return `${spec.purpose === 'holdout' ? '留出 · ' : ''}${ch ? ch + ' ' : ''}${PROBE_KIND[spec.kind] || spec.kind || ''}`.trim() || id;
}
function ledgerScope(id) {
  const s = String(id || '');
  if (s.startsWith('run:')) return {scope: '本次运行', res: s.split(':').pop()};
  if (s.startsWith('target:')) {
    const body = s.slice(7), j = body.lastIndexOf(':');
    const where = j >= 0 ? body.slice(0, j) : body, res = j >= 0 ? body.slice(j + 1) : '';
    const k = where.lastIndexOf('/');
    const tgt = k >= 0 ? where.slice(0, k) : where, who = k >= 0 ? where.slice(k + 1) : '';
    return {scope: `${tgt}${who ? ' · ' + (QUOTA[who] || who) : ''}`, res};
  }
  return {scope: s, res: s.split(':').pop()};
}
/** 打开产物抽屉：由 dev.js 提供；动态引入避免循环依赖，失败时在新窗口打开原始 JSON */
async function openArt(aid) {
  let fn = null;
  try { const m = await import('./dev.js'); fn = m && typeof m.openArtifact === 'function' ? m.openArtifact : null; } catch { fn = null; }
  if (fn) { try { await fn(aid); } catch (e) { console.error(e); toast('产物打开失败：' + ((e && e.message) || e)); } return; }
  window.open('/api/artifacts/' + encodeURIComponent(aid), '_blank', 'noopener');
}
async function copyText(t) {
  try { await navigator.clipboard.writeText(t); toast('已复制：' + t); } catch { toast('复制失败，请手动选择文本'); }
}

/* 运行标题索引（基线 / 复用来源用标题显示，不只给截断的 ID） */
const INDEX = {
  map: new Map(), at: 0, p: null,
  set(runs) { this.map = new Map((runs || []).map(r => [r.run_id, r])); this.at = Date.now(); },
  ensure() {
    if (this.map.size && Date.now() - this.at < 60000) return Promise.resolve(this.map);
    if (!this.p) this.p = api.get('runs?limit=' + LIST_LIMIT).then(r => { this.set(r.runs); return this.map; }).finally(() => { this.p = null; });
    return this.p;
  },
  title(id) { const r = this.map.get(id); return r ? r.title || '' : ''; },
};
/** 评测所用任务版本的计分时段 [起, 止]（秒，evaluations[].scoring_window_s），给叠加对比的“跟踪误差随时间”标出起计分时刻。
    那个版本没登记、服务端退回任务当前版本时（thresholds_version 与 task_version 不同）不给：不拿别的版本代替 */
function scoreWin(e) {
  const w = e && e.scoring_window_s;
  return Array.isArray(w) && w.length === 2 && w.every(isNum) && e.thresholds_version === e.task_version ? w : null;
}
function runLink(id) {
  if (!id) return '—';
  const t = INDEX.title(id);
  return html`<a class="runs-link" href="${runHref(id)}" title="${id}">${t || id}</a>${t ? html` <code class="runs-dimid">…${shortRun(id)}</code>` : ''}`;
}

/* 列表的筛选与滚动在本会话内保留（从详情返回列表时恢复） */
const LS = {status: '', pipeline: '', q: '', scroll: null, from: ''};
let current = null;

/** dev.js 调用：parts=[] 渲染列表，parts=[run_id] 渲染详情；返回 {onEvents(events), destroy()} */
export async function renderRunsSection(host, parts = [], ctx = {}) {
  if (current) { try { current.destroy(); } catch (e) { console.error(e); } current = null; }
  const id = parts && parts[0] ? String(parts[0]) : '';
  const view = id ? new RunDetail(host, id, ctx || {}) : new RunList(host, ctx || {});
  current = view;
  try { await view.render(); } catch (e) { console.error(e); if (!view.dead) setHTML(host, errorBox(e, '运行记录渲染失败')); }
  return {
    onEvents(evs) { if (view.dead) return; try { view.onEvents(Array.isArray(evs) ? evs : []); } catch (e) { console.error(e); } },
    destroy() { view.destroy(); if (current === view) current = null; },
  };
}

/* ================================================================ 列表 */
class RunList {
  constructor(host, ctx) { Object.assign(this, {host, ctx, dead: false, timer: 0, qt: 0, d: null, root: null}); }

  destroy() {
    if (this.dead) return;
    this.dead = true; clearTimeout(this.timer); clearTimeout(this.qt);
    if (this.root && this.root.isConnected) LS.scroll = {y: window.scrollY, at: Date.now()};
  }

  top() {
    return html`<header class="runs-top"><div><h2>运行记录</h2>
      <p class="runs-lede">实验库里的每一次运行：状态、所属管线、证据与成本。点一行查看步骤、评测、回放、事件、预算与产物；运行中的记录自动刷新。成本里的目标环境（参数保密的仿真，代替尚未到位的真机，不是真机）按次数扣预算。</p></div>
      <p class="runs-sum" data-x="sum" aria-live="polite"></p></header>`;
  }

  async render() {
    const back = LS.from === 'detail' && LS.scroll && Date.now() - LS.scroll.at < 600000 ? LS.scroll.y : null;
    LS.from = 'list';
    setHTML(this.host, html`<div class="runs-list">${this.top()}<p class="runs-loading">载入运行记录…</p></div>`);
    let d;
    try { d = await api.get('runs?limit=' + LIST_LIMIT); } catch (e) {
      if (this.dead) return;
      setHTML(this.host, html`<div class="runs-list">${this.top()}<div class="panel">${errorBox(e, '运行记录读取失败')}</div></div>`);
      return;
    }
    if (this.dead) return;
    this.d = d; INDEX.set(d.runs);
    setHTML(this.host, html`<div class="runs-list">${this.top()}
      <div class="runs-filters">
        <div class="seg-ctl runs-seg" role="group" aria-label="按运行状态筛选" data-x="fs"></div>
        <div class="seg-ctl runs-seg" role="group" aria-label="按管线筛选" data-x="fp"></div>
        <label class="runs-search">${icon('search')}<input type="search" data-x="q" placeholder="搜索标题、运行 ID、发起方、实验" aria-label="搜索运行" autocomplete="off" spellcheck="false"></label>
      </div>
      <div class="panel runs-tablewrap" data-x="table"></div></div>`);
    this.root = this.host.querySelector('.runs-list');
    this.root.querySelector('[data-x="q"]').value = LS.q;
    this.fill();
    this.bind();
    if (back !== null) window.scrollTo(0, back);
  }

  bind() {
    this.root.addEventListener('click', e => {
      const b = e.target.closest('[data-fs],[data-fp],[data-act]');
      if (b && this.root.contains(b)) {
        const clear = b.dataset.act === 'clear';
        if (b.dataset.fs !== undefined) LS.status = b.dataset.fs;
        else if (b.dataset.fp !== undefined) LS.pipeline = b.dataset.fp;
        else if (clear) { LS.status = ''; LS.pipeline = ''; LS.q = ''; this.root.querySelector('[data-x="q"]').value = ''; }
        this.fill();
        // “清除筛选”按钮随空状态一起消失：焦点交给搜索框，键盘用户不丢位置
        if (clear) this.root.querySelector('[data-x="q"]').focus();
        return;
      }
      const tr = e.target.closest('tr[data-run]');
      if (!tr || !this.root.contains(tr)) return;
      LS.scroll = {y: window.scrollY, at: Date.now()};       // 从详情返回时恢复列表位置
      if (!e.target.closest('a, button')) location.hash = runHref(tr.dataset.run);
    });
    const q = this.root.querySelector('[data-x="q"]');
    q.addEventListener('input', () => { clearTimeout(this.qt); this.qt = setTimeout(() => { LS.q = q.value; this.renderTable(); }, 160); });
  }

  /** 只列出数据里出现的状态 / 管线；当前选中的取值即使变成 0 条也保留，方便看出为什么表是空的 */
  fill() {
    const d = this.d, runs = d.runs || [];
    const c = d.counts || {};
    const total = Object.values(c).reduce((s, v) => s + (v || 0), 0);
    const keys = STATUS_ORDER.filter(s => c[s]).concat(Object.keys(c).filter(s => !STATUS_ORDER.includes(s) && c[s]));
    const sum = this.root.querySelector('[data-x="sum"]');
    sum.textContent = total ? `实验库共 ${total} 次运行：${keys.map(s => `${RUN_STATUS[s] || s} ${c[s]}`).join(' · ')}${runs.length < total ? `；这里列出最近 ${runs.length} 次` : ''}` : '';

    const sc = countBy(runs, r => r.status || '');
    const sts = STATUS_ORDER.filter(s => sc[s]).concat(Object.keys(sc).filter(s => !STATUS_ORDER.includes(s)));
    if (LS.status && !sts.includes(LS.status)) sts.push(LS.status);
    const pc = countBy(runs, r => r.pipeline || '-');
    const pipes = Object.keys(pc).sort((a, b) => (a === '-') - (b === '-') || a.localeCompare(b));
    if (LS.pipeline && !pipes.includes(LS.pipeline)) pipes.push(LS.pipeline);
    const btn = (attr, val, on, label, n, title = '') => html`<button type="button" ${raw(attr)}="${val}" aria-pressed="${String(!!on)}"${title ? html` title="${title}"` : ''}>${label}<span class="runs-n">${n}</span></button>`;
    this.keepFocus('fs', () => html`${btn('data-fs', '', !LS.status, '全部', runs.length)}${sts.map(s => btn('data-fs', s, LS.status === s, RUN_STATUS[s] || s, sc[s] || 0))}`);
    this.keepFocus('fp', () => html`${btn('data-fp', '', !LS.pipeline, '全部管线', runs.length)}${pipes.map(p => btn('data-fp', p, LS.pipeline === p, p === '-' ? '未标注管线' : PIPELINE_SHORT[p] || `管线 ${p}`, pc[p] || 0, PIPELINE_NAME[p] || ''))}`);
    this.renderTable();
  }

  keepFocus(key, make) {
    const box = this.root.querySelector(`[data-x="${key}"]`);
    const a = document.activeElement;
    const had = a && box.contains(a) ? (a.dataset.fs ?? a.dataset.fp) : null;
    setHTML(box, make());
    if (had !== null && had !== undefined) {
      const t = [...box.querySelectorAll('button')].find(b => (b.dataset.fs ?? b.dataset.fp) === had);
      if (t) t.focus();
    }
  }

  renderTable() {
    const box = this.root.querySelector('[data-x="table"]');
    const all = this.d.runs || [];
    const q = LS.q.trim().toLowerCase();
    const hay = r => [r.run_id, r.title, r.principal, PRINCIPAL(r.principal), r.session, r.experiment_id, r.arm,
      r.pipeline ? `${PIPELINE_SHORT[r.pipeline] || ''} ${PIPELINE_NAME[r.pipeline] || ''} 管线 ${r.pipeline}` : '', MODE[r.mode], r.mode, RUN_STATUS[r.status], r.base_run].join(' ').toLowerCase();
    const rows = all.filter(r => (!LS.status || r.status === LS.status) && (!LS.pipeline || (r.pipeline || '-') === LS.pipeline) && (!q || hay(r).includes(q)));
    const sx = box.querySelector('.tbl-scroll');
    const left = sx ? sx.scrollLeft : 0;
    // 软刷新重画表格时，键盘焦点若在某一行的标题链接上，重画后放回同一行
    const fa = document.activeElement;
    const focusRun = fa && box.contains(fa) && fa.closest('tr[data-run]') ? fa.closest('tr[data-run]').dataset.run : null;
    if (!all.length) { setHTML(box, emptyState('还没有运行记录', '平台或科研会话提交实验后，运行会自动出现在这里。')); return; }
    if (!rows.length) {
      setHTML(box, html`${emptyState('没有符合筛选条件的运行', '换一个关键词，或清除筛选。')}<div class="runs-clear"><button type="button" class="btn" data-act="clear">清除筛选</button></div>`);
      return;
    }
    setHTML(box, html`<div class="tbl-scroll"><table class="tbl runs-tbl runs-rtbl">
      <thead><tr><th>运行</th><th>状态</th><th>管线与模式</th><th>证据</th><th>发起方</th><th>成本</th><th>时间与耗时</th></tr></thead>
      <tbody>${rows.map(r => this.row(r))}</tbody></table></div>
      ${rows.length < all.length ? html`<p class="runs-foot">显示 ${rows.length} / ${all.length} 次运行</p>` : ''}`);
    const nx = box.querySelector('.tbl-scroll');
    if (nx && left) nx.scrollLeft = left;
    if (focusRun) {
      const tr = [...box.querySelectorAll('tr[data-run]')].find(x => x.dataset.run === focusRun);
      const a = tr && tr.querySelector('a.runs-title');
      if (a) a.focus({preventScroll: true});
    }
  }

  row(x) {
    const cost = x.cost || {};
    const hidden = [isNum(cost.hidden_probes) ? `探测 ${fmt.n(cost.hidden_probes)} 次` : '', isNum(cost.hidden_episodes) ? `评测 ${fmt.n(cost.hidden_episodes)} 回合` : ''].filter(Boolean);
    const live = isLive(x);
    const f = x.failure;
    // 运行中成本还在累计：写“统计中”，已有的部分数值标“目前”
    const costCell = live
      ? html`<span class="dim" title="运行结束后登记最终消耗">统计中</span>${hidden.length ? html`<span class="runs-sub">目前：目标环境 ${hidden.join(' · ')}</span>` : ''}`
      : html`${hidden.length ? html`<span>目标环境 ${hidden.join(' · ')}</span>` : html`<span class="dim" title="这次运行没有登记目标环境的探测或评测消耗">无目标环境消耗</span>`}
        ${isNum(cost.sim_seconds) ? html`<span class="runs-sub">仿真推进 ${fmt.n(cost.sim_seconds)} 秒</span>` : ''}`;
    return html`<tr class="click" data-run="${x.run_id}">
      <td data-label="运行"><div><a class="runs-title" href="${runHref(x.run_id)}">${x.title || x.run_id}</a><code class="runs-id" title="${x.run_id}">${shortRun(x.run_id)}</code></div></td>
      <td data-label="状态"><div>${runStatus(x.status)}
        ${f ? html`<span class="runs-sub runs-failnote">${FAIL[f.category] || f.category || '失败'}${f.node ? html` · <code>${f.node}</code>` : ''}</span>` : ''}
        ${x.status === 'running' ? progressBar(x.progress, x.current_node, `${x.title || x.run_id} 的进度`) : ''}</div></td>
      <td data-label="管线与模式"><div>${x.pipeline ? html`<span title="${PIPELINE_NAME[x.pipeline] || ''}">${PIPELINE_SHORT[x.pipeline] || `管线 ${x.pipeline}`}</span>` : html`<span class="dim">未标注管线</span>`}
        <span class="runs-sub">${MODE[x.mode] || x.mode || '—'}</span>
        ${x.base_run ? html`<span class="runs-sub">基线 <code title="${x.base_run}">${shortRun(x.base_run)}</code></span>` : ''}</div></td>
      <td data-label="证据"><div>${runEv(x)}</div></td>
      <td data-label="发起方"><div><span title="${x.principal || ''}">${PRINCIPAL(x.principal)}</span></div></td>
      <td data-label="成本"><div>${costCell}</div></td>
      <td data-label="时间与耗时"><div><time datetime="${x.created_at || ''}" title="${fmt.date(x.created_at)}">${fmt.ago(x.created_at)}</time>
        <span class="runs-sub">${live ? (x.started_at ? `已运行 ${fmt.dur(x.started_at, null)}` : '尚未开始') : `耗时 ${fmt.dur(x.started_at, x.ended_at)}`}</span></div></td>
    </tr>`;
  }

  onEvents(evs) {
    if (!evs.some(e => /^(run|node|attempt)\./.test(e.type || ''))) return;
    if (this.timer) return;
    this.timer = setTimeout(() => { this.timer = 0; this.refresh(); }, 1500);
  }

  async refresh() {
    let d;
    try { d = await api.get('runs?limit=' + LIST_LIMIT); } catch { return; }   // 实时刷新偶发失败：保留当前列表
    if (this.dead || !this.root || !this.root.isConnected) return;
    INDEX.set(d.runs);
    // 数据签名没变就不重画（筛选、焦点、滚动都不动）
    if (listSig(d) === listSig(this.d)) return;
    this.d = d;
    this.fill();
  }
}
/** 列表的数据签名：只取页面上显示的字段 */
function listSig(d) {
  if (!d) return '';
  return JSON.stringify([d.counts, (d.runs || []).map(r => [r.run_id, r.status, r.progress, r.current_node, r.title, r.evidence_kind,
    r.cost, r.failure, r.started_at, r.ended_at, r.principal, r.pipeline, r.mode, r.base_run])]);
}

/* ================================================================ 指标整理 */
function catOf(base) { const p = String(base).split('.')[0]; return p === 'model' || p === 'control' || p === 'cost' ? p : 'other'; }
/** 运行结果里的指标：同一指标既有“步骤/键”又有不带前缀的汇总键且数值相同时，只保留带步骤的那条 */
function collectMetrics(d) {
  const r = d.run || {}, res = r.result || {};
  const M = res.metrics || r.metrics || {};
  const U = res.metric_units || {}, EV = res.metric_evidence || {};
  const order = new Map((d.dag || []).map((n, i) => [n.id, i]));
  const keys = Object.keys(M), pref = keys.filter(k => k.includes('/'));
  const out = [];
  keys.forEach(k => {
    const i = k.lastIndexOf('/');
    const node = i >= 0 ? k.slice(0, i) : null, base = i >= 0 ? k.slice(i + 1) : k;
    if (node === null && pref.some(p => p.endsWith('/' + k) && sameVal(M[p], M[k]))) return;
    out.push({key: k, node, base, value: M[k], unit: U[k], ev: EV[k] || null, cat: catOf(base)});
  });
  const rank = e => [e.node === null ? -1 : order.has(e.node) ? order.get(e.node) : 999, MKEYS.includes(e.base) ? MKEYS.indexOf(e.base) : 999];
  out.sort((a, b) => { const x = rank(a), y = rank(b); return x[0] - y[0] || x[1] - y[1] || a.key.localeCompare(b.key); });
  return out;
}
function costTotals(r) {
  const c = r.cost || (r.result || {}).cost || {};
  const out = [];
  [['hidden_probes', 'cost.hidden_probes'], ['hidden_episodes', 'cost.hidden_episodes']].forEach(([k, base]) => {
    if (isNum(c[k])) out.push({key: 'cost.' + k, base, value: c[k], total: true});
  });
  if (isNum(c.sim_seconds)) out.push({key: 'cost.sim_seconds', base: 'sim_seconds', label: '仿真推进时长', text: `${fmt.n(c.sim_seconds)} 秒`, total: true, help: '各步骤在仿真里推进的累计时间（不是墙钟时间）'});
  if (isNum(c.wall_s)) out.push({key: 'cost.wall_s', base: 'wall_s', label: '墙钟耗时', text: `${fmt.n(c.wall_s)} 秒`, total: true});
  const tc = r.train_calls ?? (r.result || {}).train_calls;
  if (isNum(tc)) out.push({key: 'train_calls', base: 'train_calls', label: '训练调用次数', text: String(tc), total: true});
  return out;
}

/* ---------------------------------------------------------------- 回合文字 */
/** 回合称呼：单条参考执行（pair_key=single）不按“种子 · 第几回合”称呼 */
function epHead(x) {
  if (x.pair_key === 'single') return `单条执行${isNum(x.seed) ? `（种子 ${x.seed}）` : ''}`;
  return isNum(x.seed) ? `种子 ${x.seed} · 第 ${x.episode} 回合` : (x.pair_key || '回合');
}
/** 回合的一句话（悬停提示、读屏名称）：未通过时写出超出哪条阈值、超出多少 */
function epLabel(x, thr) {
  const ok = x.result === 'success';
  const m = x.metrics || {};
  const over = ok ? '' : overText(x, thr);
  const skip = over ? TERM_METRIC[x.terminal_reason] : null;     // 判定原因里已写的指标不再重复
  const bits = [];
  if (isNum(m.lag_ms) && skip !== 'lag_ms') bits.push(`响应滞后 ${fmt.ms(m.lag_ms, 1)}`);
  if (isNum(m.rmse_rad) && skip !== 'rmse_rad') bits.push(`跟踪误差 ${fmt.deg(m.rmse_rad)}`);
  if (isNum(m.max_err_rad) && skip !== 'max_err_rad') bits.push(`最大误差 ${fmt.deg(m.max_err_rad)}`);
  const w = (x.failure_windows || []).length;
  const why = ok ? '通过' : `未通过（${TERMINAL[x.terminal_reason] || x.terminal_reason || '判定原因未登记'}${over ? '：' + over : ''}）`;
  return `${epHead(x)}：${why}${bits.length ? ' · ' + bits.join(' · ') : ''}${w ? ` · 误差偏大时段 ${w} 段（提示，不等于判定失败）` : ''}`;
}
/** 评测表里的均值格：均值 ± 样本标准差，下一行给弧度原值与回合数；悬停看范围。
    离散度取服务端的 episode_stats（{n, mean, std, min, max}，样本标准差，不计基础设施失败的回合；n ≥ 2 才有 std） */
function meanCell(mean, st, unit) {
  if (!isNum(mean)) return html`<span class="dim">未记录</span>`;
  const sp = st && isNum(st.std) ? st : null;
  const deg = unit === 'deg';
  const f = v => (deg ? fmt.deg(v) : fmt.ms(v, 2));
  const title = sp ? `${sp.n} 个回合，范围 ${f(sp.min)}–${f(sp.max)}；± 为样本标准差` : '';
  return html`<span class="runs-mean" title="${title}">${f(mean)}${sp ? html`<small class="runs-pm"> ± ${f(sp.std)}</small>` : ''}</span>
    <small class="runs-rad">${deg ? `${fmt.n(mean, 4)} rad` : ''}${deg && sp ? ' · ' : ''}${sp ? `${sp.n} 回合` : ''}</small>`;
}
function epMetricsHTML(m) {
  const keys = Object.keys(m || {});
  if (!keys.length) return html`<span class="dim">没有回合指标</span>`;
  const ord = Object.keys(EP_METRIC);
  keys.sort((a, b) => (ord.includes(a) ? ord.indexOf(a) : 99) - (ord.includes(b) ? ord.indexOf(b) : 99));
  return joinH(keys.map(k => {
    const v = m[k];
    let t;
    if (/_rad$|^rmse_/.test(k) && isNum(v)) t = html`${fmt.deg(v)} <small class="dim">${fmt.n(v, 4)} rad</small>`;
    else if (k === 'lag_ms' && isNum(v)) t = fmt.ms(v, 2);
    else if (k === 'limit_violations' && isNum(v)) t = `${v} 次`;
    else t = isNum(v) ? fmt.n(v, 4) : String(v);
    return html`<span title="${k}">${EP_METRIC[k] || k} ${t}</span>`;
  }), ' · ');
}
/** 误差偏大时段（提示）：在回放曲线上画成浅色竖带，这里列出时刻与峰值；评测报告的原始标注放在悬停提示里 */
function windowsHTML(ws, thr) {
  const list = (ws || []).map(winOf).filter(w => isNum(w.t0) && isNum(w.t1));
  const half = halfMaxErr(thr);
  const help = `误差超过最大误差阈值一半${half ? `（${half}）` : ''}的连续时段，在回放曲线上画成浅色竖带，只用来提示看哪里；回合是否通过只看判定原因。`;
  return html`<p class="runs-win">误差偏大时段（提示，不等于判定失败）${tip(help)}：${list.length ? html`${joinH(list.map(w => html`<span title="${w.label ? `评测报告的标注：${w.label}` : ''}">${tspan(w.t0, w.t1)}${isNum(w.value) ? html` · 单关节误差峰值 ${fmt.deg(w.value)} <small class="dim">${fmt.n(w.value, 4)} rad</small>` : ''}</span>`), '；')}<span class="dim">（曲线上的浅色竖带）</span>` : html`<span class="dim">无</span>`}</p>`;
}

/* ================================================================ 详情 */
class RunDetail {
  constructor(host, id, ctx) {
    Object.assign(this, {host, id, ctx, dead: false, d: null, root: null, timer: 0, sig: {}, open: new Set(), srcs: [],
      tl: {map: new Map(), total: 0, more: false, known: false, loading: false, open: new Set()},
      rp: {key: null, inst: null, charts: [], ep: {}, probe: {}, tok: 0, data: null}});
  }
  q(sel) { return this.root ? this.root.querySelector(sel) : null; }

  destroy() { if (this.dead) return; this.dead = true; clearTimeout(this.timer); this.killReplay(); }

  async render() {
    LS.from = 'detail';
    const back = html`<a class="runs-back" href="#dev/runs">${icon('back')}<span>运行列表</span></a>`;
    setHTML(this.host, html`<article class="runs-detail">${back}<p class="runs-loading">载入运行详情…</p></article>`);
    let d;
    try { [d] = await Promise.all([api.get('runs/' + encodeURIComponent(this.id)), INDEX.ensure().catch(() => null)]); } catch (e) {
      if (this.dead) return;
      setHTML(this.host, html`<article class="runs-detail">${back}<div class="panel">${e && e.status === 404
        ? emptyState('运行不存在', `实验库里没有运行 ${this.id}。`) : errorBox(e, '运行详情读取失败')}</div></article>`);
      this.toTop();
      return;
    }
    if (this.dead) return;
    this.d = d;
    this.mergeEvents(d.events || [], d.events_total);
    // 分区标题可被程序聚焦（tabindex=-1）：页内跳转后焦点落到标题，Tab 从该分区继续
    const S = (key, title, note = '') => html`<section class="sec runs-sec" id="runs-s-${key}" aria-labelledby="runs-h-${key}">
      <div class="sec-head"><h3 id="runs-h-${key}" tabindex="-1">${title}</h3>${note ? html`<p class="sec-note">${note}</p>` : ''}</div><div data-x="${key}"></div></section>`;
    setHTML(this.host, html`<article class="runs-detail">${back}
      <div data-x="head"></div>
      <nav class="runs-jump" aria-label="跳到本页分区" data-x="jump"></nav>
      <div data-x="fail"></div>
      ${S('metrics', '关键指标', '运行结果登记的全部指标按类别分组；角度同时给出度与弧度，原始键见悬停提示。')}
      ${S('steps', '步骤', '按依赖分层：同一层的步骤互不依赖。点一行展开配置、输出产物与错误。')}
      ${S('replay', '回放', '轨迹、探测观测与残差；回合通过与否只看任务判定。')}
      ${S('evals', '评测', '每个评测步骤的判定结果；格子是逐回合结果，悬停看判定原因。')}
      ${S('events', '事件时间线', '最新在上，运行中实时追加；点右侧箭头看原始载荷。')}
      ${S('ledger', '预算流水', '目标环境的探测与评测回合扣减记录（扣的是次数）。')}
      ${S('arts', '产物', '这次运行生成的实验文件；点一行查看详情与血缘。')}
      ${S('fb', '回归反馈')}
    </article>`);
    this.root = this.host.querySelector('.runs-detail');
    this.bind();
    this.paint(false);
    this.toTop();
  }
  /** 从列表中部点进来时回到分区顶部（只在已经滚过时）。必须在详情内容就位后做：
      列表换成“读取中”时页面变短，浏览器会在内容变长后把旧的滚动位置还原回来 */
  toTop() {
    if (!this.host.isConnected) return;
    const y = this.host.getBoundingClientRect().top + window.scrollY - 72;
    if (window.scrollY > y + 8) window.scrollTo(0, Math.max(0, y));
  }

  bind() {
    this.root.addEventListener('click', e => {
      const t = e.target.closest('[data-act]');
      if (!t || !this.root.contains(t) || t.disabled) return;
      const a = t.dataset.act;
      if (a === 'step') this.toggleStep(t.dataset.id);
      else if (a === 'goto-step') this.gotoStep(t.dataset.id);
      else if (a === 'jump') this.jumpTo(t.dataset.to);
      else if (a === 'copy') copyText(t.dataset.val);
      else if (a === 'cancel') this.cancel(t);
      else if (a === 'art') { e.preventDefault(); openArt(t.dataset.aid); }
      else if (a === 'src') this.showSource(t.dataset.key);
      else if (a === 'ep') this.selectEpisode(t.dataset.ep);
      else if (a === 'probe') this.selectProbe(t.dataset.g);
      else if (a === 'evep') this.gotoEpisode(t.dataset.src, t.dataset.ep);
      else if (a === 'more-ev') this.loadEarlier(t);
      else if (a === 'evjson') this.toggleEvent(Number(t.dataset.g));
    });
  }

  /** 各分区按数据签名决定是否重画：软刷新时没变的分区（回放、展开的步骤、滚动位置）原样保留 */
  paint(soft) {
    const d = this.d, r = d.run || {};
    this.part('head', [r.status, r.progress, r.current_node, r.current_attempt, r.started_at, r.ended_at, r.title, r.evidence_kind,
      !!this.ctx.allowCancel, d.attempts, INDEX.title(r.base_run), (d.evaluations || []).map(e => [e.node, e.n_success, e.n_valid, e.sealed, e.domain, e.split])],
    () => this.headHTML());
    this.part('fail', [r.failure || (r.result || {}).failure || null], () => this.failHTML());
    this.part('metrics', [(r.result || {}).metrics, r.metrics, r.cost, r.train_calls, (d.evaluations || []).map(e => [e.node, e.n_success, e.n_valid, e.domain, e.split])], () => this.metricsHTML());
    this.part('steps', [d.dag, (d.evaluations || []).map(e => [e.node, e.n_success, e.n_valid])], () => this.stepsHTML());
    this.renderReplay(soft);
    this.part('evals', [d.evaluations, this.srcs.map(s => s.key)], () => this.evalsHTML());
    this.renderTimeline();
    this.part('ledger', [(d.ledger || []).length, (d.ledger || []).map(l => l.entry_id).slice(-1), ((r.plan || {}).budget || {}).checks], () => this.ledgerHTML());
    this.part('arts', [(d.artifacts || []).map(a => [a.artifact_id, a.integrity, a.stale, a.sealed])], () => this.artsHTML());
    this.part('fb', [d.feedback], () => this.fbHTML());
    this.paintJump();
  }
  paintJump() {
    const d = this.d;
    this.part('jump', [(d.dag || []).length, (d.evaluations || []).length, this.tl.total, (d.ledger || []).length,
      (d.artifacts || []).length, (d.feedback || []).length, this.srcs.length], () => this.jumpHTML());
  }
  part(key, sigData, make) {
    const s = JSON.stringify(sigData);
    if (this.sig[key] === s) return;
    this.sig[key] = s;
    const el = this.q(`[data-x="${key}"]`);
    if (!el) return;
    const scrolls = [...el.querySelectorAll('.runs-scroll, .tbl-scroll')].map(x => [x.scrollTop, x.scrollLeft]);
    setHTML(el, make());
    [...el.querySelectorAll('.runs-scroll, .tbl-scroll')].forEach((x, i) => { if (scrolls[i]) { x.scrollTop = scrolls[i][0]; x.scrollLeft = scrolls[i][1]; } });
  }

  /* ---------------- 标题与元信息 */
  /** 标题下的一行结果：各评测步骤的通过数（手机上也在首屏） */
  resultLine() {
    const d = this.d, r = d.run || {};
    const by = new Map((d.dag || []).map(n => [n.id, n]));
    const E = (d.evaluations || []).filter(e => !e.sealed && isNum(e.n_success) && isNum(e.n_valid));
    if (!E.length) return isLive(r) ? html`<p class="runs-dh-res dim">运行进行中，评测步骤完成后在这里显示通过数。</p>` : '';
    return html`<p class="runs-dh-res"><span class="dim">评测结果</span>${joinH(E.map(e => html`<span class="runs-dh-r"><span>${stepTitle(by.get(e.node)) || e.node}</span>
      <b>通过 ${e.n_success}/${e.n_valid}</b><small>${domainText(e.domain)} · ${SPLIT[e.split] || e.split || '—'}</small></span>`), '')}</p>`;
  }
  headHTML() {
    const d = this.d, r = d.run || {}, spec = d.spec || {}, plan = r.plan || {};
    const live = isLive(r);
    const canCancel = !!this.ctx.allowCancel && live;
    const cond = spec.conditions || {};
    const env = plan.env_lock || {};
    const atts = d.attempts || [];
    // 失联、还没确认停下：运行本身仍是“运行中”，要说清楚怎么回事、下一步做什么（attempts.error 里写着）
    const cur = (r.status === 'running' && atts.find(a => a.attempt === r.current_attempt)) || {};
    const envText = ['cyberstudio', 'mujoco', 'python', 'numpy', 'platform'].filter(k => env[k]).map(k => (k === 'platform' ? env[k] : `${k} ${env[k]}`)).join(' · ');
    // 目标环境在本页第一次出现：写明它是参数保密的仿真，不是真机
    const tgtNote = t => (String(t).startsWith('hidden/') ? html`<span class="runs-sub">${targetName(t)}：参数保密的仿真，代替尚未到位的真机，不是真机</span>` : '');
    const condBits = [cond.robot ? html`模型 <code>${cond.robot}</code>` : '', cond.target ? html`目标 <code>${cond.target}</code>` : '', cond.task ? html`任务 <code>${cond.task}</code>` : ''].filter(Boolean);
    return html`<header class="runs-dh">
        <div class="runs-dh-main"><h2 class="runs-h">${r.title || r.run_id || this.id}</h2>
          ${r.pipeline && PIPELINE_NAME[r.pipeline] ? html`<p class="runs-dh-sub">${PIPELINE_NAME[r.pipeline]}</p>` : ''}
          <div class="runs-dh-chips">${runStatus(r.status)}${runEv(r)}</div>
          ${['lost', 'unknown', 'cancelling'].includes(cur.status) ? html`<div class="errbox">${icon('alert')}<div><b>${RUN_STATUS[cur.status]}</b><p>${cur.error || ''}</p></div></div>`
            : r.status === 'running' ? html`<div class="runs-dh-prog">${progressBar(r.progress, r.current_node)}</div>` : ''}
          ${this.resultLine()}</div>
        ${canCancel ? html`<button type="button" class="btn runs-cancel" data-act="cancel">${icon('x')}<span>取消运行</span></button>` : ''}
      </header>
      <dl class="panel runs-meta">
        <div class="runs-wide"><dt>运行 ID</dt><dd><code>${r.run_id || this.id}</code><button type="button" class="runs-copy" data-act="copy" data-val="${r.run_id || this.id}" aria-label="复制运行 ID" title="复制运行 ID">${icon('copy')}</button></dd></div>
        <div><dt>模式</dt><dd>${MODE[r.mode] || r.mode || '—'} <code class="runs-dimid">${r.mode || ''}</code></dd></div>
        <div><dt>尝试次数</dt><dd>${isNum(r.current_attempt) ? r.current_attempt : '—'}${atts.length ? html`<span class="runs-sub">${joinH(atts.map(a => html`第 ${a.attempt} 次：${RUN_STATUS[a.status] || a.status || '—'}${a.error ? html`（${typeof a.error === 'string' ? a.error : JSON.stringify(a.error)}）` : ''}`), '；')}</span>` : ''}</dd></div>
        ${r.base_run ? html`<div class="runs-wide"><dt>基线运行</dt><dd>${runLink(r.base_run)}</dd></div>` : ''}
        ${r.experiment_id || r.arm ? html`<div class="runs-wide"><dt>所属实验 / 组 / 种子</dt><dd>${r.experiment_id ? html`<a class="runs-link" href="#dev/experiments/${encodeURIComponent(r.experiment_id)}"><code>${r.experiment_id}</code></a>` : '—'}
          <span class="runs-sub">组 <code>${r.arm || '—'}</code> · 种子 ${isNum(r.seed) ? r.seed : '—'}</span></dd></div>` : ''}
        <div><dt>发起方</dt><dd>${PRINCIPAL(r.principal)} <code class="runs-dimid">${r.principal || ''}</code></dd></div>
        <div><dt>证据</dt><dd>${runEv(r)}</dd></div>
        <div class="runs-wide"><dt>时间</dt><dd>${fmt.date(r.created_at)} 提交<span class="runs-sub">${r.started_at ? `${fmt.time(r.started_at)} 开始` : '尚未开始'}${r.ended_at ? ` → ${fmt.time(r.ended_at)} 结束` : r.started_at ? ' · 进行中' : ''}</span></dd></div>
        <div><dt>耗时</dt><dd>${r.started_at ? (r.ended_at ? fmt.dur(r.started_at, r.ended_at) : `已运行 ${fmt.dur(r.started_at, null)}`) : '—'}</dd></div>
        ${condBits.length ? html`<div class="runs-wide"><dt>运行条件</dt><dd>${joinH(condBits, ' · ')}${cond.target ? tgtNote(cond.target) : ''}</dd></div>` : ''}
        ${envText ? html`<div class="runs-wide"><dt>运行环境</dt><dd><code class="runs-dimid">${envText}</code></dd></div>` : ''}
      </dl>
      ${Object.keys(spec).length ? html`<details class="runs-raw"><summary>提交的运行规格（spec JSON）</summary><pre>${json(spec)}</pre></details>` : ''}`;
  }
  jumpHTML() {
    const d = this.d;
    const items = [['metrics', '关键指标'], ['steps', '步骤', (d.dag || []).length], ['replay', '回放', this.srcs.length],
      ['evals', '评测', (d.evaluations || []).length], ['events', '事件', this.tl.total], ['ledger', '预算流水', (d.ledger || []).length],
      ['arts', '产物', (d.artifacts || []).length], ['fb', '回归反馈', (d.feedback || []).length]];
    return html`${items.map(([k, t, n]) => html`<button type="button" data-act="jump" data-to="${k}">${t}${isNum(n) ? html`<b>${n}</b>` : ''}</button>`)}`;
  }
  /** 页内跳转：滚到分区，再把焦点移到分区标题（不再触发滚动），下一次 Tab 从该分区继续 */
  jumpTo(key) {
    const sec = this.root.querySelector('#runs-s-' + key), h = this.root.querySelector('#runs-h-' + key);
    if (!sec) return;
    sec.scrollIntoView({behavior: smooth(), block: 'start'});
    if (h) h.focus({preventScroll: true});
  }
  async cancel(btn) {
    if (!window.confirm('确定要取消这次运行吗？')) return;
    btn.disabled = true;
    try {
      const x = await api.post(`runs/${encodeURIComponent(this.id)}/cancel`);
      toast('已请求取消' + (x && x.note ? `。${x.note}` : x && x.status ? `（${RUN_STATUS[x.status] || x.status}）` : ''));
      this.schedule(400);
    } catch (e) { toast('取消失败：' + e.message); btn.disabled = false; }
  }

  /* ---------------- 失败框 */
  failHTML() {
    const r = this.d.run || {};
    const f = r.failure || (r.result || {}).failure;
    if (!f) return '';
    const fields = f.fields || [];
    const v = x => (x === undefined ? '—' : typeof x === 'string' ? x : JSON.stringify(x));
    return html`<section class="runs-fail" aria-labelledby="runs-fail-h">
      <div class="runs-fail-head">${icon('alert')}<h3 id="runs-fail-h">失败：${FAIL[f.category] || f.category || '未分类'}</h3>${f.category ? html`<code>${f.category}</code>` : ''}
        ${f.node ? html`<span>步骤 <button type="button" class="runs-linkbtn" data-act="goto-step" data-id="${f.node}"><code>${f.node}</code></button></span>` : ''}</div>
      ${f.message ? html`<p class="runs-fail-msg">${f.message}</p>` : ''}
      ${fields.length ? html`<div class="tbl-scroll"><table class="tbl runs-rtbl runs-failt"><thead><tr><th>字段</th><th>期望</th><th>收到</th><th>说明</th><th>交回</th></tr></thead>
        <tbody>${fields.map(x => html`<tr><td data-label="字段"><div><code>${x.field || '—'}</code></div></td><td data-label="期望"><div><code>${v(x.expected)}</code></div></td>
          <td data-label="收到"><div><code>${v(x.got ?? x.remaining)}</code></div></td><td data-label="说明" class="runs-span"><div>${x.message || x.note || '—'}</div></td>
          <td data-label="交回"><div>${x.return_to || x.owner ? html`${team(x.return_to || x.owner)} <code class="runs-dimid">${x.return_to || x.owner}</code>` : '—'}</div></td></tr>`)}</tbody></table></div>` : ''}
      <p class="runs-fail-to">交回对象：${f.return_to ? html`<b>${team(f.return_to)}</b> <code>${f.return_to}</code>` : html`<span class="dim">未指定</span>`}</p>
      ${f.traceback ? html`<details class="runs-raw"><summary>调用栈（末尾）</summary><pre>${f.traceback}</pre></details>` : ''}
    </section>`;
  }

  /* ---------------- 关键指标 */
  metricsHTML() {
    const d = this.d, r = d.run || {};
    const entries = collectMetrics(d);
    const evBy = new Map((d.evaluations || []).filter(e => !e.sealed).map(e => [e.node, e]));
    const groups = CAT.map(([cat, title]) => {
      let items = entries.filter(e => e.cat === cat);
      if (cat === 'control') items = items.filter(e => !(e.base === 'control.n_valid' && evBy.has(e.node) && items.some(x => x.node === e.node && x.base === 'control.success_rate')));
      if (cat === 'cost') items = costTotals(r).concat(items);
      return {cat, title, items};
    }).filter(g => g.items.length);
    if (!groups.length) {
      return html`<div class="panel">${emptyState(isLive(r) ? '指标统计中' : '尚无指标', isLive(r) ? '运行进行中，步骤完成后会登记指标；成本在运行结束时汇总。' : '这次运行没有登记任何指标。')}</div>`;
    }
    return html`<div class="runs-mgs">${groups.map(g => this.mgroupHTML(g, evBy, isLive(r)))}</div>`;
  }
  mgroupHTML(g, evBy, live = false) {
    const evKeys = [...new Set(g.items.map(e => (e.ev ? `${e.ev.kind}|${!!e.ev.fixture_lineage}` : '')))];
    const shared = g.cat !== 'cost' && evKeys.length === 1 && evKeys[0] ? g.items[0].ev : null;
    return html`<section class="panel runs-mg" aria-labelledby="runs-mg-${g.cat}">
      <header class="runs-mg-head"><h4 id="runs-mg-${g.cat}">${g.title}</h4>${shared ? evidence(shared.kind, shared.fixture_lineage) : g.cat === 'cost' && live ? html`<span class="note">统计中，运行结束时汇总</span>` : ''}</header>
      <ul class="runs-ml">${g.items.map(e => this.mrowHTML(e, g.cat !== 'cost' && !shared, evBy))}</ul></section>`;
  }
  mrowHTML(e, showEv, evBy) {
    const info = metricInfo(e.base);
    const ev = e.node ? evBy.get(e.node) : null;
    let val;
    if (e.text) val = e.text;
    else if (e.base === 'control.success_rate' && ev && isNum(ev.n_success) && isNum(ev.n_valid)) val = html`${pct(e.value)}<small class="runs-rad">${ev.n_success}/${ev.n_valid} 次</small>`;
    else val = mval(e.base, e.value, e.unit);
    const where = e.total ? '全运行合计' : e.node
      ? html`<code>${e.node}</code>${ev ? html` · ${domainText(ev.domain)} · ${SPLIT[ev.split] || ev.split || '—'}` : ''}` : '全运行';
    const title = [isNum(e.value) ? `${e.key} = ${e.value}` : e.key, e.ev && e.ev.algorithm, info.help || e.help].filter(Boolean).join('\n');
    return html`<li class="runs-m" title="${title}"><div class="runs-m-l"><span class="runs-m-label">${e.label || info.label}</span>
      <span class="runs-m-ctx">${where}${showEv ? html` ${e.ev ? evidence(e.ev.kind, e.ev.fixture_lineage) : evidence(null)}` : ''}</span></div>
      <b class="runs-m-v">${val}</b></li>`;
  }

  /* ---------------- 步骤（按依赖分层） */
  stepsHTML() {
    const dag = this.d.dag || [];
    if (!dag.length) return html`<div class="panel">${emptyState('没有步骤记录', '运行计划里没有步骤。')}</div>`;
    const by = new Map(dag.map(n => [n.id, n])), memo = new Map();
    const depth = (id, seen) => {
      if (memo.has(id)) return memo.get(id);
      if (seen.has(id)) return 0;
      seen.add(id);
      const ds = ((by.get(id) || {}).deps || []).filter(x => by.has(x)).map(x => depth(x, seen));
      seen.delete(id);
      const v = ds.length ? Math.max(...ds) + 1 : 0;
      memo.set(id, v);
      return v;
    };
    const layers = [];
    dag.forEach(n => { const k = depth(n.id, new Set()); (layers[k] = layers[k] || []).push(n); });
    const L = layers.filter(Boolean);
    const evBy = new Map((this.d.evaluations || []).filter(e => !e.sealed).map(e => [e.node, e]));
    // 汇总按显示出来的状态标记计数（“已完成”与“已跑通（占位实现）”分开数）；占位步骤里复用 / 恢复得到输出的另计
    const tally = new Map(), reuse = new Map();
    dag.forEach(n => {
      const s = stepState(n), k = `${s.kind}|${s.text}`;
      const i = STATE_ORDER.indexOf(n.state), rank = (i < 0 ? 99 : i) + (saysImpl(n, s) ? 0.5 : 0);
      const t = tally.get(k) || {s, count: 0, rank};
      t.count++; t.rank = Math.min(t.rank, rank);
      tally.set(k, t);
      if (reuseChip(n, s)) { const r = reuse.get(n.state) || {n, s, count: 0}; r.count++; reuse.set(n.state, r); }
    });
    const groups = [...tally.values()].sort((a, b) => a.rank - b.rank);
    // 状态文字较长时加宽状态列，标记不换行：“已跑通（占位实现）”加宽一档，“固定输入（沿用基线输出）”“已完成（中断后恢复）”再加宽一档
    const longest = Math.max(...groups.map(g => g.s.text.length));
    const wide = longest > 9 ? ' runs-steps-xwide' : longest > 6 ? ' runs-steps-wide' : '';
    return html`<div class="panel runs-steps${wide}">
      <p class="runs-steps-sum">${dag.length} 个步骤，${L.length} 层：${groups.map(g => html`<span class="runs-steps-g">${stepChip(g.s)}<span class="runs-n">${g.count}</span></span>`)}${[...reuse.values()].map((r, i) => html`<span class="runs-steps-g">${i ? '' : html`<span class="runs-steps-of">其中</span>`}${reuseChip(r.n, r.s)}<span class="runs-n">${r.count}</span></span>`)}</p>
      ${L.map((nodes, i) => html`<div class="runs-layer"><div class="runs-layer-h"><b>第 ${i + 1} 层</b>${i === 0 ? html`<span>无前置步骤</span>` : ''}</div>
        <ol class="runs-step-list">${nodes.map(n => this.stepHTML(n, evBy))}</ol></div>`)}
    </div>`;
  }
  keyMetrics(n, evBy) {
    const m = n.metrics || {};
    const keys = Object.keys(m).sort((a, b) => (KEY_PRIORITY.includes(a) ? KEY_PRIORITY.indexOf(a) : 99) - (KEY_PRIORITY.includes(b) ? KEY_PRIORITY.indexOf(b) : 99)).slice(0, 2);
    const ev = evBy.get(n.id);
    return joinH(keys.map(k => {
      const v = k === 'control.success_rate' && ev && isNum(ev.n_success) && isNum(ev.n_valid) ? `${ev.n_success}/${ev.n_valid}（${pct(m[k])}）` : mshort(k, m[k]);
      return html`<span title="${k}">${k === 'control.success_rate' ? '通过' : metricInfo(k).label} <b>${v}</b></span>`;
    }), ' · ');
  }
  stepHTML(n, evBy) {
    const open = this.open.has(n.id);
    const deps = n.deps || [];
    const st = stepState(n);
    return html`<li class="runs-step runs-st-${n.state}" data-step="${n.id}">
      <button type="button" class="runs-step-row" data-act="step" data-id="${n.id}" aria-expanded="${String(open)}">
        <span class="runs-step-st">${stepChip(st)}${reuseChip(n, st)}</span>
        <span class="runs-step-name"><b>${stepTitle(n) || n.id}</b><code>${n.id}</code></span>
        <span class="runs-step-op">${opCode(n.op)}${saysImpl(n, st) ? '' : implChip(n.op)}</span>
        <span class="runs-step-km">${this.keyMetrics(n, evBy)}</span>
        <span class="runs-step-deps">${deps.length ? html`<span class="dim">依赖</span> ${joinH(deps.map(x => html`<code>${x}</code>`), '、')}` : html`<span class="dim">无依赖</span>`}</span>
        <span class="runs-step-dur">${n.started_at ? fmt.dur(n.started_at, n.ended_at) : '—'}</span>
        ${icon(open ? 'chevronDown' : 'chevron', 'runs-chev')}
      </button>
      <div class="runs-step-d" ${open ? '' : raw('hidden')}>${open ? this.stepDetailHTML(n) : ''}</div>
    </li>`;
  }
  stepDetailHTML(n) {
    const outs = Object.entries(n.outputs || {});
    const info = n.outputs_info || {};
    const mk = Object.keys(n.metrics || {});
    const reused = String(n.reused_from || '');
    const [rid, rnode] = reused.split('#');
    const st = stepState(n);
    return html`<div class="runs-step-dgrid">
      <dl class="runs-kv">
        <div><dt>算法</dt><dd>${opCode(n.op)} ${implChip(n.op)}</dd></div>
        <div><dt>动作</dt><dd>${ACTION[n.action] || n.action || '—'} <code class="runs-dimid">${n.action || ''}</code></dd></div>
        <div><dt>缓存计划</dt><dd>${n.cache ? html`${CACHE[n.cache] || n.cache} <code class="runs-dimid">${n.cache}</code>` : '—'}</dd></div>
        <div><dt>状态</dt><dd>${st.text}${reuseChip(n, st) ? ` · ${NODE_STATE[n.state] || n.state}` : ''} <code class="runs-dimid">${n.state}</code>${isNum(n.attempt) ? ` · 第 ${n.attempt} 次尝试` : ''}</dd></div>
        <div><dt>阶段</dt><dd>${STAGE[n.stage] || n.stage || '—'} <code class="runs-dimid">${n.stage || ''}</code></dd></div>
        <div><dt>时间</dt><dd>${n.started_at ? `${fmt.time(n.started_at)} → ${n.ended_at ? fmt.time(n.ended_at) : '进行中'} · ${fmt.dur(n.started_at, n.ended_at)}` : '未开始'}</dd></div>
        ${reused ? html`<div><dt>复用自</dt><dd>${rid === this.id ? '本次运行中断前的尝试' : runLink(rid)}${rnode ? html` 的 <code>${rnode}</code>` : ''}</dd></div>` : ''}
      </dl>
      <div class="runs-step-block"><h4>输出产物</h4>${outs.length ? html`<ul class="runs-outs">${outs.map(([name, aid]) => {
        const x = info[name] || {};
        const body = x.sealed ? chip('plan', '封存', `${x.kind || '产物'}：只有独立评测角色能读取，面板不读取`)
          : x.missing ? chip('bad', '产物缺失', String(aid))
          : html`<button type="button" class="runs-artbtn" data-act="art" data-aid="${aid}">${x.kind || '产物'} <code>${aid}</code></button>`;
        return html`<li><code class="runs-dimid">${name}</code><span aria-hidden="true">→</span>${body}</li>`;
      })}</ul>` : html`<p class="dim">没有输出</p>`}</div>
      ${mk.length ? html`<div class="runs-step-block"><h4>指标</h4><ul class="runs-outs">${mk.map(k => html`<li title="${k}"><span>${metricInfo(k).label}</span><b>${mval(k, n.metrics[k])}</b></li>`)}</ul></div>` : ''}
      <div class="runs-step-block runs-step-cfg"><h4>配置</h4><pre>${json(n.config || {})}</pre></div>
      ${n.error ? html`<div class="runs-step-block runs-step-err"><h4>错误</h4><pre>${typeof n.error === 'string' ? n.error : json(n.error)}</pre></div>` : ''}
    </div>`;
  }
  toggleStep(id, force) {
    const li = [...this.root.querySelectorAll('[data-step]')].find(x => x.dataset.step === id);
    if (!li) return;
    const n = (this.d.dag || []).find(x => x.id === id);
    const open = force ?? !this.open.has(id);
    if (open) this.open.add(id); else this.open.delete(id);
    const btn = li.querySelector('.runs-step-row'), box = li.querySelector('.runs-step-d');
    btn.setAttribute('aria-expanded', String(open));
    const chev = btn.querySelector('.runs-chev');
    if (chev) chev.outerHTML = String(icon(open ? 'chevronDown' : 'chevron', 'runs-chev'));
    if (open && n) setHTML(box, this.stepDetailHTML(n));
    box.hidden = !open;
    return li;
  }
  gotoStep(id) {
    const li = this.toggleStep(id, true);
    if (li) { li.scrollIntoView({behavior: smooth(), block: 'center'}); li.querySelector('.runs-step-row').focus({preventScroll: true}); }
  }

  /* ---------------- 回放 */
  replaySources() {
    const d = this.d, P = d.playable || [];
    const E = (d.evaluations || []).filter(e => !e.sealed && !e.unavailable);
    const evalOf = node => E.find(e => e.node === node);
    const tgt = a => (a.summary || {}).target;
    const sameProbes = (a, b) => JSON.stringify((a.summary || {}).probe_ids || []) === JSON.stringify((b.summary || {}).probe_ids || []);
    const out = [];
    const bundles = P.filter(a => a.kind === 'TrajectoryBundle');
    const nb = bundles.find(a => a.node === 'eval_nominal'), fb = bundles.find(a => a.node === 'eval_fit');
    // 叠加对比要靠两份评测报告给出逐回合结果；任一份封存或损坏时只提供单独回放
    const evB = evalOf('eval_nominal'), evA = evalOf('eval_fit');
    if (nb && fb && evB && evA) out.push({key: 'cmp', kind: 'compare', label: '同一回合：校准前 vs 校准后', before: nb, after: fb, evB, evA});
    P.filter(a => a.kind === 'Trajectory').forEach(tr => {
      const fr = P.find(a => a.kind === 'RenderFrames' && a.node === tr.node);
      const ev = E.find(e => (e.episodes || []).some(x => x.trajectory_artifact === tr.artifact_id));
      out.push({key: 'tr:' + tr.artifact_id, kind: 'traj', label: `执行轨迹 · ${tr.node}`, art: tr, frames: fr || null, ev});
    });
    bundles.forEach(b => out.push({key: 'tb:' + b.artifact_id, kind: 'bundle', label: `评测回合 · ${b.node}`, art: b, ev: evalOf(b.node)}));
    const obs = P.filter(a => a.kind === 'ObservationSet'), used = new Set();
    obs.filter(o => tgt(o) === 'source').forEach(a => {
      const b = obs.find(o => o !== a && !used.has(o.artifact_id) && tgt(o) && tgt(o) !== 'source' && sameProbes(a, o));
      if (b) { used.add(a.artifact_id); used.add(b.artifact_id); out.push({key: `op:${a.artifact_id}:${b.artifact_id}`, kind: 'obspair', label: '开发仿真 vs 目标环境', a, b}); }
    });
    obs.filter(o => !used.has(o.artifact_id)).forEach(o => out.push({key: 'ob:' + o.artifact_id, kind: 'obs', label: `观测 · ${o.node}`, a: o}));
    P.filter(a => a.kind === 'Residuals').forEach(x => out.push({key: 'rs:' + x.artifact_id, kind: 'resid', label: `残差 · ${x.node}`, a: x}));
    return out;
  }
  srcKeyFor(aid) {
    if (!aid) return null;
    const s = this.srcs.find(x => x.key === 'tb:' + aid || x.key === 'tr:' + aid);
    return s ? s.key : null;
  }
  renderReplay(soft) {
    const srcs = this.replaySources();
    const sig = JSON.stringify([srcs.map(s => s.key), (this.d.evaluations || []).map(e => [e.node, (e.episodes || []).length])]);
    if (soft && sig === this.sig.replay) return;
    this.sig.replay = sig;
    this.srcs = srcs;
    const box = this.q('[data-x="replay"]');
    if (!srcs.length) { this.killReplay(); this.rp.key = null; setHTML(box, this.noReplayHTML()); return; }
    const keep = !!this.rp.key && srcs.some(s => s.key === this.rp.key);
    const key = keep ? this.rp.key : (srcs.find(s => s.kind === 'compare') || srcs.find(s => s.kind === 'traj' && s.frames) || srcs[0]).key;
    if (soft && keep && box.querySelector('[data-x="stage"]')) { setHTML(box.querySelector('.runs-src'), this.srcButtons(key)); return; }
    setHTML(box, html`<div class="panel runs-rp">
      <div class="runs-src" role="group" aria-label="回放来源">${this.srcButtons(key)}</div>
      <p class="runs-rp-desc" data-x="rpdesc"></p>
      <div class="runs-rp-stage" data-x="stage"></div>
      <div class="runs-rp-side" data-x="side"></div></div>`);
    this.showSource(key);
  }
  srcButtons(key) {
    return html`${this.srcs.map(s => html`<button type="button" data-act="src" data-key="${s.key}" aria-pressed="${String(s.key === key)}">${s.label}</button>`)}`;
  }
  noReplayHTML() {
    const dag = this.d.dag || [];
    const reused = [...new Set(dag.filter(n => n.state === 'cache_hit' && n.reused_from).map(n => String(n.reused_from).split('#')[0]))];
    const base = (this.d.run || {}).base_run;
    const allReused = dag.length && dag.every(n => n.state === 'cache_hit' || n.state === 'pinned');
    const runs = [...new Set([base, ...reused].filter(Boolean))];
    const bad = (this.d.artifacts || []).filter(a => a.integrity && a.integrity.ok === false).length;
    const body = allReused || (!(this.d.artifacts || []).length && runs.length)
      ? html`这次运行没有生成新的轨迹或观测：步骤都沿用了已有结果（固定输入 / 复用已有结果）。${runs.length ? html`可以到原运行查看回放：${joinH(runs.map(id => runLink(id)), '；')}` : ''}`
      : bad ? `有 ${bad} 个产物文件缺失或损坏，无法回放。` : '这次运行没有生成轨迹、探测观测或残差数据。';
    return html`<div class="panel runs-none">${icon('info')}<p>${body}</p></div>`;
  }
  killReplay() {
    this.rp.tok++;
    if (this.rp.inst) { try { this.rp.inst.destroy(); } catch (e) { console.error(e); } }
    this.rp.charts.forEach(c => { try { c.destroy(); } catch (e) { console.error(e); } });
    this.rp.inst = null; this.rp.charts = []; this.rp.data = null;
  }
  showSource(key) {
    const s = this.srcs.find(x => x.key === key) || this.srcs[0];
    if (!s) return;
    this.killReplay();
    this.rp.key = s.key;
    this.root.querySelectorAll('.runs-src [data-act="src"]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.key === s.key)));
    const stage = this.q('[data-x="stage"]'), side = this.q('[data-x="side"]');
    if (!stage) return;
    stage.className = 'runs-rp-stage';
    stage.innerHTML = '';
    setHTML(side, '');
    setHTML(this.q('[data-x="rpdesc"]'), this.srcDesc(s));
    const robot = ((this.d.spec || {}).conditions || {}).robot;
    // 误差偏大时段画成曲线上的浅色竖带（Replay 的 bands，按回合取）；没有画面的回放不占画面栏（replay.js 自己处理）
    if (s.kind === 'compare') {
      const eps = pairEpisodes(s.evB, s.evA), byKey = new Map(eps.map(p => [p.key, p]));
      setHTML(side, this.cmpNoteHTML(s, eps));
      // 两次评测用的是同一套阈值、同一个计分时段时才交给回放：回合列表写成“滞后 22.1 ms，超过 20 ms 阈值”，
      // “跟踪误差随时间”（Replay 默认画在关节曲线下）标出起计分时刻，起步段的误差尖峰不被读成评测结果
      const same = (a, b) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
      const win = scoreWin(s.evB);
      this.rp.inst = new Replay(stage, {mode: 'compare', before: {aid: s.before.artifact_id, label: '校准前控制器'},
        after: {aid: s.after.artifact_id, label: '校准后控制器'}, episodes: eps, height: 150,
        thresholds: same(s.evB.thresholds, s.evA.thresholds) && s.evB.thresholds ? s.evB.thresholds : undefined,
        scoreWindow: win && same(win, scoreWin(s.evA)) ? win : undefined,
        // 两个控制器的误差偏大时段用不同颜色（charts.js band-before / band-after），关节图与误差图都画
        bands: name => { const p = byKey.get(name) || {}; return [...windowBands((p.before || {}).failure_windows, '校准前控制器 · ', 'before'), ...windowBands((p.after || {}).failure_windows, '校准后控制器 · ', 'after')]; },
        // 显示的回合确定或切换后（载入后的首个回合也算）把本回合的误差偏大时段写到说明里
        onEpisode: key => this.cmpEpisode(byKey.get(key))});
    } else if (s.kind === 'traj') {
      const ep = s.ev && (s.ev.episodes || []).find(x => x.trajectory_artifact === s.art.artifact_id);
      const x = s.art.summary || {};
      this.rp.inst = new Replay(stage, {mode: 'track', traj: s.art.artifact_id, frames: s.frames ? s.frames.artifact_id : null,
        frameLabel: `${robot ? robot + ' · ' : ''}MuJoCo 仿真`, height: 150, measuredLabel: readingLabel(x.target || x.domain),
        bands: () => windowBands(ep && ep.failure_windows)});
      if (ep) setHTML(side, html`<div data-x="epinfo">${this.epInfoHTML(ep, s.ev)}</div>`);
    } else if (s.kind === 'bundle') this.showBundle(s);
    else this.showSeries(s);
  }
  /** 叠加对比的说明：浅色竖带的含义、两个控制器各有几个回合出现误差偏大时段；当前回合的时段由 cmpEpisode 填写 */
  cmpNoteHTML(s, eps) {
    const half = halfMaxErr(s.evB.thresholds || s.evA.thresholds);
    const has = k => eps.filter(p => ((p[k] || {}).failure_windows || []).length).length;
    const nb = has('before'), na = has('after');
    return html`<div class="runs-win runs-win-note">${icon('info')}<div>
      <p>曲线上的浅色竖带是误差偏大时段：误差超过最大误差阈值一半${half ? `（${half}）` : ''}的连续时段，只是提示，不等于判定失败；回合是否通过只看判定结果。${nb || na
        ? `两次评测中出现这类时段的回合：校准前控制器 ${nb} / ${eps.filter(p => p.before).length} 个，校准后控制器 ${na} / ${eps.filter(p => p.after).length} 个${nb && na ? '（校准前控制器的时段为琥珀色，校准后控制器的为浅蓝色虚线框）' : ''}。` : '两次评测的回合里都没有这类时段。'}</p>
      <p data-x="cmpcur" aria-live="polite"></p></div></div>`;
  }
  /** 当前叠加回合的误差偏大时段（两个控制器分开写）；由 Replay 的 onEpisode 在回合确定或切换后调用（回合没变时它不重复调用） */
  cmpEpisode(p) {
    const el = this.q('[data-x="cmpcur"]');
    if (!el) return;
    if (!p) { setHTML(el, ''); return; }
    const part = (k, who) => {
      const ws = ((p[k] || {}).failure_windows || []).map(winOf).filter(w => isNum(w.t0) && isNum(w.t1));
      return `${who}${ws.length ? ws.map(w => `${tspan(w.t0, w.t1)}${isNum(w.value) ? `（单关节误差峰值 ${fmt.deg(w.value)}）` : ''}`).join('、') : '无'}`;
    };
    setHTML(el, html`<b>${p.label}</b>：${part('before', '校准前控制器 ')}；${part('after', '校准后控制器 ')}。`);
  }
  srcDesc(s) {
    const sum = a => (a && a.summary) || {};
    if (s.kind === 'compare') return html`同一目标环境、同一回合上叠加两次评测中目标环境返回的关节角读数：<b>校准前控制器</b>（<code>${s.before.node}</code>，灰）与<b>校准后控制器</b>（<code>${s.after.node}</code>，亮绿），虚线为目标轨迹。只有两次评测都保存了轨迹的回合可以叠加。`;
    if (s.kind === 'traj') {
      const x = sum(s.art);
      return html`<code>${s.art.node}</code> 的执行轨迹（${targetText(x.target || x.domain)}${isNum(x.n) ? `，${x.n} 个采样点` : ''}）${s.frames ? '，带 MuJoCo 渲染画面' : '；这次执行没有渲染画面'}。${x.controller ? html`控制器 <code>${x.controller}</code>。` : ''}`;
    }
    if (s.kind === 'bundle') {
      const x = sum(s.art), saved = this.savedSet(s), n = s.ev ? (s.ev.episodes || []).length : null;
      return html`评测 <code>${s.art.node}</code> 在${domainText(x.domain)}中的回合轨迹；轨迹包保存了 ${saved.size}${isNum(n) ? ` / ${n}` : ''} 个回合。${x.domain === 'hidden' ? '目标环境只回传关节读数，没有画面。' : '评测回合没有渲染画面。'}`;
    }
    if (s.kind === 'obspair') {
      const n = (sum(s.a).probe_ids || []).length;
      return html`同一组 ${n} 段探测输入下，${DOMAIN.source}（参数公开）与${DOMAIN.hidden}（参数保密的仿真 <code>${sum(s.b).target}</code>）的关节响应；两者的差异就是需要校准的部分。`;
    }
    if (s.kind === 'obs') {
      const x = sum(s.a);
      return html`<code>${s.a.node}</code>：${targetText(x.target)}${x.target && x.target !== 'source' ? html`（<code>${x.target}</code>）` : ''}对 ${(x.probe_ids || []).length} 段探测输入的关节响应。`;
    }
    return html`<code>${s.a.node}</code> 的残差：同一探测输入下两支观测逐时刻的关节角之差（载入后标明是哪两支）。`;
  }
  savedSet(s) {
    const aid = s.art.artifact_id;
    const fromEv = s.ev ? (s.ev.episodes || []).filter(x => x.trajectory_artifact === aid).map(x => x.pair_key) : [];
    return new Set(fromEv.length ? fromEv : ((s.art.summary || {}).pair_keys || []));
  }
  bundleEpisodes(s) {
    const saved = this.savedSet(s);
    const eps = s.ev && (s.ev.episodes || []).length ? s.ev.episodes.slice() : [...saved].map(k => ({pair_key: k, ...epParse(k)}));
    return {eps: eps.sort(bySeedEp), saved};
  }
  showBundle(s) {
    const stage = this.q('[data-x="stage"]'), side = this.q('[data-x="side"]');
    const {eps, saved} = this.bundleEpisodes(s);
    let sel = this.rp.ep[s.key];
    if (!sel || !saved.has(sel)) { const f = eps.find(x => saved.has(x.pair_key)); sel = f ? f.pair_key : [...saved][0]; }
    if (!sel) { setHTML(stage, emptyState('这个轨迹包没有保存任何回合')); return; }
    this.rp.ep[s.key] = sel;
    const byKey = new Map(eps.map(x => [x.pair_key, x]));
    this.rp.inst = new Replay(stage, {mode: 'track', traj: s.art.artifact_id, group: sel, height: 150,
      measuredLabel: readingLabel((s.art.summary || {}).domain || (s.ev || {}).domain),
      bands: name => windowBands((byKey.get(name) || {}).failure_windows)});
    setHTML(side, this.epPickerHTML(s, eps, saved, sel));
  }
  /** 切换回合：回放组件不重建（setGroup），回合按钮原地更新按下状态，焦点留在原按钮上 */
  selectEpisode(key) {
    const s = this.srcs.find(x => x.key === this.rp.key);
    if (!s || s.kind !== 'bundle' || this.rp.ep[s.key] === key) return;
    const {eps, saved} = this.bundleEpisodes(s);
    if (!saved.has(key)) return;
    this.rp.ep[s.key] = key;
    if (this.rp.inst && typeof this.rp.inst.setGroup === 'function') this.rp.inst.setGroup(key);
    else { this.killReplay(); this.rp.key = s.key; this.showBundle(s); return; }
    this.root.querySelectorAll('.runs-epb').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.ep === key)));
    const cur = eps.find(x => x.pair_key === key);
    setHTML(this.q('[data-x="epinfo"]'), cur ? this.epInfoHTML(cur, s.ev) : '');
  }
  /** 评测表里点回合格：切到对应回放与回合，滚到回放区并把焦点移到回放标题 */
  gotoEpisode(srcKey, ep) {
    if (!srcKey) return;
    if (srcKey.startsWith('tb:') && ep && this.rp.key === srcKey) this.selectEpisode(ep);
    else {
      if (srcKey.startsWith('tb:') && ep) this.rp.ep[srcKey] = ep;
      if (this.rp.key !== srcKey) this.showSource(srcKey);
    }
    this.jumpTo('replay');
  }
  epPickerHTML(s, eps, saved, sel) {
    const cur = eps.find(x => x.pair_key === sel);
    const thr = (s.ev && s.ev.thresholds) || [];
    const seeds = groupBy(eps, x => (isNum(x.seed) ? x.seed : '—'));
    return html`<div class="runs-eps">
      <div class="runs-eps-head"><b>选择回合</b><span class="note">${eps.every(x => saved.has(x.pair_key))
        ? `${eps.length} 个回合都保存了轨迹。` : `${saved.size} / ${eps.length} 个回合保存了轨迹；虚线框的回合没有保存，不能回放。`}</span></div>
      ${seeds.map(([seed, list]) => html`<div class="runs-eps-row"><span class="runs-eps-seed" aria-hidden="true">种子 ${seed}</span><div class="runs-eps-list" role="group" aria-label="种子 ${seed} 的回合">${list.map(x => {
        const can = saved.has(x.pair_key);
        const hasRes = !!x.result;
        const ok = x.result === 'success';
        return html`<button type="button" class="runs-epb ${hasRes ? (ok ? 'ok' : 'bad') : ''} ${can ? '' : 'nosave'}" data-act="ep" data-ep="${x.pair_key}" aria-pressed="${String(x.pair_key === sel)}" ${can ? '' : raw('disabled')}
          title="${hasRes ? epLabel(x, thr) : x.pair_key}${can ? '' : '（未保存轨迹）'}">${hasRes ? icon(ok ? 'check' : 'x') : ''}<span>第 ${x.episode ?? '—'} 回合</span>${hasRes ? html`<small>${ok ? '通过' : TERMINAL[x.terminal_reason] || x.terminal_reason || '未通过'}</small>` : ''}</button>`;
      })}</div></div>`)}
      <div data-x="epinfo" aria-live="polite">${cur ? this.epInfoHTML(cur, s.ev) : ''}</div>
    </div>`;
  }
  /** 所选回合的判定：未通过时按评测自带的阈值写出超出多少；误差偏大时段单列为提示 */
  epInfoHTML(x, evl) {
    if (!x.result) return html`<div class="runs-epinfo"><p class="dim">评测报告里没有这个回合的判定记录。</p></div>`;
    const ok = x.result === 'success';
    const thr = (evl && evl.thresholds) || [];
    const over = ok ? '' : overText(x, thr);
    return html`<div class="runs-epinfo">
      <p class="runs-epinfo-h"><b>${epHead(x)}</b>${ok ? chip('ok', '通过') : chip('bad', '未通过')}
        <span>${ok ? '各项阈值都满足' : html`判定原因：${TERMINAL[x.terminal_reason] || x.terminal_reason || '未登记'}${over ? `（${over}）` : ''}`}</span>${x.terminal_reason ? html`<code class="runs-dimid">${x.terminal_reason}</code>` : ''}
        ${evl ? html`<span class="dim">· 评测 <code>${evl.node}</code>，${domainText(evl.domain)} · ${SPLIT[evl.split] || evl.split || '—'}</span>` : ''}</p>
      <p class="runs-epm">${epMetricsHTML(x.metrics)}</p>
      ${windowsHTML(x.failure_windows, thr)}
    </div>`;
  }
  async showSeries(s) {
    const tok = ++this.rp.tok;
    const stage = this.q('[data-x="stage"]');
    setHTML(stage, html`<p class="runs-loading">载入数据…</p>`);
    let A, B = null;
    try { [A, B] = await Promise.all([api.series(s.a.artifact_id), s.b ? api.series(s.b.artifact_id) : Promise.resolve(null)]); } catch (e) {
      if (tok !== this.rp.tok || this.dead) return;
      setHTML(stage, errorBox(e, '数据读取失败'));
      return;
    }
    if (tok !== this.rp.tok || this.dead) return;
    const gl = g => g.label || g.name;
    let groups = (A.groups || []).map(g => ({key: gl(g), a: g, b: B ? (B.groups || []).find(x => gl(x) === gl(g)) : null}));
    if (B) groups = groups.filter(g => g.b);
    if (!groups.length) { setHTML(stage, emptyState('没有可画的探测分组', B ? '两支观测没有相同的探测，无法同输入对比。' : '产物里没有时间序列。')); return; }
    if (s.kind === 'resid' && A.residual_of) {
      const ro = A.residual_of;
      setHTML(this.q('[data-x="rpdesc"]'), html`残差 = ${targetText(ro.b.target)}（<code>${ro.b.node}</code>）− ${targetText(ro.a.target)}（<code>${ro.a.node}</code>）：同一探测输入下逐时刻的关节角之差。`);
    }
    this.rp.data = {s, groups};
    const cur = this.rp.probe[s.key] && groups.some(g => g.key === this.rp.probe[s.key]) ? this.rp.probe[s.key] : groups[0].key;
    this.rp.probe[s.key] = cur;
    setHTML(stage, html`<div class="runs-probes" role="group" aria-label="探测分组">${groups.map(g => html`<button type="button" data-act="probe" data-g="${g.key}" aria-pressed="${String(g.key === cur)}">${probeName(this.probeSpec(g.key), g.key)}<code>${g.key}</code></button>`)}</div>
      <div class="runs-obs" data-x="obs"></div>`);
    this.drawSeries();
  }
  probeSpec(id) {
    for (const a of this.d.playable || []) {
      const p = ((a.summary || {}).probes || []).find(x => x.probe_id === id);
      if (p) return p;
    }
    return null;
  }
  selectProbe(g) {
    const R = this.rp.data;
    if (!R || this.rp.probe[R.s.key] === g) return;
    this.rp.probe[R.s.key] = g;
    this.root.querySelectorAll('.runs-probes [data-act="probe"]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.g === g)));
    this.drawSeries();
  }
  drawSeries() {
    const R = this.rp.data;
    if (!R) return;
    const {s, groups} = R;
    const g = groups.find(x => x.key === this.rp.probe[s.key]) || groups[0];
    const box = this.q('[data-x="obs"]');
    this.rp.charts.forEach(c => c.destroy());
    this.rp.charts = [];
    box.innerHTML = '';
    const get = (grp, key, ch) => { const x = grp && grp.series.find(v => v.key === key && v.channel === ch); return x ? x.values : null; };
    // 纵轴由 charts.js 自己向外取整（首末刻度包住全部数据）；准线在两张图之间联动，离开后停在当前时刻。
    // 刻度用简洁写法（20°、22.5°），悬停读数与数据表统一两位小数（逐点文字 labels）
    const base = {height: 160, yFormat: v => fmt.n(v, 3) + '°', xFormat: v => fmt.n(v) + ' s', tipX: v => `t = ${v.toFixed(2)} s`, xTitle: '时间（s）', stickyCursor: true};
    const deg2 = vals => vals.map(v => (isNum(v) ? fmt.fixed(v, 2) + '°' : null));
    const add = (title, series, caption) => {
      const el = document.createElement('div');
      el.className = 'runs-obs-plot';
      setHTML(el, html`<div class="runs-obs-title">${title}</div><div class="runs-obs-chart"></div>`);
      box.appendChild(el);
      series.forEach(x => { x.labels = deg2(x.values); });
      const ch = lineChart(el.querySelector('.runs-obs-chart'), {...base, series, caption, legend: true,
        onCursor: x => this.rp.charts.forEach(c => { if (c !== ch) c.setCursorX(x); })});
      this.rp.charts.push(ch);
    };
    const JN = {mcp: 'MCP（掌指关节）', pip: 'PIP（近端指间关节）', dip: 'DIP（远端指间关节）'};
    if (s.kind === 'resid') {
      const series = ['mcp', 'pip', 'dip'].map(ch => { const v = get(g.a, 'residual', ch); return v ? {key: ch, label: ch.toUpperCase(), color: C[ch], values: toDeg(v), x: g.a.t} : null; }).filter(Boolean);
      if (!series.length) { setHTML(box, emptyState('这个分组没有残差序列')); return; }
      add('残差（关节角之差，°）', series, `${g.key} 的残差`);
      return;
    }
    ['mcp', 'pip'].forEach(ch => {
      const series = [];
      const cmd = get(g.a, 'cmd', ch) || (g.b ? get(g.b, 'cmd', ch) : null);
      if (cmd) series.push({key: 'cmd', label: '指令（同一输入）', color: C.target, dash: '6 4', values: toDeg(cmd), x: get(g.a, 'cmd', ch) ? g.a.t : g.b.t});
      const qa = get(g.a, 'q_obs', ch);
      if (s.kind === 'obspair') {
        const qb = get(g.b, 'q_obs', ch);
        if (qa) series.push({key: 'a', label: DOMAIN.source, color: SERIES_COLOR.a, values: toDeg(qa), x: g.a.t});
        if (qb) series.push({key: 'b', label: DOMAIN.hidden, color: SERIES_COLOR.b, values: toDeg(qb), x: g.b.t});
      } else if (qa) {
        const t = (s.a.summary || {}).target;
        series.push({key: 'a', label: t === 'source' ? '开发仿真关节角' : readingLabel(t || 'hidden'), color: SERIES_COLOR.a, values: toDeg(qa), x: g.a.t});
      }
      if (series.some(x => x.key !== 'cmd')) add(JN[ch], series, `${g.key}：${JN[ch]} 关节角`);
    });
    if (!this.rp.charts.length) setHTML(box, emptyState('这个分组没有 MCP / PIP 关节读数'));
  }

  /* ---------------- 评测 */
  evalsHTML() {
    const E = this.d.evaluations || [];
    if (!E.length) {
      const reused = (this.d.dag || []).filter(n => (n.stage === 'evaluate') && (n.state === 'cache_hit' || n.state === 'pinned'));
      const runs = [...new Set(reused.map(n => String(n.reused_from || '').split('#')[0]).filter(Boolean))];
      const hasEval = (this.d.dag || []).some(n => n.stage === 'evaluate');
      return html`<div class="panel runs-none">${icon('info')}<p>${reused.length
        ? html`这次运行没有评测记录：评测步骤${runs.length ? html`复用了 ${joinH(runs.map(id => runLink(id)), '、')} 的结果` : '沿用了已有结果'}，评测记录登记在原运行上。`
        : hasEval ? '这次运行的评测步骤还没有登记结果。' : '这次运行不包含评测步骤。'}</p></div>`;
    }
    const by = new Map((this.d.dag || []).map(n => [n.id, n]));
    const name = node => stepTitle(by.get(node)) || node;
    // 判定规则：评测自带的阈值（判它时所用任务版本的阈值），按任务与版本分组
    const rules = groupBy(E.filter(e => !e.sealed && (e.thresholds || []).length), e => `${e.task_id}|${e.thresholds_version ?? e.task_version}`);
    // 说明：“协议为草案”由 task_status 生成一句；其余说明按原文，已知的固定说明换成人话（原文在悬停提示）
    const drafts = E.filter(e => !e.sealed && e.task_status === 'draft').map(e => e.node);
    const notes = new Map();
    E.forEach(e => (e.notes || []).forEach(t => {
      if (DRAFT_NOTE.test(t) && e.task_status === 'draft') return;
      if (!notes.has(t)) notes.set(t, []);
      notes.get(t).push(e.node);
    }));
    return html`<div class="panel">
      <div class="tbl-scroll"><table class="tbl runs-rtbl runs-evt">
        <thead><tr><th>步骤</th><th>任务</th><th>评测标准</th><th>域 / 划分</th><th class="r">通过</th><th class="r">通过率</th><th class="r">平均跟踪误差</th><th class="r">平均响应滞后</th><th>证据</th><th>回合</th></tr></thead>
        <tbody>${E.map(e => this.evalRow(e, name))}</tbody></table></div>
      <div class="runs-evfoot">
        ${rules.map(([, list]) => { const e0 = list[0]; return html`<p class="runs-rule"><b>判定规则</b>（${e0.task_id || '任务'} v${e0.thresholds_version ?? e0.task_version ?? '—'}${e0.task_status === 'draft' ? '，草案' : e0.task_status === 'frozen' ? '，已冻结' : ''}；用于 <code>${list.map(e => e.node).join('、')}</code>）：${e0.thresholds.map(thresholdText).join(' · ')}。每个回合逐条判定，任一条不满足即未通过。</p>`; })}
        ${drafts.length || notes.size ? html`<ul class="runs-notes">
          ${drafts.length ? html`<li>${icon('info')}<span><code>${drafts.join('、')}</code> 使用的评测标准仍是草案，结果仅供开发参考，不能作为验收成绩。</span></li>` : ''}
          ${[...notes].map(([t, nodes]) => html`<li>${icon('info')}<span title="${NOTE_TEXT[t] ? `评测登记的原文：${t}` : ''}"><code>${nodes.join('、')}</code>：${NOTE_TEXT[t] || t}</span></li>`)}</ul>` : ''}
        <p class="note">逐回合方格：${icon('check', 'runs-ic-ok')}通过，${icon('x', 'runs-ic-bad')}未通过；虚线框表示没有保存轨迹。悬停看判定原因（未通过时写明超出哪条阈值），保存了轨迹的回合可点击，在上方回放。均值后的 ± 是逐回合数值的样本标准差。评测代码第 N 版：同一评测算法的代码按首次出现的先后编号，不同版本评测代码下的结果不直接比较。</p>
      </div></div>`;
  }
  evalRow(e, name) {
    if (e.sealed) {
      return html`<tr><td data-label="步骤"><div><b class="runs-evname">${name(e.node)}</b><code>${e.node}</code></div></td><td data-label="任务"><div>${e.task_id || '—'}</div></td>
        <td data-label="状态" colspan="8"><div>${chip('plan', '封存')} <span class="note">这份评测报告只有独立评测角色能读取，面板不读取。</span></div></td></tr>`;
    }
    const m = e.metrics || {};
    const tgt = String(e.domain || '').includes('/') ? e.domain : null;
    const unavailable = e.unavailable ? html`<div class="runs-unavail">${chip('bad', '实验文件缺失或损坏', (e.integrity || {}).detail || '')}
      <p class="note">${e.n_valid === null || e.n_valid === undefined ? '评测报告的索引也缺失，不显示任何数值。' : `报告文件无法读取（${(e.integrity || {}).detail || '原因未登记'}）；左侧数值来自评测索引，无法按报告复核，回合明细不可用。`}</p></div>` : '';
    return html`<tr>
      <td data-label="步骤"><div><b class="runs-evname">${name(e.node)}</b><code>${e.node}</code>
        <small class="runs-sub">${isNum(e.code_version) ? html`<span title="${CODE_HELP}">评测代码第 ${e.code_version} 版</span>` : html`<span class="dim">评测代码版本未登记</span>`}</small>
        ${e.controller ? html`<small class="runs-sub" title="被评测的控制器版本（原始记录）">控制器 <code>${e.controller}</code></small>` : ''}</div></td>
      <td data-label="任务"><div>${e.task_id || '—'}${e.task_version !== null && e.task_version !== undefined ? ` v${e.task_version}` : ''}</div></td>
      <td data-label="评测标准"><div>${e.task_status ? protocol(e.task_status, {short: true}) : html`<span class="dim">未登记</span>`}</div></td>
      <td data-label="域 / 划分"><div>${domainText(e.domain)} · ${SPLIT[e.split] || e.split || '—'}${tgt ? html`<small class="runs-sub"><code>${tgt}</code></small>` : ''}</div></td>
      <td data-label="通过" class="r"><div>${fmt.frac(e.n_success, e.n_valid)}</div></td>
      <td data-label="通过率" class="r"><div>${pct(e.success_rate)}</div></td>
      <td data-label="平均跟踪误差" class="r"><div>${meanCell(m.mean_rmse_rad, (e.episode_stats || {}).rmse_rad, 'deg')}</div></td>
      <td data-label="平均响应滞后" class="r"><div>${meanCell(m.mean_lag_ms, (e.episode_stats || {}).lag_ms, 'ms')}</div></td>
      <td data-label="证据"><div>${evidence(e.evidence_kind, e.fixture_lineage)}</div></td>
      <td data-label="回合" class="runs-span"><div>${e.unavailable ? unavailable : this.epGridHTML(e)}</div></td>
    </tr>`;
  }
  epGridHTML(e) {
    const eps = (e.episodes || []).slice().sort(bySeedEp);
    if (!eps.length) return html`<span class="dim">没有回合明细</span>`;
    const seeds = groupBy(eps, x => (x.pair_key === 'single' ? 'single' : isNum(x.seed) ? x.seed : null));
    return html`<div class="runs-epg">${seeds.map(([seed, list]) => html`<div class="runs-epg-row"><span class="runs-epg-seed">${seed === 'single' ? '单条执行' : seed === null ? '' : `种子 ${seed}`}</span>${list.map(x => {
      const ok = x.result === 'success';
      const src = this.srcKeyFor(x.trajectory_artifact);
      const label = epLabel(x, e.thresholds) + (src ? '。点击在回放中查看' : x.trajectory_artifact ? '' : '（未保存轨迹）');
      const cls = `runs-ep ${ok ? 'ok' : 'bad'}${x.trajectory_artifact ? '' : ' nosave'}`;
      return src ? html`<button type="button" class="${cls}" data-act="evep" data-src="${src}" data-ep="${x.pair_key}" title="${label}" aria-label="${label}">${icon(ok ? 'check' : 'x')}</button>`
        : html`<span class="${cls}" title="${label}" role="img" aria-label="${label}">${icon(ok ? 'check' : 'x')}</span>`;
    })}</div>`)}</div>`;
  }

  /* ---------------- 事件时间线 */
  mergeEvents(list, total) {
    let added = 0;
    list.forEach(e => { if (!this.tl.map.has(e.gseq)) { this.tl.map.set(e.gseq, e); added++; } });
    this.tl.total = Math.max(isNum(total) ? total : 0, this.tl.total + (isNum(total) ? 0 : added), this.tl.map.size);
    if (!this.tl.known) this.tl.more = this.tl.total > this.tl.map.size;
  }
  renderTimeline() {
    const box = this.q('[data-x="events"]');
    if (!box) return;
    const n = this.tl.map.size;
    if (!n) { setHTML(box, html`<div class="panel">${emptyState('尚无事件')}</div>`); return; }
    const sc = box.querySelector('.runs-tl');
    let anchor = null;
    if (sc && sc.scrollTop > 0) {
      for (const li of sc.querySelectorAll('[data-g]')) {
        if (li.offsetTop + li.offsetHeight > sc.scrollTop) { anchor = {g: li.dataset.g, off: li.offsetTop - sc.scrollTop}; break; }
      }
    }
    const evs = [...this.tl.map.values()].sort((a, b) => b.gseq - a.gseq);
    const more = this.tl.more;
    setHTML(box, html`<div class="panel runs-tlp">
      <p class="runs-tl-head">${n < this.tl.total ? `显示最近 ${n} 条 / 共 ${this.tl.total} 条` : `共 ${n} 条`}，最新在上</p>
      <div class="runs-tl runs-scroll" tabindex="0" aria-label="事件列表（可滚动）"><ol class="runs-tl-list">${evs.map(e => this.evRow(e))}</ol>
        ${more ? html`<div class="runs-tl-more"><button type="button" class="btn ghost" data-act="more-ev" ${this.tl.loading ? raw('disabled') : ''}>${this.tl.loading ? '载入中…' : '载入更早的事件'}</button></div>` : ''}</div></div>`);
    const nsc = box.querySelector('.runs-tl');
    if (anchor) {
      const li = [...nsc.querySelectorAll('[data-g]')].find(x => x.dataset.g === anchor.g);
      if (li) nsc.scrollTop = li.offsetTop - anchor.off;
    } else if (sc && sc.scrollTop > 0) nsc.scrollTop = sc.scrollTop;
  }
  evRow(e) {
    const k = evKind(e);
    const open = this.tl.open.has(e.gseq);
    return html`<li class="runs-ev runs-ev-${k}" data-g="${e.gseq}">
      <time class="runs-ev-t" datetime="${e.timestamp || ''}" title="${fmt.date(e.timestamp)}">${clock(e.timestamp)}</time>
      <span class="runs-ev-seq" title="第 ${e.attempt} 次尝试 · 序号 ${e.seq} · 全局序号 ${e.gseq}">a${e.attempt}#${e.seq}</span>
      <span class="runs-ev-ty"><b>${EVENT[e.type] || e.type}</b><code>${e.type}</code></span>
      <span class="runs-ev-body">${e.node ? html`<code class="runs-ev-node">${e.node}</code>` : ''}<span>${evBrief(e)}</span></span>
      <button type="button" class="runs-ev-x" data-act="evjson" data-g="${e.gseq}" aria-expanded="${String(open)}" aria-label="事件 ${e.seq} 的原始载荷" title="原始载荷">${icon(open ? 'chevronDown' : 'chevron')}</button>
      ${open ? html`<pre class="runs-ev-json">${json(e.payload)}</pre>` : ''}
    </li>`;
  }
  toggleEvent(g) {
    const e = this.tl.map.get(g);
    if (!e) return;
    if (this.tl.open.has(g)) this.tl.open.delete(g); else this.tl.open.add(g);
    const li = [...this.root.querySelectorAll('.runs-ev')].find(x => Number(x.dataset.g) === g);
    if (!li) return;
    li.outerHTML = String(this.evRow(e));
    const nb = [...this.root.querySelectorAll('.runs-ev-x')].find(x => Number(x.dataset.g) === g);
    if (nb) nb.focus({preventScroll: true});
  }
  async loadEarlier(btn) {
    if (this.tl.loading || !this.tl.map.size) return;
    this.tl.loading = true;
    btn.disabled = true; btn.textContent = '载入中…';
    const min = Math.min(...this.tl.map.keys());
    let first = null;       // 新载入的事件里最新的一条（列表里紧接在原先最早一条之后）
    try {
      const r = await api.get(`events?run=${encodeURIComponent(this.id)}&before=${min}&limit=500`);
      if (this.dead) return;
      (r.events || []).forEach(e => { if (!this.tl.map.has(e.gseq) && (first === null || e.gseq > first)) first = e.gseq; this.tl.map.set(e.gseq, e); });
      this.tl.more = !!r.more; this.tl.known = true;
      this.tl.total = Math.max(this.tl.total, this.tl.map.size);
    } catch (e) { toast('载入更早的事件失败：' + e.message); }
    this.tl.loading = false;
    if (this.dead) return;
    this.renderTimeline(); this.paintJump();
    // 按钮随重画消失：焦点交给第一条新载入的事件（没有新事件时交给事件列表），键盘用户不丢位置
    const nb = first === null ? null : [...this.root.querySelectorAll('.runs-ev-x')].find(x => Number(x.dataset.g) === first);
    const again = this.root.querySelector('[data-act="more-ev"]');
    const to = nb || again || this.root.querySelector('.runs-tl');
    if (to) to.focus();
  }

  /* ---------------- 预算流水（双账本） */
  ledgerHTML() {
    const L = this.d.ledger || [];
    const checks = (((this.d.run || {}).plan || {}).budget || {}).checks || [];
    const checkLine = checks.length ? html`<p class="note">提交时的额度检查：${joinH(checks.map(c => html`<code>${c.target}</code> ${RES[c.resource] || c.resource} 剩余 ${fmt.n(c.remaining)}、申请 ${fmt.n(c.requested)}${c.ok ? '' : html`（<span class="bad">不足</span>）`}`), '；')}</p>` : '';
    if (!L.length) return html`<div class="panel runs-none">${icon('info')}<div><p>这次运行没有预算流水：只有${DOMAIN.hidden}（参数保密的仿真）的探测与评测回合会扣预算，${DOMAIN.source}不计入。</p>${checkLine}</div></div>`;
    const groups = new Map();
    L.forEach(l => {
      const k = `${String(l.idem || l.entry_id).split('|')[0]}|${l.kind}|${l.amount}`;
      if (!groups.has(k)) groups.set(k, {kind: l.kind, amount: l.amount, node: l.node, reason: l.reason, ts: l.ts, ledgers: []});
      groups.get(k).ledgers.push(l.ledger_id);
    });
    const G = [...groups.values()].sort((a, b) => String(a.ts).localeCompare(String(b.ts)));
    const dual = G.every(g => g.ledgers.length === 2 && g.ledgers.some(x => String(x).startsWith('run:')) && g.ledgers.some(x => String(x).startsWith('target:')));
    const tot = {}, rej = {};
    G.forEach(g => { const res = ledgerScope(g.ledgers[0]).res; const t = g.kind === 'debit' ? tot : g.kind === 'rejected' ? rej : null; if (t) t[res] = (t[res] || 0) + (Number(g.amount) || 0); });
    const totText = Object.entries(tot).map(([k, v]) => `${RES[k] || k} ${fmt.n(v)}`).join(' · ');
    const rejText = Object.entries(rej).map(([k, v]) => `${RES[k] || k} ${fmt.n(v)}`).join(' · ');
    return html`<div class="panel runs-lgp">
      <div class="runs-lg-sum">
        <p><b>${totText ? `本次扣减：${totText}` : '没有扣减'}</b>${rejText ? html`<span class="bad">；被拒绝：${rejText}</span>` : ''}</p>
        <p class="note">流水共 ${L.length} 行，对应 ${G.length} 次扣减（扣的是次数，不是费用）。${dual ? `每次扣减同时记入两个账本：本次运行申报的预算（run:…）和发起方在该目标环境上的总额度（target:…），所以行数是扣减次数的两倍；下表把同一次扣减合并为一行。` : '同一次扣减记入多个账本时，下表合并为一行。'}</p>
        ${checkLine}
      </div>
      <div class="runs-lg runs-scroll" tabindex="0" aria-label="预算流水（可滚动）"><table class="tbl runs-rtbl runs-lgt">
        <thead><tr><th>时间</th><th>步骤</th><th>资源</th><th>事由</th><th class="r">数量</th><th>记入账本</th></tr></thead>
        <tbody>${G.map(g => {
          const res = ledgerScope(g.ledgers[0]).res;
          return html`<tr><td data-label="时间"><div><time datetime="${g.ts || ''}" title="${fmt.date(g.ts)}">${clock(g.ts)}</time></div></td>
            <td data-label="步骤"><div><code>${g.node || '—'}</code></div></td>
            <td data-label="资源"><div>${RES[res] || res}</div></td>
            <td data-label="事由"><div>${g.reason || '—'}${g.kind !== 'debit' ? html` ${g.kind === 'rejected' ? chip('bad', '拒绝') : chip('neutral', g.kind)}` : ''}</div></td>
            <td data-label="数量" class="r"><div>${fmt.n(g.amount)}</div></td>
            <td data-label="记入账本" class="runs-span"><div class="runs-leds">${g.ledgers.map(id => html`<span title="${id}">${ledgerScope(id).scope}</span>`)}</div></td></tr>`;
        })}</tbody></table></div></div>`;
  }

  /* ---------------- 产物 */
  artsHTML() {
    const A = (this.d.artifacts || []).slice();
    if (!A.length) {
      const reused = (this.d.dag || []).some(n => n.state === 'cache_hit' || n.state === 'pinned');
      return html`<div class="panel runs-none">${icon('info')}<p>${reused ? '这次运行没有生成新的产物：步骤输出都沿用了已有结果。各步骤引用的产物可以在上方“步骤”里展开查看。' : '这次运行没有产物。'}</p></div>`;
    }
    const order = new Map((this.d.dag || []).map((n, i) => [n.id, i]));
    A.sort((a, b) => ((order.has(a.node) ? order.get(a.node) : 999) - (order.has(b.node) ? order.get(b.node) : 999)) || String(a.output_name || '').localeCompare(String(b.output_name || '')));
    const bad = A.filter(a => a.integrity && a.integrity.ok === false).length;
    const dead = A.filter(a => (a.stale || []).some(s => s.type === 'invalidated')).length;
    const moved = A.filter(a => (a.stale || []).length).length - dead;
    return html`<div class="panel">
      ${bad || dead || moved ? html`<p class="runs-warnline">${icon('alert')}<span>${[bad ? `${bad} 个产物的实验文件缺失或损坏` : '', dead ? `${dead} 个产物已作废` : '', moved ? `${moved} 个产物用的命名版本已前移` : ''].filter(Boolean).join('；')}</span></p>` : ''}
      <div class="tbl-scroll"><table class="tbl runs-rtbl runs-artt">
        <thead><tr><th>产物</th><th>类型</th><th>步骤 · 输出</th><th>证据</th><th>sha256</th><th class="r">大小</th><th>完整性 / 过期</th></tr></thead>
        <tbody>${A.map(a => this.artRow(a))}</tbody></table></div></div>`;
  }
  artRow(a) {
    if (a.sealed) {
      return html`<tr><td data-label="产物"><div><code>${a.artifact_id}</code></div></td><td data-label="类型"><div>${a.kind || '—'}</div></td>
        <td data-label="步骤 · 输出"><div><code>${a.node || '—'}</code></div></td>
        <td data-label="状态" colspan="4"><div>${chip('plan', '封存')} <span class="note">只有独立评测角色能读取</span></div></td></tr>`;
    }
    const st = a.stale || [];
    const integ = a.integrity && a.integrity.ok === false;
    return html`<tr class="click" data-act="art" data-aid="${a.artifact_id}">
      <td data-label="产物"><div><button type="button" class="runs-artbtn" data-act="art" data-aid="${a.artifact_id}"><code>${a.artifact_id}</code></button></div></td>
      <td data-label="类型"><div>${a.kind || '—'}${a.content_schema ? html`<small class="runs-sub"><code>${a.content_schema}</code></small>` : ''}</div></td>
      <td data-label="步骤 · 输出"><div><code>${a.node || '—'}</code> · <code>${a.output_name || '—'}</code></div></td>
      <td data-label="证据"><div>${evidence(a.evidence_kind, a.provenance && a.provenance.fixture_lineage)}</div></td>
      <td data-label="sha256"><div><code title="${a.sha256 || ''}">${String(a.sha256 || '').slice(0, 12) || '—'}</code></div></td>
      <td data-label="大小" class="r"><div>${fmt.bytes(a.byte_length)}</div></td>
      <td data-label="完整性 / 过期"><div class="runs-artst">${integ ? chip('bad', '实验文件缺失或损坏', a.integrity.detail || '') : ''}${staleMarks({staleness: st}, true).map(markChip)}${!integ && !st.length ? html`<span class="dim">完好 · 当前</span>` : ''}</div></td>
    </tr>`;
  }

  /* ---------------- 回归反馈 */
  fbHTML() {
    const F = this.d.feedback || [];
    if (!F.length) return html`<div class="panel runs-none">${icon('info')}<p>这次运行没有导出过回归反馈。</p></div>`;
    return html`<div class="panel"><ul class="runs-fb">${F.map(f => html`<li>
      <div><code>${f.feedback_id}</code><span class="runs-sub">交回 ${team(f.to_owner)} <code class="runs-dimid">${f.to_owner || ''}</code> · ${fmt.date(f.created_at)} · 由 ${PRINCIPAL(f.created_by)} 导出</span></div>
      ${f.artifact_id ? html`<button type="button" class="btn ghost runs-artbtn" data-act="art" data-aid="${f.artifact_id}">${icon('doc')}<span>查看反馈报告</span></button>` : ''}</li>`)}</ul></div>`;
  }

  /* ---------------- 实时 */
  onEvents(evs) {
    if (!this.d) return;
    const mine = evs.filter(e => e.run_id === this.id);
    if (!mine.length) return;
    const before = this.tl.map.size;
    mine.forEach(e => this.tl.map.set(e.gseq, e));
    this.tl.total += this.tl.map.size - before;
    this.renderTimeline();
    this.paintJump();
    this.schedule(1200);
  }
  schedule(ms) { if (this.timer) return; this.timer = setTimeout(() => { this.timer = 0; this.refresh(); }, ms); }
  async refresh() {
    let d;
    try { d = await api.get('runs/' + encodeURIComponent(this.id)); } catch { return; }   // 偶发失败：保留当前页面，下批事件再试
    if (this.dead || !this.root || !this.root.isConnected) return;
    this.d = d;
    this.mergeEvents(d.events || [], d.events_total);
    this.paint(true);
  }
}

/* ---------------------------------------------------------------- 事件文案 */
/** 事件类型的颜色：过程完成（步骤完成、复用、运行结束）用中性色，不用亮绿；失败红、需要注意的琥珀、预算与探测蓝灰 */
function evKind(e) {
  const t = e.type || '', p = e.payload || {};
  if (t === 'run.finished') return p.status === 'succeeded' ? 'done' : p.status === 'failed' ? 'bad' : 'warn';
  if (/failed|rejected|interrupted|lost|unconfirmed|builtin_modified|core_unregistered/.test(t)) return 'bad';
  if (/succeeded|cache_hit|node\.resumed/.test(t)) return 'done';
  if (/cancel|code_changed|duplicate|recover|resume/.test(t)) return 'warn';
  if (/^budget\.|^probe\./.test(t)) return 'info';
  return 'plain';
}
/** 证据类型 → 人话（复合写法 sim+mock 逐个翻译） */
const evText = k => String(k).split('+').filter(Boolean).map(x => EVIDENCE[x] || x).join(' + ');
function evBrief(e) {
  const p = e.payload || {};
  const len = a => (Array.isArray(a) ? a.length : 0);
  switch (e.type) {
    case 'run.submitted': return `${MODE[p.mode] || p.mode || ''} · 计划执行 ${len(p.execute)} 步${len(p.cache_hits) ? `，其中 ${len(p.cache_hits)} 步可复用` : ''}${len(p.pinned) ? `；固定输入 ${len(p.pinned)} 步` : ''}`;
    case 'attempt.started': return `${p.resume ? '恢复执行' : '首次执行'}${p.pid ? ` · 进程 ${p.pid}` : ''}`;
    case 'node.started': return p.op || '';
    case 'node.progress': return `${isNum(p.fraction) ? Math.round(p.fraction * 100) + '% ' : ''}${p.message || ''}`;
    case 'node.succeeded': {
      const ks = Object.keys(p.metrics || {}), no = Object.keys(p.outputs || {}).length;
      return `${no} 个输出${ks.length ? ' · ' + ks.slice(0, 2).map(k => `${metricInfo(k).label} ${mshort(k, p.metrics[k])}`).join(' · ') : ''}${p.train_calls ? ` · 训练调用 ${p.train_calls}` : ''}`;
    }
    case 'node.failed': { const f = p.failure || {}; return `${FAIL[f.category] || f.category || ''} ${f.message || p.message || p.error || ''}`.trim(); }
    case 'node.cache_hit': return p.from_run ? `沿用运行 …${shortRun(p.from_run)} 的输出` : '沿用已有输出';
    case 'node.skipped': return p.reason === 'pinned' ? '固定输入，沿用基线输出' : (p.reason || '');
    case 'artifact.created': return [p.kind, p.output, p.artifact_id, p.evidence_kind ? evText(p.evidence_kind) : ''].filter(Boolean).join(' · ');
    case 'budget.debit': case 'budget.rejected': {
      const rem = Object.entries(p.remaining || {}).map(([k, v]) => `${ledgerScope(k).scope.startsWith('本次') ? '本次运行' : '目标总额度'} ${fmt.n(v)}`);
      return `${p.probe_id ? `探测 ${p.probe_id}` : p.reason || ''}${p.target ? ` · ${p.target}` : ''}${rem.length ? ` · 剩余：${rem.join('，')}` : ''}`;
    }
    case 'probe.executed': return [p.probe_id, isNum(p.duration_s) ? `${p.duration_s} s` : '', p.target].filter(Boolean).join(' · ');
    case 'train.started': return [p.algorithm, isNum(p.budget_nfev) ? `评估上限 ${p.budget_nfev} 次` : '', isNum(p.n_refs) ? `${p.n_refs} 条参考` : ''].filter(Boolean).join(' · ');
    case 'train.finished': return `评估 ${p.evals ?? '—'} 次${isNum(p.train_rmse_rad) ? ` · 整定误差 ${fmt.deg(p.train_rmse_rad)}（${fmt.n(p.train_rmse_rad, 4)} rad）` : ''}`;
    case 'run.finished': return [RUN_STATUS[p.status] || p.status, p.evidence_kind ? `证据 ${evText(p.evidence_kind)}` : '',
      p.failure ? FAIL[p.failure.category] || p.failure.category : '', isNum(p.train_calls) ? `训练调用 ${p.train_calls}` : ''].filter(Boolean).join(' · ');
    default: { const s = JSON.stringify(p); return s === '{}' ? '' : s.length > 140 ? s.slice(0, 140) + '…' : s; }
  }
}
