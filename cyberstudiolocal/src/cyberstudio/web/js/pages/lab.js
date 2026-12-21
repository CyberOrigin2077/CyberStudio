/* 仿真实验（#lab[/任务ID]，默认 T0）：在哪些标准任务上测试、结果如何，并可回放同一测试回合在模型校准前后的表现。
   数据：GET /api/lab/<任务ID>（任务判据、研究用评测及逐回合离散度、同一运行内的校准前/后配对（含逐回合）、带画面的执行、
   运动学参数、任务与测试环境（含接入计划 plan）、当前评测代码 code_now）。
   规则：数字全部来自接口；没有记录写“未评测 / 尚无”；划分“可用”不等于“已评测”；含合成数据的结果不在这里列出。
   一“轮”是一次 B 线运行，时间用运行创建时间；不同版本评测代码下的结果不当作同一设置的自然波动。 */
import {api, blockedText, chip, DOMAIN, DOMAIN_HELP, emptyState, errorBox, evidence, fmt, html, icon, metricInfo, openDrawer,
  OWNER, ownerText, pageHead, PIPELINE_NAME, plainText, protocol, RAD2DEG, raw, reducedMotion, runTitle, section, setHTML, SPLIT,
  SUBJECT, subject, targetName, TERMINAL, thresholdText, thresholdValue, tip, trace} from '../core.js';
import {dotPlot} from '../charts.js';
import {extHref, extIn} from '../ext.js';
import {C, pairEpisodes, Replay} from '../replay.js';
import {makeSketch} from '../kinematics.js';

const DEFAULT_TASK = 'T0';
const LEDE = '在哪些标准任务上测试、结果如何，并可逐回合回放模型校准前后的表现。所有结果都来自仿真：研究用评测在目标环境'
  + '（参数保密的仿真，代替尚未到位的真机，不是真机）中进行。';
const ROLE = {before: '校准前控制器', after: '校准后控制器', pipeline_a: 'A 线控制器', pipeline_a_single: 'A 线控制器（单条参考）'};
const ROLE_SHORT = {before: '校准前', after: '校准后'};
const ROLE_ORDER = ['before', 'after', 'pipeline_a', 'pipeline_a_single'];
const ROLE_COLOR = {before: C.before, after: C.after};
const METRIC_COL = {rmse_rad: '跟踪误差', lag_ms: '平均响应滞后', max_err_rad: '最大误差'};
const CTRL_HELP = '校准前：用名义模型（按设计参数、未经校准）整定的控制器；校准后：用目标环境的探测数据校准仿真模型后重新整定的控制器。';

let S = null;   // 页面状态：{root, id, data, tasks, seq, ac, timer, pairIdx, extOpen, summaries, cmp, play, dots, cmpSig, playSig, sig, taskSig}

/* ---------------------------------------------------------------- 小工具 */
const byTimeDesc = arr => (arr || []).slice().sort((a, b) => String(b.created_at || '').localeCompare(String(a.created_at || '')));
const splitName = k => SPLIT[k] || '其他划分';
const isSynthTpl = tpl => /^fixture/.test(tpl || '');
const subjectClass = tpl => (isSynthTpl(tpl) ? 'synthetic' : 'reference');
const undefinedRule = t => !(t.thresholds || []).length && (!t.pass_rule || /待定义/.test(t.pass_rule));
const runHref = id => `#dev/runs/${encodeURIComponent(id)}`;
const frac = e => (e ? fmt.frac(e.n_success, e.n_valid) : '—');
/** 滞后读数（ms，一位小数，不带单位）：core 的 fmt.fixed（负号用 U+2212，取整为 0 的负数不带负号；不是数时写“—”） */
const ms1 = v => fmt.fixed(v, 1);
const list = arr => arr.join('、');
/** 一轮的时间：运行创建时间（与总览、性能演进一致）；接口没给时退回评测时间 */
const runAt = p => p.run_created_at || p.created_at;
/** 一条评测的时间：同样用运行开始时间（接口的评测记录带 run_created_at）；没有时如实写评测时间 */
const evalWhen = e => (e.run_created_at ? `${fmt.date(e.run_created_at)} 开始的运行` : `评测于 ${fmt.date(e.created_at)}`);
/** 评测代码版本（按首次出现编号）；同一轮的校准前 / 后用同一版 */
const cvOf = p => { const v = (p.after && p.after.code_version) ?? (p.before && p.before.code_version); return fmt.isNum(v) ? v : null; };
const verWord = (v, code, now) => `${fmt.isNum(v) ? `评测代码第 ${v} 版` : '评测代码版本未编号'}${code && now && code === now ? '（当前）' : ''}`;
const verList = ps => { const vs = [...new Set(ps.map(cvOf))]; return vs.every(fmt.isNum) ? `第 ${vs.join('、')} 版` : '这些版本'; };
/** 某个指标的单回合阈值（有数值的才算）；运算符与数值的写法（“< 2.0°”“< 20 ms”）用 core 的 thresholdValue */
const thOf = (task, metric) => ((task && task.thresholds) || []).find(h => h.metric === metric && fmt.isNum(h.value)) || null;

/* ---------------------------------------------------------------- 协议原文 → 人话（只换术语，不改句意；数字保留原文写法）
   这里只放 core 术语表（plainText）没有的、任务协议专属的写法；最后再过一遍 plainText（隐藏目标、Source、追踪、
   未见参考族、弧度阈值、日期等通用术语）。比 core 更具体的整句写法（“隐藏目标的扰动族”“Real 适配器”）要在 plainText 之前换 */
const PROTO_TERMS = [
  [/^物体姿态与重抓握（进阶）。?$/, '进阶任务：控制物体姿态，并完成重新抓握。'],
  [/^(.+?)（进阶）。?$/, '进阶任务：$1。'],
  [/^(.+?)（挑战，不阻塞主线）。?$/, '挑战任务（不阻塞主线）：$1。'],
  [/对话草案/g, '草案数值'],
  [/计分窗/g, '计分时段'],
  [/MCP\/PIP 平均 RMSE/g, 'MCP 与 PIP 的跟踪误差（两关节均方根误差的平均）'],
  [/MCP\/PIP 均方根误差平均/g, 'MCP 与 PIP 均方根误差的平均'],
  [/互相关估计的最大通道滞后/g, '互相关估计，取两关节中较大者'],
  [/最大滞后/g, '响应滞后（取两关节中较大者）'],
  [/均低于冻结阈值/g, '都低于阈值'],
  [/冻结阈值/g, '阈值'],
  [/跟踪超差/g, '跟踪误差超限'],
  [/延迟超限/g, '滞后超限'],
  [/响应延迟/g, '响应滞后'],
  [/能力及/g, '能力和'],
  [/、越界的时间窗/g, '、关节越界发生的时段'],
  [/目标\/实测曲线与指令时钟/g, '目标轨迹与仿真关节角曲线、指令时钟'],
  [/目标\/实测曲线/g, '目标轨迹与仿真关节角曲线'],
  [/目标\/响应曲线/g, '目标与响应曲线'],
  [/\bRMSE\b/g, '跟踪误差（均方根）'],
  [/、滞后、/g, '、响应滞后、'],
  [/、失败窗/g, '，以及误差偏大时段（提示，不等于判定失败）'],
  [/失败窗/g, '误差偏大时段（提示，不等于判定失败）'],
  [/扰动窗口/g, '扰动时段'],
  [/时间窗/g, '时段'],
  [/连续解包的有符号转角/g, '连续累计的带符号转角'],
  [/隐藏目标的扰动族/g, '目标环境的扰动版本'],
  [/给定等额真机\/隐藏探测预算后的适配；单列首次部署与适配后成功率/g, '给定同等的真机或目标环境探测预算后做适配，分别报告首次部署和适配后的通过率'],
  [/隐藏探测/g, '目标环境探测'],
  [/冻结策略零样本迁移到/g, '把冻结的控制器不经适配直接用到'],
  [/Real 适配器/g, '真实硬件接口'],
  [/\s*\btrain\b\s*/g, '整定用划分'],
  [/成功率/g, '通过率'],
];
const human = s => plainText(PROTO_TERMS.reduce((out, [re, to]) => out.replace(re, to), String(s ?? '').trim()));
/** 划分说明：控制器一侧的“未见参考轨迹”另写明与模型检验无关 */
function splitHelp(s) {
  const h = human(s.desc);
  if (s.key !== 'heldout_unseen') return h;
  return `${h ? h.replace(/[。；，]?$/, '。') : ''}这是控制器评测的划分，与模型检验用的留出探测动作无关。`;
}
/** 前置条件（blocked_by 原文）→ 人话。只放 core 术语表没有的写法：多指灵巧手、参考灵巧手、“CyberHand URDF 预计 …”
    改成交付日；“Mimic …”写成交付方（core 会把“Mimic 通用…”里的 Mimic 整个去掉，交付方就丢了，所以要在 plainText 之前换）。
    追踪 → 跟踪、日期（“预计 12/10”→“预计 12月10日”）与其他通用术语交给 plainText */
const BLOCK_TERMS = [
  [/多指灵巧手模型/g, '多指手模型'],
  [/(CyberHand URDF)\s*(预计\s*\d{1,2}\/\d{1,2})/g, '$1，$2 交付'],
  [/，或参考灵巧手/g, '；或公开多指绳驱手模型'],
  [/^Mimic\s*(.+)$/, '$1（跟踪控制团队交付）'],
];
const blockHuman = s => plainText(BLOCK_TERMS.reduce((out, [re, to]) => out.replace(re, to), String(s ?? '').trim()));
/** 负责团队：“Retarget · 接触锚点 / Mimic · 持物控制”→“重定向团队（接触锚点）、跟踪控制团队（持物控制）”。
    core.ownerText 不处理这种“团队 · 方向”写法（只有本页显示任务负责人）：这里只认出团队名，团队名取 core 的 OWNER
    （机械组的叫法也取 core 术语表），其余各段交给 ownerText（机械组、追踪等术语由它换） */
const TEAM = {Retarget: OWNER.retarget, Mimic: OWNER.mimic, 平台: OWNER.platform, 评测: OWNER.bench, 机械组: plainText('机械组')};
function ownerHuman(s) {
  const parts = String(s || '').trim().split(/\s+\/\s+/).filter(Boolean);
  const out = [];
  for (let i = 0; i < parts.length; i++) {
    const m = /^(\S+?)\s*·\s*(.+)$/.exec(parts[i]);
    if (m && TEAM[m[1]]) { out.push(`${TEAM[m[1]]}（${ownerText(m[2])}）`); continue; }
    // “平台 / 物理建模 · 机械组提供先验”：团队名单独一段时，下一段的第一项是它负责的方向
    if (TEAM[parts[i]] && parts[i + 1]) {
      const [area, ...rest] = parts[i + 1].split(/\s*·\s*/);
      out.push(`${TEAM[parts[i]]}（${ownerText(area)}）${rest.length ? '，' + rest.map(ownerText).join('，') : ''}`);
      i++; continue;
    }
    out.push(ownerText(parts[i]));
  }
  return out.join('、');
}

/* ---------------------------------------------------------------- 目标（测试环境） */
function perturbedIds(d) {
  const ids = new Set();
  (d.tasks || []).forEach(t => (t.splits || []).forEach(s => { if (s.dimension === 'dynamics' && s.config && s.config.target) ids.add(s.config.target); }));
  return ids;
}
function targetLabel(t, d) {
  const tpl = t.template || '';
  switch (t.role) {
    case 'hidden': return perturbedIds(d).has(t.target_id) || /perturb/.test(t.target_id) ? `参数保密的 ${tpl} 仿真 · 动力学扰动版` : `参数保密的 ${tpl} 仿真`;
    case 'audit': return `独立保留的 ${tpl} 仿真`;
    case 'mock': return '硬件通信协议替身';
    case 'real': return /cyberhand/i.test(t.target_id) ? SUBJECT.cyberhand_real : '真实硬件';
    default: return tpl;
  }
}
const shortName = id => String(id || '').split('/').slice(1).join('/');
/** 评测所在环境：目标由接口解析好（e.target）；只记了角色的旧记录没有目标时只写环境类别 */
function envOf(e, d) {
  const dom = String((e && e.domain) || '');
  const role = dom.split('/')[0];
  const tid = (e && e.target) || (dom.includes('/') ? dom : null);
  const t = tid ? (d.targets || []).find(x => x.target_id === tid) : null;
  return {role, tid, name: tid ? targetName(tid) : (DOMAIN[role] || '未登记的环境'), tpl: t ? t.template : null};
}
/** 多指任务（等待多指手模型）不能在单指参考模型的环境上评测 */
const needsMulti = t => !t.runnable && (t.blocked_by || []).some(x => /多指|灵巧手/.test(x));

/* ---------------------------------------------------------------- 逐回合离散度（episode_stats）与未通过原因 */
const MEAN_KEY = {rmse_rad: 'mean_rmse_rad', lag_ms: 'mean_lag_ms', max_err_rad: 'mean_max_err_rad'};
const statOf = (e, k) => (e && e.episode_stats && e.episode_stats[k]) || null;
/** 均值 ± 逐回合样本标准差（角度两位小数，滞后一位小数）；没有逐回合数据时只写均值 */
function pm(e, k) {
  const mean = e && e[MEAN_KEY[k]], s = statOf(e, k);
  if (!fmt.isNum(mean)) return '—';
  const sd = s && fmt.isNum(s.std) ? s.std : null;
  return k === 'lag_ms' ? `${ms1(mean)}${sd !== null ? ` ± ${ms1(sd)}` : ''} ms` : `${fmt.deg(mean)}${sd !== null ? ` ± ${fmt.deg(sd)}` : ''}`;
}
function rangeOf(e, k) {
  const s = statOf(e, k);
  if (!s || !fmt.isNum(s.min) || !fmt.isNum(s.max)) return '';
  return k === 'lag_ms' ? `${ms1(s.min)}–${ms1(s.max)} ms` : `${fmt.deg(s.min)}–${fmt.deg(s.max)}`;
}
function failText(e) {
  const tc = e && e.terminal_counts;
  if (tc === null || tc === undefined) return html`<span class="dim">未读取到</span>`;
  const bad = Object.entries(tc).filter(([k, n]) => k !== 'goal_reached' && n > 0).sort((x, y) => y[1] - x[1]);
  if (!bad.length) return html`<span class="dim">无</span>`;
  return html`${bad.map(([k, n], i) => html`${i ? '，' : ''}${TERMINAL[k] || '其他原因'} ${n}`)}`;
}

/* ---------------------------------------------------------------- 任务列表 */
/** 任务列表的最近结果：最新一轮同时给校准前与校准后（不只报较好的一组）；没有配对时取最新一条研究用评测 */
function latestResult(d) {
  const p = (d.pairs || [])[0];
  if (p && p.before && p.after) return {kind: 'pair', b: frac(p.before), a: frac(p.after), at: runAt(p), split: p.split, status: p.task_status};
  const e = byTimeDesc(d.evaluations)[0];
  return e ? {kind: 'one', n: frac(e), when: evalWhen(e), who: ROLE[e.role] || '控制器', split: e.split, status: e.task_status} : null;
}
function taskState(t) {
  if (!t.runnable) return chip('warn', blockedText(t) || '暂不能评测');
  return chip('neutral', S.summaries.get(t.task_id) === null ? '可评测 · 尚无结果' : '可评测');
}
function taskSub(t) {
  const r = t.runnable ? S.summaries.get(t.task_id) : null;
  if (!r) return '';
  return r.kind === 'pair' ? `最近一轮 校准前 ${r.b}、校准后 ${r.a}` : `最近一条 ${r.who} ${r.n}`;
}
function taskHover(t) {
  const r = t.runnable ? S.summaries.get(t.task_id) : null;
  if (!r) return '';
  const draft = r.status === 'frozen' ? '' : '；阈值为草案';
  return r.kind === 'pair'
    ? `最近一轮（${fmt.date(r.at)} 开始的运行，${splitName(r.split)}）：校准前控制器通过 ${r.b}，校准后控制器通过 ${r.b === r.a ? '同样 ' : ''}${r.a}${draft}`
    : `最近一条评测（${r.when}，${splitName(r.split)}）：${r.who}通过 ${r.n}${draft}`;
}
function taskRow(t) {
  const why = !t.runnable && (t.blocked_by || []).length;
  const hover = taskHover(t);
  return html`<li class="lab-task-row">
    <a class="lab-task" href="#lab/${encodeURIComponent(t.task_id)}" data-task="${t.task_id}" ${hover ? raw(`title="${String(html`${hover}`)}"`) : ''}>
      <span class="lab-task-id">${t.task_id}</span><span class="lab-task-name">${t.title}</span>
      <span class="lab-task-state">${taskState(t)}</span><span class="lab-task-sub">${taskSub(t)}</span></a>
    ${why ? tip(`需要先接入：${t.blocked_by.map(blockHuman).join('；')}`, `${t.task_id} 为什么还不能评测`) : html`<span class="lab-tip-pad" aria-hidden="true"></span>`}</li>`;
}
function renderList() {
  const nav = S.root.querySelector('.lab-tasks');
  const tasks = S.tasks || [];
  const main = tasks.filter(t => !t.tier || t.tier === 'main'), ext = tasks.filter(t => t.tier && t.tier !== 'main');
  const extUndef = ext.length && ext.every(undefinedRule);
  const open = S.extOpen || ext.some(t => t.task_id === S.id);
  setHTML(nav, html`<h2 class="lab-tasks-h">标准任务</h2>
    ${main.length ? html`<ol class="lab-task-list">${main.map(taskRow)}</ol>` : html`<p class="note lab-tasks-empty">还没有任务</p>`}
    ${ext.length ? html`<details class="lab-ext" ${open ? raw('open') : ''}>
      <summary>${icon('chevron')}<span>扩展任务${extUndef ? '（判定标准尚未定义）' : ''}</span><span class="lab-ext-n">${ext.length} 个</span></summary>
      <ol class="lab-task-list">${ext.map(taskRow)}</ol></details>` : ''}
    ${S.exts.map(e => html`<h2 class="lab-tasks-h lab-plug-h">${e.title}</h2>
    <ol class="lab-task-list"><li class="lab-task-row"><a class="lab-task" href="${extHref(e)}">
      <span class="lab-task-id">${e.nav.tag}</span><span class="lab-task-name">${e.nav.label}</span><span class="lab-task-state"></span>
      <span class="lab-task-sub">${e.nav.note}</span></a><span class="lab-tip-pad" aria-hidden="true"></span></li></ol>`)}`);
  const det = nav.querySelector('.lab-ext');
  if (det) det.addEventListener('toggle', () => { if (S) S.extOpen = det.open; });
  markList();
}
function markList() {
  const nav = S.root.querySelector('.lab-tasks');
  nav.querySelectorAll('.lab-task').forEach(a => { if (a.dataset.task === S.id) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
  const det = nav.querySelector('.lab-ext');
  if (det && det.querySelector(`.lab-task[data-task="${CSS.escape(S.id || '')}"]`)) det.open = true;
}
function refreshStates() {
  const nav = S.root.querySelector('.lab-tasks');
  (S.tasks || []).forEach(t => {
    const a = nav.querySelector(`.lab-task[data-task="${CSS.escape(t.task_id)}"]`);
    if (!a) return;
    setHTML(a.querySelector('.lab-task-state'), taskState(t));
    a.querySelector('.lab-task-sub').textContent = taskSub(t);
    const hover = taskHover(t);
    if (hover) a.setAttribute('title', hover); else a.removeAttribute('title');
  });
}
/** 列表里其他可评测任务的最近结果：后台取一次（只读） */
function backfill() {
  const s = S;
  (s.tasks || []).filter(t => t.runnable && !s.summaries.has(t.task_id)).forEach(t => {
    s.summaries.set(t.task_id, undefined);
    api.get(`lab/${encodeURIComponent(t.task_id)}`)
      .then(d => { if (s !== S) return; s.summaries.set(t.task_id, latestResult(d)); refreshStates(); })
      .catch(() => { if (s === S) s.summaries.delete(t.task_id); });
  });
}

/* ---------------------------------------------------------------- 选中任务的说明 */
const statusChip = t => (undefinedRule(t) ? chip('off', '评测标准未定义') : protocol(t.status));
function splitsHTML(t, d) {
  const se = d.split_evals || {};
  const items = (t.splits || []).map(s => ({key: s.name, status: s.status, desc: s.description, n: se[s.name] || 0}));
  Object.keys(se).forEach(k => { if (!items.some(x => x.key === k)) items.push({key: k, status: 'available', desc: '', n: se[k]}); });
  if (!items.length) return html`<h3 class="lab-h3">评测划分</h3><p class="note">尚未定义评测划分</p>`;
  const head = html`<h3 class="lab-h3">评测划分${tip('“可用”只表示这个划分可以评测，不等于已经评测；这里按实际评测记录显示：有记录写条数，没有记录写“未评测”，预留的写“未开放”。', '评测划分的说明')}</h3>`;
  return html`${head}<ul class="lab-splits">${items.map(s => {
    const state = s.n ? chip('neutral', `${s.n} 条评测`) : s.status === 'available' ? chip('off', '未评测') : chip('plan', '未开放');
    const help = t.runnable ? splitHelp(s) : '';
    return html`<li class="lab-split"><span class="lab-split-name">${splitName(s.key)}</span>${state}${help ? tip(help, `${splitName(s.key)}的说明`) : ''}</li>`;
  })}</ul>${!t.runnable ? html`<p class="note">前置条件接入后才会产生评测记录。</p>` : ''}`;
}
/** 最近一轮的关键数字（放在任务说明里，手机上也在首屏）；细节、离散度与回放在下方“同一回合的前后对比” */
function latestHTML(d) {
  const t = d.task;
  if (!t.runnable) return '';
  const p = (d.pairs || [])[0];
  if (!p) {
    const e = byTimeDesc(d.evaluations)[0];
    return e ? html`<p class="lab-latest-one"><b>最近一条评测</b>${evalWhen(e)} · ${envOf(e, d).name} · ${ROLE[e.role] || '控制器'}通过 ${frac(e)}</p>` : '';
  }
  const b = p.before, a = p.after;
  return html`<div class="lab-latest" aria-labelledby="labLatestTitle">
    <p class="lab-latest-head"><b id="labLatestTitle">最近一轮</b><span>${fmt.date(runAt(p))} 开始 · ${targetName(p.target)} · ${splitName(p.split)} · ${verWord(cvOf(p), p.code, d.code_now)}</span></p>
    <dl class="lab-latest-kpis">
      <div><dt>通过（校准前 → 校准后）</dt><dd>${frac(b)} → <b class="lab-good">${frac(a)}</b></dd></div>
      <div><dt>跟踪误差</dt><dd>${fmt.deg(b.mean_rmse_rad)} → <b class="lab-good">${fmt.deg(a.mean_rmse_rad)}</b></dd></div>
      <div><dt>平均响应滞后</dt><dd>${ms1(b.mean_lag_ms)} → <b class="lab-good">${fmt.ms(a.mean_lag_ms)}</b></dd></div>
    </dl>
    <button type="button" class="lab-jump" data-jump="lab-compare">看逐回合对比与离散度</button>
  </div>`;
}
function descHTML(t, d) {
  const th = t.thresholds || [];
  const undef = undefinedRule(t);
  const seeds = (t.eval_seeds || []).length, eps = t.episodes_per_seed;
  const win = t.scoring_window_s || [];
  const setup = seeds && eps ? `${seeds} 个种子 × ${eps} 回合 = ${seeds * eps} 次测试` : '';
  const winTxt = win.length === 2 && fmt.isNum(win[0]) && fmt.isNum(win[1]) ? `计分时段 ${fmt.n(win[0])}–${fmt.n(win[1])} s` : '';
  const frozen = t.status === 'frozen';
  const critNote = [winTxt ? '每个测试回合在计分时段内同时满足全部阈值才算通过' : '',
    frozen ? '' : '阈值目前是草案，要到评测标准冻结时才定稿，在那之前可能调整'].filter(Boolean).join('；');
  const owner = ownerHuman(t.owner);
  return html`
    <div class="lab-desc-head">
      <h2 id="labTaskTitle">${t.task_id} ${t.title}</h2>
      ${statusChip(t)}${undef ? '' : html`<span class="lab-ver">评测标准第 ${t.version} 版</span>`}
      <button type="button" class="btn ghost lab-more" data-act="task-more">${icon('doc')}<span>完整任务说明</span></button>
    </div>
    ${t.purpose ? html`<p class="lab-purpose">${human(t.purpose)}</p>` : ''}
    ${latestHTML(d)}
    <div class="lab-desc-grid">
      <div class="lab-block">
        <h3 class="lab-h3">判定规则</h3>
        ${undef ? html`<p class="lab-undef">判定标准尚未定义：起始条件、通过条件和阈值都还没有确定。</p>` : html`
          ${t.pass_rule ? html`<p class="lab-rule">${human(t.pass_rule)}</p>` : ''}
          ${th.length ? html`<ul class="lab-crit" aria-label="阈值${frozen ? '' : '（草案）'}">${th.map(h => html`<li><span>${thresholdText(h)}</span>${h.note && h.note !== '草案' ? tip(human(h.note), `${thresholdText(h)}：说明`) : ''}</li>`)}</ul>` : ''}
          ${th.length && critNote ? html`<p class="note">${critNote}。</p>` : ''}`}
      </div>
      <div class="lab-block">
        <h3 class="lab-h3">评测设置</h3>
        <ul class="lab-facts">
          <li>${setup || '每次评测的种子与回合数尚未确定'}${setup && winTxt ? html`<span class="dim">（${winTxt}）</span>` : ''}</li>
          ${t.controller_observation_set === 'deployable' ? html`<li>控制器只用关节编码器读数（真机上也拿得到的观测）</li>` : ''}
          ${owner ? html`<li class="dim">负责：${owner}</li>` : ''}
        </ul>
      </div>
      <div class="lab-block lab-splits-block">${splitsHTML(t, d)}</div>
    </div>`;
}
function openTaskDrawer(t) {
  const th = t.thresholds || [];
  const undef = undefinedRule(t), frozen = t.status === 'frozen';
  const rows = [['目的', human(t.purpose)], ['起始条件', human(t.init_conditions)], ['判定规则', human(t.pass_rule)],
    ['失败时记录', human(t.failure_evidence)], ['诊断读数', human(t.diagnostics)], ['负责', ownerHuman(t.owner)]]
    .filter(([, v]) => v && !/^待定义$/.test(String(v).trim()));
  openDrawer(`${t.task_id} ${t.title} · 完整任务说明`, html`
    <div class="lab-badges">${statusChip(t)}${undef ? '' : html`<span class="dim">评测标准第 ${t.version} 版</span>`}</div>
    ${rows.length ? html`<dl class="kv">${rows.map(([k, v]) => html`<dt>${k}</dt><dd>${v}</dd>`)}</dl>` : emptyState('任务说明尚未定义')}
    ${th.length ? html`<div class="lab-block"><h3 class="lab-h3">阈值（${frozen ? '已冻结' : '草案'}）</h3>
      <ul class="lab-crit">${th.map(h => html`<li><span>${thresholdText(h)}${h.note && h.note !== '草案' ? html`<span class="dim"> · ${human(h.note)}</span>` : ''}</span></li>`)}</ul>
      <p class="note">阈值按单个测试回合判定${frozen ? '' : /冻结阈值/.test(t.pass_rule || '')
        ? '。登记原文写的“低于冻结阈值”指评测标准冻结时定稿的阈值；目前评测标准仍是草案，上面的数值冻结前可能调整' : '；评测标准冻结前，阈值可能调整'}。</p></div>` : ''}
    <p class="lab-src">${trace('#dev/registry', '登记原文')}<span class="note">以上按术语表改写成人话；原始登记（含英文缩写）在开发者工具的“算法与协议登记”。</span></p>`);
}

/* ---------------------------------------------------------------- 被阻塞的任务 */
function waitHTML(t) {
  const b = t.blocked_by || [];
  const owner = ownerHuman(t.owner);
  return html`<section class="sec" aria-labelledby="labWaitTitle"><div class="panel lab-wait">
    <div class="lab-wait-head">${icon('clock')}<h2 id="labWaitTitle">这个任务还不能评测</h2>${chip('warn', blockedText(t) || '暂不能评测')}</div>
    ${b.length ? html`<p class="lab-wait-lead">需要先接入：</p><ul class="lab-wait-list">${b.map(x => html`<li>${icon('ring')}<span>${blockHuman(x)}</span></li>`)}</ul>` : ''}
    <p class="lab-wait-owner"><span class="dim">相关负责人：</span>${owner || '尚未指定'}</p>
    <p class="note">前置条件接入后，这里会显示同一测试回合的前后对比、评测结果和仿真回放。</p>
  </div></section>`;
}

/* ---------------------------------------------------------------- 同一回合的前后对比 */
function compareHTML(d) {
  const title = '同一回合的前后对比';
  if (!(d.pairs || []).length) {
    const [bShort, bWhat] = PIPELINE_NAME.B.split('：');
    return section(title, html`<div class="panel">${emptyState('尚无可对比的配对评测', `需要一次运行里同时有“校准前”和“校准后”两个控制器在同一目标环境上的评测（仿真证据、上游无合成数据）。${bShort}运行（${bWhat || ''}）跑完后会出现在这里。`, 'wait')}</div>`, {id: 'lab-compare'});
  }
  return section(title, html`<div class="panel lab-cmp" id="labCmp"></div>`,
    {id: 'lab-compare', note: '在目标环境中，同样的种子与回合分别由按校准前 / 校准后模型整定的控制器执行，逐回合对比并叠加回放。'});
}
/**
 * 同任务、同划分、同目标、同任务版本的多轮配对：写清各轮评测代码版本，不把不同版本下的差异叫作同一设置的波动。
 * 同一个控制器在不同版本下跟踪误差几乎不变、滞后读数却差很多时，说明差异来自评测代码对滞后的估计（控制器没变）。
 */
function roundsNote(all, sel, task, codeNow) {
  const keyOf = p => [p.target || p.domain, p.split, p.task_version].join('|');
  const rounds = all.filter(p => keyOf(p) === keyOf(sel));            // 新到旧
  if (rounds.length < 2) return null;
  // 说明文字里的数字序列一律从早到晚（与总览、性能演进的写法和横轴一致）
  const up = ps => [...ps].reverse();
  const n = rounds.length, items = [];
  const vers = up(rounds).map(cvOf);
  const multi = new Set(rounds.map(p => p.code || '')).size > 1;
  const verText = vers.every(fmt.isNum) ? `第 ${vers.join('、')} 版` : vers.map(v => (fmt.isNum(v) ? `第 ${v} 版` : '版本未编号')).join('、');
  items.push(multi
    ? `${n} 轮（从早到晚）分别用评测代码${verText}；不同版本评测代码下的结果不当作同一设置下的自然波动。`
    : `${n} 轮都用评测代码${fmt.isNum(vers[0]) ? `第 ${vers[0]} 版` : '同一版'}，差异来自同一设置下的回合间波动。`);
  // 同一个校准前（或校准后）控制器出现在多轮里：跟踪误差相差 < 2%、平均滞后相差 > 10% 的轮，滞后估计与最新一轮不同
  const rel = (x, y) => (fmt.isNum(x) && fmt.isNum(y) && y !== 0 ? Math.abs(x - y) / Math.abs(y) : null);
  let comp = rounds;
  ['before', 'after'].forEach(side => {
    const ref = rounds[0][side];
    if (!ref || !ref.controller) return;
    const same = rounds.filter(p => p[side] && p[side].controller === ref.controller);
    if (same.length < 2) return;
    const diff = same.filter(p => p !== rounds[0] && p.code !== rounds[0].code
      && rel(p[side].mean_rmse_rad, ref.mean_rmse_rad) < 0.02 && rel(p[side].mean_lag_ms, ref.mean_lag_ms) > 0.1);
    if (!diff.length) return;
    const ok = same.filter(p => !diff.includes(p));
    if (side === 'before') comp = rounds.filter(p => !diff.includes(p));
    items.push(`${ROLE[side]}在这 ${same.length} 轮里是同一个：跟踪误差几乎不变（从早到晚 ${list(up(same).map(p => fmt.deg(p[side].mean_rmse_rad)))}），`
      + `平均响应滞后却是 ${list(up(same).map(p => ms1(p[side].mean_lag_ms)))} ms。评测代码${verList(up(diff))}对滞后的估计与${verList(up(ok))}不同（控制器没有变），`
      + `所以${verList(up(diff))}那${diff.length > 1 ? '几' : '一'}轮的结果（${ROLE_SHORT[side] || ''}通过 ${list(up(diff).map(p => frac(p[side])))}）不和其他轮直接比较。`);
  });
  // 阈值附近的敏感性：只在校准前确有“滞后超限”的回合时说明
  const lagTh = thOf(task, 'lag_ms');
  const lagFails = p => (((p.before && p.before.terminal_counts) || {}).lag_exceeded || 0);
  const lags = up(comp).map(p => p.before && p.before.mean_lag_ms);
  if (lagTh && comp.some(p => lagFails(p) > 0) && lags.every(fmt.isNum)) {
    const thv = lagTh.value, r = lags.map(v => (v - thv) / thv), all2 = comp.length > 1 ? '都' : '';
    const pos = r.every(x => x > 0 && x <= 0.05) ? `${all2}略高于` : r.every(x => x > 0) ? `${all2}高于`
      : r.every(x => x < 0 && x >= -0.05) ? `${all2}略低于` : r.every(x => x < 0) ? `${all2}低于` : '分布在';
    const onlyLag = comp.every(p => { const tc = p.before.terminal_counts; return tc && Object.keys(tc).every(k => k === 'goal_reached' || k === 'lag_exceeded'); });
    items.push(`${comp.length > 1 && multi ? `${verList(up(comp))}下，` : ''}校准前控制器的平均响应滞后为 ${list(lags.map(ms1))} ms，`
      + `${pos === '分布在' ? `分布在 ${fmt.n(thv)} ms 单回合阈值的两侧` : `${pos} ${fmt.n(thv)} ms 的单回合阈值`}（${task.status === 'frozen' ? '已冻结' : '草案'}）。`
      + `阈值按单个回合判定，有的回合通过、有的超限${onlyLag ? '（未通过的回合全是滞后超限）' : ''}，所以通过数对滞后很敏感（${list(up(comp).map(p => frac(p.before)))}）。`);
  }
  // 校准后
  const af = up(rounds).map(p => frac(p.after)), ar = up(rounds).map(p => fmt.deg(p.after && p.after.mean_rmse_rad));
  const stable = side => { const v = rounds.map(p => p[side] && p[side].mean_rmse_rad); return v.every(fmt.isNum) && Math.max(...v) - Math.min(...v) <= 0.05 * Math.max(...v); };
  items.push(`校准后控制器${new Set(af).size === 1 ? ` ${n} 轮都通过 ${af[0]}` : `各轮通过 ${list(af)}`}，跟踪误差${new Set(ar).size === 1 ? `都是 ${ar[0]}` : ` ${list(ar)}`}`
    + `${stable('before') && stable('after') ? '；跟踪误差在各轮都稳定，比通过数更能代表校准前后的差异' : ''}。`);
  if (codeNow && rounds[0].code && rounds[0].code !== codeNow) items.push('当前登记的评测代码比最近一轮新，最近一轮尚未用它重跑。');
  return {title: `这 ${n} 轮结果能否直接比较`, items};
}
const pairSig = p => [p.run_id, p.before && p.before.eval_id, p.after && p.after.eval_id, p.before && p.before.bundle, p.after && p.after.bundle].join('|');
function renderCmpHead() {
  const host = S.root.querySelector('#labCmp .lab-cmp-head');
  if (!host) return;
  const d = S.data, pairs = d.pairs, i = S.pairIdx, p = pairs[i], b = p.before, a = p.after;
  const env = envOf(a, d);
  const seeds = new Set((a.episodes || []).map(e => e.seed)).size;
  const perSeed = seeds ? (a.episodes || []).length / seeds : 0;
  const note = roundsNote(pairs, p, d.task, d.code_now);
  const fk = focusKey();
  // 轮次编号与性能演进一致：同一任务版本、划分与目标环境下按时间从早到晚数（列表仍是最新在前）
  const setKey = q => [q.target || q.domain, q.split, q.task_version].join('|');
  const roundNo = q => { const same = pairs.filter(x => setKey(x) === setKey(q)); return same.length - same.indexOf(q); };
  setHTML(host, html`
    ${pairs.length > 1 ? html`<div class="lab-pairs" role="group" aria-label="选择一轮（最新在前）">${pairs.map((q, k) => html`
      <button type="button" class="lab-pair" data-pair="${k}" data-run="${q.run_id}" aria-pressed="${String(k === i)}">
        <b>第 ${roundNo(q)} 轮 · ${fmt.date(runAt(q))}${k === 0 ? ' · 最新' : ''}</b><span>通过 ${frac(q.before)} → ${frac(q.after)}</span>
        <span class="lab-pair-code">${verWord(cvOf(q), q.code, d.code_now)}</span></button>`)}</div>` : ''}
    <p class="lab-cmp-sum">校准前控制器通过 <b>${frac(b)}</b>，跟踪误差 <b>${pm(b, 'rmse_rad')}</b>，平均响应滞后 <b>${pm(b, 'lag_ms')}</b>；${''
      }校准后控制器通过 <b class="lab-good">${frac(a)}</b>，跟踪误差 <b class="lab-good">${pm(a, 'rmse_rad')}</b>，平均响应滞后 <b class="lab-good">${pm(a, 'lag_ms')}</b>。${''
      }<span class="lab-sum-unit">均值 ± 逐回合标准差</span></p>
    <div class="lab-ctx">
      <span>${env.name}</span><span>${splitName(p.split)}</span>
      <span>每个控制器 ${fmt.isNum(a.n_valid) ? a.n_valid : '—'} 次测试${seeds && Number.isInteger(perSeed) ? `（${seeds} 个种子 × ${perSeed} 回合）` : ''}</span>
      <span>${fmt.date(runAt(p))} 开始的运行</span><span>${verWord(cvOf(p), p.code, d.code_now)}</span>
    </div>
    ${note ? html`<div class="lab-rounds"><p class="lab-rounds-h">${icon('info')}<b>${note.title}</b></p><ul>${note.items.map(x => html`<li>${x}</li>`)}</ul></div>` : ''}
    <div class="lab-badges">${env.tpl ? subject(subjectClass(env.tpl), env.tpl) : ''}${evidence(a.evidence_kind, a.fixture_lineage || b.fixture_lineage)}${protocol(p.task_status)}
      <span class="lab-push">${trace(runHref(p.run_id))}</span></div>`);
  host.querySelectorAll('[data-pair]').forEach(btn => btn.addEventListener('click', () => {
    const k = Number(btn.dataset.pair);
    if (k === S.pairIdx) return;
    S.pairIdx = k; mountCompare();
    const again = S.root.querySelector(`#labCmp [data-pair="${k}"]`); if (again) again.focus();
  }));
  refocus(fk);
}
/** 逐回合分布：每个点是一个测试回合（空心 = 未通过），竖线为单回合阈值 */
function mountDist(box, p, task) {
  const has = side => (p[side].episodes || []).some(x => x.metrics && (fmt.isNum(x.metrics.rmse_rad) || fmt.isNum(x.metrics.lag_ms)));
  if (!has('before') && !has('after')) { setHTML(box, html`<p class="note">这一轮的逐回合数据读取不到，无法画分布。</p>`); return; }
  const draft = task.status !== 'frozen';
  const result = x => (x.result === 'success' ? '通过' : TERMINAL[x.terminal_reason] || '未通过');
  const rows = (k, f, txt) => ['before', 'after'].map(side => {
    const e = p[side], h = thOf(task, k);
    return {label: ROLE[side], sub: `通过 ${frac(e)}`,
      points: (e.episodes || []).filter(x => x.metrics && fmt.isNum(x.metrics[k])).map(x => ({v: f(x.metrics[k]), color: ROLE_COLOR[side],
        shape: x.result === 'success' ? 'dot' : 'ring', label: ROLE[side], tip: `${ROLE[side]} · 种子 ${x.seed} · 第 ${x.episode} 回合：${txt(x.metrics[k])}（${result(x)}）`})),
      refs: h ? [{v: f(h.value), label: `单回合阈值 ${thresholdValue(h)}（${draft ? '草案' : '已冻结'}）`}] : []};
  });
  setHTML(box, html`<div class="lab-dist-head"><h3 class="lab-h3">逐回合分布</h3>
      <p class="note">每个点是一个测试回合；空心点是未通过的回合；竖线是单回合阈值（${draft ? '草案' : '已冻结'}）。</p></div>
    <div class="lab-dist-grid">
      <figure class="lab-dist-fig"><figcaption>跟踪误差（每回合）</figcaption><div data-dist="rmse"></div></figure>
      <figure class="lab-dist-fig"><figcaption>响应滞后（每回合）</figcaption><div data-dist="lag"></div></figure>
    </div>`);
  // 横轴从 0 起（误差与滞后都是非负量）：domain 只是要包住的值，右端由 dotPlot 向外取整到刻度，首末刻度在任何宽度都画
  const FROM_ZERO = [0, 0];
  const rRows = rows('rmse_rad', v => v * RAD2DEG, v => fmt.deg(v)), lRows = rows('lag_ms', v => v, v => fmt.ms(v));
  S.dots.push(dotPlot(box.querySelector('[data-dist="rmse"]'), {rows: rRows, domain: FROM_ZERO,
    xFormat: v => `${fmt.fixed(v, 2)}°`, xTitle: '跟踪误差（°）', rowHeight: 36, caption: '各回合的跟踪误差：校准前与校准后控制器'}));
  S.dots.push(dotPlot(box.querySelector('[data-dist="lag"]'), {rows: lRows, domain: FROM_ZERO,
    xFormat: v => `${fmt.n(v)} ms`, xTitle: '响应滞后（ms）', rowHeight: 36, caption: '各回合的响应滞后：校准前与校准后控制器'}));
}
/** 当前回合的读数（回放切换回合时更新）：大图上看不出的误差与滞后差，在这里直接写数 */
function epNow(el, e) {
  if (!el) return;
  if (!e) { setHTML(el, ''); return; }
  const one = (r, side) => {
    if (!r) return html`<span class="dim">${ROLE_SHORT[side]}未保存</span>`;
    const m = r.metrics || {}, ok = r.result === 'success';
    return html`<span class="lab-ep-side"><span class="${ok ? 'ok' : 'bad'}">${icon(ok ? 'check' : 'x')}${ROLE_SHORT[side]}${ok ? '通过' : TERMINAL[r.terminal_reason] || '未通过'}</span>${''
      }<span class="lab-ep-m">跟踪误差 ${fmt.deg(m.rmse_rad)}，响应滞后 ${fmt.ms(m.lag_ms)}</span></span>`;
  };
  setHTML(el, html`<b>${e.label}</b>${one(e.before, 'before')}<span class="lab-ep-arrow" aria-hidden="true">→</span>${one(e.after, 'after')}`);
}
function destroyCmp() {
  if (!S) return;
  if (S.cmp) S.cmp.destroy();
  (S.dots || []).forEach(x => x.destroy());
  S.cmp = null; S.dots = []; S.cmpSig = '';
}
function mountCompare() {
  destroyCmp();
  const host = S.root.querySelector('#labCmp');
  if (!host) return;
  const d = S.data, pairs = d.pairs;
  S.pairIdx = Math.max(0, Math.min(S.pairIdx, pairs.length - 1));
  const p = pairs[S.pairIdx], b = p.before, a = p.after;
  const env = envOf(a, d);
  const kin = env.tpl && d.kinematics ? d.kinematics[env.tpl] : null;
  setHTML(host, html`<div class="lab-cmp-head"></div><div class="lab-dist"></div>
    <div class="lab-cmp-grid"><div class="lab-cmp-replay"><p class="lab-ep-now" aria-live="polite"></p><div class="lab-rp"></div></div>
      <aside class="lab-sketch" aria-label="二维运动学示意"></aside></div>`);
  renderCmpHead();
  mountDist(host.querySelector('.lab-dist'), p, d.task);
  S.cmpSig = pairSig(p);
  const eps = pairEpisodes(b, a);
  const sketch = makeSketch(host.querySelector('.lab-sketch'), kin, env.tpl, eps, {labels: {before: ROLE.before, after: ROLE.after}});
  const rpHost = host.querySelector('.lab-rp');
  if (!b.bundle || !a.bundle) {
    setHTML(rpHost, emptyState('这一轮没有保存逐回合轨迹', '评测报告在，但轨迹文件缺失，无法回放；各回合的结果见上方逐回合分布。'));
    sketch.message('没有轨迹，无法画示意。');
    return;
  }
  // 回合列表列出全部回合（各自的校准前 → 校准后结果）：两次评测都保存了轨迹的才能叠加回放，其余由回放组件置灰并按实际缺失数说明；
  // 当前回合的读数随 onEpisode 更新；误差图标出计分时段的起点（起步段的误差尖峰不计分）；
  // 载入结果（rp.ready 的 {ok, episodes}）：读取失败，或两次评测没有共同保存的回合时，给示意区如实说明
  const byKey = new Map(eps.map(e => [e.key, e]));
  const nowEl = host.querySelector('.lab-ep-now');
  const rp = S.cmp = new Replay(rpHost, {mode: 'compare', before: {aid: b.bundle, label: ROLE.before}, after: {aid: a.bundle, label: ROLE.after},
    episodes: eps, joints: ['mcp', 'pip'], height: 150, scoreWindow: d.task.scoring_window_s,
    onSeek: (tv, idx, r) => sketch.update(tv, r), onEpisode: key => epNow(nowEl, byKey.get(key))});
  rp.ready.then(({ok, episodes}) => {
    if (!S || S.cmp !== rp || rp.dead) return;
    if (!ok) sketch.message('轨迹读取失败，无法画示意。');
    else if (!episodes.length) sketch.message('两次评测没有共同保存的回合，无法叠加示意。');
  });
}

/* ---------------------------------------------------------------- 评测结果表 */
function tableHTML(d) {
  const t = d.task, ev = byTimeDesc(d.evaluations);
  const synth = (d.counts || {}).synthetic || 0;
  const foot = synth ? html`<p class="note lab-foot"><span>另有 ${synth} 条评测用到了合成数据（直接或在上游），只在开发者工具中列出。</span>${trace('#dev/runs', '开发者工具')}</p>` : '';
  const title = '评测结果';
  if (!ev.length) {
    return section(title, html`<div class="panel lab-res">${emptyState('未评测', '这个任务还没有仿真证据、上游无合成数据的评测记录。', 'wait')}${foot}</div>`, {id: 'lab-results'});
  }
  const runs = new Map();
  ev.forEach(e => { if (!runs.has(e.run_id)) runs.set(e.run_id, []); runs.get(e.run_id).push(e); });
  const rank = r => { const k = ROLE_ORDER.indexOf(r); return k < 0 ? 99 : k; };
  const where = e => `${envOf(e, d).name} · ${splitName(e.split)}`;
  const uniform = new Set(ev.map(where)).size === 1;
  const tpls = [...new Set(ev.map(e => envOf(e, d).tpl).filter(Boolean))];
  const statuses = [...new Set(ev.map(e => e.task_status).filter(Boolean))];
  const when = rows => evalWhen(rows[0]);
  const cell = (e, k) => html`<td class="r" data-label="${METRIC_COL[k]}"><span class="lab-v">${pm(e, k)}</span>${rangeOf(e, k) ? html`<small class="lab-rng">范围 ${rangeOf(e, k)}</small>` : ''}</td>`;
  const body = [...runs.values()].map(rows => {
    rows.sort((x, y) => rank(x.role) - rank(y.role));
    const codes = [...new Set(rows.map(e => verWord(e.code_version, e.code, d.code_now)))];
    return html`<tbody>
      <tr class="lab-grp"><th colspan="6" scope="rowgroup"><span class="lab-grp-in"><b>${when(rows)}</b>${uniform ? '' : html`<span>${where(rows[0])}</span>`}${''
        }<span>${codes.join('，')}</span><span class="lab-push">${trace(runHref(rows[0].run_id))}</span></span></th></tr>
      ${rows.map(e => html`<tr class="lab-row lab-row-${e.role}">
        <th scope="row" class="lab-c-ctrl"><span class="lab-ctrl"><i class="lab-swatch" style="--c:${ROLE_COLOR[e.role] || 'var(--line-hi)'}"></i>${ROLE[e.role] || '其他控制器'}</span>${e.integrity ? html` ${chip('bad', '实验文件缺失或损坏')}` : ''}</th>
        <td class="r lab-n" data-label="通过">${frac(e)}</td>
        <td class="lab-c-fail" data-label="未通过原因">${failText(e)}</td>
        ${cell(e, 'rmse_rad')}${cell(e, 'lag_ms')}${cell(e, 'max_err_rad')}</tr>`)}</tbody>`;
  });
  const judge = k => { const h = thOf(t, k); return h ? `判定：每回合 ${thresholdValue(h)}` : ''; };
  const th = (k, help) => html`<th class="r" scope="col"><span class="lab-th">${METRIC_COL[k]}${help ? tip(help, `${METRIC_COL[k]}的说明`) : ''}</span>${judge(k) ? html`<small>${judge(k)}</small>` : ''}</th>`;
  return section(title, html`<div class="panel lab-res">
    <div class="lab-tbl-meta">${tpls.map(x => subject(subjectClass(x), x))}${evidence('sim')}${statuses.map(s => protocol(s))}${''
      }<span class="dim">${uniform ? `${where(ev[0])} · ` : ''}共 ${ev.length} 条，来自 ${runs.size} 次运行</span></div>
    <div class="tbl-scroll lab-tbl-scroll"><table class="tbl lab-tbl">
      <caption class="sr-only">研究用评测结果：按运行分组，同一次运行的校准前与校准后相邻；数值为逐回合均值 ± 样本标准差</caption>
      <thead><tr>
        <th scope="col"><span class="lab-th">控制器${tip(CTRL_HELP, '控制器的说明')}</span></th>
        <th class="r" scope="col"><span class="lab-th">通过${tip('通过回合数 / 有效回合数：一个回合在计分时段内同时满足全部阈值才算通过。', '通过的说明')}</span><small>n/N</small></th>
        <th scope="col"><span class="lab-th">未通过原因${tip('各终止原因的回合数（来自评测报告的逐回合记录）。', '未通过原因的说明')}</span></th>
        ${th('rmse_rad', metricInfo('control.mean_rmse_rad').help)}
        ${th('lag_ms', metricInfo('control.mean_lag_ms').help)}
        ${th('max_err_rad', '各回合计分时段内最大关节角误差')}
      </tr></thead>
      ${body}</table></div>
    ${foot}</div>`, {id: 'lab-results', note: '只列仿真证据、上游无合成数据的评测；数值为逐回合均值 ± 样本标准差，小字为最小–最大范围。'});
}

/* ---------------------------------------------------------------- 带画面的仿真回放 */
const playSigOf = p => (p && p.trajectory ? [p.run_id, p.frames, p.trajectory].join('|') : '');
function playbackHTML(d) {
  const p = d.playback, title = '仿真回放（带画面）';
  const [aShort, aWhat] = PIPELINE_NAME.A.split('：');
  if (!p || !p.trajectory) {
    return section(title, html`<div class="panel">${emptyState('尚无带画面的仿真执行', `${aShort}（${aWhat || ''}）在开发仿真中执行并开启渲染后，这里显示最近一次 MuJoCo 回放；目标环境不提供画面。`, 'wait')}</div>`, {id: 'lab-playback'});
  }
  // 运行名由 core.runTitle 按标题前缀判断管线；时间按全站口径写运行开始时间（不写画面生成时间）
  const when = [p.title ? runTitle(p) : '', p.run_created_at ? `${fmt.date(p.run_created_at)} 开始的运行` : ''].filter(Boolean).join(' · ');
  return section(title, html`<div class="panel lab-play">
    <div class="lab-badges">${subject(subjectClass(p.template), p.template || '')}${evidence(p.evidence_kind, p.fixture_lineage)}
      ${when ? html`<span class="dim lab-play-when">${when}</span>` : ''}<span class="lab-push">${trace(runHref(p.run_id))}</span></div>
    ${p.fixture_lineage ? html`<p class="lab-play-warn">${icon('alert')}<span>动作参考来自合成人手数据，重定向是占位实现，只展示执行链路，不作为研究结论。</span></p>` : ''}
    <div id="labPlay"></div></div>`, {id: 'lab-playback', note: '最近一次带 MuJoCo 渲染画面的执行；只有参数公开的开发仿真能渲染画面。'});
}
function mountPlayback() {
  const p = S.data.playback, host = S.root.querySelector('#labPlay');
  S.playSig = '';
  if (!host || !p || !p.trajectory) return;
  S.play = new Replay(host, {mode: 'track', traj: p.trajectory, frames: p.frames, frameLabel: `${p.template || ''} · MuJoCo 仿真`, height: 132});
  S.playSig = playSigOf(p);
}

/* ---------------------------------------------------------------- 测试环境 */
function envsHTML(d) {
  const t = d.task || {};
  const targets = d.targets || [];
  const real = targets.filter(x => !isSynthTpl(x.template));
  const synthN = targets.length - real.length;
  const ev = d.evaluations || [];
  const nFor = id => ev.filter(e => envOf(e, d).tid === id).length;
  const multi = needsMulti(t);
  const single = x => multi && subjectClass(x.template) === 'reference';
  const tpls = [...new Set(real.filter(x => x.role === 'hidden').map(x => x.template).filter(Boolean))];
  const item = (x, state, extra) => html`<li class="lab-env-t">
    <span class="lab-env-t-name"><b>${targetLabel(x, d)}</b>${x.role === 'hidden' || x.role === 'audit' ? html`<small>${shortName(x.target_id)}</small>` : ''}</span>
    <span class="lab-env-t-state">${state}${extra ? html`<small>${extra}</small>` : ''}</span></li>`;
  const notFit = '单指参考模型；本任务要先接入多指手模型';
  const roleRows = {
    hidden: x => {
      if (single(x)) return item(x, chip('off', '不适用于本任务'), notFit);
      const n = nFor(x.target_id);
      return item(x, x.status === 'available' ? chip('done', '可用') : chip('off', '不可用'), n ? `本任务 ${n} 条研究用评测` : '本任务未评测');
    },
    audit: x => {
      if (single(x)) return item(x, chip('off', '不适用于本任务'), notFit);
      const n = nFor(x.target_id);
      if (n) return item(x, chip('done', '已验收'), `本任务 ${n} 条验收评测`);
      return item(x, x.status === 'sealed' ? chip('plan', '验收环境就绪 · 尚未验收') : chip('off', '不可用'), t.status === 'frozen' ? '尚无冻结候选送验' : '评测标准未冻结，暂不能送验');
    },
    mock: x => item(x, chip('neutral', '通信演练 · 不产生通过率'),
      plainText(x.plan).replace(/^硬件协议替身[：:]\s*/, '演练内容：').replace(/单位\/频率校验/g, '单位与频率校验')),
    real: x => {
      const plan = plainText(x.plan);                              // 日期由 plainText 写成“2027 年 1 月”
      const when = /预计\s*(\d{4} 年 \d{1,2} 月)\s*到机/.exec(plan);
      return item(x, x.status === 'available' ? chip('done', '已接入') : chip('off', `未到机${when ? `（预计 ${when[1]}）` : ''}`),
        when ? plan.replace(when[0], '').replace(/^[；;，,\s]+/, '') : plan);
    },
  };
  const row = (role, extraBody = '') => {
    const rows = real.filter(x => x.role === role);
    return html`<div class="lab-env">
      <div class="lab-env-name">${DOMAIN[role]}</div>
      <div class="lab-env-body"><p class="lab-env-help">${DOMAIN_HELP[role] || ''}。</p>${extraBody}
        ${rows.length ? html`<ul class="lab-env-targets">${rows.map(roleRows[role])}</ul>` : role === 'source' ? '' : html`<p class="dim">没有登记这类目标</p>`}</div></div>`;
  };
  const sourceBody = tpls.length ? html`<ul class="lab-env-targets"><li class="lab-env-t">
    <span class="lab-env-t-name">${tpls.map(x => subject(subjectClass(x), x))}<small>参数公开的版本</small></span>
    <span class="lab-env-t-state">${chip('neutral', '可渲染画面')}${multi ? html`<small>${notFit}</small>` : ''}</span></li></ul>` : '';
  return section('测试环境', html`<div class="panel lab-envs">
    ${row('source', sourceBody)}${row('hidden')}${row('audit')}${row('mock')}${row('real')}
    ${synthN ? html`<p class="note lab-envs-foot">另有 ${synthN} 个合成测试目标只用于验证软件流程，不在这里列出。</p>` : ''}</div>`,
  {id: 'lab-envs', note: '结果来自哪类环境：从参数公开的开发仿真，到参数保密的目标环境、独立验收、硬件替身和真实硬件。'});
}

/* ---------------------------------------------------------------- 渲染与数据 */
/** 重绘前后保留键盘焦点（按 data-* 找回同一个控件） */
function focusKey() {
  const a = document.activeElement;
  if (!S || !a || a === document.body || !S.root.contains(a)) return null;
  for (const k of ['run', 'pair', 'task', 'act', 'jump']) if (a.dataset && a.dataset[k] !== undefined) return `[data-${k}="${CSS.escape(a.dataset[k])}"]`;
  return null;
}
function refocus(sel) {
  if (!sel || !S) return;
  const el = S.root.querySelector(sel);
  if (el && el !== document.activeElement && (!document.activeElement || document.activeElement === document.body || !document.activeElement.isConnected)) el.focus({preventScroll: true});
}
function destroyReplays() {
  if (!S) return;
  destroyCmp();
  if (S.play) S.play.destroy();
  S.play = null; S.playSig = '';
}
/**
 * 正文三块各自重绘：prev（同一任务的上一份数据）存在时，选中那一轮的配对与带画面的执行没变就保留回放组件
 * （回放位置、回合、数据表开关都不动），只更新文字部分。
 */
function renderDetail(prev) {
  const d = S.data, t = d.task, host = S.root.querySelector('.lab-detail');
  if (!t.runnable) { destroyReplays(); setHTML(host, waitHTML(t)); return; }
  let parts = host.querySelector(':scope > .lab-part-cmp');
  if (!parts || !prev) {
    destroyReplays();
    setHTML(host, html`<div class="lab-part-cmp"></div><div class="lab-part-res"></div><div class="lab-part-play"></div>`);
    prev = null;
  }
  const cmpBox = host.querySelector('.lab-part-cmp'), resBox = host.querySelector('.lab-part-res'), playBox = host.querySelector('.lab-part-play');
  const sel = (d.pairs || [])[S.pairIdx];
  if (prev && sel && S.cmpSig && S.cmpSig === pairSig(sel) && cmpBox.querySelector('#labCmp')) renderCmpHead();
  else { destroyCmp(); setHTML(cmpBox, compareHTML(d)); if ((d.pairs || []).length) mountCompare(); }
  setHTML(resBox, tableHTML(d));
  if (!(prev && S.play && S.playSig && S.playSig === playSigOf(d.playback))) {
    if (S.play) S.play.destroy();
    S.play = null;
    setHTML(playBox, playbackHTML(d));
    mountPlayback();
  }
}
function renderEnvs() { setHTML(S.root.querySelector('.lab-envs-host'), envsHTML(S.data)); }
function renderAll({list: withList, prev = null}) {
  const fk = focusKey();
  if (withList) renderList(); else { markList(); refreshStates(); }
  setHTML(S.root.querySelector('.lab-desc'), descHTML(S.data.task, S.data));
  renderDetail(prev);
  renderEnvs();
  refocus(fk);
}
const sigOf = d => JSON.stringify([d.code_now, d.task && [d.task.task_id, d.task.version, d.task.status, d.task.digest], d.counts, d.split_evals,
  (d.evaluations || []).map(e => [e.eval_id, !!e.integrity, e.code_version]), (d.pairs || []).map(pairSig), playSigOf(d.playback),
  (d.targets || []).map(x => [x.target_id, x.status, x.plan])]);
const taskSigOf = d => JSON.stringify((d.tasks || []).map(t => [t.task_id, t.title, t.tier, t.runnable, t.status, t.version, (t.blocked_by || []).length]));
function setBusy(on) {
  if (!S) return;
  ['.lab-top', '.lab-detail'].forEach(q => { const el = S.root.querySelector(q); if (el) { el.setAttribute('aria-busy', String(on)); el.classList.toggle('lab-busy', on); } });
}
/** 默认任务没有登记：换成登记了的第一个；一个也没有，就说还没有任务 */
async function noDefault() {
  const s = S;
  const tasks = await api.get('tasks').then(r => r.tasks || []).catch(() => []);
  if (s !== S) return;
  if (tasks.length) { await load(tasks[0].task_id); return; }
  s.tasks = [];
  renderList();
  setHTML(s.root.querySelector('.lab-desc'), emptyState('还没有任务', '任务由装上的内容带来。有了任务，这里列出它们的判定标准与评测结果。', 'wait'));
}
function showError(e, id) {
  destroyReplays();
  const missing = e && e.status === 404;
  if (missing && id === DEFAULT_TASK) { noDefault(); return; }
  setHTML(S.root.querySelector('.lab-desc'), missing
    ? html`${emptyState(`没有找到任务 ${id}`, (e && e.message) || '', 'bad')}<p class="lab-back"><a class="textlink" href="#lab/${DEFAULT_TASK}">回到默认任务 ${DEFAULT_TASK}</a></p>`
    : errorBox(e, e && e.status === 0 ? '无法连接实验库服务' : '任务数据读取失败'));
  setHTML(S.root.querySelector('.lab-detail'), '');
  setHTML(S.root.querySelector('.lab-envs-host'), '');
  S.id = id; S.data = null; S.sig = '';
  if (S.tasks) { markList(); return; }
  // 直接打开了不存在的任务：仍然列出任务，方便换一个
  const s = S;
  api.get(`lab/${encodeURIComponent(DEFAULT_TASK)}`).then(d => {
    if (s !== S || S.tasks) return;
    S.tasks = d.tasks || []; S.taskSig = taskSigOf(d);
    S.summaries.set(d.task.task_id, latestResult(d));
    renderList();
  }).catch(() => {
    if (s !== S || S.tasks) return;
    setHTML(S.root.querySelector('.lab-tasks'), html`<h2 class="lab-tasks-h">标准任务</h2><p class="note lab-tasks-empty">任务列表暂时读取不到。</p>`);
  });
}
async function load(id, {silent = false} = {}) {
  const s = S;
  if (!s) return;
  const seq = ++s.seq;
  if (s.ac) s.ac.abort();
  const ac = s.ac = new AbortController();
  if (!silent) setBusy(true);
  let d;
  try {
    d = await api.get(`lab/${encodeURIComponent(id)}`, {signal: ac.signal});
  } catch (e) {
    if ((e && e.name === 'AbortError') || s !== S || seq !== s.seq) return;
    setBusy(false);
    if (!silent) showError(e, id);
    return;
  }
  if (s !== S || seq !== s.seq) return;
  setBusy(false);
  const sig = sigOf(d), taskSig = taskSigOf(d);
  const same = s.data && s.data.task && d.task && s.data.task.task_id === d.task.task_id;
  s.summaries.set(d.task.task_id, latestResult(d));
  if (silent && same && sig === s.sig) {          // 后台刷新：数据没变就不重绘，不打断正在看的回放
    s.data = d;
    if (taskSig !== s.taskSig) { s.tasks = d.tasks || []; s.taskSig = taskSig; renderList(); }
    else refreshStates();
    backfill();
    return;
  }
  const prev = same ? s.data : null;
  const keepRun = prev && prev.pairs && prev.pairs[s.pairIdx] ? prev.pairs[s.pairIdx].run_id : null;
  s.pairIdx = keepRun ? Math.max(0, (d.pairs || []).findIndex(p => p.run_id === keepRun)) : 0;
  const listChanged = taskSig !== s.taskSig || !s.root.querySelector('.lab-task');
  s.id = d.task.task_id; s.data = d; s.tasks = d.tasks || []; s.sig = sig; s.taskSig = taskSig;
  renderAll({list: listChanged, prev: silent ? prev : null});
  backfill();
}
function teardown() {
  if (!S) return;
  clearTimeout(S.timer);
  if (S.ac) S.ac.abort();
  destroyReplays();
  S = null;
}
const taskIdOf = parts => (parts && parts[0]) || DEFAULT_TASK;
/** 页内跳转：滚到目标区块并把焦点移到它的标题（不改路由） */
function jumpTo(id) {
  const sec = S && S.root.querySelector(`#${CSS.escape(id)}`);
  const h = sec && sec.querySelector('h2');
  if (!h) return;
  h.setAttribute('tabindex', '-1');
  h.scrollIntoView({block: 'start', behavior: reducedMotion() ? 'auto' : 'smooth'});
  h.focus({preventScroll: true});
}

async function render(root, parts, ctx) {
  teardown();
  S = {root, exts: extIn(ctx.ext, 'lab'), id: null, data: null, tasks: null, seq: 0, ac: null, timer: 0, pairIdx: 0, extOpen: false, summaries: new Map(),
    cmp: null, play: null, dots: [], cmpSig: '', playSig: '', sig: '', taskSig: ''};
  setHTML(root, html`${pageHead('仿真实验', LEDE)}
    <div class="panel lab-top"><nav class="lab-tasks" aria-label="标准任务"><h2 class="lab-tasks-h">标准任务</h2><p class="note lab-tasks-empty">载入中…</p></nav>
      <article class="lab-desc" aria-labelledby="labTaskTitle"><p class="rp-loading">载入任务…</p></article></div>
    <div class="lab-detail"></div>
    <div class="lab-envs-host"></div>`);
  root.querySelector('.lab-desc').addEventListener('click', e => {
    if (e.target.closest('[data-act="task-more"]') && S && S.data) openTaskDrawer(S.data.task);
    const j = e.target.closest('[data-jump]');
    if (j && S) jumpTo(j.dataset.jump);
  });
  await load(taskIdOf(parts));
}

export default {
  render,
  async update(parts) {
    if (!S) return;
    const id = taskIdOf(parts);
    if (id === S.id && S.data) return;
    await load(id);
  },
  onEvents(evs) {
    if (!S || !evs.some(e => e.type === 'run.finished')) return;
    clearTimeout(S.timer);
    S.timer = setTimeout(() => {
      if (!S || !S.id) return;
      [...S.summaries.keys()].forEach(k => { if (k !== S.id) S.summaries.delete(k); });   // 其他任务的最近结果也重新取
      load(S.id, {silent: true});
    }, 800);
  },
  destroy() { teardown(); },
};
